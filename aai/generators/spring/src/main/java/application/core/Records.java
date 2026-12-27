package application.core;

import application.core.Database.Sql;
import application.core.Definition.Entity;
import application.core.Definition.Field;
import application.custom.Hooks;
import application.rules.BusinessRules;
import application.rules.RuleBook;
import application.rules.WorkflowEngine;
import tools.jackson.core.JacksonException;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.TreeMap;
import java.util.function.Supplier;
import org.springframework.dao.DataAccessException;
import org.springframework.stereotype.Component;

/** Reads and changes the records of every entity. Every change goes through here: permission, checks, rules, totals and audit in one transaction. */
public final class Records {
    private static final Map<String, String> KIND = Map.of("integer", "number", "decimal", "number", "text", "text", "boolean", "boolean", "date", "date",
            "datetime", "datetime", "reference", "number");
    private static final Map<String, String> SAID = Map.of("unknown", "This action does not exist.", "waiting", "The record waits for an approval.",
            "wrong_state", "Not possible in this state.", "not_permitted", "Your role does not permit this.", "same_person", "Another person must do this.",
            "comment", "Write a comment.", "condition", "The condition for this step is not met.", "input", "A needed value is missing.",
            "nothing_pending", "Nothing waits for an approval.", "already", "You have already approved.");

    private final Database db;
    private final Files files;
    private final Person person;
    private final Access access;
    private final Map<String, Map<Long, String>> titles = new TreeMap<>();
    /** The names of records that are part of another title. */
    private final Map<String, String> parts = new TreeMap<>();

    public Records(Database db, Files files, Person person) {
        this.db = db;
        this.files = files;
        this.person = person;
        this.access = new Access(db, person);
    }

    // --- values --------------------------------------------------------------------------------------------------------------
    /** A value as the application keeps it: decimals as text without rounding, times as 2026-12-24T09:30:00. */
    static Object value(Field f, Object v) {
        if (v == null || v.equals("")) return null;
        if (f.type().equals("boolean") && !(v instanceof String)) return Person.yes(v);
        Object given = f.type().equals("text") && !(v instanceof Map) && !(v instanceof List) ? v.toString()
                : f.type().equals("datetime") ? Definition.iso(v) : f.type().equals("date") ? v.toString() : v;
        String text;
        try {
            text = BusinessRules.canonical(KIND.get(f.type()), given);
        } catch (java.time.DateTimeException e) {
            throw new IllegalArgumentException(f.type(), e);
        }
        switch (f.type()) {
            case "boolean":
                return text.equals("true");
            case "integer", "reference":
                if (v instanceof Boolean || !text.matches("-?[0-9]{1,18}")) throw new IllegalArgumentException("integer");
                return Long.valueOf(text);
            case "decimal":
                if (v instanceof Boolean) throw new IllegalArgumentException("decimal");
                return text;
            default:
                return text;
        }
    }

    private static String wrong(Field f, Object v) {
        if (v == null) return f.required() ? "required" : "";
        if (!f.values().isEmpty() && f.values().stream().noneMatch(x -> v.equals(value(f, x.value())))) return "not_allowed";
        if (f.type().equals("text")) {
            String s = (String) v;
            int length = s.codePointCount(0, s.length());
            if (s.chars().anyMatch(c -> c < 32 && c != 9 && c != 10 && c != 13)) return "invalid";
            return f.length() > 0 && length > f.length() ? "too_long" : f.min() != null && length < ((Number) f.min()).intValue() ? "too_short" : "";
        }
        if (f.type().equals("decimal")) {
            BigDecimal n = new BigDecimal((String) v);
            if (n.scale() > f.scale() || n.precision() - n.scale() > f.precision() - f.scale()) return "invalid";
        }
        if (f.type().equals("integer") || f.type().equals("decimal")) {
            BigDecimal n = new BigDecimal(v.toString());
            if (f.min() != null && n.compareTo(new BigDecimal(f.min().toString())) < 0) return "too_small";
            if (f.max() != null && n.compareTo(new BigDecimal(f.max().toString())) > 0) return "too_large";
        }
        return "";
    }

    static String json(Object v) {
        try {
            return Definition.JSON.writeValueAsString(v);
        } catch (JacksonException e) {
            throw new IllegalStateException(e);
        }
    }

    // --- reading -------------------------------------------------------------------------------------------------------------
    private Sql visible(String entity, String operation) {
        access.require(Definition.entity(entity).access().get(operation));
        return new Sql(" FROM ").name(entity).add(" WHERE ").add(access.limit(entity, operation));
    }

    private Map<String, Object> plainRow(String entity, long id, boolean lock) {
        Definition.entity(entity);
        return db.row(new Sql("SELECT * FROM ").name(entity).add(" WHERE id = ?", id).add(lock ? db.lock() : ""));
    }

    private boolean may(String entity, long id, String operation) {
        return db.count(new Sql("FROM ").name(entity).add(" WHERE id = ? AND ", id).add(access.limit(entity, operation))) > 0;
    }

    private Map<String, Object> row(String entity, long id, String operation, boolean lock) {
        Entity e = Definition.entity(entity);
        if (!operation.equals("read") && !person.has(e.access().get(operation))) throw ApiError.forbidden();
        List<Map<String, Object>> found = db.rows(new Sql("SELECT * FROM ").name(entity).add(" WHERE id = ? AND ", id).add(access.limit(entity, operation))
                .add(lock ? db.lock() : ""));
        if (!found.isEmpty()) return found.get(0);
        if (!operation.equals("read") && may(entity, id, "read")) throw ApiError.forbidden("You may see this record but not change it.");
        throw ApiError.notFound();
    }

