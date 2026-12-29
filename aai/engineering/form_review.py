"""A look at the form and the list of one table: what is good, and what would be better. Nothing here changes a blueprint by itself.

Every proposal is one small change with its place, the value before and after, and a reason in both languages, so a person can take or
leave each one. ``kind`` "look" changes only what people see. ``kind`` "data" touches what may be stored or chosen; it is never taken
together with others and always needs its own yes. Renaming and removing are not among the possible changes at all."""

from __future__ import annotations

import copy
import re
from typing import Any

from . import blueprint, screen_layout

# What a proposal may touch, by the third and later parts of its place.
LOOK_FIELD = ("label", "label_ar", "help", "help_ar", "hint", "hint_ar", "widget", "width", "format")
LOOK_SCREEN = ("sections", "layout", "columns", "sort", "descending")
DATA_FIELD = ("filter_by", "choices", "show_if", "read_only")
DATA_COLUMN = ("required", "length", "min", "max", "values", "default", "unique")

NAMED = [  # words in the name of a field, the format they mean, an example of it
    ("email", re.compile(r"(^|_)e?_?mail(_|$)"), "text", "name@example.com"), ("phone", re.compile(r"(^|_)(phone|mobile|telephone|tel|fax)(_|$)"), "text", "+971 50 000 0000"),
    ("url", re.compile(r"(^|_)(url|website|web_address|homepage)(_|$)"), "text", "https://example.com"),
    ("currency", re.compile(r"(^|_)(price|amount|fee|salary|cost|budget|revenue|balance|paid)(_|$)"), "decimal", ""), ("percent", re.compile(r"(^|_)(percent|percentage|rate_percent|discount_percent)(_|$)"), "decimal", "")]
OPEN = re.compile(r"^(is_)?(active|enabled|available)$")
CLOSED = re.compile(r"^(is_)?(blocked|inactive|disabled|archived|locked)$")
GROUPS = [  # where a field belongs when a long form is divided
    ("Contact and address", "التواصل والعنوان", re.compile(r"mail|phone|mobile|address|street|city|area|country|emirate|region|postal|website|contact")),
    ("Dates and amounts", "التواريخ والمبالغ", re.compile(r"date|_on$|_at$|_until$|from|until|price|amount|fee|salary|cost|total|budget|quantity|percent|tax|discount")),
    ("Notes", "ملاحظات", re.compile(r"note|remark|comment|description|reason|instruction"))]


def _change(kind: str, title: str, title_ar: str, path: list[str], before: Any, after: Any, source: str = "check") -> dict[str, Any]:
    return {"id": ".".join(map(str, path)), "kind": kind, "source": source, "title": title, "title_ar": title_ar, "path": path, "before": before, "after": after}


