"""Management, quality and reporting API routes (Command Center, scorecard, reports, security, defects, ...).

Kept apart from ``server.py`` so each group stays readable. Every route checks a permission and limits data to
the projects the signed-in user is assigned to (administrators see all).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    lang: str = "en"


def register(app: FastAPI, f: Any, *, session: Callable[..., Any], need: Callable[[str], Any],
             check_project: Callable[..., None], visible_projects: Callable[..., list[dict[str, Any]]]) -> None:

    def scope(ctx: Any) -> list[int] | None:
        if "administrator" in ctx.user.roles:
            return None
        return [p["id"] for p in visible_projects(ctx)]

    # --- Management AI Command Center (spec 20) --------------------------------------
    @app.post("/api/command/ask")
    def command_ask(body: AskIn, ctx: Any = Depends(need("management.view"))) -> dict[str, Any]:
        res = f.command.ask(body.question, user=ctx.user.username, project_ids=scope(ctx), lang=body.lang)
        f.audit.record(actor=ctx.user.username, action="command.ask", details={"intent": res["intent"],
                                                                                "mode": res["mode"]})
        return res

    @app.get("/api/command/history")
    def command_history(ctx: Any = Depends(need("management.view"))) -> list[dict[str, Any]]:
        return f.command.history(ctx.user.username)

    # --- Agent Performance Scorecard (spec 35) ----------------------------------------
    @app.get("/api/scorecard")
    def scorecard(group: str = "agent", days: int = 0,
                  ctx: Any = Depends(need("management.view"))) -> dict[str, Any]:
        if group not in ("agent", "model"):
            raise ValueError("group must be 'agent' or 'model'")
        since = ((datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="milliseconds")
                 if days > 0 else None)
        return {"group": group, "since": since, "rows": f.scorecard.compute(project_ids=scope(ctx), since=since,
                                                                             group=group)}

    register_reports(app, f, need=need, check_project=check_project, scope=scope)
    register_quality(app, f, need=need, check_project=check_project)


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
    from fastapi.responses import FileResponse

    from ..reports.engine import FORMATS, FREQUENCIES, LANGS, ReportError

    @app.get("/api/reports")
    def reports(ctx: Any = Depends(need("management.view"))) -> dict[str, Any]:
        sc = scope(ctx)
        return {"kinds": f.reports.kinds(), "formats": list(FORMATS), "languages": list(LANGS),
                "frequencies": list(FREQUENCIES), "runs": f.reports.runs(sc),
                "schedules": [s for s in f.reports.schedules() if sc is None or s["created_by"] == ctx.user.username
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
        return f.defects.list(pid, status)

    @app.post("/api/projects/{pid}/defects")
    def new_defect(pid: int, body: DefectIn, ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        check_project(ctx, pid)
        try:
            return f.defects.create(pid, title=body.title, description=body.description, severity=body.severity,
                                    source=body.source, ref=body.ref, actor=ctx.user.username)
        except DefectError as e:
            raise ValueError(str(e)) from None

    @app.post("/api/defects/{did}/status")
    def defect_status(did: int, body: DefectStatusIn, ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        d = f.defects.get(did)
        check_project(ctx, d["project_id"])
        if body.status == "verified" and not ({"qa_engineer", "qa_lead", "administrator"} & set(ctx.user.roles)):
            raise PermissionError("Only QA engineers and QA leads confirm that a fix works.")
        return f.defects.set_status(did, body.status, ctx.user.username, body.note)

    @app.post("/api/defects/{did}/fix")
    def defect_fix(did: int, ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        d = f.defects.get(did)
        check_project(ctx, d["project_id"])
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
        return {"runs": _observations(f, pid, ("load_test_run", "jmeter_run", "k6_run")), "stages": stages}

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
