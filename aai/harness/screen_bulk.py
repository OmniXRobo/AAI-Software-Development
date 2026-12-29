"""The screens after the approved one, several in one answer of the local model.

One screen at a time, with every label in two languages, is an answer of 2000 tokens and more, and an Arabic word that is missing means the
whole answer again. Here the model gives only what it alone can know (the fields, columns and buttons, in a short form and in English). AAI adds
the rest: titles, roles, which story a screen serves, test ids, and the Arabic words of all screens together, each word once. The approved
screen is shown to the model as the example. What the model does not give in this way is described by the longer way of screen_batches."""
from __future__ import annotations

import json
import re
from typing import Any

from ..pipeline.breakdown import _stems

BULK = "Describe several screens of ONE business application in a short form"
SIZES = (4, 1)
ROOM = 1800  # characters of stories for one screen
TOKENS = 700  # of the answer for one screen
SHAPE = ('{"screens": [{"id": "...", "layout": "form|list|details|approval|analytics", "purpose": "one short sentence", "fields": ["Label*|type|example value, or the choices'
         ' of a select"], "columns": ["..."], "rows": [["..."], ["..."]], "actions": ["..."], "error": "one message", "success": "one message"}]}')
DANGER = re.compile(r"\b(?:delete|remove|reject|cancel|deactivate|terminate|revoke|suspend)\b", re.I)
SAMPLE = {"date": "2026-03-15", "email": "sample.person@example.com", "tel": "+971 50 000 0000", "number": "10"}


def title(sid: str) -> str:
    return sid.replace("-", " ").capitalize()


def short(spec: dict[str, Any]) -> dict[str, Any]:
    """A described screen in the short form: the example for the others."""
    fields = [f"{f['label']}{'*' if f['required'] else ''}|{f['type']}|{', '.join(f['options']) if f['options'] else f['sample']}".rstrip("|") for f in spec["fields"]]
    said = {k: next((m["text"] for m in spec["messages"] if m["kind"] == k), "") for k in ("error", "success")}
    out = {"id": spec["id"], "layout": spec["layout"], "purpose": spec["purpose"], "fields": fields, "columns": [c["label"] for c in spec["columns"]],
           "rows": spec["rows"][:2], "actions": [a["label"] for a in spec["actions"]], **said}
    return {k: v for k, v in out.items() if v}


def question(asked: list[dict[str, Any]], master: dict[str, Any] | None, wrap: Any) -> str:
    """``asked``: [{"id": screen, "stories": [what the design needs of a story]}]."""
    like = ("\nAPPROVED SCREEN (an example of the form; use the same words for the same things)\n" + wrap(json.dumps(short(master), ensure_ascii=False)[:2500])) if master else ""
    return (f"{BULK}. Return exactly one JSON object: {SHAPE}. One entry for every screen below, with its id. English only. '*' marks a required field."
            " Types: text, number, date, time, datetime, email, tel, select, textarea, checkbox, file. A list, approval or analytics screen needs columns and 2 example rows;"
            " a form needs every field the user enters; details show the fields of one record. 'actions' are the buttons, the main one first. Use only the stories;"
            " do not invent rules. Example values are invented, never real people. Leave out empty keys." + like
            + "\nSCREENS\n" + wrap(json.dumps(asked, ensure_ascii=False)))


def _field(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        more = value.get("options") or value.get("choices") or value.get("example") or value.get("sample") or ""
        parts = [str(value.get("label") or value.get("name") or "") + ("*" if value.get("required") is True else ""), str(value.get("type") or "text"),
                 ", ".join(map(str, more)) if isinstance(more, list) else str(more)]
    else:
        parts = [p.strip() for p in str(value).split("|", 2)]
    label, kind, more = (parts + ["", ""])[:3]
    required, label, kind = "*" in label, label.replace("*", "").strip(" :"), kind.strip().lower() or "text"
    if not label:
        return None
    choices = [c.strip() for c in re.split(r"[,;|/]", more) if c.strip()] if kind in ("select", "dropdown", "radio", "enum", "lookup") else []
    sample = SAMPLE.get(kind, "") if kind == "date" and not re.fullmatch(r"\d{4}-\d\d-\d\d", more) or not more else more
    return {"label": label, "type": kind if choices or kind not in ("select", "dropdown", "radio", "enum", "lookup") else "text", "required": required, "options": choices,
            "sample": "" if choices else sample}


def full(item: dict[str, Any], sid: str, stories: list[dict[str, Any]]) -> dict[str, Any]:
    """The short form as the description that screen_batches.parse_screen checks."""
    listed = lambda key: item[key] if isinstance(item.get(key), list) else []  # noqa: E731
    stems = {str(s["id"]): _stems(f"{s.get('title') or ''} {s.get('i_want') or ''}") for s in stories}
    actions: list[dict[str, Any]] = []
    for a in listed("actions"):
        label = str(a.get("label") or "" if isinstance(a, dict) else a).split("|")[0].strip(" *")
        if label:
            best = max(stems, key=lambda i: len(stems[i] & _stems(label)), default="")  # noqa: B023
            actions.append({"label": label, "kind": "danger" if DANGER.search(label) else "secondary" if any(x["kind"] == "primary" for x in actions) else "primary",
                            "story": best if best and stems[best] & _stems(label) else ""})
    columns = [c.get("label") if isinstance(c, dict) else str(c).split("|")[0].strip(" *") for c in listed("columns")]
    return {"title": title(sid), "layout": item.get("layout"), "purpose": item.get("purpose"), "roles": list(dict.fromkeys(str(s["as_a"]) for s in stories if s.get("as_a"))),
            "fields": [f for x in listed("fields") if (f := _field(x))], "columns": columns, "rows": listed("rows"), "actions": actions,
            "messages": [{"kind": k, "text": item[k]} for k in ("error", "success") if isinstance(item.get(k), str) and item[k].strip()],
            "covers": {str(s["id"]): str(s.get("i_want") or s.get("title") or "Shown on this screen") for s in stories}}
