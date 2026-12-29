"""From a request, and later from the approved stories, to tasks with an order, owners and what each one must deliver.

Everything here is a plain calculation on data: no agent, no database. The engine stores the result, and the wizard shows
the same calculation before the team starts, so what a person confirms is what happens.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..pipeline import criteria as criteria_mod
from .roles import skill

ARCHITECTURE = "docs/architecture/ARCHITECTURE.md"
CONTRACTS = "docs/architecture/API_CONTRACTS.md"
SECURITY = "docs/architecture/SECURITY_AND_DEPLOYMENT.md"
RULES = "docs/analysis/BUSINESS_RULES_AND_DATA.md"
DESIGN_SYSTEM = "docs/design/DESIGN_SYSTEM.md"
TECH_GUIDE = "docs/TECHNICAL_GUIDE.md"
DEPLOY_GUIDE = "docs/deployment/DEPLOYMENT_GUIDE.md"
PERFORMANCE = "docs/testing/PERFORMANCE_REPORT.md"
AREAS = ("requirements", "architecture", "ux", "development", "testing", "documentation", "deployment")
CODE_KINDS = {"foundation", "database", "develop", "fix"}
TEST_KINDS = {"test", "automation"}
MAX_GROUPS = 40


@dataclass
class Spec:
    ref: str
    kind: str
    area: str
    title: str
    role: str
    deliverable: str
    description: str = ""
    epic: str = ""
    module: str = ""
    skill: str = ""
    weight: int = 1
    priority: int = 3
    deps: list[str] = field(default_factory=list)
    criteria: list[str] = field(default_factory=list)
    stories: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)
    start_condition: str = ""
    done: bool = False
    member: str = ""


def slug(text: str, limit: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:limit].strip("-") or "module"


def _count(members: list[dict[str, Any]], base: str) -> int:
    return sum(m["base"] == base for m in members)


def initial(members: list[dict[str, Any]], *, have: set[str] = frozenset()) -> list[Spec]:
    """The tasks before development. ``members``: with ``base``, the built-in role behind each role. ``have``: documents the
    project has already (by kind): they are taken over as finished."""
    ba, arch = _count(members, "business_analyst"), _count(members, "solution_architect")
    ux, testers = _count(members, "ui_ux_designer"), _count(members, "tester")
    out = [Spec("requirements", "requirements", "requirements", "Write the requirements specification", "business_analyst",
                "docs/aai/REQUIREMENTS.md", "Turn the request into a complete, structured specification.", weight=3, priority=1,
                criteria=["Purpose, users, modules, screens, rules, data and non-functional requirements are described",
                          "Open questions and assumptions are named"], data={"artifact": "requirements", "gate": "requirements"},
                start_condition="The project request is there"),
           Spec("stories", "stories", "requirements", "Write epics, user stories and acceptance criteria", "business_analyst",
                "docs/aai/user_stories.json", "Break the approved requirements down into epics, features and stories.", weight=3,
                priority=1, deps=["requirements"], criteria=["Every requirement is covered by a story",
                                                             "Every story has testable acceptance criteria"],
                data={"artifact": "user_stories", "gate": "requirements"}, start_condition="The requirements are approved")]
    if ba > 1:
        out.append(Spec("rules", "document", "requirements", "Write the business rules and the data matrix", "business_analyst", RULES,
                        "Conditional rules, validations, fields, their dependencies, and where each comes from.", weight=2,
                        priority=2, deps=["requirements"], criteria=["Every rule has an ID, a condition, a result and its source",
                                                                     "Every field has its type, whether it is required, and its checks"],
                        data={"document": RULES, "gate": "requirements", "topic": "rules"},
                        start_condition="The requirements are approved"))
    if arch:
        out.append(Spec("architecture", "document", "architecture", "Design the architecture and the database", "solution_architect",
                        ARCHITECTURE, "Structure, modules, database design, integrations and coding standards.", weight=3, priority=1,
                        deps=["stories"], criteria=["Every epic belongs to a module", "Tables, keys and relations are listed",
                                                    "Folder structure and coding standards are given"],
                        data={"document": ARCHITECTURE, "gate": "architecture", "topic": "architecture"},
                        start_condition="The user stories are approved"))
        out.append(Spec("contracts", "document", "architecture", "Define the API contracts between the modules", "solution_architect",
                        CONTRACTS, "Every endpoint with its request, response, errors and roles.", weight=2, priority=1,
                        deps=["architecture"], criteria=["Every endpoint has a method, path, request, response, errors and roles"],
                        data={"document": CONTRACTS, "gate": "architecture", "topic": "contracts"},
                        start_condition="The architecture is approved"))
        if arch > 1:
            out.append(Spec("security", "document", "architecture", "Design the security and the deployment", "solution_architect",
                            SECURITY, "Sign-in, roles, data protection, environments, backup and rollback.", weight=2, priority=2,
                            deps=["stories"], criteria=["Every role and what it may do is listed", "Backup and rollback are described"],
                            data={"document": SECURITY, "gate": "architecture", "topic": "security"},
                            start_condition="The user stories are approved"))
    if ux:
        out.append(Spec("ux", "ux", "ux", "Design the screens and mock-ups", "ui_ux_designer", "docs/aai/UI_UX_DESIGN.md",
                        "Every screen with its fields, behaviour and mock-up, in English and Arabic.", weight=4, priority=2,
                        deps=["stories"], criteria=["Every story has its screen", "Mock-ups are complete, responsive and accessible",
                                                    "Arabic and right-to-left layout are covered"],
                        data={"artifact": "ui_ux_design", "gate": "ui_ux"}, start_condition="The user stories are approved"))
        if ux > 1:
            out.append(Spec("design_system", "document", "ux", "Write the design system", "ui_ux_designer", DESIGN_SYSTEM,
                            "Colours, type, spacing, components and states for light, dark and right-to-left.", weight=2, priority=3,
                            deps=["requirements"], criteria=["Colours, type, spacing and every component state are given",
                                                             "Contrast and keyboard use are covered"],
                            data={"document": DESIGN_SYSTEM, "gate": "ui_ux", "topic": "design_system"},
                            start_condition="The requirements are approved"))
    if testers:
        out.append(Spec("test_design", "test_design", "testing", "Write the test cases and test data", "tester",
                        "docs/aai/test_cases.json", "Positive, negative and boundary cases for every acceptance criterion.", weight=3,
                        priority=2, deps=["stories"], criteria=["Every acceptance criterion has at least one test case",
                                                                "Negative and boundary cases are included"],
                        data={"artifact": "test_cases", "gate": "test_cases"}, start_condition="The user stories are approved"))
    for s in out:
        s.done = s.ref in have
    return out


def groups(stories: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Stories of the same epic and feature are one piece of work. With too many, a whole epic is one."""
    def by(key: Any) -> list[dict[str, Any]]:
        found: dict[Any, dict[str, Any]] = {}
        for s in stories:
            epic, feature = (" ".join(str(s.get(k) or "").split()) for k in ("epic", "feature"))
            g = found.setdefault(key(epic, feature), {"epic": epic or "Application", "feature": feature, "stories": []})
            g["stories"].append(s)
        return list(found.values())
    out = by(lambda e, f: (e.lower(), f.lower()))
    if len(out) > MAX_GROUPS:
        out = by(lambda e, _f: e.lower())
        for g in out:
            g["feature"] = ""
    return out


