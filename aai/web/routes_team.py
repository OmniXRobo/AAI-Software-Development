"""API of the AI team: set up, dashboards, members, tasks, merges, defects and messages. The rules are in aai/team."""

from __future__ import annotations

from typing import Any, Callable, Literal

from fastapi import Depends, FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from ..team import roles, views


class MemberIn(BaseModel):
    code: str = Field("", max_length=20)
    name: str = Field("", max_length=80)
    role: str = Field(max_length=60)
    specialization: str = Field("", max_length=120)
    skills: list[str] = Field([], max_length=30)
    responsibilities: str = Field("", max_length=2000)
    modules: list[str] = Field([], max_length=30)


class MemberChangeIn(BaseModel):
    name: str | None = Field(None, max_length=80)
    role: str | None = Field(None, max_length=60)
    specialization: str | None = Field(None, max_length=120)
    skills: list[str] | None = Field(None, max_length=30)
    responsibilities: str | None = Field(None, max_length=2000)
    modules: list[str] | None = Field(None, max_length=30)


class RoleIn(BaseModel):
    key: str = Field(max_length=41)
    name: str = Field(max_length=80)
    prefix: str = Field(max_length=8)
    base: str = Field(max_length=60)
    specialization: str = Field("", max_length=120)
    skills: list[str] = Field([], max_length=30)
    responsibilities: str = Field("", max_length=2000)


class DraftIn(BaseModel):
    counts: dict[str, int]


class PreviewIn(BaseModel):
    members: list[MemberIn] = Field(max_length=100)
    modules: list[str] = Field([], max_length=60)
    language: str = Field("", max_length=40)


class SettingsIn(BaseModel):
    max_rounds: int | None = Field(None, ge=1, le=10)
    owner_merges: bool | None = None
    rebalance: bool | None = None
    notify: Literal["all", "important"] | None = None


class TeamIn(BaseModel):
    members: list[MemberIn] = Field(min_length=1, max_length=100)
    request: str = Field("", max_length=200_000)
    settings: SettingsIn = SettingsIn()
    confirmed: bool = False
    language: str = Field("", max_length=40)  # for a project that has none yet


class TeamActionIn(BaseModel):
    action: Literal["pause", "resume", "cancel", "reopen", "hand_over"]


class MemberActionIn(BaseModel):
    action: Literal["pause", "resume", "cancel", "remove"]


class TaskChangeIn(BaseModel):
    member_id: int | None = None
    priority: int | None = Field(None, ge=1, le=5)
    due_at: str | None = Field(None, max_length=40)


class TaskActionIn(BaseModel):
    action: Literal["retry", "cancel"]
    note: str = Field("", max_length=4000)


class NewTaskIn(BaseModel):
    title: str = Field(min_length=5, max_length=300)
    description: str = Field("", max_length=8000)
    role: str = Field("developer", max_length=60)
    member_id: int | None = None
    module: str = Field("", max_length=200)
    epic: str = Field("", max_length=200)
    criteria: list[str] = Field([], max_length=30)
    priority: int = Field(3, ge=1, le=5)
    weight: int = Field(2, ge=1, le=8)
    depends_on: list[int] = Field([], max_length=50)


class PartIn(BaseModel):
    title: str = Field(min_length=5, max_length=300)
    description: str = Field("", max_length=8000)


class SplitIn(BaseModel):
    parts: list[PartIn] = Field(min_length=2, max_length=10)


class DecideIn(BaseModel):
    decision: Literal["approve", "changes"]
    comment: str = Field("", max_length=8000)


class ReasonIn(BaseModel):
    reason: str = Field(max_length=2000)


class MessageIn(BaseModel):
    text: str = Field(min_length=2, max_length=4000)
    to: str = Field("ALL", max_length=20)


