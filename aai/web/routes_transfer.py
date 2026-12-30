"""Page "Export and import": a whole project as one file. The file holds everything, so only people who manage connections can make one,
and only administrators can make a project from one."""

from __future__ import annotations

import shutil
from typing import Any, Callable

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field


class ImportIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)


def register(app: FastAPI, f: Any, *, need: Callable[[str], Any], check_project: Callable[..., None]) -> None:
    def allowed(ctx: Any, pid: int) -> None:
        check_project(ctx, pid)
        if not f.db.one("SELECT id FROM projects WHERE id=?", (pid,)):
            raise HTTPException(404, "Project not found")

    @app.get("/api/projects/{pid}/export")
    def state(pid: int, ctx: Any = Depends(need("integrations.manage"))) -> dict[str, Any]:
        allowed(ctx, pid)
        return f.transfer.state(pid)

    @app.get("/api/projects/{pid}/export/contents")
    def look(pid: int, ctx: Any = Depends(need("integrations.manage"))) -> dict[str, Any]:
        allowed(ctx, pid)
        return f.transfer.look(pid)

    @app.post("/api/projects/{pid}/export")
    def export(pid: int, ctx: Any = Depends(need("integrations.manage"))) -> dict[str, Any]:
        allowed(ctx, pid)
        f.transfer.export(pid, ctx.user.username)
        return f.transfer.state(pid)

    @app.get("/api/projects/{pid}/export/file")
    def file(pid: int, ctx: Any = Depends(need("integrations.manage"))) -> FileResponse:
        allowed(ctx, pid)
        found = f.transfer.file_of(pid)
        if not found:
            raise HTTPException(404, "There is no export of this project yet.")
        f.audit.record(actor=ctx.user.username, action="project.export_download", project_id=pid, target=found.name)
        return FileResponse(found, media_type="application/zip", filename=found.name)

    @app.post("/api/project-import")
    async def upload(request: Request, ctx: Any = Depends(need("system.control"))) -> dict[str, Any]:
        token, place = f.transfer.place_for_upload()
        got = 0
        try:
            with place.open("wb") as out:  # straight to the disk: a project can have several GB
                async for chunk in request.stream():
                    got += len(chunk)
                    if shutil.disk_usage(place.parent).free < len(chunk) + (200 << 20):
                        raise HTTPException(413, "There is not enough free space on the drive of AAI for this file.")
                    out.write(chunk)
            return await run_in_threadpool(f.transfer.inspect, token)
        except BaseException:
            place.unlink(missing_ok=True)
            raise

    @app.post("/api/project-import/{token}")
    def start(token: str, body: ImportIn, ctx: Any = Depends(need("system.control"))) -> dict[str, Any]:
        f.transfer.start_import(token, " ".join(body.name.split()), ctx.user.username)
        return f.transfer.import_state(token)

    @app.get("/api/project-import/{token}")
    def import_state(token: str, ctx: Any = Depends(need("system.control"))) -> dict[str, Any]:
        return f.transfer.import_state(token)

    @app.delete("/api/project-import/{token}")
    def forget(token: str, ctx: Any = Depends(need("system.control"))) -> dict[str, Any]:
        f.transfer.forget(token)
        return {"ok": True}
