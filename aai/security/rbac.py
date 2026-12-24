"""Role-based and project-level access control (spec section 71).

Permissions are checked in the backend for every API call; the UI only hides what the user
cannot do. The built-in roles below follow the spec's list; an administrator can add roles of the
organization to them (``OwnRoles``).
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from ..storage.db import dumps, loads, now_iso

ALL = "*"

PERMISSIONS = {
    "dashboard.view": "View dashboards",
    "project.read": "Read projects, tasks, knowledge",
    "project.create": "Create projects",
    "project.write": "Edit project data, rules and data matrix",
    "task.create": "Create agent tasks",
    "task.control": "Pause, resume, cancel, retry tasks",
    "knowledge.index": "Index source code",
    "approval.decide": "Decide approvals (stage-restricted, see STAGE_APPROVERS)",
    "llm.manage": "Manage LLM endpoints, models and routes",
    "settings.write": "Change system settings",
    "users.manage": "Manage users and roles",
    "audit.read": "Read the audit log",
    "system.control": "Kill switch, backups, service control",
    "integrations.manage": "Add, change, test and remove connections to external systems (TFS, web apps)",
    "support.manage": "Manage production support: widget channels, tickets, send tickets back as change requests",
    "standup.run": "Prepare and run AI stand-up meetings, record action items and blockers, approve minutes",
    "agents.manage": "Edit agent identities (display name, role title, icon, avatar, voice)",
    "management.view": "Management Command Center, agent scorecards and management reports (own projects only)",
    "reports.manage": "Create report schedules and e-mail distribution lists",
    "security.triage": "Mark security findings as accepted risk or false positive, with a reason",
}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "administrator": {ALL},
    "business_analyst": {"dashboard.view", "project.read", "project.write", "task.create", "approval.decide"},
    "product_owner": {"dashboard.view", "project.read", "project.create", "project.write", "task.create",
                      "approval.decide", "support.manage", "standup.run", "management.view", "reports.manage"},
    "project_manager": {"dashboard.view", "project.read", "project.create", "task.create", "task.control",
                        "approval.decide", "standup.run", "agents.manage", "management.view", "reports.manage"},
    "ui_ux_designer": {"dashboard.view", "project.read", "task.create", "approval.decide"},
    "developer": {"dashboard.view", "project.read", "project.write", "task.create", "task.control",
                  "knowledge.index", "approval.decide"},  # stage-restricted: change requests only
    "technical_lead": {"dashboard.view", "project.read", "project.write", "task.create", "task.control",
                       "knowledge.index", "approval.decide", "llm.manage", "integrations.manage",
                       "support.manage", "standup.run", "agents.manage", "management.view", "reports.manage", "security.triage"},
    "database_engineer": {"dashboard.view", "project.read", "project.write", "task.create"},
    "integration_engineer": {"dashboard.view", "project.read", "project.write", "task.create",
                             "integrations.manage"},
    "qa_engineer": {"dashboard.view", "project.read", "task.create", "approval.decide"},  # sign-offs only
    "qa_lead": {"dashboard.view", "project.read", "task.create", "task.control", "approval.decide", "standup.run", "management.view"},
    "security_engineer": {"dashboard.view", "project.read", "audit.read", "approval.decide", "security.triage"},
    "release_manager": {"dashboard.view", "project.read", "task.control", "approval.decide", "support.manage", "management.view"},
    "support_engineer": {"dashboard.view", "project.read", "task.create", "support.manage"},
    "viewer": {"dashboard.view", "project.read"},
}

# Which roles may approve which lifecycle stage. Administrators are deliberately NOT
# automatic approvers of business stages: approval must come from the accountable role.
STAGE_APPROVERS: dict[str, set[str]] = {
    "requirements": {"business_analyst", "product_owner"},
    "business_rules": {"business_analyst", "product_owner"},
    "architecture": {"technical_lead"},
    "technology": {"technical_lead"},
    "ui_ux": {"ui_ux_designer", "product_owner"},
    "database_design": {"technical_lead", "database_engineer"},
    "test_cases": {"qa_lead"},
    "modernization": {"technical_lead", "product_owner"},
    "user_acceptance": {"product_owner", "business_analyst"},
    "tool_action": {"technical_lead", "administrator"},
    "production_release": {"release_manager"},
    "test_deployment": {"technical_lead", "project_manager", "release_manager"},
    "change_request": {"developer", "technical_lead"},
    "operations": {"product_owner", "technical_lead", "release_manager"},
}

# Human confirmations inside a pipeline (not approvals of an artifact, but sign-offs of an outcome).
CONFIRMERS: dict[str, set[str]] = {
    "manual_testing": {"qa_engineer", "qa_lead"},
    "po_acceptance": {"product_owner"},
}
# Who may answer pipeline questions (e.g. "which technology?") and skip/retry stages.
PIPELINE_DECIDERS = {"administrator", "product_owner", "project_manager", "technical_lead"}

BUILT_IN = frozenset(ROLE_PERMISSIONS)
# With these a role could give itself every other right, so only the administrator has them.
RESERVED = {"users.manage", "settings.write", "system.control"}


class OwnRoles:
    """Roles of the organization, next to the built-in ones, which cannot be changed. They are kept in the database and
    put into ``ROLE_PERMISSIONS``, ``STAGE_APPROVERS`` and ``CONFIRMERS``, so every check sees them at once."""

    def __init__(self, db: Any) -> None:
        self.db = db
        self.apply()

    def list(self) -> list[dict[str, Any]]:
        return [{**r, "permissions": loads(r["permissions"], []), "stages": loads(r["stages"], [])}
                for r in self.db.query("SELECT * FROM own_roles ORDER BY name")]

    def apply(self) -> None:
        own = self.list()
        for name in [n for n in ROLE_PERMISSIONS if n not in BUILT_IN]:
            del ROLE_PERMISSIONS[name]
        for people in (*STAGE_APPROVERS.values(), *CONFIRMERS.values()):
            people &= BUILT_IN
        for r in own:
            ROLE_PERMISSIONS[r["name"]] = set(r["permissions"])
            for stage in r["stages"]:
                for where in (STAGE_APPROVERS, CONFIRMERS):
                    if stage in where:
                        where[stage].add(r["name"])

    def save(self, name: str, permissions: Iterable[str], stages: Iterable[str], by: str) -> None:
        wanted, stages = set(permissions) | {"dashboard.view"}, sorted(set(stages))
        if not re.fullmatch(r"[a-z][a-z0-9_]{2,40}", name) or name in BUILT_IN:
            raise ValueError("The name needs 3 to 41 small letters, digits or _, and must not be one of a built-in role.")
        if unknown := sorted(wanted - set(PERMISSIONS)):
            raise ValueError(f"Unknown permissions: {', '.join(unknown)}")
        if reserved := sorted(wanted & RESERVED):
            raise ValueError(f"Only the administrator role can have {', '.join(reserved)}.")
        if unknown := [s for s in stages if s not in STAGE_APPROVERS and s not in CONFIRMERS]:
            raise ValueError(f"Unknown stages: {', '.join(unknown)}")
        if stages:
            wanted |= {"approval.decide", "project.read"}
        with self.db.transaction():
            self.db.execute("DELETE FROM own_roles WHERE name=?", (name,))
            self.db.execute("INSERT INTO own_roles (name, permissions, stages, updated_by, updated_at) VALUES (?,?,?,?,?)",
                            (name, dumps(sorted(wanted)), dumps(stages), by, now_iso()))
        self.apply()

    def delete(self, name: str) -> None:
        if not self.db.one("SELECT name FROM own_roles WHERE name=?", (name,)):
            raise LookupError("There is no such role of your own.")
        if held := [u["username"] for u in self.db.query("SELECT username, roles FROM users") if name in loads(u["roles"], [])]:
            raise ValueError(f"These people still have the role: {', '.join(held[:10])}. Take it from them first.")
        self.db.execute("DELETE FROM own_roles WHERE name=?", (name,))
        self.apply()


def permissions_for(roles: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for role in roles:
        out |= ROLE_PERMISSIONS.get(role, set())
    return out


def has_permission(roles: Iterable[str], permission: str) -> bool:
    perms = permissions_for(roles)
    return ALL in perms or permission in perms


def can_access_project(roles: Iterable[str], user_projects: Iterable[int], project_id: int) -> bool:
    roles = list(roles)
    if "administrator" in roles:
        return True
    return project_id in set(user_projects) or ALL in set(map(str, user_projects))


def can_approve_stage(roles: Iterable[str], stage: str) -> list[str]:
    """Return the roles of this user that may approve the stage (empty list: not allowed)."""
    allowed = STAGE_APPROVERS.get(stage, set())
    return sorted(set(roles) & allowed)