def _story_links(gs: list[dict[str, Any]]) -> list[set[int]]:
    """Which group each group needs first: the ones that hold the stories its stories depend on, without circles."""
    home = {str(s.get("id")): i for i, g in enumerate(gs) for s in g["stories"]}
    links: list[set[int]] = [set() for _ in gs]

    def reaches(a: int, b: int) -> bool:
        seen, todo = set(), [a]
        while todo:
            x = todo.pop()
            if x == b:
                return True
            if x not in seen:
                seen.add(x)
                todo += links[x]
        return False

    first: dict[str, int] = {}
    for i, g in enumerate(gs):  # the first feature of an epic makes the record the others work with
        start = first.setdefault(g["epic"].lower(), i)
        if start != i:
            links[i].add(start)
    for i, g in enumerate(gs):
        for s in g["stories"]:
            for d in s.get("depends_on") or []:
                j = home.get(str(d))
                if j is not None and j != i and not reaches(j, i):
                    links[i].add(j)
    return links


def development(members: list[dict[str, Any]], stories: list[dict[str, Any]], *, language: str, known: set[str],
                items: list[dict[str, Any]] | None = None) -> list[Spec]:
    """The tasks from the approved stories on. ``known``: the refs that exist already. ``items``: the development plan of a
    project that worked with a single agent before: its finished items are taken over as finished."""
    out: list[Spec] = []
    base_deps = [r for r in ("stories", "contracts", "ux", "rules", "security") if r in known]
    if "contracts" not in known and "architecture" in known:
        base_deps.append("architecture")
    wait = "Requirements, architecture, contracts and design that the team makes are approved"
    skills = {skill(m) for m in members if m["base"] == "developer"}
    out.append(Spec("foundation", "foundation", "development", "Build the project foundation", "developer", "A project that builds and passes its tests",
                    "Project structure, configuration, sign-in, roles, navigation and the first tests.", module="Foundation",
                    weight=4, priority=1, deps=base_deps, criteria=["The project builds", "The tests pass", "Sign-in and roles work"],
                    start_condition=wait, data={"slug": "foundation"}, done=bool(items) and any(i.get("status") == "done" for i in items)))
    after = ["foundation"]
    if "database" in skills:
        out.append(Spec("database", "database", "development", "Build the database structure", "developer", "Migrations that run, with tests",
                        "Tables, relations, indexes and reference data for every module.", module="Database", skill="database", weight=3,
                        priority=1, deps=["foundation"], criteria=["Every table of the design exists", "The migrations run on an empty database"],
                        start_condition="The project foundation is merged", data={"slug": "database"}, done=bool(items)))
        after = ["database"]
    epic_refs: dict[str, list[str]] = {}
    epic_stories: dict[str, list[str]] = {}
    if items:
        by_id = {str(s.get("id")): s for s in stories}
        ids = {str(i.get("id")) for i in items}
        for i in items:
            iid, sids = str(i["id"]), [str(x) for x in i.get("stories") or []]
            epic = next((str(by_id[x].get("epic")) for x in sids if x in by_id), "Application")
            out.append(_dev(f"dev:{iid}", str(i.get("title") or iid), epic, str(i.get("title") or iid), [by_id[x] for x in sids if x in by_id],
                            [*after, *[f"dev:{d}" for d in map(str, i.get("depends_on") or []) if d in ids and d != iid]], slug(iid),
                            item=iid, done=i.get("status") == "done"))
            epic_refs.setdefault(epic, []).append(out[-1].ref)
            epic_stories.setdefault(epic, []).extend(sids)
    else:
        gs = groups(stories)
        if language == "java":
            _java(out, gs, after, epic_refs)
        else:
            split = {"backend", "frontend"} <= skills
            links, used, last = _story_links(gs), set(), {}
            for n, g in enumerate(gs):
                name = f"{g['epic']}: {g['feature']}" if g["feature"] and g["feature"].lower() != g["epic"].lower() else g["epic"]
                s = slug(name)
                while s in used:
                    s = f"{s[:36]}-{n + 1}"
                used.add(s)
                deps = [*after, *[f"dev:{last[j]}" for j in sorted(links[n]) if j in last]]
                if split:
                    out.append(_dev(f"dev:{s}", f"{name}: server side", g["epic"], name, g["stories"], deps, s, skill="backend"))
                    out.append(_dev(f"dev:{s}-ui", f"{name}: screens", g["epic"], name, g["stories"],
                                    list(after) if "contracts" in known else [*after, f"dev:{s}"], f"{s}-ui", skill="frontend"))
                    epic_refs.setdefault(g["epic"], []).extend([f"dev:{s}", f"dev:{s}-ui"])
                else:
                    out.append(_dev(f"dev:{s}", name, g["epic"], name, g["stories"], deps, s))
                    epic_refs.setdefault(g["epic"], []).append(f"dev:{s}")
                last[n] = s
        for g in gs:
            epic_stories.setdefault(g["epic"], []).extend(str(s.get("id")) for s in g["stories"])
    _drop_circles(out)
    dev_refs = [s.ref for s in out]
    out += after_development(members, epic_refs, epic_stories, dev_refs, known, stories)
    return out


