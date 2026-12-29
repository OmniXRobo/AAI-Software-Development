"""The roles of an AI team. A role is a way to work: which agent does it, where it may write, what it is responsible for.

An organisation can add roles of its own (``team_roles``). Each one is based on a built-in role, so it takes part in the same
kind of work, with its own name, specialization and responsibilities.
"""

from __future__ import annotations

import re
from typing import Any

from ..storage.db import Database, dumps, loads, now_iso

PM = "PM-01"
OWNER = "OWNER"

# key: name, prefix of the member codes, the agent of its work, where it may write, specializations, skills, responsibilities
ROLES: dict[str, dict[str, Any]] = {
    "business_analyst": {
        "name": "Business Analyst", "prefix": "BA", "agent": "business_requirements", "writes": "docs",
        "specializations": ["General", "Business rules and data"],
        "skills": ["Requirements analysis", "User stories", "Acceptance criteria", "Business rules", "Data matrix"],
        "responsibilities": "Business requirements, epics, features, user stories, acceptance criteria, business rules,"
                            " data matrix and traceability.",
        "deliverables": ["Requirements specification", "User stories", "Business rules and data matrix"]},
    "solution_architect": {
        "name": "Solution Architect", "prefix": "ARCH", "agent": "enterprise_architecture", "writes": "docs",
        "specializations": ["Solution architecture", "Security and deployment architecture"],
        "skills": ["Architecture", "Database design", "API design", "Security architecture"],
        "responsibilities": "System architecture, technology use, database design, integration and API contracts, security"
                            " and deployment architecture, coding standards.",
        "deliverables": ["Architecture document", "API contracts", "Security and deployment architecture"]},
    "ui_ux_designer": {
        "name": "UI/UX Designer", "prefix": "UX", "agent": "ui_ux_design", "writes": "docs",
        "specializations": ["Screens and mock-ups", "Design system and accessibility"],
        "skills": ["User flows", "Responsive screens", "English and Arabic", "Right-to-left layout", "Accessibility"],
        "responsibilities": "User flows, screens, mock-ups, navigation, form behaviour, English and Arabic, light and dark"
                            " design, accessibility and the design system.",
        "deliverables": ["Design document and mock-ups", "Design system"]},
    "developer": {
        "name": "Developer", "prefix": "DEV", "agent": "autonomous_coding", "writes": "code",
        "specializations": ["Full stack", "Backend", "Frontend", "Database"],
        "skills": ["Application code", "APIs", "Validation", "Unit tests"],
        "responsibilities": "Builds the assigned modules on its own branch with unit tests, and corrects its own conflicts"
                            " and defects.",
        "deliverables": ["Source code with unit tests"]},
    "tester": {
        "name": "Functional Tester", "prefix": "TEST", "agent": "regression_testing", "writes": "tests",
        "specializations": ["Functional", "Security and permissions", "Regression"],
        "skills": ["Test design", "Functional testing", "Regression", "Defect reporting"],
        "responsibilities": "Test plan, test cases and test data from the requirements, independent tests of every module,"
                            " defects, retests and test reports.",
        "deliverables": ["Test cases and test data", "Acceptance tests", "Defects and retests"]},
    "qa_automation": {
        "name": "QA Automation Engineer", "prefix": "QA", "agent": "regression_testing", "writes": "tests",
        "specializations": ["API and end-to-end automation", "Browser automation (Playwright)"],
        "skills": ["Automated regression tests", "API tests", "Playwright", "Roles and permissions"],
        "responsibilities": "Automated end-to-end, API, role and regression tests that run again at every change.",
        "deliverables": ["Automated regression tests"]},
    "performance_tester": {
        "name": "Performance Tester", "prefix": "PERF", "agent": "performance_load_testing", "writes": "docs",
        "specializations": ["Load and stress"], "skills": ["Load tests", "Bottleneck analysis"],
        "responsibilities": "Load, response time and throughput against a test server.",
        "deliverables": ["Performance report"]},
    "devops_engineer": {
        "name": "DevOps Engineer", "prefix": "OPS", "agent": "build_compilation", "writes": "deploy",
        "specializations": ["Build and deployment"], "skills": ["Build validation", "Configuration", "Deployment scripts",
                                                               "Backup and rollback"],
        "responsibilities": "Build, configuration, deployment scripts, database deployment, backup, rollback and"
                            " monitoring.",
        "deliverables": ["Deployment scripts and guide"]},
    "technical_writer": {
        "name": "Technical Writer", "prefix": "DOC", "agent": "documentation", "writes": "docs",
        "specializations": ["User documentation", "Technical documentation"],
        "skills": ["User manual", "Administrator guide", "API documentation", "Release notes"],
        "responsibilities": "User manual, administrator, installation and API documentation, architecture summary and"
                            " release notes, from what was really built.",
        "deliverables": ["User manual", "Technical documentation"]},
}
MAX_MEMBERS = 60
KEY_RX = re.compile(r"^[a-z][a-z0-9_]{2,40}$")
PREFIX_RX = re.compile(r"^[A-Z][A-Z0-9]{1,7}$")
CODE_RX = re.compile(r"^[A-Z][A-Z0-9]{1,7}-\d{2,3}$")
# The specialization of a developer, as the plan names it.
SKILL_OF = {"backend": "backend", "frontend": "frontend", "database": "database"}


