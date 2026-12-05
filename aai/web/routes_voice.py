"""Universal Voice Orchestrator API (dictation, conversation, meetings, voice profiles, terminology, benchmarks).

Every route needs a signed-in session. Sessions belong to one user: another user's session token answers 404. Project
access is checked when a session is opened for a project, a meeting or an agent conversation, and every action spoken
in a session is checked again against the user's own permissions inside the orchestrator.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Callable

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..security.rbac import has_permission
from ..voice.orchestrator import MAX_CHUNK_BYTES, MAX_UTTERANCE_BYTES, VoiceSessionError


class SessionIn(BaseModel):
    mode: str = "conversation"
    project_id: int | None = None
    agent_id: str | None = None
    language: str = "auto"
    bind_type: str = "assistant"
    bind_id: int | None = None
    settings: dict[str, Any] = Field(default_factory=dict)


class SessionPatch(BaseModel):
    language: str | None = None
    agent_id: str | None = None
    progress_updates: str | None = None
    voice_id: str | None = None
    rate: float | None = Field(default=None, ge=0.5, le=2.0)
    speak_progress: bool | None = None


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class ConfirmIn(BaseModel):
    accept: bool


class TurnIn(BaseModel):
    after_turn: int = 0


class TermIn(BaseModel):
    term: str = Field(min_length=1, max_length=120)
    aliases: list[str] = Field(default_factory=list)
    spoken_as: str = ""
    language: str = ""
    category: str = ""
    project_id: int | None = None


class PreviewIn(BaseModel):
    language: str = "en"
    voice_id: str | None = None
    agent_id: str | None = None
    text: str = Field(default="", max_length=400)
    rate: float = Field(default=1.0, ge=0.5, le=2.0)


class BenchIn(BaseModel):
    audio_dir: str | None = None
    concurrency: list[int] = Field(default_factory=lambda: [1, 2, 4])
    stt_models: list[str] = Field(default_factory=list)


VOICE_SETTING_KEYS = {"enabled", "stt_engines", "model", "sherpa_model", "device", "compute_type", "cpu_threads",
                      "beam_size", "stt_concurrency", "tts_concurrency", "vad", "vad_threshold", "max_sessions",
                      "max_sessions_per_user", "dictation_chunk_seconds", "max_dictation_minutes",
                      "auto_submit_dictation", "turn", "progress_updates", "progress_min_interval_seconds",
                      "transcript_retention_days", "llm_route", "memory_turns", "echo_similarity", "warm_up",
                      "language"}


def register(app: FastAPI, f: Any, *, session: Callable[..., Any], need: Callable[[str], Any],
             check_project: Callable[..., None], visible_projects: Callable[..., list[dict[str, Any]]]) -> None:
    vo = f.voice_orch

    def scope_for(ctx: Any) -> Callable[[], list[int] | None]:
        if "administrator" in ctx.user.roles:
            return lambda: None
        return lambda: [p["id"] for p in visible_projects(ctx)]

    def call(fn: Any, *a: Any, **kw: Any) -> Any:
        try:
            return fn(*a, **kw)
        except VoiceSessionError as e:
            raise HTTPException(400, str(e)) from None

    async def body_bytes(request: Request, limit: int) -> bytes:
        if int(request.headers.get("content-length") or 0) > limit:
            raise HTTPException(413, "Audio piece too large.")
        data = await request.body()
        if len(data) > limit:
            raise HTTPException(413, "Audio piece too large.")
        return data

    # --- service, health, configuration ------------------------------------------------------------
    @app.get("/api/voice/config")
    def voice_config(ctx: Any = Depends(need("dashboard.view"))) -> dict[str, Any]:
        h = vo.health()
        ids = []
        if f.identities is not None:
            ids = [{"agent_id": i["agent_id"], "display_name": i["display_name"], "role_title": i["role_title"],
                    "voice_id": i["voice_id"], "gender": i["gender"], "language": i["language"]}
                   for i in f.identities.list()]
        return {"config": vo.client_config(), "accepting": h["accepting"], "stt_ready": h["stt_ready"],
                "stt": [{k: s[k] for k in ("id", "available", "reason", "models")} for s in h["stt"]],
                "tts": h["tts"], "voices": h["voices"], "vad": h["vad"], "agents": ids,
                "can": {"run_tasks": has_permission(ctx.user.roles, "task.create"),
                        "control_tasks": has_permission(ctx.user.roles, "task.control"),
                        "meetings": has_permission(ctx.user.roles, "standup.run"),
                        "manage": has_permission(ctx.user.roles, "settings.write")}}

    @app.get("/api/voice/health")
    def voice_health(ctx: Any = Depends(need("dashboard.view"))) -> dict[str, Any]:
        return vo.health()

    @app.post("/api/voice/service/{op}")
    def voice_service(op: str, ctx: Any = Depends(need("system.control"))) -> dict[str, Any]:
        return vo.control(op, actor=ctx.user.username)

    @app.patch("/api/voice/settings")
    def voice_settings(body: dict[str, Any], ctx: Any = Depends(need("settings.write"))) -> dict[str, Any]:
        bad = set(body) - VOICE_SETTING_KEYS
        if bad:
            raise HTTPException(400, f"Unknown voice settings: {sorted(bad)}")
        if "progress_updates" in body and body["progress_updates"] not in ("off", "milestones", "detailed"):
            raise HTTPException(400, "progress_updates must be off, milestones or detailed")
        f.settings.update({"voice": body})
        vo.cfg = f.settings.data["voice"]
        f.voice_hub.cfg = vo.cfg
        for e in f.voice_hub.stt.values():
            if hasattr(e, "cfg"):
                e.cfg = vo.cfg
        f.audit.record(actor=ctx.user.username, action="voice.settings.update", details=body)
        return vo.client_config()

    @app.get("/api/voice/hardware")
    def voice_hardware(ctx: Any = Depends(need("dashboard.view"))) -> dict[str, Any]:
        from ..voice.benchmark import detect_hardware
        return detect_hardware(f.settings.home)

    @app.get("/api/voice/components")
    def voice_components(ctx: Any = Depends(need("dashboard.view"))) -> dict[str, Any]:
        from ..voice.components import components
        return {"components": components(f.settings.home, f.settings.data.get("voice", {}),
                                         f.settings.data.get("tts", {}), checksums=False)}

    # --- sessions -------------------------------------------------------------------------------
    @app.post("/api/voice/sessions")
    def open_session(body: SessionIn, ctx: Any = Depends(need("dashboard.view"))) -> dict[str, Any]:
        pid = body.project_id
        if body.bind_type == "meeting" and body.bind_id:
            m = f.meetings.get(body.bind_id)
            pid = m["project_id"]
        elif body.bind_type == "workspace_chat" and body.bind_id:
            pid = f.chat.get(body.bind_id)["project_id"]
        if pid:
            check_project(ctx, pid)
        return call(vo.open, ctx.user, mode=body.mode, project_id=pid, agent_id=body.agent_id, language=body.language,
                    bind_type=body.bind_type, bind_id=body.bind_id, settings=body.settings, scope=scope_for(ctx))

    @app.get("/api/voice/sessions/{token}")
    def get_session(token: str, ctx: Any = Depends(session)) -> dict[str, Any]:
        return vo.describe(vo.get(token, ctx.user))

    @app.patch("/api/voice/sessions/{token}")
    def patch_session(token: str, body: SessionPatch, ctx: Any = Depends(session)) -> dict[str, Any]:
        return call(vo.update, token, ctx.user, body.model_dump(exclude_none=True))

    @app.delete("/api/voice/sessions/{token}")
    def close_session(token: str, ctx: Any = Depends(session)) -> dict[str, Any]:
        return vo.close(token, ctx.user)

    @app.get("/api/voice/sessions/{token}/events")
    async def session_events(token: str, after: int = 0, wait: float = 0, ctx: Any = Depends(session)) -> dict[str, Any]:
        rt = vo.get(token, ctx.user)
        deadline = asyncio.get_running_loop().time() + max(0.0, min(wait, 20.0))
        while rt.seq <= after and not rt.closed and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.1)  # no thread is held while waiting (many open sessions stay cheap)
        return vo.events(token, ctx.user, after, 0)

    @app.post("/api/voice/sessions/{token}/chunk")
    async def dictation_chunk(token: str, request: Request, seq: int = 0, language: str | None = None,
                              final: bool = False, ctx: Any = Depends(session)) -> dict[str, Any]:
        vo.get(token, ctx.user)
        data = await body_bytes(request, MAX_CHUNK_BYTES)
        return await run_in_threadpool(call, vo.dictation_chunk, token, ctx.user, data, seq=seq, language=language,
                                       final=final)

    @app.get("/api/voice/sessions/{token}/dictation")
    def dictation_text(token: str, ctx: Any = Depends(session)) -> dict[str, Any]:
        out = vo.dictation_text(token, ctx.user)
        out["review"] = vo.terms.review(out["text"], None)
        return out

    @app.get("/api/voice/dictations/recover")
    def recover(ctx: Any = Depends(session)) -> list[dict[str, Any]]:
        return vo.recover_dictation(ctx.user)

    @app.post("/api/voice/sessions/{token}/utterance")
    async def utterance(token: str, request: Request, language: str | None = None, while_speaking: bool = False,
                        ctx: Any = Depends(session)) -> dict[str, Any]:
        vo.get(token, ctx.user)
        data = await body_bytes(request, MAX_UTTERANCE_BYTES)
        return await run_in_threadpool(call, vo.utterance, token, ctx.user, data, language=language,
                                       while_speaking=while_speaking)

    @app.post("/api/voice/sessions/{token}/text")
    def say_text(token: str, body: TextIn, ctx: Any = Depends(session)) -> dict[str, Any]:
        return call(vo.say_text, token, ctx.user, body.text)

    @app.post("/api/voice/sessions/{token}/interrupt")
    def interrupt(token: str, ctx: Any = Depends(session)) -> dict[str, Any]:
        return vo.interrupt(token, ctx.user)

    @app.post("/api/voice/sessions/{token}/confirm")
    def confirm(token: str, body: ConfirmIn, ctx: Any = Depends(session)) -> dict[str, Any]:
        return call(vo.confirm, token, ctx.user, body.accept)

    @app.get("/api/voice/sessions/{token}/clips/{cid}")
    def clip(token: str, cid: str, ctx: Any = Depends(session)) -> Response:
        return Response(vo.clip(token, ctx.user, cid), media_type="audio/wav", headers={"Cache-Control": "no-store"})

    @app.post("/api/voice/sessions/{token}/meeting-speak")
    def meeting_speak(token: str, body: TurnIn, ctx: Any = Depends(need("standup.run"))) -> dict[str, Any]:
        return call(vo.meeting_speak_since, token, ctx.user, body.after_turn)

    @app.get("/api/voice/sessions/{token}/transcript")
    def transcript(token: str, ctx: Any = Depends(session)) -> list[dict[str, Any]]:
        return vo.transcript(token, ctx.user)

    @app.post("/api/voice/review")
    def review(body: TextIn, project_id: int | None = None, ctx: Any = Depends(session)) -> list[dict[str, Any]]:
        if project_id:
            check_project(ctx, project_id)
        return vo.terms.review(body.text, project_id)

    # --- terminology dictionary ---------------------------------------------------------------------
    @app.get("/api/voice/terms")
    def terms(project_id: int | None = None, ctx: Any = Depends(need("dashboard.view"))) -> list[dict[str, Any]]:
        if project_id:
            check_project(ctx, project_id)
        return vo.terms.list(project_id)

    @app.post("/api/voice/terms")
    def add_term(body: TermIn, ctx: Any = Depends(session)) -> dict[str, Any]:
        if body.project_id:
            check_project(ctx, body.project_id)
            if not has_permission(ctx.user.roles, "project.write"):
                raise HTTPException(403, "Permission 'project.write' required.")
        elif not has_permission(ctx.user.roles, "settings.write"):
            raise HTTPException(403, "Permission 'settings.write' required for organisation-wide terms.")
        return {"id": vo.terms.add(term=body.term, aliases=body.aliases, spoken_as=body.spoken_as,
                                   language=body.language, category=body.category, project_id=body.project_id,
                                   actor=ctx.user.username)}

    @app.delete("/api/voice/terms/{tid}")
    def delete_term(tid: int, ctx: Any = Depends(session)) -> dict[str, Any]:
        row = f.db.one("SELECT project_id FROM voice_terms WHERE id=?", (tid,))
        if not row:
            raise HTTPException(404, "term not found")
        if row["project_id"]:
            check_project(ctx, row["project_id"])
        perm = "project.write" if row["project_id"] else "settings.write"
        if not has_permission(ctx.user.roles, perm):
            raise HTTPException(403, f"Permission '{perm}' required.")
        vo.terms.delete(tid, actor=ctx.user.username)
        return {"ok": True}

    # --- voice profiles: preview -------------------------------------------------------------------
    @app.post("/api/voice/preview")
    async def preview(body: PreviewIn, ctx: Any = Depends(need("dashboard.view"))) -> Response:
        prof = vo.voice_for(body.agent_id, body.language)
        text = body.text.strip() or (f"مرحباً، أنا {prof['name']}." if body.language == "ar"
                                     else f"Hello, I am {prof['name']}. This is my voice.")
        audio, v = await run_in_threadpool(lambda: f.voice_hub.synthesize(
            text, language=body.language, voice_id=body.voice_id or prof["voice_id"], gender=prof["gender"],
            rate=body.rate if body.rate != 1.0 else prof["rate"], priority=1))
        return Response(audio, media_type="audio/wav", headers={"X-AAI-Voice": v["id"], "Cache-Control": "no-store"})

    # --- benchmarks -------------------------------------------------------------------------------
    bench_state: dict[str, Any] = {"running": False, "last": None, "error": None}

    @app.get("/api/voice/benchmarks")
    def benchmarks(ctx: Any = Depends(need("dashboard.view"))) -> dict[str, Any]:
        d = f.settings.home / "voice_benchmarks"
        reports = []
        for p in sorted(d.glob("voice_benchmark_*.json"), reverse=True)[:20] if d.is_dir() else []:
            try:
                r = json.loads(p.read_text(encoding="utf-8"))
                reports.append({"file": p.name, "generated_at": r.get("generated_at"),
                                "hardware": (r.get("hardware") or {}).get("summary"), "stt": r.get("stt", [])[:50],
                                "tts": r.get("tts", [])[:50], "concurrency": r.get("concurrency", []),
                                "notes": r.get("notes", [])})
            except (OSError, ValueError):
                continue
        return {"running": bench_state["running"], "error": bench_state["error"], "reports": reports}

    @app.post("/api/voice/benchmarks")
    def run_benchmark(body: BenchIn, ctx: Any = Depends(need("system.control"))) -> dict[str, Any]:
        if bench_state["running"]:
            raise HTTPException(409, "A voice benchmark is already running.")
        from ..voice import benchmark as bm
        audio_dir = Path(body.audio_dir) if body.audio_dir else f.settings.home / "voice_benchmarks" / "audio"

        def work() -> None:
            bench_state.update(running=True, error=None)
            try:
                bm.run(f.settings.home, f.settings.data.get("voice", {}), f.settings.data.get("tts", {}),
                       audio_dir=audio_dir, out_dir=f.settings.home / "voice_benchmarks",
                       concurrency=body.concurrency[:5], stt_models=body.stt_models or None)
            except Exception as e:
                bench_state["error"] = f"{type(e).__name__}: {e}"
            finally:
                bench_state["running"] = False

        import threading
        threading.Thread(target=work, daemon=True, name="voice-benchmark").start()
        f.audit.record(actor=ctx.user.username, action="voice.benchmark.start", details={"audio_dir": str(audio_dir)})
        return {"started": True, "audio_dir": str(audio_dir)}

    # --- offline voice resource packages ----------------------------------------------------------------
    @app.post("/api/voice/packages")
    async def import_package(request: Request, ctx: Any = Depends(need("settings.write"))) -> dict[str, Any]:
        from ..voice.components import PackageError, import_package as imp
        tmp = f.settings.home / "tmp" / "voice_package_upload.zip"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with tmp.open("wb") as out:  # streamed to disk: model packages can be several GB
            async for chunk in request.stream():
                size += len(chunk)
                if size > 8 * 1024 ** 3:
                    out.close()
                    tmp.unlink(missing_ok=True)
                    raise HTTPException(413, "Package too large.")
                out.write(chunk)
        try:
            res = await run_in_threadpool(imp, tmp, f.settings.home)
        except PackageError as e:
            raise HTTPException(400, str(e)) from None
        finally:
            tmp.unlink(missing_ok=True)
        f.voice_hub.unload()
        f.voice_hub.stt_status(fresh=True)
        f.audit.record(actor=ctx.user.username, action="voice.package.import", details=res)
        return res
