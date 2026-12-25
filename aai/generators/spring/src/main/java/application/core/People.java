package application.core;

import application.core.Database.Sql;
import application.rules.BusinessRules;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** Accounts, roles and units. Only an administrator; and nobody changes the own rights. */
public final class People {
    private final Database db;
    private final Person person;

    public People(Database db, Person person) {
        this.db = db;
        this.person = person;
    }

    private void admin() {
        if (!person.admin()) throw ApiError.forbidden();
    }

    private static String text(Map<String, Object> in, String name) {
        return in.get(name) == null ? "" : in.get(name).toString().trim();
    }

    private static Long id(Object v) {
        return v instanceof Number n ? (Long) n.longValue() : null;
    }

    private void audited(String what, long id, String action, Map<String, Object> changes) {
        db.run("INSERT INTO sys_audit (at, username, entity, record_id, action, changes) VALUES (?, ?, ?, ?, ?, ?)", Definition.now(), person.username(), what, id, action,
                Records.json(changes));
    }

    private static String until(Object v) {
        try {
            return BusinessRules.canonical("datetime", v);
        } catch (IllegalArgumentException | java.time.DateTimeException e) {
            return "";
        }
    }

    public List<Map<String, Object>> users() {
        admin();
        List<Map<String, Object>> out = new ArrayList<>();
        List<Map<String, Object>> roles = db.rows("SELECT * FROM sys_user_roles ORDER BY id");
        for (Map<String, Object> u : db.rows("SELECT * FROM sys_users ORDER BY username")) {
            List<Map<String, Object>> own = new ArrayList<>();
            for (Map<String, Object> r : roles) {
                if (!Person.number(r.get("member")).equals(Person.number(u.get("id")))) continue;
                Map<String, Object> one = new LinkedHashMap<>();
                one.put("role", r.get("role"));
                one.put("until", Definition.iso(r.get("valid_until")));
                one.put("granted_by", r.get("granted_by"));
                own.add(one);
            }
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("id", u.get("id"));
            item.put("username", u.get("username"));
            item.put("name", u.get("name"));
            item.put("active", Person.yes(u.get("active")));
            item.put("admin", Person.yes(u.get("admin")));
            item.put("org", u.get("org"));
            item.put("roles", own);
            out.add(item);
        }
        return out;
    }

    public List<Map<String, Object>> save(Long id, Map<String, Object> in) {
        admin();
        if (id != null && id == person.id()) throw ApiError.forbidden("Another administrator must change your account.");
        String username = text(in, "username").toLowerCase(Locale.ROOT);
        String name = text(in, "name");
        Map<String, String> errors = new LinkedHashMap<>();
        if (id == null && (!username.matches("[a-z0-9][a-z0-9._-]{1,59}") || db.row("SELECT id FROM sys_users WHERE username = ?", username) != null)) {
            errors.put("username", "invalid");
        }
        if (name.isEmpty() || name.length() > 120) errors.put("name", "required");
        if (in.get("org") != null && (id(in.get("org")) == null || db.row("SELECT id FROM sys_org WHERE id = ?", in.get("org")) == null)) errors.put("org", "not_found");
        Map<String, String> roles = new LinkedHashMap<>();
        for (Object given : in.get("roles") instanceof List<?> l ? l : List.of()) {
            Map<?, ?> r = given instanceof Map<?, ?> m ? m : Map.of();
            String role = String.valueOf(r.get("role"));
            String until = until(r.get("until"));
            if (!Definition.all().roles().containsKey(role)) errors.put("roles", "unknown");
            else if ("".equals(until)) errors.put("roles", "invalid");
            else roles.put(role, until);
        }
        if (!errors.isEmpty()) throw ApiError.invalid(errors);
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("name", name);
        row.put("org", id(in.get("org")));
        row.put("active", !Boolean.FALSE.equals(in.get("active")));
        row.put("admin", Boolean.TRUE.equals(in.get("admin")));
        Map<String, Object> told = new LinkedHashMap<>(row);
        String password = in.get("password") == null ? "" : in.get("password").toString();
        if (id == null || !password.isEmpty()) {
            Map<String, Object> old = id == null ? null : db.row("SELECT username FROM sys_users WHERE id = ?", id);
            if (id != null && old == null) throw ApiError.notFound();
            Auth.good(password, old == null ? username : (String) old.get("username"));
            row.put("password", Auth.hash(password));
            row.put("must_change", !Boolean.FALSE.equals(in.get("must_change")));
        }
        db.transaction(() -> {
            long member;
            if (id == null) {
                row.put("username", username);
                member = db.insert("sys_users", row);
            } else {
                member = id;
                List<Object> values = new ArrayList<>(row.values());
                values.add(id);
                if (db.run(new Sql("UPDATE sys_users SET ").names(row.keySet(), " = ?").add(" WHERE id = ?", values.toArray())) != 1) {
                    throw ApiError.notFound();
                }
                db.run("DELETE FROM sys_user_roles WHERE member = ?", id);
                if (row.containsKey("password") || Boolean.FALSE.equals(row.get("active"))) db.run("DELETE FROM sys_sessions WHERE member = ?", id);
            }
            roles.forEach((role, until) -> grant(member, role, until));
            told.put("roles", roles);
            audited("sys_users", member, id == null ? "create" : "update", told);
            return null;
        });
        return users();
    }

