"""Acceptance criteria as items of their own: User Story -> Acceptance Criteria (AC 01, AC 02 ...) -> Test Cases.

A criterion is ``{"id": "AC 01", "title": "...", "description": "..."}`` inside its story in
``docs/aai/user_stories.json``; ids are unique within the story, and ``US-001/AC 01`` names one everywhere else. A test
case names its criterion in ``criterion_id``. Projects made before this format hold criteria as plain strings: they are
read as criteria with a title and no description, and are never rewritten.
"""

from __future__ import annotations

import re
from typing import Any

MIN_CHARS, MIN_WORDS, MAX_TITLE = 80, 12, 120
_ID = re.compile(r"^\s*AC[\s_-]*0*(\d{1,3})\s*$", re.I)


def make_id(n: int) -> str:
    return f"AC {n:02d}"


def clean_id(value: Any) -> str:
    """'AC-1', 'ac 01' and 'AC01' are all 'AC 01'; anything else is returned as it is."""
    m = _ID.match(str(value or ""))
    return make_id(int(m.group(1))) if m else str(value or "").strip()


def ref(story_id: Any, criterion_id: Any) -> str:
    return f"{story_id}/{criterion_id}"


def of(story: dict[str, Any]) -> list[dict[str, str]]:
    """The story's criteria as {id, title, description}, whichever format the file uses."""
    out = []
    raw = story.get("acceptance_criteria")
    for n, c in enumerate(raw if isinstance(raw, list) else [], 1):
        if isinstance(c, dict):
            out.append({"id": clean_id(c.get("id")) or make_id(n), "title": str(c.get("title") or "").strip(),
                        "description": str(c.get("description") or "").strip()})
        else:
            out.append({"id": make_id(n), "title": str(c).strip(), "description": ""})
    return out


def detailed(story: dict[str, Any]) -> bool:
    """True when the story uses the title-and-description format."""
    raw = story.get("acceptance_criteria")
    return isinstance(raw, list) and bool(raw) and all(isinstance(c, dict) for c in raw)


def text(criterion: dict[str, str], limit: int = 0) -> str:
    """One line for a prompt or a document: 'AC 01 Title: description'."""
    d = " ".join(criterion["description"].split())
    if limit and len(d) > limit:
        d = d[:limit].rsplit(" ", 1)[0] + " ..."
    return f"{criterion['id']} {criterion['title']}" + (f": {d}" if d else "")


def lines(story: dict[str, Any], limit: int = 0) -> list[str]:
    return [text(c, limit) for c in of(story)]


def titles(story: dict[str, Any]) -> list[str]:
    return [c["title"] for c in of(story)]


def number(stories: Any) -> None:
    """Give every title-and-description criterion its id (in place). Ids the file already uses are kept, because test
    cases and TFS items refer to them."""
    for s in stories if isinstance(stories, list) else []:
        raw = s.get("acceptance_criteria") if isinstance(s, dict) else None
        items = [c for c in raw if isinstance(c, dict)] if isinstance(raw, list) else []
        used = set()
        for c in items:
            if c.get("id"):
                c["id"] = clean_id(c["id"])
                used.add(c["id"])
        n = 0
        for i, c in enumerate(items):
            if not c.get("id"):
                n += 1
                while make_id(n) in used:
                    n += 1
                used.add(make_id(n))
                items[i] = {"id": make_id(n), **{k: v for k, v in c.items() if k != "id"}}
        if items:
            it = iter(items)
            s["acceptance_criteria"] = [next(it) if isinstance(c, dict) else c for c in raw]


def format_problems(raw: Any) -> list[str]:
    """What makes the list unreadable (checked on every save)."""
    if not isinstance(raw, list) or not raw:
        return ["'acceptance_criteria' must be a non-empty list of {title, description}"]
    out, ids = [], set()
    for n, c in enumerate(raw, 1):
        if isinstance(c, str) and c.strip():
            continue
        if not isinstance(c, dict) or not all(isinstance(c.get(k), str) and c[k].strip() for k in ("title", "description")):
            out.append(f"'acceptance_criteria' item {n} needs a 'title' and a 'description'")
            continue
        cid = clean_id(c.get("id"))
        if cid and cid in ids:
            out.append(f"'acceptance_criteria' uses the id {cid} twice")
        ids.add(cid)
    return out