def review(bp: dict[str, Any], entity: str) -> dict[str, Any]:
    """``checks``: what was looked at and whether it is good. ``changes``: what would make it better."""
    e, facts, screen = bp["data_model"]["entities"][entity], bp.get("fields", {}).get(entity, {}), bp.get("screens", {}).get(entity, {})
    entities, changes, checks = bp["data_model"]["entities"], [], []
    name = lambda f: facts.get(f, {}).get("label") or blueprint.words(f)  # noqa: E731
    given = lambda f: blueprint._given(bp, entity, f)  # noqa: E731

    def look(f: str, key: str, after: Any, title: str, title_ar: str, kind: str = "look") -> None:
        changes.append(_change(kind, f"{name(f)}: {title}", f"{facts.get(f, {}).get('label_ar') or name(f)}: {title_ar}", ["fields", entity, f, key], facts.get(f, {}).get(key), after))

    def check(good: bool, title: str, title_ar: str) -> None:
        checks.append({"good": bool(good), "title": title, "title_ar": title_ar})

    before = 0
    for f, s in e["fields"].items():
        x = facts.get(f, {})
        found = next(((form, example) for form, rx, kind, example in NAMED if kind == s["type"] and rx.search(f)), None)
        if found and not x.get("format") and not s.get("values"):
            look(f, "format", found[0], f"shown as {found[0]}, so telephones offer the fitting keyboard and lists show it properly", "تنسيق مناسب، فتعرض الهواتف لوحة المفاتيح المناسبة وتظهر القيمة بشكل صحيح")
            if found[1] and not x.get("hint"):
                look(f, "hint", found[1], "an example in the empty field", "مثال في الحقل الفارغ")
        elif s["type"] == "text" and not x.get("format") and not s.get("values") and (s.get("length", 0) >= 400 or (s.get("length", 0) >= 200 and GROUPS[2][2].search(f))):
            look(f, "format", "multiline", "a larger field for a long text", "حقل أكبر للنص الطويل")
    check(len(changes) == before, "Fields are shown as what they are", "تظهر الحقول بالشكل المناسب لمحتواها")

    before = len(changes)
    for f, s in e["fields"].items():
        if facts.get(f, {}).get("widget") or given(f):
            continue
        if s["type"] == "boolean" and s.get("required"):
            look(f, "widget", "switch", "a switch instead of a list with yes and no", "مفتاح بدلاً من قائمة بنعم ولا")
        elif 2 <= len(s.get("values") or []) <= 4:
            look(f, "widget", "radio" if sum(len(str(v)) for v in s["values"]) > 24 else "buttons", "few choices, all visible at once", "خيارات قليلة تظهر كلها معاً")
    check(len(changes) == before, "Few choices are visible without opening a list", "الخيارات القليلة ظاهرة دون فتح قائمة")

    before = len(changes)
    for f, s in e["fields"].items():
        if s["type"] != "reference" or s["to"] not in entities or s.get("on_delete") == "cascade":  # the record above is given, not chosen
            continue
        x, target = facts.get(f, {}), entities[s["to"]]["fields"]
        parents = [(p, link) for p, o in e["fields"].items() if p != f and o["type"] == "reference" for link, t in target.items() if t["type"] == "reference" and t["to"] == o["to"]]
        if not x.get("filter_by") and len(parents) == 1 and not _reaches(facts, parents[0][0], f):
            look(f, "filter_by", {parents[0][0]: parents[0][1]}, f"offers only what belongs to {name(parents[0][0])}", f"يعرض فقط ما يتبع {facts.get(parents[0][0], {}).get('label_ar') or name(parents[0][0])}", "data")
        states = [(k, OPEN.match(k) is not None) for k, t in target.items() if t["type"] == "boolean" and (OPEN.match(k) or CLOSED.match(k))]
        if not x.get("choices", {}).get("where") and states:
            look(f, "choices", {**x.get("choices", {}), "where": [{"field": states[0][0], "op": "=", "value": states[0][1]}]}, "offers only records that are in use", "يعرض فقط السجلات المستخدمة", "data")
    check(len(changes) == before, "Lists offer only what fits", "تعرض القوائم ما يناسب فقط")

    placed = [f for s in screen.get("sections", []) for f in s["fields"]] or list(e["fields"])
    sections = screen.get("sections") or []
    long_form = len(placed) > 8 and len(sections) < 2
    if long_form:
        divided = _divided(bp, entity, placed, sections)
        if len(divided) > 1:
            changes.append(_change("look", "A long form in sections with a heading each", "نموذج طويل مقسَّم إلى أقسام لكل منها عنوان", ["screens", entity, "sections"], sections or None, divided))
    check(not long_form, "A long form is divided into sections", "النموذج الطويل مقسَّم إلى أقسام")
    wordless = [i for i, s in enumerate(sections) if len(sections) > 1 and not s["title"].strip()]
    check(not wordless, "Every section has a heading", "لكل قسم عنوان")
    crowded = len(sections) >= 4 and len(placed) >= 14 and screen.get("layout", "page") == "page"
    if crowded:
        changes.append(_change("look", "Many sections, one at a time in tabs", "أقسام كثيرة تظهر في علامات تبويب", ["screens", entity, "layout"], None, "tabs"))
    check(not crowded, "Nobody has to scroll through a very long page", "لا حاجة إلى التمرير في صفحة طويلة جداً")

    columns = screen.get("columns") or [f for f in e["fields"] if facts.get(f, {}).get("format") != "multiline"][:7]
    fine = [f for f in columns if facts.get(f, {}).get("format") != "multiline"][:8]
    if screen.get("columns") and fine != columns and fine:
        changes.append(_change("look", "A list with at most eight short columns", "قائمة بثمانية أعمدة قصيرة على الأكثر", ["screens", entity, "columns"], columns, fine))
    check(fine == columns, "The list can be read at a glance", "تُقرأ القائمة بنظرة واحدة")

    speaks = bp.get("localization", {}).get("languages", ["en"])
    if "ar" in speaks:
        check(all(facts.get(f, {}).get("label_ar") for f in e["fields"]) and all(s.get("title_ar") for s in sections if s["title"]), "Every text is there in Arabic", "كل نص متوفر بالعربية")
    check(all(facts.get(f, {}).get("label") for f in e["fields"]), "Every field has a name for people", "لكل حقل اسم مفهوم")
    free = [f for f, s in e["fields"].items() if f in placed and s.get("required") and s["type"] in ("text", "reference") and not s.get("values") and not given(f)]
    check(not free or any(facts.get(f, {}).get("help") or facts.get(f, {}).get("hint") for f in placed), "The form explains or shows an example where it helps", "يشرح النموذج أو يعرض مثالاً حيث يفيد ذلك")
    return {"checks": checks, "changes": changes}


def _reaches(facts: dict[str, Any], start: str, goal: str) -> bool:
    seen, todo = set(), [start]
    while todo:
        f = todo.pop()
        if f == goal:
            return True
        if f not in seen:
            seen.add(f)
            todo += [*facts.get(f, {}).get("filter_by", {}), *facts.get(f, {}).get("compute", {}).get("fields", [])]
    return False


