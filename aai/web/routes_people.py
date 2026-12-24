"""Second factor of one's own account, roles of the organization, and stand-ins for approvals."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from ..security.rbac import STAGE_APPROVERS, can_approve_stage, has_permission
from ..storage.db import loads


class ProofIn(BaseModel):
    password: str = Field(max_length=200)
    code: str = Field("", max_length=40)


class CodeIn(BaseModel):
    code: str = Field(max_length=40)


class RoleIn(BaseModel):
    permissions: list[str] = Field([], max_length=100)
    stages: list[str] = Field([], max_length=100)


class StandInIn(BaseModel):
    stand_in: str = Field(max_length=100)
    starts_at: str = Field(max_length=40)
    ends_at: str = Field(max_length=40)
    stages: list[str] = Field([], max_length=100)
    reason: str = Field("", max_length=500)


def register(app: FastAPI, f: Any, *, session: Callable[..., Any], need: Callable[[str], Any]) -> None:
    def note(ctx: Any, action: str, target: str, **details: Any) -> None:
        f.audit.record(actor=ctx.user.username, action=action, target=target, details=details)

    # --- second factor ----------------------------------------------------------------------------
    @app.post("/api/auth/second-factor")
    def begin(body: ProofIn, ctx: Any = Depends(session)) -> dict[str, str]:
        f.auth.authenticate(ctx.user.username, body.password)
        return f.second_factor.begin(ctx.user)

    @app.post("/api/auth/second-factor/confirm")
    def confirm(body: CodeIn, ctx: Any = Depends(session)) -> dict[str, Any]:
        codes = f.second_factor.confirm(ctx.user, body.code)
        f.users.end_other_sessions(ctx.user.id, ctx.csrf)  # they were opened without it
        note(ctx, "auth.second_factor_on", ctx.user.username)
        return {"recovery_codes": codes}

    @app.delete("/api/auth/second-factor")
    def remove(body: ProofIn, ctx: Any = Depends(session)) -> dict[str, Any]:
        f.auth.authenticate(ctx.user.username, body.password)
        f.second_factor.verify(ctx.user, body.code)
        f.second_factor.remove(ctx.user.id)
        note(ctx, "auth.second_factor_off", ctx.user.username)
        return {"ok": True}

    @app.delete("/api/users/{uid}/second-factor")
    def reset(uid: int, ctx: Any = Depends(need("users.manage"))) -> dict[str, Any]:
        """For a lost phone. The person signs in with the password alone and can set it up again."""
        user = f.users.get(uid)
        if user.id == ctx.user.id:
            raise ValueError("Switch off your own second factor in your account, with your password and a code.")
        f.second_factor.remove(uid)
        note(ctx, "auth.second_factor_reset", user.username)
        return {"ok": True}

    # --- roles of the organization ------------------------------------------------------------------
    @app.put("/api/roles/{name}")
    def save_role(name: str, body: RoleIn, ctx: Any = Depends(need("users.manage"))) -> dict[str, Any]:
        f.own_roles.save(name, body.permissions, body.stages, ctx.user.username)
        note(ctx, "role.save", name, permissions=body.permissions, stages=body.stages)
        return {"ok": True}

    @app.delete("/api/roles/{name}")
    def delete_role(name: str, ctx: Any = Depends(need("users.manage"))) -> dict[str, Any]:
        f.own_roles.delete(name)
        note(ctx, "role.delete", name)
        return {"ok": True}

    # --- stand-ins --------------------------------------------------------------------------------
    @app.get("/api/stand-ins")
    def stand_ins(ctx: Any = Depends(need("approval.decide"))) -> dict[str, Any]:
        me = ctx.user.username
        every = has_permission(ctx.user.roles, "users.manage")
        people = [u["username"] for u in f.db.query("SELECT username, roles FROM users WHERE active=1 ORDER BY username")
                  if u["username"] != me and has_permission(loads(u["roles"], []), "approval.decide")]
        return {"stand_ins": f.approvals.stand_ins(username=None if every else me), "people": people,
                "stages": sorted(s for s in STAGE_APPROVERS if can_approve_stage(ctx.user.roles, s))}

    @app.post("/api/stand-ins")
    def name_stand_in(body: StandInIn, ctx: Any = Depends(need("approval.decide"))) -> dict[str, Any]:
        sid = f.approvals.name_stand_in(ctx.user, body.stand_in, starts_at=body.starts_at, ends_at=body.ends_at, stages=body.stages, reason=body.reason)
        note(ctx, "approval.stand_in", f"stand_in:{sid}", **body.model_dump())
        f.notifier.send(recipient_type="user", recipient=body.stand_in, kind="approval", link="#/approvals",
                        title=f"You decide approvals for {ctx.user.username} until {body.ends_at[:10]}", body=body.reason)
        return {"id": sid}

    @app.delete("/api/stand-ins/{sid}")
    def end_stand_in(sid: int, ctx: Any = Depends(need("approval.decide"))) -> dict[str, Any]:
        f.approvals.end_stand_in(sid, ctx.user)
        note(ctx, "approval.stand_in_end", f"stand_in:{sid}")
        return {"ok": True}