def register(app: FastAPI, f: Any, *, need: Callable[[str], Any], check_project: Callable[..., None]) -> None:
    e = f.teams
    read, manage = need("project.read"), need("task.create")

    def of(ctx: Any, pid: int) -> dict[str, Any]:
        check_project(ctx, pid)
        team = e.of_project(pid)
        if not team:
            raise HTTPException(404, "This project has no AI team.")
        return team

    def owned(ctx: Any, row: dict[str, Any] | None) -> dict[str, Any]:
        """The record belongs to a project of this person; otherwise nothing of it is said."""
        if not row:
            raise HTTPException(404, "Not found.")
        check_project(ctx, e.team(row["team_id"])["project_id"])
        return row

    # --- set up -------------------------------------------------------------------------
    @app.get("/api/team/roles")
    def team_roles(ctx: Any = Depends(read)) -> dict[str, Any]:
        return {"roles": list(roles.catalog(f.db).values()), "max_members": roles.MAX_MEMBERS, **e.readiness()}

    @app.post("/api/team/roles")
    def new_role(body: RoleIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        e._decider(ctx.user)
        return roles.add_role(f.db, actor=ctx.user.username, **body.model_dump())

    @app.post("/api/team/draft")
    def draft(body: DraftIn, ctx: Any = Depends(read)) -> list[dict[str, Any]]:
        return roles.draft_members(f.db, body.counts)

    @app.post("/api/team/preview")
    def preview(body: PreviewIn, ctx: Any = Depends(read)) -> dict[str, Any]:
        """The plan of such a team. Nothing is stored and no agent works."""
        return e.preview([m.model_dump() for m in body.members], modules=body.modules, language=body.language)

    @app.get("/api/projects/{pid}/team")
    def dashboard(pid: int, ctx: Any = Depends(read)) -> dict[str, Any]:
        check_project(ctx, pid)
        team = e.of_project(pid)
        if team:
            return {"mode": "team", **views.dashboard(e, team)}
        before = e.begun(pid)
        return {"mode": "single", "team": None, "begun": before["begun"], "running": before["running"], "tasks": before["tasks"],
                "request": (before["delivery"] or {}).get("request") or f.orchestrator.project(pid)["description"], "language": e.technology(pid)["id"]}

    @app.post("/api/projects/{pid}/team")
    def create(pid: int, body: TeamIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        check_project(ctx, pid)
        team = e.create(pid, [m.model_dump() for m in body.members], user=ctx.user, request=body.request, settings=body.settings.model_dump(), confirmed=body.confirmed,
                        language=body.language)
        return views._team(team)

    @app.post("/api/projects/{pid}/team/control")
    def control(pid: int, body: TeamActionIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        return views._team(e.control(of(ctx, pid)["id"], body.action, ctx.user))

    @app.post("/api/projects/{pid}/team/settings")
    def settings(pid: int, body: SettingsIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        return views._team(e.change_settings(of(ctx, pid)["id"], body.model_dump(exclude_none=True), ctx.user))

    @app.post("/api/projects/{pid}/team/accept-untested")
    def untested(pid: int, body: ReasonIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        team = of(ctx, pid)
        e.accept_untested(team["id"], body.reason, ctx.user)
        return views._team(e.team(team["id"]))

    # --- pages --------------------------------------------------------------------------
    @app.get("/api/projects/{pid}/team/manager")
    def manager(pid: int, ctx: Any = Depends(read)) -> dict[str, Any]:
        return views.manager(e, of(ctx, pid))

    @app.get("/api/projects/{pid}/team/board")
    def board(pid: int, ctx: Any = Depends(read)) -> dict[str, Any]:
        return views.board(e, of(ctx, pid))

    @app.get("/api/projects/{pid}/team/activity")
    def activity(pid: int, before: int = 0, member: str = "", ctx: Any = Depends(read)) -> list[dict[str, Any]]:
        return views.activity(e, of(ctx, pid), before=before, member=member[:20])

    @app.get("/api/projects/{pid}/team/code")
    def code(pid: int, ctx: Any = Depends(read)) -> dict[str, Any]:
        return views.code(e, of(ctx, pid))

    @app.get("/api/projects/{pid}/team/defects")
    def defects(pid: int, ctx: Any = Depends(read)) -> dict[str, Any]:
        out = views.defects(e, of(ctx, pid))
        return {**out, "defects": f.access.filter(ctx.user, "defects", out["defects"])}

    @app.get("/api/projects/{pid}/team/messages")
    def messages(pid: int, ctx: Any = Depends(read)) -> dict[str, Any]:
        return views.messages(e, of(ctx, pid))

    @app.get("/api/projects/{pid}/team/report")
    def report(pid: int, ctx: Any = Depends(read)) -> Response:
        return Response(views.report(e, of(ctx, pid)), media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="team-progress-project-{pid}.md"'})

    # --- members ------------------------------------------------------------------------
    @app.post("/api/projects/{pid}/team/members")
    def add_member(pid: int, body: MemberIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        return e.add_member(of(ctx, pid)["id"], body.model_dump(), ctx.user)

    @app.get("/api/team/members/{mid}")
    def member(mid: int, ctx: Any = Depends(read)) -> dict[str, Any]:
        owned(ctx, e.member(mid))
        return views.member_detail(e, mid)

    @app.patch("/api/team/members/{mid}")
    def change_member(mid: int, body: MemberChangeIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        owned(ctx, e.member(mid))
        return e.change_member(mid, body.model_dump(exclude_none=True), ctx.user)

    @app.post("/api/team/members/{mid}/control")
    def control_member(mid: int, body: MemberActionIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        owned(ctx, e.member(mid))
        return e.control_member(mid, body.action, ctx.user)

    # --- tasks --------------------------------------------------------------------------
    @app.post("/api/projects/{pid}/team/tasks")
    def add_task(pid: int, body: NewTaskIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        return e.add_task(of(ctx, pid)["id"], body.model_dump(), ctx.user)

    @app.get("/api/team/tasks/{tid}")
    def task(tid: int, ctx: Any = Depends(read)) -> dict[str, Any]:
        owned(ctx, e.task(tid))
        return views.task_detail(e, tid)

    @app.patch("/api/team/tasks/{tid}")
    def change_task(tid: int, body: TaskChangeIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        owned(ctx, e.task(tid))
        return e.change_task(tid, body.model_dump(exclude_none=True), ctx.user)

    @app.post("/api/team/tasks/{tid}/control")
    def control_task(tid: int, body: TaskActionIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        owned(ctx, e.task(tid))
        return e.control_task(tid, body.action, ctx.user, body.note)

    @app.post("/api/team/tasks/{tid}/split")
    def split(tid: int, body: SplitIn, ctx: Any = Depends(manage)) -> list[dict[str, Any]]:
        owned(ctx, e.task(tid))
        return e.split_task(tid, [p.model_dump() for p in body.parts], ctx.user)

    # --- merges, checks, defects, messages --------------------------------------------------
    @app.get("/api/team/merges/{mid}")
    def merge(mid: int, ctx: Any = Depends(read)) -> dict[str, Any]:
        owned(ctx, e.merge(mid))
        return views.merge_detail(e, mid)

    @app.post("/api/team/merges/{mid}/decide")
    def decide(mid: int, body: DecideIn, ctx: Any = Depends(need("approval.decide"))) -> dict[str, Any]:
        owned(ctx, e.merge(mid))
        return e.decide_merge(mid, body.decision, body.comment, ctx.user)

    @app.get("/api/team/merges/{mid}/mockups/{name}")
    def mockup(mid: int, name: str, ctx: Any = Depends(read)) -> Response:
        """A screen of the design as it is on the branch, to look at before it is approved."""
        from .server import PREVIEW_CSP
        owned(ctx, e.merge(mid))
        html = e.mockup(mid, name)
        if html is None:
            raise HTTPException(404, "Unknown mock-up")
        return Response(html, media_type="text/html; charset=utf-8", headers={"Content-Security-Policy": PREVIEW_CSP, "X-AAI-Preview": "1", "Cache-Control": "no-store"})

    @app.get("/api/team/checks/{cid}")
    def check(cid: int, ctx: Any = Depends(read)) -> dict[str, Any]:
        return owned(ctx, f.db.one("SELECT * FROM team_checks WHERE id=?", (cid,)))

    @app.post("/api/team/defects/{did}/accept-risk")
    def accept_risk(did: int, body: ReasonIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        d = f.defects.get(did)
        check_project(ctx, d["project_id"])
        f.access.check(ctx.user, "defects", d)
        return e.accept_risk(did, body.reason, ctx.user)

    @app.post("/api/projects/{pid}/team/messages")
    def note(pid: int, body: MessageIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        return e.note(of(ctx, pid)["id"], body.to, body.text, ctx.user)

    @app.post("/api/team/messages/{mid}/answer")
    def answer(mid: int, body: MessageIn, ctx: Any = Depends(manage)) -> dict[str, Any]:
        owned(ctx, f.db.one("SELECT * FROM team_messages WHERE id=?", (mid,)))
        return e.owner_answer(mid, body.text, ctx.user)