def detail_problems(story: dict[str, Any]) -> list[str]:
    """Why the story's criteria are not detailed enough to build and test from."""
    if not detailed(story):
        return ["its acceptance criteria have no title and description"]
    out, seen_t, seen_d = [], set(), set()
    for c in of(story):
        title, desc = c["title"], " ".join(c["description"].split())
        key = title.lower().rstrip(".")
        if not title or len(title) > MAX_TITLE:
            out.append(f"{c['id']}: the title must have 1 to {MAX_TITLE} characters")
        extra = desc[len(key):] if key and desc.lower().startswith(key) else desc
        if len(extra) < MIN_CHARS or len(desc.split()) < MIN_WORDS:
            out.append(f"{c['id']} '{title[:50]}': the description is too short or only repeats the title")
        if key in seen_t:
            out.append(f"{c['id']}: another criterion of the story has the same title")
        if desc.lower() in seen_d:
            out.append(f"{c['id']}: another criterion of the story has the same description")
        seen_t.add(key)
        seen_d.add(desc.lower())
    return out


def link_cases(cases: Any, stories: Any) -> None:
    """Complete each case's link (in place): 'AC-1' becomes 'AC 01', and a case that gives only the criterion's number
    gets its id."""
    by = {str(s.get("id")): of(s) for s in stories if isinstance(s, dict)} if isinstance(stories, list) else {}
    for c in cases if isinstance(cases, list) else []:
        if not isinstance(c, dict):
            continue
        if c.get("criterion_id"):
            c["criterion_id"] = clean_id(c["criterion_id"])
            continue
        items, n = by.get(str(c.get("story_id"))) or [], c.get("criterion")
        if type(n) is int and 1 <= n <= len(items):
            c["criterion_id"] = items[n - 1]["id"]


def case_problems(cases: list[dict[str, Any]], stories: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """(wrong links, criteria without a test case), for the stories that use the title-and-description format."""
    known = {str(s["id"]): [c["id"] for c in of(s)] for s in stories if isinstance(s, dict) and detailed(s)}
    wrong, covered = [], set()
    for c in cases:
        ids = known.get(str(c.get("story_id")))
        if ids is None:
            continue
        cid = clean_id(c.get("criterion_id"))
        if cid not in ids:
            wrong.append(f"test case {c.get('id')} " + (f"references unknown acceptance criterion {cid}" if cid else
                         "does not name its acceptance criterion in 'criterion_id'")
                         + f" (story {c.get('story_id')} has {', '.join(ids)})")
        covered.add((str(c.get("story_id")), cid))
    return wrong, [f"acceptance criterion {ref(sid, cid)} has no test case" for sid, ids in known.items()
                   for cid in ids if (sid, cid) not in covered]


def tree(stories: Any, cases: Any, tfs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Story -> criteria -> test cases for the screens, with what is missing. ``tfs``: the pipeline's TFS id maps."""
    tfs = tfs or {}
    stories = [s for s in stories if isinstance(s, dict)] if isinstance(stories, list) else []
    cases = [dict(c) for c in cases if isinstance(c, dict)] if isinstance(cases, list) else []
    link_cases(cases, stories)

    def case(c: dict[str, Any]) -> dict[str, Any]:
        return {"id": c.get("id"), "title": c.get("title"), "type": c.get("type", "functional"),
                "scenario": c.get("scenario"), "tfs_id": (tfs.get("test_cases") or {}).get(c.get("id"))}
    out, n_criteria, uncovered, brief = [], 0, [], []
    for s in stories:
        sid = str(s.get("id"))
        mine = [c for c in cases if str(c.get("story_id")) == sid]
        items = []
        for c in of(s):
            tests = [case(x) for x in mine if x.get("criterion_id") == c["id"]]
            items.append({**c, "tests": tests, "tfs_id": (tfs.get("acceptance_criteria") or {}).get(ref(sid, c["id"]))})
            if cases and not tests:
                uncovered.append(ref(sid, c["id"]))
        n_criteria += len(items)
        if detail_problems(s):
            brief.append(sid)
        ids = {c["id"] for c in items}
        out.append({"id": sid, "title": s.get("title"), "epic": s.get("epic"), "feature": s.get("feature"),
                    "as_a": s.get("as_a"), "i_want": s.get("i_want"), "so_that": s.get("so_that"),
                    "tfs_id": (tfs.get("user_stories") or {}).get(sid), "criteria": items,
                    "unlinked_tests": [case(x) for x in mine if x.get("criterion_id") not in ids]})
    return {"stories": out, "counts": {"stories": len(out), "criteria": n_criteria, "test_cases": len(cases)},
            "criteria_without_tests": uncovered, "stories_without_detail": brief}