class TeamError(ValueError):
    pass


def custom(db: Database) -> list[dict[str, Any]]:
    return [{**r, "skills": loads(r["skills"], [])} for r in db.query("SELECT * FROM team_roles ORDER BY name")]


def catalog(db: Database) -> dict[str, dict[str, Any]]:
    """Built-in roles, and the ones the organisation added."""
    out = {k: {**v, "key": k, "base": k, "custom": False} for k, v in ROLES.items()}
    for r in custom(db):
        base = ROLES[r["base"]]
        out[r["key"]] = {**base, "key": r["key"], "base": r["base"], "custom": True, "name": r["name"], "prefix": r["prefix"],
                         "specializations": [r["specialization"] or base["specializations"][0]],
                         "skills": r["skills"] or base["skills"],
                         "responsibilities": r["responsibilities"] or base["responsibilities"]}
    return out


def add_role(db: Database, *, key: str, name: str, prefix: str, base: str, specialization: str = "",
             skills: list[str] | None = None, responsibilities: str = "", actor: str) -> dict[str, Any]:
    key, prefix = key.strip().lower(), prefix.strip().upper()
    known = catalog(db)
    if not KEY_RX.match(key) or key in known:
        raise TeamError("The key of a role needs 3 to 41 small letters, digits or _, and must be new.")
    if not PREFIX_RX.match(prefix) or prefix == "PM" or prefix in {r["prefix"] for r in known.values()}:
        raise TeamError("The prefix needs 2 to 8 capital letters or digits, and must be new.")
    if base not in ROLES:
        raise TeamError(f"A role is based on one of: {', '.join(ROLES)}")
    if len(name.strip()) < 3:
        raise TeamError("Give the role a name.")
    db.execute("INSERT INTO team_roles (key, name, prefix, base, specialization, skills, responsibilities, created_by,"
               " created_at) VALUES (?,?,?,?,?,?,?,?,?)",
               (key, name.strip()[:80], prefix, base, specialization.strip()[:120], dumps(skills or []),
                responsibilities.strip()[:2000], actor, now_iso()))
    return catalog(db)[key]


def skill(member: dict[str, Any]) -> str:
    """backend, frontend, database or '' (everything), from the specialization of a developer."""
    text = member.get("specialization", "").lower()
    found = [v for k, v in SKILL_OF.items() if k in text]
    return found[0] if len(found) == 1 and "full" not in text else ""


def draft_members(db: Database, counts: dict[str, int]) -> list[dict[str, Any]]:
    """The members for a number of each role, with the usual codes and a specialization each; a person can change them."""
    known, out = catalog(db), []
    for key, n in counts.items():
        if key not in known:
            raise TeamError(f"Unknown role '{key}'")
        if not isinstance(n, int) or n < 0 or n > MAX_MEMBERS:
            raise TeamError(f"The number of members of a role is between 0 and {MAX_MEMBERS}.")
        role = known[key]
        for i in range(n):
            spec = role["specializations"][i % len(role["specializations"])] if role["base"] != "developer" else \
                role["specializations"][0]
            code = f"{role['prefix']}-{i + 1:02d}"
            out.append({"code": code, "name": code, "role": key, "specialization": spec, "skills": list(role["skills"]),
                        "responsibilities": role["responsibilities"], "modules": []})
    if len(out) > MAX_MEMBERS:
        raise TeamError(f"A team has at most {MAX_MEMBERS} members.")
    return out


def clean_members(db: Database, members: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Check the members a person configured."""
    known, out, codes = catalog(db), [], set()
    if len(members) > MAX_MEMBERS:
        raise TeamError(f"A team has at most {MAX_MEMBERS} members.")
    for m in members:
        code = str(m.get("code") or "").strip().upper()
        role = known.get(str(m.get("role") or ""))
        if role is None:
            raise TeamError(f"{code or 'A member'}: unknown role '{m.get('role')}'")
        if not CODE_RX.match(code) or code == PM:
            raise TeamError(f"'{code}' is not a usable member ID. Use letters, a hyphen and a number, like DEV-01.")
        if code in codes:
            raise TeamError(f"The member ID {code} is used twice.")
        codes.add(code)
        out.append({"code": code, "name": (str(m.get("name") or "").strip() or code)[:80], "role": role["key"],
                    "specialization": (str(m.get("specialization") or "").strip() or role["specializations"][0])[:120],
                    "skills": _texts(m.get("skills")) or list(role["skills"]),
                    "responsibilities": (str(m.get("responsibilities") or "").strip() or role["responsibilities"])[:2000],
                    "modules": _texts(m.get("modules"))})
    return out


def missing_roles(db: Database, members: list[dict[str, Any]]) -> list[str]:
    """Why a team of these members cannot start."""
    known = catalog(db)
    bases = {known[m["role"]]["base"] for m in members if m["role"] in known}
    return [f"A team needs at least one {ROLES[b]['name']}." for b in ("business_analyst", "developer") if b not in bases]


def _texts(value: Any) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[,\n]", value)
    return [str(v).strip()[:120] for v in value if str(v).strip()][:30] if isinstance(value, list) else []
