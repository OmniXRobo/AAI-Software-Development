"""Management, quality and reporting API routes (Command Center, scorecard, reports, security, defects, ...).

Kept apart from ``server.py`` so each group stays readable. Every route checks a permission and limits data to
the projects the signed-in user is assigned to (administrators see all).
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..generators.extras import LOADS
from ..pipeline import design_approval
from ..quality import performance as performance_tests


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    lang: str = "en"
    project_id: int | None = None


def register(app: FastAPI, f: Any, *, session: Callable[..., Any], need: Callable[[str], Any],
             check_project: Callable[..., None], visible_projects: Callable[..., list[dict[str, Any]]]) -> None:

    def scope(ctx: Any, project_id: int | None = None) -> list[int] | None:
        """The projects a page may show: the one chosen in its project list, else all this person may see."""
        if project_id is not None:
            check_project(ctx, project_id)
            return [project_id]
        if "administrator" in ctx.user.roles:
            return None
        return [p["id"] for p in visible_projects(ctx)]

    # --- Management AI Command Center (spec 20) --------------------------------------
    @app.post("/api/command/ask")
    def command_ask(body: AskIn, ctx: Any = Depends(need("management.view"))) -> dict[str, Any]:
        res = f.command.ask(body.question, user=ctx.user.username, project_ids=scope(ctx, body.project_id), lang=body.lang)
        f.audit.record(actor=ctx.user.username, action="command.ask", details={"intent": res["intent"],
                                                                                "mode": res["mode"]})
        return res

    @app.get("/api/command/history")
    def command_history(ctx: Any = Depends(need("management.view"))) -> list[dict[str, Any]]:
        return f.command.history(ctx.user.username)

    # --- Agent Performance Scorecard (spec 35) ----------------------------------------
    @app.get("/api/scorecard")
    def scorecard(group: str = "agent", days: int = 0, project_id: int | None = None,
                  ctx: Any = Depends(need("management.view"))) -> dict[str, Any]:
        if group not in ("agent", "model"):
            raise ValueError("group must be 'agent' or 'model'")
        since = ((datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="milliseconds")
                 if days > 0 else None)
        return {"group": group, "since": since, "rows": f.scorecard.compute(project_ids=scope(ctx, project_id), since=since,
                                                                             group=group)}

    register_reports(app, f, need=need, check_project=check_project, scope=scope)
    register_quality(app, f, need=need, check_project=check_project)
    register_enterprise(app, f, need=need, check_project=check_project, scope=scope)
    register_platform(app, f, need=need, check_project=check_project, scope=scope)


class ReportIn(BaseModel):
    kind: str
    format: str = "html"
    language: str = "en"
    project_id: int | None = None
    days: int = Field(7, ge=1, le=366)


class ReportScheduleIn(BaseModel):
    kind: str
    format: str = "pdf"
    language: str = "en"
    project_id: int | None = None
    frequency: str = "weekly"
    weekday: int | None = 0
    time_of_day: str = "08:00"
    recipients: list[str] = Field(default_factory=list, max_length=50)


def register_reports(app: FastAPI, f: Any, *, need: Callable[[str], Any], check_project: Callable[..., None],
                     scope: Callable[[Any], list[int] | None]) -> None:

    from ..reports.engine import FORMATS, FREQUENCIES, LANGS, ReportError

    @app.get("/api/reports")
    def reports(project_id: int | None = None, ctx: Any = Depends(need("management.view"))) -> dict[str, Any]:
        sc = scope(ctx)
        runs, schedules = f.reports.runs(sc), f.reports.schedules()
        if project_id is not None:  # what is about this project; a report about several names them all
            check_project(ctx, project_id)
            runs = [r for r in runs if project_id in (r["params"].get("projects") or [])]
            schedules = [s for s in schedules if s["project_id"] in (None, project_id)]
        return {"kinds": f.reports.kinds(), "formats": list(FORMATS), "languages": list(LANGS),
                "frequencies": list(FREQUENCIES), "runs": runs,
                "schedules": [s for s in schedules if sc is None or s["created_by"] == ctx.user.username
                              or (s["project_id"] is not None and s["project_id"] in sc)]}

    @app.post("/api/reports")
    def generate(body: ReportIn, ctx: Any = Depends(need("management.view"))) -> dict[str, Any]:
        ids = scope(ctx)
        if body.project_id is not None:
            check_project(ctx, body.project_id)
            ids = [body.project_id]
        try:
            return f.reports.generate(body.kind, body.format, body.language, project_ids=ids,
                                      actor=ctx.user.username, project_id=body.project_id, days=body.days)
        except ReportError:
            raise
        except Exception as e:  # e.g. no browser for PDF: the run is recorded as failed with the reason
            raise ValueError(f"Report failed: {e}") from None

    @app.get("/api/reports/{rid}/file")
    def report_file(rid: int, ctx: Any = Depends(need("management.view"))) -> Any:
        run = f.reports.run(rid)
        sc = scope(ctx)
        covered = run["params"].get("projects")
        if sc is not None and (covered is None or not set(covered) <= set(sc)):
            raise PermissionError("This report includes projects you are not assigned to.")
        path, mime, name = f.reports.file(rid)
        f.audit.record(actor=ctx.user.username, action="report.download", target=f"report:{rid}")
        return FileResponse(path, media_type=mime, filename=name)

    @app.post("/api/report-schedules")
    def new_schedule(body: ReportScheduleIn, ctx: Any = Depends(need("reports.manage"))) -> dict[str, Any]:
        if body.project_id is not None:
            check_project(ctx, body.project_id)
        return f.reports.create_schedule(kind=body.kind, fmt=body.format, lang=body.language, frequency=body.frequency,
                                         time_of_day=body.time_of_day, weekday=body.weekday,
                                         recipients=body.recipients, project_id=body.project_id,
                                         actor=ctx.user.username)

    def own(sid: int, ctx: Any) -> None:
        s = f.reports.schedule(sid)
        if "administrator" not in ctx.user.roles and s["created_by"] != ctx.user.username:
            raise PermissionError("Only the schedule's creator or an administrator can change it.")

    @app.patch("/api/report-schedules/{sid}")
    def toggle_schedule(sid: int, body: dict[str, Any], ctx: Any = Depends(need("reports.manage"))) -> dict[str, Any]:
        own(sid, ctx)
        f.reports.set_schedule_enabled(sid, bool(body.get("enabled")), ctx.user.username)
        return f.reports.schedule(sid)

    @app.delete("/api/report-schedules/{sid}")
    def delete_schedule(sid: int, ctx: Any = Depends(need("reports.manage"))) -> dict[str, Any]:
        own(sid, ctx)
        f.reports.delete_schedule(sid, ctx.user.username)
        return {"ok": True}

    @app.post("/api/report-schedules/{sid}/run")
    def run_schedule_now(sid: int, ctx: Any = Depends(need("reports.manage"))) -> dict[str, Any]:
        own(sid, ctx)
        res = f.reports.run_schedule(f.reports.schedule(sid))
        return {"run": res["run"], "email": res["email"], "refused": res["refused"]}


class TriageIn(BaseModel):
    status: str
    note: str = Field("", max_length=2000)


class DefectIn(BaseModel):
    title: str = Field(min_length=5, max_length=300)
    description: str = Field("", max_length=20000)
    severity: str = "medium"
    source: str = "manual"
    ref: str | None = Field(None, max_length=200)
    group_name: str | None = Field(None, max_length=120)


class DefectStatusIn(BaseModel):
    status: str
    note: str = Field("", max_length=2000)


def _observations(f: Any, pid: int, tools: tuple[str, ...], limit: int = 200) -> list[dict[str, Any]]:
    import json as _json
    rows = f.db.query("SELECT e.id, e.ts, e.data, t.id AS task_id, t.title, t.agent_id FROM task_events e JOIN tasks t"
                      " ON t.id=e.task_id WHERE t.project_id=? AND e.kind='observation' ORDER BY e.id DESC LIMIT 5000",
                      (pid,))
    out = []
    for r in rows:
        d = _json.loads(r["data"] or "{}")
        if d.get("tool") in tools:
            out.append({"ts": r["ts"], "task_id": r["task_id"], "title": r["title"], "agent_id": r["agent_id"],
                        "tool": d.get("tool"), "ok": d.get("ok"), "output": str(d.get("output", ""))[:3000],
                        "data": {k: v for k, v in (d.get("data") or {}).items() if not isinstance(v, (list, dict))}})
            if len(out) >= limit:
                break
    return out


def register_quality(app: FastAPI, f: Any, *, need: Callable[[str], Any], check_project: Callable[..., None]) -> None:
    import json as _json

    from ..quality.defects import DefectError

    # --- security testing ------------------------------------------------------------
    @app.get("/api/projects/{pid}/security")
    def security(pid: int, scan_id: int | None = None, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        scans = f.security.scans(pid)
        sel = next((s for s in scans if s["id"] == scan_id), scans[0] if scans else None)
        return {"tools": f.security.tools(), "scans": scans, "scan": sel,
                "findings": f.security.findings(sel["id"]) if sel else []}

    @app.post("/api/projects/{pid}/security/scan")
    def security_scan(pid: int, ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.security.scan(pid, actor=ctx.user.username)

    @app.post("/api/security/findings/{fid}/triage")
    def triage(fid: int, body: TriageIn, ctx: Any = Depends(need("security.triage"))) -> dict[str, Any]:
        check_project(ctx, f.security.finding(fid)["project_id"])
        return f.security.triage(fid, body.status, body.note, ctx.user.username)

    @app.post("/api/security/findings/{fid}/defect")
    def finding_defect(fid: int, ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        fd = f.security.finding(fid)
        check_project(ctx, fd["project_id"])
        return f.defects.from_finding(fd, ctx.user.username)

    # --- defects -------------------------------------------------------------------------
    @app.get("/api/projects/{pid}/defects")
    def defects(pid: int, status: str | None = None, ctx: Any = Depends(need("project.read"))) -> list[dict[str, Any]]:
        check_project(ctx, pid)
        return f.access.filter(ctx.user, "defects", f.defects.list(pid, status))

    @app.post("/api/projects/{pid}/defects")
    def new_defect(pid: int, body: DefectIn, ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        check_project(ctx, pid)
        try:
            return f.defects.create(pid, title=body.title, description=body.description, severity=body.severity,
                                    source=body.source, ref=body.ref, actor=ctx.user.username,
                                    group_name=body.group_name)
        except DefectError as e:
            raise ValueError(str(e)) from None

    @app.post("/api/defects/{did}/status")
    def defect_status(did: int, body: DefectStatusIn, ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        d = f.defects.get(did)
        check_project(ctx, d["project_id"])
        f.access.check(ctx.user, "defects", d)
        if body.status == "verified" and not ({"qa_engineer", "qa_lead", "administrator"} & set(ctx.user.roles)):
            raise PermissionError("Only QA engineers and QA leads confirm that a fix works.")
        return f.teams.person_defect(did, body.status, body.note, ctx.user)

    @app.post("/api/defects/{did}/fix")
    def defect_fix(did: int, ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        d = f.defects.get(did)
        check_project(ctx, d["project_id"])
        f.access.check(ctx.user, "defects", d)
        team = f.teams.of_project(d["project_id"])
        if team and team["status"] in ("starting", "running", "paused"):
            raise ValueError("The project manager of the AI team gives every open defect to a developer. No other task is needed.")
        return f.defects.create_fix_task(did, ctx.user.username)

    # --- testing, performance and deployments (evidence already recorded by tasks and pipelines) ----
    @app.get("/api/projects/{pid}/testing")
    def testing(pid: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        rows = f.db.query("SELECT e.ts, e.data, t.id AS task_id, t.title, t.agent_id FROM task_events e JOIN tasks t ON"
                          " t.id=e.task_id WHERE t.project_id=? AND e.kind='verification' ORDER BY e.id DESC LIMIT 300",
                          (pid,))
        runs = []
        for r in rows:
            res = _json.loads(r["data"] or "{}").get("results", [])
            runs.append({"ts": r["ts"], "task_id": r["task_id"], "title": r["title"], "agent_id": r["agent_id"],
                         "ok": bool(res) and all(x.get("ok") for x in res),
                         "commands": [{"argv": " ".join(x.get("argv", [])), "ok": x.get("ok"),
                                       "exit_code": x.get("exit_code"), "output": (x.get("output") or "")[-1500:]}
                                      for x in res]})
        stages = f.db.query("SELECT s.key, s.title, s.status, s.finished_at, p.id AS pipeline_id, p.title AS ptitle FROM"
                            " pipeline_stages s JOIN pipelines p ON p.id=s.pipeline_id WHERE p.project_id=? AND (s.key"
                            " LIKE '%test%' OR s.type='confirmation') ORDER BY s.id DESC LIMIT 100", (pid,))
        return {"runs": runs, "stages": stages,
                "passed": sum(1 for r in runs if r["ok"]), "failed": sum(1 for r in runs if not r["ok"])}

    @app.get("/api/projects/{pid}/performance")
    def performance(pid: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        stages = f.db.query("SELECT s.title, s.status, s.finished_at, s.evidence, p.id AS pipeline_id FROM pipeline_stages"
                            " s JOIN pipelines p ON p.id=s.pipeline_id WHERE p.project_id=? AND s.key LIKE"
                            " '%performance%' ORDER BY s.id DESC LIMIT 50", (pid,))
        ws, target = f.orchestrator.workspace(pid), _test_url(pid)
        return {"runs": _observations(f, pid, ("load_test_run", "jmeter_run", "k6_run")), "stages": stages, "tests": performance_tests.history(ws),
                "kinds": [{"id": k, "question": v[0], "seconds": performance_tests.SECONDS[k]} for k, v in LOADS.items()], "running": testing_now.get(pid),
                "not_possible": performance_tests.possible(ws, target) if target else "No test server is running this application yet."}

    testing_now: dict[int, dict[str, Any]] = {}

    def _test_url(pid: int) -> str | None:
        row = f.db.one("SELECT context FROM pipelines WHERE project_id=? ORDER BY id DESC LIMIT 1", (pid,))
        return ((_json.loads(row["context"] or "{}").get("deployments") or {}).get("test") or {}).get("url") if row else None

    @app.post("/api/projects/{pid}/performance/run")
    def performance_run(pid: int, body: LoadTestIn, ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        """A load, stress, spike or endurance test with JMeter on the test server, in the background."""
        check_project(ctx, pid)
        ws, target = f.orchestrator.workspace(pid), _test_url(pid)
        why = performance_tests.possible(ws, target) if target else "No test server is running this application yet."
        if why:
            raise HTTPException(409, why)
        if any(not t.get("ended") for t in testing_now.values()):
            raise HTTPException(409, "A performance test is running. Two at the same time would measure each other.")
        testing_now[pid] = {"kind": body.kind, "by": ctx.user.username, "ended": False, "error": ""}

        def work() -> None:
            error, res = "", None
            try:
                res = performance_tests.run(ws, target, body.kind)
            except Exception as e:  # noqa: BLE001 - the page shows it
                error = str(e)[:1000]
            f.audit.record(actor=ctx.user.username, action="loadtest.run", project_id=pid, target=target, result="failed" if res is None or not res["ok"] else "ok",
                           details={"kind": body.kind, "error": error, **({k: res[k] for k in ("requests", "p95_ms", "error_rate")} if res else {})})
            testing_now[pid] |= {"ended": True, "error": error}
        threading.Thread(target=work, daemon=True, name=f"performance-{pid}").start()
        return {"started": True}

    @app.get("/api/projects/{pid}/performance/reports/{name}")
    def performance_report(pid: int, name: str, ctx: Any = Depends(need("project.read"))) -> Any:
        """The figures (JSON) or every single request (JTL) of one test."""
        check_project(ctx, pid)
        folder = (f.orchestrator.workspace(pid) / performance_tests.REPORTS).resolve()
        if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[a-z0-9-]{1,40}\.(json|jtl)", name) or (folder / name).resolve().parent != folder or not (folder / name).is_file():
            raise HTTPException(404, "There is no such report.")
        return FileResponse(folder / name, media_type="application/octet-stream", filename=name)

    @app.get("/api/projects/{pid}/deployments")
    def deployments(pid: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        stages = f.db.query("SELECT s.key, s.title, s.status, s.started_at, s.finished_at, s.evidence, s.message,"
                            " p.id AS pipeline_id, p.title AS ptitle FROM pipeline_stages s JOIN pipelines p ON"
                            " p.id=s.pipeline_id WHERE p.project_id=? AND s.type='deploy' ORDER BY s.id DESC LIMIT 100",
                            (pid,))
        for s in stages:
            s["evidence"] = _json.loads(s["evidence"] or "{}")
        return {"pipeline": stages, "agent_runs": _observations(f, pid, ("deploy_run", "deploy_health_check",
                                                                         "ci_trigger_build", "ci_build_status"))}


class LoadTestIn(BaseModel):
    kind: Literal["load", "stress", "spike", "endurance"] = "load"


class GitCommitIn(BaseModel):
    message: str = Field(min_length=5, max_length=2000)


class GitBranchIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    start: str | None = Field(None, max_length=100)


class GitMergeIn(BaseModel):
    source: str = Field(min_length=1, max_length=100)
    target: str = Field(min_length=1, max_length=100)
    approval_id: int | None = None


class GitRefIn(BaseModel):
    sha: str = Field(min_length=7, max_length=40)


class GitPushIn(BaseModel):
    remote: str = "origin"
    branch: str


class AppIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    project_id: int | None = None
    data: dict[str, Any] = {}


class AppDepIn(BaseModel):
    to_app: int
    kind: str
    description: str = Field("", max_length=2000)
    evidence: str = Field("", max_length=4000)
    verified: bool = False


class CITriggerIn(BaseModel):
    job: str = Field(min_length=1, max_length=200)
    params: dict[str, str] = {}


STAGE_PAGES: dict[str, dict[str, Any]] = {
    "requirements": {"globs": ["docs/aai/REQUIREMENTS.md", "docs/aai/user_stories.json", "docs/aai/test_cases.json",
                               "docs/requirements/**/*"], "agents": ["business_requirements", "product_planning",
                                                                     "test_case_generation"]},
    "reverse": {"globs": ["docs/aai/reverse/**/*", "docs/aai/REVERSE_ENGINEERING*.md", "docs/aai/LEGACY*.md"],
                "agents": ["reverse_engineering", "legacy_discovery", "business_rules_discovery"]},
    "modernization": {"globs": ["docs/aai/modernization/**/*", "docs/aai/MODERNIZATION*.md",
                                "docs/aai/change_requests/**/*"], "agents": ["modernization_advisory", "change_impact"]},
    "masterdata": {"globs": ["docs/aai/master_data/**/*", "docs/aai/DATA_MATRIX*.md", "docs/aai/data/**/*"],
                   "agents": ["data_matrix", "data_migration", "database_development"]},
    "architecture": {"globs": ["docs/aai/ARCHITECTURE*.md", "docs/aai/architecture/**/*", "docs/architecture/**/*"],
                     "agents": ["enterprise_architecture", "cross_app_dependency", "technology_selection"]},
    "uiux": {"globs": ["docs/aai/UI_UX_DESIGN.md", "docs/aai/ui/**/*", "docs/ui/**/*"], "agents": ["ui_ux_design",
                                                                                                 "frontend_development"]},
}


def register_enterprise(app: FastAPI, f: Any, *, need: Callable[[str], Any], check_project: Callable[..., None],
                        scope: Callable[[Any], list[int] | None]) -> None:
    from ..integrations import ci as ci_mod
    from ..integrations.git import GitError

    def git(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except GitError as e:
            raise ValueError(str(e)) from None

    # --- source control ----------------------------------------------------------------
    @app.get("/api/projects/{pid}/git")
    def git_overview(pid: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return git(lambda: f.git.overview(pid))

    @app.get("/api/projects/{pid}/git/diff")
    def git_diff(pid: int, ref: str | None = None, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"diff": git(lambda: f.git.diff(pid, ref))}

    @app.post("/api/projects/{pid}/git/init")
    def git_init(pid: int, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return git(lambda: f.git.init(pid, ctx.user.username))

    @app.post("/api/projects/{pid}/git/commit")
    def git_commit(pid: int, body: GitCommitIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return git(lambda: f.git.commit(pid, body.message, ctx.user.username))

    @app.post("/api/projects/{pid}/git/branch")
    def git_branch(pid: int, body: GitBranchIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return git(lambda: f.git.create_branch(pid, body.name, body.start, ctx.user.username))

    @app.post("/api/projects/{pid}/git/switch")
    def git_switch(pid: int, body: GitBranchIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return git(lambda: f.git.switch(pid, body.name, ctx.user.username))

    @app.post("/api/projects/{pid}/git/merge-request")
    def git_merge_request(pid: int, body: GitMergeIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return git(lambda: f.git.request_merge(pid, body.source, body.target, ctx.user.username))

    @app.post("/api/projects/{pid}/git/merge")
    def git_merge(pid: int, body: GitMergeIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return git(lambda: f.git.merge(pid, body.source, body.target, ctx.user.username, body.approval_id))

    @app.post("/api/projects/{pid}/git/revert")
    def git_revert(pid: int, body: GitRefIn, ctx: Any = Depends(need("task.control"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return git(lambda: f.git.revert(pid, body.sha, ctx.user.username))

    @app.post("/api/projects/{pid}/git/push")
    def git_push(pid: int, body: GitPushIn, ctx: Any = Depends(need("integrations.manage"))) -> dict[str, Any]:
        check_project(ctx, pid)
        if f.git.is_protected(body.branch) and not ({"technical_lead", "release_manager", "administrator"}
                                                     & set(ctx.user.roles)):
            raise PermissionError("Only a technical lead or release manager pushes a protected branch.")
        return git(lambda: f.git.push(pid, body.remote, body.branch, ctx.user.username))

    # --- CI/CD --------------------------------------------------------------------------
    def ci_conns(ctx: Any, project_id: int | None = None) -> list[dict[str, Any]]:
        sc = scope(ctx, project_id)
        return [c for c in f.connections.list(kind="ci_server")
                if c["enabled"] and (sc is None or c["project_id"] is None or c["project_id"] in sc)]

    def ci_client(ctx: Any, cid: int) -> Any:
        conn = next((c for c in ci_conns(ctx) if c["id"] == cid), None)
        if conn is None:
            raise PermissionError("Unknown CI connection or not one of your projects")
        return ci_mod.CIClient(conn["config"], f.connections.secret(cid)), conn

    @app.get("/api/cicd")
    def cicd(project_id: int | None = None, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        out = []
        for conn in ci_conns(ctx, project_id):
            item = {"id": conn["id"], "name": conn["name"], "type": conn["config"]["type"], "url": conn["config"]["url"],
                    "allow_trigger": conn["config"].get("allow_trigger", False), "project_id": conn["project_id"]}
            c = ci_mod.CIClient(conn["config"], f.connections.secret(conn["id"]))
            try:
                item["jobs"] = c.jobs()
            except Exception as e:  # unreachable server: shown, not hidden
                item["error"] = f"{type(e).__name__}: {str(e)[:300]}"
            finally:
                c.close()
            out.append(item)
        sc = scope(ctx, project_id)
        return {"servers": out, "targets": [{"name": c["name"], "environment": c["config"].get("environment"),
                                             "url": c["config"].get("url")}
                                            for c in f.connections.list(kind="deploy_target") if c["enabled"]
                                            and (sc is None or c["project_id"] is None or c["project_id"] in sc)]}

    @app.post("/api/cicd/{cid}/trigger")
    def cicd_trigger(cid: int, body: CITriggerIn, ctx: Any = Depends(need("task.control"))) -> dict[str, Any]:
        c, conn = ci_client(ctx, cid)
        try:
            res = c.trigger(body.job, body.params)
        except ci_mod.CIError as e:
            raise ValueError(str(e)) from None
        finally:
            c.close()
        f.audit.record(actor=ctx.user.username, action="ci.trigger", target=f"ci:{conn['name']}/{body.job}",
                       details={"build": res.get("build")})
        return res

    @app.get("/api/cicd/{cid}/builds/{job}/{build}")
    def cicd_build(cid: int, job: str, build: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        c, _ = ci_client(ctx, cid)
        try:
            return {"status": c.status(job, build), "log": c.log(job, build)}
        except ci_mod.CIError as e:
            raise ValueError(str(e)) from None
        finally:
            c.close()

    # --- application catalogue -------------------------------------------------------------
    def can_see_app(ctx: Any, a: dict[str, Any]) -> None:
        sc = scope(ctx)
        if sc is not None and a["project_id"] not in sc:
            raise PermissionError("This application belongs to a project you are not assigned to.")

    @app.get("/api/applications")
    def applications(project_id: int | None = None, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        sc = scope(ctx, project_id)
        from ..enterprise.catalog import DEP_KINDS, FIELDS, MOD_STATUS
        return {"apps": f.app_catalog.list(sc), "graph": f.app_catalog.enterprise_view(sc), "fields": FIELDS,
                "dependency_kinds": DEP_KINDS, "modernization_statuses": [m for m in MOD_STATUS if m]}

    @app.get("/api/applications/{aid}")
    def application(aid: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        a = f.app_catalog.get(aid)
        can_see_app(ctx, a)
        return a

    @app.post("/api/applications")
    def new_application(body: AppIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        if body.project_id is not None:
            check_project(ctx, body.project_id)
        elif "administrator" not in ctx.user.roles and not {"technical_lead", "product_owner"} & set(ctx.user.roles):
            raise PermissionError("Only administrators, technical leads and product owners add applications that"
                                  " are not AAI projects.")
        return f.app_catalog.upsert(name=body.name, data=body.data, actor=ctx.user.username,
                                    project_id=body.project_id)

    @app.patch("/api/applications/{aid}")
    def edit_application(aid: int, body: AppIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        a = f.app_catalog.get(aid)
        can_see_app(ctx, a)
        return f.app_catalog.upsert(name=body.name, data=body.data, actor=ctx.user.username, app_id=aid)

    @app.post("/api/applications/{aid}/dependencies")
    def add_dep(aid: int, body: AppDepIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        can_see_app(ctx, f.app_catalog.get(aid))
        can_see_app(ctx, f.app_catalog.get(body.to_app))
        return f.app_catalog.add_dependency(aid, body.to_app, kind=body.kind, description=body.description,
                                            evidence=body.evidence, verified=body.verified, actor=ctx.user.username)

    @app.delete("/api/app-dependencies/{did}")
    def del_dep(did: int, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        d = f.db.one("SELECT * FROM app_dependencies WHERE id=?", (did,))
        if not d:
            raise ValueError("Unknown dependency")
        can_see_app(ctx, f.app_catalog.get(d["from_app"]))
        f.app_catalog.remove_dependency(did, ctx.user.username)
        return {"ok": True}

    # --- knowledge graph -------------------------------------------------------------------
    @app.get("/api/projects/{pid}/graph")
    def graph(pid: int, focus: str | None = None, depth: int = 1,
              ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.graph.neighbourhood(pid, focus, max(1, min(depth, 3)))

    @app.get("/api/projects/{pid}/graph/find")
    def graph_find(pid: int, q: str, ctx: Any = Depends(need("project.read"))) -> list[dict[str, Any]]:
        check_project(ctx, pid)
        return f.graph.find(pid, q)

    @app.get("/api/projects/{pid}/graph/impact")
    def graph_impact(pid: int, item: str, depth: int = 3, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.graph.impact(pid, item, max(1, min(depth, 5)))

    # Read-only studio: existing approved files are never altered by browsing or export.
    @app.get("/api/projects/{pid}/design-studio")
    def design_studio(pid: int, ctx: Any = Depends(need("project.read"))):
        import re
        from ..pipeline.artifacts import MOCKUP_NAME, placeholder, quality_checks
        check_project(ctx, pid)
        ws = f.orchestrator.workspace(pid).resolve()
        base = ws / "docs/aai"
        groups = [("current", base)]
        drafts = base / "design_drafts"
        if drafts.is_dir():
            groups += [(d.name, d) for d in sorted(drafts.iterdir()) if d.is_dir() and d.name.isdigit()]
        screens = []
        documents = []
        for group, folder in groups:
            document = folder / "UI_UX_DESIGN.md"
            if document.is_file() and document.resolve().is_relative_to(ws) and document.stat().st_size <= 400000:
                note = document.read_text(encoding="utf-8", errors="replace")
                documents.append({"group": group, "valid": bool(note.strip()) and not placeholder(note)})

            for fp in sorted((folder / "mockups").glob("*.html"))[:200]:
                if not fp.resolve().is_relative_to(ws) or not MOCKUP_NAME.fullmatch(fp.stem):
                    continue
                html = fp.read_text(encoding="utf-8", errors="replace")
                versions = []
                hist = base / "design_history" / group / "mockup" / fp.stem
                if hist.is_dir():
                    versions = [v.stem for v in sorted(hist.glob("*.txt")) if len(v.stem) == 64 and v.resolve().is_relative_to(ws)]
                checks = list(quality_checks(html))
                if 'id="aai-v111"' not in html and re.search(r"(?:max-width|width)\s*:\s*(?:[12][0-9]{2}|3[0-9]{2}|4[0-7][0-9])px", html, re.I):
                    checks.append("Review narrow fixed-width layout")
                if not re.search(r"<meta\b[^>]*name=[\"']viewport", html, re.I):
                    checks.append("Missing responsive viewport")
                if re.search(r"statistic|analytic|dashboard|report", fp.stem, re.I) and not re.search(r"<table\b|<svg\b|<canvas\b|data-chart", html, re.I):
                    checks.append("Analytics screen has no visible results table or chart; review requirements")
                if not re.search(r"<nav\b|aai-shell|<aside\b", html, re.I):
                    checks.append("No application shell or navigation detected")
                screens.append({"name": fp.stem, "group": group, "quality": checks, "versions": versions})
        doc = base / "UI_UX_DESIGN.md"
        warning = not doc.is_file() or not doc.resolve().is_relative_to(ws) or placeholder(doc.read_text(encoding="utf-8", errors="replace"))
        progress = []
        active_design = False
        for task in f.db.query("SELECT id,status FROM tasks WHERE project_id=? AND agent_id='ui_ux_design' ORDER BY id DESC LIMIT 20", (pid,)):
            active_design = active_design or task["status"] in ("queued", "running", "paused", "waiting_approval")
            event = f.db.one("SELECT data FROM task_events WHERE task_id=? AND kind='design_progress' ORDER BY id DESC LIMIT 1", (task["id"],))
            if event:
                record = {"task_id":task["id"], "status":task["status"], **json.loads(event["data"])}
                for kind in ("design_mode", "design_screen_started", "design_model_result", "design_request", "design_incomplete", "design_words"):
                    latest = f.db.one("SELECT data FROM task_events WHERE task_id=? AND kind=? ORDER BY id DESC LIMIT 1", (task["id"], kind))
                    if latest:
                        record[kind] = json.loads(latest["data"])
                progress.append(record)
        done = {str(p["task_id"]) for p in progress if p["status"] == "succeeded"}
        return {"screens": screens, "document_warning": warning, "progress": progress, "documents": documents, "active_design": active_design,
                "approvable": [g for g, _ in groups if g in done and design_approval.ready(ws, g)], "approved": design_approval.current(ws),
                "first": design_approval.waiting(f.pipelines, pid)}

    @app.post("/api/projects/{pid}/design-studio/{draft}/approve")
    def approve_design_draft(pid: int, draft: int, ctx: Any = Depends(need("approval.decide"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return design_approval.approve(f.pipelines, pid, draft, ctx.user)

    @app.post("/api/projects/{pid}/design-studio/{task}/first-screen")
    def decide_first_screen(pid: int, task: int, body: dict[str, Any], ctx: Any = Depends(need("approval.decide"))) -> dict[str, Any]:
        """{"changes": "..."} asks for another first screen; without changes it is approved and the others are made like it."""
        check_project(ctx, pid)
        return design_approval.decide_master(f.pipelines, pid, task, ctx.user, str(body.get("changes") or ""))

    @app.get("/api/projects/{pid}/design-studio/{group}.pdf")
    def studio_pdf(pid: int, group: str, language: str = "both", ctx: Any = Depends(need("project.read"))) -> Response:
        """Every screen of the current design or of one draft: a page for each, the English one before the Arabic one."""
        import re
        from fastapi import HTTPException
        from ..pipeline.artifacts import MOCKUP_NAME
        from ..reports.pdf import PdfError, screens_to_pdf
        check_project(ctx, pid)
        if group != "current" and not re.fullmatch(r"[0-9]{1,15}", group):
            raise HTTPException(404, "Unknown design")
        ws = f.orchestrator.workspace(pid).resolve()
        folder = ws / "docs/aai" if group == "current" else ws / "docs/aai/design_drafts" / group
        names = {fp.stem: fp for fp in (folder / "mockups").glob("*.html") if MOCKUP_NAME.fullmatch(fp.stem) and fp.resolve().is_relative_to(ws) and fp.stat().st_size <= 300000}
        single = {n.removesuffix("-ar") if n.removesuffix("-ar") in names else n for n in names}
        chosen = [n for s in sorted(single) for n in ((s, s + "-ar") if language == "both" else (s + "-ar" if s + "-ar" in names else s,) if language == "ar" else (s,)) if n in names][:400]
        if not chosen:
            raise HTTPException(404, "This design has no screens")
        project = f.orchestrator.project(pid)["name"]
        label = "Approved design" if group == "current" else f"Design draft #{group}"
        try:
            pdf = screens_to_pdf(f"{project} · {label}", [(n, names[n].read_text(encoding="utf-8", errors="replace")) for n in chosen])
        except PdfError as e:
            raise HTTPException(503, f"The PDF needs Microsoft Edge or Chrome on the AAI computer. {e}"[:500]) from None
        return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="design-{group}.pdf"', "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @app.get("/api/projects/{pid}/design-document/{group}")
    def studio_document(pid: int, group: str, ctx: Any = Depends(need("project.read"))):
        import re
        from fastapi import HTTPException
        check_project(ctx, pid)
        if group != "current" and not re.fullmatch(r"[0-9]{1,15}", group):
            raise HTTPException(404, "Unknown design")
        ws = f.orchestrator.workspace(pid).resolve()
        base = ws / "docs/aai"
        folder = base if group == "current" else base / "design_drafts" / group
        fp = folder / "UI_UX_DESIGN.md"
        if not fp.is_file() or not fp.resolve().is_relative_to(ws) or fp.stat().st_size > 400000:
            raise HTTPException(404, "Design document unavailable")
        return {"group": group, "content": fp.read_text(encoding="utf-8", errors="replace")}

    @app.get("/api/projects/{pid}/design-studio/{group}/{name}")
    def studio_screen(pid: int, group: str, name: str, format: str = "preview", revision: str = "",
                      width: int = 1280, language: str = "en", ctx: Any = Depends(need("project.read"))):
        import re
        from fastapi import HTTPException
        from ..pipeline.artifacts import MOCKUP_NAME
        check_project(ctx, pid)
        if not MOCKUP_NAME.fullmatch(name) or (group != "current" and not re.fullmatch(r"[0-9]{1,15}", group)):
            raise HTTPException(404, "Unknown screen")
        ws = f.orchestrator.workspace(pid).resolve()
        base = ws / "docs/aai"
        folder = base if group == "current" else base / "design_drafts" / group
        fp = folder / "mockups" / (name + ".html")
        if revision:
            if not re.fullmatch(r"[a-f0-9]{64}", revision):
                raise HTTPException(404, "Unknown revision")
            fp = base / "design_history" / group / "mockup" / name / (revision + ".txt")
        if not fp.is_file() or not fp.resolve().is_relative_to(ws) or fp.stat().st_size > 300000:
            raise HTTPException(404, "Unknown screen")
        data = fp.read_bytes()
        headers = {"X-AAI-Preview": "1", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; form-action 'none'; base-uri 'none'; sandbox",
                   "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        if format == "png":
            from ..reports.pdf import html_to_pngs
            try:
                png = html_to_pngs([data.decode("utf-8")], width=max(320, min(width, 1600)), height=900)[0]
            except Exception:
                raise HTTPException(503, "PNG requires the existing local Playwright and Edge/Chrome renderer.") from None
            return Response(png, media_type="image/png", headers={"Content-Disposition": f'attachment; filename="{name}.png"'})
        if format == "interactive":
            # Only this server-owned script may execute. Generated HTML stays untrusted.
            import secrets
            nonce = secrets.token_urlsafe(24)
            script = "(() => {\nconst send=(type,value)=>parent.postMessage({aaiPreview: true,type,value},'*');\nconst toggle=document.querySelector('.aai-language input');\nfunction language(ar){document.documentElement.lang=ar?'ar':'en';document.documentElement.dir=ar?'rtl':'ltr';if(toggle)toggle.checked=ar;document.querySelectorAll('option').forEach(o=>{if(!o.dataset.aaiOriginal)o.dataset.aaiOriginal=o.textContent;const parts=o.dataset.aaiOriginal.split(' / ');if(parts.length===2){if(!o.hasAttribute('value'))o.value=o.dataset.aaiOriginal;o.textContent=parts[ar?1:0];}});}\nif(toggle)language(INITIAL_AR);\nif(toggle)toggle.addEventListener('change',()=>{language(toggle.checked);send('language',toggle.checked?'ar':'en');});\ndocument.addEventListener('click',e=>{const a=e.target.closest('a');if(a){e.preventDefault();const name=a.getAttribute('href');if(/^[a-zA-Z0-9_-]+$/.test(name||''))send('navigate',name);}});\ndocument.addEventListener('submit',e=>{e.preventDefault();const n=document.querySelector('.aai-demo-feedback');if(n)n.textContent=document.documentElement.lang==='ar'?'معاينة فقط — لم يتم حفظ البيانات':'Preview only — no data saved';});\nconst search=document.querySelector('[data-aai-filter]');const status=document.querySelector('[data-aai17-status]');function filterRows(){const q=(search?search.value:'').toLowerCase();document.querySelectorAll('.aai-demo-table tbody tr').forEach(row=>{row.hidden=!(row.textContent.toLowerCase().includes(q)&&(!status||!status.value||row.dataset.aai17State===status.value));});}if(search)search.addEventListener('input',filterRows);if(status)status.addEventListener('change',filterRows);\ndocument.querySelectorAll('[data-aai16-review]').forEach(b=>b.addEventListener('click',()=>{document.querySelectorAll('[data-aai16-record]').forEach(r=>r.hidden=r.dataset.aai16Record!==b.dataset.aai16Review);}));\n})();".replace("INITIAL_AR", "true" if language == "ar" else "false")
            data = data + ('<script nonce="'+nonce+'">'+script+'</script>').encode("utf-8")
            headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; form-action 'none'; base-uri 'none'; script-src 'nonce-"+nonce+"'; sandbox allow-scripts"
        if format == "html":
            headers["Content-Disposition"] = f'attachment; filename="{name}.html"'
        return Response(data, media_type="text/html; charset=utf-8", headers=headers)

    # --- delivery stage documents (requirements, reverse engineering, ...) ------------------------
    @app.get("/api/projects/{pid}/stage/{page}")
    def stage_docs(pid: int, page: str, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        if page not in STAGE_PAGES:
            raise ValueError("Unknown page")
        cfg = STAGE_PAGES[page]
        ws = f.orchestrator.workspace(pid).resolve()
        docs = []
        seen: set[str] = set()
        for g in cfg["globs"]:
            for p in sorted(ws.glob(g))[:50]:
                rp = p.resolve()
                if not rp.is_file() or not rp.is_relative_to(ws) or str(rp) in seen:
                    continue
                seen.add(str(rp))
                text = rp.read_text(encoding="utf-8", errors="replace") if rp.stat().st_size < 400_000 else None
                docs.append({"path": rp.relative_to(ws).as_posix(), "size": rp.stat().st_size,
                             "content": text[:200_000] if text is not None else None})
        tasks = f.db.query(f"SELECT id, title, agent_id, status, created_at FROM tasks WHERE project_id=? AND agent_id IN"  # nosec B608
                           f" ({','.join('?' * len(cfg['agents']))}) ORDER BY id DESC LIMIT 50",
                           (pid, *cfg["agents"]))
        return {"documents": docs, "tasks": tasks, "agents": cfg["agents"]}


class MapStatusIn(BaseModel):
    status: str
    note: str = Field("", max_length=200)


def register_platform(app: FastAPI, f: Any, *, need: Callable[[str], Any], check_project: Callable[..., None],
                      scope: Callable[[Any], list[int] | None]) -> None:
    import tempfile
    from pathlib import Path

    from ..maps.engine import MapError
    from ..patches.manager import PatchError

    # --- patches and versions ----------------------------------------------------------------
    @app.get("/api/patches")
    def patches(ctx: Any = Depends(need("dashboard.view"))) -> dict[str, Any]:
        hist = f.patches.history()
        return {"version": f.patches.effective_version(), "installed_version": f.patches.version,
                "last_patch": f.patches.last_applied(),
                "history": [{k: r[k] for k in ("id", "version", "file_name", "sha256", "status", "message",
                                               "uploaded_by", "uploaded_at", "applied_by", "applied_at",
                                               "rolled_back_at")} | {"title": r["manifest"].get("title"),
                                                                     "components": r["manifest"].get("components", [])}
                            for r in hist]}

    @app.post("/api/patches")
    async def upload_patch(request: Request, name: str, sha256: str,
                           ctx: Any = Depends(need("system.control"))) -> dict[str, Any]:
        body = await request.body()
        if len(body) > 500 * 1024 * 1024:
            raise ValueError("The patch is larger than 500 MB")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / Path(name).name
            p.write_bytes(body)
            try:
                res = f.patches.upload(p, sha256, ctx.user.username)
            except PatchError as e:
                raise ValueError(str(e)) from None
        return {"id": res["id"], "status": res["status"], "problems": res["problems"], "number": res["number"],
                "apply_command": f"aai stop  &&  aai patch apply {res['id']}  &&  aai launch" if res["ok"] else None}

    # --- offline maps -------------------------------------------------------------------------
    def layer_access(ctx: Any, lid: int) -> dict[str, Any]:
        r = f.maps.layer(lid)
        if r["project_id"] is not None:
            check_project(ctx, r["project_id"])
        return r

    @app.get("/api/maps/layers")
    def map_layers(project_id: int | None = None, ctx: Any = Depends(need("project.read"))) -> list[dict[str, Any]]:
        return f.maps.layers(scope(ctx, project_id))

    @app.get("/api/maps/layers/{lid}/geojson")
    def map_geojson(lid: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        layer_access(ctx, lid)
        return f.maps.geojson(lid)

    @app.get("/api/maps/layers/{lid}/tiles/{z}/{x}/{y}")
    def map_tile(lid: int, z: int, x: int, y: int, ctx: Any = Depends(need("project.read"))) -> Response:
        layer_access(ctx, lid)
        if not (0 <= z <= 22 and 0 <= x < (1 << z) and 0 <= y < (1 << z)):
            return Response(status_code=404)
        t = f.maps.tile(lid, z, x, y)
        if t is None:
            return Response(status_code=404)
        return Response(content=t[0], media_type=t[1], headers={"Cache-Control": "private, max-age=86400"})

    @app.post("/api/maps/layers")
    async def map_import(request: Request, name: str, attribution: str, kind: str = "geojson",
                         project_id: int | None = None, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        body = await request.body()
        try:
            if kind == "geojson":
                if project_id is not None:
                    check_project(ctx, project_id)
                elif "administrator" not in ctx.user.roles:
                    raise PermissionError("Only administrators add shared (all projects) map layers.")
                return f.maps.import_geojson(name=name, content=body, attribution=attribution,
                                             actor=ctx.user.username, project_id=project_id)
            if kind == "mbtiles":
                if "administrator" not in ctx.user.roles:
                    raise PermissionError("Only administrators import tile sets.")
                with tempfile.TemporaryDirectory() as tmp:
                    p = Path(tmp) / "upload.mbtiles"
                    p.write_bytes(body)
                    return f.maps.import_mbtiles(name=name, path=p, attribution=attribution, actor=ctx.user.username)
        except MapError as e:
            raise ValueError(str(e)) from None
        raise ValueError("kind must be geojson or mbtiles")

    @app.delete("/api/maps/layers/{lid}")
    def map_delete(lid: int, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        r = layer_access(ctx, lid)
        if r["project_id"] is None and "administrator" not in ctx.user.roles:
            raise PermissionError("Only administrators remove shared layers.")
        f.maps.delete(lid, ctx.user.username)
        return {"ok": True}

    @app.post("/api/maps/layers/{lid}/features/{fid}/status")
    def map_feature_status(lid: int, fid: str, body: MapStatusIn,
                           ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        layer_access(ctx, lid)
        try:
            return f.maps.set_feature_status(lid, fid, body.status, ctx.user.username, body.note)
        except MapError as e:
            raise ValueError(str(e)) from None
