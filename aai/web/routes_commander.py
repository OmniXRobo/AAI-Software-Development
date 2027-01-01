"""AAI Commander and the Help and Learning Centre. Conversations belong to one person; everything about a project is checked
against that person's access, and what an order does is checked again when it runs."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..commander import brief as briefs
from ..commander import library as lib
from ..commander import providers
from ..commander.files import MAX_FILE
from ..security.rbac import PIPELINE_DECIDERS, can_access_project, has_permission

MB = 1 << 20


class TalkIn(BaseModel):
    project_id: int | None = None
    mode: str = Field("assisted", max_length=20)


class TalkChange(BaseModel):
    project_id: int | None = None
    mode: str | None = Field(None, max_length=20)
    title: str | None = Field(None, max_length=200)
    archived: bool | None = None


class MessageIn(BaseModel):
    text: str = Field("", max_length=200_000)
    via: str = Field("text", max_length=10)
    language: str = Field("", max_length=4)
    files: list[int] = Field([], max_length=20)


class DecisionIn(BaseModel):
    accept: bool


class BriefIn(BaseModel):
    body: dict[str, list[str]]
    version: int


class HoldIn(BaseModel):
    on: bool


def register(app: FastAPI, f: Any, *, need: Callable[[str], Any], check_project: Callable[..., None]) -> None:
    c = f.commander

    def order(o: dict[str, Any]) -> dict[str, Any]:
        return {"id": o["id"], "title": o["title"], "status": o["status"], "project_id": o["project_id"], "updated_at": o["updated_at"],
                "steps": [{k: s.get(k) for k in ("action", "title", "status", "gate", "text", "tasks")} for s in o["steps"]], "writing": o["data"].get("brief") == "todo",
                "instructions_by": o["data"].get("brief_by")}

    def brief(b: dict[str, Any] | None) -> dict[str, Any] | None:
        return {k: b[k] for k in ("id", "version", "body", "changes", "status", "reason", "changed_by", "created_at", "project_id")} if b else None

    # ------------------------------------------------------------------ conversation
    @app.get("/api/commander")
    def overview(ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        return {"conversations": c.store.talks(ctx.user.username), "sections": [{"key": k, "title": t, "title_ar": a, **({"standard": briefs.ASSUMED + briefs.STANDARD[k], "standard_ar": "(معيار AAI، لم تذكره أنت) " + briefs.STANDARD_AR[k]} if k in briefs.STANDARD else {})}
                                                                                   for k, t, a in briefs.SECTIONS],
                "can": {"full_auto": bool(set(ctx.user.roles) & PIPELINE_DECIDERS), "create": has_permission(ctx.user.roles, "project.create"), "task": has_permission(ctx.user.roles, "task.create"),
                        "control": has_permission(ctx.user.roles, "task.control"), "providers": has_permission(ctx.user.roles, "settings.write")},
                "speech": f.settings.get("commander", {})}

    @app.get("/api/commander/state")
    def light(ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        """For the falcon on every page: what really goes on, and whether an answer of this person is wanted."""
        mine = [o for o in c.store.orders(status=("running", "working", "waiting_confirmation"), limit=200) if o["username"] == ctx.user.username]
        busy = f.db.one("SELECT COUNT(*) AS n FROM commander_messages m JOIN commander_conversations v ON v.id=m.conversation_id WHERE v.username=? AND m.status IN ('queued','processing')", (ctx.user.username,))["n"]
        last = f.db.one("SELECT o.status FROM commander_orders o WHERE o.username=? ORDER BY o.updated_at DESC, o.id DESC LIMIT 1", (ctx.user.username,))
        waiting = [o for o in mine if o["status"] == "waiting_confirmation"]
        return {"state": "processing" if busy else "waiting" if waiting else "working" if mine else "error" if last and last["status"] == "attention" else "idle",
                "conversation_id": waiting[-1]["conversation_id"] if waiting else None}

    @app.post("/api/commander/conversations")
    def start(body: TalkIn, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        return c.start_talk(ctx.user, project_id=body.project_id, mode=body.mode)

    @app.patch("/api/commander/conversations/{cid}")
    def change(cid: int, body: TalkChange, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        return c.change_talk(cid, ctx.user, **body.model_dump(exclude_none=True))

    @app.get("/api/commander/conversations/{cid}")
    def read(cid: int, after: int = 0, since: str = "", ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        """New messages, and the older ones whose state changed since the last look."""
        talk = c.talk(cid, ctx.user)
        messages = c.store.messages(cid, after=after, limit=300)
        changed = [c.store.message(r["id"]) for r in f.db.query("SELECT id FROM commander_messages WHERE conversation_id=? AND id<=? AND updated_at>=? ORDER BY id", (cid, after, since))] if after and since else []
        orders = c.store.orders(conversation_id=cid, limit=30)
        draft = next((o for o in reversed(orders) if o["status"] == "waiting_confirmation" and o["project_id"] is None), None)
        return {"conversation": talk, "messages": [{**m, "attachments": [{k: a.get(k) for k in ("id", "name", "size", "kind")} for a in m["attachments"]]} for m in [*changed, *messages]],
                "orders": [order(o) for o in orders], "draft": bool(draft)}

    @app.post("/api/commander/conversations/{cid}/messages")
    def send(cid: int, body: MessageIn, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        return c.send(cid, ctx.user, body.text, via=body.via, language=body.language, files=body.files)

    @app.post("/api/commander/conversations/{cid}/files")
    async def attach(cid: int, name: str, request: Request, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        c.talk(cid, ctx.user)
        data = b""
        async for part in request.stream():
            data += part
            if len(data) > MAX_FILE:
                raise HTTPException(413, "A file may have at most 25 MB.")
        saved = await run_in_threadpool(c.files.save, cid, name, data)
        return {k: saved[k] for k in ("id", "name", "size", "kind", "note")} | {"characters": len(saved["text"])}

    @app.post("/api/commander/orders/{oid}/decision")
    def decide(oid: int, body: DecisionIn, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        return order(c.decide(oid, ctx.user, body.accept))

    # ------------------------------------------------------------------ project instructions
    @app.get("/api/commander/conversations/{cid}/instructions")
    def draft_brief(cid: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        c.talk(cid, ctx.user)
        return {"brief": brief(c.store.brief(conversation_id=cid)), "versions": c.store.versions(conversation_id=cid, project_id=None)}

    @app.put("/api/commander/conversations/{cid}/instructions")
    def edit_draft(cid: int, body: BriefIn, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        return {"brief": brief(c.edit_brief(ctx.user, body.body, conversation_id=cid, version=body.version))}

    @app.get("/api/projects/{pid}/commander/instructions")
    def project_brief(pid: int, version: int | None = None, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"brief": brief(c.store.brief(project_id=pid, version=version)), "versions": c.store.versions(conversation_id=None, project_id=pid)}

    @app.put("/api/projects/{pid}/commander/instructions")
    def edit_project(pid: int, body: BriefIn, ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"brief": brief(c.edit_brief(ctx.user, body.body, project_id=pid, version=body.version))}

    # ------------------------------------------------------------------ what goes on
    @app.get("/api/projects/{pid}/commander/status")
    def status(pid: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return c.status.project(pid)

    @app.get("/api/projects/{pid}/commander/messages")
    def notes(pid: int, after: int = 0, limit: int = 100, ctx: Any = Depends(need("project.read"))) -> list[dict[str, Any]]:
        check_project(ctx, pid)
        return [{**n, "sender_name": c.status.name(n["sender"]), "recipient_name": c.status.name(n["recipient"])} for n in c.store.notes(pid, after=after, limit=max(1, min(limit, 500)))]

    @app.post("/api/projects/{pid}/commander/deploy-hold")
    def hold(pid: int, body: HoldIn, ctx: Any = Depends(need("task.control"))) -> dict[str, Any]:
        check_project(ctx, pid)
        (c.releases.hold if body.on else c.releases.let_go)(pid, ctx.user.username)
        return {"on": c.releases.held(pid)}

    # ------------------------------------------------------------------ services (administrator)
    @app.get("/api/commander/providers")
    def get_providers(ctx: Any = Depends(need("settings.write"))) -> dict[str, Any]:
        return providers.state(f)

    @app.patch("/api/commander/providers")
    def set_providers(body: dict[str, Any], ctx: Any = Depends(need("settings.write"))) -> dict[str, Any]:
        if set(body) - {"route", "online", "speech", "recognition"}:
            raise HTTPException(400, "Unknown setting.")
        return providers.change(f, body, actor=ctx.user.username)

    @app.post("/api/commander/providers/{what}/test")
    def test_provider(what: str, ctx: Any = Depends(need("settings.write"))) -> dict[str, Any]:
        return providers.test(f, what)

    # ------------------------------------------------------------------ Help and Learning Centre
    def item(iid: int, ctx: Any) -> dict[str, Any]:
        r = c.library.item(iid)
        if r["project_id"] and not can_access_project(ctx.user.roles, ctx.user.projects, r["project_id"]):
            raise HTTPException(404, "This document is not in the library.")
        return r

    @app.get("/api/library")
    def library(ctx: Any = Depends(need("dashboard.view"))) -> dict[str, Any]:
        admin = has_permission(ctx.user.roles, "settings.write")
        if not f.db.one("SELECT id FROM library_items LIMIT 1"):
            c.library.scan()
        rows = c.library.items(projects=None)
        return {"items": [r for r in rows if not r["project_id"] or can_access_project(ctx.user.roles, ctx.user.projects, r["project_id"])],
                "can_manage": admin, **({"folder": str(c.library.folder()), "shipped": str(c.library.shipped())} if admin else {})}

    @app.post("/api/library/scan")
    def scan(ctx: Any = Depends(need("settings.write"))) -> dict[str, Any]:
        return c.library.scan()

    @app.post("/api/library/files")
    async def upload(name: str, request: Request, title: str = "", description: str = "", language: str = "", module: str = "", version: str = "",
                     download: bool = True, ctx: Any = Depends(need("settings.write"))) -> dict[str, Any]:
        folder = Path(f.settings.home) / "tmp"
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix="library-", delete=False) as out:
            place, got = Path(out.name), 0
            try:
                async for part in request.stream():
                    got += len(part)
                    if got > lib.MAX_UPLOAD or shutil.disk_usage(folder).free < len(part) + 200 * MB:
                        raise HTTPException(413, "The file is too large for the drive of AAI.")
                    out.write(part)
            except BaseException:
                out.close()
                place.unlink(missing_ok=True)
                raise
        try:
            r = await run_in_threadpool(c.library.add, name, place, {"title": title[:300], "description": description[:2000], "language": language, "module": module[:80], "version": version[:40], "download": download},
                                        actor=ctx.user.username)
        finally:
            place.unlink(missing_ok=True)
        return {"id": r["id"], "title": r["title"]}

    @app.get("/api/library/{iid}/file")
    def file(iid: int, download: bool = False, ctx: Any = Depends(need("dashboard.view"))) -> Response:
        r = item(iid, ctx)
        path = c.library.path(r)
        if download:
            if not r["download"] or not f.settings.get("library.download", True):
                raise HTTPException(403, "This document may be read here, but not downloaded.")
            f.audit.record(actor=ctx.user.username, action="library.download", project_id=r["project_id"], target=f"library:{iid}")
        # A FileResponse answers Range requests, so a video can be wound forward.
        return FileResponse(path, media_type=lib.MIME[path.suffix.lower()], filename=path.name, content_disposition_type="attachment" if download else "inline")

    @app.get("/api/library/{iid}/subtitles")
    def subtitles(iid: int, ctx: Any = Depends(need("dashboard.view"))) -> Response:
        return FileResponse(c.library.subtitles(item(iid, ctx)), media_type=lib.MIME[".vtt"])