def _java(out: list[Spec], gs: list[dict[str, Any]], after: list[str], epic_refs: dict[str, list[str]]) -> None:
    """Spring Boot plan items are named after the record and the action: AAI can write their code from its own templates."""
    from ..harness.java_scaffold import NOISE
    epics: dict[str, list[dict[str, Any]]] = {}
    for g in gs:
        epics.setdefault(g["epic"], []).extend(g["stories"])
    stop, used = {"and", "the", "of", "for", "to", "a", "an", "in", "on", "with"}, set()
    for epic, stories in epics.items():
        words = [w for w in re.split(r"[^a-z0-9]+", epic.lower()) if w and w not in stop and w not in NOISE][:3]
        s = "-".join(words) or f"epic-{len(used) + 1}"
        if s in used:
            s = f"{s}-{len(used) + 1}"
        used.add(s)
        out.append(_dev(f"dev:{s}-create", f"{epic}: create and change", epic, epic, stories, list(after), f"{s}-create", item=f"{s}-create"))
        out.append(_dev(f"dev:{s}-list", f"{epic}: list and search", epic, epic, stories, [*after, f"dev:{s}-create"], f"{s}-list", item=f"{s}-list"))
        epic_refs.setdefault(epic, []).extend([f"dev:{s}-create", f"dev:{s}-list"])