    private void grant(long member, String role, String until) {
        db.run("INSERT INTO sys_user_roles (member, role, valid_until, granted_by) VALUES (?, ?, ?, ?)", member, role, until == null ? null : Definition.db(until), person.username());
    }

    /** While somebody is away, another person has the same roles until a given time. */
    public Map<String, Object> substitute(String username, String given) {
        Map<String, Object> other = db.row("SELECT id FROM sys_users WHERE username = ? AND active = ?", username, true);
        String until = until(given);
        String now = Definition.iso(Definition.now());
        if (other == null || Person.number(other.get("id")) == person.id() || until == null || until.compareTo(now) <= 0
                || until.compareTo(Definition.iso(Definition.later(90L * 86400))) > 0) {
            throw new ApiError(422, "validation", "Name another person and a time within the next 90 days.", Map.of(other == null ? "username" : "until", "invalid"), List.of());
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("roles", person.own());
        out.put("until", until);
        db.transaction(() -> {
            person.own().forEach(role -> grant(Person.number(other.get("id")), role, until));
            audited("sys_users", Person.number(other.get("id")), "substitute", out);
            return null;
        });
        return out;
    }

    public List<Map<String, Object>> units() {
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> o : db.rows("SELECT * FROM sys_org ORDER BY code")) {
            Map<String, Object> item = new LinkedHashMap<>();
            for (String n : List.of("id", "kind", "code", "name", "name_ar", "parent")) item.put(n, o.get(n) == null && n.equals("name_ar") ? "" : o.get(n));
            out.add(item);
        }
        return out;
    }

    public List<Map<String, Object>> saveUnit(Long id, Map<String, Object> in) {
        admin();
        String kind = text(in, "kind");
        String code = text(in, "code");
        String name = text(in, "name");
        List<String> above = Map.of("company", List.of(""), "branch", List.of("company"), "department", List.of("company", "branch")).getOrDefault(kind, List.of());
        Map<String, Object> parent = in.get("parent") == null ? null : db.row("SELECT kind FROM sys_org WHERE id = ?", id(in.get("parent")));
        Map<String, String> errors = new LinkedHashMap<>();
        if (above.isEmpty()) errors.put("kind", "invalid");
        else if (!above.contains(in.get("parent") == null ? "" : parent == null ? "?" : (String) parent.get("kind"))) errors.put("parent", "invalid");
        if (code.isEmpty() || code.length() > 30 || db.row("SELECT id FROM sys_org WHERE code = ? AND id <> ?", code, id == null ? 0L : id) != null) errors.put("code", "invalid");
        if (name.isEmpty() || name.length() > 120) errors.put("name", "invalid");
        if (!errors.isEmpty()) throw ApiError.invalid(errors);
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("kind", kind);
        row.put("code", code);
        row.put("name", name);
        row.put("name_ar", in.get("name_ar"));
        row.put("parent", id(in.get("parent")));
        long made;
        if (id == null) {
            made = db.insert("sys_org", row);
        } else {
            made = id;
            if (db.run("UPDATE sys_org SET code = ?, name = ?, name_ar = ?, parent = ? WHERE id = ? AND kind = ?", code, name, in.get("name_ar"), row.get("parent"), id, kind) != 1) {
                throw new ApiError(422, "validation", "The kind of a unit stays.", Map.of("kind", "invalid"), List.of());
            }
        }
        audited("sys_org", made, "save", row);
        return units();
    }

    public Map<String, Object> audit(int page) {
        admin();
        List<Map<String, Object>> items = new ArrayList<>();
        for (Map<String, Object> a : db.rows("SELECT id, at, username, entity, record_id, action FROM sys_audit ORDER BY id DESC LIMIT 100 OFFSET ?", (Math.max(1, page) - 1) * 100L)) {
            Map<String, Object> item = new LinkedHashMap<>(a);
            item.put("at", Definition.iso(a.get("at")));
            items.add(item);
        }
        return Map.of("total", db.count(new Database.Sql("FROM sys_audit")), "items", items);
    }
}
