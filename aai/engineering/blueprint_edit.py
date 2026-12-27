"""Renaming and removing a table, a field or a role in a blueprint, everywhere it is named. The page works on a draft: nothing is saved here.

A person who removes something never opens something by it. When the last role that may read a field goes, the name stays there and the
check reports it, because an empty list would mean that everybody may read the field."""

from __future__ import annotations

import copy
import re
from typing import Any, Callable

from . import screen_layout

NAME = re.compile(r"[a-z][a-z0-9_]{0,29}")
KINDS = ("entity", "field", "role")


class EditError(ValueError):
    """The change is not possible; the message is for the person."""


def _walk(node: Any, change: Callable[[dict], None]) -> None:
    if isinstance(node, dict):
        change(node)
        for v in node.values():
            _walk(v, change)
    elif isinstance(node, list):
        for v in node:
            _walk(v, change)


def _key(d: dict | None, old: str, new: str) -> None:
    """The same dictionary with one other key, in the same order."""
    if d and old in d:
        items = [(new if k == old else k, v) for k, v in d.items()]
        d.clear()
        d.update(items)


def _swap(names: list | None, old: str, new: str) -> None:
    if names:
        names[:] = [new if n == old else n for n in names]


def _entity(bp: dict, name: str) -> dict:
    found = bp["data_model"]["entities"].get(name)
    if found is None:
        raise EditError(f"There is no table {name}.")
    return found


def _was(item: dict, old: str, new: str, before: dict) -> None:
    """The name in the approved version, so that the records move with the new name."""
    first = item.get("was") or old
    item.pop("was", None)
    if first != new and first in before:
        item["was"] = first


def _logic_names(node: Any, old: str, new: str) -> None:
    def change(d: dict) -> None:
        for k in ("field", "other"):
            if d.get(k) == old:
                d[k] = new
        if isinstance(d.get("set"), dict):
            _key(d["set"], old, new)
        if isinstance(d.get("inputs"), dict):
            _key(d["inputs"], old, new)
    _walk(node, change)


def _rename_entity(bp: dict, old: str, new: str, base: dict) -> None:
    entities = bp["data_model"]["entities"]
    _was(entities[old], old, new, base)
    _key(entities, old, new)
    for e in entities.values():
        for s in e["fields"].values():
            if s.get("to") == old:
                s["to"] = new
    for part in ("entities", "fields", "screens"):
        _key(bp.get(part), old, new)
    for m in bp.get("modules", []):
        _swap(m["entities"], old, new)
    for x in [*bp.get("workflows", {}).values(), *bp.get("business_rules", {}).values(), *bp.get("reports", [])]:
        if x.get("entity") == old:
            x["entity"] = new
    for fs in bp.get("fields", {}).values():
        for x in fs.values():
            if x.get("rollup", {}).get("entity") == old:
                x["rollup"]["entity"] = new
    for n in bp.get("notifications", []):
        if n["event"].startswith(f"{old}."):
            n["event"] = new + n["event"][len(old):]
    _covers(bp, lambda c: new + c[len(old):] if c == old or c.startswith(f"{old}.") else c)


def _covers(bp: dict, change: Callable[[str], str | None]) -> None:
    for part in ("requirements", "acceptance_criteria", "test_scenarios", "security_requirements"):
        for s in bp.get(part, []):
            if s.get("covers"):
                s["covers"] = [c for c in map(change, s["covers"]) if c]


def _rename_field(bp: dict, entity: str, old: str, new: str, base: dict) -> None:
    entities = bp["data_model"]["entities"]
    e = entities[entity]
    _was(e["fields"][old], old, new, (base.get(e.get("was") or entity) or {}).get("fields", {}))
    _key(e["fields"], old, new)
    for group in [*e.get("unique", []), *e.get("indexes", [])]:
        _swap(group, old, new)
    x = bp.get("entities", {}).get(entity, {})
    _swap(x.get("title"), old, new)
    _swap(x.get("reversal", {}).get("negate"), old, new)
    _logic_names(x.get("filters"), old, new)
    own = bp.get("fields", {}).get(entity)
    _key(own, old, new)
    for f in (own or {}).values():
        _key(f.get("filter_by"), old, new)
        _swap(f.get("compute", {}).get("fields"), old, new)
    for n, fs in bp.get("fields", {}).items():
        for f, facts in fs.items():
            if entities.get(n, {}).get("fields", {}).get(f, {}).get("to") == entity:
                for parent, target in facts.get("filter_by", {}).items():
                    if target == old:
                        facts["filter_by"][parent] = new
            if facts.get("rollup", {}).get("entity") == entity:
                for k in ("link", "field"):
                    if facts["rollup"].get(k) == old:
                        facts["rollup"][k] = new
    screen_layout.rename(bp, entity, old, new)
    s = bp.get("screens", {}).get(entity, {})
    _swap(s.get("columns"), old, new)
    if s.get("sort") == old:
        s["sort"] = new
    for section in s.get("sections", []):
        _swap(section["fields"], old, new)
    for r in bp.get("reports", []):
        if r["entity"] == entity:
            for k in ("group_by", "field"):
                if r.get(k) == old:
                    r[k] = new
            _logic_names(r.get("where"), old, new)
    for w in bp.get("workflows", {}).values():
        if w.get("entity") == entity:
            _logic_names(w, old, new)
    for r in bp.get("business_rules", {}).values():
        sources = r.get("sources", {})
        if r["entity"] == entity and old not in sources:
            _logic_names(r["logic"], old, new)
        for name, where in sources.items():
            link, _, target = where.partition(".")
            if r["entity"] == entity and link == old:
                link = new
            if target == old and entities.get(r["entity"], {}).get("fields", {}).get(link, {}).get("to") == entity:
                target = new
            sources[name] = f"{link}.{target}"
    _covers(bp, lambda c: f"{entity}.{new}" if c == f"{entity}.{old}" else c)


