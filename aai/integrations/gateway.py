"""The restricted gateway for programs that speak the Model Context Protocol (MCP), such as an editor or LM Studio on the same network.

A person with the permission for connections gives one program access to one project, with a level (read, write, run) and an end date. The
program then reaches the same tools as AAI's agents, through the same policy. The gateway is not the security boundary: ToolRegistry and
Policy are, exactly as for agents. The gateway only makes the choice of tools smaller, and it can never approve, deploy, delete, connect
or change a setting, because no such tool is on its list.

Protocol: revision 2026-07-28 (every request stands alone), and the revisions with the ``initialize`` handshake that older programs use."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from .. import __version__
from ..harness.action_log import ActionLog
from ..harness.policy import Policy
from ..harness.tools import ToolContext
from ..limits import Limits
from ..security.redaction import redact_text
from ..storage.db import now_iso

MODERN, LEGACY = "2026-07-28", ("2025-11-25", "2025-06-18", "2025-03-26")
READ = {"list_files", "read_file", "search_code", "graph_impact", "git_diff", "read_engineering_model"}
LEVELS = {"read": READ, "write": READ | {"write_file", "edit_file"}, "run": READ | {"write_file", "edit_file", "run_command"}}
MAX_DAYS, CHECKPOINT_EVERY = 90, 1800
SECRET_FILES = re.compile(r"(?i)(^|/)(\.env[^/]*|[^/]*\.(pem|key|pfx|p12|jks|keystore)|id_(rsa|ed25519|ecdsa)[^/]*|secrets?\.[^/]+|auth\.json|\.npmrc|\.git/.*)$")
META = "io.modelcontextprotocol/"


class GatewayError(ValueError):
    pass


class Fault(Exception):
    def __init__(self, status: int, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.status, self.code, self.data = status, code, data


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _header(value: str | None) -> str | None:
    if value and value.startswith("=?base64?") and value.endswith("?="):
        try:
            return base64.b64decode(value[9:-2], validate=True).decode()
        except (binascii.Error, ValueError):
            return None
    return value


class ToolGateway:
    def __init__(self, db: Any, *, registry: Any, orchestrator: Any, knowledge: Any, audit: Any) -> None:
        self.db, self.registry, self.orch, self.knowledge, self.audit = db, registry, orchestrator, knowledge, audit
        self._locks: dict[int, threading.Lock] = {}
        self._saved: dict[int, float] = {}

    # --- who may connect ---------------------------------------------------------------------------------------------------------------
    def create(self, project_id: int, *, name: str, level: str, days: int, user: str) -> dict[str, Any]:
        self.orch.project(project_id)
        if level not in LEVELS:
            raise GatewayError("The level is read, write or run.")
        if not name.strip() or not 1 <= days <= MAX_DAYS:
            raise GatewayError(f"Give a name, and a time between 1 and {MAX_DAYS} days.")
        token, ends = "aai_" + secrets.token_urlsafe(32), (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
        aid = int(self.db.execute("INSERT INTO gateway_access (project_id, name, token_hash, level, expires_at, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                                  (project_id, name.strip()[:80], _hash(token), level, ends, user, now_iso())).lastrowid)
        self.audit.record(actor=user, action="gateway.access.create", project_id=project_id, target=f"gateway_access:{aid}", details={"level": level, "until": ends})
        return {"id": aid, "token": token, "expires_at": ends}  # shown once

    def list(self, project_id: int) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc).isoformat()
        return [{**r, "enabled": bool(r["enabled"]), "status": "active" if r["enabled"] and r["expires_at"] > now else "ended"} for r in self.db.query(
            "SELECT id, project_id, name, level, enabled, expires_at, last_used_at, created_by, created_at FROM gateway_access WHERE project_id=? ORDER BY id DESC", (project_id,))]

    def end(self, access_id: int, user: str) -> None:
        row = self.db.one("SELECT project_id FROM gateway_access WHERE id=?", (access_id,))
        if not row:
            raise GatewayError("There is no such access.")
        self.db.execute("UPDATE gateway_access SET enabled=0 WHERE id=?", (access_id,))
        self.audit.record(actor=user, action="gateway.access.end", project_id=row["project_id"], target=f"gateway_access:{access_id}")

    def _access(self, authorization: str | None) -> dict[str, Any]:
        kind, _, token = (authorization or "").partition(" ")
        row = self.db.one("SELECT * FROM gateway_access WHERE token_hash=? AND enabled=1", (_hash(token.strip()),)) if kind.lower() == "bearer" and token.strip() else None
        if not row or row["expires_at"] <= datetime.now(timezone.utc).isoformat():
            raise Fault(401, -32000, "This access does not exist or has ended.")
        return dict(row)

    # --- one request -------------------------------------------------------------------------------------------------------------------
    def handle(self, headers: dict[str, str], body: bytes) -> tuple[int, dict[str, Any] | None]:
        """The HTTP status and the JSON answer. ``headers`` has names in small letters."""
        rid: Any = None
        try:
            origin = headers.get("origin")
            if origin and urlsplit(origin).netloc.lower() != headers.get("host", "").lower():
                raise Fault(403, -32000, "Requests from other web pages are refused.")
            access = self._access(headers.get("authorization"))
            try:
                message = json.loads(body)
            except ValueError:
                raise Fault(400, -32700, "The body is not JSON.") from None
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
                raise Fault(400, -32600, "Send one JSON-RPC 2.0 request.")
            if "id" not in message:
                return 202, None  # a notification
            rid = message["id"]
            if isinstance(rid, bool) or not isinstance(rid, (str, int)):
                rid = None
                raise Fault(400, -32600, "The id is a text or a whole number.")
            params = message.get("params") or {}
            if not isinstance(params, dict):
                raise Fault(400, -32602, "params is an object.")
            modern = self._version(headers, message["method"], params)
            return 200, {"jsonrpc": "2.0", "id": rid, "result": self._answer(access, message["method"], params, modern)}
        except Fault as e:
            return e.status, {"jsonrpc": "2.0", "id": rid, "error": {"code": e.code, "message": str(e), **({"data": e.data} if e.data is not None else {})}}

    def _version(self, headers: dict[str, str], method: str, params: dict[str, Any]) -> bool:
        """True for a request of the present revision, whose headers must say the same as its body."""
        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        said, header = meta.get(META + "protocolVersion"), headers.get("mcp-protocol-version")
        if said is None and header != MODERN and (header is None or header in LEGACY or method == "initialize"):
            return False
        wanted = said or header
        if header != said:
            raise Fault(400, -32020, "Header mismatch: MCP-Protocol-Version and _meta do not say the same.")
        if wanted != MODERN:
            raise Fault(400, -32022, "Unsupported protocol version", {"supported": [MODERN, *LEGACY], "requested": wanted})
        if headers.get("mcp-method") != method:
            raise Fault(400, -32020, "Header mismatch: Mcp-Method does not name the method of the body.")
        if method == "tools/call" and _header(headers.get("mcp-name")) != params.get("name"):
            raise Fault(400, -32020, "Header mismatch: Mcp-Name does not name the tool of the body.")
        if not isinstance(meta.get(META + "clientCapabilities"), dict):
            raise Fault(400, -32602, "_meta needs clientCapabilities.")
        return True

    def _answer(self, access: dict[str, Any], method: str, params: dict[str, Any], modern: bool) -> dict[str, Any]:
        me = {"name": "aai-gateway", "version": __version__}
        about = f"Tools for one project of AAI, level '{access['level']}'. Every change and command is recorded."
        frame = {"resultType": "complete", "_meta": {META + "serverInfo": me}} if modern else {}
        fresh = {"ttlMs": 60000, "cacheScope": "private"} if modern else {}
        if method == "initialize" and not modern:
            asked = params.get("protocolVersion")
            return {"protocolVersion": asked if asked in LEGACY else LEGACY[0], "capabilities": {"tools": {}}, "serverInfo": me, "instructions": about}
        if method == "ping" and not modern:
            return {}
        if method == "server/discover" and modern:
            return {**frame, **fresh, "supportedVersions": [MODERN, *LEGACY], "capabilities": {"tools": {}}, "instructions": about}
        if method == "tools/list":
            specs = self.registry.specs(LEVELS[access["level"]])
            return {**frame, **fresh, "tools": [{"name": s.name, "description": s.description, "inputSchema": s.parameters,
                                                 "annotations": {"readOnlyHint": s.name in READ, "openWorldHint": False}} for s in specs]}
        if method == "tools/call":
            arguments = params.get("arguments") or {}
            if not isinstance(params.get("name"), str) or not isinstance(arguments, dict):
                raise Fault(400, -32602, "tools/call needs name and arguments.")
            ok, text = self.call(access, params["name"], arguments)
            return {**frame, "content": [{"type": "text", "text": text}], "isError": not ok}
        raise Fault(404, -32601, f"Method not found: {method}")

    # --- one tool ----------------------------------------------------------------------------------------------------------------------
    def call(self, access: dict[str, Any], name: str, arguments: dict[str, Any]) -> tuple[bool, str]:
        pid, allowed, actor = access["project_id"], LEVELS[access["level"]], f"gateway:{access['name']}"
        cfg, log = self.orch.harness_cfg, ActionLog(self.db, project_id=pid, actor=actor)
        self.db.execute("UPDATE gateway_access SET last_used_at=? WHERE id=?", (now_iso(), access["id"]))
        changes = name not in READ
        for value in (arguments.get("path"), arguments.get("cwd")):
            if isinstance(value, str) and SECRET_FILES.search(value.replace("\\", "/")):
                log(name, "refused", files=[value], detail="A file for keys or passwords is not given to connected programs.")
                return False, "BLOCKED by policy: files for keys and passwords are not available here."
        if self.orch.kill_switch():
            return False, "BLOCKED: all agents are paused in AAI."
        policy = Policy(self.orch.workspace(pid), set(allowed), set(cfg.get("allowed_executables", [])), int(cfg.get("command_timeout_seconds", 600)),
                        int(cfg.get("max_output_chars", 20000)), read_only=access["level"] == "read", limits=Limits.of(cfg))
        policy.interrupted, policy.record = self.orch.kill_switch, log
        ctx = ToolContext(policy, project_id=pid, services={"knowledge": self.knowledge})
        if not changes:
            r = self.registry.execute(ctx, name, arguments)
            return r.ok, redact_text(r.output)
        with self._locks.setdefault(pid, threading.Lock()):
            if name in allowed:
                if task := self.orch.busy_task(pid):
                    return False, f"Task #{task} is changing this project now. Try again when it is finished."
                self._checkpoint(access, actor)
            r = self.registry.execute(ctx, name, arguments)
            return r.ok, redact_text(r.output)

    def _checkpoint(self, access: dict[str, Any], actor: str) -> None:
        """The state before a program starts to change files, so a person can go back to it on the workspace page."""
        store, now = self.orch.services.get("checkpoints"), time.monotonic()
        if store is not None and now - self._saved.get(access["id"], -CHECKPOINT_EVERY) >= CHECKPOINT_EVERY:
            store.create(access["project_id"], label=f"Before changes by {access['name']}"[:200], actor=actor)
            self._saved[access["id"]] = now
