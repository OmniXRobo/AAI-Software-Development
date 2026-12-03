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
import shutil
import threading
import traceback
from pathlib import Path
from typing import Any

from ..approvals.engine import ApprovalEngine
from ..integrations import deploy as deploy_mod
from ..integrations import tfs as tfs_mod
from ..integrations.connections import ConnectionError_, ConnectionStore
from ..orchestrator.engine import Orchestrator, OrchestratorError
from ..security.rbac import CONFIRMERS, PIPELINE_DECIDERS
from ..storage.db import Database, dumps, loads, now_iso
from .artifacts import ARTIFACTS, validate


class PipelineError(ValueError):
    pass


# Technology choices offered by the "technology" question. ``verify`` are the build/test commands that
# development must pass (the harness runs them; the executables must be installed on the PC).
TECH_OPTIONS: list[dict[str, Any]] = [
    {"id": "dotnet", "label": ".NET 8 (ASP.NET Core MVC / Razor, C#)", "language": "dotnet",
     "verify": [["dotnet", "build"], ["dotnet", "test"]]},
    {"id": "java", "label": "Java 17 (Spring Boot, Maven)", "language": "java", "verify": [["mvn", "-q", "verify"]]},
    {"id": "php", "label": "PHP 8 (Laravel, Composer)", "language": "php",
     "verify": [["composer", "install"], ["php", "artisan", "test"]]},
    {"id": "node", "label": "Node.js (React front end + Express API)", "language": "javascript",
     "verify": [["npm", "install"], ["npm", "test"]]},
    {"id": "python", "label": "Python (FastAPI + HTML front end)", "language": "python",
     "verify": [["python", "-m", "pytest", "-q"]]},
]

_RULES = ("Work only from the files in the workspace and the information in this task. Mark anything you"
          " assume as ASSUMPTION. Never invent data, results or test outcomes.")


def _stage(key: str, type_: str, title: str, **kw: Any) -> dict[str, Any]:
    return {"key": key, "type": type_, "title": title, **kw}


