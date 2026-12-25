package application.core;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Who is signed in, with every role that counts now. {@code own}: roles without a time limit. */
public record Person(long id, String username, String name, boolean admin, boolean mustChange, Long org, List<String> roles, List<String> own) {
    static boolean yes(Object v) {
        return v instanceof Boolean b ? b : v instanceof Number n && n.intValue() != 0;
    }

    static Long number(Object v) {
        return v == null ? null : ((Number) v).longValue();
    }

    static Person load(Database db, long id) {
        Map<String, Object> u = db.row("SELECT * FROM sys_users WHERE id = ? AND active = ?", id, true);
        if (u == null) return null;
        Set<String> all = new LinkedHashSet<>();
        List<String> own = new ArrayList<>();
        for (Map<String, Object> r : db.rows("SELECT * FROM sys_user_roles WHERE member = ? ORDER BY id", id)) {
            Definition.Role known = Definition.all().roles().get((String) r.get("role"));
            String until = Definition.iso(r.get("valid_until"));
            if (known == null || (until != null && until.compareTo(Definition.iso(Definition.now())) <= 0)) continue;
            all.addAll(known.includes());
            if (until == null) own.add((String) r.get("role"));
        }
        return new Person(id, (String) u.get("username"), (String) u.get("name"), yes(u.get("admin")), yes(u.get("must_change")), number(u.get("org")), List.copyOf(all), own);
    }

    public boolean has(List<String> permitted) {
        return permitted.contains("*") || permitted.stream().anyMatch(roles::contains);
    }

    /** The units of the given kind to which this person belongs, with everything below. */
    List<Long> units(Database db, String kind) {
        List<Map<String, Object>> rows = db.rows("SELECT id, kind, parent FROM sys_org");
        Long at = org;
        for (int i = 0; at != null && i < 20; i++) {
            Long here = at;
            Map<String, Object> unit = rows.stream().filter(r -> number(r.get("id")).equals(here)).findFirst().orElseThrow();
            if (unit.get("kind").equals(kind)) break;
            at = number(unit.get("parent"));
        }
        List<Long> out = new ArrayList<>();
        if (at != null) out.add(at);
        for (int i = 0; i < out.size(); i++) {
            for (Map<String, Object> r : rows) {
                if (out.get(i).equals(number(r.get("parent"))) && !out.contains(number(r.get("id")))) out.add(number(r.get("id")));
            }
        }
        return out;
    }
}