def _divided(bp: dict[str, Any], entity: str, placed: list[str], sections: list[dict]) -> list[dict[str, Any]]:
    x, e = bp.get("entities", {}).get(entity, {}), bp["data_model"]["entities"][entity]["fields"]
    title = x.get("label") or blueprint.words(entity)
    first = sections[0] if sections else {"title": title, "title_ar": x.get("label_ar") or title, "columns": 2}
    parts: list[list[str]] = [[] for _ in range(len(GROUPS) + 1)]
    for f in placed:
        by = e[f]["type"]
        at = next((i for i, (_t, _a, rx) in enumerate(GROUPS, 1) if rx.search(f)), 2 if by in ("date", "datetime", "decimal") else 0)
        parts[0 if f in x.get("title", []) else at].append(f)
    for i in range(1, len(parts)):  # a heading over a single field is noise
        if len(parts[i]) < 2:
            parts[0] += parts[i]
            parts[i] = []
    if not parts[0]:
        return []
    return [{**first, "fields": parts[0]}] + [{"title": t, "title_ar": a, "columns": 2, "fields": p} for (t, a, _rx), p in zip(GROUPS, parts[1:], strict=True) if p]


def kind_of(path: list[Any]) -> str | None:
    """"look" or "data" for a permitted place, otherwise None."""
    if len(path) == 4 and path[0] == "fields":
        return "look" if path[3] in LOOK_FIELD else "data" if path[3] in DATA_FIELD else None
    if len(path) == 3 and path[0] == "screens":
        return "look" if path[2] in LOOK_SCREEN else None
    if len(path) == 6 and path[:2] == ["data_model", "entities"] and path[3] == "fields":
        return "data" if path[5] in DATA_COLUMN else None
    return None


def _at(bp: dict[str, Any], path: list[Any]) -> Any:
    node: Any = bp
    for k in path:
        node = node.get(k) if isinstance(node, dict) else None
    return copy.deepcopy(node)


def _placed(bp: dict[str, Any], entity: str) -> list[str]:
    return sorted(f for s in bp.get("screens", {}).get(entity, {}).get("sections", []) for f in s["fields"]) or sorted(bp["data_model"]["entities"][entity]["fields"])


def apply(bp: dict[str, Any], changes: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """A new blueprint with the changes that were taken, and those that were left out with the reason. The given one stays as it is.

    Each change is tried by itself: it must be permitted, and it must not bring a mistake that was not there before."""
    out, refused = copy.deepcopy(bp), []
    wrong = set(blueprint.problems(out))
    for c in changes:
        path, after = c.get("path") or [], c.get("after")
        reason = ""
        if not (isinstance(path, list) and all(isinstance(k, str) for k in path) and kind_of(path)):
            reason = "This place cannot be changed by a proposal."
        elif (entity := path[2] if path[0] == "data_model" else path[1]) not in out["data_model"]["entities"]:
            reason = f"There is no table {entity}."
        elif path[0] != "screens" and (field := path[4] if path[0] == "data_model" else path[2]) not in out["data_model"]["entities"][entity]["fields"]:
            reason = f"There is no field {field}."
        if not reason:
            new = copy.deepcopy(out)
            node = new
            for k in path[:-1]:
                node = node.setdefault(k, {})
            if after in (None, "", [], {}):
                node.pop(path[-1], None)
            else:
                node[path[-1]] = copy.deepcopy(after)
            fresh = [p for p in blueprint.problems(new) if p not in wrong]
            if fresh:
                reason = fresh[0]
            elif path[0] == "screens" and path[2] == "sections" and _placed(new, path[1]) != _placed(out, path[1]):
                reason = "The new arrangement would lose or add a field."
            else:
                out = new
        if reason:
            refused.append({"id": str(c.get("id") or ".".join(map(str, path)) if isinstance(path, list) else ""), "reason": reason})
    return out, refused


def proposed(bp: dict[str, Any], items: list[tuple[list[Any], Any, str, str]], source: str = "model") -> list[dict[str, Any]]:
    """Proposals of somebody else (path, after, title, title in Arabic): only those that are permitted, new and correct."""
    out, seen = [], set()
    for path, after, title, title_ar in items:
        kind = kind_of(path)
        key = ".".join(map(str, path))
        if kind is None or key in seen or after in (None, "", [], {}) or _at(bp, path) == after:
            continue
        c = _change(kind, title, title_ar, path, _at(bp, path), after, source)
        if not apply(bp, [c])[1]:
            seen.add(key)
            out.append(c)
    return out


def sensible(bp: dict[str, Any]) -> list[str]:
    """Better defaults for tables that nobody arranged yet, in place. Only what people see changes. Returns the names of these tables."""
    done = []
    for n in list(bp["data_model"]["entities"]):
        if bp.get("screens", {}).get(n) or bp.get("fields", {}).get(n):
            continue
        changes = [c for c in review(bp, n)["changes"] if c["kind"] == "look"]
        new, _refused = apply(bp, changes)
        if new != bp:
            bp.clear()
            bp.update(new)
            done.append(n)
    return done
