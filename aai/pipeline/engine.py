"""Lifecycle pipeline engine: one request → delivered, tested, deployed application (docs/END_TO_END_FLOW_ANALYSIS.md).

A pipeline is an ordered list of stages. Each stage type has one rule for passing, always based on evidence:

* ``agent``        an orchestrator task ran and succeeded (its own verification passed) and, if declared,
                   the stage's artifact exists and validates.
* ``approval``     a human with the stage role approved the exact artifact content (SHA-256 bound).
* ``question``     an authorised human answered (e.g. the technology choice).
* ``confirmation`` an authorised human confirmed an outcome (manual testing, product-owner acceptance).
* ``tfs_sync``     every item was created in TFS and the returned ids were recorded.
* ``deploy``       the administrator-defined deployment command exited 0 and the health check passed.
* ``load_test``    a real HTTP load test met its thresholds.

Failures in testing stages send the pipeline back to development with the failure details (bounded fix
cycles). Change requests run an impact analysis, wait for a developer approval and then restart
development and every later stage. Production deployment always waits for a release-manager approval.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import threading
import traceback
from pathlib import Path
from typing import Any

from ..approvals.engine import ApprovalEngine
from ..integrations import deploy as deploy_mod
from ..integrations import local_deploy
from ..integrations import tfs as tfs_mod
from ..integrations.connections import ConnectionError_, ConnectionStore
from ..orchestrator.engine import Orchestrator, OrchestratorError
from ..security.rbac import CONFIRMERS, PIPELINE_DECIDERS, STAGE_APPROVERS
from ..workspace.checkpoints import built
from ..storage.db import Database, dumps, loads, now_iso
from . import blueprints, breakdown, criteria, generation, model_files, repairs, template_text
from . import recovery as recovery_mod
from . import delivery_report as report_mod
from .full_auto import FullAuto
from .generation import Generation
from ..harness import design_master, prereq_gate, screen_batches
from ..harness.loop import BUILD_AGENTS
from .. import generators, kits, starters
from ..generators import stacks
from .artifacts import ARTIFACTS, cross_check, validate

log = logging.getLogger(__name__)


AC_FIELD = "Microsoft.VSTS.Common.AcceptanceCriteria"
PRIORITY_FIELD = "Microsoft.VSTS.Common.Priority"


class PipelineError(ValueError):
    pass


def _feature_key(story: dict[str, Any]) -> str:
    return f"{str(story.get('epic') or '').strip()}/{str(story.get('feature') or '').strip()}"


# Technology choices offered by the "technology" question. ``verify`` are the build/test commands that
# development must pass (the harness runs them; the executables must be installed on the PC).
TECH_OPTIONS: list[dict[str, Any]] = [
    {"id": "php", "label": "PHP 8 (Laravel, Composer)", "language": "php",
     "verify": [["composer", "install"], ["php", "artisan", "test"]]},
    {"id": "java", "label": "Java 17 (Spring Boot, Maven)", "language": "java", "verify": [["mvn", "-q", "verify"]]},
    {"id": "dotnet", "label": ".NET (ASP.NET Core, C#)", "language": "dotnet",
     "verify": [["dotnet", "build"], ["dotnet", "test"]]},
    {"id": "node", "label": "Node.js (React front end + Express API)", "language": "javascript",
     "verify": [["npm", "install"], ["npm", "test"]]},
    {"id": "python", "label": "Python (FastAPI + HTML front end)", "language": "python",
     "verify": [["python", "-m", "pytest", "-q"]]},
]

# Detailed choices shown after the technology: each field is (key, label, choices, multiple). A choice may carry
# "verify" to replace the build/test commands (for example Gradle instead of Maven).
COMMON_DETAILS: list[dict[str, Any]] = [
    {"key": "architecture", "label": "Architecture", "multiple": False, "choices": [
        "Layered (controllers, services, repositories)", "Clean architecture (domain at the centre)",
        "Modular monolith (one module per business area)", "Microservices (one service per business area)"]},
    {"key": "coding_style", "label": "Coding style", "multiple": False, "choices": [
        "Organisation standard (from docs/standards if present)", "Language community standard",
        "Strict: static analysis and formatting enforced in the build"]},
    {"key": "database", "label": "Database", "multiple": False, "choices": [
        "PostgreSQL", "Microsoft SQL Server", "Oracle", "MySQL / MariaDB", "IBM DB2", "SQLite (demonstration only)"]},
    {"key": "integration", "label": "Integration", "multiple": True, "choices": [
        "REST API with OpenAPI documentation", "SOAP web services (WSDL)", "Red Hat Fuse / Apache Camel routes",
        "ActiveMQ / JMS messaging", "Kafka events", "Transactional outbox table polled by a worker",
        "File exchange (CSV / XML)", "No external integration"]},
    {"key": "authentication", "label": "Sign-in", "multiple": False, "choices": [
        "Application accounts (hashed passwords)", "Active Directory / LDAP", "OpenID Connect (Keycloak, AD FS)"]},
    {"key": "testing", "label": "Testing", "multiple": True, "choices": [
        "Unit tests for every business rule", "API tests", "Playwright UI tests (Python)", "Database integration tests"]},
]
TECH_DETAILS: dict[str, list[dict[str, Any]]] = {
    "dotnet": [
        {"key": "framework", "label": "Framework", "multiple": False, "choices": [
            generation.label("aspnet"),
            "ASP.NET Core MVC", "ASP.NET Core Razor Pages", "Blazor Server", "ASP.NET Core Web API + Angular",
            "ASP.NET Core Web API + React",
            {"label": starters.STARTERS["dotnet"][1], "verify": starters.STARTERS["dotnet"][0]}]},
        {"key": "version", "label": "Version", "multiple": False, "choices": [".NET 10 (LTS)", ".NET 8 (LTS)", ".NET 6", ".NET Framework 4.8"]},
        {"key": "data_access", "label": "Data access", "multiple": False, "choices": [
            "ADO.NET", "Entity Framework Core", "Dapper"]},
    ],
    "java": [
        {"key": "framework", "label": "Framework", "multiple": False, "choices": [
            generation.label("spring"),
            "Spring Boot (MVC + Thymeleaf)", "Spring Boot (REST) + Angular", "Spring Boot (REST) + React", "Jakarta EE"]},
        {"key": "version", "label": "Version", "multiple": False, "choices": ["Java 17 (LTS)", "Java 21 (LTS)", "Java 11"]},
        {"key": "build_tool", "label": "Build tool", "multiple": False, "choices": [
            {"label": "Maven", "verify": [["mvn", "-q", "verify"]]},
            {"label": "Gradle", "verify": [["gradle", "build"]]}]},
        {"key": "data_access", "label": "Data access", "multiple": False, "choices": [
            "JDBC templates", "Spring Data JPA (Hibernate)", "MyBatis"]},
    ],
    "php": [
        {"key": "framework", "label": "Framework", "multiple": False, "choices": [
            generation.label("laravel"),
            {"label": "Laravel", "verify": [["composer", "install"], ["php", "artisan", "test"]]},
            {"label": "Symfony", "verify": [["composer", "install"], ["php", "bin/phpunit"]]},
            {"label": "Plain PHP with Composer", "verify": [["composer", "install"], ["php", "vendor/bin/phpunit"]]},
            {"label": starters.STARTERS["php"][1], "verify": starters.STARTERS["php"][0]}]},
        {"key": "version", "label": "Version", "multiple": False, "choices": ["PHP 8.3", "PHP 8.2", "PHP 8.1"]},
    ],
    "node": [
        {"key": "framework", "label": "Front end", "multiple": False, "choices": [
            "React", "Angular", "Vue", {"label": starters.STARTERS["node"][1], "verify": starters.STARTERS["node"][0]}]},
        {"key": "version", "label": "Version", "multiple": False, "choices": ["Node.js 20 (LTS)", "Node.js 22 (LTS)"]},
    ],
    "python": [
        {"key": "framework", "label": "Framework", "multiple": False, "choices": ["FastAPI", "Django", "Flask"]},
    ],
}

def _public_fields(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"key": f["key"], "label": f["label"], "multiple": f["multiple"],
             "choices": [c["label"] if isinstance(c, dict) else c for c in f["choices"]]} for f in fields]


def check_details(option_id: str, details: dict[str, Any]) -> tuple[dict[str, Any], list[list[str]] | None]:
    """Validate the detailed technology choices. Returns (clean details, verify override or None)."""
    fields = {f["key"]: f for f in TECH_DETAILS.get(option_id, []) + COMMON_DETAILS}
    clean: dict[str, Any] = {}
    verify = None
    for key, value in (details or {}).items():
        if key == "other":
            if str(value).strip():
                clean["other"] = str(value).strip()[:1000]
            continue
        if key == "api_specs":
            if str(value).strip():
                clean["api_specs"] = str(value).strip()[:4000]
            continue
        f = fields.get(key)
        if f is None:
            raise PipelineError(f"Unknown choice '{key}' for this technology")
        values = value if isinstance(value, list) else [value]
        if not f["multiple"] and len(values) > 1:
            raise PipelineError(f"Choose one {f['label'].lower()}")
        labels = {(c["label"] if isinstance(c, dict) else c): c for c in f["choices"]}
        for v in values:
            if v not in labels:
                raise PipelineError(f"'{v}' is not a {f['label'].lower()} option")
            if isinstance(labels[v], dict) and labels[v].get("verify"):
                verify = labels[v]["verify"]
        if values:
            clean[key] = values if f["multiple"] else values[0]
    stack = generation.chosen(option_id, clean)
    if stack:
        if wrong := generation.conflicts(stack, clean):
            raise PipelineError(f"AAI cannot make this application from the blueprint with {'; '.join(wrong)}. Choose what is possible, or another framework:"
                                " then the development agent writes the application.")
        return clean, stacks.commands(stack)
    return clean, verify


def _default_verify(option_id: str) -> list[list[str]]:
    return next((o["verify"] for o in TECH_OPTIONS if o["id"] == option_id), [])


TEAM_WORKS = "An AI team works on this project. Add a task on the team's board. A single agent can go on after the team is cancelled or has handed the finished project over."

_RULES = ("Work only from the files in the workspace and the information in this task. Mark anything you"
          " assume as ASSUMPTION. Never invent data, results or test outcomes.")


def _stage(key: str, type_: str, title: str, **kw: Any) -> dict[str, Any]:
    return {"key": key, "type": type_, "title": title, **kw}


# Stages with the same "group" run side by side, one "track" each; a track's stages run in order.
TEMPLATES: dict[str, list[dict[str, Any]]] = {
    "enterprise_application": [
        _stage("requirements", "agent", "Write the complete requirements specification", agent="business_requirements",
               artifact="requirements",
               instructions="Turn the user's request below into a complete, structured requirements specification"
                            " (purpose, users and roles, modules and screens, business rules, data, integrations,"
                            " non-functional requirements, open questions). Large applications are organised by"
                            " module; give every screen an id. Save it with save_artifact kind 'requirements'"
                            " (Markdown).\n\nUSER REQUEST:\n{request}"),
        _stage("approve_requirements", "approval", "Approve the requirements", approval_stage="requirements",
               artifacts=["requirements"]),
        _stage("user_stories", "agent", "Break down into epics, features and user stories",
               agent="business_requirements", artifact="user_stories",
               instructions="Read docs/aai/REQUIREMENTS.md and break it down into epics (business areas), features"
                            " (capabilities inside an epic) and user stories. Save the stories with save_artifact kind"
                            " 'user_stories' as a JSON array of {{id (e.g. US-001), epic (epic title), feature (feature"
                            " title), title, as_a, i_want, so_that, acceptance_criteria: [short testable"
                            " statements, one per behaviour, specific to this story; AAI asks you for the title and"
                            " detailed description of each one afterwards],"
                            " priority (1-4), screen (screen id, optional), business_objective (one sentence), preconditions,"
                            " main_flow, alternative_flows, exception_flows, data_requirements, rules (keys of the business"
                            " rules it follows), depends_on (story ids; the last seven are lists of short texts, leave out"
                            " what does not apply)}}. Give numbers and names instead of words like 'fast' or 'some'. Stories of the same feature use exactly"
                            " the same epic and feature titles. Cover every requirement."),
        _stage("approve_stories", "approval", "Approve the epics, features and user stories",
               approval_stage="requirements", artifacts=["user_stories"]),
        _stage("tfs_stories", "tfs_sync", "Create epics, features, user stories and acceptance criteria in TFS (linked)",
               what="user_stories"),
        # --- after the business analyst's approval: test design and UI/UX design side by side
        _stage("test_design", "agent", "Write the test plan, test cases and test data", agent="test_case_generation",
               artifact="test_cases", group="design", track="tests",
               instructions="Read docs/aai/user_stories.json and docs/aai/REQUIREMENTS.md. Write test cases covering"
                            " every acceptance criterion, including negative cases and boundary values. Save them with"
                            " save_artifact kind 'test_cases' as a JSON array of {{id (TC-001), story_id, title, type"
                            " (functional|ui|api|integration|performance|security|regression), preconditions, steps:"
                            " [{{action, expected}}], test_data: {{field: value}} or [rows], criterion_id (the id of"
                            " the acceptance criterion it checks, e.g. AC 01)}}. Every acceptance criterion needs at"
                            " least one test case."),
        _stage("approve_tests", "approval", "Approve the test cases and test data", approval_stage="test_cases",
               artifacts=["test_cases"], group="design", track="tests"),
        _stage("tfs_tests", "tfs_sync", "Create the test cases in TFS (linked to their acceptance criteria)", what="test_cases",
               group="design", track="tests"),
        _stage("tfs_test_plan", "tfs_sync", "Create the test plan and suites in TFS", what="test_plan",
               group="design", track="tests"),
        _stage("ui_ux", "agent", "Design the screens: mock-ups for approval", agent="ui_ux_design",
               artifact="ui_ux_design", group="design", track="ui", prepare="design",
               instructions="Read docs/aai/REQUIREMENTS.md and docs/aai/user_stories.json, and the design brief in"
                            " docs/aai/design_inputs/ (THEME.json: organisation, colours, fonts; any descriptions of"
                            " uploaded mock-ups).\nDESIGN BRIEF: {design_brief}{design_feedback}\n\nFor every screen:"
                            " save a static HTML mock-up with save_artifact kind 'mockup' and name = the screen id"
                            " (inline CSS only, no scripts, no external files, the organisation's colours and fonts,"
                            " realistic sample data, a data-testid on every interactive element, dir=\"rtl\" variant"
                            " notes for Arabic). Then save the design document with save_artifact kind 'ui_ux_design':"
                            " screen list with ids, navigation, fields, validation, roles, accessibility and the"
                            " data-testid of every control."),
        _stage("approve_design", "design_review", "Approve the UI/UX design (or ask for changes)",
               approval_stage="ui_ux", group="design", track="ui"),
        _stage("technology", "question", "Choose the technology, framework, coding style and integrations",
               question="Which technology, framework, coding style and integrations should the application use?",
               options="tech"),
        _stage("engineering_model", "model", "Use the approved business rules, data model and workflows"),
        _stage("development", "agent", "Build the application (plan, compile, test, fix until green)",
               agent="autonomous_coding", verify="technology", plan=True,
               instructions="Build the application with: {technology_label}.\nCHOICES:\n{technology_details}\nNOTES:"
                            " {technology_notes}\n\nFollow docs/aai/REQUIREMENTS.md, docs/aai/user_stories.json, the"
                            " approved design docs/aai/UI_UX_DESIGN.md and mock-ups in docs/aai/mockups/, and the test"
                            " cases and test data in docs/aai/test_cases.json. FIRST save your task list with"
                            " save_artifact kind 'dev_plan': a JSON array of {{id, title, status: todo|doing|done,"
                            " stories: [story ids], depends_on: [item ids], files: [], tests: []}}, one item per"
                            " module or screen, in build order: project foundation and database first, then the"
                            " security foundation (sign-in, sessions, roles, permissions, audit), master data, then"
                            " each business workflow, reports and integrations, each depending on what it uses."
                            " When an item is done save it again with 'files' (the files that implement it) and"
                            " 'tests' (its test files): AAI checks both. Use the security foundation kit in the"
                            " workspace ({security_kit}) for passwords, sign-in, sessions, roles, record-level"
                            " permissions, separation of duties and audit; do not write your own. Save"
                            " save_artifact kind 'run_config' (how AAI starts the application and signs in: {{start:"
                            " [command with {{port}}], health: '/', pages: ['/...'], login: {{path, form, token_field}},"
                            " users: [one TEST account per role: {{role, username, password}}]}}) and kind"
                            " 'access_matrix' (JSON array of {{id, method, path, roles: [allowed roles, or '*' for"
                            " public], story_id, body (example JSON for writes)}}, one per endpoint): after you"
                            " finish, AAI starts the application, opens every page in a browser and tests every"
                            " permission with every role. Use the data-testid values from the mock-ups, put"
                            " data-help-id=<screen id> on each page's body and include help/f1-help.js. Write unit"
                            " tests for every business rule. Run the build and tests yourself with run_command, read"
                            " the errors, fix and repeat until everything passes, then call finish. The task only"
                            " succeeds when these commands pass: {verify_text}.{change_text}{fix_text}"),
        _stage("verify_app", "evidence", "Platform verification: start the app, open every page in a browser,"
               " test sign-in and permissions, trace every story to code and tests", on_fail="development"),
        _stage("code_review", "agent", "Independent code review", agent="code_review", artifact="review_report",
               instructions="Review the implementation against docs/aai/REQUIREMENTS.md and the user stories:"
                            " correctness, security (injection, authorisation, secrets), error handling,"
                            " maintainability and test coverage. List the source files with list_files (pattern"
                            " '*') and read them; you cannot run commands (this review is read-only), so judge the"
                            " tests by reading them (the build runs: {verify_text}). Save the"
                            " review with save_artifact kind 'review_report': a verdict line 'VERDICT: PASS' or"
                            " 'VERDICT: FAIL', then the issues (severity, file, line, fix).",
               verdict=True, on_fail="development"),
        _stage("security_scan", "security_scan", "Security scan of the source code", on_fail="development",
               block_on=["critical", "high"]),
        _stage("approve_test_deploy", "approval", "Approve deployment to the test server",
               approval_stage="test_deployment", artifacts=["@source"]),
        _stage("deploy_test", "deploy", "Deploy to the test server", environment="test"),
        _stage("system_test", "agent", "Automated functional, UI (Playwright), API and security tests on the test server",
               agent="regression_testing", artifact="test_report", verify="technology", on_fail="development",
               instructions="The application is deployed on the test server at {test_url}. Implement automated"
                            " tests for every case in docs/aai/test_cases.json: UI and functional cases as Python"
                            " Playwright scripts in tests/e2e/ (pytest, sync API, data-testid selectors, a screenshot"
                            " per screen saved under docs/aai/screenshots/), API cases as API tests, and security"
                            " cases (access by each role, input validation, injection attempts) against {test_url}."
                            " Run them with run_command and report REAL results only. Save the report with"
                            " save_artifact kind 'test_report': a verdict line 'VERDICT: PASS' or 'VERDICT: FAIL',"
                            " then each test case id with PASS/FAIL and the evidence.{change_text}",
               verdict=True),
        _stage("performance", "load_test", "Performance test on the test server", on_fail="development"),
        _stage("manual_testing", "confirmation", "Manual testing sign-off by testers", confirm_as="manual_testing"),
        _stage("po_acceptance", "confirmation", "Product owner demo and acceptance", confirm_as="po_acceptance"),
        _stage("user_manual", "agent", "Write the user manual", agent="documentation", artifact="user_manual",
               extra_artifacts=["user_manual_ar"],
               instructions="Write the user manual of the delivered application for its end users, in English AND"
                            " in Arabic, from docs/aai/REQUIREMENTS.md, docs/aai/UI_UX_DESIGN.md, the mock-ups and"
                            " the screenshots in docs/aai/screenshots, and the code. One '## ' section per screen"
                            " with the heading followed by {{#<screen id>}} (the same id as data-help-id), explaining"
                            " its purpose, fields, buttons, rules and messages step by step, with the screen's"
                            " screenshot as ![<screen name>](screenshots/<file>.png) when one exists; then sections"
                            " for common tasks, roles and permissions, and FAQ. Plain, spoken-style sentences: the"
                            " text is also narrated in the manual's video. Save the English manual with save_artifact"
                            " kind 'user_manual' and the Arabic translation (same sections, same {{#id}} anchors,"
                            " same screenshots) with kind 'user_manual_ar'.{change_text}"),
        _stage("publish_manual", "manual", "Publish the user manual: F1 help site, PDF and narrated videos (English and Arabic)"),
        _stage("approve_production", "approval", "Approve the production release",
               approval_stage="production_release", artifacts=["@source", "user_manual"]),
        _stage("deploy_production", "deploy", "Deploy to production", environment="production"),
        _stage("support_handover", "agent", "Production support runbook", agent="production_support",
               artifact="support_runbook",
               instructions="The application is live at {production_url}. Write the production support runbook from"
                            " the workspace: architecture summary, configuration, how to monitor, known issues, common"
                            " incidents with diagnosis steps, and the FAQ the support chat will answer. Save it with"
                            " save_artifact kind 'support_runbook'."),
    ],
}

RECOVERY_AGENT = "technical_recovery"
LANGUAGE = {"python": "python", "php": "php", "java": "java", "dotnet": "dotnet", "node": "javascript"}

SOURCE_SKIP = {".git", ".aai", ".aai_human", ".aai_deploy", ".aai_green", ".pytest_cache", "node_modules", "bin", "obj", "target", "dist", "build", "__pycache__", ".venv", "vendor"}


NEEDS_RECORDS = re.compile(r"overlap|double[- ]book|already booked|same (?:days?|dates?|times?|period)|(?:more|longer) than|at most|maximum|\blimit|balance|quota|remaining|days? (?:that are )?left"
                           r"|\bper (?:day|week|month|year)|\ba (?:day|week|month|year)\b|expir|نفس (?:الأيام|اليوم|الوقت)|تداخل|الحد الأقصى|رصيد|المتبقي", re.I)


def source_hash(root: Path) -> str:
    """SHA-256 over the workspace source (paths + contents), used to bind deployment approvals to code."""
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if p.is_file() and not (set(rel.parts) & SOURCE_SKIP) and not built(rel.as_posix()):
            h.update(rel.as_posix().encode())
            h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


class _Ctx(dict):
    def __missing__(self, key: str) -> str:
        return ""


class PipelineEngine(FullAuto, Generation):
    def __init__(self, db: Database, *, orchestrator: Orchestrator, approvals: ApprovalEngine,
                 connections: ConnectionStore, audit: Any, max_fix_cycles: int = 5) -> None:
        self.db, self.orch, self.approvals, self.connections, self.audit = db, orchestrator, approvals, connections, audit
        self.max_fix_cycles = max_fix_cycles
        self._safe_seen: dict[int, tuple[int, str]] = {}  # delivery -> the version of the blueprint whose safety checks were looked at, and the hour
        self._documents_seen: dict[int, int] = {}  # delivery -> the newest task when its documents were checked
        self.browser_checks = True
        self.evidence_gate: Any = None  # tests replace the gate; production uses aai.quality.evidence.run_gate
        self.tfs_transport: Any = None  # tests only
        self.health_attempts = 5
        # optional services wired by the Factory (None in a bare engine: the stage then reports what is missing)
        self.security: Any = None          # SecurityScanner, for the security_scan stage
        self.gateway: Any = None           # Gateway, to describe uploaded mock-up images with a vision model
        self.pdf: Any = None               # callable(html) -> bytes, for the user manual PDF
        self.render_png: Any = None        # callable([html]) -> [png], slides of the manual videos
        self.speech: Any = None            # SpeechService (Piper), narration of the manual videos
        self.manual_video: dict[str, Any] = {"fail_without_video": False, "rate": 1.0}
        self.design_defaults: dict[str, Any] = {}  # settings "design": organisation, colours, fonts
        orchestrator.finish_checks.append(self._artifact_finish_check)
        orchestrator.retry_handlers.append(self._retry_whole_app)
        approvals.involved.append(self.involved)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self.deploy_hold: Any = None  # (project id) -> why nothing is deployed now, or ""; set by AAI Commander
        self.deploy_listeners: list[Any] = []  # called with (project id, environment, result) after every deployment
        if hasattr(orchestrator, "lifecycle_listeners"):
            orchestrator.lifecycle_listeners.append(self._wake.set)
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ creation / reads
    def start(self, *, project_id: int, request: str, created_by: str, template: str = "enterprise_application",
              title: str | None = None, options: dict[str, Any] | None = None) -> int:
        if template not in TEMPLATES:
            raise PipelineError(f"Unknown pipeline template '{template}'")
        if not request.strip():
            raise PipelineError("The request is empty")
        if self.orch.project(project_id)["execution_mode"] == "team":
            raise PipelineError(TEAM_WORKS)
        active = self.db.one("SELECT id FROM pipelines WHERE project_id=? AND status NOT IN ('completed','cancelled')",
                             (project_id,))
        if active:
            raise PipelineError(f"Project already has an active pipeline (#{active['id']}). Use a change request.")
        title = title or request.strip().split("\n")[0][:120]
        request = request.strip() + self.orch.facts(project_id)
        opts = options or {}
        context = {"request": request, "options": opts, "tfs": {"user_stories": {}, "test_cases": {}},
                   "deployments": {}, "change_requests": [], "fix_notes": [], "fix_cycles": 0, "history": []}
        marker = Path(self.orch.workspace(project_id)) / "docs/aai/requirements/loaded.json"
        if marker.is_file():  # requirements a person loaded before this delivery was started; used once
            context["loaded"] = loads(marker.read_text(encoding="utf-8"), {})
            marker.unlink()
        now = now_iso()
        with self.db.transaction() as tx:  # the runner must never see a delivery with only some of its stages
            cur = tx.execute("INSERT INTO pipelines (project_id, template, title, request, status, context, created_by,"
                             " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                             (project_id, template, title, request,
                              "running", dumps(context), created_by, now, now))
            pid = int(cur.lastrowid)
            for i, st in enumerate(TEMPLATES[template]):
                tx.execute("INSERT INTO pipeline_stages (pipeline_id, seq, key, type, title) VALUES (?,?,?,?,?)",
                           (pid, i, st["key"], st["type"], st["title"]))
        self.audit.record(actor=created_by, action="pipeline.start", project_id=project_id,
                          target=f"pipeline:{pid}", details={"template": template})
        self.advance(pid)
        return pid

    def get(self, pid: int) -> dict[str, Any]:
        p = self.db.one("SELECT * FROM pipelines WHERE id=?", (pid,))
        if not p:
            raise PipelineError(f"Pipeline #{pid} not found")
        p["context"] = loads(p["context"], {})
        stages = self.db.query("SELECT * FROM pipeline_stages WHERE pipeline_id=? ORDER BY seq", (pid,))
        defs = {s["key"]: s for s in TEMPLATES[p["template"]]}
        for s in stages:
            s["evidence"] = loads(s["evidence"], {})
            d = defs.get(s["key"], {})
            if s["type"] == "question" and s["status"] == "waiting":
                s["question"] = d.get("question")
                s["options"] = [{"id": o["id"], "label": o["label"], "details": _public_fields(TECH_DETAILS.get(o["id"], []))}
                                for o in TECH_OPTIONS] if d.get("options") == "tech" else []
                s["common_details"] = _public_fields(COMMON_DETAILS) if d.get("options") == "tech" else []
            if s["type"] == "design_review":
                s["design_feedback"] = (p["context"].get("design_feedback") or [])[-5:]
            if s["type"] == "confirmation":
                s["confirm_roles"] = sorted(CONFIRMERS.get(d.get("confirm_as", ""), set()))
        p["stages"] = stages
        p["change_requests"] = self.change_requests(pipeline_id=pid)
        return p

    def list(self, project_id: int | None = None) -> list[dict[str, Any]]:
        sql = "SELECT id, project_id, title, status, cycle, created_by, created_at, updated_at FROM pipelines"
        rows = self.db.query(sql + (" WHERE project_id=?" if project_id else "") + " ORDER BY id DESC",
                             (project_id,) if project_id else ())
        for r in rows:
            cur = self.db.one("SELECT key, title, status FROM pipeline_stages WHERE pipeline_id=? AND status NOT IN"
                              " ('succeeded','skipped') ORDER BY seq LIMIT 1", (r["id"],))
            r["current_stage"] = cur
        return rows

    # ------------------------------------------------------------------ helpers
    def _defs(self, p: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {s["key"]: s for s in TEMPLATES[p["template"]]}

    def _save_ctx(self, pid: int, ctx: dict[str, Any], status: str | None = None) -> None:
        if status:
            self.db.execute("UPDATE pipelines SET context=?, status=?, updated_at=? WHERE id=?",
                            (dumps(ctx), status, now_iso(), pid))
        else:
            self.db.execute("UPDATE pipelines SET context=?, updated_at=? WHERE id=?", (dumps(ctx), now_iso(), pid))

    def _set_stage(self, sid: int, status: str, *, message: str | None = None, evidence: dict[str, Any] | None = None,
                   **cols: Any) -> None:
        sets, vals = ["status=?"], [status]
        if message is not None:
            sets.append("message=?")
            vals.append(message[:2000])
        if evidence is not None:
            sets.append("evidence=?")
            vals.append(dumps(evidence))
        if status == "running":
            sets.append("started_at=COALESCE(started_at, ?)")
            vals.append(now_iso())
        if status in ("succeeded", "failed", "skipped"):
            sets.append("finished_at=?")
            vals.append(now_iso())
        for k, v in cols.items():
            sets.append(f"{k}=?")
            vals.append(v)
        self.db.execute(f"UPDATE pipeline_stages SET {', '.join(sets)} WHERE id=?", (*vals, sid))  # nosec B608

    def _workspace(self, p: dict[str, Any]) -> Path:
        return self.orch.workspace(p["project_id"])

    def _artifact_content(self, p: dict[str, Any], names: list[str]) -> tuple[str, str]:
        ws = self._workspace(p)
        parts, refs = [], []
        for n in names:
            if n == "@source":
                parts.append("source:" + source_hash(ws))
                refs.append("workspace source")
                continue
            if n == "@mockups":
                folder = ws / "docs/aai/mockups"
                files = sorted(folder.glob("*.html")) if folder.is_dir() else []
                if not files:
                    raise PipelineError("No mock-ups were saved in docs/aai/mockups/")
                for f in files:
                    parts.append(f.name + "\n" + f.read_text(encoding="utf-8"))
                refs.append(f"{len(files)} mock-ups")
                continue
            f = ws / ARTIFACTS[n]
            if not f.exists():
                raise PipelineError(f"Artifact {ARTIFACTS[n]} does not exist")
            parts.append(f.read_text(encoding="utf-8"))
            refs.append(ARTIFACTS[n])
            if n == "test_cases":
                for extra in ("docs/aai/TEST_PLAN.md", "docs/aai/test_data.json"):
                    ef = ws / extra
                    if ef.is_file():
                        parts.append(ef.read_text(encoding="utf-8"))
                        refs.append(extra)
        return hashlib.sha256("\n\x00\n".join(parts).encode()).hexdigest(), ", ".join(refs)

    def _fmt(self, p: dict[str, Any], d: dict[str, Any]) -> str:
        ctx = p["context"]
        tech = ctx.get("technology") or {}
        verify = self._verify(p, d)
        changes = ctx.get("change_requests") or []
        change_text = ""
        if changes:
            change_text = "\n\nAPPROVED CHANGE REQUESTS (implement all, see docs/aai/change_requests/):\n" + "\n".join(
                f"- CR-{c['id']}: {c['title']}: {c['prompt']}" for c in changes)
        # Only notes from this stage or from later stages that sent work back: found in the Bus Trip acceptance
        # test, development was given the reviewer notes meant for the test-design and UI/UX stages.
        order = list(self._defs(p))
        here = order.index(d["key"]) if d.get("key") in order else 0
        notes = [n for n in self._open_notes(p) if n.get("stage") not in order or order.index(n["stage"]) >= here]
        fix_text = ""
        if notes:
            fix_text = "\n\nFAILURES TO FIX FROM LATER STAGES (most recent last):\n" + "\n".join(
                f"- [{n['stage']}] {n['detail'][:1500]}" for n in notes[-3:])
        details = tech.get("details") or {}
        tech_details = "\n".join(f"- {k.replace('_', ' ')}: {', '.join(v) if isinstance(v, list) else v}"
                                  for k, v in details.items() if v) or "- none given"
        feedback = ctx.get("design_feedback") or []
        design_fb = ""
        if feedback:
            design_fb = "\n\nDESIGN FEEDBACK TO APPLY (newest last; keep everything else that was approved):\n" + "\n".join(
                f"- {f['by']}: {f['text']}" + (f" (uploaded: {', '.join(f['files'])})" if f.get("files") else "")
                for f in feedback[-5:])
        values = _Ctx(request=ctx.get("request", ""), technology_label=tech.get("label", ""),
                      technology_details=tech_details, design_brief=self._design_brief(p), design_feedback=design_fb,
                      technology_notes=tech.get("notes") or "none given",
                      verify_text=" && ".join(" ".join(c) for c in verify) or "(none)",
                      test_url=ctx.get("deployments", {}).get("test", {}).get("url", "(not deployed)"),
                      production_url=ctx.get("deployments", {}).get("production", {}).get("url", "(not deployed)"),
                      change_text=change_text, fix_text=fix_text,
                      security_kit=kits.describe(tech.get("id") or ""))
        text = d.get("instructions", "").format_map(values)
        maker = blueprints.technology(ctx)
        if d.get("key") == "development" and not maker and (made := (self._evidence_of(p, "engineering_model") or {}).get("files")):
            text += ("\n\nAPPROVED ENGINEERING MODEL. It is approved, so build exactly this: the tables of docs/aai/model/DATA_MODEL.md with the"
                     " script for the chosen database in docs/aai/model/schema/, and the states and rules of the generated code in"
                     " docs/aai/model/code/. Copy that code with its tests into the source folders without changing its logic (only the package"
                     " or import lines), call it in the API for every action, and save the state in the same transaction as the record."
                     "\nFiles: " + ", ".join(made[:40]))
        if "{fix_text}" not in d.get("instructions", ""):
            # Notes given when a person restarts this stage (e.g. after rejecting its document) must reach the
            # agent; before, only the development stage received them.
            own = [n for n in notes if n.get("stage") == d.get("key")]
            if own:
                text += "\n\nREVIEWER FEEDBACK ON YOUR PREVIOUS RESULT (fix all of it, newest last):\n" + "\n".join(
                    f"- {n['detail'][:1500]}" for n in own[-3:])
        if d.get("plan") and not maker and tech.get("id") in starters.STARTERS:
            text += starters.describe(self._workspace(p))
        return text + "\n\n" + _RULES

    def verify_commands(self, project_id: int) -> list[list[str]]:
        """The build and test commands of the project's technology (its latest pipeline), for the workspace."""
        row = self.db.one("SELECT context FROM pipelines WHERE project_id=? ORDER BY id DESC LIMIT 1", (project_id,))
        return ((loads(row["context"], {}) if row else {}).get("technology") or {}).get("verify") or []

    def _verify(self, p: dict[str, Any], d: dict[str, Any]) -> list[list[str]]:
        if d.get("verify") == "technology":
            return (p["context"].get("technology") or {}).get("verify") or []
        return d.get("verify") or []

    def _fail_or_fix(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any], detail: str) -> None:
        """A testing stage failed: go back to the fix target with the details, or stop after too many cycles."""
        ctx = p["context"]
        target = d.get("on_fail")
        if target and ctx.get("fix_cycles", 0) < self.max_fix_cycles:
            ctx["fix_cycles"] = ctx.get("fix_cycles", 0) + 1
            last = (ctx.get("fix_notes") or [{}])[-1]
            # The same stage failing twice in a row means the fix strategy did not work: the next fix task goes
            # to the recovery agent with the facts of the earlier attempts.
            ctx["stuck_cycles"] = ctx.get("stuck_cycles", 0) + 1 if last.get("stage") == stage["key"] else 0
            ctx.setdefault("fix_notes", []).append({"stage": stage["key"], "detail": detail, "at": now_iso()})
            repairs.begin(ctx, stage["key"], detail, self.max_fix_cycles)
            self._set_stage(stage["id"], "failed", message=detail)
            self._save_ctx(p["id"], ctx)
            self._restart(p["id"], target, actor="pipeline", reason=f"{stage['key']} failed: fix cycle"
                                                                     f" {ctx['fix_cycles']}")
            return
        if target:
            repairs.stop(ctx, stage["key"], detail, self.max_fix_cycles)
        self._set_stage(stage["id"], "failed", message=detail + ("" if not target else
                        f" (stopped after {self.max_fix_cycles} automatic fix cycles)"))
        self._save_ctx(p["id"], ctx, "needs_attention")

    # ------------------------------------------------------------------ main loop
    def _revive_retried(self) -> None:
        """A cancelled pipeline whose build-stage task a person retried afterwards continues. Found on the intranet
        PC: the pipeline was cancelled while #47 ran, #47 was retried on its own page and succeeded, and row 13 stayed
        "running" for good because a cancelled pipeline is never advanced (and a running row has no Retry button)."""
        for r in self.db.query("SELECT p.id, p.updated_at, s.id AS sid, s.task_id FROM pipelines p JOIN pipeline_stages s"
                               " ON s.pipeline_id=p.id WHERE p.status='cancelled' AND s.status IN ('running','failed')"
                               " AND s.task_id IS NOT NULL AND s.key IN ('test_design','ui_ux','development')"):
            retried = self.db.one("SELECT ts FROM task_events WHERE task_id=? AND kind='retry' ORDER BY id DESC LIMIT 1",
                                  (r["task_id"],))
            if not retried or str(retried["ts"]) < str(r["updated_at"]):
                continue
            self._set_stage(r["sid"], "running", message=f"Resuming task #{r['task_id']} (retried after the cancel)")
            self.db.execute("UPDATE pipelines SET status='running', updated_at=? WHERE id=?", (now_iso(), r["id"]))
            self.audit.record(actor="pipeline", actor_type="system", action="pipeline.resumed_after_retry",
                              target=f"pipeline:{r['id']}", details={"task": r["task_id"]})

    def wake(self) -> None:
        self._wake.set()

    def advance_all(self) -> None:
        try:
            self._revive_retried()
        except Exception:  # noqa: BLE001 - never stop the loop
            traceback.print_exc()
        self._old_limits()
        self._documents_back()
        self._blamed_on_code()
        self._safer_again()
        for r in self.db.query("SELECT DISTINCT p.id FROM pipelines p WHERE p.status IN ('running','waiting')"
                               " OR (p.status='needs_attention' AND EXISTS (SELECT 1 FROM pipeline_stages s"
                               " JOIN tasks t ON s.task_id=t.id WHERE s.pipeline_id=p.id AND s.key IN ('test_design','ui_ux','development')"
                               " AND s.status IN ('failed','running') AND (t.status IN ('running','queued')"
                               " OR ((s.status='running' OR s.key='development') AND t.status='succeeded'))))"):
            try:
                with self._lock:
                    p = self.get(r["id"])
                    if p["status"] == "needs_attention":
                        resumed = False
                        for design in p["stages"]:
                            if (design["key"] in ("test_design", "ui_ux", "development") and design["task_id"]
                                    and design["key"] not in (p["context"].get("set_aside") or {})
                                    and design["status"] in ("failed", "running")):
                                status = self.orch.task(design["task_id"])["status"]
                                if status in ("running", "queued") or (status == "succeeded" and (design["status"] == "running" or design["key"] == "development")):
                                    self._set_stage(design["id"], "running", message="Resuming existing task")
                                    resumed = True
                        if resumed:
                            self._save_ctx(p["id"], p["context"], "running")
                    self.advance(r["id"])
            except Exception:
                traceback.print_exc()
        for r in self.db.query("SELECT p.id FROM pipelines p JOIN projects j ON p.project_id=j.id"
                               " WHERE p.status='needs_attention' AND j.automation_mode='autopilot'"):
            try:
                self._continue_automatically(r["id"])
            except Exception:  # noqa: BLE001 - never stop the loop
                traceback.print_exc()
        self.advance_change_requests()

    def _sync_stages(self, pid: int) -> None:
        """Add stages that the template gained after this pipeline started (V1.0 corrections), in template order.

        Finished stages keep their results; a new stage is pending, so a resumed pipeline runs it."""
        p = self.db.one("SELECT template, status FROM pipelines WHERE id=?", (pid,))
        if not p or p["status"] in ("completed", "cancelled") or p["template"] not in TEMPLATES:
            return
        order = [st["key"] for st in TEMPLATES[p["template"]]]
        count = self.db.one("SELECT COUNT(*) AS n FROM pipeline_stages WHERE pipeline_id=? AND key IN (" + ",".join("?" * len(order)) + ")", (pid, *order))  # nosec B608 - only ? marks
        if count["n"] == len(order):
            return
        with self.db.transaction() as tx:  # looked at again inside: another thread may have added them meanwhile
            have = {r["key"]: r["id"] for r in tx.query("SELECT id, key FROM pipeline_stages WHERE pipeline_id=?", (pid,))}
            missing = [st for st in TEMPLATES[p["template"]] if st["key"] not in have]
            if not missing:
                return
            for st in missing:
                cur = tx.execute("INSERT INTO pipeline_stages (pipeline_id, seq, key, type, title) VALUES (?,?,?,?,?)",
                                 (pid, 10_000, st["key"], st["type"], st["title"]))
                have[st["key"]] = int(cur.lastrowid)
            extra = [k for k in have if k not in order]
            for i, key in enumerate(order + extra):
                if key in have:
                    tx.execute("UPDATE pipeline_stages SET seq=? WHERE id=?", (i, have[key]))
        self.audit.record(actor="pipeline", actor_type="system", action="pipeline.stages_added",
                          target=f"pipeline:{pid}", details={"stages": [st["key"] for st in missing]})

    def advance(self, pid: int) -> str:
        self._sync_stages(pid)
        with self._lock:
            for _ in range(100):  # walk forward while stages complete synchronously
                p = self.get(pid)
                if p["status"] in ("completed", "cancelled", "needs_attention", "paused"):
                    return p["status"]
                stage = next(iter(self._open_stages(p)), None)
                if stage is None and any(s["status"] not in ("succeeded", "skipped") for s in p["stages"]):
                    self._save_ctx(pid, p["context"], "needs_attention")  # Full Auto: only what was set aside is left
                    return "needs_attention"
                if stage is None:
                    self._save_ctx(pid, p["context"], "completed")
                    final = self.completion(pid)
                    self.audit.record(actor="pipeline", actor_type="system", action="pipeline.completed",
                                      project_id=p["project_id"], target=f"pipeline:{pid}",
                                      details={"verdict": final["verdict"], "checks": final["counts"]})
                    self._complete_change_requests(p)
                    return "completed"
                defs = self._defs(p)
                d = defs[stage["key"]]
                if d.get("group"):
                    result = self._advance_group(p, d["group"])
                    if result is None:
                        continue
                    return result
                if stage["status"] in ("failed", "blocked"):
                    self._save_ctx(pid, p["context"], "needs_attention")
                    return "needs_attention"
                progressed = self._run_stage(p, stage, d)
                if not progressed:
                    p2 = self.get(pid)
                    st = next(s for s in p2["stages"] if s["id"] == stage["id"])
                    if p2["status"] in ("running", "waiting"):
                        new = "waiting" if st["status"] == "waiting" else (
                            "needs_attention" if st["status"] in ("failed", "blocked") else "running")
                        if new != p2["status"]:
                            self._save_ctx(pid, p2["context"], new)
                    return self.get(pid)["status"]
            return "running"

    def _run_stage(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        """Run one stage handler. An unexpected error fails the stage with a readable message instead of leaving it
        'running' forever (the pipeline then shows Needs attention and the stage can be retried)."""
        try:
            if stage["status"] == "pending" and (stage["type"] == "deploy" or stage["key"] == "development") \
                    and self._reopen_changed(p, stage):
                return True
            progressed = getattr(self, f"_run_{stage['type']}")(p, stage, d)
            if progressed and p["context"].get("repairs"):
                now = self.get(p["id"])
                s = next(x for x in now["stages"] if x["id"] == stage["id"])
                if repairs.stage_ended(now["context"], s["key"], s["status"], str(s["message"] or "")):
                    self._save_ctx(p["id"], now["context"])
            return progressed
        except (PipelineError, OrchestratorError):
            raise
        except Exception as e:  # noqa: BLE001 - any handler bug must surface on the stage, not hang the pipeline
            log.exception("Pipeline %s stage %s failed unexpectedly", p["id"], stage["key"])
            self._set_stage(stage["id"], "failed", message=f"Unexpected error in this stage ({type(e).__name__}: "
                                                           f"{str(e)[:300]}). Retry the stage; if it fails again, "
                                                           "send the service log to support.")
            self.audit.record(actor="pipeline", actor_type="system", action="pipeline.stage_error",
                              project_id=p["project_id"], target=f"pipeline:{p['id']}",
                              details={"stage": stage["key"], "error": type(e).__name__})
            return False

    def _advance_group(self, p: dict[str, Any], group: str) -> str | None:
        """Run the current stage of every track of a parallel group. None means: keep walking forward."""
        defs = self._defs(p)
        open_ = [s for s in self._open_stages(p) if defs[s["key"]].get("group") == group]
        heads: dict[str, dict[str, Any]] = {}
        for s in open_:
            heads.setdefault(defs[s["key"]].get("track", ""), s)
        # A failed QA track must not prevent a running UI track from being
        # collected and approved; advance only healthy heads.
        progressed = False
        for h in heads.values():
            if h["status"] in ("failed", "blocked"):
                continue
            if self._run_stage(self.get(p["id"]), h, defs[h["key"]]):
                progressed = True
        if progressed:
            return None
        p2 = self.get(p["id"])
        now = [s for s in p2["stages"] if s["id"] in {h["id"] for h in heads.values()}]
        if p2["status"] in ("running", "waiting"):
            if any(s["status"] in ("failed", "blocked") for s in now):
                new = ("running" if any(s["status"] in ("running", "pending") for s in now)
                       else "needs_attention")
            elif all(s["status"] == "waiting" for s in now):
                new = "waiting"
            else:
                new = "running"
            if new != p2["status"]:
                self._save_ctx(p["id"], p2["context"], new)
        return self.get(p["id"])["status"]

    # ------------------------------------------------------------------ stage types
    def _design_theme(self, p: dict[str, Any]) -> dict[str, Any]:
        theme = {k: v for k, v in (self.design_defaults or {}).items() if v not in (None, "", [])}
        theme.update({k: v for k, v in ((p["context"].get("options") or {}).get("design") or {}).items()
                      if v not in (None, "", [])})
        return theme

    def _design_brief(self, p: dict[str, Any]) -> str:
        theme = self._design_theme(p)
        return ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in theme.items()) or \
            "no organisation theme configured: use a clean, accessible enterprise style"

    def _open_notes(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        """fix v21: the findings later stages sent back that are still open. A stage that has passed since its note
        was written dealt with it. Found on the intranet PC (#64): after a tester rejected the sign-off, the restart
        set the code review back to pending, so its old findings (already fixed: it had passed) went to development
        again, and the task spent its steps on them instead of on the tester's defect."""
        ctx = p["context"]
        notes = ctx.get("fix_notes") or []
        history = ctx.get("history") or []
        now = {s["key"]: s["status"] for s in p.get("stages") or []}
        out = []
        for n in notes:
            key, at = n.get("stage"), n.get("at")
            later = [h for h in history if at and str(h.get("at") or "") > at] if at else history[-1:]
            passed = now.get(key) == "succeeded" or any(
                x.get("key") == key and x.get("status") == "succeeded" for h in later for x in h.get("stages") or [])
            if not passed:
                out.append(n)
        return out

    def _notes_only_owned(self, p: dict[str, Any], notes: list[dict[str, Any]]) -> bool:
        """fix v25: the findings name only files AAI writes itself, which the model may not change (#68)."""
        from ..harness.loop import _only_owned
        return _only_owned(self._workspace(p), "\n".join(f"- [{n.get('stage')}] {n.get('detail', '')}" for n in notes))

    def _wrote_code(self, task_id: int) -> bool:
        """Did the task change files other than its documents (save_artifact does not count)?"""
        events = self.orch.events(task_id)
        if any(e["kind"] == "restored_green" for e in events):
            return False  # fix v23: the task broke the build and AAI put the source back: nothing was changed
        for e in events:
            if e["kind"] == "observation" and e["data"].get("ok") and e["data"].get("tool") in ("write_file", "edit_file") \
                    and (e["data"].get("data") or {}).get("changed", True):  # not a write that changed nothing (v21)
                return True
        return False

    def _wrote_files(self, task_id: int) -> bool:
        """Did the task save anything (a re-save of identical content or code changes in development count)?"""
        for e in self.orch.events(task_id):
            if e["kind"] == "system_test":
                return True  # AAI ran the test itself: the same report twice is the same result, not a false claim
            if e["kind"] == "observation" and e["data"].get("ok") and \
                    e["data"].get("tool") in ("save_artifact", "write_file", "edit_file"):
                return True
        return False

    def _plan_problem(self, p: dict[str, Any]) -> str | None:
        """Development is done only when its plan covers the work and every item is done.

        Found in the Bus Trip acceptance test: the coding agent saved an empty plan, wrote a 49-line skeleton with
        one /ping test, and the stage passed because that test passed."""
        ws = self._workspace(p)
        pf = ws / ARTIFACTS["dev_plan"]
        try:
            plan = json.loads(pf.read_text(encoding="utf-8")) if pf.exists() else []
        except ValueError:
            return f"{ARTIFACTS['dev_plan']} is not valid JSON."
        from ..harness.development_progress import meta_item
        plan = [i for i in plan if not (isinstance(i, dict) and meta_item(i))] if isinstance(plan, list) else []
        epics: set[str] = set()
        sf = ws / ARTIFACTS["user_stories"]
        if sf.exists():
            try:
                epics = {str(s.get("epic")) for s in json.loads(sf.read_text(encoding="utf-8"))
                         if isinstance(s, dict) and s.get("epic")}
            except ValueError:
                pass
        need = 1 if self._generator(p) else max(len(epics), 1)  # what comes from the blueprint is planned by table, not by epic
        if len(plan) < need:
            return (f"The development plan {ARTIFACTS['dev_plan']} has {len(plan)} item(s); the user stories have"
                    f" {need} epics, so plan at least one item per epic (module or screen) and build them all.")
        open_items = [f"{i.get('id')} {i.get('title')}" for i in plan
                      if isinstance(i, dict) and i.get("status") not in ("done", "later")]
        if open_items:
            return (f"{len(open_items)} plan item(s) are not done: {'; '.join(open_items[:8])}. Build them (and mark"
                    " them done in the plan) before finishing.")
        return None

    def _artifact_finish_check(self, task_id: int) -> str | None:
        """Asked when a pipeline agent calls finish: is the stage's document saved and changed?"""
        # Also a stage that already failed: found on the intranet PC, the whole-app task #27 was retried on its own
        # (the stage stayed failed) and finished as "succeeded" with two plan items still blocked.
        row = self.db.one("SELECT pipeline_id, key, evidence FROM pipeline_stages WHERE task_id=? AND status IN"
                          " ('running', 'failed', 'blocked') AND type='agent'", (task_id,))
        if not row:
            return None
        p = self.get(row["pipeline_id"])
        d = self._defs(p).get(row["key"]) or {}
        if d.get("plan"):
            ev = row["evidence"]
            ev = json.loads(ev) if isinstance(ev, str) and ev else (ev or {})
            focus = ev.get("focus")
            if focus:
                item = next((i for i in self._plan_items(p) if str(i.get("id")) == focus["id"]), None)
                if item is None or item.get("status") != "done":
                    return (f"plan item {focus['id']} ({focus['title']}) is not marked done in"
                            f" {ARTIFACTS['dev_plan']}. Build it, run its tests, then mark it done.")
                return None
            if not self._plan_items(p):
                return self._plan_problem(p)
            problem = self._plan_problem(p)
            if problem:
                return problem
            notes = [n for n in self._open_notes(p) if n.get("stage") not in (d["key"], None)]
            if notes and not self._wrote_code(task_id) and not self._notes_only_owned(p, notes):
                return (f"you have not changed any code in this task, but the {notes[-1]['stage']} stage sent the"
                        " work back with findings to fix. Fix them in the code with write_file or edit_file.")
            return None
        if not d.get("artifact") or "{name}" in ARTIFACTS[d["artifact"]]:
            return None
        rel = ARTIFACTS[d["artifact"]]
        f = self._workspace(p) / rel
        if not f.exists():
            return f"{rel} has not been saved (save_artifact kind '{d['artifact']}')."
        ev = row["evidence"]
        ev = json.loads(ev) if isinstance(ev, str) and ev else (ev or {})
        before = ev.get("artifact_before")
        if before and hashlib.sha256(f.read_bytes()).hexdigest() == before and d["artifact"] != "dev_plan":
            return f"{rel} is unchanged since this stage started: you have not saved it (kind '{d['artifact']}')."
        for extra in d.get("extra_artifacts", []):  # the stage failed for it after the task had ended
            if not (self._workspace(p) / ARTIFACTS[extra]).exists():
                return f"{ARTIFACTS[extra]} has not been saved (save_artifact kind '{extra}')."
        thin = self._thin_breakdown(p) if d["artifact"] == "user_stories" else None
        if thin:
            return (f"the breakdown is too thin. {thin['message']} Add epics, features and stories for everything the"
                    " requirements ask for, keep the stories you already wrote, and save the complete array again"
                    " (kind 'user_stories').")
        return None

    def _thin_breakdown(self, p: dict[str, Any]) -> dict[str, Any] | None:
        """What the saved stories leave out of the requirements (pipeline #2: two stories for a whole system)."""
        ws = self._workspace(p)
        try:
            stories = json.loads((ws / ARTIFACTS["user_stories"]).read_text(encoding="utf-8"))
            if validate("user_stories", json.dumps(stories)):
                return None
            return breakdown.check(p["request"], (ws / ARTIFACTS["requirements"]).read_text(encoding="utf-8"), stories)
        except (OSError, ValueError):
            return None

    def _plan_items(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        pf = self._workspace(p) / ARTIFACTS["dev_plan"]
        try:
            plan = json.loads(pf.read_text(encoding="utf-8")) if pf.exists() else []
        except ValueError:
            return []
        from ..harness.development_progress import meta_item
        # Entries about the task itself ("task-27 Build the application") are not work items (#27, intranet PC).
        return [i for i in plan if isinstance(i, dict) and not meta_item(i)] if isinstance(plan, list) else []

    def _next_focus(self, p: dict[str, Any]) -> dict[str, Any] | None:
        """The plan item the next development task works on (doing first, then todo), or None.

        Items wait for the items they depend on; an item that depends on a blocked item is skipped (it cannot be
        built on a failed foundation) while unrelated items continue."""
        items = self._plan_items(p)
        status = {str(i.get("id")): i.get("status") for i in items}

        def blocked(i: dict[str, Any], seen: frozenset[str] = frozenset()) -> bool:
            for dep in [str(x) for x in i.get("depends_on") or []]:
                if status.get(dep) == "blocked" or dep in seen:
                    return True
                d = next((x for x in items if str(x.get("id")) == dep), None)
                if d is not None and blocked(d, seen | {str(i.get("id"))}):
                    return True
            return False

        def ready(i: dict[str, Any]) -> bool:
            return all(status.get(str(dep)) in ("done", None) for dep in i.get("depends_on") or [])

        from ..harness.development_progress import meta_item
        for st in ("doing", "todo"):
            for i in items:
                if i.get("status") == st and not blocked(i) and ready(i) and not meta_item(i):
                    return {"id": str(i.get("id")), "title": str(i.get("title", ""))}
        return None

    def _blocked_items(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        return [i for i in self._plan_items(p) if i.get("status") == "blocked"]

    def _cover_epics(self, p: dict[str, Any]) -> list[str]:
        """Add plan items for the epics no item covers, once every item is done and the plan is still smaller than
        the epics (found on the intranet PC: 3 trip items done, the stage then queued whole-app tasks #45, #46 that
        could only "make the tests pass" while the plan check kept failing on the missing epics). Each uncovered
        epic gets a create and a list item with its stories, which the next tasks build (scaffolded for Spring Boot).
        Returns the new item ids."""
        items = self._plan_items(p)
        if not items or any(i.get("status") != "done" for i in items):
            return []
        try:
            stories = json.loads((self._workspace(p) / ARTIFACTS["user_stories"]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        epics: dict[str, list[str]] = {}
        for s in stories if isinstance(stories, list) else []:
            if isinstance(s, dict) and str(s.get("epic") or "").strip():
                epics.setdefault(str(s["epic"]).strip(), []).append(str(s.get("id") or ""))
        if len(items) >= len(epics):
            return []
        from ..harness.java_scaffold import NOISE, shape
        covered = {str(x) for i in items for x in i.get("stories") or []}
        entities = {shape(str(i.get("id")))["entity"].lower() for i in items}
        stop = {"and", "the", "of", "for", "to", "a", "an", "in", "on", "with"}
        new, ids = [], {str(i.get("id")) for i in items}
        for epic, sids in epics.items():
            if covered & set(sids):
                continue
            words = [w for w in re.split(r"[^a-z0-9]+", epic.lower()) if w and w not in stop and w not in NOISE][:3]
            slug = "-".join(words) or f"epic-{len(new) + 1}"
            if shape(slug + "-list")["entity"].lower() in entities:
                continue  # e.g. "Trip Management" when trip items exist
            for kind, dep in (("create", []), ("list", [f"{slug}-create"])):
                iid = f"{slug}-{kind}"
                if iid in ids:
                    continue
                new.append({"id": iid, "title": f"{epic}: {kind}", "status": "todo", "stories": [x for x in sids if x],
                            "depends_on": dep, "added_by": "AAI: an epic without a plan item"})
                ids.add(iid)
            entities.add(shape(slug + "-list")["entity"].lower())
        if new:
            (self._workspace(p) / ARTIFACTS["dev_plan"]).write_text(
                json.dumps(items + new, indent=2, ensure_ascii=False), encoding="utf-8")
            self.audit.record(actor="pipeline", actor_type="system", action="pipeline.plan_extended",
                              project_id=p["project_id"], target=f"pipeline:{p['id']}",
                              details={"items": [i["id"] for i in new]})
        return [i["id"] for i in new]

    def _set_item(self, p: dict[str, Any], iid: str, **fields: Any) -> None:
        """The platform changes a plan item (reopen a false claim, mark a blocker); recorded in the item."""
        pf = self._workspace(p) / ARTIFACTS["dev_plan"]
        items = self._plan_items(p)
        for i in items:
            if str(i.get("id")) == iid:
                i.update(fields)
        pf.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")

    def _attempts(self, task_ids: list[int]) -> list[dict[str, Any]]:
        out = []
        for tid in task_ids[-4:]:
            try:
                out.append(recovery_mod.attempt_history(self.orch.events(tid), self.orch.task(tid)))
            except Exception:  # noqa: BLE001 - a missing task only shortens the history
                continue
        return out

    @staticmethod
    def _prereq_blocked(task: dict[str, Any]) -> bool:
        """The task stopped because the PC lacks build tools (prereq_gate), not because of its code."""
        return task.get("status") in ("blocked", "failed") and prereq_gate.is_environment_failure(task.get("error"))

    def _real_attempts(self, task_ids: list[int]) -> list[int]:
        """Tasks that really tried the work: one stopped by missing build tools is not a failed attempt, so it never
        sends an item to the recovery agent (found on the intranet PC: two preflight stops did exactly that)."""
        out = []
        for tid in task_ids:
            try:
                t = self.orch.task(tid)
                if self._prereq_blocked(t) or t["status"] == "cancelled":  # cancelled by a person: not a try
                    continue
            except Exception:  # noqa: BLE001 - a missing task still counts as an attempt, as before
                pass
            out.append(tid)
        return out

    def _retry_after_environment(self, p: dict[str, Any], stage: dict[str, Any]) -> bool:
        """Reopen plan items that were blocked, or sent to the recovery agent, only because of missing build tools.
        True when the stage should be queued afresh instead of re-running its last task."""
        tracks = (p["context"].get("items") or {})
        try:
            last = self.orch.task(stage["task_id"])
        except Exception:  # noqa: BLE001
            return False
        reopened = []
        for i in self._plan_items(p):
            iid = str(i.get("id"))
            tasks = (tracks.get(iid) or {}).get("tasks") or []
            if not tasks or self._real_attempts(tasks):
                continue
            if i.get("status") == "blocked" or stage["task_id"] in tasks:
                self._set_item(p, iid, status="todo", blocker=None,
                               reopened="Earlier attempts failed only on missing build tools")
                reopened.append(iid)
        env_last = last["agent_id"] == RECOVERY_AGENT and (self._prereq_blocked(last) or last["status"] == "cancelled")
        return bool(reopened) or env_last

    def _block_on_prerequisites(self, p: dict[str, Any], stage: dict[str, Any], missing: list[str],
                                message: str, task_id: int | None = None) -> None:
        """Stop the stage as blocked on prerequisites: no recovery agent, no fix cycle, no used attempt. Retry (after
        RUNTIME_MANAGER.cmd install-bundle, or with the bundle unpacked next to AAI) continues where it stopped."""
        ev = {**(stage.get("evidence") or {}), "blocked_on": "prerequisites", "missing": missing}
        if task_id is not None:
            ev["task_id"] = task_id
        self._set_stage(stage["id"], "blocked", message=message, evidence=ev)
        self.audit.record(actor="pipeline", actor_type="system", action="pipeline.prerequisites_blocked",
                          project_id=p["project_id"], target=f"pipeline:{p['id']}",
                          details={"stage": stage["key"], "missing": missing, "task": task_id})
        self._save_ctx(p["id"], p["context"], "needs_attention")

    def _tools(self, p: dict[str, Any], verify: list[list[str]]) -> dict[str, Any]:
        from ..harness.policy import Policy
        return prereq_gate.check(verify, Policy(self._workspace(p), set()).command_env(), workspace=self._workspace(p))

    def _queue_agent(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any], *,
                     focus: dict[str, Any] | None = None, rounds: int = 1, stalls: int = 0) -> int | None:
        maker = self._generator(p) if d.get("plan") else None
        if maker:
            own = ", ".join([*generators.BACKENDS[maker[0]].OWN, *generators.FRONT_OWN])
            d = {**d, "instructions": generation.INSTRUCTIONS.replace("{own}", own)}
        text = self._fmt(p, d)
        agent = d["agent"]
        ctx = p["context"]
        if d.get("plan"):
            if focus:
                track = ctx.setdefault("items", {}).setdefault(focus["id"], {"tasks": []})
                item = next((i for i in self._plan_items(p) if str(i.get("id")) == focus["id"]), focus)
                text += (f"\n\nTHIS TASK: build only plan item {focus['id']} ({focus['title']}). The plan is in"
                         f" docs/aai/dev_plan.json and other items are handled by later tasks. Read the existing code"
                         f" first, add or change the files this item needs, write its tests, run them, then mark"
                         f" {focus['id']} done: save_artifact kind 'dev_plan', mode 'append', content"
                         f" [{{\"id\": \"{focus['id']}\", \"status\": \"done\", \"files\": [...], \"tests\": [...],"
                         f" \"stories\": [...]}}] (this updates that item), and call finish.")
                if maker and item.get("note"):
                    text += f"\n\nWHAT IS OPEN IN THIS ITEM: {item['note']}"
                ws = self._workspace(p)
                planned = [str(f) for f in item.get("files") or [] if isinstance(f, str)]
                new_files = [f for f in planned if not (ws / f).exists()]
                text += ("\n\nHOW TO WRITE CODE: create every new file with write_file and its complete content (one"
                         " file per step). Use edit_file only to change a few lines of a file you have just read,"
                         " with old_text copied exactly from it.")
                if new_files:
                    text += " Files of this item that do not exist yet (create them with write_file): " + ", ".join(
                        new_files[:12]) + "."
                text += "\n\n" + recovery_mod.context_pack(ws, item, history=track.get("notes"))
                if len(self._real_attempts(track["tasks"])) >= 2:
                    # Two tasks did not finish this item: a different agent with a different strategy, and the
                    # facts of the failed attempts. Not a higher retry count.
                    agent = RECOVERY_AGENT
                    text += "\n\n" + recovery_mod.recovery_brief(
                        self._attempts(self._real_attempts(track["tasks"])),
                        f"plan item {focus['id']} ({focus['title']}) is still not done")
            elif self._plan_items(p):
                notes = [n for n in self._open_notes(p) if n.get("stage") not in (d["key"], None)]
                if notes:
                    text += (f"\n\nTHIS TASK: every plan item is marked done, but the {notes[-1]['stage']} stage"
                             " sent the work back. Fix its findings (listed above) in the code, one finding per"
                             " step, add or update tests for them, make the whole test suite pass, then call finish."
                             " Do not change the plan instead of the code.")
                    text += "\n\nCODE THAT EXISTS (file: symbols and routes):\n" + recovery_mod.repo_index(self._workspace(p))
                    if ctx.get("stuck_cycles", 0) >= 1:
                        agent = RECOVERY_AGENT
                        text += "\n\n" + recovery_mod.recovery_brief(
                            self._attempts(ctx.get("fix_tasks") or []),
                            f"the {notes[-1]['stage']} stage failed again with the same findings",
                            notes[-1]["detail"][:1500])
                elif all(i.get("status") == "done" for i in self._plan_items(p)):
                    text += ("\n\nTHIS TASK: every plan item is marked done. Make the whole test suite pass, fix"
                             " what fails, then call finish.")
                else:
                    # Not "every item is done" when some are blocked (found on the intranet PC, #27).
                    left = [f"{i.get('id')} ({i.get('status')})" for i in self._plan_items(p) if i.get("status") not in ("done", "later")]
                    text += ("\n\nTHIS TASK: these plan items are not done: " + ", ".join(left[:12]) + ". Build them,"
                             " mark each one done in docs/aai/dev_plan.json, make the whole test suite pass, then call"
                             " finish.")
        verify = self._verify(p, d)
        if d.get("plan") and focus and any("pytest" in a for argv in verify for a in argv):
            # One item per task: verify the item's tests plus the done items' tests (see expand_plan_tests). The
            # whole suite is required once every item is done, and the verification stage runs it again.
            verify = [argv + [f"{{plan_tests:{focus['id']}}}"] if any("pytest" in a for a in argv) else argv
                      for argv in verify]
            text += (f"\n\nHOW THIS TASK IS CHECKED: AAI runs the tests listed in item {focus['id']}'s 'tests' plus"
                     " the tests of the items already done. Tests of items not rebuilt yet may still fail: leave"
                     " them to their own tasks. The whole suite must pass when every item is done.")
        if agent in BUILD_AGENTS:
            # Missing build tools are the PC's environment, not the code: check before any agent is queued, and
            # never hand that to the recovery agent (it cannot install tools; see prereq_gate).
            gate = self._tools(p, verify)
            if gate["missing"]:
                self._block_on_prerequisites(p, stage, gate["missing"],
                                             prereq_gate.guidance(gate["missing"], gate["auto_install"]))
                return None
        title = f"[Pipeline #{p['id']}] {d['title']}" + (f" — {focus['id']} {focus['title']}"[:120] if focus else "")
        if agent != d["agent"]:
            title = title.replace(f"[Pipeline #{p['id']}]", f"[Pipeline #{p['id']}] RECOVERY:")
        # V1.0.25: an identical task that is still active (same title, instructions and checks) is reused, so a
        # repeated advance never queues the same work twice.
        same = next((t for t in self.db.query(
            "SELECT id, instructions, verify_commands FROM tasks WHERE project_id=? AND created_by=? AND title=?"
            " AND agent_id=? AND status IN ('queued','running','paused','pause_requested') ORDER BY id DESC",
            (p["project_id"], f"pipeline:{p['id']}", title, agent))
            if t["instructions"] == text and loads(t["verify_commands"], []) == verify), None)
        tid = same["id"] if same else self.orch.create_task(
            project_id=p["project_id"], title=title, agent_id=agent, instructions=text, verify_commands=verify,
            created_by=f"pipeline:{p['id']}", requires_approval=False, max_attempts=2,
            prefer_model=(ctx.get("prefer_model") or {}).get(d["key"]))
        before = None
        if d.get("artifact") and "{name}" not in ARTIFACTS[d["artifact"]]:
            af = self._workspace(p) / ARTIFACTS[d["artifact"]]
            before = hashlib.sha256(af.read_bytes()).hexdigest() if af.exists() else None
        evidence: dict[str, Any] = {"artifact_before": before}
        if d.get("plan"):
            evidence.update({"rounds": rounds, "stalls": stalls, "focus": focus, "agent": agent})
            if focus:
                ctx["items"][focus["id"]]["tasks"].append(tid)
            else:
                ctx.setdefault("fix_tasks", []).append(tid)
            if agent == RECOVERY_AGENT:
                ctx["recoveries"] = ctx.get("recoveries", 0) + 1
                self.audit.record(actor="pipeline", actor_type="system", action="pipeline.recovery",
                                  project_id=p["project_id"], target=f"task:{tid}",
                                  details={"item": focus["id"] if focus else None})
        self._set_stage(stage["id"], "running", task_id=tid, attempts=stage["attempts"] + 1,
                        message=f"Task #{tid} queued for {d['agent']}" + (f" ({focus['id']} {focus['title']})"
                                                                         if focus else ""), evidence=evidence)
        self._save_ctx(p["id"], p["context"], "running")
        return tid

    def use_loaded(self, pid: int, loaded: dict[str, Any]) -> None:
        """Documents a person loaded (requirements_package.py): their stages take them instead of asking an agent."""
        ctx = self.get(pid)["context"]
        ctx["loaded"] = loaded
        self._save_ctx(pid, ctx)

    def _take_loaded(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        mark = (p["context"].get("loaded") or {}).get(d.get("artifact") or "")
        f = self._workspace(p) / ARTIFACTS[d["artifact"]] if mark else None
        if f is None or not f.is_file():
            return False
        if d["artifact"] == "ui_ux_design" and screen_batches.uncovered(self._workspace(p)):
            return False  # the approved screens stay; the agent makes those that are missing
        content = f.read_text(encoding="utf-8")
        bad = validate(d["artifact"], content) or template_text.problems(d["artifact"], content)
        if not bad and d["artifact"] == "test_cases":  # the stories may have been written again since
            bad = cross_check(json.loads(content), json.loads(
                (self._workspace(p) / ARTIFACTS["user_stories"]).read_text(encoding="utf-8")))
        if bad:
            return False
        changed = hashlib.sha256(f.read_bytes()).hexdigest() != mark["sha"]
        self._set_stage(stage["id"], "succeeded", message=(f"Design draft #{mark['draft']}, approved by {mark['by']}." if mark.get("draft") else
                                                           f"Loaded by {mark['by']} from {mark['name']}. No agent wrote it.")
                        + (" The file was changed after it was loaded." if changed else ""),
                        evidence={"artifact": ARTIFACTS[d["artifact"]], "loaded": mark,
                                  "artifact_sha256": hashlib.sha256(content.encode()).hexdigest()})
        return True

    def _tell_master(self, stage: dict[str, Any], task: dict[str, Any]) -> None:
        """Say on the step of the design that a person has to look at the first screen, as long as the task waits for that (harness/design_master.py)."""
        ev = stage.get("evidence") or {}
        waits = task["status"] == "paused" and str(task.get("error") or "").startswith(design_master.WAITS)
        if waits != bool(ev.get("master_screen")):
            screen = str(task.get("error") or "").partition(": ")[2]
            self._set_stage(stage["id"], "running", evidence={**ev, "master_screen": screen if waits else None},
                            message=f"The first screen ({screen}) is ready. Look at it and approve it: AAI then makes all the others like it." if waits
                            else f"Task #{task['id']}: the first screen was decided, the work goes on.")

    def _run_agent(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        if stage["status"] == "pending" and self._take_loaded(p, stage, d):
            return True
        if stage["status"] == "pending" and stage["key"] in ("user_manual", "support_handover") \
                and self._write_document(p, stage):
            return True
        if stage["status"] == "pending" and d.get("prepare") == "design":
            folder = self._workspace(p) / "docs/aai/design_inputs"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "THEME.json").write_text(json.dumps(self._design_theme(p), indent=2, ensure_ascii=False),
                                               encoding="utf-8")
        maker = self._generator(p) if d.get("plan") else None
        if stage["status"] == "pending" and maker:
            done = self._generate(p, stage, *maker)
            if done is not None:
                return done
        elif stage["status"] == "pending" and d.get("plan"):
            tech = p["context"].get("technology") or {}
            if blueprints.technology(p["context"]):  # the step that makes the blueprint was skipped or set aside
                self._without_generator(p, _default_verify(str(tech.get("id"))), "There is no approved blueprint.")
            if starters.fits(tech):
                starters.install(self._workspace(p), tech["id"])
            kits.install(self._workspace(p), tech.get("id") or "")
            if tech.get("id") == "java" and "gradle" not in json.dumps(tech.get("verify") or []).lower():
                # A Spring Boot project starts from AAI's pom.xml (parent, offline version, Java 17), never from one
                # the model writes: found on the intranet PC (#39), a parentless pom.xml stopped every build.
                from ..harness import maven_pom
                maven_pom.scaffold(self._workspace(p), str(p.get("title") or "application"))
            # Revalidate before reuse: on a restart or resume, "done" items whose files AAI cannot verify are
            # reopened, so verified work is kept and unverified claims are built again.
            from ..quality.evidence import check_claims
            from ..harness.development_progress import meta_item
            items = self._plan_items(p)
            if any(meta_item(i) for i in items):
                # Entries about the task itself ("task-27 Build the application"), not modules: dropped.
                (self._workspace(p) / ARTIFACTS["dev_plan"]).write_text(json.dumps(
                    [i for i in items if not meta_item(i)], indent=2, ensure_ascii=False), encoding="utf-8")
            findings, _ = check_claims(self._workspace(p), self._plan_items(p))
            for iid in sorted({str(f.get("item_id")) for f in findings}):
                self._set_item(p, iid, status="todo", reopened="Revalidated at restart: " + "; ".join(
                    f["message"] for f in findings if str(f.get("item_id")) == iid)[:300])
        if stage["status"] == "pending":
            if d.get("plan") and not maker:
                self._cover_epics(p)
            focus = self._next_focus(p) if d.get("plan") else None
            self._queue_agent(p, stage, d, focus=focus, rounds=1, stalls=0)
            return False
        task = self.orch.task(stage["task_id"])
        if stage["key"] in ("user_manual", "support_handover") and self._taken_from_agent(stage, task, self._workspace(p)) and self._write_document(p, stage):
            return True
        if task["status"] in ("queued", "running", "paused", "pause_requested", "waiting_approval", "cancel_requested"):
            self._tell_master(stage, task)
            return False
        if self._prereq_blocked(task):
            err = str(task.get("error") or "")
            self._block_on_prerequisites(p, stage, [], (err if prereq_gate.is_prereq_error(err) else prereq_gate.guidance(
                [f"build tools (task #{task['id']} ended on: {err[:200]})"]))[:1800], task_id=task["id"])
            return False
        if d.get("plan") and p["context"].get("repairs"):
            repairs.patched(p["context"], recovery_mod.attempt_history(self.orch.events(task["id"]), task),
                            repairs.change_of(self.orch.services.get("checkpoints"), task["id"]))
            self._save_ctx(p["id"], p["context"])
        if d.get("plan") and task["status"] in ("succeeded", "failed"):
            # Work through the plan one item per task: found in the Bus Trip acceptance test, a CPU-hosted 20B
            # model refused ("I can't complete this task") when handed the whole application in one task.
            ev = stage.get("evidence") or {}
            focus0 = ev.get("focus")
            done_item = next((i for i in self._plan_items(p) if focus0 and str(i.get("id")) == focus0["id"]), None)
            if done_item is not None and done_item.get("status") == "done" and task["status"] == "succeeded":
                # Its own tests passed; the claim is still checked (files exist, real code, no stub handlers).
                from ..quality.evidence import check_claims
                bad, _ = check_claims(self._workspace(p), [done_item])
                if bad:
                    self._set_item(p, focus0["id"], status="todo", reopened="Its tests passed, but AAI could not"
                                   " accept the claim: " + "; ".join(f["message"] for f in bad)[:400])
                    p["context"]["false_claims"] = p["context"].get("false_claims", 0) + 1
                    self._save_ctx(p["id"], p["context"])
            open_items = [i for i in self._plan_items(p) if i.get("status") not in ("done", "later")]
            finished = task["status"] == "succeeded" and not open_items and self._plan_problem(p) is None
            focus = ev.get("focus")
            moved_on = False
            if focus and not finished:
                item = next((i for i in self._plan_items(p) if str(i.get("id")) == focus["id"]), None)
                track = p["context"].setdefault("items", {}).setdefault(focus["id"], {"tasks": []})
                if item is not None and item.get("status") == "done" and task["status"] != "succeeded":
                    # Found in the Bus Trip rebuild: the agent marked its item done, then its task failed with the
                    # tests not passing. A done claim counts only from a task whose verification passed.
                    self._set_item(p, focus["id"], status="todo",
                                   reopened=f"Marked done by task #{task['id']}, but that task {task['status']}"
                                            f" (its verification did not pass): {(task.get('error') or '')[:200]}")
                    item = next((i for i in self._plan_items(p) if str(i.get("id")) == focus["id"]), None)
                if item is not None and item.get("status") != "done" and not self._prereq_blocked(task):
                    a = recovery_mod.attempt_history(self.orch.events(task["id"]), task)
                    track.setdefault("notes", []).append(
                        f"task #{task['id']} ({a['agent']}) ended {task['status']} without finishing it; files changed:"
                        f" {', '.join(a['files_changed'][:6]) or 'none'}; errors: {'; '.join(a['error_samples'][:2])}"[:400])
                    if ev.get("agent") == RECOVERY_AGENT:
                        # The recovery agent could not finish it either: name the blocker, keep its state, and go on
                        # with the items that do not depend on it.
                        self._set_item(p, focus["id"], status="blocked",
                                       blocker=f"Not finished after {len(track['tasks'])} tasks including a recovery"
                                               f" task (#{task['id']}): {a['summary'][:300]}")
                        moved_on = True
                self._save_ctx(p["id"], p["context"])
            if not finished and not maker and self._next_focus(p) is None and self._cover_epics(p):
                moved_on = True  # new items to build, not a stall
            if not finished and self._next_focus(p) is None and self._blocked_items(p):
                blocked = self._blocked_items(p)
                self._set_stage(stage["id"], "failed", evidence={**ev, "task_id": task["id"]},
                                message="Development is blocked; the state is kept and the other items are done."
                                        " Blockers: " + "; ".join(f"{i.get('id')} {i.get('title')}: {i.get('blocker', '')}"
                                                                   for i in blocked)[:1500])
                return False
            if not finished:
                rounds, stalls = int(ev.get("rounds", 1)), int(ev.get("stalls", 0))
                # Only code counts: found in the Bus Trip acceptance test, a fix-cycle task rewrote the plan as
                # "all done" without touching code, and that counted as progress.
                stalls = 0 if moved_on or self._wrote_code(task["id"]) else stalls + 1
                limit = 3 * max(len(self._plan_items(p)), 1) + 3
                if rounds < limit and stalls < 3:
                    self._queue_agent(p, stage, d, focus=self._next_focus(p), rounds=rounds + 1, stalls=stalls)
                    return False
        result = task.get("result") or {}
        evidence = {"task_id": task["id"], "task_status": task["status"], "summary": result.get("summary"),
                    "verification": result.get("verification")}
        if task["status"] != "succeeded":
            detail = f"Task #{task['id']} {task['status']}: {task.get('error') or result.get('summary') or ''}"
            if d.get("on_fail"):
                self._fail_or_fix(p, stage, d, detail)
            else:
                self._set_stage(stage["id"], "failed", message=detail, evidence=evidence)
            return False
        if d.get("plan"):
            problem = self._plan_problem(p)
            if problem:
                self._set_stage(stage["id"], "failed", evidence=evidence,
                                message=f"Development is not complete although its tests pass: {problem} Retry the stage.")
                return False
        if d.get("artifact"):
            f = self._workspace(p) / ARTIFACTS[d["artifact"]]
            if not f.exists():
                self._set_stage(stage["id"], "failed", evidence=evidence,
                                message=f"The agent finished without saving {ARTIFACTS[d['artifact']]}. Retry the stage.")
                return False
            content = f.read_text(encoding="utf-8")
            before = (stage.get("evidence") or {}).get("artifact_before")
            # Hash the bytes, as when the stage started: read_text() turns CRLF into LF on Windows, so hashing the
            # text made every untouched document look changed there and the rerun passed on a false claim.
            if before and hashlib.sha256(f.read_bytes()).hexdigest() == before and not self._wrote_files(task["id"]):
                # The agent's finish is a claim; a rerun that left the document untouched did not do the work.
                self._set_stage(stage["id"], "failed", evidence=evidence,
                                message=f"The agent finished without changing {ARTIFACTS[d['artifact']]} (it claimed:"
                                        f" {str(result.get('summary') or '')[:300]}). Retry the stage.")
                return False
            problems = validate(d["artifact"], content) or template_text.problems(d["artifact"], content)
            if d["artifact"] == "ui_ux_design":
                from .artifacts import design_problems
                problems = design_problems(self._workspace(p) / "docs/aai")
            if not problems and d["artifact"] == "test_cases":
                sf = self._workspace(p) / ARTIFACTS["user_stories"]
                if sf.exists():
                    problems = cross_check(json.loads(content), json.loads(sf.read_text(encoding="utf-8")))
            if not problems and d["artifact"] == "user_stories":
                problems = [f"story {s['id']}: {x}" for s in json.loads(content) for x in criteria.detail_problems(s)]
            if problems:
                self._set_stage(stage["id"], "failed", evidence=evidence, message="Invalid artifact: " + "; ".join(problems[:5]))
                return False
            thin = self._thin_breakdown(p) if d["artifact"] == "user_stories" else None
            if thin:
                evidence["thin_breakdown"] = thin
                if self._autopilot(p) and len(p["context"].get("recovery", {}).get(stage["key"], [])) \
                        < self.AUTOPILOT_RETRIES:  # nobody will look at the approval row: try again first
                    self._set_stage(stage["id"], "failed", evidence=evidence,
                                    message=f"The breakdown is too thin. {thin['message']}")
                    return False
            evidence["artifact"] = ARTIFACTS[d["artifact"]]
            evidence["artifact_sha256"] = hashlib.sha256(content.encode()).hexdigest()
            for extra in d.get("extra_artifacts", []):
                ef = self._workspace(p) / ARTIFACTS[extra]
                if not ef.exists():
                    self._set_stage(stage["id"], "failed", evidence=evidence,
                                    message=f"The agent finished without saving {ARTIFACTS[extra]}. Retry the stage.")
                    return False
                extra_content = ef.read_text(encoding="utf-8")
                problems = validate(extra, extra_content)
                if not problems and extra == "user_manual_ar":
                    from .manual import section_ids
                    en, ar = section_ids(content), section_ids(extra_content)
                    if set(en) != set(ar):
                        problems = [f"The Arabic manual's sections must match the English ones (same {{#id}}):"
                                    f" missing {sorted(set(en) - set(ar))[:5]}, extra {sorted(set(ar) - set(en))[:5]}"]
                if problems:
                    self._set_stage(stage["id"], "failed", evidence=evidence,
                                    message=f"Invalid {ARTIFACTS[extra]}: " + "; ".join(problems[:5]))
                    return False
                evidence.setdefault("artifacts", {})[ARTIFACTS[extra]] = hashlib.sha256(
                    extra_content.encode()).hexdigest()
            if d.get("verdict"):
                verdict = next((ln.split(":", 1)[1].strip().upper() for ln in content.splitlines()
                                if ln.strip().upper().startswith("VERDICT:")), "")
                evidence["verdict"] = verdict or "MISSING"
                if verdict != "PASS":
                    self._set_stage(stage["id"], "running", evidence=evidence)
                    self._fail_or_fix(p, stage, d, f"{d['title']}: verdict {verdict or 'missing'}. See "
                                                   f"{ARTIFACTS[d['artifact']]}:\n{content[:1500]}")
                    return False
        msg = result.get("summary") or "done"
        if evidence.get("thin_breakdown"):
            msg = f"CHECK THIS: {evidence['thin_breakdown']['message']} {msg}"
        if d.get("plan"):
            worked = self._record_defects(p, task["id"])
            if worked:
                evidence["defects"] = worked
                msg = f"{msg} Testers' defects: " + "; ".join(
                    f"{x['n']} {'code changed' if x['status'] == 'code_changed' else 'NOT FIXED (no code changed)'}"
                    for x in worked) + "."
        self._set_stage(stage["id"], "succeeded", evidence=evidence, message=msg)
        return True

    def _record_defects(self, p: dict[str, Any], task_id: int) -> list[dict[str, Any]]:
        """fix v20: what the development stage did about each defect a tester reported. Found on the intranet PC: a
        rejected manual-testing sign-off restarted development, the whole-app task ended without reading the
        tester's note, and the same application came back for sign-off. Shown again at the next sign-off."""
        ctx = p["context"]
        defects = ctx.setdefault("defects", [])
        last = [n for n in ctx.get("fix_notes") or [] if n.get("stage") == "manual_testing"][-1:]
        if last and not defects:
            # a sign-off rejected before this version: its note is only in fix_notes
            defects.append({"n": 1, "by": "", "note": str(last[0].get("detail")), "at": now_iso(), "status": "open"})
        open_ = [x for x in defects if x.get("status") == "open"]
        if not open_:
            return []
        changed = self._wrote_code(task_id)
        for x in open_:
            x.update(status="code_changed" if changed else "not_fixed", task_id=task_id)
        self._save_ctx(p["id"], ctx)
        return open_

    def _run_evidence(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        """AAI verifies the application itself (aai/quality/evidence.py); no language model is involved."""
        from ..quality import evidence as ev_mod

        ctx = p["context"]
        tech = ctx.get("technology") or {}
        ws = self._workspace(p)
        if blueprints.technology(ctx) and self._packages_absent(p, stage, tech.get("verify") or []):
            return False
        self._set_stage(stage["id"], "running", message="Starting the application and checking it")
        if LANGUAGE.get(tech.get("id") or "") == "java" and not blueprints.technology(ctx):
            from ..harness import java_app
            if java_app.applies(ws):
                # Sign-in, roles, test accounts, access rules, pages and run.json of a scaffolded Spring Boot app
                # come from AAI's templates (fix v14), written from the plan, the stories and the mock-ups.
                try:
                    made = java_app.foundation(ws)
                    self.audit.record(actor="pipeline", actor_type="system", action="pipeline.java_foundation",
                                      project_id=p["project_id"], target=f"pipeline:{p['id']}",
                                      details={"roles": made["roles"], "endpoints": made["endpoints"],
                                               "screens": len(made["screens"])})
                except Exception as e:  # noqa: BLE001 - the gate reports what is missing
                    logging.getLogger(__name__).warning("Java foundation not written: %s", e)
        try:
            gate = self.evidence_gate or ev_mod.run_gate
            res = gate(ws, language=LANGUAGE.get(tech.get("id") or "", "python"),
                                  previous=ctx.get("last_evidence"), browser=self.browser_checks,
                                  commands=tech.get("verify") or None)
        except Exception as e:  # noqa: BLE001 - a crash of the gate is a failure, never a pass
            self._set_stage(stage["id"], "failed", message=f"The verification could not run: {e}")
            return False
        claims = [f for f in res["findings"] if f["check"] == "claim"]
        ctx["false_claims"] = ctx.get("false_claims", 0) + len({f.get("item_id") for f in claims})
        for iid in sorted({str(f.get("item_id")) for f in claims}):
            # A "done" that AAI cannot verify is reopened, so development builds it for real.
            self._set_item(p, iid, status="todo", reopened="AAI could not verify the claimed files: "
                           + "; ".join(f["message"] for f in claims if str(f.get("item_id")) == iid)[:300])
        ctx["last_evidence"] = {"findings": [{"key": f["key"]} for f in res["findings"]], "verdict": res["verdict"],
                                "coverage": res["coverage"]}
        evidence = {"verdict": res["verdict"], "coverage": res["coverage"], "report": ev_mod.REPORT_MD,
                    "findings": len(res["findings"]),
                    "blocking": sum(1 for f in res["findings"] if f["severity"] == "blocker"),
                    "by_check": {k: sum(1 for f in res["findings"] if f["check"] == k)
                                 for k in sorted({f["check"] for f in res["findings"]})},
                    "comparison": {k: len(v) for k, v in res["comparison"].items()},
                    "browser": (res.get("browser") or {}).get("engine"), "seconds": res["seconds"]}
        self._save_ctx(p["id"], ctx)
        if res["verdict"] != "PASS" and res.get("missing_packages"):  # the code is not the reason, so no agent gets it
            said = next((r["detail"] for r in res["results"] if r["result"] == "blocked"), "")
            self._block_on_prerequisites(p, {**stage, "evidence": evidence}, [], prereq_gate.guidance(["npm-packages (missing, version unknown)"]) + f"\nThe build said: {said[-600:]}")
            return False
        if res["verdict"] != "PASS":
            self._set_stage(stage["id"], "running", evidence=evidence)
            self._fail_or_fix(p, stage, d, f"Platform verification FAILED ({evidence['blocking']} blocking findings,"
                                           f" story coverage {res['coverage']['percent']} %). Full report:"
                                           f" {ev_mod.REPORT_MD}. Fix these:\n" + ev_mod.fix_brief(res))
            return False
        if "summary" in res:  # an application made by AAI: every check has one of five results
            n = res["summary"]
            evidence["summary"] = n
            open_ = [f"{r['check']} ({r['result'].replace('_', ' ')})" for r in res["results"] if r["result"] in ("blocked", "not_executed")]
            self._set_stage(stage["id"], "succeeded", evidence=evidence, message=f"Verified: {n['passed']} checks passed (build, own tests, from outside, in a browser, under load), "
                            f"{res['coverage']['percent']} % of stories implemented and tested." + (f" Not executed: {'; '.join(open_)[:400]}." if open_ else ""))
            return True
        self._set_stage(stage["id"], "succeeded", evidence=evidence,
                        message=f"Verified: application starts, {len(res.get('browser', {}).get('pages') or [])} pages"
                                f" opened without errors, access rules hold, {res['coverage']['percent']} % of stories"
                                " implemented and tested")
        return True

    def involved(self, approval: dict[str, Any]) -> dict[str, str]:
        """Segregation of duties: the people behind a pipeline's request. The request itself carries the pipeline's
        name, so without this the person who started a delivery could approve its production release."""
        who = str(approval["requested_by"])
        if not re.fullmatch(r"pipeline:\d+", who):
            return {}
        p = self.db.one("SELECT project_id, created_by, created_at FROM pipelines WHERE id=?", (int(who[9:]),))
        if not p:
            return {}
        out = {r["actor"]: "changed files of this application by hand" for r in self.db.query(
            "SELECT DISTINCT actor FROM audit WHERE project_id=? AND action IN ('workspace.save','workspace.delete')"
            " AND actor_type='user' AND ts>=?", (p["project_id"], p["created_at"]))}
        return {**out, p["created_by"]: "started this delivery"}

    def _reopen_changed(self, p: dict[str, Any], stage: dict[str, Any]) -> bool:
        """Before development and before every deployment: is what people approved still what is there? A document that
        was changed after its approval goes back to its approver. The approval of the source code counts only for the
        deployment right after it, because later stages add tests."""
        defs, changed = self._defs(p), []
        before = [s for s in p["stages"] if s["seq"] < stage["seq"] and s["type"] in ("approval", "design_review")]
        for s in before:
            names = ["ui_ux_design", "@mockups"] if s["type"] == "design_review" else defs[s["key"]]["artifacts"]
            approved = s["evidence"].get("artifact_sha256") if s["status"] == "succeeded" else None
            a = self.approvals.get(s["approval_id"]) if approved and s["approval_id"] else None
            if a and self.approvals.without_a_person(a):
                changed.append(s)
                continue
            if not approved or ("@source" in names and s is not before[-1]):
                continue
            try:
                same = self._artifact_content(p, names)[0] == approved
            except PipelineError:
                same = False  # the document is gone
            if not same:
                changed.append(s)
        if stage["key"] == "development":
            used = next((s for s in p["stages"] if s["key"] == "engineering_model" and s["status"] == "succeeded"), None)
            if used and "versions" in used["evidence"] and used["evidence"]["versions"] != model_files.in_effect(self.orch.knowledge, p["project_id"]):
                self._set_stage(used["id"], "pending", message="The approved rules, data model or workflows have changed.")
                return True
        for s in changed:
            if s["approval_id"]:
                self.approvals.invalidate_if_changed(s["approval_id"], "changed after approval")
            self._set_stage(s["id"], "pending", approval_id=None, message="It must be approved again before the delivery"
                            f" goes on: what approval #{s['approval_id']} covered has changed, or no person gave it")
        if changed:
            self.audit.record(actor="pipeline", actor_type="system", action="pipeline.approval_outdated",
                              project_id=p["project_id"], target=f"pipeline:{p['id']}",
                              details={"stages": [s["key"] for s in changed], "before": stage["key"]})
        return bool(changed)

    @staticmethod
    def _evidence_of(p: dict[str, Any], key: str) -> dict[str, Any] | None:
        return next((s["evidence"] for s in p.get("stages", []) if s["key"] == key and s["status"] == "succeeded"), None)

    def _run_model(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        """Drafts wait for a person; what is approved becomes files for the development. A project without rules, data model or
        workflows goes on as before."""
        if any(s["key"] == "development" and s["status"] == "succeeded" for s in p["stages"]):
            self._set_stage(stage["id"], "succeeded", message="Not used: the application was built before this step existed.")
            return True
        k = self.orch.knowledge
        auto, note = self._autopilot(p), ""
        stack = blueprints.technology(p["context"])
        if auto or stack:  # the blueprint needs a data model, so the first draft is written without being asked
            missing = self._drafts(p, stage)
            if missing is None:
                return False
        if auto:
            refused = self._approve_drafts(p, auto)
            stage = {**stage, "evidence": {"proposals": next(
                s["evidence"] for s in self.get(p["id"])["stages"] if s["id"] == stage["id"]).get("proposals", {}),
                                           "not_written": missing, "not_approved": refused, "automatic": auto}}
            note = "".join([f" Approved automatically, no person reviewed them (allowed by {auto['by']}).",
                            f" Not written: {'; '.join(missing)}." if missing else "",
                            f" Not used, they did not pass AAI's checks: {'; '.join(refused[:5])}." if refused else ""])
        open_ = model_files.undecided(k, p["project_id"])
        if open_ and not auto:
            names = "; ".join(open_[:8]) + (f" and {len(open_) - 8} more" if len(open_) > 8 else "")
            message = f"Approve or reject these drafts, then the development starts: {names}"
            if (stage["status"], stage["message"]) != ("waiting", message):
                self._set_stage(stage["id"], "waiting", message=message)
            return False
        if stack:
            ready, more = self._model_with_generator(p, stage, stack, auto, _default_verify(str(p["context"]["technology"].get("id"))))
            if not ready:
                return False
            note += more
        versions = model_files.in_effect(k, p["project_id"])
        extra = {k2: v for k2, v in (stage["evidence"] or {}).items() if auto and k2 != "versions"}
        if not versions:
            self._set_stage(stage["id"], "succeeded", evidence={**extra, "versions": {}}, message="There are no approved rules with logic, data model or workflows. The development"
                                                              " works from the requirements, stories and design." + note)
            return True
        made = model_files.write(self._workspace(p), k, p["project_id"], generation.model_technology(p["context"]))
        self._set_stage(stage["id"], "succeeded", evidence={**extra, "versions": versions, "files": made},
                        message=f"The development gets {len(versions)} approved parts as {len(made)} files in docs/aai/model." + note)
        return True

    def _run_approval(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        if d["approval_stage"] == "production_release" and self._autopilot(p) and not self._target(p["project_id"], "production"):
            self._no_target(stage, "production")  # nobody is asked to approve a release that cannot take place
            return False
        try:
            sha, ref = self._artifact_content(p, d["artifacts"])
        except PipelineError as e:
            self._set_stage(stage["id"], "failed", message=str(e))
            return False
        if stage["status"] == "pending" or not stage["approval_id"]:
            aid = self.approvals.request(project_id=p["project_id"], stage=d["approval_stage"],
                                         title=f"Pipeline #{p['id']}: {d['title']}", artifact_ref=ref,
                                         artifact_sha=sha, requested_by=f"pipeline:{p['id']}")
            self._set_stage(stage["id"], "waiting", approval_id=aid, message=f"Waiting for approval #{aid} ({ref})"
                            + (f". CHECK THIS FIRST: {thin['message']}" if (thin := self._thin_breakdown(p)
                               if d["artifacts"] == ["user_stories"] else None) else "")
                            + self._nobody_can(aid))
            return self.approvals.get(aid)["status"] == "approved"  # approved by the project's automated mode
        a = self.approvals.get(stage["approval_id"])
        if a["artifact_hash"] != sha:
            self._set_stage(stage["id"], "pending", approval_id=None, message="Artifact changed; new approval needed")
            return True
        if a["status"] == "approved":
            self._set_stage(stage["id"], "succeeded", evidence={"approval_id": a["id"], "artifact_sha256": sha,
                                                                 "artifact": ref,
                                                                 **({"automatic": a["automatic"]} if a["automatic"] else {})},
                            message="Approved" if not a["automatic"] else "Approved automatically: the project is in"
                                    f" the Fully automated mode, allowed by {a['automatic']['by']}. No person reviewed it.")
            return True
        if a["status"] == "rejected":
            self._set_stage(stage["id"], "failed", message=f"Approval #{a['id']} rejected. Restart the previous stage"
                                                           " with your comments, or cancel.")
        return False

    def _nobody_can(self, aid: int) -> str:
        a = self.approvals.get(aid)
        if a["status"] != "pending" or self.approvals.approvers(a):
            return ""
        roles = " or ".join(sorted(STAGE_APPROVERS.get(a["stage"], set()))).replace("_", " ")
        return (f". NOBODY CAN APPROVE THIS YET: it needs an active user with the role {roles} and access to this project"
                + (" who did not start this delivery or change its code by hand" if a["stage"] in self.approvals.separated
                   else "") + ". An administrator can add one on the Users page")

    def _run_question(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        if stage["status"] != "waiting":
            self._set_stage(stage["id"], "waiting", message=d["question"])
        auto = self._autopilot(p)
        if not auto:
            return False
        choice, why = self._own_technology(p)
        wanted = generation.STACK_OF.get(choice["id"]) if not choice.pop("by_agent", False) else None
        if wanted and self._tools(p, stacks.commands(wanted))["missing"] and not self._tools(p, choice["verify"])["missing"]:
            wanted, why = None, f"{why}; the development agent writes it, because this computer lacks tools for AAI's generator"
        details = {"framework": generation.label(wanted)} if wanted else {}
        if wanted and re.search(r"(microsoft |ms )?sql server\b", str(p["request"]), re.I) and not generation.conflicts(wanted, {"database": "Microsoft SQL Server"}):
            details["database"] = "Microsoft SQL Server"  # the request's own words, where the generator can do it
        clean, verify = check_details(choice["id"], details)
        if wanted:
            choice |= {"generator": wanted, "verify": verify, "label": f"{stacks.STACKS[wanted].language}, {stacks.STACKS[wanted].framework}, React + TypeScript"}
        self._record_answer(p, stage, {**choice, "details": clean, "notes": ""}, by="autopilot", automatic=auto,
                            message=f"{choice['label']}: chosen automatically ({why}); the project is in the Fully"
                                    f" automated mode, allowed by {auto['by']}")
        return True

    def _autopilot(self, p: dict[str, Any]) -> dict[str, Any] | None:
        """The person who switched on "Fully automated (no approvals)" for this project, or None."""
        mode = getattr(self.approvals, "autopilot", None)
        state = mode.state(p["project_id"]) if mode else {"on": False}
        return {"by": state["by"], "since": state["at"], "at": now_iso()} if state["on"] else None

    def _own_technology(self, p: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """The technology a person did not have to choose: the request's own words, then the project's language."""
        words = {"dotnet": r"\.net\b|\bc#|asp\.net|blazor", "java": r"\bjava\b|spring boot", "php": r"\bphp\b|laravel|symfony",
                 "node": r"node\.?js|\breact\b|\bexpress\b|typescript", "python": r"\bpython\b|fastapi|django|flask"}
        named = [k for k, rx in words.items() if re.search(rx, str(p["request"]), re.I)]
        if len(named) == 2 and "node" in named and not re.search(r"node\.?js|\bexpress\b", str(p["request"]), re.I):
            named.remove("node")  # React and TypeScript are the screens; the other name is the back end
        by_id = {o["id"]: o for o in TECH_OPTIONS}
        chosen = ((p.get("context") or {}).get("options") or {}).get("technology")
        if chosen in by_id:
            return dict(by_id[chosen]), "chosen by a person for this delivery"
        if len(named) == 1:
            return dict(by_id[named[0]]), "named in the request"
        language = str((self.orch.project(p["project_id"]).get("technology") or {}).get("language") or "").lower()
        found = next((o for o in TECH_OPTIONS if o["language"] == {"typescript": "javascript"}.get(language, language)), None)
        if found:
            return dict(found), "the project's programming language"
        if NEEDS_RECORDS.search(str(p["request"])):
            # "No two leave requests for the same days", "30 days a year": only one generator looks into the other records. Found with a request for driver leave: the
            # standard was taken, and its generator has no such checks.
            k, stack = next((k, s) for k, s in generation.STACK_OF.items() if s in generators.WORK)
            if not self._tools(p, stacks.commands(stack))["missing"]:
                return dict(by_id[k]), "the request has limits or bookings that are checked against other records, and AAI's generator for this technology can do that"
        for k, stack in generation.STACK_OF.items():  # PHP with Laravel is the standard; the next one when its tools are missing here
            if not self._tools(p, stacks.commands(stack))["missing"]:
                return dict(by_id[k]), "AAI's standard, as neither the request nor the project names a supported language" if k == "php" else (
                    "all its tools are on this computer, which is not so for AAI's standard, PHP with Laravel")
        return {**by_id["java"], "by_agent": True}, "AAI's default, as neither the request nor the project names a supported language"

    def _run_confirmation(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        auto = self._autopilot(p)
        if auto:
            self._sign_off(p, stage, d["key"], evidence={"automatic": auto},
                           message="Passed automatically without a person: the project is in the Fully automated mode,"
                                   f" allowed by {auto['by']}. " + (
                                       "Nobody tested the application by hand." if d["key"] == "manual_testing" else
                                       "The product owner has not seen the application."))
            self.approvals.autopilot.record(p["project_id"], "pipeline.confirm_automatic", f"pipeline:{p['id']}",
                                            {"stage": d["key"], "allowed_by": auto["by"]})
            return True
        if stage["status"] != "waiting":
            msg = f"Waiting for {', '.join(sorted(CONFIRMERS[d['confirm_as']]))}"
            earlier = [x for x in p["context"].get("defects") or [] if x.get("status") in ("code_changed", "not_fixed")]
            if d["key"] == "manual_testing" and earlier:
                # fix v20: the testers see what happened to each defect they reported before
                msg += ". Defects reported earlier, check each one: " + " ".join(
                    f"({x['n']}) {str(x.get('note'))[:300]}: " + (f"code changed in task #{x.get('task_id')}."
                                                                if x["status"] == "code_changed" else
                                                                f"NOT FIXED, task #{x.get('task_id')} changed no code.")
                    for x in earlier)
            self._set_stage(stage["id"], "waiting", message=msg,
                            evidence={"earlier_defects": earlier} if d["key"] == "manual_testing" and earlier else None)
        return False

    def _run_tfs_sync(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        try:
            conn = self.connections.for_project(p["project_id"], "tfs")
        except ConnectionError_ as e:
            self._set_stage(stage["id"], "blocked", message=f"{e} Then retry this stage (or skip it, recorded).")
            return False
        if not conn["config"].get("allow_write"):
            self._set_stage(stage["id"], "blocked", message=f"TFS connection '{conn['name']}' is read-only; enable"
                                                            " allow_write to let the pipeline create work items.")
            return False
        self._set_stage(stage["id"], "running", message="Creating work items in TFS")
        ws = self._workspace(p)
        ctx = p["context"]
        mapping: dict[str, int] = ctx["tfs"].setdefault(d["what"], {})
        cfg = conn["config"]
        client = tfs_mod.TfsClient(cfg, self.connections.secret(conn["id"]), transport=self.tfs_transport)
        common = {k: v for k, v in (("System.AreaPath", cfg.get("area_path")),
                                    ("System.IterationPath", cfg.get("iteration_path"))) if v}
        created, note = 0, ""
        linked: set[str] = set()  # stories created now although their test cases were already there
        story_criteria: dict[str, list[dict[str, str]]] = {}
        try:
            if d["what"] == "test_plan":
                created = self._tfs_test_plan(p, ctx, client, cfg, mapping)
                items = []
            else:
                items = json.loads((ws / ARTIFACTS[d["what"]]).read_text(encoding="utf-8"))
            if d["what"] == "test_cases":
                stories = json.loads((ws / ARTIFACTS["user_stories"]).read_text(encoding="utf-8"))
                criteria.link_cases(items, stories)
                story_criteria = {s["id"]: criteria.of(s) for s in stories}
            type_ = "" if d["what"] == "test_plan" else self._tfs_type(client, "story" if d["what"] == "user_stories"
                                                                       else "test_case")
            if d["what"] == "user_stories":
                n, types_note = self._tfs_epics_features(p, ctx, client, common, items, type_)
                created += n
            for it in items:
                if it["id"] in mapping:
                    continue
                if d["what"] == "user_stories":
                    epic, feature = str(it.get("epic") or "").strip(), str(it.get("feature") or "").strip()
                    parent = ctx["tfs"].get("features", {}).get(_feature_key(it))
                    # A project without the Feature type keeps the feature's name as a tag on the story.
                    tag = f"; {feature.replace(';', ',')[:100]}" if feature and not parent else ""
                    about = (f"<p><b>As a</b> {tfs_mod._esc(it['as_a'])}, <b>I want</b> {tfs_mod._esc(it['i_want'])}"
                             f" <b>so that</b> {tfs_mod._esc(it['so_that'])}.</p>")
                    fields = dict(common)
                    if client.has_field(type_, AC_FIELD):
                        fields[AC_FIELD] = tfs_mod.html_criteria(it)
                    else:
                        about += "<p><b>Acceptance criteria</b></p>" + tfs_mod.html_criteria(it)
                    if str(it.get("priority", "")).isdigit() and client.has_field(type_, PRIORITY_FIELD):
                        fields[PRIORITY_FIELD] = int(it["priority"])
                    res = client.create_item(type_, f"{it['id']} {it['title']}", description=about,
                                             tags=f"AAI; pipeline-{p['id']}{tag}",
                                             parent_id=parent or ctx["tfs"].get("epics", {}).get(epic), fields=fields)
                    linked.add(it["id"])
                else:
                    story_tfs = ctx["tfs"].get("user_stories", {}).get(it["story_id"])
                    # Linked to the criterion it checks; to the story when TFS holds no item for that criterion.
                    tested = ctx["tfs"].get("acceptance_criteria", {}).get(
                        criteria.ref(it["story_id"], it.get("criterion_id")), story_tfs)
                    checks = next((c for c in story_criteria.get(it["story_id"], [])
                                   if c["id"] == it.get("criterion_id")), None)
                    desc = ((f"<p><b>Acceptance criterion:</b> {tfs_mod._esc(it['story_id'])} {tfs_mod._esc(checks['id'])}"
                             f" {tfs_mod._esc(checks['title'])}</p>" if checks else "")
                            + f"<p><b>Type:</b> {tfs_mod._esc(it.get('type', 'functional'))}</p>"
                            + (f"<p><b>Preconditions:</b> {tfs_mod._esc(it['preconditions'])}</p>"
                               if it.get("preconditions") else "")
                            + ("<p><b>Test data</b></p>" + tfs_mod.html_data(it["test_data"])
                               if it.get("test_data") else ""))
                    res = client.create_item(type_, f"{it['id']} {it['title']}",
                                             description=desc, tags=f"AAI; pipeline-{p['id']}",
                                             fields={**common, "Microsoft.VSTS.TCM.Steps":
                                                     tfs_mod.test_steps_xml(it["steps"])},
                                             relations=[("Microsoft.VSTS.Common.TestedBy-Reverse", tested)]
                                             if tested else None)
                mapping[it["id"]] = res["id"]
                created += 1
                self._save_ctx(p["id"], ctx)  # persist after each item: a retry never duplicates
            if d["what"] == "user_stories":
                n, note = self._tfs_criteria(p, ctx, client, common, items, type_)
                created += n
                note = types_note + note + self._tfs_link_cases(p, ctx, client, items, linked)
        except (tfs_mod.TfsError, OSError, KeyError, ValueError) as e:
            self._save_ctx(p["id"], ctx)
            self._set_stage(stage["id"], "failed", message=f"TFS sync stopped after {created} new items: {e}. Retry"
                                                           " continues where it stopped.",
                            evidence={"created": created, "mapping": mapping, "test_management": client.diagnostics})
            return False
        finally:
            client.close()
        self.audit.record(actor="pipeline", actor_type="system", action=f"tfs.sync_{d['what']}",
                          project_id=p["project_id"], target=f"pipeline:{p['id']}", details={"created": created})
        self._set_stage(stage["id"], "succeeded", evidence={"connection": conn["name"], "created": created,
                                                             "mapping": mapping, "test_management": client.diagnostics,
                                                             **({"verified_case_ids": sorted({i for ids in ctx["tfs"].get("test_plan_membership", {}).values() for i in ids})} if d["what"] == "test_plan" else {})},
                        message=f"{len(mapping)} {d['what'].replace('_', ' ')} in TFS ({created} items created now).{note}")
        return True

    def _run_design_review(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        """The design (document and every mock-up) is approved as one SHA-256-bound artifact. Instead of approving,
        a designer or product owner can ask for changes (text, voice or uploaded mock-ups): see design_feedback."""
        return self._run_approval(p, stage, {**d, "artifacts": ["ui_ux_design", "@mockups"]})

    def _run_security_scan(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        if self.security is None:
            self._set_stage(stage["id"], "blocked", message="The security scanner is not available in this service.")
            return False
        self._set_stage(stage["id"], "running", message="Scanning the source code")
        scan = self.security.scan(p["project_id"], actor=f"pipeline:{p['id']}")
        open_ = scan["summary"].get("open", {})
        blocking = {sev: n for sev, n in open_.items() if sev in d.get("block_on", ["critical", "high"]) and n}
        evidence = {"scan_id": scan["id"], "open": open_, "total": scan["summary"].get("total"),
                    "tools": scan["summary"].get("tools")}
        if blocking:
            items = self.security.findings(scan["id"], status="open")
            lines = [f"{f['severity']} {f['cwe'] or ''} {f['file']}:{f['line']} {f['message']}" for f in items
                     if f["severity"] in blocking][:25]
            self._set_stage(stage["id"], "running", evidence=evidence)
            self._fail_or_fix(p, stage, d, f"Security scan #{scan['id']} found {blocking} open findings. Fix them"
                                           " (or a security engineer triages them as false positive / accepted"
                                           " risk with a reason):\n" + "\n".join(lines))
            return False
        self._set_stage(stage["id"], "succeeded", evidence=evidence,
                        message=f"Scan #{scan['id']}: no open {' or '.join(d.get('block_on', []))} findings"
                                f" ({sum(open_.values())} lower-severity open)")
        return True

    def _taken_from_agent(self, stage: dict[str, Any], task: dict[str, Any], ws: Path) -> bool:
        """Up to 2.6.9 an agent wrote the documents of an application made from a blueprint, and its attempts held up the tests behind it.
        Its task is stopped when AAI can write the document. True: the task has ended without a document, so AAI writes it now."""
        from . import generated_manual, manual_writer
        if task["status"] == "succeeded" or not generated_manual.applies(ws):
            return False
        try:
            if stage["key"] == "user_manual" and manual_writer.problems_of(generated_manual.build(ws)):
                return False
            if task["status"] in ("queued", "running", "paused", "waiting_approval"):
                self.orch.control(task["id"], "cancel", "pipeline")
        except Exception:  # noqa: BLE001 - then the agent goes on
            log.exception("The task of %s stays with its agent", stage["key"])
            return False
        return self.orch.task(task["id"])["status"] in ("cancelled", "failed", "rejected")

    def _write_document(self, p: dict[str, Any], stage: dict[str, Any]) -> bool:
        """fix v30: AAI writes the user manual (English and Arabic) and the support runbook of a scaffolded Spring Boot
        application from the application itself (manual_writer.py), with no model. Found on the intranet PC (#88): the
        model looped, saved its shortened history as the Arabic manual, overwrote USER_MANUAL.md through
        user_manual.md, and described features the application does not have. False: not such an application, or the
        documents fail their checks (then the documentation agent writes them as before)."""
        from . import generated_manual, manual_writer
        ws = self._workspace(p)
        generated = generated_manual.applies(ws)
        if not generated and not manual_writer.applies(ws):
            return False
        try:
            if stage["key"] == "user_manual":
                problems = manual_writer.write(ws, generated_manual.build(ws) if generated else None)
                files = [ARTIFACTS["user_manual"], ARTIFACTS["user_manual_ar"]]
            else:
                url = (p["context"].get("deployments") or {}).get("production", {}).get("url", "")
                text = (generated_manual if generated else manual_writer).runbook(ws, url)
                problems = validate("support_runbook", text)
                if not problems:
                    (ws / ARTIFACTS["support_runbook"]).write_text(text, encoding="utf-8")
                files = [ARTIFACTS["support_runbook"]]
        except Exception as e:  # noqa: BLE001 - the agent is the fallback
            log.exception("Writing %s from the application failed", stage["key"])
            problems = [f"{type(e).__name__}: {str(e)[:200]}"]
        if problems:
            log.warning("AAI could not write %s from the application (%s); the agent writes it", stage["key"],
                        "; ".join(problems[:3]))
            return False
        evidence = {"written_by": "AAI from the application", "artifact": files[0],
                    "artifacts": {f: hashlib.sha256((ws / f).read_bytes()).hexdigest() for f in files}}
        self._set_stage(stage["id"], "succeeded", evidence=evidence,
                        message="Written by AAI from the delivered application: " + ", ".join(files))
        return True

    def _run_manual(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        from . import manual
        ws = self._workspace(p)
        if not (ws / ARTIFACTS["user_manual"]).exists():
            self._set_stage(stage["id"], "failed", message="docs/aai/USER_MANUAL.md does not exist")
            return False
        project = self.orch.project(p["project_id"])
        cfg = self.manual_video or {}
        from ..native_probe import forget
        forget("piper")  # a Retry after a fix checks the voice engine again, without restarting AAI
        video = None
        if self.speech is not None and self.render_png is not None:
            from .manual_video import make_video
            theme = self._design_theme(p)

            def video(**kw: Any) -> dict[str, Any]:
                return make_video(synthesize=self.speech.synthesize, render=self.render_png, theme=theme,
                                  rate=float(cfg.get("rate", 1.0)), **kw)
        titles = {"en": f"{project['name']}: user manual", "ar": f"{project['name']}: دليل المستخدم"}
        try:
            res = manual.publish(ws, title=titles["en"], titles=titles, pdf=self.pdf, video=video)
        except Exception as e:  # the PDF needs the installed Edge/Chromium; report the real reason
            self._set_stage(stage["id"], "failed", message=f"Publishing the manual failed: {e}")
            return False
        names = {"en": "English", "ar": "Arabic"}
        missing = [lg for lg in ("en", "ar") if lg not in res["languages"]]
        no_video = {lg: res["video_errors"].get(lg) or ("no offline voice or browser configured" if video is None
                                                         else "not made") for lg in res["languages"]
                    if lg not in res["videos"]}
        parts = [f"{names[lg]}: {res['manuals'][lg]['sections']} sections"
                 + (", PDF" if res["manuals"][lg]["pdf"] else ", no PDF (no browser for PDF rendering)")
                 + (f", video {res['videos'][lg]['seconds']} s" if lg in res["videos"] else ", no video")
                 for lg in res["languages"]]
        msg = "Help site help/index.html (F1 script help/f1-help.js). " + "; ".join(parts)
        if missing:
            msg += ". Missing manual: " + ", ".join(names[lg] for lg in missing)
        if no_video:
            msg += ". Video not made: " + "; ".join(f"{names[lg]}: {why}" for lg, why in no_video.items())
        no_pdf = [lg for lg in res["languages"] if not res["manuals"][lg]["pdf"]]
        # The help site and the PDFs are the manual: without them the row fails. The narrated videos are extra: a
        # missing video is a warning unless "pipeline.manual_video.fail_without_video" is true. ("required" was
        # written into every aai.json with its old default, so it no longer decides this.)
        if missing or no_pdf:
            self._set_stage(stage["id"], "failed", evidence=res, message=msg + ". Fix this and retry the stage.")
            return False
        if no_video and cfg.get("fail_without_video", False):
            self._set_stage(stage["id"], "failed", evidence=res, message=msg + ". Fix this (for a voice: copy the"
                            " Piper voice of the language into models/piper) and retry the stage.")
            return False
        if no_video:
            res = dict(res, warnings=[f"No narrated video in {names[lg]}" for lg in no_video])
            msg += (". Warning: only the narrated video is missing; the help site and the PDFs are published and the"
                    " release goes on")
        (ws / "docs/aai/TECHNICAL_DOCUMENTATION.md").write_text(report_mod.technical_documentation(
            ws, str(project["name"]), p["context"].get("technology") or {}), encoding="utf-8", newline="\n")
        self._set_stage(stage["id"], "succeeded", evidence=res, message=msg)
        self._make_package(self.get(p["id"]))
        return True

    # ------------------------------------------------------------------ progress and completion
    def _make_package(self, p: dict[str, Any]) -> None:
        """The installable package of this delivery. A problem with it is recorded and does not stop the delivery."""
        ws, name = self._workspace(p), str(self.orch.project(p["project_id"])["name"])
        tech = p["context"].get("technology") or {}
        try:
            made = report_mod.build_package(ws, f"{name} delivery {p['id']}", report_mod.install_text(
                ws, name, tech, self._target(p["project_id"], "production") is None))
        except OSError as e:
            log.warning("The deployment package of delivery %s was not made: %s", p["id"], e)
            return
        p["context"]["package"] = made
        self._save_ctx(p["id"], p["context"])
        self.audit.record(actor="pipeline", actor_type="system", action="pipeline.package", project_id=p["project_id"],
                          target=f"pipeline:{p['id']}", details=made)

    def progress(self, pid: int) -> dict[str, Any]:
        p = self.get(pid)
        return report_mod.progress(self.db, p, self._workspace(p))

    def completion(self, pid: int) -> dict[str, Any]:
        """The final verification: every completion criterion with its state and evidence, and the report as text."""
        p = self.get(pid)
        ws = self._workspace(p)
        result, prog = report_mod.completion(p, ws), report_mod.progress(self.db, p, ws)
        return {**result, "progress": prog,
                "markdown": report_mod.markdown(p, result, prog, str(self.orch.project(p["project_id"])["name"]))}

    def package(self, pid: int) -> Path:
        p = self.get(pid)
        made = p["context"].get("package") or {}
        path = self._workspace(p) / str(made.get("path") or "-")
        if not path.is_file():
            raise PipelineError("There is no deployment package yet. AAI makes it when the user manual is published.")
        return path

    @staticmethod
    def _tfs_type(client: Any, role: str) -> str:
        """The project's work item type for a story or a test case. Found on the intranet PC (pipeline #2): AAI asked
        for the types of the Agile process in a project without them, and every Retry failed the same way."""
        found = client.type_for(role)
        if not found:
            have = ", ".join(sorted(str(t["name"]) for t in client.item_types().values())) or "none"
            raise tfs_mod.TfsError(f"This TFS project has no work item type AAI can use for a {role.replace('_', ' ')}"
                                   f" (its types: {have}). Name one in the TFS connection ({role}_type), or give the"
                                   " token's account access to the project's work item types")
        return found

    def _tfs_epics_features(self, p: dict[str, Any], ctx: dict[str, Any], client: Any, common: dict[str, Any],
                            stories: list[dict[str, Any]], story_type: str = "User Story") -> tuple[int, str]:
        """Epic -> Feature -> story, each linked to its parent (Hierarchy-Reverse). A level the project has no type for
        is left out: its stories hang under the level above. Returns (created now, sentence for the row)."""
        epics: dict[str, int] = ctx["tfs"].setdefault("epics", {})
        features: dict[str, int] = ctx["tfs"].setdefault("features", {})
        epic_type, feature_type = client.type_for("epic"), client.type_for("feature")
        created = 0
        for it in stories:
            epic, feature = str(it.get("epic") or "").strip(), str(it.get("feature") or "").strip()
            if epic and epic_type and epic not in epics:
                epics[epic] = client.create_item(epic_type, epic, tags=f"AAI; pipeline-{p['id']}", fields=common)["id"]
                created += 1
                self._save_ctx(p["id"], ctx)
            fk = _feature_key(it)
            if feature and feature_type and fk not in features:
                features[fk] = client.create_item(feature_type, feature, tags=f"AAI; pipeline-{p['id']}", fields=common,
                                                  parent_id=epics.get(epic))["id"]
                created += 1
                self._save_ctx(p["id"], ctx)
        missing = [n for n, t in (("Epic", epic_type), ("Feature", feature_type)) if t is None]
        note = "" if not missing else (f" This TFS project has no {' or '.join(missing)} type, so stories are created as"
                                       f" '{story_type}' items" + (" under their epic" if epic_type else "")
                                       + ", with the feature's name as a tag.")
        return created, note

    def _tfs_link_cases(self, p: dict[str, Any], ctx: dict[str, Any], client: Any, stories: list[dict[str, Any]],
                        new: set[str]) -> str:
        """Test cases created while the stories row was skipped have no link to their story: add it now."""
        case_ids = ctx["tfs"].get("test_cases") or {}
        path = self._workspace(p) / ARTIFACTS["test_cases"]
        if not case_ids or not new or not path.is_file():
            return ""
        cases = json.loads(path.read_text(encoding="utf-8"))
        criteria.link_cases(cases, stories)
        done = 0
        for c in cases:
            if c.get("story_id") in new and c["id"] in case_ids:
                target = ctx["tfs"].get("acceptance_criteria", {}).get(
                    criteria.ref(c["story_id"], c.get("criterion_id")), ctx["tfs"]["user_stories"][c["story_id"]])
                client.link(int(case_ids[c["id"]]), "Microsoft.VSTS.Common.TestedBy-Reverse", int(target))
                done += 1
        return f" {done} test cases that were already in TFS are linked now." if done else ""

    def _tfs_criteria(self, p: dict[str, Any], ctx: dict[str, Any], client: Any, common: dict[str, Any],
                      stories: list[dict[str, Any]], story_type: str = "User Story") -> tuple[int, str]:
        """One work item per acceptance criterion, child of its story. Returns (created now, sentence for the row).
        Stories written before criteria had titles and descriptions get none."""
        stories = [s for s in stories if criteria.detailed(s)]
        if not stories:
            return 0, ""
        type_ = client.criteria_type()
        if type_ is None:
            why = ("The TFS connection keeps acceptance criteria in the story"
                   if str(client.cfg.get("criteria_type") or "").strip().lower() == "none" else
                   "This TFS project has no 'Acceptance Criteria' work item type, so the criteria are in each story's"
                   + (" Acceptance Criteria field" if client.has_field(story_type, AC_FIELD) else " description"))
            return 0, f" {why}; test cases will be linked to the story and name their criterion."
        done: dict[str, int] = ctx["tfs"].setdefault("acceptance_criteria", {})
        created = 0
        for s in stories:
            for c in criteria.of(s):
                key = criteria.ref(s["id"], c["id"])
                if key in done:
                    continue
                done[key] = client.create_item(type_, f"{c['id']} {c['title']}",
                                               description=f"<p>{tfs_mod.html_text(c['description'])}</p>",
                                               tags=f"AAI; pipeline-{p['id']}; {s['id']}", fields=common,
                                               parent_id=ctx["tfs"]["user_stories"][s["id"]])["id"]
                created += 1
                self._save_ctx(p["id"], ctx)
        return created, f" {len(done)} acceptance criteria are children of their stories."

    def _tfs_test_plan(self, p: dict[str, Any], ctx: dict[str, Any], client: Any, cfg: dict[str, Any],
                       mapping: dict[str, Any]) -> int:
        """Reconcile the server with persisted work-item IDs, never create test cases here."""
        ws = self._workspace(p)
        stories = json.loads((ws / ARTIFACTS["user_stories"]).read_text(encoding="utf-8"))
        cases = json.loads((ws / ARTIFACTS["test_cases"]).read_text(encoding="utf-8"))
        story_ids = ctx["tfs"].get("user_stories", {})
        case_ids = ctx["tfs"].get("test_cases", {})
        if not stories or not cases or any(not story_ids.get(it["id"]) for it in stories):
            raise tfs_mod.TfsError("Missing approved stories or TFS story mappings.")
        by_story = {it["id"]: [] for it in stories}
        for case in cases:
            if case["story_id"] not in by_story or not case_ids.get(case["id"]):
                raise tfs_mod.TfsError("Missing existing TFS case mapping or story; no plan writes attempted.")
            by_story[case["story_id"]].append(int(case_ids[case["id"]]))
        if any(not ids for ids in by_story.values()):
            raise tfs_mod.TfsError("A story has no mapped test cases; no plan writes attempted.")
        expected = {int(case_ids[c["id"]]) for c in cases}
        if len(expected) != len(cases):
            raise tfs_mod.TfsError("Duplicate TFS case IDs in approved artifact mapping.")
        project = self.orch.project(p["project_id"])
        plan, root, new = client.ensure_plan(f"{project['name']}: pipeline {p['id']}",
                                             area_path=cfg.get("area_path"), iteration_path=cfg.get("iteration_path"),
                                             expected_id=mapping.get("plan"))
        if mapping.get("root_suite") and int(mapping["root_suite"]) != root:
            raise tfs_mod.TfsError("Root suite differs from checkpoint.")
        mapping.update(plan=plan, root_suite=root)
        created = int(new)
        self._save_ctx(p["id"], ctx)
        checkpoint = ctx["tfs"].setdefault("test_plan_membership", {})
        features = {}
        for it in stories:
            fk = "FEATURE:" + _feature_key(it)
            if fk not in features:
                features[fk], new = client.ensure_suite(plan, root, str(it.get("feature") or "General"),
                                                         expected_id=mapping.get(fk))
                mapping[fk] = features[fk]
                created += int(new)
                self._save_ctx(p["id"], ctx)
            sk = "STORY:" + it["id"]
            suite, new = client.ensure_suite(plan, features[fk], f"{it['id']} {it['title']}",
                                             expected_id=mapping.get(sk), requirement_id=story_ids[it["id"]])
            mapping[sk] = suite
            created += int(new)
            self._save_ctx(p["id"], ctx)
            client.ensure_cases(plan, suite, by_story[it["id"]])
            checkpoint[sk] = sorted(set(by_story[it["id"]]))
            self._save_ctx(p["id"], ctx)
        return created

    def _run_deploy(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        env = d["environment"]
        held = self.deploy_hold(p["project_id"]) if self.deploy_hold else ""
        if held:  # a person said "do not deploy yet": everything else goes on
            if stage["message"] != held:
                self._set_stage(stage["id"], "pending", message=held)
            return False
        conn = self._target(p["project_id"], env)
        if conn is None:
            self._no_target(stage, env)
            return False
        self._set_stage(stage["id"], "running", message=f"Deploying with target '{conn['name']}'")
        result = deploy_mod.run_deployment(conn, self._workspace(p), self.connections.secret(conn["id"]),
                                           health_attempts=self.health_attempts)
        self.audit.record(actor="pipeline", actor_type="system", action=f"deploy.{env}", project_id=p["project_id"],
                          target=f"pipeline:{p['id']}", result="ok" if result["ok"] else "failed",
                          details={k: result[k] for k in ("target", "exit_code", "health")})
        for listener in self.deploy_listeners:
            listener(p["project_id"], env, result)
        ctx = p["context"]
        if not result["ok"]:
            detail = f"Deployment to {env} failed: exit {result['exit_code']}, {result['health']}\n{result['output'][-1500:]}"
            self._set_stage(stage["id"], "failed", message=detail, evidence=result)
            return False
        ctx.setdefault("deployments", {})[env] = {"url": conn["config"]["url"], "target": conn["name"], "at": now_iso()}
        self._save_ctx(p["id"], ctx)
        self._set_stage(stage["id"], "succeeded", evidence=result, message=f"Deployed to {conn['config']['url']}"
                                                                           f" ({result['health']})"
                        + local_deploy.sign_in_hint(self._workspace(p), result["output"]))
        return True

    def _target(self, project_id: int, env: str) -> dict[str, Any] | None:
        """Where this project is deployed: its own target before a general one."""
        found = [c for c in self.connections.list(project_id, "deploy_target")
                 if c["enabled"] and c["config"]["environment"] == env]
        return min(found, key=lambda c: c["project_id"] is None, default=None)

    def _no_target(self, stage: dict[str, Any], env: str) -> None:
        self._set_stage(stage["id"], "blocked", evidence={**(stage.get("evidence") or {}), "blocked_on": f"{env} server"},
                        message=f"No {env} deployment target is configured for this project. Add one on the Integration page,"
                                " then retry." + (" The application is ready: the deployment package of this delivery holds the"
                                                  " code, the manuals and how to install it." if env == "production" else ""))

    def _run_load_test(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        dep = p["context"].get("deployments", {}).get("test")
        if not dep:
            self._set_stage(stage["id"], "failed", message="Nothing is deployed on the test server")
            return False
        opts = {"requests": 200, "concurrency": 10, "p95_ms_max": 2000, "error_rate_max": 0.01, "paths": ["/"]}
        opts.update(p["context"].get("options", {}).get("performance", {}))
        self._set_stage(stage["id"], "running", message=f"Load testing {dep['url']}")
        from ..integrations.loadtest import LoadTestError
        from ..quality import performance
        res = None
        if not performance.possible(self._workspace(p), dep["url"]):  # an application made by AAI has real JMeter plans
            try:
                res = performance.run(self._workspace(p), dep["url"], str(opts.get("profile") or "load"), p95_ms_max=float(opts["p95_ms_max"]), error_rate_max=float(opts["error_rate_max"]))
            except LoadTestError as e:
                self._set_stage(stage["id"], "failed", message=str(e))
                return False
        res = res or deploy_mod.load_test(dep["url"], opts["paths"], requests=int(opts["requests"]),
                                          concurrency=int(opts["concurrency"]), p95_ms_max=float(opts["p95_ms_max"]),
                                          error_rate_max=float(opts["error_rate_max"]))
        if res["ok"]:
            self._set_stage(stage["id"], "succeeded", evidence=res,
                            message=f"p95 {res['p95_ms']} ms, errors {res['error_rate']:.1%}, {res['throughput_rps']} req/s"
                                    + (f" (JMeter, {res['profile']}, {res['requests']} requests)" if res.get("profile") else ""))
            return True
        self._set_stage(stage["id"], "running", evidence=res)
        self._fail_or_fix(p, stage, d, f"Performance below threshold: p95 {res['p95_ms']} ms (max {opts['p95_ms_max']}),"
                                       f" error rate {res['error_rate']:.1%} (max {opts['error_rate_max']:.1%}),"
                                       f" sample errors {res['errors_sample']}")
        return False

    # ------------------------------------------------------------------ human actions
    def _waiting_stage(self, pid: int, key: str, type_: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        p = self.get(pid)
        stage = next((s for s in p["stages"] if s["key"] == key), None)
        if stage is None or stage["type"] != type_:
            raise PipelineError(f"Stage '{key}' is not a {type_} stage")
        if stage["status"] != "waiting":
            raise PipelineError(f"Stage '{key}' is not waiting for input (status {stage['status']})")
        return p, stage, self._defs(p)[key]

    def answer(self, pid: int, key: str, *, user: Any, option_id: str | None = None, notes: str = "",
               custom: dict[str, Any] | None = None, details: dict[str, Any] | None = None) -> None:
        with self._lock:
            p, stage, d = self._waiting_stage(pid, key, "question")
            if not set(user.roles) & PIPELINE_DECIDERS:
                raise PipelineError("Only administrators, product owners, project managers or technical leads can answer.")
            if custom:
                verify = custom.get("verify") or []
                if not isinstance(verify, list) or not all(isinstance(c, list) and all(isinstance(x, str) for x in c)
                                                           for c in verify):
                    raise PipelineError("custom.verify must be a list of argv lists")
                if any("/" in c[0] or "\\" in c[0] for c in verify if c):
                    raise PipelineError("Give executables by name (e.g. dotnet), not by path")
                choice = {"id": "custom", "label": str(custom.get("label", "Custom")), "verify": verify,
                          "language": str(custom.get("language", "other"))}
            else:
                choice = next((dict(o) for o in TECH_OPTIONS if o["id"] == option_id), None)
                if choice is None:
                    raise PipelineError(f"Unknown option '{option_id}'")
            clean, verify = check_details(choice["id"] if not custom else "custom", details or {})
            if verify and not custom:
                choice["verify"] = verify
            choice["details"] = clean
            choice["notes"] = notes.strip()
            if stack := generation.chosen(choice["id"], clean):
                choice.update(generator=stack, label=f"{stacks.STACKS[stack].language}, {stacks.STACKS[stack].framework}, React + TypeScript")
            self._record_answer(p, stage, choice, by=user.username,
                                message=f"{choice['label']} — chosen by {user.username}")
        self.advance(pid)

    def _record_answer(self, p: dict[str, Any], stage: dict[str, Any], choice: dict[str, Any], *, by: str, message: str,
                       automatic: dict[str, Any] | None = None) -> None:
        p["context"]["technology"] = choice
        self._save_ctx(p["id"], p["context"], "running")
        self.db.execute("UPDATE projects SET technology=? WHERE id=?",
                        (dumps({"language": choice["language"], "stack": choice["label"], "notes": choice["notes"],
                                "details": choice["details"]}), p["project_id"]))
        self._set_stage(stage["id"], "succeeded", message=message,
                        evidence={"answer": choice, "by": by, **({"automatic": automatic} if automatic else {})})
        self.audit.record(actor=by, actor_type="system" if automatic else "user", action="pipeline.answer",
                          project_id=p["project_id"], target=f"pipeline:{p['id']}",
                          details={"stage": stage["key"], "answer": choice["label"],
                                   **({"automatic": True, "allowed_by": automatic["by"]} if automatic else {})})

    def _sign_off(self, p: dict[str, Any], stage: dict[str, Any], key: str, *, evidence: dict[str, Any],
                  message: str) -> None:
        self._set_stage(stage["id"], "succeeded", evidence=evidence, message=message)
        if key == "manual_testing":
            self._defects_seen(p)
            # Signed off: the testers' earlier defect notes are no longer work to do.
            p["context"]["fix_notes"] = [n for n in p["context"].get("fix_notes") or []
                                         if n.get("stage") != "manual_testing"]
            self._save_ctx(p["id"], p["context"])

    @staticmethod
    def _defects_seen(p: dict[str, Any]) -> None:
        for x in p["context"].get("defects") or []:
            if x.get("status") in ("code_changed", "not_fixed"):
                x["status"] = f"reviewed_{x['status']}"  # the tester has seen it at this sign-off

    def confirm(self, pid: int, key: str, *, user: Any, ok: bool, note: str = "") -> None:
        with self._lock:
            p, stage, d = self._waiting_stage(pid, key, "confirmation")
            allowed = CONFIRMERS[d["confirm_as"]]
            if not set(user.roles) & allowed:
                raise PipelineError(f"Only {', '.join(sorted(allowed))} can sign off '{d['title']}'.")
            self.audit.record(actor=user.username, action="pipeline.confirm", project_id=p["project_id"],
                              target=f"pipeline:{pid}", result="ok" if ok else "rejected",
                              details={"stage": key, "note": note})
            if key == "manual_testing" and not ok:
                self._defects_seen(p)
                defects = p["context"].setdefault("defects", [])
                defects.append({"n": len(defects) + 1, "by": user.username, "note": note, "at": now_iso(),
                                "status": "open"})
                self._save_ctx(pid, p["context"])
            if ok:
                self._sign_off(p, stage, key, evidence={"by": user.username, "note": note},
                               message=f"Confirmed by {user.username}" + (f": {note}" if note else ""))
            elif key == "manual_testing":
                # Defects found by testers go straight back to development, then every test runs again.
                p["context"].setdefault("fix_notes", []).append({"stage": key, "detail": f"Manual testing by"
                                                                 f" {user.username} found: {note}", "at": now_iso()})
                self._save_ctx(pid, p["context"])
                self._set_stage(stage["id"], "failed", message=f"Rejected by {user.username}: {note}")
                self._restart(pid, "development", actor=user.username, reason="manual testing defects")
            else:
                self._set_stage(stage["id"], "waiting", evidence={"rejected_by": user.username, "note": note},
                                message=f"Not accepted by {user.username}: {note}. Raise a change request.")
                return
        self.advance(pid)

    DESIGN_ROLES = {"ui_ux_designer", "product_owner", "business_analyst", "administrator"}
    IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
                   ".gif": "image/gif"}

    def design_feedback(self, pid: int, *, user: Any, text: str, files: list[tuple[str, bytes]] | None = None) -> dict[str, Any]:
        """Ask the UI/UX agent to redesign: typed or spoken instructions, optionally with the designer's own
        mock-up images. The pending design approval is withdrawn and the design stage runs again."""
        if not set(user.roles) & self.DESIGN_ROLES:
            raise PipelineError("Only UI/UX designers, product owners, business analysts or administrators can ask"
                                " for design changes.")
        files = files or []
        if not text.strip() and not files:
            raise PipelineError("Describe the change or upload a mock-up")
        if len(files) > 5:
            raise PipelineError("Upload at most 5 images at a time")
        with self._lock:
            p = self.get(pid)
            stage = next((s for s in p["stages"] if s["key"] == "approve_design"), None)
            ui = next((s for s in p["stages"] if s["key"] == "ui_ux"), None)
            if stage is None or ui is None:
                raise PipelineError("This pipeline has no design stage")
            if ui["status"] in ("pending", "running") or stage["status"] not in ("waiting", "failed", "succeeded"):
                raise PipelineError("Wait until the current design is ready for review")
            dev = next((s for s in p["stages"] if s["key"] == "development"), None)
            if dev and dev["status"] not in ("pending",):
                raise PipelineError("Development has started on the approved design: raise a change request instead.")
            ws = self._workspace(p)
            folder = ws / "docs/aai/design_inputs"
            folder.mkdir(parents=True, exist_ok=True)
            saved, described = [], []
            for name, data in files:
                ext = Path(name).suffix.lower()
                if ext not in self.IMAGE_TYPES:
                    raise PipelineError(f"{name}: upload PNG, JPEG, WebP or GIF images")
                if len(data) > 10 * 1024 * 1024:
                    raise PipelineError(f"{name}: larger than 10 MB")
                safe = f"upload-{len(p['context'].get('design_feedback') or []) + 1}-{len(saved) + 1}{ext}"
                (folder / safe).write_bytes(data)
                saved.append(safe)
                described.append(self._describe_image(folder / safe, self.IMAGE_TYPES[ext], text))
            entry = {"by": user.username, "at": now_iso(), "text": text.strip()[:4000], "files": saved,
                     "described": [d for d in described if d]}
            p["context"].setdefault("design_feedback", []).append(entry)
            (p["context"].get("loaded") or {}).pop("ui_ux_design", None)  # an approved draft is worked on again
            self._save_ctx(pid, p["context"])
            if stage["approval_id"]:
                self.approvals.invalidate_if_changed(stage["approval_id"], "redesign-requested")
            self._restart(pid, "ui_ux", actor=user.username, reason="design changes requested")
            self.audit.record(actor=user.username, action="pipeline.design_feedback", project_id=p["project_id"],
                              target=f"pipeline:{pid}", details={"files": saved, "chars": len(text)})
        self.advance(pid)
        return entry

    def amend(self, pid: int, *, text: str, user: Any, design: dict[str, Any] | None = None, technology: str = "") -> None:
        """A later instruction of the client becomes part of the request of this delivery: every step that starts after it
        works from it. What was asked before stays readable above it."""
        if not set(user.roles) & (PIPELINE_DECIDERS | self.DESIGN_ROLES):
            raise PipelineError("You may not change the request of this delivery.")
        with self._lock:
            p = self.get(pid)
            ctx = p["context"]
            added = f"\n\nLATER INSTRUCTION ({now_iso()[:16]}, {user.username}). Where it differs from the text above, it counts:\n{text.strip()}"
            ctx["request"] = str(ctx.get("request") or p["request"]) + added
            options = ctx.setdefault("options", {})
            if design:
                options["design"] = {**(options.get("design") or {}), **design}
            if technology:
                options["technology"] = technology
            self.db.execute("UPDATE pipelines SET request=? WHERE id=?", (str(p["request"]) + added, pid))
            self._save_ctx(pid, ctx)
        self.audit.record(actor=user.username, action="pipeline.amend", project_id=p["project_id"], target=f"pipeline:{pid}",
                          details={"chars": len(text), "design": design or {}, "technology": technology})

    def _describe_image(self, path: Path, mime: str, note: str) -> str:
        """With a vision-capable model routed as 'vision', write what the uploaded mock-up shows next to it.
        Without one, say so: the UI/UX agent then works from the designer's note only."""
        out = path.with_suffix(path.suffix + ".md")
        from ..llm.types import ChatMessage, ChatRequest, LLMError
        gw = self.gateway
        capable = [m for m in (gw.chain("vision") if gw is not None else [])
                   if "vision" in (gw.models.get(m, {}).get("capabilities") or [])]
        if not capable:
            out.write_text(f"# {path.name}\n\nNo vision-capable model is configured (a model with the 'vision' capability), so this image"
                           f" was not analysed. Designer's note: {note or '(none)'}\n", encoding="utf-8")
            return ""
        try:
            resp = gw.chat("vision", ChatRequest(messages=[ChatMessage(
                "user", "This is a UI mock-up uploaded by our designer. Describe it precisely for a UI developer:"
                        " layout, every field and button with its label, colours (hex), fonts, spacing and any"
                        f" text. Designer's note: {note or '(none)'}", images=[(mime, path.read_bytes())])],
                max_tokens=1500), models=capable)
        except LLMError as e:
            out.write_text(f"# {path.name}\n\nThe vision model could not analyse it: {e}\n", encoding="utf-8")
            return ""
        out.write_text(f"# {path.name}\n\n{resp.content}\n", encoding="utf-8")
        return path.name

    def _restart(self, pid: int, key: str, *, actor: str, reason: str) -> None:
        p = self.get(pid)
        stage = next((s for s in p["stages"] if s["key"] == key), None)
        if stage is None:
            raise PipelineError(f"Unknown stage '{key}'")
        defs = self._defs(p)
        group = defs[key].get("group")
        track = defs[key].get("track")
        # Full Auto went on past a step that was set aside: only what needs this step is done again.
        needed_by = self._dependants(p, key) if p["context"].get("set_aside") else None
        for k in (needed_by or {key}):
            (p["context"].get("set_aside") or {}).pop(k, None)
        affected = [s for s in p["stages"] if s["seq"] >= stage["seq"] and (needed_by is None or s["key"] in needed_by) and
                    (not group or defs[s["key"]].get("group") != group or defs[s["key"]].get("track") == track)]
        for item in affected:
            if item.get("task_id") and self.orch.task(item["task_id"])["status"] in ("waiting_approval", "cancel_requested"):
                raise PipelineError(f"Task #{item['task_id']} is still active. Finish or cancel it before regenerating.")
        ctx = p["context"]
        ctx.setdefault("history", []).append({
            "at": now_iso(), "by": actor, "reason": reason, "from": key,
            "stages": [{"key": s["key"], "status": s["status"], "task_id": s["task_id"], "message": s["message"]}
                       for s in affected if s["status"] != "pending"]})
        for s in affected:
            # Stop the old stage's agents, those that write its rules and data model included: otherwise they keep running beside
            # the new task (found in the Bus Trip acceptance test: a retry of test design left the UI/UX task running twice).
            for task_id in [s["task_id"], *((s.get("evidence") or {}).get("proposals") or {}).values()]:
                if not task_id:
                    continue
                try:
                    if self.orch.task(task_id)["status"] in ("queued", "running", "paused"):
                        self.orch.control(task_id, "cancel", f"pipeline:{pid}")
                except (OrchestratorError, KeyError):
                    pass
            gone = {"blocked_on", "proposals"} & set(s.get("evidence") or {})
            if gone:  # what was missing or proposed the last time is looked at again
                self.db.execute("UPDATE pipeline_stages SET evidence=? WHERE id=?",
                                (dumps({k: v for k, v in s["evidence"].items() if k not in gone}), s["id"]))
        ids = [s["id"] for s in affected]
        if ids:
            self.db.execute("UPDATE pipeline_stages SET status='pending', task_id=NULL, approval_id=NULL, message=NULL,"
                            f" started_at=NULL, finished_at=NULL WHERE id IN ({','.join('?' * len(ids))})", ids)  # nosec B608
        self.db.execute("UPDATE pipelines SET context=?, status='running', cycle=cycle+1, updated_at=? WHERE id=?",
                        (dumps(ctx), now_iso(), pid))
        self.audit.record(actor=actor, action="pipeline.restart", project_id=p["project_id"],
                          target=f"pipeline:{pid}", details={"from": key, "reason": reason})

    @staticmethod
    def _whole_app(task: dict[str, Any]) -> bool:
        from ..harness.java_scaffold import item_from_task
        return task.get("agent_id") in ("autonomous_coding", "technical_recovery") \
            and item_from_task(task.get("instructions") or "") is None

    def _retry_whole_app(self, task: dict[str, Any], actor: str) -> str | None:
        """fix v24: Retry of a pipeline's whole-app development task, from anywhere (task page, row, an older task),
        starts a new task with the current instructions instead of resuming the old one. Found on the intranet PC:
        Retry resumed #64 at step 70 with instructions written before the tester's defect and two fixes."""
        by = str(task.get("created_by") or "")
        if not by.startswith("pipeline:") or not self._whole_app(task):
            return None
        try:
            pid = int(by.split(":", 1)[1])
            p = self.get(pid)
        except (ValueError, KeyError, PipelineError):
            return None
        stage = next((s for s in p["stages"] if s["key"] == "development"), None)
        if stage is None or stage["status"] == "succeeded" and stage.get("task_id") != task["id"]:
            return None  # development has moved on: an old task's Retry does not reset the pipeline
        if stage.get("task_id") and stage["task_id"] != task["id"]:
            try:
                if self.orch.task(stage["task_id"])["status"] in ("queued", "running", "paused", "pause_requested"):
                    return None  # another development task is at work
            except (OrchestratorError, KeyError):
                pass
        with self._lock:
            self._restart(pid, "development", actor=actor, reason=f"retry of task #{task['id']}: a new task with the"
                                                                  " current instructions")
        self.advance(pid)
        return "restarted"

    def stage_of_task(self, task_id: int) -> dict[str, Any] | None:
        """The pipeline stage whose current task this is (fix v23: Retry on the task page goes through the stage)."""
        return self.db.one("SELECT pipeline_id, key FROM pipeline_stages WHERE task_id=?", (task_id,))

    def retry(self, pid: int, key: str, *, user: Any, note: str = "") -> None:
        if not set(user.roles) & PIPELINE_DECIDERS:
            raise PipelineError("Only administrators, product owners, project managers or technical leads can retry.")
        with self._lock:
            if not getattr(user, "automatic", False):
                p = self.get(pid)
                gone = [p["context"].pop(k, None) for k in ("recovery", "autopilot_retries")]
                if any(gone) or (p["context"].get("set_aside") or {}).pop(key, None):
                    self._save_ctx(pid, p["context"])
            if note:
                p = self.get(pid)
                p["context"].setdefault("fix_notes", []).append({"stage": key, "detail": f"{user.username}: {note}",
                                                                 "at": now_iso()})
                p["context"]["fix_cycles"] = 0
                # A comment on a loaded document asks the agent to work on it.
                (p["context"].get("loaded") or {}).pop((self._defs(p).get(key) or {}).get("artifact"), None)
                self._save_ctx(pid, p["context"])
            p = self.get(pid)
            if p["context"].get("fix_cycles"):
                # A person's Retry is a decision to try again: the automatic fix cycles start afresh. Found on the
                # intranet PC: verify_app had used all 3, so a failing review after Retry stopped without a fix.
                p["context"]["fix_cycles"] = 0
                self._save_ctx(pid, p["context"])
                p = self.get(pid)
            stage = next((s for s in p["stages"] if s["key"] == key), None)
            if p.get("status") == "cancelled" and stage and stage["status"] == "running" and stage.get("task_id") \
                    and self.orch.task(stage["task_id"])["status"] not in ("queued", "running", "paused",
                                                                         "pause_requested", "waiting_approval"):
                # A cancelled pipeline leaves its row "running" (found on the intranet PC, row 13): retry it as failed.
                self._set_stage(stage["id"], "failed", message=f"Task #{stage['task_id']} stopped when the pipeline was"
                                                               " cancelled")
                p = self.get(pid)
                stage = next((s for s in p["stages"] if s["key"] == key), None)
            if key == "tfs_test_plan" and stage and stage["status"] in ("failed", "blocked"):
                self._set_stage(stage["id"], "pending", message="Retrying only TFS plan/suites from checkpoint", finished_at=None)
                self._save_ctx(pid, p["context"], "running")
                self.audit.record(actor=user.username, action="pipeline.retry_tfs_plan", project_id=p["project_id"],
                                  target=f"pipeline:{pid}", details={"stage": key})
            elif stage and stage["status"] == "blocked" and (stage.get("evidence") or {}).get("blocked_on") == "prerequisites":
                # The tools were missing, not the work: continue this stage where it stopped (the next item, with
                # the same plan) instead of restarting it. The prerequisites are checked again before queueing.
                if stage.get("task_id"):
                    self._retry_after_environment(p, stage)  # reopen items blocked only by the missing tools
                self._set_stage(stage["id"], "pending", message="Retrying after build prerequisites were installed")
                self._save_ctx(pid, p["context"], "running")
                self.audit.record(actor=user.username, action="pipeline.retry", project_id=p["project_id"],
                                  target=f"pipeline:{pid}", details={"stage": key, "after": "prerequisites"})
            elif key == "development" and stage and stage.get("task_id") and stage["status"] in ("failed", "blocked") \
                    and self._retry_after_environment(p, stage):
                # Found on the intranet PC after Patch 002: Retry re-ran the old recovery task (made before the patch)
                # although every attempt on the item had failed only for missing tools. Such items are reopened and
                # queued again: the prerequisites are checked first and the normal coding agent builds them.
                self._set_stage(stage["id"], "pending", message="Retrying: earlier attempts failed only on missing"
                                                                " build tools")
                self._save_ctx(pid, p["context"], "running")
                self.audit.record(actor=user.username, action="pipeline.retry", project_id=p["project_id"],
                                  target=f"pipeline:{pid}", details={"stage": key, "after": "environment"})
            elif key == "development" and stage and stage["status"] in ("failed", "blocked") \
                    and (self._blocked_items(p) or self._cover_epics(p)
                         or (self._next_focus(p) and not (stage.get("evidence") or {}).get("focus"))):
                # (also when items are open but the stage's last task was a whole-app one: build them item by item)
                # Found on the intranet PC after fix v10: Retry resumed the old whole-app task (#27) while two plan
                # items stayed blocked, so no item task (and no scaffold) ran and the stage failed again on the same
                # blockers. A person's Retry is a decision to try those items again: reopen them and queue the
                # stage afresh (done claims are revalidated when it starts).
                for i in self._blocked_items(p):
                    self._set_item(p, str(i.get("id")), status="todo", blocker=None,
                                   reopened=f"Reopened by {user.username}'s Retry: {str(i.get('blocker') or '')[:200]}")
                    track = (p["context"].get("items") or {}).get(str(i.get("id")))
                    if track:
                        # Its earlier tasks stay in the history but do not send it straight to recovery again.
                        track.setdefault("earlier", []).extend(track.get("tasks") or [])
                        track["tasks"] = []
                self._save_ctx(pid, p["context"])
                self._restart(pid, key, actor=user.username, reason="retry: reopened blocked plan items")
            elif key == "development" and stage and stage.get("task_id") \
                    and stage["status"] in ("failed", "running", "blocked") \
                    and self.orch.task(stage["task_id"])["status"] in ("failed", "cancelled", "blocked") \
                    and self._whole_app(self.orch.task(stage["task_id"])):
                # fix v23: a whole-app development task is not resumed: its instructions (findings, testers' defects)
                # may be out of date. Found on the intranet PC: Retry resumed #64 at step 30 with old instructions.
                self._restart(pid, key, actor=user.username, reason=note or "retry: a new task with the current"
                                                                            " instructions")
            elif not note and key in ("requirements", "user_stories") and stage and stage["status"] == "failed" and stage.get("task_id") \
                    and self._criteria_open(stage["task_id"]):
                # What is written is saved; continue with the epics, stories or acceptance criteria still open.
                self.orch.control(stage["task_id"], "retry", user.username)
                self._set_stage(stage["id"], "running", message=f"Resuming task #{stage['task_id']}")
                (p["context"].get("set_aside") or {}).pop(key, None)  # else the delivery stays on "needs attention"
                self._save_ctx(pid, p["context"], "running")
            elif not note and key in ("test_design", "ui_ux", "development") and stage and stage.get("task_id") and stage["status"] in ("failed", "running"):
                t = self.orch.task(stage["task_id"])
                if t["status"] in ("failed", "cancelled", "blocked"):
                    # Cancelled too: found on the intranet PC, a person cancels a running task, then presses Retry.
                    self.orch.control(t["id"], "retry", user.username)
                elif t["status"] not in ("queued", "running", "succeeded"):  # succeeded: the stage re-reads it
                    raise PipelineError("Task is not retryable")
                self._set_stage(stage["id"], "running", message=f"Resuming task #{t['id']}")
                (p["context"].get("set_aside") or {}).pop(key, None)  # else the delivery stays on "needs attention"
                self._save_ctx(pid, p["context"], "running")
            else:
                self._restart(pid, key, actor=user.username, reason=note or "manual retry")
        self.advance(pid)

    def _criteria_open(self, task_id: int) -> bool:
        t = self.orch.task(task_id)
        cp = self.db.one("SELECT state FROM checkpoints WHERE task_id=?", (task_id,))
        state = (loads(cp["state"], {}) or {}) if cp else {}
        return bool(t["status"] == "failed" and (state.get("criteria_phase") or state.get("requirements_work"))
                    and (t.get("result") or {}).get("summary") in ("Model unavailable", "Acceptance criteria incomplete",
                                                                   "Requirements incomplete"))

    def skip(self, pid: int, key: str, *, user: Any, reason: str) -> None:
        """Skip a blocked TFS stage (e.g. no TFS yet). Recorded; other stage types cannot be skipped."""
        if not set(user.roles) & PIPELINE_DECIDERS:
            raise PipelineError("Only administrators, product owners, project managers or technical leads can skip.")
        if not reason.strip():
            raise PipelineError("A reason is required to skip a stage")
        with self._lock:
            p = self.get(pid)
            stage = next((s for s in p["stages"] if s["key"] == key), None)
            if stage is None or stage["type"] != "tfs_sync" or stage["status"] not in ("blocked", "failed"):
                raise PipelineError("Only a blocked or failed TFS sync stage can be skipped")
            self._set_stage(stage["id"], "skipped", message=f"Skipped by {user.username}: {reason}",
                            evidence={"skipped_by": user.username, "reason": reason})
            self._save_ctx(pid, p["context"], "running")
            self.audit.record(actor=user.username, action="pipeline.skip", project_id=p["project_id"],
                              target=f"pipeline:{pid}", details={"stage": key, "reason": reason})
        self.advance(pid)

    def run_skipped(self, pid: int, key: str, *, user: Any) -> None:
        """Do a skipped TFS row now. The other rows, and where the pipeline is, stay as they are; when it fails again
        the row goes back to skipped, so it cannot stop the pipeline."""
        if not set(user.roles) & PIPELINE_DECIDERS:
            raise PipelineError("Only administrators, product owners, project managers or technical leads can do this.")
        with self._lock:
            p = self.get(pid)
            stage = next((s for s in p["stages"] if s["key"] == key), None)
            if stage is None or stage["type"] != "tfs_sync" or stage["status"] != "skipped":
                raise PipelineError("Only a skipped TFS row can be run later")
            what = self._defs(p)[key]["what"]
            if what != "user_stories" and not p["context"]["tfs"].get("user_stories"):
                raise PipelineError("Run the row that creates the user stories in TFS first")
            if what == "test_plan" and not p["context"]["tfs"].get("test_cases"):
                raise PipelineError("Run the row that creates the test cases in TFS first")
            if not all((self._workspace(p) / ARTIFACTS[a]).is_file()
                       for a in (["user_stories"] if what == "user_stories" else ["user_stories", "test_cases"])):
                raise PipelineError("The stories or test cases of this row are not written yet")
            self.audit.record(actor=user.username, action="pipeline.run_skipped", project_id=p["project_id"],
                              target=f"pipeline:{pid}", details={"stage": key})
            if not self._run_tfs_sync(p, stage, self._defs(p)[key]):
                why = next(s for s in self.get(pid)["stages"] if s["key"] == key)["message"]
                self._set_stage(stage["id"], "skipped", message=f"Still skipped. {why}")
                raise PipelineError(why or "TFS did not accept the items")

    def pause(self, pid: int, *, user: Any) -> None:
        """Stop now and keep everything: running tasks stop after their current step and go on from there."""
        if not set(user.roles) & PIPELINE_DECIDERS:
            raise PipelineError("Only administrators, product owners, project managers or technical leads can pause.")
        with self._lock:
            p = self.get(pid)
            if p["status"] in ("completed", "cancelled", "paused"):
                raise PipelineError(f"A delivery that is {p['status']} cannot be paused")
            held = []
            for tid in self._own_tasks(p):
                try:
                    self.orch.control(tid, "pause", user.username)
                    held.append(tid)
                except OrchestratorError:
                    if self.orch.keep_paused(tid):  # it waits for the model server: it must not start by itself now
                        held.append(tid)
            p["context"]["paused"] = {"by": user.username, "at": now_iso(), "from": p["status"], "tasks": held}
            self._save_ctx(pid, p["context"], "paused")
        self.audit.record(actor=user.username, action="pipeline.pause", project_id=p["project_id"],
                          target=f"pipeline:{pid}", details={"tasks": held})

    def resume(self, pid: int, *, user: Any) -> None:
        if not set(user.roles) & PIPELINE_DECIDERS:
            raise PipelineError("Only administrators, product owners, project managers or technical leads can resume.")
        with self._lock:
            p = self.get(pid)
            if p["status"] != "paused":
                raise PipelineError("Only a paused delivery can be resumed")
            before = p["context"].pop("paused", {})
            self._save_ctx(pid, p["context"], before.get("from") or "running")
            for tid in before.get("tasks", []):
                self.orch.resume_paused(tid, user.username)
        self.audit.record(actor=user.username, action="pipeline.resume", project_id=p["project_id"],
                          target=f"pipeline:{pid}", details={"tasks": before.get("tasks", [])})
        self.advance(pid)

    def _own_tasks(self, p: dict[str, Any]) -> list[int]:
        """The tasks this delivery is waiting for."""
        out = []
        for s in p["stages"]:
            if s["status"] == "running":
                out += [t for t in [s["task_id"], *((s["evidence"] or {}).get("proposals") or {}).values()] if t]
        return out

    def cancel(self, pid: int, *, user: Any) -> None:
        if not set(user.roles) & PIPELINE_DECIDERS:
            raise PipelineError("Not allowed")
        p = self.get(pid)
        for tid in self._own_tasks(p):
            try:
                self.orch.control(tid, "cancel", user.username)
            except OrchestratorError:
                pass
        self._save_ctx(pid, p["context"], "cancelled")
        self.audit.record(actor=user.username, action="pipeline.cancel", project_id=p["project_id"],
                          target=f"pipeline:{pid}")

    # ------------------------------------------------------------------ change requests
    def change_requests(self, *, pipeline_id: int | None = None, project_id: int | None = None) -> list[dict[str, Any]]:
        if pipeline_id:
            return self.db.query("SELECT * FROM change_requests WHERE pipeline_id=? ORDER BY id", (pipeline_id,))
        if project_id:
            return self.db.query("SELECT * FROM change_requests WHERE project_id=? ORDER BY id", (project_id,))
        return self.db.query("SELECT * FROM change_requests ORDER BY id")

    def create_change_request(self, pid: int, *, title: str, prompt: str, user: Any) -> int:
        p = self.get(pid)
        if p["status"] == "cancelled":
            raise PipelineError("The pipeline is cancelled")
        if self.orch.project(p["project_id"])["execution_mode"] == "team":
            raise PipelineError(TEAM_WORKS)
        dev = next(s for s in p["stages"] if s["key"] == "development")
        if dev["status"] != "succeeded" and p["status"] != "completed":
            raise PipelineError("Change requests start once the first version is built. Until then, edit the"
                                " requirements or retry a stage with notes.")
        if not prompt.strip() or not title.strip():
            raise PipelineError("Title and description are required")
        now = now_iso()
        cur = self.db.execute("INSERT INTO change_requests (project_id, pipeline_id, title, prompt, status, created_by,"
                              " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                              (p["project_id"], pid, title.strip(), prompt.strip(), "analysing", user.username, now, now))
        cid = int(cur.lastrowid)
        tid = self.orch.create_task(
            project_id=p["project_id"], title=f"[CR-{cid}] Impact analysis: {title}", agent_id="change_impact",
            created_by=f"pipeline:{pid}", requires_approval=False,
            instructions=f"Change request CR-{cid} from {user.username}:\nTITLE: {title}\n{prompt}\n\nAnalyse the impact"
                         " on this application using search_code and read_file: affected requirements, user stories,"
                         " screens, code files, database objects, APIs, tests and TFS items; risks; effort; and the"
                         " exact implementation plan. Save it with save_artifact kind 'impact_analysis'.\n" + _RULES)
        self.db.execute("UPDATE change_requests SET impact_task_id=? WHERE id=?", (tid, cid))
        self.audit.record(actor=user.username, action="cr.create", project_id=p["project_id"], target=f"cr:{cid}",
                          details={"pipeline": pid, "title": title})
        return cid

    def advance_change_requests(self) -> None:
        for cr in self.db.query("SELECT * FROM change_requests WHERE status IN ('analysing','awaiting_approval')"):
            with self._lock:
                p = self.get(cr["pipeline_id"])
                ws = self._workspace(p)
                if cr["status"] == "analysing":
                    t = self.orch.task(cr["impact_task_id"])
                    if t["status"] in ("failed", "cancelled", "rejected", "blocked"):
                        self._cr(cr["id"], "failed", f"Impact analysis task #{t['id']} {t['status']}: {t.get('error')}")
                        continue
                    if t["status"] != "succeeded":
                        continue
                    src = ws / ARTIFACTS["impact_analysis"]
                    if not src.exists():
                        self._cr(cr["id"], "failed", "Impact analysis finished without saving the analysis")
                        continue
                    dest = ws / f"docs/aai/change_requests/CR-{cr['id']}-IMPACT.md"
                    shutil.copyfile(src, dest)
                    content = f"CR-{cr['id']}: {cr['title']}\n{cr['prompt']}\n\n" + dest.read_text(encoding="utf-8")
                    aid = self.approvals.request(project_id=p["project_id"], stage="change_request",
                                                 title=f"CR-{cr['id']}: {cr['title']} (impact analysis)",
                                                 artifact_ref=dest.relative_to(ws).as_posix(),
                                                 artifact_sha=hashlib.sha256(content.encode()).hexdigest(),
                                                 requested_by=f"pipeline:{p['id']}")
                    self.db.execute("UPDATE change_requests SET approval_id=? WHERE id=?", (aid, cr["id"]))
                    self._cr(cr["id"], "awaiting_approval", f"Impact analysis ready; waiting for developer approval #{aid}")
                else:
                    a = self.approvals.get(cr["approval_id"])
                    if a["status"] == "rejected":
                        self._cr(cr["id"], "rejected", "Rejected after impact analysis")
                    elif a["status"] == "approved":
                        ctx = p["context"]
                        ctx.setdefault("change_requests", []).append({"id": cr["id"], "title": cr["title"],
                                                                      "prompt": cr["prompt"]})
                        ctx["fix_cycles"] = 0
                        self._save_ctx(p["id"], ctx)
                        self._restart(p["id"], "development", actor="pipeline", reason=f"CR-{cr['id']} approved")
                        cycle = self.db.one("SELECT cycle FROM pipelines WHERE id=?", (p["id"],))["cycle"]
                        self.db.execute("UPDATE change_requests SET cycle=? WHERE id=?", (cycle, cr["id"]))
                        self._cr(cr["id"], "implementing", "Approved; development, review, deployment and all tests"
                                                           " run again")
            self.advance(cr["pipeline_id"])

    def _cr(self, cid: int, status: str, message: str) -> None:
        self.db.execute("UPDATE change_requests SET status=?, message=?, updated_at=? WHERE id=?",
                        (status, message, now_iso(), cid))
        row = self.db.one("SELECT project_id FROM change_requests WHERE id=?", (cid,))
        self.audit.record(actor="pipeline", actor_type="system", action=f"cr.{status}", project_id=row["project_id"],
                          target=f"cr:{cid}")

    def _complete_change_requests(self, p: dict[str, Any]) -> None:
        for cr in self.db.query("SELECT id FROM change_requests WHERE pipeline_id=? AND status='implementing'",
                                (p["id"],)):
            self._cr(cr["id"], "done", "Implemented, retested, accepted and released")

    # ------------------------------------------------------------------ background runner
    def start_runner(self, poll_seconds: float = 3.0) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()

        def loop() -> None:
            while not self._stop.is_set():
                try:
                    self.advance_all()
                except Exception:
                    traceback.print_exc()
                self._wake.wait(poll_seconds)
                self._wake.clear()

        self._thread = threading.Thread(target=loop, name="pipelines", daemon=True)
        self._thread.start()

    def stop_runner(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(10)