def _role_lists(bp: dict) -> list[tuple[str, list, bool]]:
    """Every list of roles: where, the list, and whether an empty list would open something."""
    out: list[tuple[str, list, bool]] = [(f"roles.{r['key']}", r["inherits"], False) for r in bp["roles"] if r.get("inherits")]
    out += [(f"data_model.{n}.{o}", rs, False) for n, e in bp["data_model"]["entities"].items() for o, rs in (e.get("access") or {}).items()]
    out += [(f"entities.{n}.reversal", x["reversal"]["roles"], False) for n, x in bp.get("entities", {}).items() if x.get("reversal")]
    out += [(f"fields.{n}.{f}", x[k], True) for n, fs in bp.get("fields", {}).items() for f, x in fs.items() for k in ("read_roles", "write_roles") if x.get(k)]
    out += [(f"reports.{r['key']}", r["roles"], True) for r in bp.get("reports", []) if r.get("roles")]
    out += [(f"notifications.{x['event']}", x["roles"], False) for x in bp.get("notifications", [])]
    out += [(f"business_rules.{k}", r["logic"]["roles"], True) for k, r in bp.get("business_rules", {}).items() if r["logic"].get("roles")]
    for k, w in bp.get("workflows", {}).items():
        for a, t in (w.get("transitions") or {}).items():
            out += [(f"workflows.{k}.{a}", t[part], True) for part in ("roles", "notify") if t.get(part)]
    return out


def _rename_role(bp: dict, old: str, new: str, _base: dict) -> None:
    for r in bp["roles"]:
        if r["key"] == old:
            r["key"] = new
    for _where, names, _open in _role_lists(bp):
        _swap(names, old, new)
    for x in bp.get("entities", {}).values():
        _key(x.get("scopes"), old, new)
        _key(x.get("filters"), old, new)
    for p in bp.get("personas", []):
        if p["role"] == old:
            p["role"] = new

    def change(d: dict) -> None:
        for k in ("role", "escalate_to", "approver"):
            if d.get(k) == old:
                d[k] = new
    _walk(bp.get("workflows"), change)
    _walk([r["logic"] for r in bp.get("business_rules", {}).values()], change)


def renamed(bp: dict, kind: str, old: str, new: str, *, entity: str = "", base: dict | None = None) -> dict:
    """The blueprint with the new name everywhere. ``base``: the approved version, which decides whether records have to move."""
    out, before = copy.deepcopy(bp), ((base or {}).get("data_model") or {}).get("entities") or {}
    if not NAME.fullmatch(new):
        raise EditError("A name has small letters, digits and _, starts with a letter and has at most 30 characters.")
    if kind == "role":
        names = [r["key"] for r in out["roles"]]
    elif kind == "field":
        names = list(_entity(out, entity)["fields"])
    else:
        names = list(out["data_model"]["entities"])
    if old not in names:
        raise EditError(f"There is no {kind} {old}.")
    if old == new:
        return out
    if new in names:
        raise EditError(f"The name {new} exists already.")
    if kind == "field":
        _rename_field(out, entity, old, new, before)
    elif kind == "role":
        _rename_role(out, old, new, before)
    else:
        _rename_entity(out, old, new, before)
    return out


