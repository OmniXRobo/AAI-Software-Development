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