TEMPLATES: dict[str, list[dict[str, Any]]] = {
    "enterprise_application": [
        _stage("requirements", "agent", "Write the complete requirements specification", agent="business_requirements",
               artifact="requirements",
               instructions="Turn the user's request below into a complete, structured requirements specification"
                            " (purpose, users and roles, modules/screens, business rules, data, integrations,"
                            " non-functional requirements, open questions). Save it with save_artifact kind"
                            " 'requirements' (Markdown).\n\nUSER REQUEST:\n{request}"),
        _stage("approve_requirements", "approval", "Approve the requirements", approval_stage="requirements",
               artifacts=["requirements"]),
        _stage("user_stories", "agent", "Split into user stories with acceptance criteria",
               agent="business_requirements", artifact="user_stories",
               instructions="Read docs/aai/REQUIREMENTS.md and split it into user stories. Save them with save_artifact"
                            " kind 'user_stories' as a JSON array of {{id (e.g. US-001), title, as_a, i_want, so_that,"
                            " acceptance_criteria: [testable statements], priority (1-4)}}. Cover every requirement."),
        _stage("approve_stories", "approval", "Approve the user stories", approval_stage="requirements",
               artifacts=["user_stories"]),
        _stage("tfs_stories", "tfs_sync", "Create the user stories in TFS", what="user_stories"),
        _stage("test_design", "agent", "Write test cases and test data", agent="test_case_generation",
               artifact="test_cases",
               instructions="Read docs/aai/user_stories.json and docs/aai/REQUIREMENTS.md. Write test cases covering"
                            " every acceptance criterion, including negative cases and boundary values. Save them with"
                            " save_artifact kind 'test_cases' as a JSON array of {{id (TC-001), story_id, title, type"
                            " (functional|ui|api|integration|performance|security|regression), preconditions, steps:"
                            " [{{action, expected}}], test_data: {{field: value}} or [rows]}}. Every story needs at"
                            " least one test case."),
        _stage("approve_tests", "approval", "Approve the test cases and test data", approval_stage="test_cases",
               artifacts=["test_cases"]),
        _stage("tfs_tests", "tfs_sync", "Create the test cases in TFS", what="test_cases"),
        _stage("technology", "question", "Choose the technology for the application",
               question="Which technology and user interface should the application use?", options="tech"),
        _stage("ui_ux", "agent", "Design the screens (UI/UX)", agent="ui_ux_design", artifact="ui_ux_design",
               instructions="Technology: {technology_label}. UI preferences: {technology_notes}.\nRead the requirements"
                            " and user stories in docs/aai/. Design every screen: layout, fields, validation,"
                            " navigation, roles, English/Arabic (RTL) support, accessibility, and a stable data-testid"
                            " for every interactive element. Save it with save_artifact kind 'ui_ux_design'. You may"
                            " also add HTML prototypes under docs/aai/prototypes/."),
        _stage("development", "agent", "Build the application (compile, test, fix until green)",
               agent="autonomous_coding", verify="technology",
               instructions="Build the application in {technology_label} ({technology_notes}) in this workspace,"
                            " following docs/aai/REQUIREMENTS.md, docs/aai/user_stories.json, docs/aai/UI_UX_DESIGN.md"
                            " and docs/aai/test_cases.json. Use the data-testid values from the design. Write unit"
                            " tests for business rules. Run the build and tests yourself with run_command, read the"
                            " errors, fix and repeat until everything passes, then call finish. The task only"
                            " succeeds when these commands pass: {verify_text}.{change_text}{fix_text}"),
        _stage("code_review", "agent", "Independent code review", agent="code_review", artifact="review_report",
               instructions="Review the implementation against docs/aai/REQUIREMENTS.md and the user stories:"
                            " correctness, security (injection, authorisation, secrets), error handling,"
                            " maintainability and test coverage. Run the tests ({verify_text}) to confirm. Save the"
                            " review with save_artifact kind 'review_report': a verdict line 'VERDICT: PASS' or"
                            " 'VERDICT: FAIL', then the issues (severity, file, line, fix).",
               verdict=True, on_fail="development"),
        _stage("approve_test_deploy", "approval", "Approve deployment to the test server",
               approval_stage="test_deployment", artifacts=["@source"]),
        _stage("deploy_test", "deploy", "Deploy to the test server", environment="test"),
        _stage("system_test", "agent", "Automated functional, UI and API tests on the test server",
               agent="regression_testing", artifact="test_report", verify="technology", on_fail="development",
               instructions="The application is deployed on the test server at {test_url}. Implement automated"
                            " tests for docs/aai/test_cases.json (functional, UI and API) in the project's test"
                            " suite, pointing at {test_url}, run them with run_command and report REAL results only."
                            " Save the report with save_artifact kind 'test_report': a verdict line 'VERDICT: PASS'"
                            " or 'VERDICT: FAIL', then each test case id with PASS/FAIL and the evidence.{change_text}",
               verdict=True),
        _stage("performance", "load_test", "Performance test on the test server", on_fail="development"),
        _stage("manual_testing", "confirmation", "Manual testing sign-off by testers", confirm_as="manual_testing"),
        _stage("po_acceptance", "confirmation", "Product owner acceptance", confirm_as="po_acceptance"),
        _stage("approve_production", "approval", "Approve the production release",
               approval_stage="production_release", artifacts=["@source"]),
        _stage("deploy_production", "deploy", "Deploy to production", environment="production"),
        _stage("support_handover", "agent", "Production support runbook", agent="production_support",
               artifact="support_runbook",
               instructions="The application is live at {production_url}. Write the production support runbook from"
                            " the workspace: architecture summary, configuration, how to monitor, known issues, common"
                            " incidents with diagnosis steps, and the FAQ the support chat will answer. Save it with"
                            " save_artifact kind 'support_runbook'."),
    ],
}

