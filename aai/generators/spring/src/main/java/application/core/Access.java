package application.core;

import application.core.Database.Sql;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/** Which records and fields a person may use. Whatever is not permitted is refused. */
final class Access {
    private final Database db;
    private final Person person;

    Access(Database db, Person person) {
        this.db = db;
        this.person = person;
    }

    void require(List<String> roles) {
        if (!person.has(roles)) throw ApiError.forbidden();
    }

    boolean readable(Definition.Field f) {
        return person.has(f.readRoles());
    }

    boolean writable(Definition.Field f) {
        return !f.given() && person.has(f.writeRoles()) && readable(f);
    }

    static Sql contains(String column, String text) {
        String escaped = text.toLowerCase(Locale.ROOT).replace("!", "!!").replace("%", "!%").replace("_", "!_");
        return new Sql("lower(" + column + ") LIKE ? ESCAPE '!'", "%" + escaped + "%");
    }

    /** One condition of a blueprint or of a person's own filter. */
    Sql condition(Definition.Condition c) {
        Object value = c.user() == null ? c.value() : c.user().equals("id") ? (Object) person.id() : c.user().equals("org") ? person.org() : person.username();
        switch (c.op()) {
            case "is_empty":
                return new Sql(c.field() + " IS NULL");
            case "is_not_empty":
                return new Sql(c.field() + " IS NOT NULL");
            case "in":
                List<?> list = (List<?>) value;
                return in(c.field(), list);
            default:
                String sign = c.op().equals("!=") ? "<>" : c.op();
                if (!List.of("=", "<>", "<", "<=", ">", ">=").contains(sign)) throw new IllegalArgumentException(sign);
                return value == null ? new Sql("1 = 0") : new Sql(c.field() + " " + sign + " ?", value);
        }
    }

    static Sql in(String column, List<?> values) {
        return values.isEmpty() ? new Sql("1 = 0") : new Sql(column + " IN (" + String.join(", ", Collections.nCopies(values.size(), "?")) + ")", values.toArray());
    }

    /** Only the records this person may use for the operation. Each role gives its own part: its scope and its filter together. */
    Sql limit(String entity, String operation) {
        Definition.Entity e = Definition.entity(entity);
        Set<String> roles = new LinkedHashSet<>(e.access().get(operation));
        roles.removeIf(r -> !r.equals("*") && !person.roles().contains(r));
        if (operation.equals("read")) { // a role that inherits the right to read can have a wider scope of its own
            for (String r : person.roles()) {
                if (e.scopes().containsKey(r) && Definition.all().roles().get(r).includes().stream().anyMatch(e.access().get("read")::contains)) roles.add(r);
            }
        }
        Sql any = new Sql("(1 = 0");
        for (String role : roles) {
            any.add(" OR (1 = 1");
            String scope = e.scopes().getOrDefault(role, "all");
            if (scope.equals("own")) any.add(" AND sys_owner = ?", person.id());
            else if (!scope.equals("all")) any.add(" AND ").add(in("sys_org", person.units(db, scope)));
            for (Definition.Condition c : e.filters().getOrDefault(role, List.of())) any.add(" AND ").add(condition(c));
            any.add(")");
        }
        if (operation.equals("read") && e.workflow() != null) { // whoever decides for somebody else must see what about
            any.add(" OR ").add(contains("sys_waiting", "|user:" + person.username() + "|"));
        }
        return any.add(")");
    }

    /** Records that wait for a decision of this person. */
    Sql waiting() {
        List<String> names = new ArrayList<>(List.of("user:" + person.username()));
        person.roles().forEach(r -> names.add("role:" + r));
        Sql any = new Sql("(1 = 0");
        for (String n : names) any.add(" OR ").add(contains("sys_waiting", "|" + n + "|"));
        return any.add(")");
    }
}