    private Sql filter(String entity, List<?> conditions) {
        Entity e = Definition.entity(entity);
        Sql out = new Sql("");
        for (Object given : conditions) {
            Map<?, ?> c = given instanceof Map<?, ?> m ? m : Map.of();
            String name = String.valueOf(c.get("field"));
            String op = String.valueOf(c.get("op"));
            Field f = e.fields().get(name);
            boolean state = name.equals("sys_state") && e.workflow() != null;
            if ((f == null && !state) || !List.of("=", "!=", "<", "<=", ">", ">=", "in", "is_empty", "is_not_empty", "contains").contains(op)) {
                throw new ApiError(400, "filter", "This filter is not known.");
            }
            if (f != null && !access.readable(f)) throw ApiError.forbidden("You may not see this field.");
            Object value = c.get("value");
            if (op.equals("contains")) {
                out.add(" AND ").add(Access.contains(name, String.valueOf(value)));
                continue;
            }
            try {
                if (op.equals("in")) {
                    List<Object> list = new ArrayList<>();
                    for (Object v : value instanceof List<?> l ? l : List.of()) list.add(f == null ? String.valueOf(v) : stored(f, value(f, v)));
                    value = list;
                } else if (f != null) {
                    value = stored(f, value(f, value));
                }
            } catch (IllegalArgumentException x) {
                throw new ApiError(400, "filter", "The value of this filter is not valid.");
            }
            out.add(" AND ").add(access.condition(new Definition.Condition(name, op, value, null)));
        }
        return out;
    }

    private static Object stored(Field f, Object v) {
        return f.type().equals("datetime") && v != null ? Definition.db((String) v) : v;
    }

    /** What a person asks for: filter, search text and order. */
    public record Ask(List<?> filter, String q, String sort, String dir, int page, int size) { }

    private Sql asked(String entity, Ask ask) {
        Entity e = Definition.entity(entity);
        Sql out = visible(entity, "read").add(filter(entity, ask.filter()));
        String text = ask.q().trim();
        if (!text.isEmpty()) {
            out.add(" AND (1 = 0");
            e.fields().forEach((n, f) -> {
                if (f.type().equals("text") && access.readable(f)) out.add(" OR ").add(Access.contains(n, text));
            });
            if (!e.number().isEmpty()) out.add(" OR ").add(Access.contains("sys_number", text));
            out.add(")");
        }
        return out;
    }

    private String order(String entity, Ask ask) {
        Entity e = Definition.entity(entity);
        String sort = ask.sort().isEmpty() ? e.screen().sort() : ask.sort();
        String down = (ask.dir().isEmpty() ? e.screen().descending() : ask.dir().equals("desc")) ? " DESC" : " ASC";
        if (!sort.isEmpty() && !List.of("id", "sys_state", "sys_number", "sys_updated_at").contains(sort)
                && !(e.fields().containsKey(sort) && access.readable(e.fields().get(sort)))) {
            throw new ApiError(400, "sort", "It is not possible to sort by this field.");
        }
        boolean plain = sort.isEmpty() || sort.equals("id") || (sort.equals("sys_number") && e.number().isEmpty());
        return " ORDER BY " + (plain ? "" : sort + down + ", ") + "id" + down;
    }

    public Map<String, Object> list(String entity, Ask ask) {
        int size = Math.max(1, Math.min(200, ask.size()));
        int page = Math.max(1, ask.page());
        Sql from = asked(entity, ask);
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("items", shown(entity, db.rows(new Sql("SELECT *").add(from).add(order(entity, ask)).add(" LIMIT ? OFFSET ?", size, (long) (page - 1) * size))));
        out.put("total", db.count(from));
        out.put("page", page);
        out.put("size", size);
        return out;
    }

