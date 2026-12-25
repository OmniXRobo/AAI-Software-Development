package application.core;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** What the user interface needs, with only the parts this person may use. */
public final class Meta {
    private Meta() { }

    /** A new map from pairs; unlike Map.of it keeps the order and permits null. */
    private static Map<String, Object> map(Object... pairs) {
        Map<String, Object> out = new LinkedHashMap<>();
        for (int i = 0; i < pairs.length; i += 2) out.put((String) pairs[i], pairs[i + 1]);
        return out;
    }

    public static Map<String, Object> of(Database db, Person person) {
        Definition all = Definition.all();
        Access access = new Access(db, person);
        Map<String, Object> entities = new LinkedHashMap<>();
        all.entities().forEach((name, e) -> {
            if (person.has(e.access().get("read"))) entities.put(name, entity(access, person, e));
        });
        List<Object> modules = new ArrayList<>();
        for (Definition.Module m : all.modules()) {
            List<String> seen = m.entities().stream().filter(entities::containsKey).toList();
            if (!seen.isEmpty()) modules.add(map("key", m.key(), "label", m.label(), "label_ar", m.labelAr(), "entities", seen));
        }
        Map<String, Object> reports = new LinkedHashMap<>();
        all.reports().forEach((key, r) -> {
            if (person.has(r.roles()) && entities.containsKey(r.entity())) {
                reports.put(key, map("label", r.label(), "label_ar", r.labelAr(), "entity", r.entity(), "group_by", r.groupBy(), "measure", r.measure(), "field", r.field(),
                        "chart", r.chart(), "dashboard", r.dashboard()));
            }
        });
        Map<String, Object> roles = new LinkedHashMap<>();
        if (person.admin()) all.roles().forEach((key, r) -> roles.put(key, map("label", r.label(), "label_ar", r.labelAr())));
        return map("name", all.name(), "name_ar", all.nameAr(), "languages", all.languages(), "currency", all.currency(), "timezone", all.timezone(),
                "person", map("id", person.id(), "username", person.username(), "name", person.name(), "admin", person.admin(), "must_change", person.mustChange(),
                        "org", person.org(), "roles", person.roles()),
                "roles", roles, "modules", modules, "entities", entities, "reports", reports);
    }

    private static Map<String, Object> entity(Access access, Person person, Definition.Entity e) {
        Map<String, Object> fields = new LinkedHashMap<>();
        e.fields().forEach((n, f) -> {
            if (!access.readable(f)) return;
            fields.put(n, map("type", f.type(), "label", f.label(), "label_ar", f.labelAr(), "help", f.help(), "help_ar", f.helpAr(), "required", f.required(),
                    "length", f.length(), "min", f.min(), "max", f.max(), "precision", f.precision(), "scale", f.scale(), "values", f.values(), "default", f.initial(),
                    "to", f.to(), "cascade", f.cascade(), "filter_by", f.filterBy(), "format", f.format(), "writable", access.writable(f)));
        });
        List<Object> sections = new ArrayList<>();
        for (Definition.Section s : e.screen().sections()) {
            List<String> seen = s.fields().stream().filter(fields::containsKey).toList();
            if (!seen.isEmpty()) sections.add(map("title", s.title(), "title_ar", s.titleAr(), "columns", s.columns(), "fields", seen));
        }
        Map<String, Object> can = new LinkedHashMap<>();
        e.access().forEach((op, roles) -> can.put(op, person.has(roles)));
        Map<String, Object> steps = new LinkedHashMap<>();
        if (e.workflow() != null) {
            e.workflow().transitions().forEach((n, t) -> steps.put(n, map("label", t.label(), "label_ar", t.labelAr(), "comment", t.comment(), "approvals", t.approvals())));
        }
        return map("label", e.label(), "label_ar", e.labelAr(), "plural", e.plural(), "plural_ar", e.pluralAr(), "number", e.number(), "attachments", e.attachments(),
                "children", e.children(), "title", e.title().stream().filter(fields::containsKey).toList(), "fields", fields, "can", can,
                "screen", map("columns", e.screen().columns().stream().filter(fields::containsKey).toList(), "sections", sections, "sort", e.screen().sort(),
                        "descending", e.screen().descending(), "hidden", e.screen().hidden()),
                "workflow", e.workflow() == null ? null : map("states", e.workflow().states(), "transitions", steps));
    }
}
