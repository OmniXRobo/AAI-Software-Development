"""From the approved parts of a project to its blueprint, and from the blueprint to the plan of the development.

``compose`` makes a draft from the approved data model, workflows and rules and from the user stories. Whatever it has to
assume stands in the draft as an assumption of AAI that a person can approve or reject; nothing is assumed silently.
``plan`` says which stories the generated application answers. A story counts only when each of its acceptance criteria names
something the blueprint holds and an ability the generators have; every other story stays open for the development agent."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..engineering import blueprint, form_review, workflow
from ..generators import BACKENDS, FRONT_OWN, definition
from ..generators.stacks import STACKS, STANDARD, problems as stack_problems
from ..ui_kit import design
from . import criteria, safety_checks
from .artifacts import ARTIFACTS

KEY = blueprint.KEY
STORIES = "docs/aai/user_stories.json"
SCREENS, THEME = "docs/aai/design_screens.json", "docs/aai/design_inputs/THEME.json"
MANY = 40  # open stories: more than an agent can work on in a reasonable time
# What every generated application does with a table, a field, a step or a report of the blueprint.
ABLE = re.compile(
    r"\b(creat|add|enter|register|record|sav|stor|edit|updat|chang|modif|correct|delet|remov|view|see|display|show|list|open|search|find|filter|sort|export|import|"
    r"select|choos|pick|requir|mandatory|refus|reject|approv|submit|cancel|return|confirm|order|issue|releas|post|revers|attach|upload|download|notif|"
    r"calculat|total|sum|count|only|permit|allow|access|audit|histor|valid|unique|duplicate|number|status|state|page|column|assign|clos|reopen|escalat|delegat)\w*", re.I)
CORE = re.compile(r"\b(sign[ -]?(in|out)|log[ -]?(in|out)|password|lock(ed|out)?|session|audit (log|trail)|role|permission|switch (the )?language|arabic|dark mode|user account)\b", re.I)
# What no generator makes. One of these words keeps a story open.
FOREIGN = re.compile(
    r"\b(e-?mails?|sms|whats ?app|push notifications?|payment gateway|credit card|online payment|barcode|qr ?codes?|ocr|scan(s|ned|ning)?|biometric|gps|maps?|geo\w*|chat ?bot|chat|"
    r"video|pdf|print\w*|excel|xlsx|word document|e-?signature|digital signature|active directory|ldap|sso|single sign|oauth|two[- ]factor|2fa|mfa|api integration|integrat\w*|"
    r"synchroni\w*|external|third[- ]party|web ?hook|mobile app|android|ios|offline mode|artificial intelligence|predict\w*|recommend\w*|calendar(?! (?:years?|months?|weeks?|days?)\b)|gantt|kanban|drag|chart|graph|"
    r"bulk|schedul\w*|recurring|reminder|template|merge|version history|captcha|browser(?! (?:sends|repeats|checks|tab|is closed|downloads?|settings|window|page))|forgot\w*|reset link)\b", re.I)

# The same words, when the blueprint has the part that answers them.
HELD = ((re.compile(r"pdf|print\w*", re.I), lambda bp: "pdf" in bp.get("exports", [])), (re.compile(r"excel|xlsx", re.I), lambda bp: True),
        (re.compile(r"chart|graph", re.I), lambda bp: bool(bp.get("dashboards"))), (re.compile(r"reminder", re.I), lambda bp: bool(bp.get("alerts"))),
        (re.compile(r"calendar|schedul\w*", re.I), lambda bp: any(x.get("bookings") for x in bp.get("entities", {}).values())),
        (re.compile(r"chat|artificial intelligence|recommend\w*", re.I), lambda bp: "assistant" in bp), (re.compile(r"maps?", re.I), lambda bp: "map" in bp),
        (re.compile(r"video", re.I), lambda bp: bool(bp.get("library"))))


# What belongs to no single table: the criteria do not name one, and the application answers them all the same.
WITHOUT_TABLE = ((re.compile(r"\b(balances?|leave|days)\b.*\b(balances?|days|leave|left|used|remaining|total|year|driver|employee|person)\b|\b(used|remaining|total)\b.*\b(days|leave)\b", re.I | re.S),
                  lambda bp: any(x.get("person_days", {}).get("limits") for x in bp.get("entities", {}).values())),
                 (re.compile(r"\breports?\b|\b(pdf|excel|xlsx)\b", re.I), lambda bp: bool(bp.get("reports"))))

# Last words of table names that say too little without the words before them.
GENERAL = {"application", "system", "item", "line", "type", "record", "data", "detail", "status", "state", "group", "list", "entry", "log", "history", "step", "user", "role", "report", "file"}


def _text(story: dict[str, Any]) -> str:
    return " ".join(str(story.get(k) or "") for k in ("title", "i_want", "feature"))


def _words(text: str) -> list[str]:
    """The words of a text in lower case and in the singular."""
    return [w[:-3] + "y" if w.endswith("ies") else w[:-1] if w.endswith("s") and not w.endswith("ss") else w for w in re.findall(r"[^\W_]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text).lower())]  # "LeaveRequest" are two words


def _stems(text: str) -> set[str]:
    return set(_words(text))


def mentioned(text: str, bp: dict[str, Any]) -> list[str]:
    """The entities that a text names by their name, label or plural."""
    have, out = f" {' '.join(_words(text))} ", []
    last = [_words(n)[-1] for n in bp["data_model"]["entities"]]
    for n in bp["data_model"]["entities"]:
        about, short = bp.get("entities", {}).get(n, {}), _words(n)[-1]
        names = [n, about.get("label", ""), about.get("plural", "")]
        if last.count(short) == 1 and short not in GENERAL:  # people say "requisition" for "purchase requisition"
            names.append(short)
        if any(name and f" {' '.join(_words(name))} " in have for name in names):
            out.append(n)
    return out


def _names(bp: dict[str, Any], entity: str) -> set[str]:
    """Words of the fields, states, steps and roles of an entity."""
    fields = bp["data_model"]["entities"][entity]["fields"]
    words = [*(f.replace("_", " ") for f in fields), *(x.get("label", "") for x in bp.get("fields", {}).get(entity, {}).values())]
    for w in bp.get("workflows", {}).values():
        if w.get("entity") == entity:
            words += [x.replace("_", " ") for x in (*w["states"], *w["transitions"])]
    return {w for x in words for w in _stems(x) if len(w) > 2}


def _foreign(text: str, bp: dict[str, Any]) -> bool:
    """A word for something that neither the generators nor this blueprint have."""
    return any(not any(rx.fullmatch(m[0]) and has(bp) for rx, has in HELD) for m in FOREIGN.finditer(text))


def _criterion(sid: str, c: dict[str, Any]) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "-", f"{sid}-{c['id']}")[:60]


def open_points(story: dict[str, Any], bp: dict[str, Any], covers: list[str]) -> list[str]:
    """The acceptance criteria that the generated application does not surely answer. Without criteria the story itself is one."""
    entities = [n for n in dict.fromkeys(c.split(".")[0] for c in covers) if n in bp["data_model"]["entities"]]
    known = set().union(*(_names(bp, n) for n in entities)) if entities else set()
    # A person wrote how the application answers this criterion, and approved it. The tests of the delivery check it.
    answered = {x["id"] for x in bp.get("acceptance_criteria", []) if x.get("status") == "approved" and x.get("origin") != "ai" and x.get("answer")}
    out = []
    for c in criteria.of(story) or [{"title": _text(story)}]:
        if c.get("id") and _criterion(str(story["id"]), c) in answered:
            continue
        text = " ".join(str(c.get(k) or "") for k in ("title", "description"))
        named = bool(mentioned(text, bp)) or bool(_stems(text) & known) or any(rx.search(text) and has(bp) for rx, has in WITHOUT_TABLE)
        if _foreign(text, bp) or not (CORE.search(text) or named and ABLE.search(text)):
            out.append(str(c.get("title") or text)[:300])
    return out


def _load(path: Path) -> list[dict[str, Any]]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [x for x in found if isinstance(x, dict) and x.get("id")] if isinstance(found, list) else []


def stories(ws: Path) -> list[dict[str, Any]]:
    return _load(ws / STORIES)


def _assume(bp: dict[str, Any], key: str, text: str, covers: list[str], impact: str = "high") -> None:
    have = bp.setdefault("assumptions", [])
    if key not in {a["id"] for a in have}:
        have.append({"id": key, "text": text, "origin": "ai", "status": "proposed", "impact": impact, "covers": covers})


def _complete(bp: dict[str, Any]) -> None:
    """Without these an application could be generated that nobody can use. Each one is written down as an assumption."""
    entities = bp["data_model"]["entities"]
    if "localization" not in bp:
        bp["localization"] = {"languages": ["en", "ar"], "currency": "AED", "timezone": "Asia/Dubai"}
        _assume(bp, "AS-PLACE", "The application speaks English and Arabic, counts in AED and works in the time zone of Dubai. Names of tables and fields without an Arabic text stay English.", [], "low")
    if not bp["roles"]:
        bp["roles"] = [{"key": "employee", "label": "Employee"}]
        _assume(bp, "AS-ROLES", "The documents name no role, so there is one role, Employee.", [])
    rejected = {a["id"] for a in bp.get("assumptions", []) if a.get("status") == "rejected"}
    for n, e in entities.items():
        key = f"AS-ACCESS-{n}"[:60]
        if not any((e.get("access") or {}).values()) and key not in rejected:
            every = [r["key"] for r in bp["roles"]]
            e["access"] = {"create": every, "read": every, "update": every, "delete": []}
            _assume(bp, key, f"Nobody said who may work with {blueprint.words(n)}: every role reads, creates and changes, nobody deletes.", [n])
    for w in bp.get("workflows", {}).values():
        n = w.get("entity")
        if n not in entities or workflow.problems(w):
            continue
        have = {r["key"] for r in bp["roles"]}
        readers = entities[n].setdefault("access", {}).setdefault("read", [])
        needs = set(workflow.roles_of(w)) & have
        if "*" in readers or blueprint._circle({r["key"]: r.get("inherits", []) for r in bp["roles"]}):
            continue
        rights = blueprint.inherited(bp) if all(i in have for r in bp["roles"] for i in r.get("inherits", [])) else {r: [r] for r in have}
        if lacking := sorted(r for r in needs if not set(rights[r]) & set(readers)):
            readers += lacking
            _assume(bp, f"AS-READ-{n}"[:60], f"{', '.join(lacking)} may read {blueprint.words(n)}, because they decide in its workflow.", [n])


def fit(bp: dict[str, Any]) -> list[str]:
    """Take out the rules, workflows and assignments that do not fit to the tables, and say which. They stay in the Business Rules and Workflows pages."""
    left_out = []
    for _ in range(200):
        wrong = blueprint.problems(bp)
        found = next(((m, p) for p in wrong if (m := re.match(r"(business_rules|workflows)\.([A-Za-z0-9_-]+)", p)) and m.group(2) in bp.get(m.group(1), {})), None)
        if not found:
            break
        m, why = found
        del bp[m.group(1)][m.group(2)]
        left_out.append(f"{'rule' if m.group(1) == 'business_rules' else 'workflow'} {m.group(2)}: {why}")
    return left_out


def _design(ws: Path) -> dict[str, Any]:
    """The look that was approved with the screens: what was chosen for the kind of business, then the organisation, then what people asked for."""
    def load(name: str) -> dict[str, Any]:
        try:
            found = json.loads((ws / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) else {}
    screens = load(SCREENS)
    return {**design.valid(screens.get("direction")), **design.valid(load(THEME)), **design.valid(screens.get("look"))}


def untouched(body: dict[str, Any]) -> bool:
    """The example with the one table "Item" that the Blueprint page starts with, as long as nobody has written anything into it.
    It is not the design of an application."""
    entities = (body.get("data_model") or {}).get("entities") or {}
    return set(entities) == {"item"} and set(entities["item"].get("fields") or {}) == {"name"} and not any(
        body.get(part) for part in ("workflows", "business_rules", "requirements", "settings", "reports"))


def versions(knowledge: Any, pid: int) -> list[dict[str, Any]]:
    """The versions of the blueprint, newest first; none when only the empty example was saved."""
    rows = knowledge.models.versions(pid, "blueprint", KEY)
    return [] if rows and untouched(knowledge.models.get(rows[0]["id"])["body"]) else rows


def compose(knowledge: Any, ws: Path, project: dict[str, Any], stack: str = "") -> dict[str, Any]:
    """A new draft: ``body``, ``taken`` (versions of the parts that were taken over), ``left_out`` and ``problems``."""
    pid = project["id"]
    last = next(iter(versions(knowledge, pid)), None)
    base = knowledge.models.get(last["id"])["body"] if last else None
    before = _taken(last["source"]) if last else {}
    now = {f"{kind} {m['item_key']}": m for kind in ("data_model", "workflow") for m in knowledge.models.in_effect(pid, kind)}
    # A part that did not change since the last draft is not taken again: people may have changed it in the blueprint.
    fresh = {k: m for k, m in now.items() if before.get(k) != m["version"]}
    model = next((m["body"] for k, m in fresh.items() if k.startswith("data_model ")), None)
    flows = {m["item_key"]: m["body"] for k, m in fresh.items() if k.startswith("workflow ")}
    facts = knowledge.runnable_rules(pid)
    new_facts = {k: r for k, r in facts.items() if before.get(f"rule {k}") != r["version"]}
    if model is None and base is None:
        return {"body": None, "taken": {}, "left_out": [], "problems": ["There is no approved data model yet. Approve one on the Data Model page, or start from an example."]}
    keep = {k: {"name": r.get("name", ""), "version": r.get("version", 1), "logic": r["logic"]} for k, r in (base or {}).get("business_rules", {}).items()}
    bp = blueprint.merged(base, project={"name": project["name"]}, data_model=model, workflows={**(base or {}).get("workflows", {}), **flows}, facts={**keep, **new_facts} if new_facts else {})
    _statements(bp, stories(ws))
    bp.setdefault("stack", dict(STANDARD))
    if "design" not in bp and (look := _design(ws)):
        bp["design"] = look
    _complete(bp)
    left_out = fit(bp)
    if (stack or bp["stack"].get("framework", STANDARD["framework"])) == "aspnet":  # the other back ends have no checks between tables
        bp, added = safety_checks.complete(bp)
        for key, n, text in added:
            _assume(bp, key, f"{text}."[:4000], [n])
    refused = any(a["id"] == "AS-FORMS" and a.get("status") == "rejected" for a in bp.get("assumptions", []))
    if not refused and not blueprint.problems(bp) and (arranged := form_review.sensible(bp)):
        _assume(bp, "AS-FORMS", f"AAI arranged the forms of {', '.join(blueprint.words(n) for n in arranged)} itself: sections, controls and examples. Only what people see, not the data.", arranged, "low")
    return {"body": bp, "taken": {k: m["version"] for k, m in now.items()} | {f"rule {k}": r["version"] for k, r in facts.items()}, "left_out": left_out,
            "problems": blueprint.problems(bp)}


def source(taken: dict[str, int]) -> str:
    return "Taken over: " + (", ".join(f"{k} v{v}" for k, v in sorted(taken.items())) or "nothing")


def _taken(text: str) -> dict[str, int]:
    return {m.group(1): int(m.group(2)) for m in re.finditer(r"((?:data_model|workflow|rule) [^,]+?) v(\d+)", str(text or ""))}


def _statements(bp: dict[str, Any], stories: list[dict[str, Any]]) -> None:
    """Stories become requirements. What a person wrote or decided in the blueprint stays."""
    asked, checks = bp.setdefault("requirements", []), bp.setdefault("acceptance_criteria", [])
    known, known_checks = ({x["id"]: x for x in reversed(part)} for part in (asked, checks))  # a large project has thousands
    for story in stories:
        sid = str(story["id"])
        text = ". ".join(filter(None, [str(story.get("title") or ""), f"As a {story['as_a']}, I want {story['i_want']}, so that {story.get('so_that') or '...'}" if story.get("i_want") and story.get("as_a") else ""]))
        covers = mentioned(_text(story), bp)
        priority = {"1": "must", "2": "should", "3": "could", "4": "could"}.get(str(story.get("priority") or ""), "should")
        _put(asked, known, {"id": sid, "text": text[:4000], "origin": "document", "status": "proposed", "priority": priority, "source": "user story", "covers": covers})
        for c in criteria.of(story):
            _put(checks, known_checks, {"id": _criterion(sid, c), "text": str(c.get("title") or "")[:4000], "origin": "document", "status": "proposed",
                                             "source": sid, "covers": mentioned(str(c.get("title") or ""), bp) or covers})


def _put(have: list[dict[str, Any]], known: dict[str, dict[str, Any]], item: dict[str, Any]) -> None:
    old = known.get(item["id"])
    if old is None:
        have.append(item)
        known[item["id"]] = item
    elif old.get("text") != item["text"]:  # the story has changed, so what was decided about the old text does not count any more
        old.update(text=item["text"], status="proposed")


def plan(bp: dict[str, Any], stack: str, stories: list[dict[str, Any]], files: list[str]) -> list[dict[str, Any]]:
    """The plan of the development: what the generator has made, and one open item for each story that needs more."""
    back, app = STACKS[stack], definition.define(bp)
    tests = [f for f in files if re.search(r"(Test\.php|Test\.java|Test\.cs|\.(test|spec)\.tsx?)$", f)]
    core = [f for f in files if f.startswith("backend/") and "/tests/" not in f.lower() and re.search(r"\.(php|java|cs)$", f)][:40]
    where = f"{back.where}/" if back.id == "laravel" else back.where
    decided = {r["id"]: r for r in bp.get("requirements", []) if r.get("status") == "approved" and r.get("origin") != "ai"}
    done: dict[str, list[str]] = {n: [] for n in app["entities"]}
    basis, more = [], []
    for story in stories:
        sid, covers = str(story["id"]), mentioned(_text(story), bp)
        covers = decided.get(sid, {}).get("covers") or covers
        entities = [n for n in dict.fromkeys(c.split(".")[0] for c in covers) if n in done]
        left = open_points(story, bp, covers)
        if left:
            more.append((story, entities, left))
        elif entities:
            for n in entities:
                done[n].append(sid)
        else:
            basis.append(sid)
    items = [{"id": "GEN-CORE", "title": "Sign-in, roles, audit, languages, tables, forms (made from the blueprint)", "status": "done", "stories": basis, "depends_on": [], "files": core[:12] or files[:3], "tests": tests}]
    for n, e in app["entities"].items():
        own = [f for f in files if f.startswith(where) and re.search(rf"/{n.replace('_', '')}\.\w+$", f, re.I)] + [f for f in files if f.startswith(back.rules) and n.replace("_", "") in f.lower().replace("_", "")]
        items.append({"id": f"GEN-{n}"[:60], "title": f"{e['plural']}: table, form, rules, workflow (made from the blueprint)", "status": "done", "stories": done[n], "depends_on": ["GEN-CORE"],
                      "files": own or core[:3], "tests": tests})
    own_files = ", ".join([*BACKENDS[stack].OWN, *FRONT_OWN])
    # One agent task for each story takes days when there are hundreds. The application is finished, checked and shown first.
    status = "later" if len(more) > MANY else "todo"
    for story, entities, left in more:
        items.append({"id": f"ADD-{story['id']}"[:60], "title": f"{str(story.get('title') or '')[:120]}: what the blueprint does not hold", "status": status, "stories": [str(story["id"])],
                      "depends_on": [f"GEN-{n}"[:60] for n in entities] or ["GEN-CORE"], "files": [], "tests": [],
                      "note": f"The application was generated and works. First check which of these points it answers already: {'; '.join(left)[:900]}. Add only what is missing. Your own code belongs in"
                              f" {own_files} and in new files beside them; keep changes of generated files small, because AAI keeps them but then no longer updates them. Add a test that names {story['id']}."})
    return items


def write_plan(ws: Path, body: dict[str, Any], stack: str, files: list[str], wanted: list[str] | None = None) -> None:
    """What was made and what is left, for the agent and for the person. Finished work on a point that did not change stays finished."""
    items = plan(body, stack, stories(ws), files)
    if wanted:
        items.append({"id": "ADD-INTEGRATIONS", "title": f"Integrations that were chosen: {', '.join(wanted)}"[:240], "status": "todo", "stories": [], "depends_on": ["GEN-CORE"], "files": [], "tests": [],
                      "note": "Read the notes of the technology choice. Build them in your own files, with the addresses in the settings of the server and a test against a local stand-in."})
    path = ws / ARTIFACTS["dev_plan"]
    try:
        old = {str(i.get("id")): i for i in json.loads(path.read_text(encoding="utf-8")) if isinstance(i, dict)}
    except (OSError, ValueError, TypeError):
        old = {}
    merged = []
    was_later = {k for k, i in old.items() if i.get("status") == "later"}
    for i in items:
        before = old.pop(i["id"], None)
        same = before and not i["id"].startswith("GEN-") and before.get("note") == i.get("note") and before.get("title") == i["title"]
        merged.append({**before, "status": i["status"]} if same and (i["id"] in was_later or i["status"] == "later" and before.get("status") != "done") else before if same else i)
    merged += [i for k, i in old.items() if not k.startswith(("GEN-", "ADD-"))]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")


def technology(ctx: dict[str, Any]) -> str | None:
    """The generator that was chosen for this delivery, or None when the development agent writes the application."""
    chosen = str((ctx.get("technology") or {}).get("generator") or "")
    return chosen if chosen in BACKENDS else None


def choice(bp: dict[str, Any], stack: str) -> list[str]:
    """What stops the generation with this back end: the blueprint names another one, or a part has no generator."""
    wanted = {**STANDARD, **(bp.get("stack") or {}), "framework": stack}
    return stack_problems({k: v for k, v in wanted.items() if k in STANDARD})