SOURCE_SKIP = {".git", ".aai", "node_modules", "bin", "obj", "target", "dist", "build", "__pycache__", ".venv"}


def source_hash(root: Path) -> str:
    """SHA-256 over the workspace source (paths + contents), used to bind deployment approvals to code."""
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if p.is_file() and not (set(rel.parts) & SOURCE_SKIP):
            h.update(rel.as_posix().encode())
            h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


class _Ctx(dict):
    def __missing__(self, key: str) -> str:
        return ""


class PipelineEngine:
    def __init__(self, db: Database, *, orchestrator: Orchestrator, approvals: ApprovalEngine,
                 connections: ConnectionStore, audit: Any, max_fix_cycles: int = 3) -> None:
        self.db, self.orch, self.approvals, self.connections, self.audit = db, orchestrator, approvals, connections, audit
        self.max_fix_cycles = max_fix_cycles
        self.tfs_transport: Any = None  # tests only
        self.health_attempts = 5
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ creation / reads
    def start(self, *, project_id: int, request: str, created_by: str, template: str = "enterprise_application",
              title: str | None = None, options: dict[str, Any] | None = None) -> int:
        if template not in TEMPLATES:
            raise PipelineError(f"Unknown pipeline template '{template}'")
        if not request.strip():
            raise PipelineError("The request is empty")
        self.orch.project(project_id)
        active = self.db.one("SELECT id FROM pipelines WHERE project_id=? AND status NOT IN ('completed','cancelled')",
                             (project_id,))
        if active:
            raise PipelineError(f"Project already has an active pipeline (#{active['id']}). Use a change request.")
        opts = options or {}
        context = {"request": request.strip(), "options": opts, "tfs": {"user_stories": {}, "test_cases": {}},
                   "deployments": {}, "change_requests": [], "fix_notes": [], "fix_cycles": 0, "history": []}
        now = now_iso()
        cur = self.db.execute("INSERT INTO pipelines (project_id, template, title, request, status, context, created_by,"
                              " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                              (project_id, template, title or request.strip().split("\n")[0][:120], request.strip(),
                               "running", dumps(context), created_by, now, now))
        pid = int(cur.lastrowid)
        for i, st in enumerate(TEMPLATES[template]):
            self.db.execute("INSERT INTO pipeline_stages (pipeline_id, seq, key, type, title) VALUES (?,?,?,?,?)",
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
                s["options"] = [{k: o[k] for k in ("id", "label")} for o in TECH_OPTIONS] if d.get("options") == "tech" else []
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
            f = ws / ARTIFACTS[n]
            if not f.exists():
                raise PipelineError(f"Artifact {ARTIFACTS[n]} does not exist")
            parts.append(f.read_text(encoding="utf-8"))
            refs.append(ARTIFACTS[n])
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
        notes = ctx.get("fix_notes") or []
        fix_text = ""
        if notes:
            fix_text = "\n\nFAILURES TO FIX FROM LATER STAGES (most recent last):\n" + "\n".join(
                f"- [{n['stage']}] {n['detail'][:1500]}" for n in notes[-3:])
        values = _Ctx(request=ctx.get("request", ""), technology_label=tech.get("label", ""),
                      technology_notes=tech.get("notes") or "none given",
                      verify_text=" && ".join(" ".join(c) for c in verify) or "(none)",
                      test_url=ctx.get("deployments", {}).get("test", {}).get("url", "(not deployed)"),
                      production_url=ctx.get("deployments", {}).get("production", {}).get("url", "(not deployed)"),
                      change_text=change_text, fix_text=fix_text)
        return d.get("instructions", "").format_map(values) + "\n\n" + _RULES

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
            ctx.setdefault("fix_notes", []).append({"stage": stage["key"], "detail": detail})
            self._set_stage(stage["id"], "failed", message=detail)
            self._save_ctx(p["id"], ctx)
            self._restart(p["id"], target, actor="pipeline", reason=f"{stage['key']} failed: fix cycle"
                                                                     f" {ctx['fix_cycles']}")
            return
        self._set_stage(stage["id"], "failed", message=detail + ("" if not target else
                        f" (stopped after {self.max_fix_cycles} automatic fix cycles)"))
        self._save_ctx(p["id"], ctx, "needs_attention")

    # ------------------------------------------------------------------ main loop
    def advance_all(self) -> None:
        for r in self.db.query("SELECT id FROM pipelines WHERE status IN ('running','waiting')"):
            try:
                self.advance(r["id"])
            except Exception:
                traceback.print_exc()
        self.advance_change_requests()

    def advance(self, pid: int) -> str:
        with self._lock:
            for _ in range(100):  # walk forward while stages complete synchronously
                p = self.get(pid)
                if p["status"] in ("completed", "cancelled", "needs_attention", "paused"):
                    return p["status"]
                stage = next((s for s in p["stages"] if s["status"] not in ("succeeded", "skipped")), None)
                if stage is None:
                    self._save_ctx(pid, p["context"], "completed")
                    self.audit.record(actor="pipeline", actor_type="system", action="pipeline.completed",
                                      project_id=p["project_id"], target=f"pipeline:{pid}")
                    self._complete_change_requests(p)
                    return "completed"
                d = self._defs(p)[stage["key"]]
                if stage["status"] in ("failed", "blocked"):
                    self._save_ctx(pid, p["context"], "needs_attention")
                    return "needs_attention"
                progressed = getattr(self, f"_run_{stage['type']}")(p, stage, d)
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

    # ------------------------------------------------------------------ stage types
    def _run_agent(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        if stage["status"] == "pending":
            tid = self.orch.create_task(project_id=p["project_id"], title=f"[Pipeline #{p['id']}] {d['title']}",
                                        agent_id=d["agent"], instructions=self._fmt(p, d),
                                        verify_commands=self._verify(p, d), created_by=f"pipeline:{p['id']}",
                                        requires_approval=False, max_attempts=2)
            self._set_stage(stage["id"], "running", task_id=tid, attempts=stage["attempts"] + 1,
                            message=f"Task #{tid} queued for {d['agent']}")
            self._save_ctx(p["id"], p["context"], "running")
            return False
        task = self.orch.task(stage["task_id"])
        if task["status"] in ("queued", "running", "paused", "pause_requested", "waiting_approval", "cancel_requested"):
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
        if d.get("artifact"):
            f = self._workspace(p) / ARTIFACTS[d["artifact"]]
            if not f.exists():
                self._set_stage(stage["id"], "failed", evidence=evidence,
                                message=f"The agent finished without saving {ARTIFACTS[d['artifact']]}. Retry the stage.")
                return False
            content = f.read_text(encoding="utf-8")
            problems = validate(d["artifact"], content)
            if problems:
                self._set_stage(stage["id"], "failed", evidence=evidence, message="Invalid artifact: " + "; ".join(problems[:5]))
                return False
            evidence["artifact"] = ARTIFACTS[d["artifact"]]
            evidence["artifact_sha256"] = hashlib.sha256(content.encode()).hexdigest()
            if d.get("verdict"):
                verdict = next((ln.split(":", 1)[1].strip().upper() for ln in content.splitlines()
                                if ln.strip().upper().startswith("VERDICT:")), "")
                evidence["verdict"] = verdict or "MISSING"
                if verdict != "PASS":
                    self._set_stage(stage["id"], "running", evidence=evidence)
                    self._fail_or_fix(p, stage, d, f"{d['title']}: verdict {verdict or 'missing'}. See "
                                                   f"{ARTIFACTS[d['artifact']]}:\n{content[:1500]}")
                    return False
        self._set_stage(stage["id"], "succeeded", evidence=evidence, message=result.get("summary") or "done")
        return True

    def _run_approval(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        try:
            sha, ref = self._artifact_content(p, d["artifacts"])
        except PipelineError as e:
            self._set_stage(stage["id"], "failed", message=str(e))
            return False
        if stage["status"] == "pending" or not stage["approval_id"]:
            aid = self.approvals.request(project_id=p["project_id"], stage=d["approval_stage"],
                                         title=f"Pipeline #{p['id']}: {d['title']}", artifact_ref=ref,
                                         artifact_sha=sha, requested_by=f"pipeline:{p['id']}")
            self._set_stage(stage["id"], "waiting", approval_id=aid, message=f"Waiting for approval #{aid} ({ref})")
            return False
        a = self.approvals.get(stage["approval_id"])
        if a["artifact_hash"] != sha:
            self._set_stage(stage["id"], "pending", approval_id=None, message="Artifact changed; new approval needed")
            return True
        if a["status"] == "approved":
            self._set_stage(stage["id"], "succeeded", evidence={"approval_id": a["id"], "artifact_sha256": sha,
                                                                 "artifact": ref}, message="Approved")
            return True
        if a["status"] == "rejected":
            self._set_stage(stage["id"], "failed", message=f"Approval #{a['id']} rejected. Restart the previous stage"
                                                           " with your comments, or cancel.")
        return False

    def _run_question(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        if stage["status"] != "waiting":
            self._set_stage(stage["id"], "waiting", message=d["question"])
        return False

    def _run_confirmation(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        if stage["status"] != "waiting":
            self._set_stage(stage["id"], "waiting", message=f"Waiting for {', '.join(sorted(CONFIRMERS[d['confirm_as']]))}")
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
        created = 0
        try:
            items = json.loads((ws / ARTIFACTS[d["what"]]).read_text(encoding="utf-8"))
            for it in items:
                if it["id"] in mapping:
                    continue
                if d["what"] == "user_stories":
                    res = client.create_item(cfg.get("story_type", "User Story"), f"{it['id']} {it['title']}",
                                             description=f"<p><b>As a</b> {tfs_mod._esc(it['as_a'])}, <b>I want</b> "
                                                         f"{tfs_mod._esc(it['i_want'])} <b>so that</b> "
                                                         f"{tfs_mod._esc(it['so_that'])}.</p>",
                                             tags=f"AAI; pipeline-{p['id']}",
                                             fields={**common, "Microsoft.VSTS.Common.AcceptanceCriteria":
                                                     tfs_mod.html_list(it["acceptance_criteria"]),
                                                     **({"Microsoft.VSTS.Common.Priority": int(it["priority"])}
                                                        if str(it.get("priority", "")).isdigit() else {})})
                else:
                    story_tfs = ctx["tfs"].get("user_stories", {}).get(it["story_id"])
                    desc = (f"<p><b>Type:</b> {tfs_mod._esc(it.get('type', 'functional'))}</p>"
                            + (f"<p><b>Preconditions:</b> {tfs_mod._esc(it['preconditions'])}</p>"
                               if it.get("preconditions") else "")
                            + ("<p><b>Test data</b></p>" + tfs_mod.html_data(it["test_data"])
                               if it.get("test_data") else ""))
                    res = client.create_item(cfg.get("test_case_type", "Test Case"), f"{it['id']} {it['title']}",
                                             description=desc, tags=f"AAI; pipeline-{p['id']}",
                                             fields={**common, "Microsoft.VSTS.TCM.Steps":
                                                     tfs_mod.test_steps_xml(it["steps"])},
                                             relations=[("Microsoft.VSTS.Common.TestedBy-Reverse", story_tfs)]
                                             if story_tfs else None)
                mapping[it["id"]] = res["id"]
                created += 1
                self._save_ctx(p["id"], ctx)  # persist after each item: a retry never duplicates
        except (tfs_mod.TfsError, OSError, KeyError, ValueError) as e:
            self._save_ctx(p["id"], ctx)
            self._set_stage(stage["id"], "failed", message=f"TFS sync stopped after {created} new items: {e}. Retry"
                                                           " continues where it stopped.",
                            evidence={"created": created, "mapping": mapping})
            return False
        finally:
            client.close()
        self.audit.record(actor="pipeline", actor_type="system", action=f"tfs.sync_{d['what']}",
                          project_id=p["project_id"], target=f"pipeline:{p['id']}", details={"created": created})
        self._set_stage(stage["id"], "succeeded", evidence={"connection": conn["name"], "created": created,
                                                             "mapping": mapping},
                        message=f"{len(mapping)} {d['what'].replace('_', ' ')} in TFS ({created} created now)")
        return True

    def _run_deploy(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        env = d["environment"]
        targets = [c for c in self.connections.list(p["project_id"], "deploy_target")
                   if c["enabled"] and c["config"]["environment"] == env]
        targets.sort(key=lambda c: c["project_id"] is None)
        if not targets:
            self._set_stage(stage["id"], "blocked", message=f"No {env} deployment target is configured for this project."
                                                            " Add one on the Integration page, then retry.")
            return False
        conn = targets[0]
        self._set_stage(stage["id"], "running", message=f"Deploying with target '{conn['name']}'")
        result = deploy_mod.run_deployment(conn, self._workspace(p), self.connections.secret(conn["id"]),
                                           health_attempts=self.health_attempts)
        self.audit.record(actor="pipeline", actor_type="system", action=f"deploy.{env}", project_id=p["project_id"],
                          target=f"pipeline:{p['id']}", result="ok" if result["ok"] else "failed",
                          details={k: result[k] for k in ("target", "exit_code", "health")})
        ctx = p["context"]
        if not result["ok"]:
            detail = f"Deployment to {env} failed: exit {result['exit_code']}, {result['health']}\n{result['output'][-1500:]}"
            self._set_stage(stage["id"], "failed", message=detail, evidence=result)
            return False
        ctx.setdefault("deployments", {})[env] = {"url": conn["config"]["url"], "target": conn["name"], "at": now_iso()}
        self._save_ctx(p["id"], ctx)
        self._set_stage(stage["id"], "succeeded", evidence=result, message=f"Deployed to {conn['config']['url']}"
                                                                           f" ({result['health']})")
        return True

    def _run_load_test(self, p: dict[str, Any], stage: dict[str, Any], d: dict[str, Any]) -> bool:
        dep = p["context"].get("deployments", {}).get("test")
        if not dep:
            self._set_stage(stage["id"], "failed", message="Nothing is deployed on the test server")
            return False
        opts = {"requests": 200, "concurrency": 10, "p95_ms_max": 2000, "error_rate_max": 0.01, "paths": ["/"]}
        opts.update(p["context"].get("options", {}).get("performance", {}))
        self._set_stage(stage["id"], "running", message=f"Load testing {dep['url']}")
        res = deploy_mod.load_test(dep["url"], opts["paths"], requests=int(opts["requests"]),
                                   concurrency=int(opts["concurrency"]), p95_ms_max=float(opts["p95_ms_max"]),
                                   error_rate_max=float(opts["error_rate_max"]))
        if res["ok"]:
            self._set_stage(stage["id"], "succeeded", evidence=res,
                            message=f"p95 {res['p95_ms']} ms, errors {res['error_rate']:.1%}, {res['throughput_rps']} req/s")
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
               custom: dict[str, Any] | None = None) -> None:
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
            choice["notes"] = notes.strip()
            p["context"]["technology"] = choice
            self._save_ctx(pid, p["context"], "running")
            self.db.execute("UPDATE projects SET technology=? WHERE id=?",
                            (dumps({"language": choice["language"], "stack": choice["label"], "notes": notes}),
                             p["project_id"]))
            self._set_stage(stage["id"], "succeeded", evidence={"answer": choice, "by": user.username},
                            message=f"{choice['label']} — chosen by {user.username}")
            self.audit.record(actor=user.username, action="pipeline.answer", project_id=p["project_id"],
                              target=f"pipeline:{pid}", details={"stage": key, "answer": choice["label"]})
        self.advance(pid)

    def confirm(self, pid: int, key: str, *, user: Any, ok: bool, note: str = "") -> None:
        with self._lock:
            p, stage, d = self._waiting_stage(pid, key, "confirmation")
            allowed = CONFIRMERS[d["confirm_as"]]
            if not set(user.roles) & allowed:
                raise PipelineError(f"Only {', '.join(sorted(allowed))} can sign off '{d['title']}'.")
            self.audit.record(actor=user.username, action="pipeline.confirm", project_id=p["project_id"],
                              target=f"pipeline:{pid}", result="ok" if ok else "rejected",
                              details={"stage": key, "note": note})
            if ok:
                self._set_stage(stage["id"], "succeeded", evidence={"by": user.username, "note": note},
                                message=f"Confirmed by {user.username}" + (f": {note}" if note else ""))
            elif key == "manual_testing":
                # Defects found by testers go straight back to development, then every test runs again.
                p["context"].setdefault("fix_notes", []).append({"stage": key, "detail": f"Manual testing by"
                                                                 f" {user.username} found: {note}"})
                self._save_ctx(pid, p["context"])
                self._set_stage(stage["id"], "failed", message=f"Rejected by {user.username}: {note}")
                self._restart(pid, "development", actor=user.username, reason="manual testing defects")
            else:
                self._set_stage(stage["id"], "waiting", evidence={"rejected_by": user.username, "note": note},
                                message=f"Not accepted by {user.username}: {note}. Raise a change request.")
                return
        self.advance(pid)

    def _restart(self, pid: int, key: str, *, actor: str, reason: str) -> None:
        p = self.get(pid)
        stage = next((s for s in p["stages"] if s["key"] == key), None)
        if stage is None:
            raise PipelineError(f"Unknown stage '{key}'")
        ctx = p["context"]
        ctx.setdefault("history", []).append({
            "at": now_iso(), "by": actor, "reason": reason, "from": key,
            "stages": [{"key": s["key"], "status": s["status"], "task_id": s["task_id"], "message": s["message"]}
                       for s in p["stages"] if s["seq"] >= stage["seq"] and s["status"] != "pending"]})
        self.db.execute("UPDATE pipeline_stages SET status='pending', task_id=NULL, approval_id=NULL, message=NULL,"
                        " started_at=NULL, finished_at=NULL WHERE pipeline_id=? AND seq>=?", (pid, stage["seq"]))
        self.db.execute("UPDATE pipelines SET context=?, status='running', cycle=cycle+1, updated_at=? WHERE id=?",
                        (dumps(ctx), now_iso(), pid))
        self.audit.record(actor=actor, action="pipeline.restart", project_id=p["project_id"],
                          target=f"pipeline:{pid}", details={"from": key, "reason": reason})

    def retry(self, pid: int, key: str, *, user: Any, note: str = "") -> None:
        if not set(user.roles) & PIPELINE_DECIDERS:
            raise PipelineError("Only administrators, product owners, project managers or technical leads can retry.")
        with self._lock:
            if note:
                p = self.get(pid)
                p["context"].setdefault("fix_notes", []).append({"stage": key, "detail": f"{user.username}: {note}"})
                p["context"]["fix_cycles"] = 0
                self._save_ctx(pid, p["context"])
            self._restart(pid, key, actor=user.username, reason=note or "manual retry")
        self.advance(pid)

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

    def cancel(self, pid: int, *, user: Any) -> None:
        if not set(user.roles) & PIPELINE_DECIDERS:
            raise PipelineError("Not allowed")
        p = self.get(pid)
        for s in p["stages"]:
            if s["task_id"] and s["status"] == "running":
                try:
                    self.orch.control(s["task_id"], "cancel", user.username)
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
                self._stop.wait(poll_seconds)

        self._thread = threading.Thread(target=loop, name="pipelines", daemon=True)
        self._thread.start()

    def stop_runner(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(10)
