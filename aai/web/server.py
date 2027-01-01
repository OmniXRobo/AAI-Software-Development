"""AAI web application: REST API + offline single-page dashboard.

Security controls (spec sections 68-71):
* Every API route except login/health requires a session; permissions and project access are
  checked server-side per route.
* Session cookie: HttpOnly, SameSite=Strict; state-changing requests also need the
  ``X-CSRF-Token`` header matching the session.
* Security headers with a strict Content-Security-Policy (no external origins: offline, no CDN).
* No "local program" bypass and no default account.
"""

from __future__ import annotations

import hmac
import json
import re
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import PRODUCT_NAME, __version__
from ..agents.catalog import IMPLEMENTED_ADAPTERS
from ..app import Factory
from ..pipeline.engine import TEAM_WORKS
from ..approvals.autopilot import MODE as AUTOPILOT, AutopilotError
from ..approvals.engine import ApprovalError
from ..backup import create_backup, list_backups, verify_backup
from ..config import find_secret_keys
from ..llm.types import ChatMessage, ChatRequest, LLMError
from ..harness import runtime_bundle
from ..harness.policy import PolicyError
from ..orchestrator import live
from ..orchestrator.engine import OrchestratorError
from ..pipeline import delivery_report
from ..llm.manager import ManagerError
from ..prereq.detector import detect_all, gpu_status, system_resources
from ..security.auth import AuthError, LoginThrottle, User
from ..standup.meetings import KINDS as MEETING_KINDS
from ..integrations.connections import ConnectionError_
from ..integrations.email import EmailError
from ..operations.registry import OpsError
from ..workspace import human
from ..workspace.files import EditConflict
from ..security.redaction import redact_text
from ..security.rbac import CONFIRMERS, PERMISSIONS, PIPELINE_DECIDERS, RESERVED, ROLE_PERMISSIONS, STAGE_APPROVERS, can_access_project, \
    has_permission, permissions_for
from ..security.second_factor import SecondFactorNeeded
from .middleware import MB, BodyLimit, Compress

STATIC = Path(__file__).parent / "static"
COOKIE = "aai_session"


class LoginIn(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)
    code: str = Field("", max_length=40)  # second factor
    remember: bool = False  # stay signed in on this device


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


# A mock-up is a page an agent wrote: it is shown without scripts, addresses or forms.
PREVIEW_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; form-action 'none'; base-uri 'none'; sandbox"


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    scenario: str = "new_application"
    technology: dict[str, Any] = {}
    automation_mode: str | None = None
    source_path: str | None = None
    department: str | None = Field(None, max_length=120)
    profile: dict[str, str] = Field({}, max_length=20)  # type, business domain, complexity, priority: from the wizard


class AutomationIn(BaseModel):
    mode: str
    production: bool = False  # an option of 1.2.0; a person approves every production release now


class TaskIn(BaseModel):
    project_id: int
    title: str = Field(min_length=1, max_length=300)
    agent_id: str
    instructions: str = ""
    stage: str | None = None
    priority: int = Field(5, ge=1, le=9)
    depends_on: list[int] = []
    verify_commands: list[list[str]] = []
    max_attempts: int = Field(2, ge=1, le=5)


class ControlIn(BaseModel):
    action: str


class DecisionIn(BaseModel):
    decision: str
    artifact_sha: str
    comment: str = ""


class RuleIn(BaseModel):
    rule_key: str
    name: str
    description: str
    source: str = ""
    body: dict[str, Any] = {}


class RuleStatusIn(BaseModel):
    status: str
    comment: str = ""


class ScheduleIn(BaseModel):
    project_id: int
    name: str = Field(min_length=1, max_length=200)
    interval_minutes: int = Field(ge=5, le=60 * 24 * 31)
    first_run_at: str | None = None
    template: dict[str, Any]


class ConnectionIn(BaseModel):
    kind: str
    name: str = Field(min_length=1, max_length=100)
    project_id: int | None = None
    config: dict[str, Any]
    secret: str | None = Field(None, max_length=4000)


class ConnectionPatch(BaseModel):
    config: dict[str, Any] | None = None
    secret: str | None = Field(None, max_length=4000)
    enabled: bool | None = None


class PipelineIn(BaseModel):
    project_id: int
    request: str = Field(min_length=1, max_length=50000)
    title: str | None = Field(None, max_length=200)
    options: dict[str, Any] = {}


class AnswerIn(BaseModel):
    stage: str
    option_id: str | None = None
    notes: str = Field("", max_length=4000)
    custom: dict[str, Any] | None = None
    details: dict[str, Any] | None = None


class UploadIn(BaseModel):
    name: str = Field(..., max_length=200)
    data_base64: str = Field(..., max_length=14_000_000)


class DesignFeedbackIn(BaseModel):
    text: str = Field("", max_length=4000)
    files: list[UploadIn] = Field(default_factory=list, max_length=5)


class ConfirmIn(BaseModel):
    stage: str
    ok: bool
    note: str = Field("", max_length=4000)


class StageActionIn(BaseModel):
    stage: str
    note: str = Field("", max_length=4000)


class WsFileIn(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str
    base_sha: str | None = None  # the version that was opened; without it the file is saved as it is
    new: bool = False


class WsJobIn(BaseModel):
    kind: Literal["compile", "test", "start", "debug_app", "debug_test"]
    file: str = Field(default="", max_length=500)
    breakpoints: list[dict[str, Any]] = Field(default_factory=list, max_length=200)


class WsDebugIn(BaseModel):
    do: Literal["break", "clear", "continue", "step", "next", "out", "eval", "frame"]
    file: str = Field(default="", max_length=500)
    line: int = Field(default=0, ge=0)
    text: str = Field(default="", max_length=2000)
    at: int = Field(default=0, ge=0)


class WsRunIn(BaseModel):
    argv: list[str] = Field(min_length=1, max_length=50)
    cwd: str = "."


class WsReviewIn(BaseModel):
    action: str
    paths: list[str] | None = None
    keep: list[int] | None = None


class WsConversationIn(BaseModel):
    title: str = Field(default="Conversation", max_length=200)
    participants: list[str] = []


class WsMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    target: str = "all"


class WsCodeIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    path: str = Field(default="", max_length=500)
    selection: dict[str, Any] | None = None
    job: int | None = None


class WsPlanIn(BaseModel):
    accept: bool


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    language: str = "en"
    agent_id: str | None = None
    voice_id: str | None = None


class MeetingIn(BaseModel):
    kind: str = "daily"
    language: str = "en"
    title: str | None = Field(default=None, max_length=200)


class MeetingAgentIn(BaseModel):
    agent_id: str | None = None


class MeetingAskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    target: str = "all"


class MeetingInstructIn(BaseModel):
    action: str
    args: dict[str, Any] = {}


class ActionItemIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    owner_type: str = "user"
    owner: str = Field(min_length=1, max_length=100)
    due_date: str | None = None
    related: str | None = Field(default=None, max_length=200)


class StatusIn(BaseModel):
    status: str


class SprintIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    goal: str = ""
    start_date: str
    end_date: str


class StandupScheduleIn(BaseModel):
    time_of_day: str
    timezone: str = "Asia/Dubai"
    weekdays: list[int] = [0, 1, 2, 3, 4]
    language: str = "en"
    recipients: list[str] = ["project_manager"]
    reminder_minutes: int = Field(default=15, ge=0, le=240)
    auto_report: bool = True


class BlockerIn(BaseModel):
    description: str = Field(min_length=1, max_length=2000)
    waiting_on_type: str
    waiting_on: str = Field(min_length=1, max_length=200)
    severity: str = "medium"
    required_action: str = ""
    agent_id: str | None = None
    task_id: int | None = None


class SupportAskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: int | None = None
    engineering: bool = False  # also source code, logs and records; the public address ignores it


class PublicAskIn(SupportAskIn):
    visitor: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")


class SupportChannelIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    allowed_origins: list[str] = Field(min_length=1, max_length=20)


class TicketIn(BaseModel):
    summary: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = None
    contact: str | None = Field(default=None, max_length=200)


class NoteIn(BaseModel):
    note: str = Field("", max_length=4000)


class PublicTicketIn(TicketIn):
    visitor: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")


class ChangeRequestIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=20000)


class EnabledIn(BaseModel):
    enabled: bool


class MatrixIn(BaseModel):
    screen: str
    field: str
    parent_fields: list[str] = []
    body: dict[str, Any] = {}


class UserIn(BaseModel):
    username: str
    password: str
    display_name: str = ""
    email: str | None = None
    roles: list[str] = ["viewer"]
    projects: list[Any] = []


class EmailTestIn(BaseModel):
    to: str


class FunctionCallIn(BaseModel):
    params: dict[str, Any] = {}
    approval_id: int | None = None


class UserPatch(BaseModel):
    email: str | None = None
    roles: list[str] | None = None
    projects: list[Any] | None = None
    active: bool | None = None
    temporary_password: str | None = None
    department: str | None = Field(None, max_length=120)
    groups: list[str] | None = None


class AccessPolicyIn(BaseModel):
    resource: str
    roles: list[str] = []
    condition: dict[str, Any] = {}
    hidden_fields: list[str] = []
    description: str = Field("", max_length=500)


class LLMModelIn(BaseModel):
    id: str
    endpoint: str
    model: str
    context_window: int = 8192
    capabilities: list[str] = ["chat", "code", "json"]
    native_tools: bool = False


class LLMImportIn(BaseModel):
    source: str
    name: str
    sha256: str = ""
    ollama_create: bool = False


class LLMProcessIn(BaseModel):
    id: str
    engine: str
    port: int
    exe: str = ""
    endpoint: str = ""
    model_path: str = ""
    models_dir: str = ""
    context: int = 8192
    threads: int = 0
    gpu_layers: int = 0
    parallel: int = 1
    autostart: bool = False
    extra_args: list[str] = []


class LLMRoutesIn(BaseModel):
    routes: dict[str, list[str]]


class BenchIn(BaseModel):
    models: list[str]
    categories: list[str] = []


class LLMTestIn(BaseModel):
    purpose: str = "default"
    prompt: str = "Reply with the single word: ready"


class KillIn(BaseModel):
    on: bool


class Ctx:
    def __init__(self, user: User, csrf: str, session: dict[str, Any] | None = None) -> None:
        self.user, self.csrf, self.session = user, csrf, session or {}


