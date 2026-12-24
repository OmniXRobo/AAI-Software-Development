"""Role-based and project-level access control (spec section 71).

Permissions are checked in the backend for every API call; the UI only hides what the user
cannot do. Custom roles can be added to ``ROLE_PERMISSIONS`` through settings in a later
milestone; the built-in roles below follow the spec's list.
"""

from __future__ import annotations

from typing import Iterable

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


# Who may let the "Fully automated" mode release to production and run live business functions without asking: only
# the role that approves those releases one by one.
AUTOPILOT_LIVE_ROLES = STAGE_APPROVERS["production_release"]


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
