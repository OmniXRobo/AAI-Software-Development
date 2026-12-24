"""Template text that an agent (or a person) saved instead of real content.

Found on the intranet PC (task #100): the requirements were "[Description of Business Rule 1]", the user stories
"[Title of User Story 1 ...]", and both were accepted, approved and handed to every later stage. Only text that cannot be
meant is reported: buttons such as [Add Driver], markdown links, checkboxes and codes stay allowed.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterator

KINDS = {"requirements", "user_stories", "test_cases"}
_NOUN = (r"title|name|description|summary|goal|benefit|reason|role|type|value|objective|purpose|details?|text|content|"
         r"explanation|list|steps?|criteri(?:on|a)|condition|expected result|عنوان|وصف|اسم")
# "[Description of Business Rule 1]", "[Insert the text here]", "[Your company]"
_BRACKET = re.compile(rf"\[\s*(?:(?:the|a|an|short|brief|detailed|specific)\s+)*(?:(?:{_NOUN})\s+(?:of|for|here|goes)\b[^\[\]\n]{{0,120}}|"
                      r"(?:insert|specify|describe|fill in|provide|write|enter|add)\s+(?:the|your|a|an|any)\b[^\[\]\n]{0,120}|"
                      r"your\s+[^\[\]\n]{1,80}|[^\[\]\n]{1,80}\bhere)\s*(?:\.{3}|…)?\s*\](?!\()", re.I)
_LOREM = re.compile(r"\blorem ipsum\b", re.I)
# The whole value: "User Story 1", "Title", "TBD", "[specific user]", "<role>", "..."
_WHOLE = re.compile(r"(?:(?:user story|business rule|acceptance criteri(?:on|a)|test case|requirement)\s*#?\d*(?:\s+(?:title|name|"
                    r"description))?|title|description|tbd|tbc|todo|to be (?:defined|determined|decided|added|completed)|"
                    r"string|text|placeholder|example|xxx+|\.{2,}|…|\[[^\[\]]+\]|<[^<>]+>)\s*[.:]?", re.I)
_FIELDS = {"user_stories": ("epic", "feature", "title", "as_a", "i_want", "so_that", "business_objective"),
           "test_cases": ("title",), "business_rules": ("name", "description")}


def _code(text: str) -> str:
    """Without code, so that a syntax example in a document is not taken for a gap."""
    return re.sub(r"```.*?```|`[^`\n]*`", " ", text, flags=re.S)


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def find(text: str) -> list[str]:
    """The template parts of a text, in order, each once."""
    text = _code(text)
    return list(dict.fromkeys(" ".join(m.group(0).split())[:80] for rx in (_BRACKET, _LOREM) for m in rx.finditer(text)))


def item_problems(kind: str, item: Any) -> list[str]:
    """Why one story, test case or business rule is a template and not a real one."""
    if not isinstance(item, dict):
        return []
    out = [f"'{f}' is only \"{v.strip()[:60]}\"" for f in _FIELDS.get(kind, ())
           if isinstance(v := item.get(f), str) and v.strip() and _WHOLE.fullmatch(v.strip())]
    raw = item.get("acceptance_criteria")
    for n, c in enumerate(raw if isinstance(raw, list) else [], 1):
        for v in (c.get("title"), c.get("description")) if isinstance(c, dict) else (c,):
            if isinstance(v, str) and v.strip() and _WHOLE.fullmatch(v.strip()):
                out.append(f"acceptance criterion {n} is only \"{v.strip()[:60]}\"")
                break
    return out + [f"it contains {x}" for s in _strings(item) for x in find(s)][:3]


def problems(kind: str, content: str) -> list[str]:
    """For a whole document. Empty when there is no template text in it (or the kind is not checked)."""
    if kind not in KINDS:
        return []
    if kind == "requirements":
        found = find(content)
        return [f"This is a template, not requirements: {', '.join(found[:6])}" + (f" and {len(found) - 6} more" if
                len(found) > 6 else "") + ". Write the real text. Where the request does not say it, write what is"
                " missing as 'OPEN QUESTION: ...'."] if found else []
    try:
        items = json.loads(content)
    except ValueError:
        return []
    out = []
    for item in items if isinstance(items, list) else []:
        why = item_problems(kind, item)
        if why:
            out.append(f"{item.get('id')} is a template, not a real entry: {'; '.join(why[:3])}. Write the real text")
    return out


def template_ids(kind: str, items: Any) -> list[str]:
    """The ids of the entries that hold only template text."""
    return [str(i.get("id")) for i in items if isinstance(i, dict) and item_problems(kind, i)] if isinstance(items, list) else []