def create_app(factory: Factory, *, start_workers: bool = True, secure_cookie: bool = False) -> FastAPI:
    f = factory

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        f.orchestrator.recover()
        if start_workers:
            threading.Thread(target=f.llm.autostart, daemon=True, name="llm-autostart").start()
            f.orchestrator.start_workers(int(f.settings.get("workers.count", 2)),
                                         float(f.settings.get("workers.poll_seconds", 1.0)))
            f.scheduler.start(float(f.settings.get("workers.scheduler_poll_seconds", 30)))
            f.pipelines.start_runner(float(f.settings.get("pipeline.poll_seconds", 3)))
            f.teams.start_runner(float(f.settings.get("pipeline.poll_seconds", 3)))
            f.voice_orch.start()
            f.commander.start()
        yield
        f.commander.stop()
        f.voice_orch.stop()
        f.teams.stop_runner()
        f.pipelines.stop_runner()
        f.scheduler.stop()
        f.orchestrator.stop_workers()
        f.jobs.stop_all()
        f.llm.shutdown()

    app = FastAPI(title=PRODUCT_NAME, version=__version__, docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.factory = f
    heartbeat = {"last": time.time()}
    throttle = LoginThrottle(int(f.settings.get("server.login_failures_per_address", 30)))

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Callable) -> Response:
        response = await call_next(request)
        preview_csp = response.headers.get("Content-Security-Policy") if response.headers.get("X-AAI-Preview") else None
        if preview_csp:  # sandboxed preview of generated pages (mock-ups, manual), framed only by AAI itself
            del response.headers["X-AAI-Preview"]
            response.headers["Content-Security-Policy"] = preview_csp + "; frame-ancestors 'self'"
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
        else:
            response.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data:; style-src 'self';"
                                                           " media-src 'self' blob:; script-src 'self'; connect-src 'self';"
                                                           " frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=(), payment=()"
        response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api") else "no-cache"
        return response

    app.add_middleware(BodyLimit, limit=max(1, int(f.settings.get("server.max_request_mb", 100))) * MB)
    app.add_middleware(Compress)

    @app.exception_handler(OrchestratorError)
    @app.exception_handler(ApprovalError)
    @app.exception_handler(AuthError)
    @app.exception_handler(ValueError)
    @app.exception_handler(PolicyError)
    async def domain_error(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)

    @app.exception_handler(LookupError)
    async def not_found_error(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=404)

    @app.exception_handler(OverflowError)
    async def number_too_large(_request: Request, _exc: Exception) -> JSONResponse:
        """A number that no database column can hold, for example an id with twenty digits in the address."""
        return JSONResponse({"ok": False, "message": "A number in the request is too large"}, status_code=400)

    @app.exception_handler(PermissionError)
    async def forbidden_error(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=403)

    # --- auth dependencies ---------------------------------------------------------
    def session(request: Request) -> Ctx:
        found = f.users.session(request.cookies.get(COOKIE))
        if not found:
            raise HTTPException(401, "Sign in required.")
        user, row = found
        csrf = row["csrf_token"]
        if request.method not in ("GET", "HEAD") and not hmac.compare_digest(
                (request.headers.get("x-csrf-token") or "").encode(), csrf.encode()):
            raise HTTPException(403, "Missing or invalid CSRF token.")
        if user.must_change_password and request.url.path not in ("/api/auth/password", "/api/auth/me",
                                                                    "/api/auth/logout"):
            raise HTTPException(403, "Change your temporary password first.")
        if request.url.path not in ("/api/auth/second-factor", "/api/auth/second-factor/confirm", "/api/auth/password",
                                    "/api/auth/me", "/api/auth/logout") and f.second_factor.must_set_up(user):
            raise HTTPException(403, "Your role needs a second factor. Set up your authenticator app first.")
        heartbeat["last"] = time.time()
        if request.method not in ("GET", "HEAD"):
            f.users.sessions.active(row)
        return Ctx(user, csrf, row)

    def send_cookie(response: Response, token: str, age: int, samesite: Any = "strict") -> None:
        response.set_cookie(COOKIE, token, httponly=True, samesite=samesite, secure=secure_cookie, max_age=age, path="/")

    def sign_in(response: Response, request: Request, user: User, remember: bool, samesite: Any = "strict") -> str:
        """Start a session and send its cookie; returns the CSRF token."""
        token, csrf = f.users.create_session(user, remember=remember, device=request.headers.get("user-agent", ""),
                                             address=request.client.host if request.client else "")
        policy = f.users.sessions.policy()
        long = remember and policy["remember"]
        send_cookie(response, token, int(policy["remember_days"] * 86400 if long else policy["hours"] * 3600), samesite)
        return csrf

    def session_state(ctx: Ctx, request: Request, response: Response) -> dict[str, Any]:
        """Renews the cookie and says when the session ends if nobody does anything."""
        token, age = f.users.sessions.renew(ctx.session, request.cookies.get(COOKIE, ""))
        if token:
            send_cookie(response, token, age)
        seconds, why = f.users.sessions.ends(ctx.session)
        return {"seconds": seconds, "why": why, "remembered": bool(ctx.session["remember"])}

    def need(permission: str) -> Callable[[Ctx], Ctx]:
        def dep(ctx: Ctx = Depends(session)) -> Ctx:
            if not has_permission(ctx.user.roles, permission):
                f.audit.record(actor=ctx.user.username, action="access.denied", result="denied",
                               details={"permission": permission})
                raise HTTPException(403, f"Permission '{permission}' required.")
            return ctx
        return dep

    def check_project(ctx: Ctx, project_id: int) -> None:
        if not can_access_project(ctx.user.roles, ctx.user.projects, project_id):
            raise HTTPException(403, "You are not assigned to this project.")
        if f.access.applicable(ctx.user, "projects"):  # record policy on projects (e.g. own department only)
            f.access.check(ctx.user, "projects", f.orchestrator.project(project_id))

    def visible_projects(ctx: Ctx) -> list[dict[str, Any]]:
        return f.access.filter(ctx.user, "projects", [p for p in f.orchestrator.projects()
                                                      if can_access_project(ctx.user.roles, ctx.user.projects, p["id"])])

    # --- public ----------------------------------------------------------------
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "product": PRODUCT_NAME, "version": __version__, "setup_required": f.users.count() == 0,
                "sign_in": {**f.auth.methods(), "remember_days": f.users.sessions.policy()["remember_days"] if f.users.sessions.policy()["remember"] else 0}}

    @app.get("/api/auth/sso/start")
    def sso_start(remember: bool = False) -> Response:
        if f.auth.oidc is None:
            raise HTTPException(404, "Single sign-on is not configured.")
        from fastapi.responses import RedirectResponse
        try:
            resp = RedirectResponse(f.auth.oidc.start(), status_code=302)
            if remember:  # kept in the browser until the identity provider sends the person back
                resp.set_cookie("aai_remember", "1", httponly=True, samesite="lax", secure=secure_cookie, max_age=900, path="/api/auth/sso")
            return resp
        except AuthError as e:
            raise HTTPException(502, str(e)) from None

    @app.get("/api/auth/sso/callback")
    def sso_callback(request: Request, code: str = "", state: str = "", error: str = "") -> Response:
        from fastapi.responses import RedirectResponse
        if error or not code:
            return RedirectResponse("/#/login?sso_error=" + (error or "cancelled")[:60], status_code=302)
        try:
            user = f.auth.sso_finish(code, state)
        except AuthError as e:
            f.audit.record(actor="sso", action="auth.login", result="failed", details={"error": str(e)[:200]})
            raise HTTPException(401, str(e)) from None
        resp = RedirectResponse("/", status_code=302)
        sign_in(resp, request, user, request.cookies.get("aai_remember") == "1", "lax")
        resp.delete_cookie("aai_remember", path="/api/auth/sso")
        f.audit.record(actor=user.username, action="auth.login", details={"source": "oidc",
                                                                          "ip": request.client.host if request.client else None})
        return resp

    @app.post("/api/auth/login")
    def login(body: LoginIn, response: Response, request: Request) -> Any:
        address = request.client.host if request.client else "?"
        if throttle.blocked(address):
            raise HTTPException(429, "Too many failed sign-ins from this address. Wait five minutes and try again.")
        try:
            user = f.auth.authenticate(body.username, body.password)
            f.second_factor.verify(user, body.code)
        except SecondFactorNeeded as e:
            return JSONResponse({"ok": False, "message": str(e), "second_factor": True}, status_code=401)
        except AuthError as e:
            throttle.failed(address)
            f.audit.record(actor=body.username[:100], action="auth.login", result="failed",
                           details={"ip": request.client.host if request.client else None})
            raise HTTPException(401, str(e)) from None
        csrf = sign_in(response, request, user, body.remember)
        f.audit.record(actor=user.username, action="auth.login",
                       details={"ip": request.client.host if request.client else None})
        return {"user": user.public(), "csrf": csrf, "permissions": sorted(permissions_for(user.roles)),
                "second_factor": f.second_factor.on(user.id), "second_factor_needed": f.second_factor.must_set_up(user)}

    # --- session ------------------------------------------------------------------
    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response, ctx: Ctx = Depends(session)) -> dict[str, Any]:
        f.users.end_session(request.cookies.get(COOKIE, ""))
        response.delete_cookie(COOKIE, path="/")
        f.audit.record(actor=ctx.user.username, action="auth.logout")
        return {"ok": True}

    @app.get("/api/auth/me")
    def me(request: Request, response: Response, ctx: Ctx = Depends(session)) -> dict[str, Any]:
        return {"session": session_state(ctx, request, response), "user": ctx.user.public(), "csrf": ctx.csrf, "permissions": sorted(permissions_for(ctx.user.roles)),
                "second_factor": f.second_factor.on(ctx.user.id), "second_factor_needed": f.second_factor.must_set_up(ctx.user)}

    @app.post("/api/auth/password")
    def change_password(body: PasswordIn, ctx: Ctx = Depends(session)) -> dict[str, Any]:
        f.users.authenticate(ctx.user.username, body.current_password)
        f.users.set_password(ctx.user.id, body.new_password)
        f.audit.record(actor=ctx.user.username, action="auth.password_change")
        return {"ok": True, "message": "Password changed. Sign in again."}

    @app.get("/api/heartbeat")
    def beat(request: Request, response: Response, active: bool = False, ctx: Ctx = Depends(session)) -> dict[str, Any]:
        """Every open page asks once a minute. ``active``: a person used the keyboard or mouse since the last time."""
        if active:
            f.users.sessions.active(ctx.session)
        return {"ok": True, "session": session_state(ctx, request, response)}

    @app.get("/api/auth/sessions")
    def my_sessions(ctx: Ctx = Depends(session)) -> list[dict[str, Any]]:
        return [{"id": r["token_hash"][:16], "here": r["token_hash"] == ctx.session["token_hash"], "remembered": bool(r["remember"]),
                 **{k: r[k] for k in ("created_at", "last_seen_at", "expires_at", "device", "address")}} for r in f.users.sessions.of_user(ctx.user.id)]

    @app.delete("/api/auth/sessions/{sid}")
    def end_my_session(sid: str, ctx: Ctx = Depends(session)) -> dict[str, Any]:
        if not f.users.sessions.delete(ctx.user.id, sid):
            raise HTTPException(404, "This session has already ended.")
        f.audit.record(actor=ctx.user.username, action="auth.session_ended")
        return {"ok": True}

    # --- dashboard ------------------------------------------------------------------
    @app.get("/api/dashboard")
    def dashboard(project_id: int | None = None, ctx: Ctx = Depends(need("dashboard.view"))) -> dict[str, Any]:
        if project_id:
            check_project(ctx, project_id)
        stats = f.orchestrator.stats(project_id)
        agents = f.catalog.list()
        stats["agents_total"] = len(agents)
        stats["agents_available"] = sum(a["available"] for a in agents)
        stats["llm_endpoints"] = [{"endpoint": e, "blocked": True} for e in f.gateway.blocked_endpoints()]
        stats["llm_usage"] = f.gateway.usage_summary()[:10]
        stats["llm_performance"] = f.gateway.performance_window()
        stats["recent_tasks"] = [{k: t[k] for k in ("id", "project_id", "title", "agent_id", "status", "stage",
                                                    "created_at", "finished_at", "error")}
                                 for t in f.orchestrator.task_list(project_id, limit=15)
                                 if can_access_project(ctx.user.roles, ctx.user.projects, t["project_id"])]
        stats["audit_chain"] = f.audit.status()
        stats["data_label"] = "live"  # the dashboard never shows demonstration data
        return stats

    @app.get("/api/command-centre")
    def command_centre(project_id: int | None = None, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        """Deliveries, quality, trend and system health for the dashboard: only the projects this person may see."""
        if project_id:
            check_project(ctx, project_id)
        return f.overview.view([p for p in visible_projects(ctx) if not project_id or p["id"] == project_id])

    @app.get("/api/live")
    def live_view(project_id: int | None = None, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        """What the agents do now and how far the projects are; the screens ask for it every few seconds."""
        if project_id:
            check_project(ctx, project_id)
        view = live.snapshot(f.db, [p for p in visible_projects(ctx) if not project_id or p["id"] == project_id],
                             f.orchestrator.holds())
        view["tasks"] = f.access.filter(ctx.user, "tasks", view["tasks"])
        return view

    # --- projects ---------------------------------------------------------------------
    @app.get("/api/projects")
    def list_projects(ctx: Ctx = Depends(need("project.read"))) -> list[dict[str, Any]]:
        return visible_projects(ctx)

    @app.post("/api/projects")
    def new_project(body: ProjectIn, ctx: Ctx = Depends(need("project.create"))) -> dict[str, Any]:
        data = body.model_dump(exclude={"profile"})
        if any(len(k) > 40 or len(v) > 300 for k, v in body.profile.items()):
            raise HTTPException(400, "A value of the project profile is too long.")
        autopilot = data["automation_mode"] == AUTOPILOT
        if autopilot:
            if not set(ctx.user.roles) & PIPELINE_DECIDERS:
                raise HTTPException(403, "Only administrators, product owners, project managers or technical leads can"
                                         " choose the Fully automated mode")
            data["automation_mode"] = "fully_automatic"
        pid = f.orchestrator.create_project(created_by=ctx.user.username, **data)
        if body.profile:
            f.db.execute("UPDATE projects SET profile=? WHERE id=?", (json.dumps(body.profile, ensure_ascii=False), pid))
        if autopilot:
            f.approvals.autopilot.set(pid, AUTOPILOT, user=ctx.user)
        if "administrator" not in ctx.user.roles and pid not in ctx.user.projects:
            f.users.update(ctx.user.id, projects=list(ctx.user.projects) + [pid])
        return f.orchestrator.project(pid)

    @app.get("/api/projects/{pid}")
    def get_project(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        p = f.orchestrator.project(pid)
        p["knowledge"] = f.knowledge.stats(pid)
        p["workspace"] = str(f.orchestrator.workspace(pid))
        p["autopilot"] = f.approvals.autopilot.state(pid)
        return p

    @app.post("/api/projects/{pid}/automation")
    def project_automation(pid: int, body: AutomationIn, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        """Which decisions AAI waits for in this project; also for a project whose delivery is running."""
        check_project(ctx, pid)
        if body.production:
            raise HTTPException(400, "A person approves every production release. AAI cannot release without asking.")
        try:
            state = f.approvals.autopilot.set(pid, body.mode, user=ctx.user)
        except AutopilotError as e:
            raise HTTPException(400, str(e)) from e
        approved = f.approvals.approve_waiting(pid)
        f.orchestrator.sync_approvals()
        f.pipelines.wake()
        return {"automation_mode": body.mode, "autopilot": state, "approved_now": approved}

    @app.post("/api/projects/{pid}/index")
    def index_project(pid: int, ctx: Ctx = Depends(need("knowledge.index"))) -> dict[str, Any]:
        check_project(ctx, pid)
        stats = f.knowledge.index(pid, f.orchestrator.workspace(pid))
        f.audit.record(actor=ctx.user.username, action="knowledge.index", project_id=pid, details=stats)
        return stats

    @app.get("/api/projects/{pid}/search")
    def search(pid: int, q: str, ctx: Ctx = Depends(need("project.read"))) -> list[dict[str, Any]]:
        check_project(ctx, pid)
        return f.knowledge.search(pid, q, limit=30)

    @app.get("/api/projects/{pid}/impact")
    def impact(pid: int, symbol: str, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.knowledge.impact(pid, symbol)

    @app.get("/api/projects/{pid}/rules")
    def rules(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"rules": [routes_engineering.with_checks(r) for r in f.knowledge.rules(pid)],
                "conflicts": f.knowledge.rule_conflicts(pid), "may_decide": bool(
                    set(ctx.user.roles) & STAGE_APPROVERS["business_rules"])}

    @app.post("/api/projects/{pid}/rules")
    def add_rule(pid: int, body: RuleIn, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        rid = f.knowledge.upsert_rule(pid, body.rule_key, body.name, body.description, body=body.body,
                                      source=body.source, created_by=ctx.user.username)
        f.audit.record(actor=ctx.user.username, action="rule.upsert", project_id=pid, target=body.rule_key)
        return {"id": rid}

    @app.post("/api/rules/{rid}/status")
    def rule_status(rid: int, body: RuleStatusIn, ctx: Ctx = Depends(session)) -> dict[str, Any]:
        rule = f.db.one("SELECT project_id, rule_key FROM business_rules WHERE id=?", (rid,))
        if not rule:
            raise HTTPException(404, "Rule not found")
        check_project(ctx, rule["project_id"])
        decides = body.status in ("approved", "retired")
        if decides and not set(ctx.user.roles) & STAGE_APPROVERS["business_rules"]:
            raise HTTPException(403, "Only business analysts or product owners approve or retire business rules.")
        if not has_permission(ctx.user.roles, "project.write") and not decides:
            raise HTTPException(403, "Permission 'project.write' required.")
        try:
            f.knowledge.set_rule_status(rid, body.status, by=ctx.user.username, comment=body.comment,
                                        separate="business_rules" in f.approvals.separated)
        except ValueError as e:
            raise HTTPException(409, str(e)) from None
        f.audit.record(actor=ctx.user.username, action="rule.status", project_id=rule["project_id"],
                       target=rule["rule_key"], details={"status": body.status, "comment": body.comment[:500]})
        return {"ok": True}

    @app.get("/api/projects/{pid}/matrix")
    def matrix(pid: int, screen: str | None = None, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        rows = f.knowledge.data_matrix(pid, screen)
        order: dict[str, Any] = {}
        for s in sorted({r["screen"] for r in rows}):
            try:
                order[s] = f.knowledge.dependency_order(pid, s)
            except ValueError as e:
                order[s] = {"error": str(e)}
        return {"rows": rows, "order": order}

    @app.post("/api/projects/{pid}/matrix")
    def add_matrix(pid: int, body: MatrixIn, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        f.knowledge.upsert_matrix_row(pid, body.screen, body.field, body.parent_fields, body.body)
        f.audit.record(actor=ctx.user.username, action="matrix.upsert", project_id=pid,
                       target=f"{body.screen}.{body.field}")
        return {"ok": True}

    # --- agents & tasks ----------------------------------------------------------------
    @app.get("/api/agents")
    def agents(ctx: Ctx = Depends(need("dashboard.view"))) -> dict[str, Any]:
        return {"agents": f.catalog.list(), "tools": f.registry.describe(),
                "implemented_adapters": sorted(IMPLEMENTED_ADAPTERS)}

    @app.get("/api/tasks")
    def tasks(project_id: int | None = None, status: str | None = None, view: str = "full",
              ctx: Ctx = Depends(need("project.read"))) -> list[dict[str, Any]]:
        if project_id:
            check_project(ctx, project_id)
        read = f.orchestrator.task_list if view == "list" else f.orchestrator.tasks
        return f.access.filter(ctx.user, "tasks", [t for t in read(project_id, status)
                                                   if can_access_project(ctx.user.roles, ctx.user.projects, t["project_id"])])

    @app.post("/api/tasks")
    def new_task(body: TaskIn, ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        check_project(ctx, body.project_id)
        tid = f.orchestrator.create_task(created_by=ctx.user.username, **body.model_dump())
        return f.orchestrator.task(tid)

    @app.get("/api/tasks/{tid}")
    def get_task(tid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        t = f.access.check(ctx.user, "tasks", f.orchestrator.task(tid))
        check_project(ctx, t["project_id"])
        cp = f.db.one("SELECT step, updated_at FROM checkpoints WHERE task_id=?", (tid,))
        t["checkpoint"] = cp
        return t

    @app.get("/api/tasks/{tid}/events")
    def task_events(tid: int, after: int = 0, ctx: Ctx = Depends(need("project.read"))) -> list[dict[str, Any]]:
        t = f.orchestrator.task(tid)
        check_project(ctx, t["project_id"])
        f.access.check(ctx.user, "tasks", t)
        return f.orchestrator.events(tid, after)

    @app.get("/api/projects/{pid}/development-progress")
    def project_development_progress(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        row = f.db.one("SELECT id FROM tasks WHERE project_id=? AND agent_id=? ORDER BY "
                       "CASE WHEN status IN ('running','pause_requested','cancel_requested','queued','paused') "
                       "THEN 0 ELSE 1 END, id DESC LIMIT 1", (pid, "autonomous_coding"))
        if not row:
            return {"task_id": None}
        task = f.access.check(ctx.user, "tasks", f.orchestrator.task(row["id"]))
        from ..harness.development_progress import snapshot
        return snapshot(f.db, f.orchestrator.workspace(pid), task)

    @app.get("/api/tasks/{tid}/development-progress")
    def development_progress(tid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        task = f.access.check(ctx.user, "tasks", f.orchestrator.task(tid))
        check_project(ctx, task["project_id"])
        if task["agent_id"] != "autonomous_coding":
            raise HTTPException(400, "Not a development task")
        from ..harness.development_progress import snapshot
        return snapshot(f.db, f.orchestrator.workspace(task["project_id"]), task)

    @app.post("/api/tasks/{tid}/control")
    def control(tid: int, body: ControlIn, ctx: Ctx = Depends(need("task.control"))) -> dict[str, Any]:
        t = f.orchestrator.task(tid)
        check_project(ctx, t["project_id"])
        f.access.check(ctx.user, "tasks", t)
        if body.action == "retry" and t["status"] in ("failed", "cancelled", "blocked"):
            st = f.pipelines.stage_of_task(tid)
            if st and st["key"] == "development":
                # fix v23: Retry on the task page of a pipeline's development task does what Retry on its row does
                # (a whole-app task starts afresh with current instructions instead of resuming old ones).
                f.pipelines.retry(st["pipeline_id"], st["key"], user=ctx.user)
                return {"status": "retried_by_pipeline", "pipeline_id": st["pipeline_id"]}
        return {"status": f.orchestrator.control(tid, body.action, ctx.user.username)}

    # --- approvals ---------------------------------------------------------------------
    @app.get("/api/approvals")
    def approvals(status: str | None = None, limit: int | None = None, project_id: int | None = None,
                  ctx: Ctx = Depends(need("project.read"))) -> list[dict[str, Any]]:
        if project_id:
            check_project(ctx, project_id)
        return f.access.filter(ctx.user, "approvals", [a for a in f.approvals.list(status=status, project_id=project_id,
                                                                                    limit=limit)
                                                       if can_access_project(ctx.user.roles, ctx.user.projects,
                                                                             a["project_id"])])

    def _criteria_tree(ws: Path, tfs: dict[str, Any] | None = None, tests: bool = True) -> dict[str, Any]:
        """User story -> acceptance criteria -> test cases, read from the project's documents."""
        from ..pipeline import criteria

        def load(name: str) -> Any:
            try:
                return json.loads((ws / "docs/aai" / name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return []
        return criteria.tree(load("user_stories.json"), load("test_cases.json") if tests else [], tfs)

    @app.get("/api/approvals/{aid}")
    def approval(aid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        a = f.approvals.get(aid)
        check_project(ctx, a["project_id"])
        a = f.access.check(ctx.user, "approvals", a)
        if a["status"] == "pending":
            a["conflict"] = f.approvals.conflict(f.approvals.get(aid), ctx.user.username)
        if a["task_id"]:
            t = f.orchestrator.task(a["task_id"])
            a["artifact"] = {k: t[k] for k in ("title", "instructions", "agent_id", "stage", "verify_commands")}
            a["current_sha"] = f.orchestrator.task_hash(a["task_id"])
        elif (a["artifact_ref"] or "").startswith("function:"):  # a business function call waiting for approval
            req = f.db.one("SELECT name, params, actor FROM ops_calls WHERE approval_id=? ORDER BY id LIMIT 1", (aid,))
            try:
                fn = f.functions.get(int(a["artifact_ref"].split(":", 1)[1]))
            except (OpsError, ValueError):
                fn = {}
            a["artifact"] = {"function": fn.get("name"), "description": fn.get("description"),
                             "kind": fn.get("kind"), "target": fn.get("path") or fn.get("command"),
                             "method": fn.get("method"), "parameters": json.loads(req["params"]) if req else None,
                             "requested_by": req["actor"] if req else a["requested_by"]}
        elif (a["artifact_ref"] or "").startswith("team_merge:"):  # work of an AI team, still on its own branch
            shown = f.teams.documents(int(a["artifact_ref"].split(":", 1)[1]))
            a["documents"], a["diff"], a["files"] = shown["documents"], shown["diff"], shown["files"]
            a["team_merge"], a["mockups"] = int(a["artifact_ref"].split(":", 1)[1]), shown["mockups"]
        else:  # pipeline approvals reference documents in the project workspace: show what is being approved
            ws = f.orchestrator.workspace(a["project_id"]).resolve()
            docs = []
            for ref in (a["artifact_ref"] or "").split(", "):
                path = (ws / ref).resolve()
                if ref.startswith("docs/aai/") and ws in path.parents and path.is_file():
                    text = path.read_text(encoding="utf-8", errors="replace")
                    docs.append({"path": ref, "content": text[:50000], "truncated": len(text) > 50000})
            a["documents"] = docs
            if any(x["path"] in ("docs/aai/user_stories.json", "docs/aai/test_cases.json") for x in docs):
                a["criteria_tree"] = _criteria_tree(ws, tests=any(x["path"] == "docs/aai/test_cases.json" for x in docs))
        return a

    @app.post("/api/approvals/{aid}/decide")
    def decide(aid: int, body: DecisionIn, ctx: Ctx = Depends(need("approval.decide"))) -> dict[str, Any]:
        a = f.approvals.get(aid)
        check_project(ctx, a["project_id"])
        f.access.check(ctx.user, "approvals", a)
        status = f.approvals.decide(aid, ctx.user, body.decision, artifact_sha=body.artifact_sha, comment=body.comment)
        f.audit.record(actor=ctx.user.username, action="approval.decide", project_id=a["project_id"],
                       target=f"approval:{aid}", details={"decision": body.decision, "status": status})
        f.orchestrator.sync_approvals()
        return {"status": status}

    @app.post("/api/approvals/{aid}/remind")
    def remind(aid: int, ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        a = f.approvals.get(aid)
        check_project(ctx, a["project_id"])
        try:
            return f.mailer.approval_email(a, actor=ctx.user.username, reminder=True)
        except EmailError as e:
            raise HTTPException(400, str(e)) from None

    # --- business functions (AI Application Operations) --------------------------------
    def ops(fn: Any, *a: Any, **kw: Any) -> Any:
        try:
            return fn(*a, **kw)
        except OpsError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/projects/{pid}/functions")
    def functions(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"functions": f.functions.list(pid), "calls": f.functions.calls(pid)}

    @app.post("/api/projects/{pid}/functions")
    def new_function(pid: int, body: dict[str, Any], ctx: Ctx = Depends(need("integrations.manage"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"id": ops(f.functions.create, pid, body, actor=ctx.user.username)}

    @app.patch("/api/functions/{fid}")
    def toggle_function(fid: int, body: dict[str, Any], ctx: Ctx = Depends(need("integrations.manage"))) -> dict[str, Any]:
        check_project(ctx, ops(f.functions.get, fid)["project_id"])
        f.functions.set_enabled(fid, bool(body.get("enabled")), actor=ctx.user.username)
        return {"ok": True}

    @app.delete("/api/functions/{fid}")
    def delete_function(fid: int, ctx: Ctx = Depends(need("integrations.manage"))) -> dict[str, Any]:
        check_project(ctx, ops(f.functions.get, fid)["project_id"])
        f.functions.delete(fid, actor=ctx.user.username)
        return {"ok": True}

    @app.post("/api/functions/{fid}/call")
    def call_function(fid: int, body: FunctionCallIn, ctx: Ctx = Depends(need("task.control"))) -> dict[str, Any]:
        fn = ops(f.functions.get, fid)
        check_project(ctx, fn["project_id"])
        return ops(f.functions.call, fn["project_id"], fn["name"], body.params, actor=ctx.user.username,
                   approval_id=body.approval_id)

    # --- e-mail ------------------------------------------------------------------------
    @app.get("/api/email/log")
    def email_log(limit: int = 100, ctx: Ctx = Depends(need("integrations.manage"))) -> list[dict[str, Any]]:
        return f.mailer.log(min(limit, 500))

    @app.post("/api/email/test")
    def email_test(body: EmailTestIn, ctx: Ctx = Depends(need("integrations.manage"))) -> dict[str, Any]:
        try:
            return f.mailer.send([body.to], "[AAI] Test message", "This is a test message from AAI Software Development."
                                 f" It was sent by {ctx.user.username} from the Integration Manager.",
                                 actor=ctx.user.username, kind="test")
        except EmailError as e:
            raise HTTPException(400, str(e)) from None

    # --- LLM ---------------------------------------------------------------------------
    @app.get("/api/llm")
    def llm(ctx: Ctx = Depends(need("dashboard.view"))) -> dict[str, Any]:
        return {"config": f.settings.data["llm"], "health": f.gateway.health(), "usage": f.gateway.usage_summary(),
                "blocked_endpoints": f.gateway.blocked_endpoints(), "performance": f.gateway.performance_window()}

    @app.put("/api/llm")
    def update_llm(body: dict[str, Any], ctx: Ctx = Depends(need("llm.manage"))) -> dict[str, Any]:
        if find_secret_keys(body):
            raise HTTPException(400, "Secrets cannot be stored in configuration; use the secret store.")
        before = f.settings.data["llm"]
        f.settings.update({"llm": body}, replace=("llm",))
        f.reload_llm()
        f.audit.record(actor=ctx.user.username, action="llm.config", details={"before": before, "after": body})
        return {"ok": True}

    @app.post("/api/llm/test")
    def test_llm(body: LLMTestIn, ctx: Ctx = Depends(need("llm.manage"))) -> dict[str, Any]:
        try:
            r = f.gateway.chat(body.purpose, ChatRequest([ChatMessage("user", body.prompt)], max_tokens=64))
        except LLMError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "model": r.model_id, "reply": r.content[:500], "latency_ms": r.latency_ms,
                "tokens": r.prompt_tokens + r.completion_tokens}

    # --- Local LLM Manager ---------------------------------------------------------------
    def llm_call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except (ManagerError, ValueError) as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/llm/monitor")
    def llm_monitor(ctx: Ctx = Depends(need("dashboard.view"))) -> dict[str, Any]:
        return f.llm.monitor()

    @app.get("/api/llm/engines")
    def llm_engines(ctx: Ctx = Depends(need("llm.manage"))) -> list[dict[str, Any]]:
        return f.llm.engines()

    @app.get("/api/llm/models")
    def llm_models(ctx: Ctx = Depends(need("dashboard.view"))) -> dict[str, Any]:
        return f.llm.discover()

    @app.post("/api/llm/models")
    def llm_model_register(body: LLMModelIn, ctx: Ctx = Depends(need("llm.manage"))) -> dict[str, Any]:
        return llm_call(f.llm.register_model, body.model_dump(), actor=ctx.user.username)

    @app.delete("/api/llm/models/{mid}")
    def llm_model_remove(mid: str, ctx: Ctx = Depends(need("llm.manage"))) -> dict[str, Any]:
        llm_call(f.llm.remove_model, mid, actor=ctx.user.username)
        return {"ok": True}

    @app.post("/api/llm/models/import")
    def llm_model_import(body: LLMImportIn, ctx: Ctx = Depends(need("llm.manage"))) -> dict[str, Any]:
        return llm_call(f.llm.import_model, body.source, name=body.name, sha256=body.sha256,
                        actor=ctx.user.username, ollama_create=body.ollama_create)

    @app.put("/api/llm/routes")
    def llm_routes(body: LLMRoutesIn, ctx: Ctx = Depends(need("llm.manage"))) -> dict[str, Any]:
        return {"routes": llm_call(f.llm.set_routes, body.routes, actor=ctx.user.username)}

    @app.get("/api/llm/processes")
    def llm_processes(ctx: Ctx = Depends(need("dashboard.view"))) -> list[dict[str, Any]]:
        return f.llm.processes()

    @app.post("/api/llm/processes")
    def llm_process_save(body: LLMProcessIn, ctx: Ctx = Depends(need("llm.manage"))) -> dict[str, Any]:
        return llm_call(f.llm.save_process, body.model_dump(), actor=ctx.user.username)

    @app.delete("/api/llm/processes/{pid_}")
    def llm_process_delete(pid_: str, ctx: Ctx = Depends(need("llm.manage"))) -> dict[str, Any]:
        llm_call(f.llm.delete_process, pid_, actor=ctx.user.username)
        return {"ok": True}

    @app.post("/api/llm/processes/{pid_}/{op}")
    def llm_process_control(pid_: str, op: str, ctx: Ctx = Depends(need("llm.manage"))) -> dict[str, Any]:
        if op not in ("start", "stop", "restart"):
            raise HTTPException(404, "Unknown operation")
        return llm_call(getattr(f.llm, op), pid_, actor=ctx.user.username)

    @app.get("/api/llm/processes/{pid_}/log")
    def llm_process_log(pid_: str, ctx: Ctx = Depends(need("llm.manage"))) -> dict[str, Any]:
        llm_call(f.llm._proc_cfg, pid_)
        return {"log": f.llm.log_tail(pid_, 200)}

    @app.get("/api/llm/benchmarks")
    def bench_list(ctx: Ctx = Depends(need("dashboard.view"))) -> dict[str, Any]:
        return {"suite": f.benchmarks.suite(), "runs": f.benchmarks.runs(), "latest": f.benchmarks.latest_scores()}

    @app.post("/api/llm/benchmarks")
    def bench_start(body: BenchIn, ctx: Ctx = Depends(need("llm.manage"))) -> dict[str, Any]:
        return {"id": llm_call(f.benchmarks.start, body.models, body.categories or None, actor=ctx.user.username)}

    @app.get("/api/llm/benchmarks/recommendations")
    def bench_recommend(ctx: Ctx = Depends(need("dashboard.view"))) -> list[dict[str, Any]]:
        return f.benchmarks.recommendations()

    @app.get("/api/llm/benchmarks/{rid}")
    def bench_detail(rid: int, ctx: Ctx = Depends(need("dashboard.view"))) -> dict[str, Any]:
        return llm_call(f.benchmarks.run_detail, rid)

    @app.post("/api/llm/benchmarks/{rid}/cancel")
    def bench_cancel(rid: int, ctx: Ctx = Depends(need("llm.manage"))) -> dict[str, Any]:
        f.benchmarks.cancel(rid)
        return {"ok": True}

    # --- scheduler -----------------------------------------------------------------------
    @app.get("/api/schedules")
    def schedules(project_id: int | None = None, ctx: Ctx = Depends(need("project.read"))) -> list[dict[str, Any]]:
        if project_id:
            check_project(ctx, project_id)
        return [s for s in f.scheduler.list(project_id)
                if can_access_project(ctx.user.roles, ctx.user.projects, s["project_id"])]

    @app.post("/api/schedules")
    def new_schedule(body: ScheduleIn, ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        check_project(ctx, body.project_id)
        sid = f.scheduler.create(project_id=body.project_id, name=body.name, interval_minutes=body.interval_minutes,
                                 template=body.template, created_by=ctx.user.username, first_run_at=body.first_run_at)
        return f.scheduler.get(sid)

    @app.post("/api/schedules/{sid}/enabled")
    def schedule_enabled(sid: int, body: EnabledIn, ctx: Ctx = Depends(need("task.control"))) -> dict[str, Any]:
        check_project(ctx, f.scheduler.get(sid)["project_id"])
        f.scheduler.set_enabled(sid, body.enabled, ctx.user.username)
        return f.scheduler.get(sid)

    @app.delete("/api/schedules/{sid}")
    def schedule_delete(sid: int, ctx: Ctx = Depends(need("task.control"))) -> dict[str, Any]:
        check_project(ctx, f.scheduler.get(sid)["project_id"])
        f.scheduler.delete(sid, ctx.user.username)
        return {"ok": True}

    # --- lifecycle pipelines ----------------------------------------------------------------
    def pipeline_for(ctx: Ctx, pid: int) -> dict[str, Any]:
        p = f.pipelines.get(pid)
        check_project(ctx, p["project_id"])
        return p

    # --- production support assistant (M13) -----------------------------------------------------
    def support_conv_for(ctx: Ctx, cid: int) -> dict[str, Any]:
        conv = f.support.conversation(cid)
        check_project(ctx, conv["project_id"])
        return conv

    @app.get("/api/projects/{pid}/support")
    def support_overview(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"channels": f.support.channels(pid),
                "tickets": f.access.filter(ctx.user, "support_tickets", f.support.tickets(pid)),
                "conversations": f.support.conversations(pid)}

    @app.post("/api/projects/{pid}/support/ask")
    def support_ask(pid: int, body: SupportAskIn, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.support.ask(pid, body.question, visitor=ctx.user.username, audience="engineering" if body.engineering else "staff",
                             conversation_id=body.conversation_id)

    @app.get("/api/support/conversations/{cid}")
    def support_conversation(cid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        return support_conv_for(ctx, cid)

    @app.post("/api/projects/{pid}/support/channels")
    def support_new_channel(pid: int, body: SupportChannelIn, ctx: Ctx = Depends(need("support.manage"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.support.create_channel(pid, name=body.name, allowed_origins=body.allowed_origins,
                                        user=ctx.user.username)

    @app.post("/api/support/channels/{cid}/enabled")
    def support_channel_enabled(cid: int, body: EnabledIn, ctx: Ctx = Depends(need("support.manage"))) -> dict[str, Any]:
        row = f.db.one("SELECT project_id FROM support_channels WHERE id=?", (cid,))
        if not row:
            raise HTTPException(404, "Channel not found")
        check_project(ctx, row["project_id"])
        f.support.set_channel_enabled(cid, body.enabled, ctx.user.username)
        return {"ok": True}

    @app.post("/api/projects/{pid}/support/tickets")
    def support_new_ticket(pid: int, body: TicketIn, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"id": f.support.create_ticket(pid, summary=body.summary, user=ctx.user.username,
                                              conversation_id=body.conversation_id, contact=body.contact)}

    @app.post("/api/support/tickets/{tid}/close")
    def support_close_ticket(tid: int, body: NoteIn, ctx: Ctx = Depends(need("support.manage"))) -> dict[str, Any]:
        tk = f.support.ticket(tid)
        check_project(ctx, tk["project_id"])
        f.access.check(ctx.user, "support_tickets", tk)
        f.support.close_ticket(tid, user=ctx.user.username, note=body.note or "")
        return {"ok": True}

    @app.post("/api/support/tickets/{tid}/change-request")
    def support_ticket_cr(tid: int, ctx: Ctx = Depends(need("support.manage"))) -> dict[str, Any]:
        tk = f.support.ticket(tid)
        check_project(ctx, tk["project_id"])
        f.access.check(ctx.user, "support_tickets", tk)
        if not has_permission(ctx.user.roles, "task.create"):
            raise HTTPException(403, "Permission 'task.create' required.")
        return {"change_request_id": f.support.ticket_to_change_request(tid, user=ctx.user)}

    # --- Development Workspace ----------------------------------------------------------------
    @app.get("/api/projects/{pid}/ws/tree")
    def ws_tree(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"files": f.ws_files.tree(pid), "busy_task": f.orchestrator.busy_task(pid),
                "hold": f.orchestrator.holds().get(pid), "by_hand": human.files(f.orchestrator.workspace(pid))}

    @app.get("/api/projects/{pid}/ws/file")
    def ws_read(pid: int, path: str, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        out = f.ws_files.read(pid, path)
        out["outline"] = f.ws_files.outline(pid, path)
        return out

    @app.put("/api/projects/{pid}/ws/file")
    def ws_write(pid: int, body: WsFileIn, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        try:
            return f.ws_files.write(pid, body.path, body.content, actor=ctx.user.username, checkpoints=f.checkpoints,
                                    base_sha=body.base_sha, new=body.new)
        except EditConflict as e:
            raise HTTPException(409, str(e)) from None

    @app.delete("/api/projects/{pid}/ws/file")
    def ws_delete(pid: int, path: str, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.ws_files.delete(pid, path, actor=ctx.user.username, checkpoints=f.checkpoints)

    @app.post("/api/projects/{pid}/ws/hand-back")
    def ws_hand_back(pid: int, path: str, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.ws_files.hand_back(pid, path, actor=ctx.user.username)

    @app.post("/api/projects/{pid}/ws/hold")
    def ws_hold(pid: int, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        """'Pause agents and edit': the project's agents stop at a safe point and wait until the person is done."""
        check_project(ctx, pid)
        if not has_permission(ctx.user.roles, "task.control"):
            raise PermissionError("Pausing the agents needs the permission task.control")
        return {"hold": f.orchestrator.hold(pid, ctx.user.username), "busy_task": f.orchestrator.busy_task(pid)}

    @app.post("/api/projects/{pid}/ws/release")
    def ws_release(pid: int, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        if not has_permission(ctx.user.roles, "task.control"):
            raise PermissionError("Resuming the agents needs the permission task.control")
        return {"resumed": f.orchestrator.release(pid, ctx.user.username)}

    @app.get("/api/projects/{pid}/ws/search")
    def ws_search(pid: int, q: str, kind: str = "text", regex: bool = False,
                  ctx: Ctx = Depends(need("project.read"))) -> list[dict[str, Any]]:
        check_project(ctx, pid)
        if kind == "files":
            return [{"path": p} for p in f.ws_files.find_files(pid, q)]
        if kind == "symbols":
            return f.ws_files.symbols(pid, q)
        return f.ws_files.grep(pid, q, regex=regex)

    @app.get("/api/projects/{pid}/ws/deps")
    def ws_deps(pid: int, path: str, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.ws_files.dependencies(pid, path)

    @app.post("/api/projects/{pid}/ws/run")
    def ws_run(pid: int, body: WsRunIn, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.ws_files.run(pid, body.argv, actor=ctx.user.username, cwd=body.cwd)

    @app.get("/api/projects/{pid}/ws/problems")
    def ws_problems(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.diagnostics.list(pid)

    @app.get("/api/projects/{pid}/ws/trace")
    def ws_trace(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        """Story by story: the parts and files that build it, its tests and what was proven."""
        check_project(ctx, pid)
        return delivery_report.trace(f.orchestrator.workspace(pid))

    # Compile, test, start and debug (aai/workspace/jobs.py)
    @app.get("/api/projects/{pid}/ws/jobs")
    def ws_jobs(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"options": f.jobs.options(pid), "jobs": f.jobs.list(pid)}

    @app.post("/api/projects/{pid}/ws/jobs")
    def ws_job_start(pid: int, body: WsJobIn, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.jobs.start(pid, body.kind, actor=ctx.user.username, file=body.file, breakpoints=body.breakpoints)

    def job_for(ctx: Ctx, jid: int) -> Any:
        job = f.jobs.get(jid)
        check_project(ctx, job.pid)
        return job

    @app.get("/api/ws/jobs/{jid}")
    def ws_job(jid: int, after: int = 0, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        return job_for(ctx, jid).view(after)

    @app.post("/api/ws/jobs/{jid}/stop")
    def ws_job_stop(jid: int, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        job_for(ctx, jid)
        return f.jobs.stop(jid, actor=ctx.user.username)

    @app.post("/api/ws/jobs/{jid}/debug")
    def ws_job_debug(jid: int, body: WsDebugIn, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        job = job_for(ctx, jid)
        if body.do == "eval":  # an expression runs code: recorded like a command of the terminal
            f.audit.record(actor=ctx.user.username, action="workspace.debug_eval", project_id=job.pid,
                           target=redact_text(body.text)[:300])
        job.act(body.do, file=body.file, line=body.line, text=body.text, at=body.at)
        return {"ok": True}

    @app.get("/api/projects/{pid}/ws/checkpoints")
    def ws_checkpoints(pid: int, ctx: Ctx = Depends(need("project.read"))) -> list[dict[str, Any]]:
        check_project(ctx, pid)
        return f.checkpoints.list(pid)

    @app.post("/api/projects/{pid}/ws/checkpoints")
    def ws_new_checkpoint(pid: int, body: NoteIn, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"id": f.checkpoints.create(pid, label=body.note or "Manual checkpoint", actor=ctx.user.username)}

    def checkpoint_for(ctx: Ctx, cid: int) -> dict[str, Any]:
        cp = f.checkpoints.get(cid)
        check_project(ctx, cp["project_id"])
        return cp

    @app.get("/api/ws/checkpoints/{cid}/changes")
    def ws_changes(cid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        cp = checkpoint_for(ctx, cid)
        return {"checkpoint": {k: cp[k] for k in ("id", "label", "task_id", "created_at", "created_by")},
                "changes": f.checkpoints.changes(cid)}

    @app.get("/api/ws/checkpoints/{cid}/diff")
    def ws_diff(cid: int, path: str, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        checkpoint_for(ctx, cid)
        return f.checkpoints.file_diff(cid, path)

    @app.post("/api/ws/checkpoints/{cid}/review")
    def ws_review(cid: int, body: WsReviewIn, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        cp = checkpoint_for(ctx, cid)
        u = ctx.user.username
        if body.action == "accept":
            new = f.checkpoints.create(cp["project_id"], label=f"Accepted changes since checkpoint #{cid}", actor=u)
            f.audit.record(actor=u, action="workspace.accept", project_id=cp["project_id"], target=f"checkpoint:{cid}")
            return {"accepted_into": new}
        if body.action == "reject":
            files = f.checkpoints.restore(cid, actor=u, paths=body.paths)
            f.audit.record(actor=u, action="workspace.reject", project_id=cp["project_id"], target=f"checkpoint:{cid}",
                           details={"files": files})
            return {"restored": files}
        if body.action == "revert":
            files = f.checkpoints.restore(cid, actor=u)
            f.audit.record(actor=u, action="workspace.revert", project_id=cp["project_id"], target=f"checkpoint:{cid}",
                           details={"files": len(files)})
            return {"restored": files}
        if body.action == "select" and body.paths and len(body.paths) == 1:
            res = f.checkpoints.apply_selected(cid, body.paths[0], body.keep or [], actor=u)
            f.audit.record(actor=u, action="workspace.accept_selected", project_id=cp["project_id"],
                           target=body.paths[0], details=res)
            return res
        raise HTTPException(400, "action must be accept, reject, revert or select (with one path)")

    @app.get("/api/tasks/{tid}/checkpoint")
    def task_checkpoint(tid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, f.orchestrator.task(tid)["project_id"])
        cp = f.checkpoints.for_task(tid)
        return {"checkpoint_id": cp["id"] if cp else None}

    @app.get("/api/projects/{pid}/ws/conversations")
    def ws_conversations(pid: int, ctx: Ctx = Depends(need("project.read"))) -> list[dict[str, Any]]:
        check_project(ctx, pid)
        return f.chat.conversations(pid)

    @app.post("/api/projects/{pid}/ws/conversations")
    def ws_new_conversation(pid: int, body: WsConversationIn, ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.chat.get(f.chat.create(pid, title=body.title, participants=body.participants, actor=ctx.user.username))

    def conversation_for(ctx: Ctx, cid: int) -> dict[str, Any]:
        c = f.chat.get(cid)
        check_project(ctx, c["project_id"])
        return c

    @app.get("/api/ws/conversations/{cid}")
    def ws_conversation(cid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        return conversation_for(ctx, cid)

    @app.post("/api/ws/conversations/{cid}/messages")
    def ws_post(cid: int, body: WsMessageIn, ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        conversation_for(ctx, cid)
        return f.chat.post(cid, actor=ctx.user.username, text=body.text, target=body.target)

    # The assistant that changes code (aai/workspace/assistant.py)
    @app.post("/api/ws/conversations/{cid}/code")
    def ws_code(cid: int, body: WsCodeIn, ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        conversation_for(ctx, cid)
        if body.job is not None:
            job_for(ctx, body.job)
        return f.assistant.ask(cid, actor=ctx.user.username, text=body.text, path=body.path, selection=body.selection, job=body.job)

    def code_message(ctx: Ctx, mid: int) -> None:
        row = f.db.one("SELECT conversation_id FROM ws_messages WHERE id=?", (mid,))
        if not row:
            raise HTTPException(404, "Message not found")
        conversation_for(ctx, row["conversation_id"])

    @app.post("/api/ws/messages/{mid}/code")
    def ws_code_decide(mid: int, body: WsPlanIn, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        code_message(ctx, mid)
        return f.assistant.decide(mid, actor=ctx.user.username, accept=body.accept)

    @app.post("/api/ws/messages/{mid}/code/undo")
    def ws_code_undo(mid: int, ctx: Ctx = Depends(need("project.write"))) -> dict[str, Any]:
        code_message(ctx, mid)
        return f.assistant.undo(mid, actor=ctx.user.username)

    @app.post("/api/ws/messages/{mid}/code/stop")
    def ws_code_stop(mid: int, ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        code_message(ctx, mid)
        f.assistant.stop(mid)
        return {"ok": True}

    @app.post("/api/ws/messages/{mid}/plan")
    def ws_plan(mid: int, body: WsPlanIn, ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        row = f.db.one("SELECT conversation_id FROM ws_messages WHERE id=?", (mid,))
        if not row:
            raise HTTPException(404, "Message not found")
        conversation_for(ctx, row["conversation_id"])
        return f.chat.confirm(mid, actor=ctx.user.username, roles=ctx.user.roles, accept=body.accept)

    # --- agent identities, AI stand-ups, blockers, notifications ------------------------------
    @app.get("/api/agents/identities")
    def identities(ctx: Ctx = Depends(need("dashboard.view"))) -> list[dict[str, Any]]:
        return f.identities.list()

    @app.patch("/api/agents/identities/{aid}")
    def identity_update(aid: str, body: dict[str, Any], ctx: Ctx = Depends(need("agents.manage"))) -> dict[str, Any]:
        return f.identities.update(aid, body, actor=ctx.user.username)

    @app.post("/api/agents/identities/{aid}/reset")
    def identity_reset(aid: str, ctx: Ctx = Depends(need("agents.manage"))) -> dict[str, Any]:
        f.identities.reset(aid, actor=ctx.user.username)
        return f.identities.get(aid)

    @app.post("/api/agents/identities-example-team")
    def identity_example(ctx: Ctx = Depends(need("agents.manage"))) -> dict[str, Any]:
        return {"applied": f.identities.apply_example_team(actor=ctx.user.username)}

    def meeting_for(ctx: Ctx, mid: int) -> dict[str, Any]:
        m = f.meetings.get(mid)
        check_project(ctx, m["project_id"])
        return m

    @app.get("/api/projects/{pid}/standup")
    def standup_overview(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"meetings": f.meetings.history(pid), "sprints": f.meetings.sprints(pid),
                "active_sprint": f.meetings.active_sprint(pid), "schedules": f.meetings.schedules(pid),
                "action_items": f.meetings.action_items(pid, status="open"),
                "open_blockers": len(f.blockers.list(pid)),
                "kinds": {k: v for k, v in MEETING_KINDS.items() if k != "async"}}

    @app.post("/api/projects/{pid}/standup/meetings")
    def standup_prepare(pid: int, body: MeetingIn, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        check_project(ctx, pid)
        mid = f.meetings.prepare(pid, organizer=ctx.user.username, kind=body.kind, language=body.language,
                                 title=body.title, humans=[ctx.user.username])
        return f.meetings.view(mid)

    @app.post("/api/projects/{pid}/standup/async-report")
    def standup_async(pid: int, body: MeetingIn, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return f.meetings.view(f.meetings.async_report(pid, organizer=ctx.user.username, language=body.language))

    @app.get("/api/meetings/{mid}")
    def meeting_view(mid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        meeting_for(ctx, mid)
        return f.meetings.view(mid)

    @app.post("/api/meetings/{mid}/control/{op}")
    def meeting_control(mid: int, op: str, body: MeetingAgentIn | None = None,
                        ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        meeting_for(ctx, mid)
        me, u = f.meetings, ctx.user.username
        if op in ("start", "pause", "resume", "end", "skip"):
            return getattr(me, op)(mid, actor=u)
        if op == "next":
            return me.advance(mid, actor=u)
        if op in ("select", "mute", "unmute") and body and body.agent_id:
            if op == "select":
                return me.select(mid, body.agent_id, actor=u)
            return me.mute(mid, body.agent_id, op == "mute", actor=u)
        raise HTTPException(400, "Unknown meeting control")

    @app.post("/api/meetings/{mid}/ask")
    def meeting_ask(mid: int, body: MeetingAskIn, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        meeting_for(ctx, mid)
        return f.meetings.ask(mid, actor=ctx.user.username, question=body.question, target=body.target)

    @app.post("/api/meetings/{mid}/instruct")
    def meeting_instruct(mid: int, body: MeetingInstructIn, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        meeting_for(ctx, mid)
        if body.args.get("task_id"):
            check_project(ctx, f.orchestrator.task(int(body.args["task_id"]))["project_id"])
        return f.meetings.instruct(mid, actor=ctx.user.username, roles=ctx.user.roles, action=body.action,
                                   args=body.args)

    @app.get("/api/meetings/{mid}/compare")
    def meeting_compare(mid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        meeting_for(ctx, mid)
        return f.meetings.compare(mid)

    @app.get("/api/meetings/{mid}/minutes")
    def meeting_minutes(mid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        meeting_for(ctx, mid)
        return f.meetings.minutes(mid)

    @app.get("/api/meetings/{mid}/minutes.{fmt}")
    async def meeting_minutes_file(mid: int, fmt: str, lang: str = "en",
                                   ctx: Ctx = Depends(need("project.read"))) -> Response:
        from starlette.concurrency import run_in_threadpool
        meeting_for(ctx, mid)
        if lang not in ("en", "ar", "bilingual"):
            raise HTTPException(400, "lang must be en, ar or bilingual")
        name = f"meeting-{mid}-minutes-{lang}"
        if fmt == "csv":
            return Response(f.meetings.action_items_csv(mid), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="meeting-{mid}-action-items.csv"'})
        page = f.meetings.minutes_html(mid, lang)
        if fmt == "html":
            return Response(page, media_type="text/html; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{name}.html"'})
        if fmt == "pdf":
            from ..reports.pdf import html_to_pdf
            pdf = await run_in_threadpool(html_to_pdf, page)
            return Response(pdf, media_type="application/pdf",
                            headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})
        raise HTTPException(404, "Unknown format")

    @app.post("/api/meetings/{mid}/minutes/approve")
    def meeting_approve(mid: int, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        meeting_for(ctx, mid)
        f.meetings.approve_minutes(mid, actor=ctx.user.username)
        return {"ok": True}

    @app.post("/api/meetings/{mid}/publish-tfs")
    def meeting_publish(mid: int, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        meeting_for(ctx, mid)
        return {"results": f.meetings.publish_action_items(mid, actor=ctx.user.username)}

    @app.post("/api/meetings/{mid}/action-items")
    def meeting_action_item(mid: int, body: ActionItemIn, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        m = meeting_for(ctx, mid)
        return {"id": f.meetings.add_action_item(m["project_id"], mid, actor=ctx.user.username, text=body.text,
                                                 owner_type=body.owner_type, owner=body.owner, due_date=body.due_date,
                                                 related=body.related)}

    @app.post("/api/action-items/{iid}/status")
    def action_item_status(iid: int, body: StatusIn, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        row = f.db.one("SELECT project_id FROM action_items WHERE id=?", (iid,))
        if not row:
            raise HTTPException(404, "Action item not found")
        check_project(ctx, row["project_id"])
        f.meetings.set_action_status(iid, body.status, actor=ctx.user.username)
        return {"ok": True}

    @app.post("/api/projects/{pid}/sprints")
    def new_sprint(pid: int, body: SprintIn, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"id": f.meetings.create_sprint(pid, name=body.name, goal=body.goal, start_date=body.start_date,
                                               end_date=body.end_date, actor=ctx.user.username)}

    @app.post("/api/projects/{pid}/standup/schedules")
    def new_standup_schedule(pid: int, body: StandupScheduleIn, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"id": f.meetings.create_schedule(pid, actor=ctx.user.username, time_of_day=body.time_of_day,
                                                 tz=body.timezone, weekdays=body.weekdays, language=body.language,
                                                 recipients=body.recipients, reminder_minutes=body.reminder_minutes,
                                                 auto_report=body.auto_report)}

    @app.delete("/api/standup/schedules/{sid}")
    def delete_standup_schedule(sid: int, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        row = f.db.one("SELECT project_id FROM standup_schedules WHERE id=?", (sid,))
        if not row:
            raise HTTPException(404, "Schedule not found")
        check_project(ctx, row["project_id"])
        f.meetings.delete_schedule(sid, actor=ctx.user.username)
        return {"ok": True}

    @app.get("/api/projects/{pid}/blockers")
    def blockers(pid: int, status: str | None = "open", sync: bool = False,
                 ctx: Ctx = Depends(need("project.read"))) -> list[dict[str, Any]]:
        check_project(ctx, pid)
        if sync:
            f.blockers.sync(pid)
        return f.blockers.list(pid, status=status or None)

    @app.post("/api/projects/{pid}/blockers")
    def new_blocker(pid: int, body: BlockerIn, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"id": f.blockers.create_manual(project_id=pid, description=body.description,
                                               waiting_on_type=body.waiting_on_type, waiting_on=body.waiting_on,
                                               severity=body.severity, user=ctx.user.username, agent_id=body.agent_id,
                                               task_id=body.task_id, required_action=body.required_action)}

    def blocker_for(ctx: Ctx, bid: int) -> dict[str, Any]:
        b = f.db.one("SELECT * FROM blockers WHERE id=?", (bid,))
        if not b:
            raise HTTPException(404, "Blocker not found")
        if b["project_id"]:
            check_project(ctx, b["project_id"])
        return b

    @app.post("/api/blockers/{bid}/resolve")
    def resolve_blocker(bid: int, body: NoteIn, ctx: Ctx = Depends(need("standup.run"))) -> dict[str, Any]:
        blocker_for(ctx, bid)
        f.blockers.resolve_manual(bid, user=ctx.user.username, evidence=body.note or "")
        return {"ok": True}

    @app.get("/api/blockers/{bid}/chain")
    def blocker_chain(bid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        blocker_for(ctx, bid)
        return f.blockers.chain(bid)

    @app.get("/api/notifications")
    def notifications(unread: bool = False, project_id: int | None = None,
                      ctx: Ctx = Depends(session)) -> list[dict[str, Any]]:
        rows = f.notifier.for_user(ctx.user.username, ctx.user.roles, unread_only=unread)
        return [n for n in rows if n["project_id"] in (None, project_id)] if project_id else rows

    @app.post("/api/notifications/{nid}/read")
    def notification_read(nid: int, ctx: Ctx = Depends(session)) -> dict[str, Any]:
        f.notifier.mark_read(nid, ctx.user.username)
        return {"ok": True}

    # Public endpoints for the widget embedded in the delivered application. No AAI session: the channel token,
    # an origin allow-list (CORS) and a rate limit apply; answers use only the public documentation set.
    def public_channel(request: Request, token: str) -> tuple[dict[str, Any], dict[str, str]]:
        channel = f.support.channel_by_token(token)
        origin = request.headers.get("origin")
        if not channel or not f.support.origin_allowed(channel, origin):
            raise HTTPException(404, "Unknown support channel.")
        cors = {"Access-Control-Allow-Origin": origin or "", "Vary": "Origin",
                "Access-Control-Allow-Methods": "POST", "Access-Control-Allow-Headers": "Content-Type",
                "Access-Control-Max-Age": "600"}
        ip = request.client.host if request.client else "?"
        if request.method != "OPTIONS" and not f.support.limiter.allow(f"{channel['id']}:{ip}"):
            raise HTTPException(429, "Too many questions, please wait a minute.", headers=cors)
        return channel, cors

    @app.options("/api/public/support/{token}/{action}")
    def public_preflight(token: str, action: str, request: Request) -> Response:
        _channel, cors = public_channel(request, token)
        return Response(status_code=204, headers=cors)

    @app.post("/api/public/support/{token}/ask")
    def public_ask(token: str, body: PublicAskIn, request: Request) -> JSONResponse:
        channel, cors = public_channel(request, token)
        try:
            out = f.support.ask(channel["project_id"], body.question, visitor=f"public:{body.visitor}",
                                audience="public", conversation_id=body.conversation_id, channel_id=channel["id"])
        except ValueError as e:
            return JSONResponse({"ok": False, "message": str(e)}, status_code=400, headers=cors)
        return JSONResponse(out, headers=cors)

    @app.post("/api/public/support/{token}/ticket")
    def public_ticket(token: str, body: PublicTicketIn, request: Request) -> JSONResponse:
        channel, cors = public_channel(request, token)
        conv = body.conversation_id
        if conv:
            row = f.db.one("SELECT visitor, channel_id FROM support_conversations WHERE id=?", (conv,))
            if not row or row["visitor"] != f"public:{body.visitor}" or row["channel_id"] != channel["id"]:
                conv = None
        try:
            tid = f.support.create_ticket(channel["project_id"], summary=body.summary, user=f"public:{body.visitor}",
                                          conversation_id=conv, contact=body.contact)
        except ValueError as e:
            return JSONResponse({"ok": False, "message": str(e)}, status_code=400, headers=cors)
        return JSONResponse({"id": tid}, headers=cors)

    @app.get("/api/voice/status")
    def voice_status(ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        return f.voice.status()

    @app.post("/api/voice/transcribe")
    async def voice_transcribe(request: Request, language: str | None = None,
                               ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        from starlette.concurrency import run_in_threadpool
        from ..voice.transcriber import MAX_AUDIO_BYTES
        parts, size = [], 0
        async for part in request.stream():  # counted while it arrives: a chunked request states no length
            size += len(part)
            if size > MAX_AUDIO_BYTES:
                raise HTTPException(413, "Recording too long.")
            parts.append(part)
        data = b"".join(parts)
        result = await run_in_threadpool(f.voice.transcribe, data, language)
        # The audio is not kept; only the fact that a transcription happened is audited (not the text).
        f.audit.record(actor=ctx.user.username, action="voice.transcribe",
                       details={"seconds": result["seconds"], "language": result["language"],
                                "model": result["model"], "chars": len(result["text"])})
        return result

    @app.get("/api/voice/tts")
    def tts_status(ctx: Ctx = Depends(need("dashboard.view"))) -> dict[str, Any]:
        return f.voice_hub.tts_status()

    @app.post("/api/voice/speak")
    async def tts_speak(body: SpeakIn, ctx: Ctx = Depends(need("dashboard.view"))) -> Response:
        from starlette.concurrency import run_in_threadpool
        voice_id, gender, rate = body.voice_id, "", 1.0
        if body.agent_id:
            ident = f.identities.get(body.agent_id)
            voice_id = voice_id or ident["voice_id"]
            gender, rate = ident["gender"], ident["speaking_rate"]
        audio, v = await run_in_threadpool(lambda: f.voice_hub.synthesize(body.text, language=body.language,
                                                                        voice_id=voice_id, gender=gender, rate=rate))
        return Response(audio, media_type="audio/wav", headers={"X-AAI-Voice": v["id"], "Cache-Control": "no-store"})

    @app.get("/api/pipelines/options")
    def pipeline_options(ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        from ..pipeline.engine import TECH_OPTIONS, TEMPLATES
        return {"technologies": TECH_OPTIONS,
                "templates": {k: [{"key": s["key"], "type": s["type"], "title": s["title"]} for s in v]
                              for k, v in TEMPLATES.items()}}

    @app.get("/api/pipelines")
    def pipelines(project_id: int | None = None, ctx: Ctx = Depends(need("project.read"))) -> list[dict[str, Any]]:
        if project_id:
            check_project(ctx, project_id)
        return [p for p in f.pipelines.list(project_id)
                if can_access_project(ctx.user.roles, ctx.user.projects, p["project_id"])]

    @app.post("/api/pipelines")
    def start_pipeline(body: PipelineIn, ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        check_project(ctx, body.project_id)
        pid = f.pipelines.start(project_id=body.project_id, request=body.request, title=body.title,
                                options=body.options, created_by=ctx.user.username)
        return f.pipelines.get(pid)

    @app.post("/api/requirements-package")
    async def requirements_package(request: Request, project_id: int, name: str = "", load: bool = False,
                                   remove_others: bool = False, ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        """Check a ZIP of requirements written outside AAI and say what loading it would change; with load=true, load it."""
        from starlette.concurrency import run_in_threadpool
        check_project(ctx, project_id)
        data = await request.body()  # at most 50 MB (middleware.OWN_LIMITS)
        if not load:
            return await run_in_threadpool(f.requirements.check, project_id, data, remove_others=remove_others)
        if f.orchestrator.project(project_id)["execution_mode"] == "team":  # its documents live on the branches of the team
            raise HTTPException(409, TEAM_WORKS)
        return await run_in_threadpool(lambda: f.requirements.load(project_id, data, user=ctx.user, name=name,
                                                                   remove_others=remove_others))

    @app.get("/api/pipelines/{pid}")
    def get_pipeline(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        return pipeline_for(ctx, pid)

    @app.post("/api/pipelines/{pid}/answer")
    def pipeline_answer(pid: int, body: AnswerIn, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        pipeline_for(ctx, pid)
        f.pipelines.answer(pid, body.stage, user=ctx.user, option_id=body.option_id, notes=body.notes,
                           custom=body.custom, details=body.details)
        return f.pipelines.get(pid)

    @app.post("/api/pipelines/{pid}/design-feedback")
    def pipeline_design_feedback(pid: int, body: DesignFeedbackIn, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        import base64
        import binascii
        pipeline_for(ctx, pid)
        try:
            files = [(u.name, base64.b64decode(u.data_base64, validate=True)) for u in body.files]
        except (binascii.Error, ValueError):
            raise HTTPException(400, "An uploaded file is not valid base64") from None
        entry = f.pipelines.design_feedback(pid, user=ctx.user, text=body.text, files=files)
        return {"feedback": entry, "pipeline": f.pipelines.get(pid)}

    def _pipeline_ws(ctx: Ctx, pid: int) -> Path:
        return f.orchestrator.workspace(pipeline_for(ctx, pid)["project_id"])

    @app.get("/api/pipelines/{pid}/screens")
    def pipeline_screens(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        ws = _pipeline_ws(ctx, pid)
        plan: Any = []
        pf = ws / "docs/aai/dev_plan.json"
        if pf.is_file():
            try:
                plan = json.loads(pf.read_text(encoding="utf-8"))
            except ValueError:
                plan = []
        mock = ws / "docs/aai/mockups"
        shots = ws / "docs/aai/screenshots"
        return {"mockups": sorted(p.stem for p in mock.glob("*.html")) if mock.is_dir() else [],
                "screenshots": sorted(p.name for p in shots.glob("*.png")) if shots.is_dir() else [],
                "plan": plan if isinstance(plan, list) else [],
                "manual": {"help": (ws / "help/index.html").is_file(),
                           "languages": [lg for lg in ("en", "ar") if (ws / f"help/{lg}/index.html").is_file()],
                           "pdf": {lg: (ws / f"help/{lg}/USER_MANUAL.pdf").is_file() for lg in ("en", "ar")},
                           "video": {lg: next((n for n in ("manual.mp4", "manual.webm")
                                               if (ws / f"help/{lg}/{n}").is_file()), None) for lg in ("en", "ar")}}}

    @app.get("/api/pipelines/{pid}/criteria")
    def pipeline_criteria(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        return _criteria_tree(_pipeline_ws(ctx, pid), (pipeline_for(ctx, pid).get("context") or {}).get("tfs"))

    @app.get("/api/pipelines/{pid}/verification")
    def pipeline_verification(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        """The platform's own evidence (no model output): requirement coverage, traceability, pages, permissions."""
        from ..quality import evidence as ev_mod
        p = pipeline_for(ctx, pid)
        ws = _pipeline_ws(ctx, pid)
        fp = ws / ev_mod.EVIDENCE_JSON
        ev: dict[str, Any] = {}
        if fp.is_file():
            try:
                ev = json.loads(fp.read_text(encoding="utf-8"))
            except ValueError:
                ev = {}
        pc = p.get("context") or {}
        if isinstance(pc, str):
            pc = json.loads(pc or "{}")
        shots = []
        for r in (ev.get("browser") or {}).get("pages") or []:
            name = Path(str(r.get("screenshot") or "")).name
            if name and (ws / ev_mod.EVIDENCE_DIR / "screenshots" / name).is_file():
                shots.append({"page": r.get("path"), "file": name})
        return {"available": bool(ev), "verdict": ev.get("verdict"), "started": ev.get("started"),
                "coverage": ev.get("coverage"), "traceability": ev.get("traceability", []),
                "findings": ev.get("findings", [])[:200], "logins": [
                    {k: v for k, v in lg.items() if k != "password"} for lg in ev.get("logins", [])],
                "access": ev.get("access", []), "screens": ev.get("screens", {}),
                "browser": {"engine": (ev.get("browser") or {}).get("engine"),
                            "pages": [{k: r.get(k) for k in ("path", "status", "title", "help_ids", "errors", "console")}
                                      for r in (ev.get("browser") or {}).get("pages") or []]},
                "screenshots": shots, "comparison": ev.get("comparison", {}),
                "platform": {"false_claims": pc.get("false_claims", 0), "recoveries": pc.get("recoveries", 0),
                             "fix_cycles": pc.get("fix_cycles", 0)}, "repairs": pc.get("repairs") or []}

    @app.get("/api/pipelines/{pid}/evidence-shots/{name}")
    def pipeline_evidence_shot(pid: int, name: str, ctx: Ctx = Depends(need("project.read"))) -> Response:
        from ..quality import evidence as ev_mod
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}\.png", name) or ".." in name:
            raise HTTPException(404, "Unknown screenshot")
        fp = _pipeline_ws(ctx, pid) / ev_mod.EVIDENCE_DIR / "screenshots" / name
        if not fp.is_file():
            raise HTTPException(404, "Unknown screenshot")
        return Response(fp.read_bytes(), media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.get("/api/pipelines/{pid}/mockups/{name}")
    def pipeline_mockup(pid: int, name: str, ctx: Ctx = Depends(need("project.read"))) -> Response:
        from ..pipeline.artifacts import MOCKUP_NAME
        if not MOCKUP_NAME.match(name):
            raise HTTPException(404, "Unknown mock-up")
        fp = _pipeline_ws(ctx, pid) / "docs/aai/mockups" / f"{name}.html"
        if not fp.is_file():
            raise HTTPException(404, "Unknown mock-up")
        return Response(fp.read_bytes(), media_type="text/html; charset=utf-8",
                        headers={"Content-Security-Policy": PREVIEW_CSP, "X-AAI-Preview": "1",
                                 "Cache-Control": "no-store"})

    @app.get("/api/pipelines/{pid}/screenshots/{name}")
    def pipeline_screenshot(pid: int, name: str, ctx: Ctx = Depends(need("project.read"))) -> Response:
        import re as _re
        if not _re.fullmatch(r"[A-Za-z0-9_.-]{1,100}\.png", name) or ".." in name:
            raise HTTPException(404, "Unknown screenshot")
        fp = _pipeline_ws(ctx, pid) / "docs/aai/screenshots" / name
        if not fp.is_file():
            raise HTTPException(404, "Unknown screenshot")
        return Response(fp.read_bytes(), media_type="image/png", headers={"Cache-Control": "no-store"})

    HELP_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript",
                  ".pdf": "application/pdf", ".mp4": "video/mp4", ".webm": "video/webm", ".vtt": "text/vtt",
                  ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
    HELP_PATH = re.compile(r"^(index\.html|help\.css|lang\.js|f1-help\.js|(en|ar)/(index\.html|USER_MANUAL\.pdf|"
                           r"manual\.(mp4|webm|vtt))|img/[A-Za-z0-9][A-Za-z0-9_.-]{0,100}\.(png|jpe?g|webp))$")

    @app.get("/api/pipelines/{pid}/help/{path:path}")
    def pipeline_help(pid: int, path: str, ctx: Ctx = Depends(need("project.read"))) -> Response:
        if not HELP_PATH.match(path) or ".." in path:
            raise HTTPException(404, "Unknown file")
        fp = _pipeline_ws(ctx, pid) / "help" / path
        if not fp.is_file():
            raise HTTPException(404, "The manual is not published yet")
        ext = fp.suffix.lower()
        headers = {"Cache-Control": "no-store"}
        if ext == ".html":  # generated from escaped Markdown; own CSP, framed by AAI only
            headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self'"
                                                  " data:; media-src 'self'; script-src 'self'; form-action 'none';"
                                                  " base-uri 'none'")
            headers["X-AAI-Preview"] = "1"
        if path == "f1-help.js":
            headers["Content-Disposition"] = "attachment; filename=f1-help.js"
        if ext in (".mp4", ".webm"):  # FileResponse answers Range requests, so the video can be seeked
            return FileResponse(fp, media_type=HELP_TYPES[ext], headers=headers)
        return Response(fp.read_bytes(), media_type=HELP_TYPES[ext], headers=headers)

    @app.post("/api/pipelines/{pid}/confirm")
    def pipeline_confirm(pid: int, body: ConfirmIn, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        pipeline_for(ctx, pid)
        f.pipelines.confirm(pid, body.stage, user=ctx.user, ok=body.ok, note=body.note)
        return f.pipelines.get(pid)

    @app.post("/api/pipelines/{pid}/retry")
    def pipeline_retry(pid: int, body: StageActionIn, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        pipeline_for(ctx, pid)
        f.pipelines.retry(pid, body.stage, user=ctx.user, note=body.note)
        return f.pipelines.get(pid)

    @app.post("/api/pipelines/{pid}/local_test_target")
    def pipeline_local_test_target(pid: int, ctx: Ctx = Depends(need("integrations.manage"))) -> dict[str, Any]:
        """'Use this PC as the test server' on a blocked test deployment (fix v18): an administrator defines the
        project's test target as AAI's local deployment of the application (127.0.0.1 only), then it retries."""
        from ..integrations.local_deploy import define_target
        p = pipeline_for(ctx, pid)
        try:
            define_target(f.connections, f.audit, p["project_id"], f.orchestrator.workspace(p["project_id"]), by=ctx.user.username)
        except (ValueError, ConnectionError_) as e:
            raise HTTPException(400, str(e)) from e
        f.pipelines.retry(pid, "deploy_test", user=ctx.user)
        return f.pipelines.get(pid)

    @app.get("/api/pipelines/{pid}/demo_data")
    def pipeline_demo_data(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        """Whether the application on the test server can be filled, the last task that did it, and what that made."""
        from ..harness import demo_data
        project = pipeline_for(ctx, pid)["project_id"]
        ws, reason = f.orchestrator.workspace(project), ""
        try:
            demo_data.target(ws)
        except ValueError as e:
            reason = str(e)
        task = f.db.one("SELECT id, status, error FROM tasks WHERE project_id=? AND agent_id='demo_data' ORDER BY id DESC LIMIT 1", (project,))
        last = f.db.one("SELECT data FROM task_events WHERE task_id=? AND kind='demo_data' ORDER BY id DESC LIMIT 1", (task["id"],)) if task else None
        return {"ready": not reason, "reason": reason, "task": task, "progress": json.loads(last["data"]) if last else {}, "report": demo_data.report(ws)}

    @app.post("/api/pipelines/{pid}/demo_data")
    def pipeline_fill_demo_data(pid: int, ctx: Ctx = Depends(need("integrations.manage"))) -> dict[str, Any]:
        """'Fill with demo data': the Demo Data Agent enters records on the test server of this PC. What is there stays."""
        now = pipeline_demo_data(pid, ctx)
        if not now["ready"]:
            raise HTTPException(400, now["reason"])
        if now["task"] and now["task"]["status"] not in ("succeeded", "failed", "cancelled", "blocked"):
            raise HTTPException(409, f"Task #{now['task']['id']} is filling the application already.")
        p = f.pipelines.get(pid)
        if any(s["key"] == "deploy_test" and s["status"] == "running" for s in p["stages"]):
            raise HTTPException(409, "The application is being deployed at the moment. Fill it when the deployment is ready.")
        tid = f.orchestrator.create_task(project_id=p["project_id"], title="Fill the test server with demo data", agent_id="demo_data",
                                         instructions="Fill the empty tables of the application on the test server with demo data that fits together.",
                                         created_by=ctx.user.username, max_attempts=1, requires_approval=False)
        f.audit.record(actor=ctx.user.username, action="demo_data.started", project_id=p["project_id"], target=f"task:{tid}")
        return pipeline_demo_data(pid, ctx)

    @app.post("/api/pipelines/{pid}/skip")
    def pipeline_skip(pid: int, body: StageActionIn, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        pipeline_for(ctx, pid)
        f.pipelines.skip(pid, body.stage, user=ctx.user, reason=body.note)
        return f.pipelines.get(pid)

    @app.post("/api/pipelines/{pid}/run_skipped")
    def pipeline_run_skipped(pid: int, body: StageActionIn, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        """'Create in TFS now' on a TFS row that was skipped."""
        pipeline_for(ctx, pid)
        f.pipelines.run_skipped(pid, body.stage, user=ctx.user)
        return f.pipelines.get(pid)

    @app.get("/api/pipelines/{pid}/progress")
    def pipeline_progress(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        pipeline_for(ctx, pid)
        return f.pipelines.progress(pid)

    @app.get("/api/pipelines/{pid}/completion")
    def pipeline_completion(pid: int, format: str = "json", ctx: Ctx = Depends(need("project.read"))) -> Any:
        """The completion report: what is done, partly done, blocked or failed, each with its evidence."""
        pipeline_for(ctx, pid)
        res = f.pipelines.completion(pid)
        if format != "md":
            return res
        return Response(res["markdown"], media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="completion-report-{pid}.md"'})

    @app.get("/api/pipelines/{pid}/package")
    def pipeline_package(pid: int, ctx: Ctx = Depends(need("project.read"))) -> Response:
        """The installable package of a delivery (source, built program, manuals, how to install)."""
        p = pipeline_for(ctx, pid)
        path = f.pipelines.package(pid)
        f.audit.record(actor=ctx.user.username, action="pipeline.package_downloaded", project_id=p["project_id"],
                       target=f"pipeline:{pid}", details={"name": path.name})
        return FileResponse(path, media_type="application/zip", filename=path.name)

    @app.post("/api/pipelines/{pid}/pause")
    def pipeline_pause(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        pipeline_for(ctx, pid)
        f.pipelines.pause(pid, user=ctx.user)
        return f.pipelines.get(pid)

    @app.post("/api/pipelines/{pid}/resume")
    def pipeline_resume(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        pipeline_for(ctx, pid)
        f.pipelines.resume(pid, user=ctx.user)
        return f.pipelines.get(pid)

    @app.post("/api/pipelines/{pid}/cancel")
    def pipeline_cancel(pid: int, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        pipeline_for(ctx, pid)
        f.pipelines.cancel(pid, user=ctx.user)
        return f.pipelines.get(pid)

    @app.post("/api/pipelines/{pid}/change-requests")
    def new_change_request(pid: int, body: ChangeRequestIn, ctx: Ctx = Depends(need("task.create"))) -> dict[str, Any]:
        pipeline_for(ctx, pid)
        cid = f.pipelines.create_change_request(pid, title=body.title, prompt=body.prompt, user=ctx.user)
        return {"id": cid, "pipeline": f.pipelines.get(pid)}

    @app.get("/api/change-requests")
    def change_requests(project_id: int | None = None, ctx: Ctx = Depends(need("project.read"))) -> list[dict[str, Any]]:
        if project_id:
            check_project(ctx, project_id)
        return f.access.filter(ctx.user, "change_requests", [
            c for c in f.pipelines.change_requests(project_id=project_id)
            if can_access_project(ctx.user.roles, ctx.user.projects, c["project_id"])])

    # --- integrations --------------------------------------------------------------------
    @app.get("/api/connections")
    def connections(project_id: int | None = None, ctx: Ctx = Depends(need("project.read"))) -> dict[str, Any]:
        if project_id:
            check_project(ctx, project_id)
        rows = [c for c in f.connections.list(project_id)
                if c["project_id"] is None or can_access_project(ctx.user.roles, ctx.user.projects, c["project_id"])]
        status = {k: {"available": v[0], "reason": v[1]} for k, v in f.adapter_status().items()}
        return {"connections": rows, "adapters": status, "secret_backend": f.secrets.backend()}

    @app.post("/api/connections")
    def new_connection(body: ConnectionIn, ctx: Ctx = Depends(need("integrations.manage"))) -> dict[str, Any]:
        if body.project_id:
            check_project(ctx, body.project_id)
        try:
            cid = f.connections.create(kind=body.kind, name=body.name, project_id=body.project_id, config=body.config,
                                       secret=body.secret, created_by=ctx.user.username)
        except ConnectionError_ as e:
            raise HTTPException(400, str(e)) from None
        return f.connections.get(cid)

    def check_connection(ctx: Ctx, cid: int) -> None:
        """A connection belongs to a project: managing integrations is not access to every project."""
        try:
            project_id = f.connections.get(cid)["project_id"]
        except ConnectionError_ as e:
            raise HTTPException(404, str(e)) from None
        if project_id is not None:
            check_project(ctx, project_id)

    @app.patch("/api/connections/{cid}")
    def patch_connection(cid: int, body: ConnectionPatch, ctx: Ctx = Depends(need("integrations.manage"))) -> dict[str, Any]:
        check_connection(ctx, cid)
        try:
            f.connections.update(cid, actor=ctx.user.username, config=body.config, secret=body.secret,
                                 enabled=body.enabled)
        except ConnectionError_ as e:
            raise HTTPException(400, str(e)) from None
        return f.connections.get(cid)

    @app.post("/api/connections/{cid}/test")
    def test_connection(cid: int, ctx: Ctx = Depends(need("integrations.manage"))) -> dict[str, Any]:
        check_connection(ctx, cid)
        try:
            ok, message = f.connections.test(cid, actor=ctx.user.username)
        except ConnectionError_ as e:
            raise HTTPException(404, str(e)) from None
        return {"ok": ok, "message": message}

    @app.delete("/api/connections/{cid}")
    def delete_connection(cid: int, ctx: Ctx = Depends(need("integrations.manage"))) -> dict[str, Any]:
        check_connection(ctx, cid)
        try:
            f.connections.delete(cid, actor=ctx.user.username)
        except ConnectionError_ as e:
            raise HTTPException(404, str(e)) from None
        return {"ok": True}

    # --- system --------------------------------------------------------------------------
    @app.get("/api/system/prerequisites")
    def prereqs(ctx: Ctx = Depends(need("dashboard.view"))) -> dict[str, Any]:
        from ..voice.components import components
        out = detect_all(f.settings.data["llm"]["endpoints"])
        out["voice"] = components(f.settings.home, f.settings.data.get("voice", {}), f.settings.data.get("tts", {}))
        return out

    @app.get("/api/system/offline-packages")
    def offline_packages(ctx: Ctx = Depends(need("dashboard.view"))) -> list[dict[str, Any]]:
        keep = ("installed", "created", "target_os", "signature", "stacks", "packages", "licences", "scan", "offline_check", "accepted")
        return [{"stacks": [], "packages": [], **{k: m[k] for k in keep if k in m}, "tools": [f"{e['name']} {e['version']}" for e in m["entries"] if e.get("kind") == "tool"]}
                for m in runtime_bundle.installed()]

    @app.get("/api/system/health")
    def system_health(ctx: Ctx = Depends(need("dashboard.view"))) -> dict[str, Any]:
        vh = f.voice_orch.health()
        return {"version": __version__, "deployment_mode": f.settings.get("deployment_mode"),
                "gpu": gpu_status(), "resources": system_resources(), "tasks": f.orchestrator.active_work(),
                "active_sessions": f.users.active_session_count(), "kill_switch": f.orchestrator.kill_switch(),
                "secret_backend": f.secrets.backend(), "workers": len(f.orchestrator._threads),
                "voice": {k: vh[k] for k in ("accepting", "stt_ready", "vad", "sessions", "queues", "watching_tasks",
                                             "counters", "pump_alive")} | {"tts_available": vh["tts"]["available"]}}

    @app.post("/api/system/kill-switch")
    def kill(body: KillIn, ctx: Ctx = Depends(need("system.control"))) -> dict[str, Any]:
        f.orchestrator.set_kill_switch(body.on, ctx.user.username)
        return {"kill_switch": body.on}

    @app.post("/api/system/backup")
    def backup(ctx: Ctx = Depends(need("system.control"))) -> dict[str, Any]:
        path = create_backup(f)
        return {"file": path.name, "verification": verify_backup(path)}

    @app.get("/api/system/backups")
    def backups(ctx: Ctx = Depends(need("system.control"))) -> dict[str, Any]:
        return {"backups": list_backups(f.settings), "folder": str(f.settings.path("backups")),
                "automatic": f.settings.get("backups")}

    @app.get("/api/system/database")
    def database_health(ctx: Ctx = Depends(need("system.control"))) -> dict[str, Any]:
        """SQLite's own check of the data file, and whether its structure matches this version."""
        if getattr(f.db, "dialect", "") != "sqlite":
            return {"engine": "postgresql", "ok": True, "note": "Checked by the PostgreSQL server."}
        path = Path(f.db.path)
        return {"engine": "sqlite", "size": path.stat().st_size if path.is_file() else 0, **f.db.integrity(),
                "schema": f.db.schema_status()}

    @app.get("/api/settings")
    def get_settings(ctx: Ctx = Depends(need("settings.write"))) -> dict[str, Any]:
        return f.settings.data

    @app.patch("/api/settings")
    def patch_settings(body: dict[str, Any], ctx: Ctx = Depends(need("settings.write"))) -> dict[str, Any]:
        if find_secret_keys(body):
            raise HTTPException(400, "Secrets cannot be stored in configuration.")
        f.settings.update(body)
        f.approvals.separated = set(f.settings.get("approvals.separation_of_duties", []) or [])
        f.audit.record(actor=ctx.user.username, action="settings.update", details=body)
        return {"ok": True}

    # --- users & audit ---------------------------------------------------------------------
    @app.get("/api/users")
    def users(ctx: Ctx = Depends(need("users.manage"))) -> dict[str, Any]:
        with_factor = f.second_factor.users()
        return {"users": [{**u, "second_factor": u["id"] in with_factor} for u in f.users.list()], "own_roles": f.own_roles.list(),
                "confirmers": {k: sorted(v) for k, v in CONFIRMERS.items()}, "reserved": sorted(RESERVED), "roles": {r: sorted(p) for r, p in ROLE_PERMISSIONS.items()},
                "permissions": PERMISSIONS, "stage_approvers": {k: sorted(v) for k, v in STAGE_APPROVERS.items()}}

    def known_roles(roles: list[str] | None) -> None:
        unknown = [r for r in roles or [] if r not in ROLE_PERMISSIONS]
        if unknown:
            raise HTTPException(400, f"Unknown roles {unknown}")

    @app.post("/api/users")
    def add_user(body: UserIn, ctx: Ctx = Depends(need("users.manage"))) -> dict[str, Any]:
        known_roles(body.roles)
        u = f.users.create(body.username, body.password, display_name=body.display_name, roles=body.roles,
                           projects=body.projects, email=body.email, must_change_password=True)
        f.audit.record(actor=ctx.user.username, action="user.create", target=body.username,
                       details={"roles": body.roles})
        return u.public()

    @app.patch("/api/users/{uid}")
    def patch_user(uid: int, body: UserPatch, ctx: Ctx = Depends(need("users.manage"))) -> dict[str, Any]:
        known_roles(body.roles)
        f.users.update(uid, roles=body.roles, projects=body.projects, active=body.active, email=body.email,
                       department=body.department, groups=body.groups)
        if body.temporary_password:
            f.users.set_password(uid, body.temporary_password, temporary=True)
        f.audit.record(actor=ctx.user.username, action="user.update", target=f"user:{uid}",
                       details=body.model_dump(exclude={"temporary_password"}))
        return {"ok": True}

    # --- record-level and field-level access policies ------------------------------------------
    @app.get("/api/access-policies")
    def access_policies(ctx: Ctx = Depends(need("users.manage"))) -> dict[str, Any]:
        from ..security.access import RESOURCES, USER_REFS
        return {"policies": f.access.list(), "resources": {k: sorted(v) for k, v in RESOURCES.items()},
                "references": list(USER_REFS)}

    @app.post("/api/access-policies")
    def new_access_policy(body: AccessPolicyIn, ctx: Ctx = Depends(need("users.manage"))) -> dict[str, Any]:
        from ..security.access import AccessError
        try:
            return f.access.create(resource=body.resource, roles=body.roles, condition=body.condition,
                                   hidden_fields=body.hidden_fields, description=body.description,
                                   actor=ctx.user.username)
        except AccessError as e:
            raise ValueError(str(e)) from None

    @app.post("/api/access-policies/{pid}/enabled")
    def access_policy_enabled(pid: int, body: EnabledIn, ctx: Ctx = Depends(need("users.manage"))) -> dict[str, Any]:
        return f.access.set_enabled(pid, body.enabled, actor=ctx.user.username)

    @app.delete("/api/access-policies/{pid}")
    def access_policy_delete(pid: int, ctx: Ctx = Depends(need("users.manage"))) -> dict[str, Any]:
        f.access.delete(pid, actor=ctx.user.username)
        return {"ok": True}

    @app.get("/api/audit")
    def audit(limit: int = 200, project_id: int | None = None,
              ctx: Ctx = Depends(need("audit.read"))) -> dict[str, Any]:
        if project_id:
            check_project(ctx, project_id)
        return {"records": f.audit.list(limit=min(limit, 1000), project_id=project_id), "chain": f.audit.verify()}

    from . import routes_people
    routes_people.register(app, f, session=session, need=need)
    from . import routes_mgmt
    routes_mgmt.register(app, f, session=session, need=need, check_project=check_project,
                         visible_projects=visible_projects)
    from . import routes_blueprint, routes_engineering
    routes_engineering.register(app, f, need=need, check_project=check_project)
    routes_blueprint.register(app, f, need=need, check_project=check_project)
    from . import routes_gateway
    routes_gateway.register(app, f, need=need, check_project=check_project)
    from . import routes_team
    routes_team.register(app, f, need=need, check_project=check_project)
    from . import routes_share
    routes_share.register(app, f, need=need, check_project=check_project)
    from . import routes_transfer
    routes_transfer.register(app, f, need=need, check_project=check_project)
    from . import routes_commander
    routes_commander.register(app, f, need=need, check_project=check_project)
    from . import routes_voice
    routes_voice.register(app, f, session=session, need=need, check_project=check_project,
                          visible_projects=visible_projects)

    # --- static UI -----------------------------------------------------------------------
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.state.heartbeat = heartbeat
    return app


def idle_monitor(app: FastAPI, server: Any) -> threading.Thread:
    """Shut the local service down only when no one is using it and no work needs it (spec 87).

    Browser-close events are not trusted: the decision uses session heartbeats and task state.
    Disabled when ``server.idle_shutdown_minutes`` is 0 (always the case in enterprise server mode).
    """
    f: Factory = app.state.factory
    minutes = int(f.settings.get("server.idle_shutdown_minutes", 0))

    def loop() -> None:
        while minutes > 0 and f.settings.get("deployment_mode") == "local_pc":
            time.sleep(30)
            work = f.orchestrator.active_work()
            busy = any(work.get(s, 0) for s in ("running", "queued", "pause_requested", "cancel_requested"))
            scheduled = f.db.one("SELECT COUNT(*) AS n FROM schedules WHERE enabled=1")["n"]
            idle_for = time.time() - app.state.heartbeat["last"]
            if not busy and not scheduled and f.users.active_session_count(minutes) == 0 and idle_for > minutes * 60:
                f.audit.record(actor="system", actor_type="system", action="service.idle_shutdown")
                server.should_exit = True
                return

    th = threading.Thread(target=loop, name="idle-monitor", daemon=True)
    th.start()
    return th