    private List<Map<String, Object>> shown(String entity, List<Map<String, Object>> rows) {
        Entity e = Definition.entity(entity);
        e.fields().forEach((n, f) -> {
            if (f.type().equals("reference") && access.readable(f)) title(f.to(), rows.stream().map(r -> Person.number(r.get(n))).toList());
        });
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> r : rows) {
            Map<String, Object> values = new LinkedHashMap<>();
            Map<String, Object> labels = new LinkedHashMap<>();
            e.fields().forEach((n, f) -> {
                if (!access.readable(f)) return;
                values.put(n, value(f, r.get(n)));
                if (f.type().equals("reference") && values.get(n) != null) labels.put(n, titles.get(f.to()).getOrDefault((Long) values.get(n), ""));
            });
            Map<String, Object> item = head(r);
            item.put("updated_at", Definition.iso(r.get("sys_updated_at")));
            item.put("updated_by", r.get("sys_updated_by"));
            item.put("reverses", Person.number(r.get("sys_reverses")));
            item.put("values", values);
            item.put("labels", labels);
            out.add(item);
        }
        return out;
    }

    private static Map<String, Object> head(Map<String, Object> r) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("id", Person.number(r.get("id")));
        out.put("version", Person.number(r.get("sys_version")));
        out.put("number", Objects.requireNonNullElse(r.get("sys_number"), ""));
        out.put("state", Objects.requireNonNullElse(r.get("sys_state"), ""));
        return out;
    }

    /** The titles of records others refer to. Only the title: a reference that a person may read shows its name. */
    private void title(String entity, List<Long> ids) {
        Map<Long, String> known = titles.computeIfAbsent(entity, k -> new TreeMap<>());
        List<Long> fresh = ids.stream().filter(i -> i != null && !known.containsKey(i)).distinct().toList();
        if (fresh.isEmpty()) return;
        for (Map<String, Object> r : db.rows(new Sql("SELECT * FROM ").name(entity).add(" WHERE ").add(Access.in("id", fresh)))) {
            known.put(Person.number(r.get("id")), named(entity, r));
        }
    }

    private String named(String entity, Map<String, Object> r) {
        return named(entity, r, true);
    }

    /** A reference in the title gives the name of its record, but not again of those behind it. */
    private String named(String entity, Map<String, Object> r, boolean deep) {
        Entity e = Definition.entity(entity);
        List<String> all = new ArrayList<>();
        if (r.get("sys_number") != null) all.add((String) r.get("sys_number"));
        for (String n : e.title()) {
            Field f = e.fields().get(n);
            Object v = access.readable(f) ? value(f, r.get(n)) : null;
            if (v != null && f.type().equals("reference")) {
                String key = f.to() + " " + v;
                if (deep && !parts.containsKey(key)) {
                    Map<String, Object> to = plainRow(f.to(), (Long) v, false);
                    parts.put(key, to == null ? "" : named(f.to(), to, false));
                }
                v = deep ? parts.get(key) : null;
            }
            if (v != null) all.add(v.toString());
        }
        return all.isEmpty() ? "#" + r.get("id") : String.join(" ", all);
    }

    public Map<String, Object> get(String entity, long id) {
        Map<String, Object> r = row(entity, id, "read", false);
        Entity e = Definition.entity(entity);
        boolean open = !locked(entity, r);
        WorkflowEngine.Rec flow = flow(r);
        Map<String, Object> can = new LinkedHashMap<>();
        for (String op : List.of("update", "delete")) can.put(op, open && person.has(e.access().get(op)) && may(entity, id, op));
        can.put("actions", actions(entity, r));
        can.put("reverse", reversible(entity, r));
        Map<String, Object> out = shown(entity, List.of(r)).get(0);
        out.put("can", can);
        out.put("pending", flow == null ? null : flow.pending());
        out.put("history", flow == null ? List.of() : flow.history());
        return out;
    }

    /** The record after an own change. Whoever may not see it any more, such as a substitute after the decision, learns only its state. */
    private Map<String, Object> after(String entity, long id, List<BusinessRules.Reason> warnings) {
        Map<String, Object> out;
        if (may(entity, id, "read")) {
            out = get(entity, id);
        } else {
            out = head(plainRow(entity, id, false));
            out.put("hidden", true);
        }
        out.put("warnings", warnings);
        return out;
    }

    private static WorkflowEngine.Rec flow(Map<String, Object> r) {
        if (r.get("sys_flow") == null) return null;
        try {
            return Definition.JSON.readValue((String) r.get("sys_flow"), WorkflowEngine.Rec.class);
        } catch (JacksonException e) {
            throw new IllegalStateException(e);
        }
    }

    private static boolean locked(String entity, Map<String, Object> r) {
        WorkflowEngine.Rec flow = flow(r);
        return r.get("sys_reverses") != null || (flow != null && flow.pending() != null)
                || (r.get("sys_state") != null && Definition.entity(entity).lockedStates().contains((String) r.get("sys_state")));
    }

    /** What this person can do next. A condition is only tested when the action is tried. */
    private List<String> actions(String entity, Map<String, Object> r) {
        Entity e = Definition.entity(entity);
        WorkflowEngine.Rec flow = flow(r);
        if (flow == null || r.get("sys_reverses") != null) return List.of();
        if (flow.pending() != null) {
            if (flow.pending().by().equals(person.username())) return List.of("withdraw");
            List<String> waits = Arrays.asList(String.valueOf(r.get("sys_waiting")).split("\\|"));
            boolean mine = waits.contains("user:" + person.username()) || person.roles().stream().anyMatch(x -> waits.contains("role:" + x));
            return mine ? List.of("approve", "reject", "delegate") : List.of();
        }
        return e.workflow().transitions().entrySet().stream().filter(t -> t.getValue().from().contains(flow.state()) && person.has(t.getValue().roles()))
                .map(Map.Entry::getKey).toList();
    }

    // --- choices, reports and work -------------------------------------------------------------------------------------------
    /** The choices of a reference field. Fields it depends on must have a value first. */
    public List<Map<String, Object>> options(String entity, String field, Map<?, ?> parents, String text) {
        Entity e = Definition.entity(entity);
        Field f = e.fields().get(field);
        if (f == null || !f.type().equals("reference") || !access.readable(f)) throw ApiError.notFound();
        List<String> roles = new ArrayList<>(e.access().get("read"));
        roles.addAll(e.access().get("create"));
        roles.addAll(e.access().get("update"));
        access.require(roles);
        Entity to = Definition.entity(f.to());
        Sql q = new Sql("SELECT *").add(visible(f.to(), "read"));
        for (Map.Entry<String, String> x : f.filterBy().entrySet()) {
            String parent = String.valueOf(parents.get(x.getKey()));
            if (!parent.matches("[0-9]{1,18}")) return List.of();
            q.add(" AND " + x.getValue() + " = ?", Long.valueOf(parent));
        }
        for (Definition.Condition c : f.choices()) q.add(" AND ").add(access.condition(c));
        if (!text.isBlank()) {
            q.add(" AND (1 = 0");
            if (!to.number().isEmpty()) q.add(" OR ").add(Access.contains("sys_number", text.trim()));
            for (String n : to.title()) {
                if (to.fields().get(n).type().equals("text") && access.readable(to.fields().get(n))) q.add(" OR ").add(Access.contains(n, text.trim()));
            }
            q.add(")");
        }
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> r : db.rows(q.add(" ORDER BY " + (f.sort().isEmpty() ? to.title().get(0) : f.sort()) + (f.descending() ? " DESC" : "") + ", id LIMIT 100"))) out.add(Map.of("id", r.get("id"), "label", named(f.to(), r)));
        return out;
    }

    private static String amount(Object v) {
        if (v == null) return "0";
        BigDecimal n = new BigDecimal(v.toString());
        return BusinessRules.canonical("number", (v instanceof Double || n.scale() > 12 ? n.setScale(4, RoundingMode.HALF_UP) : n).toPlainString());
    }

    public Map<String, Object> report(String key) {
        Definition.Report r = Definition.all().reports().get(key);
        if (r == null) throw ApiError.notFound();
        access.require(r.roles());
        Entity e = Definition.entity(r.entity());
        for (String n : List.of(r.groupBy(), r.field())) {
            if (!n.isEmpty() && !n.equals("sys_state") && !access.readable(e.fields().get(n))) throw ApiError.forbidden("You may not see a field of this report.");
        }
        Sql from = visible(r.entity(), "read");
        for (Definition.Condition c : r.where()) from.add(" AND ").add(access.condition(c));
        String what = Map.of("count", "count", "sum", "sum", "average", "avg", "minimum", "min", "maximum", "max").get(r.measure())
                + "(" + (r.field().isEmpty() ? "*" : r.field()) + ") AS amount";
        List<Map<String, Object>> rows = new ArrayList<>();
        if (r.groupBy().isEmpty()) {
            rows.add(line(null, "", db.rows(new Sql("SELECT " + what).add(from)).get(0).get("amount")));
        } else {
            List<Map<String, Object>> found = db.rows(new Sql("SELECT " + r.groupBy() + " AS part, " + what).add(from)
                    .add(" GROUP BY " + r.groupBy() + " ORDER BY " + r.groupBy() + " LIMIT 500"));
            Field f = e.fields().get(r.groupBy());
            boolean link = f != null && f.type().equals("reference");
            if (link) title(f.to(), found.stream().map(x -> Person.number(x.get("part"))).toList());
            for (Map<String, Object> x : found) {
                Object part = f == null ? x.get("part") : value(f, x.get("part"));
                rows.add(line(part, part == null ? "" : link ? titles.get(f.to()).getOrDefault((Long) part, "") : part.toString(), x.get("amount")));
            }
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("key", key);
        out.put("rows", rows);
        return out;
    }

    private static Map<String, Object> line(Object group, String label, Object amount) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("group", group);
        out.put("label", label);
        out.put("value", amount(amount));
        return out;
    }

    /** Records that wait for a decision of this person. */
    public List<Map<String, Object>> tasks() {
        List<Map<String, Object>> out = new ArrayList<>();
        Definition.all().entities().forEach((name, e) -> {
            if (e.workflow() == null) return;
            Sql q = new Sql("SELECT * FROM ").name(name).add(" WHERE sys_waiting IS NOT NULL AND ").add(access.waiting()).add(" AND ").add(access.limit(name, "read"));
            for (Map<String, Object> r : db.rows(q.add(" ORDER BY id LIMIT 100"))) {
                WorkflowEngine.Pending p = flow(r).pending();
                if (p.by().equals(person.username())) continue;
                Map<String, Object> task = new LinkedHashMap<>();
                task.put("entity", name);
                task.put("id", r.get("id"));
                task.put("title", named(name, r));
                task.put("action", p.action());
                task.put("by", p.by());
                task.put("since", p.at());
                out.add(task);
            }
        });
        return out;
    }

    public List<Map<String, Object>> audit(String entity, long id) {
        row(entity, id, "read", false);
        Entity e = Definition.entity(entity);
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> a : db.rows("SELECT * FROM sys_audit WHERE entity = ? AND record_id = ? ORDER BY id DESC LIMIT 500", entity, id)) {
            Map<String, Object> changes;
            try {
                changes = Definition.JSON.readerForMapOf(Object.class).readValue((String) a.get("changes"));
            } catch (JacksonException x) {
                throw new IllegalStateException(x);
            }
            changes.keySet().removeIf(n -> e.fields().containsKey(n) && !access.readable(e.fields().get(n)));
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("at", Definition.iso(a.get("at")));
            item.put("username", a.get("username"));
            item.put("action", a.get("action"));
            item.put("changes", changes);
            out.add(item);
        }
        return out;
    }

    // --- changing ------------------------------------------------------------------------------------------------------------
    private record Checked(Map<String, Object> row, List<BusinessRules.Reason> warnings) { }

    public Map<String, Object> create(String entity, Map<String, Object> input) {
        access.require(Definition.entity(entity).access().get("create"));
        return guarded(() -> {
            List<BusinessRules.Reason> warnings = new ArrayList<>();
            return after(entity, insert(entity, input, warnings), warnings);
        });
    }

    private long insert(String entity, Map<String, Object> input, List<BusinessRules.Reason> warnings) {
        Entity e = Definition.entity(entity);
        Map<String, Object> row = new LinkedHashMap<>();
        e.fields().forEach((n, f) -> row.put(n, value(f, f.initial())));
        Checked checked = checked(entity, row, input, null, "create");
        warnings.addAll(checked.warnings());
        Map<String, Object> made = new LinkedHashMap<>(checked.row());
        Long org = person.org();
        for (Map.Entry<String, Field> x : e.fields().entrySet()) { // a line belongs to whoever has the record above it
            if (!x.getValue().cascade() || made.get(x.getKey()) == null) continue;
            Map<String, Object> above = row(x.getValue().to(), (Long) made.get(x.getKey()), "update", true);
            if (locked(x.getValue().to(), above)) throw new ApiError(409, "locked", "The record above is closed for changes.");
            org = Person.number(above.get("sys_org"));
        }
        String now = Definition.now();
        system(made, person.id(), org, now);
        if (!e.number().isEmpty()) made.put("sys_number", number(e.number()));
        WorkflowEngine flow = RuleBook.workflow(entity);
        if (flow != null) place(made, flow.start(person.username(), Definition.iso(now)), flow);
        long id = db.insert(entity, database(entity, made));
        done(entity, id, "create", Map.of(), made, "");
        return id;
    }

    private void system(Map<String, Object> row, long owner, Long org, String now) {
        row.put("sys_version", 1);
        row.put("sys_owner", owner);
        row.put("sys_org", org);
        row.put("sys_created_at", now);
        row.put("sys_updated_at", now);
        row.put("sys_updated_by", person.username());
    }

    public Map<String, Object> update(String entity, long id, long version, Map<String, Object> input) {
        return guarded(() -> {
            Map<String, Object> before = plain(entity, open(entity, id, version, "update"));
            Checked checked = checked(entity, before, input, id, "update");
            store(entity, id, checked.row(), version);
            done(entity, id, "update", before, checked.row(), "");
            return after(entity, id, checked.warnings());
        });
    }

    public void delete(String entity, long id, long version) {
        guarded(() -> {
            Map<String, Object> before = plain(entity, open(entity, id, version, "delete"));
            judge(entity, before, "delete", false);
            for (Definition.Child c : Definition.entity(entity).children()) {
                for (Map<String, Object> child : db.rows(new Sql("SELECT id FROM ").name(c.entity()).add(" WHERE ").name(c.field()).add(" = ?", id))) {
                    audited(c.entity(), Person.number(child.get("id")), "delete", Map.of("with", Arrays.asList(null, entity + " " + id)));
                }
            }
            db.run(new Sql("DELETE FROM ").name(entity).add(" WHERE id = ?", id));
            done(entity, id, "delete", before, Map.of(), "");
            return null;
        });
    }

    private static ApiError conflict() {
        return new ApiError(409, "conflict", "Somebody else has changed this record. Open it again.");
    }

    private static ApiError closed() {
        return new ApiError(409, "locked", "This record is closed for changes.");
    }

    private Map<String, Object> open(String entity, long id, long version, String operation) {
        Map<String, Object> r = row(entity, id, operation, true);
        if (Person.number(r.get("sys_version")) != version) throw conflict();
        Definition.entity(entity).fields().forEach((n, f) -> {
            if (f.cascade() && r.get(n) != null && locked(f.to(), plainRow(f.to(), Person.number(r.get(n)), true))) throw closed();
        });
        if (locked(entity, r)) throw closed();
        return r;
    }

    private static Map<String, Object> plain(String entity, Map<String, Object> r) {
        Map<String, Object> out = new LinkedHashMap<>();
        Definition.entity(entity).fields().forEach((n, f) -> out.put(n, value(f, r.get(n))));
        return out;
    }

    private static Map<String, Object> database(String entity, Map<String, Object> row) {
        Map<String, Object> out = new LinkedHashMap<>(row);
        Definition.entity(entity).fields().forEach((n, f) -> out.computeIfPresent(n, (k, v) -> stored(f, v)));
        return out;
    }

    private void store(String entity, long id, Map<String, Object> row, long version) {
        Map<String, Object> all = database(entity, row);
        all.put("sys_version", version + 1);
        all.put("sys_updated_at", Definition.now());
        all.put("sys_updated_by", person.username());
        if (write(db, entity, id, all, version) != 1) throw conflict();
    }

    private static int write(Database db, String entity, long id, Map<String, Object> row, long version) {
        Sql q = new Sql("UPDATE ").name(entity).add(" SET ");
        q.names(row.keySet(), " = ?").add("", row.values().toArray());
        return db.run(q.add(" WHERE id = ? AND sys_version = ?", id, version));
    }

    /** The record with the new input: every value checked, dependent lists compared, worked-out values filled in, rules asked. */
    private Checked checked(String entity, Map<String, Object> before, Map<String, Object> input, Long id, String trigger) {
        Entity e = Definition.entity(entity);
        Map<String, Object> given = new LinkedHashMap<>(before);
        Map<String, String> errors = new LinkedHashMap<>();
        input.forEach((n, v) -> {
            Field f = e.fields().get(n);
            if (f == null) {
                errors.put(n, "unknown");
            } else if (!access.writable(f)) {
                errors.put(n, "not_permitted");
            } else {
                try {
                    given.put(n, value(f, v));
                } catch (IllegalArgumentException x) {
                    errors.put(n, "invalid");
                }
            }
        });
        if (!errors.isEmpty()) throw ApiError.invalid(errors);
        Map<String, Object> row = new LinkedHashMap<>(Hooks.beforeSave(entity, worked(entity, given), person));
        boolean changed = !row.equals(before);
        e.fields().forEach((n, f) -> {
            String code = wrong(f, row.get(n));
            if (code.isEmpty() && f.type().equals("reference") && row.get(n) != null && (id == null || changed)) {
                code = choice(f, row, n, id != null && row.get(n).equals(before.get(n)));
            }
            if (!code.isEmpty()) errors.put(n, code);
        });
        List<List<String>> groups = new ArrayList<>(e.unique());
        e.fields().forEach((n, f) -> {
            if (f.unique()) groups.add(List.of(n));
        });
        for (List<String> group : errors.isEmpty() ? groups : List.<List<String>>of()) {
            if (group.stream().anyMatch(n -> row.get(n) == null)) continue;
            Sql q = new Sql("FROM ").name(entity).add(" WHERE id <> ?", id == null ? 0L : id);
            for (String n : group) q.add(" AND " + n + " = ?", stored(e.fields().get(n), row.get(n)));
            if (db.count(q) > 0) errors.put(group.get(group.size() - 1), "duplicate");
        }
        if (!errors.isEmpty()) throw ApiError.invalid(errors);
        BusinessRules.Result said = judge(entity, row, trigger, false);
        if (said != null) said.values().forEach((n, v) -> row.put(n, value(e.fields().get(n), v)));
        Map<String, Object> out = worked(entity, row);
        e.fields().forEach((n, f) -> {
            String code = wrong(f, out.get(n));
            if (!code.isEmpty()) errors.put(n, code);
        });
        if (!errors.isEmpty()) throw new ApiError(422, "validation", "A rule gives a value that is not valid.", errors, List.of());
        return new Checked(out, warnings(said));
    }

    private String choice(Field f, Map<String, Object> row, String name, boolean same) {
        Sql q = same ? new Sql("SELECT * FROM ").name(f.to()).add(" WHERE 1 = 1") : new Sql("SELECT *").add(visible(f.to(), "read"));
        if (!same) for (Definition.Condition c : f.choices()) q.add(" AND ").add(access.condition(c)); // a choice of earlier stays valid until it is changed
        List<Map<String, Object>> found = db.rows(q.add(" AND id = ?", row.get(name)));
        if (found.isEmpty()) return "not_found";
        for (Map.Entry<String, String> x : f.filterBy().entrySet()) {
            if (!Objects.equals(Person.number(found.get(0).get(x.getValue())), row.get(x.getKey()))) return "dependent";
        }
        return "";
    }

    private static Map<String, Object> worked(String entity, Map<String, Object> given) {
        Map<String, Object> row = new LinkedHashMap<>(given);
        Map<String, Field> fields = Definition.entity(entity).fields();
        for (int i = 0; i < fields.size(); i++) { // a value can be worked out from another one
            Map<String, Object> last = new LinkedHashMap<>(row);
            fields.forEach((n, f) -> {
                if (f.compute() == null) return;
                BigDecimal sum = null;
                for (String p : f.compute().fields()) {
                    if (row.get(p) == null) {
                        row.put(n, null);
                        return;
                    }
                    BigDecimal v = new BigDecimal(row.get(p).toString());
                    sum = sum == null ? v : switch (f.compute().op()) {
                        case "multiply" -> sum.multiply(v);
                        case "add" -> sum.add(v);
                        default -> sum.subtract(v);
                    };
                }
                row.put(n, value(f, rounded(sum, f.scale())));
            });
            if (row.equals(last)) break;
        }
        return row;
    }

    /** Half away from zero, as people round. */
    private static String rounded(BigDecimal n, int scale) {
        return n.setScale(scale, RoundingMode.HALF_UP).toPlainString();
    }

    private BusinessRules.Result judge(String entity, Map<String, Object> row, String trigger, boolean approved) {
        if (!Definition.entity(entity).rules()) return null;
        BusinessRules.Result r = RuleBook.decide(entity, facts(entity, row), trigger, person.roles(), Definition.today());
        if (r.outcome().equals("invalid_input")) throw new ApiError(422, "validation", "A rule needs more values.", Map.of(), r.problems());
        if (r.outcome().equals("deny") || (r.outcome().equals("require_approval") && !approved && !trigger.equals("create") && !trigger.equals("update"))) {
            String said = r.reasons().get(0).message();
            throw new ApiError(422, "rule", said.isEmpty() ? "A business rule does not permit this." : said, Map.of(),
                    r.reasons().stream().map(BusinessRules.Reason::message).toList());
        }
        return r;
    }

    private static List<BusinessRules.Reason> warnings(BusinessRules.Result r) {
        if (r == null) return List.of();
        List<BusinessRules.Reason> out = new ArrayList<>(r.warnings());
        if (r.outcome().equals("require_approval")) out.addAll(r.reasons());
        return out;
    }

    /** The values of the record, and those that rules read from the records it refers to. */
    private Map<String, Object> facts(String entity, Map<String, Object> row) {
        Entity e = Definition.entity(entity);
        Map<String, Object> out = new LinkedHashMap<>(row);
        Map<String, Map<String, Object>> found = new LinkedHashMap<>();
        e.sources().forEach((name, place) -> {
            String[] p = place.split("\\.");
            String to = e.fields().get(p[0]).to();
            if (row.get(p[0]) != null) found.computeIfAbsent(p[0], k -> plainRow(to, (Long) row.get(p[0]), false));
            out.put(name, found.get(p[0]) == null ? null : value(Definition.entity(to).fields().get(p[1]), found.get(p[0]).get(p[1])));
        });
        return out;
    }

    private String number(String series) {
        String name = series + "-" + Definition.today().substring(0, 4);
        db.run("INSERT INTO sys_numbers (series, last_number) VALUES (?, 0) ON CONFLICT DO NOTHING", name);
        db.run("UPDATE sys_numbers SET last_number = last_number + 1 WHERE series = ?", name);
        return String.format("%s-%05d", name, Person.number(db.row("SELECT last_number FROM sys_numbers WHERE series = ?", name).get("last_number")));
    }

    // --- workflow ------------------------------------------------------------------------------------------------------------
    private static void place(Map<String, Object> row, WorkflowEngine.Rec flow, WorkflowEngine workflow) {
        Set<String> names = new LinkedHashSet<>();
        WorkflowEngine.Pending p = flow.pending();
        if (p != null) {
            WorkflowEngine.Transition t = workflow.find(p.action());
            for (WorkflowEngine.Vote s : p.steps()) {
                if (s.given().size() >= s.need()) continue;
                names.add("role:" + s.role());
                s.delegates().forEach(d -> names.add("user:" + d));
                if (!t.parallel()) break;
            }
            if (p.escalated()) names.add("role:" + t.escalateTo());
        }
        row.put("sys_state", flow.state());
        row.put("sys_flow", json(flow));
        row.put("sys_waiting", names.isEmpty() ? null : "|" + String.join("|", names) + "|");
    }

    public Map<String, Object> act(String entity, long id, String action, long version, String comment, String to) {
        return guarded(() -> {
            Map<String, Object> r = row(entity, id, "read", true);
            WorkflowEngine workflow = RuleBook.workflow(entity);
            if (workflow == null) throw ApiError.notFound();
            if (Person.number(r.get("sys_version")) != version) throw conflict();
            if (r.get("sys_reverses") != null) throw closed();
            if (action.equals("delegate") && db.row("SELECT id FROM sys_users WHERE username = ? AND active = ?", to, true) == null) {
                throw new ApiError(422, "validation", "This person does not exist.", Map.of("to", "not_found"), List.of());
            }
            Entity e = Definition.entity(entity);
            Map<String, Object> values = plain(entity, r);
            String now = Definition.iso(Definition.now());
            WorkflowEngine.Rec flow = flow(r) == null ? workflow.start(person.username(), now) : flow(r);
            WorkflowEngine.Transition step = workflow.find(action);
            BusinessRules.Result said = step == null ? null : judge(entity, values, action, !step.steps().isEmpty());
            WorkflowEngine.Rec next;
            try {
                next = workflow.act(flow, action, person.username(), person.roles(), facts(entity, values), comment, now, to);
            } catch (WorkflowEngine.Refused x) {
                throw new ApiError(x.code.equals("not_permitted") || x.code.equals("same_person") ? 403 : 409, x.code, SAID.get(x.code));
            }
            Map<String, Object> set = new LinkedHashMap<>();
            if (said != null) said.values().forEach((n, v) -> set.put(n, value(e.fields().get(n), v)));
            Map<String, Object> after = new LinkedHashMap<>(values);
            after.putAll(set);
            after.put("sys_state", next.state());
            Map<String, Object> before = new LinkedHashMap<>(values);
            before.put("sys_state", flow.state());
            place(set, next, workflow);
            store(entity, id, set, version);
            done(entity, id, action, before, after, comment);
            return after(entity, id, warnings(said));
        });
    }

    private boolean reversible(String entity, Map<String, Object> r) {
        Definition.Reversal v = Definition.entity(entity).reversal();
        return v != null && v.states().contains(String.valueOf(r.get("sys_state"))) && r.get("sys_reverses") == null && person.has(v.roles())
                && db.row(new Sql("SELECT id FROM ").name(entity).add(" WHERE sys_reverses = ?", r.get("id"))) == null;
    }

    /** Corrects a posted record by a second one with the opposite amounts. The posted record itself never changes. */
    public Map<String, Object> reverse(String entity, long id, String comment) {
        return guarded(() -> {
            Map<String, Object> r = row(entity, id, "read", true);
            if (!reversible(entity, r)) throw new ApiError(409, "not_reversible", "This record cannot be reversed, or it is reversed already.");
            if (comment.isBlank()) throw new ApiError(409, "comment", SAID.get("comment"));
            Entity e = Definition.entity(entity);
            Map<String, Object> made = plain(entity, r);
            for (String n : e.reversal().negate()) {
                if (made.get(n) != null) made.put(n, value(e.fields().get(n), new BigDecimal(made.get(n).toString()).negate().toPlainString()));
            }
            system(made, person.id(), Person.number(r.get("sys_org")), Definition.now());
            made.put("sys_state", r.get("sys_state"));
            made.put("sys_reverses", id);
            if (!e.number().isEmpty()) made.put("sys_number", number(e.number()));
            long other = db.insert(entity, database(entity, made));
            done(entity, other, "reverse", Map.of(), made, comment);
            audited(entity, id, "reversed", Map.of("by", Arrays.asList(null, other)));
            return after(entity, other, List.of());
        });
    }

    /** What happens when nobody acts in time: escalations, time limits, old sessions. Runs regularly. */
    @Component
    public static class Jobs {
        private final Database db;

        Jobs(Database db) {
            this.db = db;
        }

        public int tick() {
            int[] count = {0};
            Definition.all().entities().forEach((name, e) -> {
                if (e.workflow() == null) return;
                WorkflowEngine workflow = RuleBook.workflow(name);
                // Only a record that waits for a decision or stands in a state with a time limit can move by itself.
                Sql moving = new Sql("SELECT id FROM ").name(name).add(" WHERE (sys_waiting IS NOT NULL");
                e.workflow().states().forEach((state, s) -> { if (s.hours() > 0) moving.add(" OR sys_state = ?", state); });
                for (Map<String, Object> one : db.rows(moving.add(") ORDER BY id"))) {
                    count[0] += db.transaction(() -> {
                        Map<String, Object> r = db.row(new Sql("SELECT * FROM ").name(name).add(" WHERE id = ?", one.get("id")).add(db.lock()));
                        if (r == null) return 0;
                        WorkflowEngine.Rec flow = flow(r);
                        String now = Definition.now();
                        WorkflowEngine.Rec next = workflow.tick(flow, Definition.iso(now));
                        if (next.history().size() == flow.history().size()) return 0;
                        Map<String, Object> set = new LinkedHashMap<>();
                        place(set, next, workflow);
                        long version = Person.number(r.get("sys_version"));
                        set.put("sys_version", version + 1);
                        set.put("sys_updated_at", now);
                        set.put("sys_updated_by", "system");
                        write(db, name, Person.number(r.get("id")), set, version);
                        db.run("INSERT INTO sys_audit (at, username, entity, record_id, action, changes) VALUES (?, 'system', ?, ?, ?, ?)", now, name, r.get("id"),
                                next.history().get(next.history().size() - 1).action(), json(Map.of("sys_state", List.of(flow.state(), next.state()))));
                        return 1;
                    });
                }
            });
            db.run("DELETE FROM sys_sessions WHERE expires < ?", Definition.now());
            db.run("DELETE FROM sys_requests WHERE at < ?", Definition.later(-7 * 86400));
            return count[0];
        }
    }

    // --- after a change ------------------------------------------------------------------------------------------------------
    private void done(String entity, long id, String action, Map<String, Object> before, Map<String, Object> after, String comment) {
        Entity e = Definition.entity(entity);
        Map<String, Object> changes = new LinkedHashMap<>();
        if (!comment.isEmpty()) changes.put("comment", Arrays.asList(null, comment));
        List<String> names = new ArrayList<>(List.of("sys_state"));
        names.addAll(e.fields().keySet());
        for (String n : names) if (!Objects.equals(before.get(n), after.get(n))) changes.put(n, Arrays.asList(before.get(n), after.get(n)));
        audited(entity, id, action, changes);
        for (Definition.Total t : e.totals()) {
            Set<Object> above = new LinkedHashSet<>(Arrays.asList(before.get(t.link()), after.get(t.link())));
            for (Object a : above) if (a != null) total(t.entity(), (Long) a);
        }
        for (Definition.Note note : Definition.all().notifications()) if (note.event().equals(entity + "." + action)) notify(note, entity, id);
        Hooks.afterSave(entity, id, action, person);
    }

    private void total(String entity, long id) {
        Map<String, Object> r = plainRow(entity, id, true);
        if (r == null) return;
        Entity e = Definition.entity(entity);
        Map<String, Object> before = plain(entity, r);
        Map<String, Object> sums = new LinkedHashMap<>(before);
        e.fields().forEach((n, f) -> {
            Definition.Rollup x = f.rollup();
            if (x == null) return;
            BigDecimal sum = BigDecimal.ZERO;
            for (Map<String, Object> line : db.rows("SELECT " + (x.fn().equals("sum") ? x.field() : "id") + " AS v FROM " + x.entity() + " WHERE " + x.link() + " = ?", id)) {
                sum = sum.add(x.fn().equals("count") ? BigDecimal.ONE : line.get("v") == null ? BigDecimal.ZERO : new BigDecimal(line.get("v").toString()));
            }
            sums.put(n, value(f, rounded(sum, f.scale())));
        });
        Map<String, Object> after = worked(entity, sums);
        if (after.equals(before)) return;
        after.forEach((n, v) -> {
            String code = wrong(e.fields().get(n), v);
            if (!code.isEmpty()) throw new ApiError(422, "validation", "The total of the record above would not be valid.", Map.of(n, code), List.of());
        });
        store(entity, id, after, Person.number(r.get("sys_version")));
        done(entity, id, "total", before, after, "");
    }

    private void audited(String entity, Long id, String action, Map<String, Object> changes) {
        db.run("INSERT INTO sys_audit (at, username, entity, record_id, action, changes) VALUES (?, ?, ?, ?, ?, ?)", Definition.now(), person.username(), entity, id,
                action, json(changes));
    }

    /** Everybody who has one of the roles and may see the record gets the message. */
    private void notify(Definition.Note note, String entity, long id) {
        for (Map<String, Object> u : db.rows("SELECT id FROM sys_users WHERE active = ?", true)) {
            Person other = Person.load(db, Person.number(u.get("id")));
            if (other == null || other.id() == person.id() || !other.has(note.roles())) continue;
            if (new Records(db, files, other).may(entity, id, "read")) {
                db.run("INSERT INTO sys_notes (member, at, entity, record_id, message, message_ar, seen) VALUES (?, ?, ?, ?, ?, ?, ?)", other.id(), Definition.now(),
                        entity, id, note.text(), note.textAr(), false);
            }
        }
    }

    private <T> T guarded(Supplier<T> job) {
        try {
            return db.transaction(job);
        } catch (DataAccessException e) {
            String broken = Database.broken(e);
            if (broken.equals("unique")) throw new ApiError(422, "validation", "The same record exists already.", Map.of(), List.of("duplicate"));
            if (broken.equals("reference")) throw new ApiError(409, "in_use", "Other records need this one, so it stays.");
            throw e;
        }
    }

    // --- tables as files -----------------------------------------------------------------------------------------------------
    public String export(String entity, Ask ask) {
        Entity e = Definition.entity(entity);
        List<String> names = e.fields().entrySet().stream().filter(x -> access.readable(x.getValue())).map(Map.Entry::getKey).toList();
        List<Object> first = new ArrayList<>(List.of("id"));
        if (!e.number().isEmpty()) first.add("number");
        if (e.workflow() != null) first.add("state");
        first.addAll(names);
        StringBuilder out = new StringBuilder(Csv.line(first));
        List<Map<String, Object>> rows = db.rows(new Sql("SELECT *").add(asked(entity, ask)).add(order(entity, ask)).add(" LIMIT 50000"));
        for (int from = 0; from < rows.size(); from += 500) {
            for (Map<String, Object> r : shown(entity, rows.subList(from, Math.min(rows.size(), from + 500)))) {
                List<Object> cells = new ArrayList<>(List.of(r.get("id")));
                if (!e.number().isEmpty()) cells.add(r.get("number"));
                if (e.workflow() != null) cells.add(r.get("state"));
                for (String n : names) cells.add(((Map<?, ?>) r.get(e.fields().get(n).type().equals("reference") ? "labels" : "values")).get(n));
                out.append(Csv.line(cells));
            }
        }
        audited(entity, null, "export", Map.of());
        return out.toString();
    }

    private static final class Undo extends RuntimeException { }

    /** All rows or none. A reference is given by its id or by its title. */
    public Map<String, Object> importAll(String entity, String csv, boolean trial) {
        Map<String, Field> fields = Definition.entity(entity).fields();
        access.require(Definition.entity(entity).access().get("create"));
        List<List<String>> rows = Csv.read(csv);
        List<String> names = rows.isEmpty() ? List.of() : rows.remove(0);
        if (rows.isEmpty() || rows.size() > 5000 || !fields.keySet().containsAll(names)) {
            throw new ApiError(422, "import", "The first line must have the names of fields, and 1 to 5000 lines must follow.");
        }
        List<Map<String, Object>> errors = new ArrayList<>();
        int done = rows.size();
        try {
            db.transaction(() -> {
                for (int i = 0; i < rows.size() && errors.size() < 100; i++) {
                    int line = i + 2;
                    List<String> cells = rows.get(i);
                    if (cells.size() != names.size()) {
                        errors.add(Map.of("line", line, "message", "The number of cells differs from the first line.", "fields", Map.of()));
                        continue;
                    }
                    try {
                        db.part(() -> {
                            Map<String, Object> input = new LinkedHashMap<>();
                            for (int n = 0; n < names.size(); n++) {
                                Field f = fields.get(names.get(n));
                                String v = cells.get(n);
                                input.put(names.get(n), f.type().equals("reference") && !v.isEmpty() && !v.matches("[0-9]+") ? byTitle(f.to(), v) : v);
                            }
                            return insert(entity, input, new ArrayList<>());
                        });
                    } catch (ApiError x) {
                        errors.add(Map.of("line", line, "message", x.getMessage(), "fields", x.fields));
                    }
                }
                if (trial || !errors.isEmpty()) throw new Undo();
                return null;
            });
        } catch (Undo x) {
            done = 0;
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("imported", done);
        out.put("lines", rows.size());
        out.put("errors", errors);
        return out;
    }

    private long byTitle(String entity, String title) {
        List<Map<String, Object>> found = db.rows(new Sql("SELECT id").add(visible(entity, "read"))
                .add(" AND " + Definition.entity(entity).title().get(0) + " = ? LIMIT 2", title));
        return found.size() == 1 ? Person.number(found.get(0).get("id")) : 0;
    }

    // --- attached files ------------------------------------------------------------------------------------------------------
    public List<Map<String, Object>> files(String entity, long id) {
        row(entity, id, "read", false);
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> f : db.rows("SELECT * FROM sys_files WHERE entity = ? AND record_id = ? ORDER BY name, version DESC", entity, id)) {
            Map<String, Object> item = new LinkedHashMap<>();
            for (String n : List.of("id", "name", "version", "bytes", "sha256", "username")) item.put(n, f.get(n));
            item.put("at", Definition.iso(f.get("at")));
            out.add(item);
        }
        return out;
    }

    /** A file with the same name becomes the next version; the earlier ones stay. */
    public List<Map<String, Object>> attach(String entity, long id, String name, byte[] content) {
        return guarded(() -> {
            row(entity, id, "update", true);
            if (!Definition.entity(entity).attachments()) throw ApiError.notFound();
            Files.check(name, content);
            String hash = files.keep(content);
            Object last = db.row("SELECT max(version) AS v FROM sys_files WHERE entity = ? AND record_id = ? AND name = ?", entity, id, name).get("v");
            long version = last == null ? 1 : Person.number(last) + 1;
            db.run("INSERT INTO sys_files (entity, record_id, name, version, bytes, sha256, username, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", entity, id, name, version,
                    content.length, hash, person.username(), Definition.now());
            audited(entity, id, "attach", Map.of("file", Arrays.asList(null, name + " (" + version + ")")));
            return files(entity, id);
        });
    }

    /** Name and content of one version. */
    public record Stored(String name, byte[] content) { }

    public Stored file(String entity, long id, long file) {
        row(entity, id, "read", false);
        Map<String, Object> f = db.row("SELECT * FROM sys_files WHERE id = ? AND entity = ? AND record_id = ?", file, entity, id);
        if (f == null) throw ApiError.notFound();
        return new Stored((String) f.get("name"), files.read((String) f.get("sha256")));
    }
}
