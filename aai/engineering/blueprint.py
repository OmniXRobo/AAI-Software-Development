"""The Enterprise Application Blueprint: one checked document that describes a whole application. No language model is involved.

It holds the approved data model, workflows and business rules together with everything else a generator needs: roles, labels in
English and Arabic, screens, who sees which records and fields, dependent lists, reports and notifications, and also requirements,
assumptions and the chosen technology. ``blueprint_schema.json`` gives the form; ``problems`` also checks what a schema cannot:
that every name exists and that nothing depends on itself.

Versions, approval and history are those of every engineering model (``store.py``, kind "blueprint")."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from . import datamodel, rules, schema_check, screen_layout, work_pages, workflow

SCHEMA = json.loads(Path(__file__).with_name("blueprint_schema.json").read_text(encoding="utf-8"))
KEY = "application"  # a project has one blueprint
OPERATIONS = datamodel.OPERATIONS
STATEMENTS = ("requirements", "assumptions", "risks", "security_requirements", "test_scenarios", "acceptance_criteria",
              "deployment_requirements", "documentation_requirements")
# A field of an entity that AAI itself adds to each table of a generated application.
SYSTEM = "sys_"


def problems(bp: Any) -> list[str]:
    """What is wrong, with the place. Empty: an application can be generated from it."""
    out = schema_check.problems(bp, SCHEMA)
    if out:
        return out
    out = [f"data_model.{p}" for p in datamodel.problems(bp["data_model"])]
    if out:
        return out
    entities = bp["data_model"]["entities"]
    roles = {r["key"] for r in bp["roles"]}
    out += [f"data_model.{n}: names that start with {SYSTEM} belong to AAI." for n in entities if n.startswith((SYSTEM, "app_"))]
    out += [f"data_model.{n}.{f}: names that start with {SYSTEM} belong to AAI." for n, e in entities.items() for f in e["fields"] if f.startswith(SYSTEM)]
    out += _twice("roles", [r["key"] for r in bp["roles"]]) + _twice("modules", [m["key"] for m in bp.get("modules", [])])
    out += _twice("reports", [r["key"] for r in bp.get("reports", [])])
    out += [f"{part}: {i} appears twice." for part in STATEMENTS for i in _doubles([s["id"] for s in bp.get(part, [])])]

    def known_roles(where: str, names: Any) -> None:
        out.extend(f"{where}: {r!r} is not one of the roles." for r in sorted(set(names) - roles - {"*"}))

    def known_fields(where: str, entity: str, names: Any) -> None:
        out.extend(f"{where}: {f!r} is not a field of {entity}." for f in sorted(set(names) - set(entities[entity]["fields"])))

    known_roles("roles.inherits", {i for r in bp["roles"] for i in r.get("inherits", [])})
    if loop := _circle({r["key"]: r.get("inherits", []) for r in bp["roles"]}):
        out.append(f"roles.inherits: {' -> '.join(loop)} goes in a circle.")
    for n, e in entities.items():
        known_roles(f"data_model.{n}.access", {r for rs in (e.get("access") or {}).values() for r in rs})
    placed = [n for m in bp.get("modules", []) for n in m["entities"]]
    out += [f"modules: {n!r} is not an entity." for n in sorted(set(placed) - set(entities))] + _twice("modules.entities", placed)
    out += [f"personas: {p['role']!r} is not one of the roles." for p in bp.get("personas", []) if p["role"] not in roles]
    for part in ("data_limits", "entities", "fields", "screens"):
        out += [f"{part}.{n}: is not an entity." for n in bp.get(part, {}) if n not in entities]
    for key, flow in bp.get("workflows", {}).items():
        wrong = workflow.problems(flow)
        out += [f"workflows.{key}.{p}" for p in wrong]
        if flow.get("entity") not in entities:
            out.append(f"workflows.{key}.entity: name the entity it belongs to.")
        elif not wrong:
            known_roles(f"workflows.{key}", workflow.roles_of(flow) + [r for t in flow["transitions"].values() for r in t.get("notify", [])])
            known_fields(f"workflows.{key}.inputs", flow["entity"], flow.get("inputs") or {})
            readers, have = (entities[flow["entity"]].get("access") or {}).get("read", []), inherited(bp) if not out else {}
            out += [f"workflows.{key}: the role {r} takes part but may not read {flow['entity']}." for r in sorted(set(workflow.roles_of(flow)) & set(have))
                    if "*" not in readers and not set(have[r]) & set(readers)]
    out += [f"workflows: {n} has more than one workflow." for n in _doubles([w.get("entity") for w in bp.get("workflows", {}).values()])]
    if out:
        return out
    for key, r in bp.get("business_rules", {}).items():
        out += [f"business_rules.{key}: {p}" for p in rules.problems(r["logic"])]
        if r["entity"] not in entities:
            out.append(f"business_rules.{key}.entity: {r['entity']!r} is not an entity.")
        elif not out:
            out += _rule_problems(key, r, entities, bp)
    if not out and bp.get("business_rules"):
        try:
            rules.ordered({k: r["logic"] for k, r in bp["business_rules"].items()})
        except rules.RuleError as e:
            out.append(f"business_rules: {e}")
    flows = {w["entity"]: w for w in bp.get("workflows", {}).values()}
    for n, x in bp.get("entities", {}).items():
        if n not in entities:
            continue
        known_roles(f"entities.{n}.attachment_roles", x.get("attachment_roles", []))
        known_fields(f"entities.{n}.title", n, [*x.get("title", []), *x.get("title_ar", [])])
        known_roles(f"entities.{n}.scopes", x.get("scopes", {}))
        known_roles(f"entities.{n}.filters", x.get("filters", {}))
        for conditions in x.get("filters", {}).values():
            out += _filter_problems(f"entities.{n}.filters", n, conditions, entities)
        states = set(flows.get(n, {}).get("states", {}))
        out += [f"entities.{n}.locked_states: {s!r} is not a state of its workflow." for s in x.get("locked_states", []) if s not in states]
        if v := x.get("reversal"):
            known_roles(f"entities.{n}.reversal", v["roles"])
            known_fields(f"entities.{n}.reversal", n, v["negate"])
            out += [f"entities.{n}.reversal: {s!r} is not a state of its workflow." for s in v["states"] if s not in states]
            out += [f"entities.{n}.reversal: {f} is not a number." for f in v["negate"]
                    if entities[n]["fields"].get(f, {}).get("type") not in (None, "integer", "decimal")]
        for b in x.get("bookings", []):
            out += _booking_problems(n, b, entities, flows)
            known_roles(f"entities.{n}.bookings.{b['resource']}.over", b.get("over", {}).get("roles", []))
        for kind, places in x.get("limits", {}).items():
            out += _limit_problems(n, kind, places, entities, bp.get("data_limits", {}))
        out += _work_problems(n, x, entities, flows, bp.get("settings", {}))
        if "person_days" in x:
            out += _person_days_problems(n, x["person_days"], entities, flows, bp.get("settings", {}))
    for n, fields in bp.get("fields", {}).items():
        if n in entities:
            known_fields(f"fields.{n}", n, fields)
            for f, x in fields.items():
                if f in entities[n]["fields"]:
                    out += _field_problems(n, f, x, entities)
                    known_roles(f"fields.{n}.{f}", x.get("read_roles", []) + x.get("write_roles", []))
            needs = {f: [*x.get("filter_by", {}), *x.get("compute", {}).get("fields", [])] for f, x in fields.items()}
            if loop := _circle(needs):
                out.append(f"fields.{n}: {' -> '.join(loop)} depends on itself.")
    out += screen_layout.problems(bp, _given, _filter_problems)
    out += [f"screens.{n}: whether {' -> '.join(loop)} is shown depends on itself." for n in entities if (loop := _circle(screen_layout.needs(bp, n)))]
    if loop := _circle({f"{n}.{f}": [f"{x['rollup']['entity']}.{x['rollup'].get('field', '')}"] for n, fs in bp.get("fields", {}).items()
                        for f, x in fs.items() if x.get("rollup")}):
        out.append(f"fields: the totals {' -> '.join(loop)} depend on each other.")
    for n, s in bp.get("screens", {}).items():
        if n in entities:
            sections = [f for sec in s.get("sections", []) for f in sec["fields"]]
            known_fields(f"screens.{n}", n, {*s.get("columns", []), *sections, *([s["sort"]] if s.get("sort") else [])})
            out += _twice(f"screens.{n}.sections", sections)
            missing = [f for f, d in entities[n]["fields"].items() if d.get("required") and d.get("default") is None and f not in sections
                       and not _given(bp, n, f)] if sections else []
            out += [f"screens.{n}: the required field {f} is in no section, so nobody could save a record." for f in missing]
    for r in bp.get("reports", []):
        where = f"reports.{r['key']}"
        if r["entity"] not in entities:
            out.append(f"{where}: {r['entity']!r} is not an entity.")
            continue
        known_roles(where, r.get("roles", []))
        spec = entities[r["entity"]]["fields"]
        if r.get("on") and r["on"] not in {d["key"] for d in bp.get("dashboards", [])}:
            out.append(f"{where}.on: {r['on']!r} is not one of the dashboards.")
        if r.get("by") and spec.get(r.get("group_by", ""), {}).get("type") not in ("date", "datetime"):
            out.append(f"{where}.by: only a date or a time can be grouped by {r['by']}.")
        above, _, under = r.get("period", "").rpartition(".")
        timed = entities.get(spec.get(above, {}).get("to", ""), {}).get("fields", {}) if above else spec
        if r.get("period") and timed.get(under, {}).get("type") not in ("date", "datetime"):
            out.append(f"{where}.period: {r['period']!r} is not a date or a time of {r['entity']}.")
        known_fields(where, r["entity"], ({r["group_by"]} - {"sys_state"} if r.get("group_by") else set()) | ({r["field"]} if r.get("field") else set()))
        out += _filter_problems(where, r["entity"], r.get("where", []), entities)
        known_fields(where, r["entity"], [*r.get("columns", []), *([r["sort"]] if r.get("sort") else [])])
        if r.get("chart") == "list" and (not r.get("columns") or r.get("dashboard")):
            out.append(f"{where}: a list needs columns and is not on the dashboard.")
        if r["measure"] == "person_days":
            if not bp["entities"].get(r["entity"], {}).get("person_days") or r.get("group_by") or r.get("field") or r.get("period") or r.get("chart") != "table":
                out.append(f"{where}: the days of each person need a table with person_days, chart table, and neither group_by, field nor period.")
            continue
        if r["measure"] == "days":
            if r["entity"] not in {w.get("entity") for w in bp.get("workflows", {}).values()} or r.get("group_by") or r.get("field") or r.get("period") or r.get("dashboard") or r.get("chart") != "table":
                out.append(f"{where}: days in each state need a table with a workflow, chart table, and neither group_by, field, period nor dashboard.")
            continue
        if "every" in r:
            to = spec.get(r.get("group_by", ""), {}).get("to", "")
            if to not in entities or r["measure"] not in ("count", "sum"):
                out.append(f"{where}.every: only a count or a sum by a reference can list those without a record.")
            else:
                out += _filter_problems(f"{where}.every", to, r["every"], entities)
        if r["measure"] != "count" and entities[r["entity"]]["fields"].get(r.get("field", ""), {}).get("type") not in ("integer", "decimal"):
            out.append(f"{where}: {r['measure']} needs a field with a number.")
    out += [f"settings.{k}: the first value must lie between {s['minimum']} and {s['maximum']}." for k, s in bp.get("settings", {}).items() if not s["minimum"] <= s["default"] <= s["maximum"]]
    known_roles("defects", {r for rs in bp.get("defects", {}).values() for r in rs})
    out += [f"manual: {k} stands there twice." for k in _doubles([m["key"] for m in bp.get("manual", [])])]
    for m in bp.get("manual", []):
        known_roles(f"manual.{m['key']}", m.get("roles", []))
        if m.get("steps_ar") and len(m["steps_ar"]) != len(m["steps"]):
            out.append(f"manual.{m['key']}: both languages need the same number of steps.")
    for x in bp.get("rights", {}).get("conflicts", []):
        out += _twice("rights.conflicts", x["rights"])
        for right in x["rights"]:
            n, operation, *step = right.split(":")
            known = (entities.get(n) or {}).get("access") or {}
            if step[0] not in flows.get(n, {}).get("transitions", {}) if step else operation not in known:
                out.append(f"rights.conflicts: {right!r} is not a right of this application.")
    if a := bp.get("assistant"):
        known_roles("assistant", {*a["roles"], *a.get("see", [])})
        out += _assistant_problems(a, bp, entities, flows)
    known_roles("settings_access", {r for rs in bp.get("settings_access", {}).values() for r in rs})
    for n, x in bp.get("entities", {}).items():
        for role, conditions in x.get("creates", {}).items() if n in entities else []:
            if role not in (entities[n].get("access") or {}).get("create", []):
                out.append(f"entities.{n}.creates: {role!r} may not create {n}.")
            out += _filter_problems(f"entities.{n}.creates", n, conditions, entities, n)
        if n in entities and "available" in x:
            if not any(entities[o]["fields"].get(b["resource"], {}).get("to") == n for o, y in bp["entities"].items() if o in entities for b in y.get("bookings", [])):
                out.append(f"entities.{n}.available: nothing books {n}, so it has no calendar.")
            for a in x["available"]:
                out += _filter_problems(f"entities.{n}.available", n, a["where"], entities) + _text_problems(f"entities.{n}.available", n, {"text": a["message"], "text_ar": a.get("message_ar", "")}, entities)
        if n in entities and (c := x.get("copies")):
            fields = entities[n]["fields"]
            if fields.get(c["from"], {}).get("type") not in ("date", "datetime") or _given(bp, n, c["from"]):
                out.append(f"entities.{n}.copies.from: {c['from']} is not a date or time that people enter.")
            out += [f"entities.{n}.copies.lines: {line} has no line under {n}." for line in c.get("lines", [])
                    if not any(f.get("to") == n and f.get("on_delete") == "cascade" for f in entities.get(line, {}).get("fields", {}).values())]
    out += _twice("dashboards", [d["key"] for d in bp.get("dashboards", [])]) + _twice("alerts", [a["key"] for a in bp.get("alerts", [])])
    for d in bp.get("dashboards", []):
        known_roles(f"dashboards.{d['key']}", d.get("roles", []))
    for name in bp.get("report_filters", []):
        n, _, f = name.partition(".")
        if n not in entities:
            out.append(f"report_filters: {n!r} is not an entity.")
        elif f and f not in ("sys_state", "sys_number") and (entities[n]["fields"].get(f, {}).get("type") != "text"):
            out.append(f"report_filters: {name!r} must be a text, the state (sys_state) or the number (sys_number) of {n}.")
    for n, x in bp.get("entities", {}).items():
        if n in entities:
            out += work_pages.reach_problems(n, x.get("reach", {}), {f.partition(".")[0] for f in bp.get("report_filters", [])}, entities)
    for a in bp.get("alerts", []):
        at = f"alerts.{a['key']}"
        if a["entity"] not in entities:
            out.append(f"{at}: {a['entity']!r} is not an entity.")
            continue
        known_roles(at, a.get("roles", []))
        out += _filter_problems(at, a["entity"], a["where"], entities) + _people_problems(at, a["entity"], a.get("people", []), entities) + _text_problems(at, a["entity"], a, entities)
        out += [f"{at}: name the roles or the people who get it."] if not a.get("roles") and not a.get("people") else []
    out += [f"{at}: {name!r} is not one of the settings." for at, name in _named_settings(bp) if name not in bp.get("settings", {})]
    for i, x in enumerate(bp.get("notifications", []), 1):
        entity, _, event = x["event"].partition(".")
        known_roles(f"notifications[{i}]", x.get("roles", []))
        if entity not in entities or event not in {"create", "update", "delete", *flows.get(entity, {}).get("transitions", {})}:
            out.append(f"notifications[{i}]: {x['event']!r} is not an event (entity.create, entity.update, entity.delete or a transition).")
        else:
            out += _people_problems(f"notifications[{i}]", entity, x.get("people", []), entities) + _text_problems(f"notifications[{i}]", entity, x, entities)
            out += [f"notifications[{i}]: name the roles or the people who get it."] if not x.get("roles") and not x.get("people") else []
    return out + work_pages.problems(bp, entities, flows, roles)


def _assistant_problems(a: dict, bp: dict[str, Any], entities: dict, flows: dict) -> list[str]:
    """The assistant must be able to ask for everything that a new record needs."""
    p, at, out = a["prepare"], "assistant.prepare", []
    name = p["entity"]
    if name not in entities:
        return [f"{at}.entity: {name!r} is not an entity."]
    spec, extra, asked = entities[name]["fields"], bp.get("fields", {}).get(name, {}), [f["field"] for f in p["fields"]]
    if unknown := [f for f in asked if f not in spec or _given(bp, name, f)]:
        return [f"{at}.fields: {f} is not a field of {name} that people enter." for f in unknown]
    out += _twice(f"{at}.fields", asked)
    if sum(spec[f]["type"] == "datetime" for f in asked) != 2:
        out.append(f"{at}.fields: name the start and the end, two fields with date and time, in this order.")
    out += [f"{at}.fields: {f} is neither a reference, a choice, a whole number nor a time." for f in asked if spec[f]["type"] not in ("reference", "integer", "datetime") and not spec[f].get("values")]
    out += [f"{at}.fields.{f['field']}.choices: {v!r} is not one of the values." for f in p["fields"] for v in f.get("choices", {}) if v not in spec[f["field"]].get("values", [])]
    for f in p["fields"]:
        there = entities.get(spec[f["field"]].get("to", ""), {}).get("fields", {})
        if f.get("count_field") and there.get(f["count_field"], {}).get("type") != "integer":
            out.append(f"{at}.fields.{f['field']}.count_field: {f['count_field']} is not a whole number of the records to choose from.")
    known, new = set(asked), set(asked)
    while new:
        new = {n for f in new for n in extra.get(f, {}).get("filter_by", {})} - known
        known |= new
    chosen = {n for f in asked for n, d in spec.items() if n in entities.get(spec[f].get("to", ""), {}).get("fields", {}) and d.get("to") and d["to"] == entities[spec[f]["to"]]["fields"][n].get("to")}
    out += [f"{at}.fields: the required field {f} is missing, so nothing could be saved." for f, d in spec.items() if d.get("required") and d.get("default") is None and f not in known | chosen and not _given(bp, name, f)]
    if made := p.get("as"):
        out += work_pages.made_as_problems(f"{at}.as", name, made, bp, entities)
        if made["entity"] not in entities:
            return out
        name = made["entity"]
    if p.get("ready") and p["ready"] not in flows.get(name, {}).get("transitions", {}):
        out.append(f"{at}.ready: {p['ready']!r} is not a transition of {name}.")
    for i, x in enumerate(p.get("lines", []), 1):
        fields = entities.get(x["entity"], {}).get("fields", {})
        above = {name, *([p["as"]["legs"]["entity"]] if p.get("as") else [])}
        if not any(f.get("to") in above and f.get("on_delete") == "cascade" for f in fields.values()):
            out.append(f"{at}.lines[{i}]: {x['entity']} has no line under {name}.")
            continue
        wanted = {"field": "reference", "from": "datetime", "to": "datetime", "number": "integer", "place": "text"}
        out += [f"{at}.lines[{i}].{k}: {x[k]} is not a {kind} field of {x['entity']}." for k, kind in wanted.items() if x.get(k) and fields.get(x[k], {}).get("type") != kind]
        out += [f"{at}.lines[{i}].set: {f} is not a field of {x['entity']}." for f in x.get("set", {}) if f not in fields]
        if ("from" in x) != ("to" in x) or ("from" in x) == bool(x.get("offer")):
            out.append(f"{at}.lines[{i}]: a line has either from and to, or offer.")
    for key in a.get("words", {}):
        entity, _, state = key.partition(".")
        if entity not in entities or (state and state not in flows.get(entity, {}).get("states", {})):
            out.append(f"assistant.words: {key!r} is neither an entity nor one of its states.")
    return out


def _named_settings(part: Any, at: str = "") -> list[tuple[str, str]]:
    """Every setting that a time of a condition uses."""
    if isinstance(part, dict):
        own = [(at, part[k]["setting"]) for k in ("now", "plus") if isinstance(part.get(k), dict) and part[k].get("setting")]
        if "op" in part and part.get("setting"):
            own.append((at, part["setting"]))
        return own + [x for k, v in part.items() for x in _named_settings(v, f"{at}.{k}" if at else str(k))]
    return [x for i, v in enumerate(part, 1) for x in _named_settings(v, f"{at}[{i}]")] if isinstance(part, list) else []


def _people_problems(at: str, entity: str, people: list[dict], entities: dict) -> list[str]:
    out = []
    for p in people:
        if p.get("creator"):
            continue
        child, _, link = p.get("via", "").partition(".")
        if child and entities.get(child, {}).get("fields", {}).get(link, {}).get("to") != entity:
            out.append(f"{at}.people: {p['via']!r} is not a reference to {entity}.")
            continue
        owner, last = _follow(entities, child or entity, p.get("field", "-"))
        if entities.get(owner, {"fields": {}})["fields"].get(last, {}).get("type") != "text":
            out.append(f"{at}.people: name the creator, or a text field that holds a user name.")
    return out


def _text_problems(at: str, entity: str, x: dict, entities: dict) -> list[str]:
    """Places such as {vehicle.code} in a message must lead to a field."""
    found = {p for t in (x["text"], x.get("text_ar", "")) for p in re.findall(r"\{([a-z0-9_.]+)\}", t)} - {"number", "comment"}
    return [f"{at}: {{{p}}} does not lead to a field." for p in sorted(found) if not _follow(entities, entity, p)[0]]


def _given(bp: dict, entity: str, field: str) -> bool:
    """Is the value worked out by the application?"""
    x = bp.get("fields", {}).get(entity, {}).get(field, {})
    return bool(x.get("compute") or x.get("rollup") or x.get("take", {}).get("always")) or any(
        field in a.get("set", {}) for r in bp.get("business_rules", {}).values() if r["entity"] == entity
        for a in rules._actions(r["logic"]))


def _doubles(items: list) -> list:
    return sorted(i for i, n in Counter(items).items() if i is not None and n > 1)


def _twice(where: str, items: list) -> list[str]:
    return [f"{where}: {i} appears twice." for i in _doubles(items)]


def _circle(needs: dict[str, list[str]]) -> list[str]:
    """The first chain that comes back to its start, or []."""
    done: set[str] = set()

    def walk(n: str, path: list[str]) -> list[str]:
        if n in path:
            return [*path[path.index(n):], n]
        if n in done:
            return []
        for m in needs.get(n, []):
            if found := walk(m, [*path, n]):
                return found
        done.add(n)
        return []

    for n in needs:
        if found := walk(n, []):
            return found
    return []


def _filter_problems(where: str, entity: str, conditions: list[dict], entities: dict, source: str = "") -> list[str]:
    """``source``: the table of the record from which ``path`` reads its value; only checks and choices have one."""
    out = []
    for c in conditions:
        if "of" in c or "all" in c:
            child, _, link = c.get("via", "").partition(".")
            if "of" in c:
                to = entities[entity]["fields"].get(c["of"], {}).get("to")
                out += _filter_problems(where, to, [{k: v for k, v in c.items() if k not in ("of", "none")}], entities, source) if to else [f"{where}: {c['of']!r} is not a reference of {entity}."]
            elif not child or "field" in c:
                out.append(f"{where}: 'all' needs 'via' and has no field of its own.")
            elif entities.get(child, {}).get("fields", {}).get(link, {}).get("to") != entity:
                out.append(f"{where}: {c['via']!r} is not a reference to {entity}.")
            else:
                out += _filter_problems(where, child, c["all"], entities, source)
            continue
        if "field" not in c or "op" not in c:
            out.append(f"{where}: a condition needs a field and op.")
            continue
        if c.get("none") and "via" not in c:
            out.append(f"{where}: 'none' needs 'via' or 'of'.")
            continue
        if "via" in c or "." in c["field"]:
            child, _, link = c.get("via", "").partition(".")
            if child and entities.get(child, {}).get("fields", {}).get(link, {}).get("to") != entity:
                out.append(f"{where}: {c['via']!r} is not a reference to {entity}.")
                continue
            owner, last = _follow(entities, child or entity, c["field"])
            if not owner:
                out.append(f"{where}: {c['field']!r} does not lead to a field.")
            else:
                out += _filter_problems(where, owner, [{k: v for k, v in c.items() if k not in ("via", "none")} | {"field": last}], entities, source)
            continue
        spec = {"type": "integer"} if c["field"] == "id" else entities[entity]["fields"].get(c["field"])
        if spec is None:
            if c["field"] != "sys_state":
                out.append(f"{where}: {c['field']!r} is not a field of {entity}.")
            continue
        if c["op"] in ("is_empty", "is_not_empty"):
            continue
        if sum(k in c for k in ("value", "user", "path", "now", "setting")) != 1:
            out.append(f"{where}: {c['field']} needs either a value or a property of the user.")
        elif "now" in c and spec["type"] not in ("date", "datetime"):
            out.append(f"{where}: {c['field']} is not a date or a time.")
        elif "setting" in c and (not source or spec["type"] not in ("integer", "decimal")):
            out.append(f"{where}: only a number in a check can be compared with a setting.")
        elif "plus" in c and (spec["type"] not in ("date", "datetime", "integer") or not source or "path" not in c):
            out.append(f"{where}: 'plus' moves a date, a time or a whole number to which 'path' leads in a check.")
        elif (by := c.get("plus", {}).get("path")) and _kind(entities, source, by) != "integer":
            out.append(f"{where}: {by!r} does not lead to a whole number here.")
        elif "path" in c and not (source and _follow(entities, source, c["path"])[0]):
            out.append(f"{where}: {c['path']!r} does not lead to a field here.")
        elif "value" in c:
            values = c["value"] if c["op"] == "in" else [c["value"]]
            if not isinstance(values, list) or not values:
                out.append(f"{where}: {c['field']} in needs a list of values.")
            else:
                out += [p for v in values for p in datamodel._bad_value("integer" if spec["type"] == "reference" else spec["type"], v, where)]
    return out


def _field_problems(n: str, f: str, x: dict, entities: dict) -> list[str]:
    at, spec, own = f"fields.{n}.{f}", entities[n]["fields"][f], entities[n]["fields"]
    out = []
    for parent, target in x.get("filter_by", {}).items():
        if spec["type"] != "reference" or own.get(parent, {}).get("type") != "reference":
            out.append(f"{at}.filter_by: both {f} and {parent} must be references.")
        elif (link := entities[spec["to"]]["fields"].get(target, {})).get("type") != "reference" or link.get("to") != own[parent]["to"]:
            out.append(f"{at}.filter_by: {spec['to']}.{target} must be a reference to {own[parent]['to']}.")
    c = x.get("compute")
    if c and c["op"] == "day":  # the day of a time, where the application is used
        if spec["type"] != "date" or len(c["fields"]) != 1 or own.get(c["fields"][0], {}).get("type") != "datetime":
            out.append(f"{at}.compute: day makes a date from one time of {n}.")
    elif c:
        out += [f"{at}.compute: {g!r} is not a {'time' if c['op'] == 'minutes' else 'number'} of {n}." for g in c["fields"]
                if own.get(g, {}).get("type") not in (("datetime",) if c["op"] == "minutes" else ("integer", "decimal"))]
        if c["op"] == "minutes" and len(c["fields"]) != 2:
            out.append(f"{at}.compute: minutes needs the first and the second time.")
        if spec["type"] not in ("integer", "decimal") or len(c["fields"]) < 2:
            out.append(f"{at}.compute: needs a number field and at least two source fields.")
    if r := x.get("rollup"):
        child = entities.get(r["entity"], {"fields": {}})["fields"]
        if child.get(r["link"], {}).get("to") != n:
            out.append(f"{at}.rollup: {r['entity']}.{r['link']} must be a reference to {n}.")
        if r.get("filled") and r["filled"] not in child:
            out.append(f"{at}.rollup.filled: {r['entity']} has no field {r['filled']}.")
        if r["fn"] == "sum" and child.get(r.get("field", ""), {}).get("type") not in ("integer", "decimal"):
            out.append(f"{at}.rollup: needs a number field of {r['entity']}.")
        if r["fn"] in ("min", "max"):
            if child.get(r.get("field", ""), {}).get("type") not in ("date", "datetime") or child[r["field"]]["type"] != spec["type"]:
                out.append(f"{at}.rollup: {r['fn']} takes the first or last date or time of {r['entity']}, and {f} must be of the same kind.")
        elif spec["type"] not in ("integer", "decimal"):
            out.append(f"{at}.rollup: {f} must be a number.")
    if link := x.get("numbered"):
        if spec["type"] != "integer" or own.get(link, {}).get("type") != "reference" or own[link].get("on_delete") != "cascade":
            out.append(f"{at}.numbered: a whole number counts the lines of a record, and {link!r} must be the link to it.")
    if (r := x.get("series")) and (spec["type"] != "text" or spec.get("values") or spec.get("length", 0) < len(r["prefix"]) + r.get("digits", 4)):
        out.append(f"{at}.series: {f} must be a text with room for {r['prefix']} and its number.")
    if t := x.get("take"):
        owner, last = _follow(entities, n, t["from"])
        if "." not in t["from"] or entities.get(owner, {"fields": {}})["fields"].get(last, {}).get("type") != spec["type"]:
            out.append(f"{at}.take: {t['from']!r} must lead to a field of the same kind in another record.")
    if x.get("compute") and x.get("rollup"):
        out.append(f"{at}: either compute or rollup, not both.")
    out += [f"{at}.values: {v!r} is not one of its values." for v in x.get("values", {}) if v not in [str(i) for i in spec.get("values", [])]]
    return out


def _follow(entities: dict, entity: str, path: str) -> tuple[str, str]:
    """The table and the field to which a path such as trip.vehicle.category leads, or two empty texts."""
    *links, last = path.split(".")
    for link in links:
        spec = entities[entity]["fields"].get(link, {})
        if spec.get("type") != "reference":
            return "", ""
        entity = spec["to"]
    return (entity, last) if last in {*entities[entity]["fields"], "id", "sys_state"} else ("", "")


def _kind(entities: dict, entity: str, path: str) -> str:
    owner, last = _follow(entities, entity, path)
    return entities[owner]["fields"].get(last, {}).get("type", "") if owner else ""


def _hours_problems(n: str, h: dict, entities: dict, flows: dict, settings: dict) -> list[str]:
    at, own = f"entities.{n}.hours.{h['key']}", entities[n]["fields"]
    out = [] if own.get(h["resource"], {}).get("type") == "reference" else [f"{at}: the resource must be a reference of {n}."]
    owner = n
    if link := h.get("period_of"):
        if own.get(link, {}).get("type") != "reference" or not own[link].get("required"):
            return [*out, f"{at}.period_of: {link!r} must be a required reference of {n}."]
        owner = own[link]["to"]
    there = entities[owner]["fields"]
    out += [f"{at}: {h[k]!r} must be a date with time of {owner}." for k in ("from", "to", "real_from", "real_to") if k in h and there.get(h[k], {}).get("type") != "datetime"]
    if "less" in h and there.get(h["less"], {}).get("type") != "integer":
        out.append(f"{at}: {h['less']!r} must be a whole number of {owner}.")
    if "less" in h and "minutes" in h:
        out.append(f"{at}: 'less' belongs to a limit by days.")
    said = {k: re.sub(r"\{(worked|limit)\}", "", h.get(v, "")) for k, v in (("text", "message"), ("text_ar", "message_ar"))}
    out += _text_problems(at, n, said, entities)
    if ("minutes" in h) == ("days" in h):
        out.append(f"{at}: say either minutes or days.")
    if h["setting"] not in settings:
        out.append(f"{at}: {h['setting']!r} is not one of the settings.")
    flow = flows.get(owner, {})
    return out + [f"{at}: {s!r} is not a {what} of the workflow of {owner}." for part, where, what in (("free_states", "states", "state"), ("steps", "transitions", "transition"))
                  for s in h.get(part, []) if s not in flow.get(where, {})]


def _work_problems(n: str, x: dict, entities: dict, flows: dict, settings: dict) -> list[str]:
    """Numbers by format, options of workflow steps, checks in other tables, and steps that move the record above."""
    own, out = entities[n]["fields"], []
    moves = flows.get(n, {}).get("transitions", {})

    def setting(at: str, name: str | None) -> None:
        if name and name not in settings:
            out.append(f"{at}: {name!r} is not one of the settings.")

    def fields(at: str, names: Any) -> None:
        out.extend(f"{at}: {f!r} is not a field of {n}." for f in names if f not in own)
    for b in x.get("bookings", []):
        setting(f"entities.{n}.bookings.{b['resource']}", b.get("gap_setting"))
    if by := x.get("number_by"):
        link = own.get(by["link"], {})
        if len(x.get("number", "")) > 4:
            out.append(f"entities.{n}.number_by: the letters of the number have at most 4 characters.")
        if not x.get("number") or link.get("type") != "reference" or not link.get("required"):
            out.append(f"entities.{n}.number_by: needs a number and a required reference.")
        elif entities[link["to"]]["fields"].get(by["format"], {}).get("type") != "text":
            out.append(f"entities.{n}.number_by: {by['format']!r} is not a text of {link['to']}.")
    for step, s in x.get("steps", {}).items():
        at = f"entities.{n}.steps.{step}"
        if step not in moves:
            out.append(f"{at}: is not a transition of its workflow.")
        fields(at, [*s.get("fields", []), *s.get("clear", []), *s.get("stamp", {}).values()])
        out += [f"{at}: the required field {f} is not one of the fields." for f in s.get("required", []) if f not in s.get("fields", [])]
        out += [f"{at}: {f} cannot be emptied, because it is required." for f in s.get("clear", []) if own.get(f, {}).get("required")]
        for child, action in s.get("below", {}).items():
            if action not in flows.get(child, {}).get("transitions", {}) or not any(f.get("to") == n and f.get("on_delete") == "cascade" for f in entities[child]["fields"].values()):
                out.append(f"{at}.below: {action!r} is not a transition of lines {child!r} below {n}.")
        out += work_pages.written(at, n, s.get("records", []), entities, _follow)
        for part, kind in (("at", "datetime"), ("by", "text"), ("note", "text")):
            if (f := s.get("stamp", {}).get(part)) and own.get(f, {}).get("type") != kind:
                out.append(f"{at}.stamp: {f} must be a {kind}.")
        if o := s.get("opens"):
            setting(at, o.get("setting"))
            owner, last = _follow(entities, n, o["before"])
            if not owner or entities[owner]["fields"].get(last, {}).get("type") != "datetime":
                out.append(f"{at}.opens: {o['before']!r} is not a time.")
    out += [f"entities.{n}.own_changes: {r!r} may not change {n}." for r in x.get("own_changes", []) if r not in {*(entities[n].get("access") or {}).get("update", []), *(r for m in moves.values() for r in m["roles"])}]
    if place := x.get("replaced_in"):
        up = next((s["to"] for s in entities[n]["fields"].values() if s.get("on_delete") == "cascade"), "")
        out += [f"entities.{n}.replaced_in: {s!r} is not a state of the record above." for s in place["states"] if s not in flows.get(up, {}).get("states", {})]
        out += [f"entities.{n}.replaced_in: {r!r} may not change {n}." for r in place["roles"] if r not in entities[n].get("access", {}).get("update", [])]
    out += _twice(f"entities.{n}.hours", [h["key"] for h in x.get("hours", [])])
    out += [p for h in x.get("hours", []) for p in _hours_problems(n, h, entities, flows, settings)]
    out += _twice(f"entities.{n}.checks", [c["key"] for c in x.get("checks", [])])
    for c in x.get("checks", []):
        at, there = f"entities.{n}.checks.{c['key']}", entities.get(c["table"], {}).get("fields")
        if there is None:
            out.append(f"{at}: {c['table']!r} is not an entity.")
            continue
        out += [f"{at}: {f!r} is not a field of {c['table']}." for f in [*c["match"], *(c[p] for p in ("latest", "valid_from", "valid_to") if p in c)] if f not in there and f != "id"]
        out += [f"{at}: {p!r} does not lead to a field." for p in [*c["match"].values(), *(c[p] for p in ("from", "to") if p in c)] if not _follow(entities, n, p)[0]]
        out += _filter_problems(at, c["table"], c.get("where", []), entities, n) + _filter_problems(at, n, c.get("when", []), entities, n)
        fields(at, c.get("changed", []))
        if c.get("override") and _kind(entities, n, c["override"]) != "text":
            out.append(f"{at}.override: {c['override']!r} must lead to the text with the reason.")
        out += [f"{at}.unless_none: {f!r} is not one of the fields of match." for f in c.get("unless_none", []) if f not in c["match"]]
        if any(p in c for p in ("valid_from", "valid_to")) and not ("from" in c and "to" in c):
            out.append(f"{at}: say from when to when the {c['table']} must be valid.")
        out += [f"{at}: {s!r} is not a transition of its workflow." for s in c.get("steps", []) if s not in moves]
        _, above = _above(entities, n, c)
        if c.get("above") and not above:
            out.append(f"{at}: {c['above']!r} is not a reference of {n}.")
        out += [f"{at}: {s!r} is not a transition of the workflow of {above or 'a record above'}." for s in c.get("above_steps", []) if s not in flows.get(above, {}).get("transitions", {})]
    for i, m in enumerate(x.get("moves", []), 1):
        at, link = f"entities.{n}.moves[{i}]", own.get(m["link"], {})
        if "action" not in m:
            if link.get("type") != "reference" or not m.get("set"):
                out.append(f"{at}: a move without an action needs values to set in the record above.")
                continue
        elif link.get("type") != "reference" or m["action"] not in flows.get(link.get("to"), {}).get("transitions", {}):
            out.append(f"{at}: {m['action']!r} is not a transition of the record that {m['link']!r} refers to.")
            continue
        if m.get("on", "create") not in {"create", "update", *moves}:
            out.append(f"{at}: {m['on']!r} is neither create, update nor a transition of its workflow.")
        out += _filter_problems(at, n, [*m.get("when", []), *m.get("every", []), *m.get("among", [])], entities, n)
        there = entities[link["to"]]["fields"]
        out += [f"{at}.set: {a} and {b} do not fit together." for a, b in m.get("set", {}).items() if there.get(a, {}).get("type", "-") != own.get(b, {}).get("type")]
        out += [f"{at}: {s!r} is not a state of {link['to']}." for s in m.get("unless_states", []) if s not in flows.get(link["to"], {}).get("states", {})]
    return out


def _above(entities: dict, n: str, check: dict) -> tuple[str, str]:
    """The record above, whose change can break a check: the reference to it and its table. It is named, or it is the first part of a path."""
    link = check.get("above") or next((p.split(".")[0] for p in (check.get("from", ""), *check["match"].values()) if "." in p), "")
    return link, entities[n]["fields"].get(link, {}).get("to", "") if link else ""


def _person_days_problems(n: str, d: dict, entities: dict, flows: dict, settings: dict) -> list[str]:
    """Whole days that one person asks for, such as leave: never twice the same day, and not more days in a year than a setting says."""
    at, own = f"entities.{n}.person_days", entities[n]["fields"]
    out = [f"{at}: {d[k]!r} must be a required date of {n}." for k in ("from", "to") if own.get(d[k], {}).get("type") != "date" or not own[d[k]].get("required")]
    out += [f"{at}: {s!r} is not a state of the workflow of {n}." for s in d.get("free_states", []) if s not in flows.get(n, {}).get("states", {})]
    kinds = own.get(d.get("kind", ""), {}).get("values", [])
    if "kind" in d and not kinds:
        out.append(f"{at}: {d['kind']!r} must be a field of {n} with fixed values.")
    for limit in d.get("limits", []):
        if limit["setting"] not in settings:
            out.append(f"{at}: {limit['setting']!r} is not one of the settings.")
        if "value" in limit and limit["value"] not in kinds:
            out.append(f"{at}: {limit['value']!r} is not a value of {d.get('kind') or 'a kind'}.")
    if not d.get("apart") and not d.get("limits"):
        out.append(f"{at}: say that the days lie apart, or give a limit.")
    return out


def _booking_problems(n: str, b: dict, entities: dict, flows: dict) -> list[str]:
    at, own = f"entities.{n}.bookings.{b['resource']}", entities[n]["fields"]
    out = [] if own.get(b["resource"], {}).get("type") == "reference" else [f"{at}: the resource must be a reference of {n}."]
    owner = n
    if link := b.get("period_of"):
        if own.get(link, {}).get("type") != "reference" or not own[link].get("required"):
            return [*out, f"{at}.period_of: {link!r} must be a required reference of {n}."]
        owner = own[link]["to"]
    out += [f"{at}: {f!r} must be a date with time of {owner}." for f in (b["from"], b["to"]) if entities[owner]["fields"].get(f, {}).get("type") != "datetime"]
    states = flows.get(owner, {}).get("states", {})
    return out + [f"{at}: {s!r} is not a state of the workflow of {owner}." for s in [*b.get("free_states", []), *b.get("draft_states", [])] if s not in states]


def _limit_problems(n: str, kind: str, places: list[str], entities: dict, limits: dict) -> list[str]:
    at = f"entities.{n}.limits.{kind}"
    if kind not in limits:
        return [f"{at}: {kind!r} is not one of the data_limits."]
    out = []
    for place in places:
        *link, field = place.split(".")
        owner = n
        for step in link:
            above = entities[owner]["fields"].get(step, {})
            if above.get("type") != "reference" or not above.get("required"):
                out.append(f"{at}: {step!r} must be a required reference of {owner}.")
                break
            owner = above["to"]
        else:
            step = ""
        if step:
            continue
        if field == "id" and owner == kind:
            continue
        x = entities[owner]["fields"].get(field, {})
        if x.get("type") != "reference" or x.get("to") != kind:
            out.append(f"{at}: {place!r} does not refer to {kind}.")
    return out


def _rule_problems(key: str, r: dict, entities: dict, bp: dict) -> list[str]:
    at, own, out = f"business_rules.{key}", entities[r["entity"]]["fields"], []
    sources = r.get("sources", {})
    for name, spec in r["logic"]["inputs"].items():
        if sources.get(name, "").startswith("settings."):
            if sources[name][9:] not in bp.get("settings", {}) or spec["type"] != "number":
                out.append(f"{at}.sources.{name}: {sources[name]!r} must be one of the settings, as a number.")
            continue
        if name in sources:
            link, _, target = sources[name].partition(".")
            place = entities.get(own.get(link, {}).get("to"), {"fields": {}})["fields"].get(target)
            if place is None:
                out.append(f"{at}.sources.{name}: {sources[name]!r} must be a reference of {r['entity']} and a field of its target.")
                continue
        elif (place := own.get(name)) is None:
            out.append(f"{at}: {name!r} is not a field of {r['entity']}; add it, or say in sources where it comes from.")
            continue
        if datamodel.KIND.get(place["type"], "number") != spec["type"]:
            out.append(f"{at}: {name} is a {place['type']}, not a {spec['type']}.")
    out += [f"{at}.sources.{n}: the rule has no such input." for n in sources if n not in r["logic"]["inputs"]]
    for a in rules._actions(r["logic"]):
        out += [f"{at}: it sets {f!r}, which is not a field of {r['entity']}." for f in a.get("set", {}) if f not in own]
        if a.get("approver") and a["approver"] not in {x["key"] for x in bp["roles"]}:
            out.append(f"{at}: {a['approver']!r} is not one of the roles.")
    events = {"", "create", "update", "delete", *next((w["transitions"] for w in bp.get("workflows", {}).values() if w["entity"] == r["entity"]), {})}
    if r["logic"].get("trigger", "") not in events:
        out.append(f"{at}.trigger: must be create, update, delete or a transition of the workflow.")
    return out


# --- advice: it works, but a person should look -----------------------------------------------------------------------------
def advice(bp: dict) -> list[dict[str, str]]:
    out = [{"where": f"data_model.{a['where']}", "advice": a["advice"]} for a in datamodel.advice(bp["data_model"])]
    for part in STATEMENTS:
        out += [{"where": f"{part}.{s['id']}", "advice": "Suggested by AI and not yet approved by a person."} for s in bp.get(part, [])
                if s.get("origin") == "ai" and s.get("status", "proposed") == "proposed"]
    placed = {n for m in bp.get("modules", []) for n in m["entities"]}
    out += [{"where": f"modules.{n}", "advice": "In no module, so it stands at the end of the menu."} for n in bp["data_model"]["entities"] if n not in placed]
    return out


# --- derived parts -------------------------------------------------------------------------------------------------------------
def words(name: str) -> str:
    return name.replace("_", " ").strip().capitalize()


def inherited(bp: dict) -> dict[str, list[str]]:
    """Role -> the role itself and every role whose rights it has."""
    direct = {r["key"]: r.get("inherits", []) for r in bp["roles"]}

    def all_of(r: str) -> set[str]:
        return {r}.union(*(all_of(i) for i in direct[r])) if direct[r] else {r}

    return {r: sorted(all_of(r)) for r in direct}


def derived(bp: dict) -> dict[str, Any]:
    """What follows from the document: relationships, dependent lists, permissions and the address of each function."""
    entities, flows = bp["data_model"]["entities"], {w["entity"]: (k, w) for k, w in bp.get("workflows", {}).items()}
    apis = []
    for n, e in entities.items():
        access = e.get("access") or {}
        for method, path, what in (("GET", "", "read"), ("POST", "", "create"), ("GET", "/{id}", "read"), ("PUT", "/{id}", "update"), ("DELETE", "/{id}", "delete")):
            apis.append({"method": method, "path": f"/api/records/{n}{path}", "operation": what, "entity": n, "roles": access.get(what, [])})
        for action, t in flows.get(n, ("", {"transitions": {}}))[1]["transitions"].items():
            apis.append({"method": "POST", "path": f"/api/records/{n}/{{id}}/actions/{action}", "operation": action, "entity": n, "roles": t["roles"]})
    return {
        "relationships": [{"from": n, "field": f, "to": s["to"], "required": bool(s.get("required")), "on_delete": s.get("on_delete", "restrict")}
                          for n, e in entities.items() for f, s in e["fields"].items() if s["type"] == "reference"],
        "dependent_lists": [{"entity": n, "field": f, "depends_on": sorted(x["filter_by"])} for n, fs in bp.get("fields", {}).items()
                            for f, x in fs.items() if x.get("filter_by")],
        "permissions": datamodel.access_matrix(bp["data_model"]), "roles": inherited(bp), "api": apis,
        "approvals": [{"workflow": k, **row} for k, w in bp.get("workflows", {}).items() for row in workflow.matrix(w) if row["approvals"]],
        "diagrams": {"data_model": datamodel.diagram(bp["data_model"]), **{k: workflow.diagram(w) for k, w in bp.get("workflows", {}).items()}},
    }


def digest(bp: dict) -> str:
    return hashlib.sha256(json.dumps(bp, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# --- versions ------------------------------------------------------------------------------------------------------------------
def differences(old: Any, new: Any, at: str = "", limit: int = 2000) -> list[dict[str, Any]]:
    """What was added, removed and changed. A list whose items have an id or key is compared by it, not by position."""
    if type(old) is not type(new) or not isinstance(old, (dict, list)):
        return [] if old == new and type(old) is type(new) else [{"path": at, "change": "changed", "old": old, "new": new}]
    if isinstance(old, list):
        name = next((k for k in ("id", "key", "event") if all(isinstance(i, dict) and k in i for i in [*old, *new])), None)
        if name is None or not (old or new):
            return [] if old == new else [{"path": at, "change": "changed", "old": old, "new": new}]
        left, right = {str(i[name]): i for i in old}, {str(i[name]): i for i in new}
        out = differences(left, right, at, limit)
        both = [k for k in right if k in left]
        if not out and [k for k in left if k in right] != both:
            out.append({"path": at, "change": "order", "old": list(left), "new": list(right)})
        return out
    out = []
    for k in [*old, *(k for k in new if k not in old)]:
        path = f"{at}.{k}" if at else str(k)
        if k not in new:
            out.append({"path": path, "change": "removed", "old": old[k]})
        elif k not in old:
            out.append({"path": path, "change": "added", "new": new[k]})
        else:
            out += differences(old[k], new[k], path, limit)
        if len(out) >= limit:
            break
    return out


def dependencies(bp: dict) -> dict[str, list[str]]:
    """Entity -> the other entities whose generated parts must be looked at when it changes."""
    out: dict[str, set[str]] = {n: set() for n in bp["data_model"]["entities"]}
    for n, e in bp["data_model"]["entities"].items():
        for s in e["fields"].values():
            if s["type"] == "reference" and s["to"] != n:
                out[s["to"]].add(n)
    for n, fs in bp.get("fields", {}).items():
        for x in fs.values():
            if x.get("rollup"):
                out[x["rollup"]["entity"]].add(n)
    return {n: sorted(o) for n, o in out.items()}


def impact(old: dict, new: dict) -> dict[str, Any]:
    """What a new version means: changed entities, what depends on them, the database change and what a person must decide."""
    changes = differences(old, new)
    touched: set[str] = set()
    whole: list[str] = []
    before, after = old["data_model"]["entities"], new["data_model"]["entities"]
    flows = {k: w.get("entity") for bp in (old, new) for k, w in bp.get("workflows", {}).items()}
    facts = {k: r["entity"] for bp in (old, new) for k, r in bp.get("business_rules", {}).items()}
    reports = {r["key"]: r["entity"] for bp in (old, new) for r in bp.get("reports", [])}
    for c in changes:
        part, _, rest = c["path"].partition(".")
        name = rest.split(".")[0]
        if part == "data_model":
            touched.add(rest.removeprefix("entities.").split(".")[0])
        elif part in ("entities", "fields", "screens"):
            touched.add(name)
        elif part in ("workflows", "business_rules", "reports"):
            touched.add(str({"workflows": flows, "business_rules": facts, "reports": reports}[part].get(name) or ""))
        elif part == "notifications":
            touched.add(name)
        elif part in ("roles", "project", "modules", "localization", "stack") and part not in whole:
            whole.append(part)
    touched &= {*before, *after}
    links = {**dependencies(old), **dependencies(new)}
    plan = datamodel.migration(old["data_model"], new["data_model"], "postgresql") if before != after else {}
    covered = [s["id"] for part in ("requirements", "acceptance_criteria", "test_scenarios") for s in new.get(part, [])
               if touched & {str(i).split(".")[0] for i in s.get("covers", [])}]
    return {"changes": changes, "entities": sorted(touched), "depending": sorted({d for n in touched for d in links.get(n, [])} - touched),
            "whole_application": whole, "database": plan, "data_loss": bool(set(before) - set(after)) or bool(plan.get("loses")),
            "requirements": covered, "stack_changed": old.get("stack") != new.get("stack") and bool(old.get("stack"))}


def merged(base: dict | None, *, project: dict[str, Any], data_model: dict | None, workflows: dict[str, dict], facts: dict[str, dict]) -> dict:
    """A new draft: the approved data model, workflows and rules, and everything that people already wrote in the blueprint."""
    bp = copy.deepcopy(base) if base else {"format": 1, "project": {"name": project["name"]}, "roles": [], "data_model": {"entities": {}}}
    if data_model:
        bp["data_model"] = copy.deepcopy(data_model)
    entities = bp["data_model"]["entities"]
    if workflows:
        bp["workflows"] = copy.deepcopy(workflows)
    if facts:
        old = bp.get("business_rules", {})
        bp["business_rules"] = {}
        for key, r in facts.items():
            kept = old.get(key, {})
            named = {n: kept.get("sources", {}).get(n) for n in r["logic"].get("inputs", {}) if kept.get("sources", {}).get(n)}
            entity = kept.get("entity") or _owner(r["logic"], entities)
            bp["business_rules"][key] = {"name": r.get("name", ""), "entity": entity, "version": r.get("version", 1), "logic": copy.deepcopy(r["logic"]),
                                         **({"sources": named} if named else {})}
    used = {r for e in entities.values() for rs in (e.get("access") or {}).values() for r in rs if r != "*"}
    for w in bp.get("workflows", {}).values():
        if not workflow.problems(w):
            used |= set(workflow.roles_of(w)) | {r for t in w["transitions"].values() for r in t.get("notify", [])}
    have = {r["key"] for r in bp["roles"]}
    bp["roles"] += [{"key": r, "label": words(r)} for r in sorted(used - have)]
    for part in ("entities", "fields", "screens"):  # what belonged to a table that is gone
        if part in bp:
            bp[part] = {n: x for n, x in bp[part].items() if n in entities}
    for n, fs in bp.get("fields", {}).items():
        bp["fields"][n] = {f: x for f, x in fs.items() if f in entities[n]["fields"]}
    for n, s in bp.get("screens", {}).items():
        real = entities[n]["fields"]
        if "columns" in s:
            s["columns"] = [f for f in s["columns"] if f in real]
        for sec in s.get("sections", []):
            sec["fields"] = [f for f in sec["fields"] if f in real]
        if s.get("sections"):
            placed = {f for sec in s["sections"] for f in sec["fields"]}
            s["sections"][-1]["fields"] += [f for f in real if f not in placed]
    for n in entities:
        screen_layout.forget(bp, n)
    placed = {n for m in bp.get("modules", []) for n in m["entities"]}
    for m in bp.get("modules", []):
        m["entities"] = [n for n in m["entities"] if n in entities]
    if not bp.get("modules") and entities:
        bp["modules"] = [{"key": "main", "label": words(project["name"])[:60] or "Main", "entities": list(entities)}]
    elif rest := [n for n in entities if n not in placed]:
        bp["modules"][-1]["entities"] += rest
    return bp


def _owner(logic: dict, entities: dict) -> str:
    """The entity that has most of the fields a rule looks at."""
    names = set(logic.get("inputs", {}))
    return max(entities, key=lambda n: len(names & set(entities[n]["fields"])), default="")
