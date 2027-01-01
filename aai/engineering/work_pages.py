"""Checks of the pages for daily work in a blueprint: one page for a record with its lines (``compose``), pages for one kind of work
(``desks``), the map, and planned, station and recorded times beside each other (``compare``). No language model is involved."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

PLACES = ("$now", "$person", "$name", "$device", "$comment", "$action", "$from", "$to")


def link(entities: dict, line: str, above: str) -> str:
    """The field of a line that leads to the record it belongs to, or an empty text."""
    return next((f for f, s in entities.get(line, {}).get("fields", {}).items() if s.get("to") == above and s.get("on_delete") == "cascade"), "")


def written(at: str, entity: str, rows: list[dict], entities: dict, follow: Callable[[dict, str, str], tuple[str, str]]) -> list[str]:
    """Rows that a step of a workflow writes into another table."""
    out = []
    for r in rows:
        there = entities.get(r["entity"], {}).get("fields")
        if there is None or there.get(r["link"], {}).get("to") != entity:
            out.append(f"{at}.records: {r['entity']}.{r['link']} must be a reference to {entity}.")
            continue
        out += [f"{at}.records: {f!r} is not a field of {r['entity']}." for f in r["values"] if f not in there]
        out += [f"{at}.records: the required field {f} of {r['entity']} gets no value." for f, s in there.items()
                if s.get("required") and s.get("default") is None and f not in r["values"] and f != r["link"]]
        for f, v in r["values"].items():
            if not isinstance(v, str) or not v.startswith("$"):
                continue
            if v.startswith("$field."):
                owner, last = follow(entities, entity, v[7:])
                if not owner or (last not in ("id", "sys_state") and entities[owner]["fields"][last]["type"] != there.get(f, {}).get("type")):
                    out.append(f"{at}.records: {v!r} and {f} do not fit together.")
            elif v not in PLACES:
                out.append(f"{at}.records: {v!r} is not known. There are $field.name, {', '.join(PLACES)}.")
            elif (there.get(f, {}).get("type") == "datetime") != (v == "$now"):
                out.append(f"{at}.records: {v!r} and {f} do not fit together.")
    return out


def _lines(at: str, above: str, x: dict, entities: dict) -> list[str]:
    n = x["entity"]
    if n not in entities:
        return [f"{at}: {n!r} is not an entity."]
    fields, up, out = entities[n]["fields"], link(entities, n, above), []
    if not up:
        return [f"{at}: {n} has no line under {above}."]
    out += [f"{at}: {f!r} is not a field of {n}." for f in {*x["fields"], *x.get("follow", {}), *x.get("follow", {}).values()} if f not in fields]
    out += [f"{at}: the required field {f} of {n} is missing, so no line could be saved." for f, s in fields.items()
            if s.get("required") and s.get("default") is None and f not in {*x["fields"], up, x.get("order", "")}]
    if x.get("order") and (fields.get(x["order"], {}).get("type") != "integer" or "max" in fields[x["order"]]):
        out.append(f"{at}.order: {x['order']!r} must be a whole number without a largest value.")
    out += _facts(at, n, x.get("facts", {}), entities)
    if each := x.get("each"):
        of, source = entities[above]["fields"].get(each["of"], {}), entities.get(each["entity"], {"fields": {}})["fields"]
        if of.get("type") != "reference" or not link(entities, each["entity"], of["to"]):
            out.append(f"{at}.each: {above}.{each['of']} must lead to a record with lines in {each['entity']}.")
        for f, v in each["values"].items():
            if f not in x["fields"] or v != "id" and v not in source:
                out.append(f"{at}.each: {f} is not one of the fields of these lines, or {v} not one of {each['entity']}.")
    return out + [p for y in x.get("lines", []) for p in _lines(f"{at}.{y['entity']}", n, y, entities)]


def _order(bp: dict, entity: str, lines: str) -> str:
    """The field that numbers these lines on the page of the record."""
    return next((p["lines"].get("order", "") for p in bp["compose"][entity]["parts"] if p.get("lines", {}).get("entity") == lines), "")


def made_as_problems(at: str, asked: str, made: dict, bp: dict, entities: dict) -> list[str]:
    """A request whose values become a record with legs."""
    n, legs, out = made["entity"], made["legs"], []
    if n not in bp.get("compose", {}):
        return [f"{at}.entity: {n!r} needs a page with its lines (compose)."]
    fields, ours = entities.get(n, {}).get("fields", {}), entities[asked]["fields"]
    for f, of in made["values"].items():
        if f not in fields or of not in ours or (fields[f]["type"], fields[f].get("to")) != (ours[of]["type"], ours[of].get("to")):
            out.append(f"{at}.values: {f} of {n} and {of} of {asked} do not fit together.")
    from . import blueprint
    texts = bp.get("fields", {})
    below = entities.get(legs["entity"], {}).get("fields", {})
    for table, known in ((n, set(made["values"])), (legs["entity"], {legs[k] for k in ("from", "to", "start", "end")} | {link(entities, legs["entity"], n), _order(bp, n, legs["entity"])})):
        out += [f"{at}: the required field {f} of {table} gets no value, so nothing could be saved." for f, s in entities.get(table, {}).get("fields", {}).items() if s.get("required") and s.get("default") is None
                and f not in known and not texts.get(table, {}).get(f, {}).keys() & {"numbered", "series"} and not blueprint._given(bp, table, f)]
    if not link(entities, legs["entity"], n):
        return [*out, f"{at}.legs: {legs['entity']} has no line under {n}."]
    out += [f"{at}.legs: {legs[a]} of {legs['entity']} and {legs[b]} of {asked} must be references to the same table." for a, b in (("from", "origin"), ("to", "destination"))
            if not below.get(legs[a], {}).get("to") or below[legs[a]]["to"] != ours.get(legs[b], {}).get("to")]
    return out + [f"{at}.legs: {legs[k]} is not a time of {legs['entity']}." for k in ("start", "end") if below.get(legs[k], {}).get("type") != "datetime"]


def reach_problems(entity: str, reach: dict, kinds: set[str], entities: dict) -> list[str]:
    """Ways from a record to the records of a report filter: up over a reference, down into its lines: crew.driver."""
    out = []
    for kind, paths in reach.items():
        at = f"entities.{entity}.reach.{kind}"
        if kind not in kinds:
            out.append(f"{at}: {kind!r} is not one of the report_filters.")
            continue
        for path in paths:
            here, parts = entity, path.split(".")
            for i, part in enumerate(parts):
                to = entities[here]["fields"].get(part, {}).get("to", "")
                if i == len(parts) - 1:
                    out += [] if to == kind else [f"{at}: {path!r} does not lead to {kind}."]
                elif to in entities or (part in entities and link(entities, part, here)):
                    here = to if to in entities else part
                else:
                    out.append(f"{at}: {part!r} is neither a reference nor a line of {here}.")
                    break
    return out


def _facts(at: str, entity: str, facts: dict, entities: dict) -> list[str]:
    out = []
    for f, shown in facts.items():
        to = entities[entity]["fields"].get(f, {}).get("to", "")
        out += [f"{at}.facts: {f!r} is not a reference of {entity}."] if to not in entities else [f"{at}.facts: {s!r} is not a field of {to}." for s in shown if s not in entities[to]["fields"]]
    return out


def problems(bp: dict[str, Any], entities: dict, flows: dict, roles: set[str]) -> list[str]:
    from . import blueprint  # it uses this file too
    out: list[str] = []

    def known(at: str, entity: str, names: Any) -> None:
        out.extend(f"{at}: {f!r} is not a field of {entity}." for f in names if f not in entities[entity]["fields"] and f != "sys_state")

    def allowed(at: str, names: Any) -> None:
        out.extend(f"{at}: {r!r} is not one of the roles." for r in sorted(set(names) - roles - {"*"}))
    for n, page in bp.get("compose", {}).items():
        at = f"compose.{n}"
        if n not in entities:
            out.append(f"{at}: is not an entity.")
            continue
        if page.get("step") and page["step"] not in flows.get(n, {}).get("transitions", {}):
            out.append(f"{at}.step: {page['step']!r} is not a transition of {n}.")
        out += blueprint._twice(f"{at}.parts", [p["key"] for p in page["parts"]])
        fields = [f for p in page["parts"] for f in p.get("fields", [])]
        out += blueprint._twice(at, fields)
        known(at, n, fields)
        out += [f"{at}: the required field {f} is missing, so nobody could save a record." for f, s in entities[n]["fields"].items()
                if s.get("required") and s.get("default") is None and f not in fields and not blueprint._given(bp, n, f) and not bp.get("fields", {}).get(n, {}).get(f, {}).get("series")]
        for p in page["parts"]:
            out += [f"{at}.{p['key']}: either fields or lines."] if bool(p.get("fields")) == bool(p.get("lines")) else []
            out += _facts(f"{at}.{p['key']}", n, p.get("facts", {}), entities)
            out += _lines(f"{at}.{p['key']}", n, p["lines"], entities) if p.get("lines") else []
    out += blueprint._twice("desks", [d["key"] for d in bp.get("desks", [])])
    compared = {c["entity"] for c in bp.get("compare", [])}
    for d in bp.get("desks", []):
        at, n = f"desks.{d['key']}", d["entity"]
        allowed(at, d["roles"])
        if n not in entities:
            out.append(f"{at}: {n!r} is not an entity.")
            continue
        out += blueprint._filter_problems(at, n, d.get("where", []), entities)
        known(at, n, [*d.get("columns", []), *d.get("facts", [])])
        out += [f"{at}: {a!r} is not a transition of {n}." for a in d.get("actions", []) if a not in flows.get(n, {}).get("transitions", {})]
        for field, names in d.get("above", {}).items():
            if not (up := entities[n]["fields"].get(field, {}).get("to")):
                out.append(f"{at}.above: {n}.{field} is not a reference.")
            else:
                known(f"{at}.above", up, names)
        for s in d.get("show", []):
            of = entities[n]["fields"].get(s["of"], {}).get("to") if s.get("of") else n
            if not of or not link(entities, s["entity"], of):
                out.append(f"{at}.show: {s['entity']} has no line under {s.get('of') or n}.")
            else:
                known(f"{at}.show", s["entity"], s.get("columns", []))
        if (r := d.get("record")) and entities.get(r["entity"], {}).get("fields", {}).get(r["link"], {}).get("to") != n:
            out.append(f"{at}.record: {r['entity']}.{r['link']} must be a reference to {n}.")
        above = {n, *(s["to"] for s in entities[n]["fields"].values() if s.get("on_delete") == "cascade")}
        if d.get("compare") and not above & compared:
            out.append(f"{at}.compare: there is no comparison for {n}.")
        if d.get("map") and bp.get("map", {}).get("entity") not in above:
            out.append(f"{at}.map: the map does not show {n}.")
    for d in bp.get("dashboards", []):
        if about := d.get("about"):
            if about not in entities or about not in bp.get("report_filters", []):
                out.append(f"dashboards.{d['key']}.about: {about!r} must be one of the report_filters.")
            else:
                known(f"dashboards.{d['key']}.facts", about, d.get("facts", []))
                for s in d.get("show", []):
                    if entities.get(s["entity"], {"fields": {}})["fields"].get(s["link"], {}).get("to") != about:
                        out.append(f"dashboards.{d['key']}.show: {s['entity']}.{s['link']} must be a reference to {about}.")
                    else:
                        known(f"dashboards.{d['key']}.show", s["entity"], s.get("columns", []))
        elif d.get("facts") or d.get("show"):
            out.append(f"dashboards.{d['key']}.facts: say with 'about' which record they belong to.")
    for c in bp.get("compare", []):
        at = f"compare.{c['entity']}"
        if c["entity"] not in entities or not link(entities, c["lines"], c["entity"]):
            out.append(f"{at}: {c['lines']} has no line under {c['entity']}.")
            continue
        known(at, c["lines"], [*c["title"], *([c["order"]] if c.get("order") else [])])
        out += [f"{at}: {f} is not a time of {c['lines']}." for x in c["columns"] for f in (x["from"], x["to"]) if entities[c["lines"]]["fields"].get(f, {}).get("type") != "datetime"]
    if m := bp.get("map"):
        allowed("map.roles", m.get("roles", []))
        if wrong := [n for n in (m["entity"], m["station"], m["legs"]["entity"]) if n not in entities]:
            return [*out, *(f"map: {n!r} is not an entity." for n in wrong)]
        out += [f"map: {m['station']}.{f} must be a decimal number." for f in (m["latitude"], m["longitude"]) if entities[m["station"]]["fields"].get(f, {}).get("type") != "decimal"]
        out += [f"map.active: {s!r} is not a state of {m['entity']}." for s in m.get("active", []) if s not in flows.get(m["entity"], {}).get("states", {})]
        legs = m["legs"]
        fields = entities[legs["entity"]]["fields"]
        out += [] if link(entities, legs["entity"], m["entity"]) else [f"map.legs: {legs['entity']} has no line under {m['entity']}."]
        out += [f"map.legs: {legs[k]} must be a reference to {m['station']}." for k in ("from", "to") if fields.get(legs[k], {}).get("to") != m["station"]]
        out += [f"map.legs: {legs[k]} must be a time." for k in ("departed", "arrived", "planned") if fields.get(legs[k], {}).get("type") != "datetime"]
        known("map.legs", legs["entity"], [legs["order"], *([legs["distance"]] if legs.get("distance") else [])])
        if s := m.get("stops"):
            if not link(entities, s["entity"], legs["entity"]) or entities[s["entity"]]["fields"].get(s["station"], {}).get("to") != m["station"]:
                out.append(f"map.stops: {s['entity']} must be a line under {legs['entity']} with a reference to {m['station']}.")
            else:
                known("map.stops", s["entity"], [s["order"], *([s["kind"]] if s.get("kind") else [])])
    return out
