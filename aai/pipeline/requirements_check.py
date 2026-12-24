"""What is missing, unclear, double or contradictory in the user stories, and how far each story has come.

AAI finds these points itself by fixed rules, without a model, so the same stories always give the same findings. A finding
is a question for the person who approves the stories: only what cannot work at all (a dependency on an unknown story, a
circle of dependencies) is refused when an agent saves the stories. Besides the required fields a story may say:

  business_objective, preconditions, main_flow, alternative_flows, exception_flows, data_requirements : lists of texts
  (business_objective is one text)          rules: business rule keys          depends_on: story ids
"""

from __future__ import annotations

import re
from typing import Any

from . import criteria

LISTS = ("preconditions", "main_flow", "alternative_flows", "exception_flows", "data_requirements", "rules", "depends_on")
EXPECTED = {"business_objective": "the business objective", "preconditions": "the preconditions", "main_flow": "the main flow",
            "exception_flows": "what happens when something goes wrong", "data_requirements": "the data it needs",
            "priority": "the priority"}
# Words that two people read differently. Each needs a number, a name or a list instead.
VAGUE = ("appropriate", "appropriately", "as needed", "as required", "if necessary", "if possible", "fast", "quickly", "quick", "easy", "easily", "user-friendly",
         "user friendly", "intuitive", "flexible", "efficient", "efficiently", "robust", "seamless", "seamlessly", "several", "some", "various", "etc", "and so on",
         "and/or", "adequate", "reasonable", "normally", "usually", "sometimes", "soon", "tbd", "to be defined", "to be decided",
         "مناسب", "مناسبة", "بسرعة", "سريع", "سريعة", "سهل", "سهلة", "عند الحاجة", "إذا أمكن", "إلخ", "بعض", "عادة", "أحيانا", "أحياناً", "لاحقا", "لاحقاً")
_VAGUE = re.compile(r"(?<!\w)(" + "|".join(re.escape(w) for w in sorted(VAGUE, key=len, reverse=True)) + r")(?!\w)", re.I)
_NEGATION = re.compile(r"(?<!\w)(not|never|no|cannot|can't|must not|don't|doesn't|لا|لن|ليس|عدم)(?!\w)", re.I)
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
_SMALL = {"a", "an", "the", "is", "are", "be", "to", "of", "in", "on", "and", "or", "that", "this", "it", "as", "i", "with", "for", "by", "can", "must",
          "shall", "should", "will", "when", "then", "system"}


def shape_problems(stories: list[Any]) -> list[str]:
    """What makes the additional fields unusable; checked at every save."""
    out: list[str] = []
    known = {str(s.get("id")): s for s in stories if isinstance(s, dict)}
    for sid, s in known.items():
        for f in LISTS:
            if f in s and not (isinstance(s[f], list) and all(isinstance(x, str) and x.strip() for x in s[f])):
                out.append(f"story {sid}: '{f}' must be a list of texts")
        for d in _list(s, "depends_on"):
            if d not in known or d == sid:
                out.append(f"story {sid}: 'depends_on' names {'itself' if d == sid else d + ', which is not a story'}")
    if not out and (circle := _circle(known)):
        out.append("these stories depend on each other in a circle: " + " -> ".join(circle))
    return out


def _list(story: dict[str, Any], key: str) -> list[str]:
    raw = story.get(key)
    return [x for x in raw if isinstance(x, str)] if isinstance(raw, list) else []


def _circle(known: dict[str, dict[str, Any]]) -> list[str]:
    done: set[str] = set()
    for start in known:
        path: list[str] = []
        todo = [(start, iter(_list(known[start], "depends_on")))] if start not in done else []
        if todo:
            path.append(start)
        while todo:
            sid, rest = todo[-1]
            nxt = next(rest, None)
            if nxt is None:
                done.add(sid)
                todo.pop()
                path.pop()
            elif nxt in path:
                return [*path[path.index(nxt):], nxt]
            elif nxt in known and nxt not in done:
                path.append(nxt)
                todo.append((nxt, iter(_list(known[nxt], "depends_on"))))
    return []


def _words(text: str) -> frozenset[str]:
    return frozenset(w for w in re.findall(r"\w+", text.lower()) if w not in _SMALL)


def _plain(text: str) -> str:
    return " ".join(re.findall(r"\w+|#", text.lower()))


def _texts(s: dict[str, Any]) -> list[tuple[str, str]]:
    out = [(f, str(s[f])) for f in ("title", "i_want", "so_that", "business_objective") if isinstance(s.get(f), str)]
    out += [(f, x) for f in LISTS[:5] for x in _list(s, f)]
    return out + [(c["id"], c["description"] or c["title"]) for c in criteria.of(s)]