def _dev(ref: str, title: str, epic: str, module: str, stories: list[dict[str, Any]], deps: list[str], slug_: str, *,
         skill: str = "", item: str = "", done: bool = False) -> Spec:
    crit = [f"{s.get('id')} {line}" for s in stories for line in criteria_mod.lines(s, 200)]
    return Spec(ref, "develop", "development", f"Build {title}"[:200], "developer", "Source code with unit tests",
                "; ".join(f"{s.get('id')} {s.get('title')}" for s in stories)[:2000], epic=epic, module=module, skill=skill,
                weight=min(2 + len(stories), 8), priority=min([int(s.get("priority") or 3) for s in stories if str(s.get("priority") or "").isdigit()] or [3]),
                deps=list(dict.fromkeys(deps)), criteria=crit[:60], stories=[str(s.get("id")) for s in stories],
                data={"slug": slug_, **({"item": item} if item else {})}, start_condition="The tasks it depends on are merged", done=done)


def after_development(members: list[dict[str, Any]], epic_refs: dict[str, list[str]],
                      epic_stories: dict[str, list[str]], dev_refs: list[str], known: set[str],
                      stories: list[dict[str, Any]]) -> list[Spec]:
    """Independent tests, automation, deployment, performance and guides, in this order of dependence."""
    out: list[Spec] = []
    design = ["test_design"] if "test_design" in known else []
    by_id = {str(s.get("id")): s for s in stories}
    tests: dict[str, str] = {}
    if _count(members, "tester"):
        for epic, refs in epic_refs.items():
            ref = f"test:{slug(epic)}"
            if ref in {s.ref for s in out}:
                ref += f"-{len(out)}"
            sids = list(dict.fromkeys(epic_stories.get(epic, [])))
            out.append(Spec(ref, "test", "testing", f"Test {epic}"[:200], "tester", "Acceptance tests, defects and a result",
                            "Independent tests of the finished module against its acceptance criteria.", epic=epic, module=epic,
                            weight=3, priority=2, deps=[*refs, *design],
                            criteria=[f"{x} {line}" for x in sids if x in by_id for line in criteria_mod.lines(by_id[x], 200)][:60],
                            stories=sids, data={"slug": slug(epic)}, start_condition="The module is merged and builds"))
            tests[epic] = ref
    autos = _count(members, "qa_automation")
    epics = list(epic_refs)
    for n in range(min(autos, max(1, len(epics))) if autos else 0):
        part = epics[n::autos] or epics
        out.append(Spec(f"automation:{n + 1}", "automation", "testing", f"Automate the regression tests of {', '.join(part)}"[:200], "qa_automation",
                        "Automated regression tests", "End-to-end, API and role tests of the main workflows, run at every change.",
                        epic=part[0] if len(part) == 1 else "", module=", ".join(part)[:120], weight=3, priority=3,
                        deps=[tests[e] for e in part if e in tests] or [r for e in part for r in epic_refs[e]],
                        criteria=["The main workflow of every module is tested", "Allowed and refused access is tested for each role"],
                        stories=list(dict.fromkeys(s for e in part for s in epic_stories.get(e, []))),
                        data={"slug": f"automation-{n + 1}"}, start_condition="The modules are tested"))
    if _count(members, "devops_engineer"):
        out.append(Spec("devops", "devops", "deployment", "Prepare build, configuration and deployment", "devops_engineer", DEPLOY_GUIDE,
                        "Deployment and backup scripts, configuration, rollback and the deployment guide.", weight=3, priority=3,
                        deps=["foundation"], criteria=["The build runs", "Install, backup and rollback steps are given",
                                                       "No secret is stored in a file"],
                        data={"document": DEPLOY_GUIDE, "slug": "deployment", "topic": "deployment"}, start_condition="The project foundation is merged"))
    if _count(members, "performance_tester"):
        out.append(Spec("performance", "performance", "testing", "Test speed under load", "performance_tester", PERFORMANCE,
                        "Response time, throughput and errors under load, on a test server.", weight=2, priority=4, deps=dev_refs,
                        criteria=["Measured on a test server, not estimated"], data={"document": PERFORMANCE, "slug": "performance", "topic": "performance"},
                        start_condition="The application is built, and a test server is connected"))
    writers = _count(members, "technical_writer")
    if writers:
        last = [*tests.values()] or dev_refs
        out.append(Spec("manual", "manual", "documentation", "Write the user manual", "technical_writer", "docs/aai/USER_MANUAL.md",
                        "One section for each screen, from what was really built.", weight=3, priority=3, deps=last,
                        criteria=["Every screen has a section", "Steps match the application"], data={"artifact": "user_manual", "slug": "user-manual"},
                        start_condition="The modules are built and tested"))
        out.append(Spec("techdocs", "document", "documentation", "Write the technical guide", "technical_writer", TECH_GUIDE,
                        "Architecture summary, installation, configuration, API overview and release notes.", weight=2, priority=3, deps=dev_refs,
                        criteria=["Installation and configuration steps are complete", "The API overview matches the code"],
                        data={"document": TECH_GUIDE, "slug": "technical-guide", "topic": "techdocs"}, start_condition="The modules are built"))
    return out


