"""The 50 logical agents of spec section 19 as declarative definitions.

Logical agents share one harness implementation (spec allows this). Each definition has its
own instructions, tool grants, model route (purpose), limits and version, all overridable by
administrators in ``<AAI_HOME>/config/agents.json`` without code changes.

``needs`` lists enterprise adapters an agent requires. An agent whose adapter is not yet
implemented or configured is reported as unavailable and the orchestrator will not run it,
instead of pretending (spec section 103: no faked integrations).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Callable

from ..harness import ui_tools
from ..harness.loop import AgentSpec
from .contracts import contract, role_text

READ = {"list_files", "read_file", "search_code", "record_decision", "save_artifact", "graph_impact", "finish"}
MODELS = {"read_engineering_model"}
ANALYST = READ | MODELS | {"propose_business_rule", "propose_data_model", "propose_workflow"}
DEV = READ | MODELS | {"write_file", "edit_file", "delete_file", "run_command", "git_diff"}
ORCH = READ | {"delegate"}
UI_AGENTS = {"ui_ux_design", "frontend_development", "autonomous_coding", "report_generation"}  # they write screens themselves
QUALITY = {"defect_log", "defect_list", "security_scan"}

PROFILES: dict[str, dict[str, Any]] = {
    "orchestrator": {"tools": ORCH, "read_only": True,
                     "instructions": "Break the objective into concrete sub-tasks, assign each to the most suitable "
                                     "agent with delegate, include verification commands for code tasks, and finish "
                                     "with the plan summary. Do not write code yourself."},
    "analyst": {"tools": ANALYST, "read_only": True,
                "instructions": "Analyse the provided sources and produce structured, traceable findings. Separate "
                                "VERIFIED facts (with file/line source) from INFERRED ones and UNKNOWNS. Save business "
                                "rules as drafts with propose_business_rule; never invent thresholds."},
    "designer": {"tools": DEV, "read_only": False,
                 "instructions": "Produce design artifacts as files in the workspace (Markdown, JSON, HTML prototypes). "
                                 "Every interactive UI element must have a stable, unique data-testid."},
    "developer": {"tools": DEV, "read_only": False,
                  "instructions": "Implement the change in the project's existing language, framework and style. Keep "
                                  "code human-readable, parameterise SQL, never hardcode secrets, add or update tests, "
                                  "and run the build/tests yourself before finish."},
    "reviewer": {"tools": READ | MODELS | {"run_command", "git_diff"} | QUALITY, "read_only": True,
                 "instructions": "Independently review the change against requirements, business rules, security, "
                                 "maintainability and tests. Use real tool output as evidence. Finish with a list of "
                                 "issues (severity, file, line, fix). Do not modify files."},
    "tester": {"tools": DEV | QUALITY, "read_only": False,
               "instructions": "Write and run automated tests. Report real results only; never mark a test passed "
                               "unless it executed and passed. Do not weaken assertions to make tests pass."},
    "recovery": {"tools": DEV, "read_only": False,
                 "instructions": "You are the Senior Technical Recovery Agent. You are called when other agents failed"
                                 " repeatedly at the same work. Start from the facts of their attempts in the task,"
                                 " find the root cause, choose a different strategy, split the work into small"
                                 " verified steps and run the tests after each step. Never bypass security checks,"
                                 " reviews or approvals, never delete or weaken tests, and never report work as done"
                                 " that was not verified by running it. If you cannot finish, name the exact blocker."},
    "operator": {"tools": READ, "read_only": True,
                 "instructions": "Report the current state using real data only."},
}

# id, name, stage, profile, needs
_AGENTS: list[tuple[str, str, str, str, list[str]]] = [
    ("master_orchestrator", "Master Orchestrator Agent", "planning", "orchestrator", []),
    ("business_requirements", "Business Requirements Agent", "requirements", "analyst", []),
    ("reverse_engineering", "Reverse Engineering Agent", "requirements", "analyst", []),
    ("legacy_discovery", "Legacy Application Discovery Agent", "requirements", "analyst", ["browser_automation"]),
    ("modernization_advisory", "Modernization Advisory Agent", "architecture", "analyst", []),
    ("business_rules_discovery", "Business Rules Discovery Agent", "business_rules", "analyst", []),
    ("business_rules_validation", "Business Rules Validation Agent", "business_rules", "analyst", []),
    ("data_matrix", "Data Matrix and Lookup Agent", "business_rules", "analyst", []),
    ("cross_app_dependency", "Cross-Application Dependency Agent", "architecture", "analyst", []),
    ("product_planning", "Product Planning Agent", "planning", "analyst", []),
    ("sprint_planning", "Sprint Planning Agent", "planning", "analyst", []),
    ("enterprise_architecture", "Enterprise Architecture Agent", "architecture", "designer", []),
    ("technology_selection", "Technology Selection Agent", "technology", "analyst", []),
    ("technology_compatibility", "Technology Compatibility Agent", "technology", "analyst", []),
    ("ui_ux_design", "UI/UX Design Agent", "ui_ux", "designer", []),
    ("frontend_development", "Frontend Development Agent", "development", "developer", []),
    ("backend_development", "Backend Development Agent", "development", "developer", []),
    ("database_development", "Database Development Agent", "development", "developer", []),
    ("enterprise_integration", "Enterprise Integration Agent", "development", "developer", []),
    ("data_synchronization", "Data Synchronization Agent", "development", "developer", []),
    ("autonomous_coding", "Autonomous Coding Agent", "development", "developer", []),
    ("code_review", "Code Review Agent", "review", "reviewer", []),
    ("technical_recovery", "Senior Technical Recovery Agent", "development", "recovery", []),
    ("build_compilation", "Build and Compilation Agent", "build", "developer", []),
    ("debugging_self_healing", "Debugging and Self-Healing Agent", "build", "developer", []),
    ("test_case_generation", "Test Case Generation Agent", "testing", "tester", []),
    ("playwright_automation", "Playwright Automation Agent", "testing", "tester", ["browser_automation"]),
    ("api_testing", "API Testing Agent", "testing", "tester", []),
    ("database_testing", "Database Testing Agent", "testing", "tester", ["database_connections"]),
    ("integration_testing", "Integration Testing Agent", "testing", "tester", []),
    ("messaging_integration_testing", "Messaging Integration Testing Agent (ActiveMQ / Fuse)", "testing", "tester",
     ["message_broker"]),
    ("data_reconciliation", "Data Reconciliation Agent", "testing", "tester", ["database_connections"]),
    ("demo_data", "Demo Data Agent", "testing", "operator", []),
    ("regression_testing", "Regression Testing Agent", "testing", "tester", []),
    ("security_testing", "Security Testing Agent", "security", "reviewer", []),
    ("enterprise_authorization", "Enterprise Authorization Agent", "security", "reviewer", []),
    ("performance_load_testing", "Performance and Load Testing Agent", "testing", "tester", ["load_tools"]),
    ("change_impact", "Change Request and Impact Analysis Agent", "planning", "analyst", []),
    ("tfs_management", "TFS Management Agent", "planning", "operator", ["tfs"]),
    ("ci_cd", "CI/CD Agent", "deployment", "operator", ["ci_server"]),
    ("deployment", "Deployment Agent", "deployment", "operator", ["deployment_targets"]),
    ("offline_map_gis", "Offline Map and GIS Agent", "development", "developer", []),
    ("report_generation", "Report Generation Agent", "development", "developer", []),
    ("documentation", "Documentation Agent", "documentation", "designer", []),
    ("production_chatbot", "Production Chatbot Agent", "support", "operator", ["chatbot_runtime"]),
    ("ai_app_operations", "AI Application Operations Agent", "support", "operator", ["business_function_registry"]),
    ("production_support", "Production Support Agent", "support", "analyst", []),
    ("email_approval", "Email and Approval Agent", "approvals", "operator", ["smtp"]),
    ("model_benchmarking", "Model Benchmarking Agent", "operations", "operator", []),
    ("agent_health_recovery", "Agent Health and Recovery Agent", "operations", "operator", []),
    ("prerequisite_dependency", "Prerequisite and Dependency Agent", "operations", "operator", []),
    ("data_migration", "Data Migration Agent", "development", "developer", ["database_connections"]),
    ("enterprise_qa", "Enterprise Quality Assurance Agent", "review", "reviewer", []),
    ("scrum_master", "AI Scrum Master Agent", "planning", "operator", []),
]

# The model must know whom it can ask (#91 on the intranet PC: it invented an agent).
PROFILES["orchestrator"]["instructions"] += " agent_id is one of: " + ", ".join(
    a[0] for a in _AGENTS if a[3] != "orchestrator") + "."

# Adapters whose code exists in this build. An adapter is *available* only when its code is usable
# and a connection is configured (see Factory.adapter_status); the rest stay unavailable honestly.
IMPLEMENTED_ADAPTERS: set[str] = {"browser_automation", "tfs", "database_connections", "smtp", "load_tools", "ci_server",
                                   "deployment_targets", "chatbot_runtime", "business_function_registry",
                                   "message_broker"}

# Tools and extra instructions granted to an agent when it needs an adapter.
NEED_TOOLS: dict[str, set[str]] = {
    "browser_automation": {"browser_open", "browser_snapshot", "browser_click", "browser_fill",
                           "browser_fill_secret", "browser_select", "browser_screenshot", "browser_export_script"},
    "tfs": {"tfs_query_work_items", "tfs_get_work_items", "tfs_create_work_item", "tfs_add_comment"},
    "database_connections": {"db_list_tables", "db_describe_table", "db_query", "db_execute"},
    "message_broker": {"mq_send", "mq_receive", "mq_queue_stats", "camel_routes"},
    "smtp": {"email_send", "approvals_pending", "email_approval_reminder"},
    "load_tools": {"load_test_targets", "load_test_run", "jmeter_run", "k6_run"},
    "ci_server": {"ci_list_jobs", "ci_trigger_build", "ci_build_status", "ci_build_log"},
    "deployment_targets": {"deploy_list_targets", "deploy_run", "deploy_health_check"},
    "chatbot_runtime": {"support_search_docs", "support_unanswered", "support_tickets", "support_create_ticket",
                        "support_draft_guide"},
    "business_function_registry": {"ops_list_functions", "ops_call_function"},
}
NEED_INSTRUCTIONS: dict[str, str] = {
    "browser_automation": "Use the browser tools to explore the configured web application. Base every finding on"
                          " what the snapshot shows; take screenshots as evidence. Fill credentials only with"
                          " browser_fill_secret. Do not submit forms that create, change or delete data unless"
                          " the task explicitly asks for it.",
    "tfs": "Use the TFS tools for work items. Quote work item ids for every statement. Create or comment on work"
           " items only when the task asks for it; report the ids TFS returns.",
    "database_connections": "Use the db_ tools for the configured database. Start with db_list_tables and"
                            " db_describe_table; query with one SELECT at a time and quote the actual result rows as"
                            " evidence. Never guess data. Use db_execute only when the task asks for a change and the"
                            " connection is a development or test database.",
    "message_broker": "Use the message broker tools to test integrations end to end: check camel_routes and"
                      " mq_queue_stats first, send ONE clearly marked test message with mq_send, then read the"
                      " resulting messages with mq_receive and compare them with the expected test data. Quote the"
                      " message ids and route counters as evidence; never claim a route works without them.",
    "smtp": "Use approvals_pending to see what is waiting and email_approval_reminder to remind the authorised"
            " approvers. Send other e-mail with email_send only when the task asks for it, only to internal"
            " addresses, and state facts from AAI only. You cannot approve or reject anything yourself.",
    "load_tools": "Start with load_test_targets. Load test only the listed non-production targets. Prefer a JMeter"
                  " plan or k6 script in the workspace when the engine is installed, otherwise load_test_run. Start"
                  " small and increase load step by step. Report the measured numbers exactly as returned and"
                  " whether the thresholds passed; never estimate results.",
    "ci_server": "Use ci_list_jobs first. Start builds only of the listed jobs and only when the task asks for it;"
                 " follow them with ci_build_status and read ci_build_log when a build fails. Quote build numbers"
                 " and results exactly.",
    "deployment_targets": "Use deploy_list_targets first. Deploy only to development, test or UAT targets with"
                          " deploy_run; production is done by the delivery pipeline after human approval. Report"
                          " the exit code, health result and output exactly; never claim a deployment that failed.",
    "chatbot_runtime": "Review support_unanswered, check with support_search_docs whether the documentation covers"
                       " each question, open tickets for real problems, and write missing guides with"
                       " support_draft_guide using only facts from the project's documents. Drafts are reviewed by a"
                       " person before users see them.",
    "business_function_registry": "Use ops_list_functions and call only registered functions with ops_call_function."
                                  " Functions that change data need a human approval: report the approval number and"
                                  " stop; call again with approval_id only after it was approved. Report results"
                                  " exactly as returned.",
}


def default_catalog() -> dict[str, dict[str, Any]]:
    out = {}
    for aid, name, stage, profile, needs in _AGENTS:
        p = PROFILES[profile]
        tools = set(p["tools"])
        instructions = p["instructions"]
        for n in needs:
            tools |= NEED_TOOLS.get(n, set())
            if n in NEED_INSTRUCTIONS:
                instructions += " " + NEED_INSTRUCTIONS[n]
        if aid in UI_AGENTS:
            tools |= ui_tools.NAMES
            instructions += ui_tools.HINT
        out[aid] = {"id": aid, "name": name, "stage": stage, "profile": profile, "needs": needs,
                    "instructions": instructions, "tools": sorted(tools), "read_only": p["read_only"],
                    "model_purpose": aid, "max_steps": 40, "version": "1.0"}
    return out


class AgentCatalog:
    def __init__(self, overrides_path: Path | None = None) -> None:
        self.path = overrides_path
        self.delegation: dict[str, int] = {}  # settings "harness.delegation"; set by the Factory
        # Returns {adapter: (available, reason)}; set by the Factory. Without it only code presence counts.
        self.adapter_status: Callable[[], dict[str, tuple[bool, str]]] | None = None
        self.reload()

    def reload(self) -> None:
        self.agents = default_catalog()
        if self.path and self.path.exists():
            overrides = json.loads(self.path.read_text(encoding="utf-8"))
            for aid, patch in overrides.items():
                base = self.agents.get(aid, {"id": aid, "needs": [], "profile": "operator", "stage": "custom"})
                base.update({k: v for k, v in patch.items() if k != "id"})
                self.agents[aid] = base

    def availability(self, aid: str, status: dict[str, tuple[bool, str]] | None = None) -> tuple[bool, list[str]]:
        if status is None:
            status = self.adapter_status() if self.adapter_status else {}
        missing = [n for n in self.agents[aid].get("needs", [])
                   if n not in IMPLEMENTED_ADAPTERS or (n in status and not status[n][0])]
        return not missing, missing

    def list(self) -> list[dict[str, Any]]:
        out = []
        status = self.adapter_status() if self.adapter_status else {}  # once for the list, not once per agent
        for aid, a in self.agents.items():
            ok, missing = self.availability(aid, status)
            out.append({**copy.deepcopy(a), "available": ok, "missing_adapters": missing,
                        "contract": contract(a, limits=self.delegation)})
        return out

    def spec(self, aid: str, harness_cfg: dict[str, Any] | None = None) -> AgentSpec:
        if aid not in self.agents:
            raise KeyError(f"Unknown agent '{aid}'")
        a = self.agents[aid]
        h = harness_cfg or {}
        return AgentSpec(id=aid, name=a["name"], instructions=role_text(a) + a["instructions"], tools=set(a["tools"]),
                         model_purpose=a.get("model_purpose", aid),
                         max_steps=int(a.get("max_steps", h.get("max_steps", 40))),
                         max_repeat_actions=int(h.get("max_repeat_actions", 3)),
                         max_consecutive_errors=int(h.get("max_consecutive_errors", 4)),
                         max_reply_tokens=int(h.get("max_reply_tokens", 3000)),
                         read_only=bool(a.get("read_only", False)), version=str(a.get("version", "1.0")))