def check(stories: Any, cases: Any = None, rules: dict[str, str] | None = None) -> list[dict[str, str]]:
    """``rules``: business rule key -> status. ``cases`` None: the test cases are not written yet."""
    stories = [s for s in stories if isinstance(s, dict)] if isinstance(stories, list) else []
    out: list[dict[str, str]] = []

    def found(kind: str, sid: Any, message: str) -> None:
        out.append({"kind": kind, "story": str(sid), "message": message})

    for s in stories:
        sid = s.get("id")
        missing = [name for f, name in EXPECTED.items() if not s.get(f)]
        if missing:
            found("missing", sid, "It does not say " + ", ".join(missing) + ".")
        for x in criteria.detail_problems(s):
            found("missing", sid, x[0].upper() + x[1:] + ".")
        for where, text in _texts(s):
            if words := sorted({m.group(1).lower() for m in _VAGUE.finditer(text)}):
                found("ambiguous", sid, f"{where}: \"{', '.join(words)}\" can be read in different ways. Give a number, a name or a list.")
        for r in _list(s, "rules"):
            if rules is not None and rules.get(r) != "approved":
                found("missing", sid, f"The business rule {r} " + ("is not approved yet." if r in rules else "does not exist."))
    for x in shape_problems(stories):
        found("dependency", "", x[0].upper() + x[1:] + ".")

    # The same story twice: nearly the same words in what is wanted.
    said = [(str(s.get("id")), _words(f"{s.get('title', '')} {s.get('i_want', '')}")) for s in stories]
    for i, (a, wa) in enumerate(said):
        for b, wb in said[i + 1:]:
            if len(wa) >= 3 and wb and len(wa & wb) / len(wa | wb) >= 0.8:
                found("duplicate", b, f"It asks for nearly the same as {a}.")

    # The same sentence with another number, or once with and once without "not".
    sentences: dict[str, list[tuple[str, str, tuple[str, ...], bool]]] = {}
    for s in stories:
        for c in criteria.of(s):
            for sentence in re.split(r"(?<=[.!?؟])\s+|\n+", c["description"] or c["title"]):
                key = _plain(_NEGATION.sub(" ", _NUMBER.sub("#", sentence)))
                if len(key.split()) >= 5:
                    sentences.setdefault(key, []).append((str(s.get("id")), c["id"], tuple(_NUMBER.findall(sentence)), bool(_NEGATION.search(sentence))))
    for uses in sentences.values():
        first = uses[0]
        for u in uses[1:]:
            if u[2:] != first[2:]:
                why = (f"{', '.join(u[2])} against {', '.join(first[2])}" if u[2] != first[2] else "one says it, the other excludes it")
                found("contradictory", u[0], f"{u[1]} and {criteria.ref(first[0], first[1])} say the same with a difference: {why}.")

    if cases is not None:
        wrong, uncovered = criteria.case_problems([c for c in cases if isinstance(c, dict)] if isinstance(cases, list) else [], stories)
        for x in [*wrong, *uncovered]:
            found("untested", "", x[0].upper() + x[1:] + ".")
    return out


def trace(stories: Any, cases: Any, plan: Any, screens: list[str], evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """Story -> design -> development -> code -> test cases -> execution -> result.

    Until AAI has run the application's tests, the result is "not executed": a plan that says "done" is not a result."""
    proven = {str(r.get("story")): r for r in evidence.get("traceability") or [] if isinstance(r, dict)}
    plan = [i for i in plan if isinstance(i, dict)] if isinstance(plan, list) else []
    cases = [c for c in cases if isinstance(c, dict)] if isinstance(cases, list) else []
    out = []
    for s in stories if isinstance(stories, list) else []:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id"))
        row, items = proven.get(sid) or {}, [i for i in plan if sid in [str(x) for x in i.get("stories") or []]]
        screen = str(s.get("screen") or "")
        result = {"not run": "not executed", "no tests collected": "not executed"}.get(row.get("result", ""), row.get("result") or "not executed")
        out.append({
            "story": sid, "title": s.get("title"), "criteria": len(criteria.of(s)),
            "design": screen if screen in screens else "", "design_missing": bool(screen and screen not in screens),
            "development": [f"{i.get('id')} ({i.get('status')})" for i in items],
            "code": row.get("code") or sorted({f for i in items for f in i.get("files") or [] if isinstance(f, str)}),
            "test_cases": [str(c.get("id")) for c in cases if str(c.get("story_id")) == sid],
            "tests": row.get("tests") or [], "executed": evidence.get("started") if result != "not executed" else None, "result": result,
            "status": row.get("status") or ("not checked" if items else "not started")})
    return out
