"""The gateway for connected programs (MCP), the accesses to it, and the record of executed actions."""

from __future__ import annotations

from typing import Any, Callable, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..harness.action_log import actions
from ..integrations.gateway import MAX_DAYS, GatewayError


class AccessIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    level: Literal["read", "write", "run"] = "read"
    days: int = Field(default=30, ge=1, le=MAX_DAYS)


def register(app: FastAPI, f: Any, *, need: Callable[[str], Any], check_project: Callable[..., None]) -> None:
    @app.post("/mcp")
    async def mcp(request: Request) -> Response:
        """No session and no cookie: the access token of the program is the only way in."""
        body = await request.body()
        status, answer = await run_in_threadpool(f.gateway_mcp.handle, dict(request.headers), body)
        if answer is None:
            return Response(status_code=status)
        from fastapi.responses import JSONResponse
        return JSONResponse(answer, status_code=status, headers={"WWW-Authenticate": "Bearer"} if status == 401 else None)

    @app.get("/api/projects/{pid}/gateway")
    def accesses(pid: int, ctx: Any = Depends(need("integrations.manage"))) -> list[dict[str, Any]]:
        check_project(ctx, pid)
        return f.gateway_mcp.list(pid)

    @app.post("/api/projects/{pid}/gateway")
    def new_access(pid: int, body: AccessIn, ctx: Any = Depends(need("integrations.manage"))) -> dict[str, Any]:
        check_project(ctx, pid)
        try:
            return f.gateway_mcp.create(pid, name=body.name, level=body.level, days=body.days, user=ctx.user.username)
        except GatewayError as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/projects/{pid}/gateway/{aid}/end")
    def end_access(pid: int, aid: int, ctx: Any = Depends(need("integrations.manage"))) -> dict[str, Any]:
        check_project(ctx, pid)
        if not any(a["id"] == aid for a in f.gateway_mcp.list(pid)):
            raise HTTPException(404, "There is no such access in this project.")
        f.gateway_mcp.end(aid, ctx.user.username)
        return {"ok": True}

    @app.get("/api/actions")
    def executed(project_id: int | None = None, limit: int = 200, ctx: Any = Depends(need("audit.read"))) -> list[dict[str, Any]]:
        if project_id:
            check_project(ctx, project_id)
            return actions(f.db, [project_id], min(limit, 1000))
        return actions(f.db, None if "administrator" in ctx.user.roles else list(ctx.user.projects), min(limit, 1000))
