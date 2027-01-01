"""How a form looks and behaves beyond its data: the control of a field, its width, what is shown when, and what a list offers.

Everything here belongs to the ``fields`` and ``screens`` parts of a blueprint. The rules keep one promise: whatever a person arranges
in the designer, the form can still be filled in and saved."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, Callable

LAYOUTS = ("page", "tabs", "steps")


def widgets(spec: dict[str, Any]) -> tuple[str, ...]:
    """The controls that fit a field, the standard one first."""
    if spec["type"] == "boolean":
        return ("dropdown", "switch", "checkbox", "radio")
    if spec.get("values"):
        return ("dropdown", "radio", "buttons")
    if spec["type"] == "text":
        return ("text", "time")
    return ()


def conditions(bp: dict[str, Any]) -> Iterator[tuple[str, str, dict[str, Any], str]]:
    """Every list of conditions of the forms: the place, the table whose fields it names, the part that holds the list, and its key."""
    entities = bp["data_model"]["entities"]
    for n, fields in bp.get("fields", {}).items():
        for f, x in fields.items():
            if x.get("show_if"):
                yield f"fields.{n}.{f}.show_if", n, x, "show_if"
            if x.get("choices", {}).get("where"):
                yield f"fields.{n}.{f}.choices", entities.get(n, {}).get("fields", {}).get(f, {}).get("to", ""), x["choices"], "where"
    for n, s in bp.get("screens", {}).items():
        for i, section in enumerate(s.get("sections", []), 1):
            if section.get("show_if"):
                yield f"screens.{n}.sections[{i}].show_if", n, section, "show_if"


def rename(bp: dict[str, Any], entity: str, old: str, new: str) -> None:
    for _where, table, part, key in list(conditions(bp)):
        if table == entity:
            for c in part[key]:
                if c.get("field") == old:
                    c["field"] = new
    for _n, _f, x in _choices(bp, entity):
        if x["choices"].get("sort") == old:
            x["choices"]["sort"] = new


def forget(bp: dict[str, Any], entity: str, field: str | None = None) -> list[str]:
    """Take out conditions on a field that goes (without a name: on every field that is not there), and say where."""
    real, also = bp["data_model"]["entities"].get(entity, {}).get("fields", {}), []

    def gone(name: str) -> bool:  # "status.can_work" looks at the record that "status" names
        first = name.split(".")[0]
        return first == field if field else first not in real and not first.startswith("sys_")
    for where, table, part, key in list(conditions(bp)):
        if table == entity and any(gone(c.get("field", "sys_")) for c in part[key]):
            part[key] = [c for c in part[key] if not gone(c.get("field", "sys_"))]
            if not part[key]:
                del part[key]
            also.append(f"{where}: a condition went")
    for n, f, x in _choices(bp, entity):
        if x["choices"].get("sort") and gone(x["choices"]["sort"]):
            del x["choices"]["sort"]
            also.append(f"fields.{n}.{f}.choices: sorted by the name again")
        if not x["choices"]:
            del x["choices"]
    return also


def _choices(bp: dict[str, Any], entity: str) -> Iterator[tuple[str, str, dict[str, Any]]]:
    entities = bp["data_model"]["entities"]
    for n, fields in bp.get("fields", {}).items():
        for f, x in fields.items():
            if "choices" in x and entities.get(n, {}).get("fields", {}).get(f, {}).get("to") == entity:
                yield n, f, x


def problems(bp: dict[str, Any], given: Callable[[dict, str, str], bool], filters: Callable[..., list[str]]) -> list[str]:
    """``given``: is the value worked out by the application? ``filters``: checks conditions on one table."""
    entities, out = bp["data_model"]["entities"], []

    def must(n: str, f: str) -> bool:
        spec = entities[n]["fields"][f]
        return bool(spec.get("required")) and not given(bp, n, f)

    for n, fields in bp.get("fields", {}).items():
        for f, x in fields.items():
            spec = entities.get(n, {}).get("fields", {}).get(f)
            if spec is None:
                continue  # named elsewhere
            at = f"fields.{n}.{f}"
            if x.get("widget") and x["widget"] not in widgets(spec):
                out.append(f"{at}.widget: {x['widget']} does not fit this field. Possible: {', '.join(widgets(spec)) or 'only the standard control'}.")
            if x.get("read_only") and must(n, f) and spec.get("default") is None:
                out.append(f"{at}.read_only: the field is required, so somebody has to fill it in. Give it a value at the start.")
            if x.get("read_only") and x.get("write_roles"):
                out.append(f"{at}.read_only: nobody changes this field, so it cannot name who changes it.")
            if x.get("show_if") and must(n, f):
                out.append(f"{at}.show_if: the field is required, so it must always be shown. A business rule can require it only in some cases.")
            if "choices" in x:
                if spec["type"] != "reference":
                    out.append(f"{at}.choices: only a field that chooses from another table has them.")
                elif (sort := x["choices"].get("sort")) and sort not in entities[spec["to"]]["fields"]:
                    out.append(f"{at}.choices.sort: {sort!r} is not a field of {spec['to']}.")
    for n, s in bp.get("screens", {}).items():
        for i, section in enumerate(s.get("sections", []) if n in entities else [], 1):
            for f in section["fields"] if section.get("show_if") else []:
                if f in entities[n]["fields"] and must(n, f):
                    out.append(f"screens.{n}.sections[{i}].show_if: the section has the required field {f}, so it must always be shown.")
    for where, table, part, key in conditions(bp):
        if table in entities:
            out += filters(where, table, part[key], entities, where.split(".")[1] if key == "where" else "")
            if key == "show_if":
                out += [f"{where}: a form looks at its own fields only." for c in part[key] if set(c) - {"field", "op", "value"} or c.get("field", "sys_").startswith("sys_")]
    return out


def needs(bp: dict[str, Any], entity: str) -> dict[str, list[str]]:
    """Field -> the fields that decide whether it is shown."""
    out = {f: [c.get("field", "") for c in x.get("show_if", [])] for f, x in bp.get("fields", {}).get(entity, {}).items()}
    for section in bp.get("screens", {}).get(entity, {}).get("sections", []):
        for f in section["fields"]:
            out.setdefault(f, []).extend(c.get("field", "") for c in section.get("show_if", []))
    return out


def layout(app: dict[str, Any], bp: dict[str, Any]) -> dict[str, Any]:
    """What the user interface needs beside the answers of the server. It holds no text of a field, so it tells nobody more than the server does."""
    out = {}
    for n in app["entities"]:
        s, facts = bp.get("screens", {}).get(n, {}), bp.get("fields", {}).get(n, {})
        sections = [{"fields": x["fields"], "fold": x.get("fold", False), "note": x.get("note", ""), "note_ar": x.get("note_ar") or x.get("note", ""), "show": x.get("show_if", [])}
                    for x in s.get("sections", [])]
        fields = {f: {"widget": x.get("widget", ""), "hint": x.get("hint", ""), "hint_ar": x.get("hint_ar") or x.get("hint", ""), "width": x.get("width", 1), "show": x.get("show_if", [])}
                  for f, x in facts.items() if any(x.get(k) for k in ("widget", "hint", "hint_ar", "show_if")) or x.get("width", 1) > 1}
        plain = not any(x["fold"] or x["note"] or x["note_ar"] or x["show"] for x in sections)
        if fields or not plain or s.get("layout", "page") != "page":
            out[n] = {"layout": s.get("layout", "page"), "sections": [] if plain else sections, "fields": fields}
    return out
