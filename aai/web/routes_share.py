"""Page "Share with Claude": one project's history and application in the owner's private GitHub repository, or as one file."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import Depends, FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from ..integrations.share import ShareError


class ShareIn(BaseModel):
    repository: str = Field(min_length=3, max_length=200)
    key: str | None = Field(default=None, max_length=300)
    minutes: int = 10


def register(app: FastAPI, f: Any, *, need: Callable[[str], Any], check_project: Callable[..., None]) -> None:
    def allowed(ctx: Any, pid: int) -> None:
        check_project(ctx, pid)
        if not f.db.one("SELECT id FROM projects WHERE id=?", (pid,)):
            raise HTTPException(404, "Project not found")

    @app.get("/api/projects/{pid}/share")
    def share(pid: int, ctx: Any = Depends(need("integrations.manage"))) -> dict[str, Any]:
        allowed(ctx, pid)
        return f.share.status(pid)

    @app.get("/api/projects/{pid}/share/preview")
    def preview(pid: int, ctx: Any = Depends(need("integrations.manage"))) -> dict[str, Any]:
        allowed(ctx, pid)
        return f.share.preview(pid)

    @app.get("/api/projects/{pid}/share/file")
    def file(pid: int, ctx: Any = Depends(need("integrations.manage"))) -> Response:
        allowed(ctx, pid)
        return Response(f.share.archive(pid, ctx.user.username), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="aai-project-{pid}-for-claude.zip"'})

    @app.post("/api/projects/{pid}/share")
    def start(pid: int, body: ShareIn, ctx: Any = Depends(need("integrations.manage"))) -> dict[str, Any]:
        allowed(ctx, pid)
        try:
            f.share.start(pid, repository=body.repository, key=body.key, minutes=body.minutes, user=ctx.user.username)
        except ShareError as e:
            raise HTTPException(400, str(e)) from None
        f.share.send_soon(pid)
        return f.share.status(pid)

    @app.post("/api/projects/{pid}/share/send")
    def send(pid: int, ctx: Any = Depends(need("integrations.manage"))) -> dict[str, Any]:
        allowed(ctx, pid)
        if not f.share.status(pid)["enabled"]:
            raise HTTPException(400, "Sharing is off for this project.")
        f.share.send_soon(pid)
        return f.share.status(pid)

    @app.post("/api/projects/{pid}/share/stop")
    def stop(pid: int, ctx: Any = Depends(need("integrations.manage"))) -> dict[str, Any]:
        allowed(ctx, pid)
        return f.share.stop(pid, ctx.user.username)
