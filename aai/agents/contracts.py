"""What each agent is for, what it needs, what it must deliver and what it may do.

The 54 agents of the catalogue belong to 20 specialist groups. ``contract()`` gives the complete contract of one agent:
the written part comes from the table below, the permissions from the tools the catalogue really grants, and the approval
roles from ``rbac``, so that a contract cannot promise something the program does not do.

The orchestrator enforces the contract: an agent whose deliverable is a file does not succeed without one
(``missing_deliverable``), and only orchestrators delegate, within limits (``DELEGATION``).
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from ..security.rbac import STAGE_APPROVERS

GROUPS: dict[str, str] = {
    "business_analysis": "Business Analysis", "requirements_engineering": "Requirements Engineering",
    "solution_architecture": "Solution Architecture", "ui_ux": "UI/UX Design",
    "database": "Database and Data Modelling", "business_rules": "Business Rules",
    "workflow": "Workflow and Process", "backend": "Backend Development", "frontend": "Frontend Development",
    "integration": "API and Integration", "code_review": "Code Review", "refactoring": "Refactoring",
    "debugging": "Debugging", "security": "Security", "testing": "Testing and QA",
    "automation_testing": "Automation Testing", "performance": "Performance Engineering",
    "devops": "DevOps and Deployment", "documentation": "Documentation", "project_management": "Project Management",
}

# Limits of delegation; settings "harness.delegation" can change them.
DELEGATION = {"max_depth": 3, "max_children": 25, "max_total": 60}

# The creator of a task that belongs to a delivery: the pipeline, or an AI team. They give the exact instructions that the
# work in saved batches needs, and check the document of the task themselves.
DELIVERY = ("pipeline:", "team:")

# How a task of the agent ends: what must exist before it counts as succeeded.
DELIVERABLES = {
    "file": "A file saved by this task, or a recorded decision why none is needed",
    "code": "Code whose build and tests pass, when the task has verification commands",
    "report": "Findings in the task summary, with their source",
    "subtasks": "Sub-tasks for the other agents, and the plan in the summary",
}

# agent: (group, leads the group, responsibility, inputs, outputs, deliverable)
_CONTRACTS: dict[str, tuple[str, bool, str, str, str, str]] = {
    "master_orchestrator": ("project_management", True, "Split an objective into tasks and give each one to the right agent",
                            "Objective, project context", "Sub-tasks with order and verification commands", "subtasks"),
    "business_requirements": ("business_analysis", True, "Turn a request into complete, testable requirements",
                              "Business request, documents", "Requirements, acceptance criteria", "report"),
    "reverse_engineering": ("business_analysis", False, "Explain what existing code really does",
                            "Source code", "Verified behaviour with file and line", "report"),
    "legacy_discovery": ("business_analysis", False, "Record the screens and functions of a running old application",
                         "Address and test account of the application", "Screens, fields, functions, screenshots", "report"),
    "modernization_advisory": ("solution_architecture", False, "Compare ways to replace an old application",
                               "Findings about the old application", "Options with effort, risk and recommendation", "report"),
    "business_rules_discovery": ("business_rules", True, "Find business rules in documents and code",
                                 "Documents, source code", "Rule drafts with their source", "report"),
    "business_rules_validation": ("business_rules", False, "Check rules for gaps, contradictions and duplicates",
                                  "Rule drafts, approved rules", "Problems of each rule", "report"),
    "data_matrix": ("database", True, "Define fields, lookups and dependencies between them",
                    "Requirements, screens, existing schema", "Fields with source, parent and validation", "report"),
    "cross_app_dependency": ("solution_architecture", False, "Find which applications depend on each other",
                             "Source code, configuration, application catalogue", "Dependencies with evidence", "report"),
    "product_planning": ("requirements_engineering", True, "Write epics, features and user stories",
                         "Approved requirements", "User stories with acceptance criteria", "report"),
    "sprint_planning": ("project_management", False, "Plan which stories are done in which iteration",
                        "Approved stories, capacity", "Plan of the iteration", "report"),
    "enterprise_architecture": ("solution_architecture", True, "Design the structure of the solution",
                                "Approved requirements, technology", "Architecture document with interfaces", "file"),
    "technology_selection": ("solution_architecture", False, "Recommend the technology for a solution",
                             "Requirements, installed tools", "Options and recommendation", "report"),
    "technology_compatibility": ("solution_architecture", False, "Check that versions and tools fit together",
                                 "Chosen technology, installed tools", "Conflicts and required versions", "report"),
    "ui_ux_design": ("ui_ux", True, "Design screens people can use without training",
                     "Approved stories, organisation's style", "Design document and mock-ups", "file"),
    "frontend_development": ("frontend", True, "Build the screens", "Approved design, API", "Screens with tests", "code"),
    "backend_development": ("backend", True, "Build the server side of a function",
                            "Approved stories, rules, data model", "Services and API with tests", "code"),
    "database_development": ("database", False, "Build tables, migrations and queries",
                             "Approved data model", "Migrations with undo, queries, tests", "code"),
    "enterprise_integration": ("integration", True, "Connect the application to other systems",
                               "Interface description, connection", "Integration code with tests", "code"),
    "data_synchronization": ("integration", False, "Keep data of two systems equal",
                             "Both data models, rules for conflicts", "Synchronisation code with tests", "code"),
    "autonomous_coding": ("backend", False, "Build a complete application or change, step by step",
                          "Approved stories, design, test cases, technology", "Application that builds and passes its tests",
                          "code"),
    "code_review": ("code_review", True, "Judge a change independently of its author",
                    "Changed code, requirements", "Verdict and problems with file and line", "report"),
    "technical_recovery": ("refactoring", True, "Solve what other agents failed to solve, with another strategy",
                           "Failed attempts and their errors", "Working code, or the exact blocker", "code"),
    "build_compilation": ("debugging", False, "Make the project build", "Source code, build output",
                          "Project that builds", "code"),
    "debugging_self_healing": ("debugging", True, "Find the cause of an error and correct it",
                               "Error, log, source code", "Correction with a test for it", "code"),
    "test_case_generation": ("testing", True, "Write test cases for every acceptance criterion",
                             "Approved stories, rules", "Test cases and test data", "report"),
    "playwright_automation": ("automation_testing", True, "Automate the tests of screens",
                              "Test cases, running application", "Browser tests with results", "code"),
    "api_testing": ("integration", False, "Test an API", "API description, running application",
                    "API tests with results", "code"),
    "database_testing": ("testing", False, "Test data, constraints and queries", "Data model, test database",
                         "Database tests with results", "code"),
    "integration_testing": ("integration", False, "Test how the parts work together", "Running parts, test cases",
                            "Integration tests with results", "code"),
    "messaging_integration_testing": ("integration", False, "Test message queues and routes", "Broker connection, test message",
                                      "Results with message numbers", "code"),
    "data_reconciliation": ("testing", False, "Compare the data of two systems", "Both databases, comparison rules",
                            "Differences with records", "code"),
    "demo_data": ("testing", False, "Fill the application on the test server with demo data that fits together",
                  "Generated application on the test server", "Records in every table, with a report", "report"),
    "regression_testing": ("testing", False, "Prove that existing functions still work", "Test cases, new version",
                           "Test report with real results", "code"),
    "security_testing": ("security", True, "Find security problems", "Source code, running application",
                         "Findings with severity and correction", "report"),
    "enterprise_authorization": ("security", False, "Check who may do what", "Roles, access matrix, source code",
                                 "Missing or wrong checks", "report"),
    "performance_load_testing": ("performance", True, "Measure speed under load", "Test system, target figures",
                                 "Measured figures against the targets", "code"),
    "change_impact": ("requirements_engineering", False, "Show what a change affects", "Change request, code, documents",
                      "Affected parts, effort, risk", "report"),
    "tfs_management": ("project_management", False, "Keep work items in TFS up to date", "Work items, TFS connection",
                       "Work item numbers", "report"),
    "ci_cd": ("devops", False, "Run and follow builds on the build server", "Build server connection",
              "Build numbers and results", "report"),
    "deployment": ("devops", True, "Deploy to test systems", "Approved version, deployment target",
                   "Deployment and health result", "report"),
    "offline_map_gis": ("frontend", False, "Build maps that work offline", "Map data, screens", "Map function with tests", "code"),
    "report_generation": ("backend", False, "Build reports of the application", "Report description, data model",
                          "Report with tests", "code"),
    "documentation": ("documentation", True, "Write documents from what the program really does",
                      "Source code, approved documents, screenshots", "Document", "file"),
    "production_chatbot": ("documentation", False, "Improve the answers of the support assistant",
                           "Unanswered questions, documents", "Guide drafts, tickets", "report"),
    "ai_app_operations": ("documentation", False, "Run registered business functions on request",
                          "Registered functions, approval", "Result of the function", "report"),
    "production_support": ("documentation", False, "Help to run a released application",
                           "Application, incidents", "Runbook, answers", "report"),
    "email_approval": ("workflow", True, "Remind people of approvals that wait", "Waiting approvals, e-mail connection",
                       "Sent reminders", "report"),
    "model_benchmarking": ("performance", False, "Report how well the local models work", "Benchmark results",
                           "Recommendation for each kind of work", "report"),
    "agent_health_recovery": ("devops", False, "Report tasks and agents that do not progress", "Tasks, events",
                              "Problems and next step", "report"),
    "prerequisite_dependency": ("devops", False, "Report missing tools", "Installed tools, technology",
                                "Missing tools and how to install them", "report"),
    "data_migration": ("database", False, "Move data to a new structure", "Old and new structure, test database",
                       "Migration with check and undo", "code"),
    "enterprise_qa": ("code_review", False, "Judge whether a version may go on", "Test, review and scan results",
                      "Verdict with evidence", "report"),
    "scrum_master": ("project_management", False, "Show progress and obstacles", "Tasks, pipelines", "Status and obstacles", "report"),
}

_BY_PROFILE = {"orchestrator": "subtasks", "designer": "file", "developer": "code", "tester": "code", "recovery": "code"}
_WRITES = {"write_file", "edit_file", "delete_file", "db_execute"}


def _permissions(tools: Iterable[str], read_only: bool) -> list[str]:
    tools = set(tools)
    out = ["Read the project's files"]
    if tools & _WRITES and not read_only:
        out.append("Change files in the project folder")
    if "run_command" in tools:
        out.append("Run permitted commands")
    if "save_artifact" in tools:
        out.append("Save project documents")
    if "propose_business_rule" in tools:
        out.append("Propose business rules, data models and workflows as drafts")
    if "delegate" in tools:
        out.append("Give tasks to other agents")
    prefixes = (("browser_", "Use a browser on configured applications"), ("db_", "Use configured databases"),
                ("mq_", "Send and read test messages"), ("tfs_", "Read and write TFS work items"),
                ("email_", "Send internal e-mail"), ("ci_", "Start permitted builds"),
                ("deploy_", "Deploy to test systems, never to production"), ("ops_", "Call registered business functions"))
    return out + [text for prefix, text in prefixes if any(t.startswith(prefix) for t in tools)]


def contract(agent: dict[str, Any], *, max_attempts: int = 2, limits: dict[str, int] | None = None) -> dict[str, Any]:
    """The contract of one catalogue entry, also of an agent an administrator added."""
    row = _CONTRACTS.get(agent["id"])
    if row is None:
        profile = agent.get("profile", "operator")
        row = ("project_management", False, str(agent.get("name", agent["id"])), "Task instructions", "Task summary",
               _BY_PROFILE.get(profile, "report"))
    group, lead, responsibility, inputs, outputs, deliverable = row
    tools = set(agent.get("tools", []))
    lim = {**DELEGATION, **(limits or {})}
    return {
        "group": group, "group_name": GROUPS[group], "lead": lead, "responsibility": responsibility,
        "inputs": inputs, "outputs": outputs, "deliverable": deliverable, "succeeds_with": DELIVERABLES[deliverable],
        "permissions": _permissions(tools, bool(agent.get("read_only"))),
        "approved_by": sorted(STAGE_APPROVERS.get(agent.get("stage", ""), set())),
        "retry": f"{max_attempts} attempts; a repeated failure changes the strategy or goes to a person",
        "delegates": "delegate" in tools,
        "communication": (f"Gives tasks to agents that are not orchestrators: at most {lim['max_children']} for each task and"
                          f" {lim['max_depth']} levels deep" if "delegate" in tools else
                          "Hands its summary, files and decisions to the tasks that depend on it"),
    }


def role_text(agent: dict[str, Any]) -> str:
    """One sentence for the model: without it, agents with the same profile get the same instructions."""
    row = _CONTRACTS.get(agent["id"])
    return f"Your responsibility: {row[2]}. Input: {row[3]}. Deliver: {row[4]}. " if row else ""


_GAVE_UP = re.compile(
    r"\b(?:task|request|work|assignment|job)\b[^.\n]{0,40}\b(?:can\s?not|could not|can't|couldn't)\b[^.\n]{0,20}\b(?:be )?"
    r"(?:complete|finish|perform|carr(?:y|ied)|fulfil|done|proceed)|"
    r"\b(?:I|we|agent)\b[^.\n]{0,15}\b(?:can\s?not|could not|can't|couldn't|(?:am|are|is|was) unable to)\s+(?:complete|finish|"
    r"perform|proceed|continue|fulfil|do) (?:with )?(?:the|this|it|your)\b|"
    r"^\s*(?:unable|not able) to (?:complete|finish|perform|proceed)", re.I | re.M)


def gave_up(summary: str) -> str | None:
    """The agent itself says that it did not do the work. Found on the intranet PC (#100): "The task cannot be completed
    without this EPIC" was shown as succeeded."""
    found = _GAVE_UP.search(summary or "")
    return f"the agent says that it did not do the work: {summary.strip()[:400]}" if found else None


def missing_deliverable(agent: dict[str, Any], done: list[dict[str, Any]]) -> str | None:
    """Why the task may not succeed yet, or None. ``done``: the task's tool results, {"tool", "ok"}."""
    if contract(agent)["deliverable"] != "file":
        return None
    if any(d.get("ok") and d.get("tool") in ("save_artifact", "write_file", "edit_file", "record_decision") for d in done):
        return None
    return ("this task has not saved any file, and your result must be a file. If nothing needs to change, call"
            " record_decision with the reason.")