def _drop_circles(specs: list[Spec]) -> None:
    """A plan written by an agent can hold a circle or an unknown name; the first task of a circle starts."""
    by = {s.ref: s for s in specs}
    state: dict[str, int] = {}

    def visit(ref: str) -> None:
        state[ref] = 1
        for d in list(by[ref].deps):
            if d in by and state.get(d) == 1:
                by[ref].deps.remove(d)
            elif d in by and not state.get(d):
                visit(d)
        state[ref] = 2
    for s in specs:
        if not state.get(s.ref):
            visit(s.ref)


# --- owners ------------------------------------------------------------------------------------------------------------

def fits(member: dict[str, Any], *, role: str, skill_: str) -> bool:
    """May this member do work of that role? ``base`` counts, so an own role takes part in the work of the role behind it."""
    mine = skill(member)
    return member["base"] == role and (role != "developer" or not skill_ or not mine or mine == skill_)


def score(member: dict[str, Any], spec: Any, load: float, failures: int = 0) -> tuple[float, ...]:
    """Smaller is better: the member's own modules and specialization first, then the smaller load, then fewer failures."""
    text = f"{spec.epic} {spec.module} {spec.title}".lower()
    own = any(m.lower() in text for m in member.get("modules") or [])
    exact = bool(spec.skill) and skill(member) == spec.skill
    special = member.get("specialization", "").lower()
    topic = {"rules": "rules", "security": "security", "design_system": "system"}.get(spec.data.get("topic", ""), "")
    return (0 if own else 1, 0 if exact or (topic and topic in special) else 1, failures, load, member["code"])  # type: ignore[return-value]


def distribute(members: list[dict[str, Any]], specs: list[Spec], load: dict[str, float] | None = None) -> dict[str, float]:
    """Give every open task an owner. Returns the load (weight) of each member."""
    total = {m["code"]: 0.0 for m in members} | dict(load or {})
    for s in specs:
        if s.done or s.member:
            continue
        able = [m for m in members if m.get("status", "active") == "active" and fits(m, role=s.role, skill_=s.skill)] or \
            [m for m in members if m.get("status", "active") == "active" and m["base"] == s.role]
        if able:
            best = min(able, key=lambda m: score(m, s, total[m["code"]]))
            s.member = best["code"]
            total[best["code"]] += s.weight
    return total


def waves(specs: list[Spec]) -> dict[str, int]:
    """The step in which each task can start when everything before it is done: tasks of one step can run side by side."""
    by, out = {s.ref: s for s in specs}, {}

    def of(ref: str) -> int:
        if ref not in out:
            out[ref] = 1 + max([of(d) for d in by[ref].deps if d in by] or [0])
        return out[ref]
    for s in specs:
        of(s.ref)
    return out