def _remove_field(bp: dict, entity: str, name: str, also: list[str]) -> None:
    entities = bp["data_model"]["entities"]
    e = entities[entity]
    del e["fields"][name]
    for part in ("unique", "indexes"):
        if e.get(part):
            e[part] = [g for g in e[part] if name not in g]
    x = bp.get("entities", {}).get(entity, {})
    if name in x.get("title", []):
        x["title"].remove(name)
        if not x["title"]:
            del x["title"]
    if name in x.get("reversal", {}).get("negate", []):
        x["reversal"]["negate"].remove(name)
        also.append(f"{entity}: a reversal no longer negates {name}")
    own = bp.get("fields", {}).get(entity, {})
    own.pop(name, None)
    for f, facts in own.items():
        if name in facts.get("filter_by", {}):
            del facts["filter_by"][name]
            also.append(f"{entity}.{f}: its list no longer depends on {name}")
        if name in facts.get("compute", {}).get("fields", []):
            del facts["compute"]
            also.append(f"{entity}.{f}: no longer calculated")
    for n, fs in bp.get("fields", {}).items():
        for f, facts in fs.items():
            r = facts.get("rollup", {})
            if r.get("entity") == entity and name in (r.get("link"), r.get("field")):
                del facts["rollup"]
                also.append(f"{n}.{f}: no longer a total")
            if entities.get(n, {}).get("fields", {}).get(f, {}).get("to") == entity and name in facts.get("filter_by", {}).values():
                facts["filter_by"] = {k: v for k, v in facts["filter_by"].items() if v != name}
                also.append(f"{n}.{f}: its list no longer depends on another field")
    also += screen_layout.forget(bp, entity, name)
    s = bp.get("screens", {}).get(entity, {})
    if "columns" in s:
        s["columns"] = [c for c in s["columns"] if c != name]
    if s.get("sort") == name:
        del s["sort"]
    for section in s.get("sections", []):
        section["fields"] = [f for f in section["fields"] if f != name]
    kept = []
    for r in bp.get("reports", []):
        if r["entity"] == entity and name in (r.get("field"), r.get("group_by"), *(c.get("field") for c in r.get("where", []))):
            also.append(f"The report {r['label'] if r.get('label') else r['key']}")
        else:
            kept.append(r)
    if "reports" in bp:
        bp["reports"] = kept
    _covers(bp, lambda c: None if c == f"{entity}.{name}" else c)


def _remove_entity(bp: dict, name: str, also: list[str]) -> None:
    entities = bp["data_model"]["entities"]
    for n, e in entities.items():
        for f in [f for f, s in e["fields"].items() if s.get("to") == name and n != name]:
            also.append(f"The field {n}.{f}")
            _remove_field(bp, n, f, also)
    for n, fs in bp.get("fields", {}).items():
        for f, facts in fs.items():
            if facts.get("rollup", {}).get("entity") == name:
                del facts["rollup"]
                also.append(f"{n}.{f}: no longer a total")
    del entities[name]
    for part in ("entities", "fields", "screens"):
        bp.get(part, {}).pop(name, None)
    for m in bp.get("modules", []):
        m["entities"] = [n for n in m["entities"] if n != name]
    for part, word in (("workflows", "workflow"), ("business_rules", "rule")):
        for k in [k for k, x in bp.get(part, {}).items() if x.get("entity") == name]:
            del bp[part][k]
            also.append(f"The {word} {k}")
    also += [f"The report {r.get('label') or r['key']}" for r in bp.get("reports", []) if r["entity"] == name]
    if "reports" in bp:
        bp["reports"] = [r for r in bp["reports"] if r["entity"] != name]
    if "notifications" in bp:
        bp["notifications"] = [n for n in bp["notifications"] if n["event"].split(".")[0] != name]
    _covers(bp, lambda c: None if c.split(".")[0] == name else c)


def _remove_role(bp: dict, name: str, also: list[str]) -> None:
    bp["roles"] = [r for r in bp["roles"] if r["key"] != name]
    for where, names, opens in _role_lists(bp):
        if name in names:
            if opens and set(names) == {name}:
                also.append(f"{where}: choose another role there; {name} was the only one")
            else:
                names[:] = [n for n in names if n != name]
    for x in bp.get("entities", {}).values():
        for part in ("scopes", "filters"):
            x.get(part, {}).pop(name, None)
    if "personas" in bp:
        bp["personas"] = [p for p in bp["personas"] if p["role"] != name]


def removed(bp: dict, kind: str, name: str, *, entity: str = "") -> tuple[dict, list[str]]:
    """The blueprint without it, and what went or changed together with it. Conditions of rules and workflows stay; the check names them."""
    out, also = copy.deepcopy(bp), []
    if kind == "field":
        if name not in _entity(out, entity)["fields"]:
            raise EditError(f"There is no field {name}.")
        if len(out["data_model"]["entities"][entity]["fields"]) == 1:
            raise EditError("A table needs at least one field. Remove the table instead.")
        _remove_field(out, entity, name, also)
    elif kind == "role":
        if name not in {r["key"] for r in out["roles"]}:
            raise EditError(f"There is no role {name}.")
        if len(out["roles"]) == 1:
            raise EditError("The application needs at least one role.")
        _remove_role(out, name, also)
    else:
        _entity(out, name)
        if len(out["data_model"]["entities"]) == 1:
            raise EditError("The application needs at least one table.")
        _remove_entity(out, name, also)
    return out, also
