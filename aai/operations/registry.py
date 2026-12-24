"""Business function registry: the approved operations the AI Application Operations Agent may run.

An administrator or technical lead registers each operation of a delivered application, for example "look up a
driver's trips" (read) or "re-send the monthly fleet report" (change):

    {"name": "resend_monthly_report", "description": "Re-send the monthly fleet report e-mail",
     "risk": "change", "kind": "http", "connection": "fleet-test", "method": "POST",
     "path": "/api/reports/monthly/{month}/resend", "auth": "bearer",
     "params": {"month": {"type": "string", "pattern": "^2[0-9]{3}-[01][0-9]$", "required": true}}}

    {"name": "rebuild_search_index", "risk": "change", "kind": "command",
     "command": ["powershell", "-File", "ops\\\\rebuild-index.ps1", "-Area", "{area}"], "params": {...}}

* An agent can call only registered, enabled functions of its project, with parameters checked against the
  declared types, patterns, enumerations and lengths. Parameters are placed into the URL path (URL-encoded), the
  query or JSON body, or as whole argv items. Never into a shell.
* ``read`` functions run directly. ``change`` functions first create an approval (stage ``operations``); they run
  only after a different person approved that exact call (function + parameters), and each approval runs once.
* Every call is recorded in ``ops_calls`` and the audit log, with redacted output.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from .. import proc
from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj
from ..security.redaction import redact
from ..storage.db import Database, dumps, loads, now_iso

NAME_RX = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool}


class OpsError(ValueError):
    pass


def call_hash(name: str, params: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps({"f": name, "p": params}, sort_keys=True).encode()).hexdigest()


def _validate_params_schema(params: Any) -> dict[str, Any]:
    if not isinstance(params, dict):
        raise OpsError("'params' must be an object of parameter definitions")
    out = {}
    for k, spec in params.items():
        if not NAME_RX.match(k) or not isinstance(spec, dict):
            raise OpsError(f"Parameter '{k}': use a lowercase name and an object definition")
        if spec.get("type", "string") not in TYPES:
            raise OpsError(f"Parameter '{k}': type must be string, integer, number or boolean")
        if "pattern" in spec:
            re.compile(spec["pattern"])
        out[k] = {"type": spec.get("type", "string"), "required": bool(spec.get("required", False)),
                  "description": str(spec.get("description", ""))[:300],
                  **({"pattern": spec["pattern"]} if "pattern" in spec else {}),
                  **({"enum": list(spec["enum"])} if "enum" in spec else {}),
                  "max_length": int(spec.get("max_length", 200))}
    return out


def validate_function(data: dict[str, Any]) -> dict[str, Any]:
    name = str(data.get("name", ""))
    if not NAME_RX.match(name):
        raise OpsError("name: lowercase letters, digits and _ (e.g. resend_monthly_report)")
    risk, kind = data.get("risk", "read"), data.get("kind", "http")
    if risk not in ("read", "change"):
        raise OpsError("risk must be read or change")
    params = _validate_params_schema(data.get("params", {}))
    fn: dict[str, Any] = {"name": name, "description": str(data.get("description", ""))[:500], "risk": risk,
                          "kind": kind, "params": params, "timeout_seconds": int(data.get("timeout_seconds", 60))}
    if kind == "http":
        path = str(data.get("path", "/"))
        if not path.startswith("/") or "://" in path or ".." in path:
            raise OpsError("path must be relative to the connection's URL, e.g. /api/reports/{month}")
        method = str(data.get("method", "GET")).upper()
        if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
            raise OpsError("method must be GET, POST, PUT, PATCH or DELETE")
        if method != "GET" and risk == "read":
            raise OpsError("Only GET functions can be registered as read; mark the others as change")
        auth = data.get("auth", "none")
        if auth not in ("none", "basic", "bearer"):
            raise OpsError("auth must be none, basic or bearer (credentials come from the connection)")
        if not data.get("connection"):
            raise OpsError("connection: name of the web_app or deploy_target connection that gives the base URL")
        fn.update(connection=str(data["connection"]), method=method, path=path, auth=auth)
    elif kind == "command":
        cmd = data.get("command")
        if not isinstance(cmd, list) or not cmd or not all(isinstance(c, str) and c for c in cmd):
            raise OpsError("command must be an argv list, e.g. [\"powershell\", \"-File\", \"ops\\\\job.ps1\"]")
        if "{" in cmd[0]:
            raise OpsError("The program itself cannot be a parameter")
        for c in cmd:
            for ref in re.findall(r"\{([a-z0-9_]+)\}", c):
                if c != "{" + ref + "}":
                    raise OpsError(f"'{c}': a parameter must be a whole argument, e.g. \"{{{ref}}}\"")
        workdir = str(data.get("workdir", "."))
        if Path(workdir).is_absolute() or ".." in Path(workdir).parts:
            raise OpsError("workdir must be relative to the project workspace")
        fn.update(command=cmd, workdir=workdir)
    else:
        raise OpsError("kind must be http or command")
    for ref in re.findall(r"\{([a-z0-9_]+)\}", json.dumps([fn.get("path", ""), fn.get("command", [])])):
        if ref not in params:
            raise OpsError(f"'{{{ref}}}' is used but not declared in params")
    return fn


def check_params(fn: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    spec = fn["params"]
    unknown = sorted(set(values) - set(spec))
    if unknown:
        raise OpsError(f"Unknown parameters: {', '.join(unknown)}")
    out = {}
    for k, s in spec.items():
        if k not in values or values[k] is None:
            if s["required"]:
                raise OpsError(f"Missing parameter '{k}'")
            continue
        v = values[k]
        if s["type"] == "integer" and isinstance(v, bool) or not isinstance(v, TYPES[s["type"]]):
            raise OpsError(f"'{k}' must be {s['type']}")
        if isinstance(v, str):
            if len(v) > s["max_length"]:
                raise OpsError(f"'{k}' is longer than {s['max_length']} characters")
            if "pattern" in s and not re.fullmatch(s["pattern"], v):
                raise OpsError(f"'{k}' does not match the allowed format")
            if any(ch in v for ch in "\r\n\x00"):
                raise OpsError(f"'{k}' contains control characters")
        if "enum" in s and v not in s["enum"]:
            raise OpsError(f"'{k}' must be one of {s['enum']}")
        out[k] = v
    return out


class FunctionRegistry:
    def __init__(self, db: Database, *, connections: Any, approvals: Any, audit: Any, workspace_of: Any) -> None:
        self.db, self.connections, self.approvals, self.audit = db, connections, approvals, audit
        self.workspace_of = workspace_of
        self.transport: httpx.BaseTransport | None = None  # tests

    # ------------------------------------------------------------------ registry
    def create(self, project_id: int, data: dict[str, Any], *, actor: str) -> int:
        fn = validate_function(data)
        if fn["kind"] == "http":
            self._base(project_id, fn["connection"])
        if self.db.one("SELECT id FROM business_functions WHERE project_id=? AND name=?", (project_id, fn["name"])):
            raise OpsError(f"A function named '{fn['name']}' already exists in this project")
        cur = self.db.execute("INSERT INTO business_functions (project_id, name, definition, enabled, created_by,"
                              " created_at) VALUES (?,?,?,1,?,?)", (project_id, fn["name"], dumps(fn), actor, now_iso()))
        self.audit.record(actor=actor, action="ops.function.create", project_id=project_id,
                          target=f"function:{cur.lastrowid}", details={"name": fn["name"], "risk": fn["risk"]})
        return int(cur.lastrowid)

    def get(self, fid: int) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM business_functions WHERE id=?", (fid,))
        if not row:
            raise OpsError("Function not found")
        return {**loads(row["definition"], {}), "id": row["id"], "project_id": row["project_id"],
                "enabled": bool(row["enabled"]), "created_by": row["created_by"], "created_at": row["created_at"]}

    def by_name(self, project_id: int, name: str) -> dict[str, Any]:
        row = self.db.one("SELECT id FROM business_functions WHERE project_id=? AND name=?", (project_id, name))
        if not row:
            raise OpsError(f"No business function '{name}' is registered for this project")
        return self.get(row["id"])

    def list(self, project_id: int | None = None) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT id FROM business_functions" + (" WHERE project_id=?" if project_id else "")
                             + " ORDER BY name", (project_id,) if project_id else ())
        return [self.get(r["id"]) for r in rows]

    def set_enabled(self, fid: int, enabled: bool, *, actor: str) -> None:
        fn = self.get(fid)
        self.db.execute("UPDATE business_functions SET enabled=? WHERE id=?", (int(enabled), fid))
        self.audit.record(actor=actor, action="ops.function.enable" if enabled else "ops.function.disable",
                          project_id=fn["project_id"], target=f"function:{fid}")

    def delete(self, fid: int, *, actor: str) -> None:
        fn = self.get(fid)
        self.db.execute("DELETE FROM business_functions WHERE id=?", (fid,))
        self.audit.record(actor=actor, action="ops.function.delete", project_id=fn["project_id"],
                          target=f"function:{fid}", details={"name": fn["name"]})

    def calls(self, project_id: int, limit: int = 100) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM ops_calls WHERE project_id=? ORDER BY id DESC LIMIT ?", (project_id, limit))

    def enabled_count(self) -> int:
        return int(self.db.one("SELECT COUNT(*) AS n FROM business_functions WHERE enabled=1")["n"])

    # ------------------------------------------------------------------ calling
    def _base(self, project_id: int, name: str) -> dict[str, Any]:
        for kind in ("web_app", "deploy_target"):
            for c in self.connections.list(project_id, kind):
                if c["name"] == name and c["enabled"]:
                    return c
        raise OpsError(f"No enabled web_app or deploy_target connection named '{name}' for this project")

    def call(self, project_id: int, name: str, params: dict[str, Any], *, actor: str,
             approval_id: int | None = None) -> dict[str, Any]:
        fn = self.by_name(project_id, name)
        if not fn["enabled"]:
            raise OpsError(f"Function '{name}' is disabled")
        values = check_params(fn, params or {})
        sha = call_hash(name, values)
        if fn["risk"] == "change":
            if approval_id is None:
                aid = self.approvals.request(project_id=project_id, stage="operations",
                                             title=f"Run {name}({json.dumps(values, ensure_ascii=False)[:200]})",
                                             artifact_ref=f"function:{fn['id']}", artifact_sha=sha, requested_by=actor)
                self._record(project_id, fn, values, actor, "awaiting_approval", None, None, aid)
                if self.approvals.get(aid)["status"] == "approved":  # approved by the project's automated mode
                    return self.call(project_id, name, params, actor=actor, approval_id=aid)
                return {"status": "awaiting_approval", "approval_id": aid,
                        "message": f"Function '{name}' changes data, so approval #{aid} was requested. Call it again"
                                   f" with approval_id {aid} once a person has approved it."}
            self.approvals.require_approved(approval_id, sha, "operations")
            if self.db.one("SELECT id FROM ops_calls WHERE approval_id=? AND status IN ('succeeded','failed')",
                           (approval_id,)):
                raise OpsError(f"Approval #{approval_id} was already used; each approval runs once.")
        ok, code, output = self._http(project_id, fn, values) if fn["kind"] == "http" else \
            self._command(project_id, fn, values)
        status = "succeeded" if ok else "failed"
        cid = self._record(project_id, fn, values, actor, status, code, output, approval_id)
        self.audit.record(actor=actor, actor_type="agent" if actor.startswith("agent:") else "user",
                          action="ops.function.call", project_id=project_id, target=f"function:{fn['id']}",
                          result="ok" if ok else "failed", details={"name": name, "status_code": code,
                                                                    "approval": approval_id})
        return {"status": status, "call_id": cid, "code": code, "output": output}

    def _record(self, project_id: int, fn: dict[str, Any], values: dict[str, Any], actor: str, status: str,
                code: int | None, output: str | None, approval_id: int | None) -> int:
        cur = self.db.execute("INSERT INTO ops_calls (project_id, function_id, name, params, actor, status, code,"
                              " output, approval_id, ts) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (project_id, fn["id"], fn["name"], dumps(values), actor, status, code, output,
                               approval_id, now_iso()))
        return int(cur.lastrowid)

    def _http(self, project_id: int, fn: dict[str, Any], values: dict[str, Any]) -> tuple[bool, int | None, str]:
        conn = self._base(project_id, fn["connection"])
        base = (conn["config"].get("url") or conn["config"].get("base_url")).rstrip("/")
        used = set(re.findall(r"\{([a-z0-9_]+)\}", fn["path"]))
        path = re.sub(r"\{([a-z0-9_]+)\}", lambda m: quote(str(values.get(m.group(1), "")), safe=""), fn["path"])
        rest = {k: v for k, v in values.items() if k not in used}
        headers = {"Accept": "application/json"}
        secret = self.connections.secret(conn["id"])
        auth = None
        if fn["auth"] == "bearer" and secret:
            headers["Authorization"] = f"Bearer {secret}"
        elif fn["auth"] == "basic" and secret:
            auth = (conn["config"].get("username", ""), secret)
        kw: dict[str, Any] = {"params": rest} if fn["method"] in ("GET", "DELETE") else {"json": rest}
        try:
            with httpx.Client(timeout=fn["timeout_seconds"], trust_env=False, transport=self.transport,
                              verify=conn["config"].get("verify_tls", True), follow_redirects=False) as c:
                r = c.request(fn["method"], base + path, headers=headers, auth=auth, **kw)
            text = r.text
            if secret:
                text = text.replace(secret, "***")
            return r.status_code < 400, r.status_code, redact(text)[-4000:]
        except httpx.HTTPError as e:
            return False, None, f"{type(e).__name__}: {e}"

    def _command(self, project_id: int, fn: dict[str, Any], values: dict[str, Any]) -> tuple[bool, int | None, str]:
        ws = Path(self.workspace_of(project_id))
        cwd = (ws / fn["workdir"]).resolve()
        if ws.resolve() not in (cwd, *cwd.parents) or not cwd.is_dir():
            return False, None, "The working folder does not exist in the project workspace."
        argv = []
        for a in fn["command"]:
            m = re.fullmatch(r"\{([a-z0-9_]+)\}", a)
            if m:
                if m.group(1) in values:
                    argv.append(str(values[m.group(1)]))
            else:
                argv.append(a)
        env = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP",
                                                                     "USERPROFILE", "HOME", "PATHEXT", "COMSPEC")}
        try:
            p = proc.run(argv, cwd=cwd, env=env, timeout=fn["timeout_seconds"])
            return p.returncode == 0, p.returncode, redact((p.stdout or "") + (p.stderr or ""))[-4000:]
        except FileNotFoundError:
            return False, None, f"Program not found: {argv[0]}"
        except subprocess.TimeoutExpired:
            return False, None, f"Stopped after {fn['timeout_seconds']} s"


# ---------------------------------------------------------------------- agent tools
TOOL_NAMES = {"ops_list_functions", "ops_call_function"}


def _reg(ctx: ToolContext) -> FunctionRegistry:
    r = ctx.services.get("functions")
    if r is None or ctx.project_id is None:
        raise RuntimeError("The business function registry is not available for this task.")
    return r


def _list(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    fns = [f for f in _reg(ctx).list(ctx.project_id) if f["enabled"]]
    if not fns:
        return ToolResult(True, "No business functions are registered for this project.", {"count": 0})
    lines = []
    for f in fns:
        ps = ", ".join(f"{k}: {s['type']}{'' if s['required'] else ' (optional)'}"
                       + (f" one of {s['enum']}" if "enum" in s else "") for k, s in f["params"].items())
        lines.append(f"{f['name']} [{f['risk']}{' - needs approval' if f['risk'] == 'change' else ''}]:"
                     f" {f['description']} ({ps or 'no parameters'})")
    return ToolResult(True, "\n".join(lines), {"count": len(fns)})


def _call(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    res = _reg(ctx).call(ctx.project_id, str(args["name"]), args.get("params") or {},
                         actor=f"agent:task{ctx.task_id}", approval_id=args.get("approval_id"))
    if res["status"] == "awaiting_approval":
        return ToolResult(True, res["message"], res)
    return ToolResult(True, f"{args['name']} {res['status'].upper()} (code {res['code']}):\n{res['output']}", res)


def register(reg: ToolRegistry) -> None:
    reg.register(Tool("ops_list_functions", "List the business functions registered for this project's application"
                      " with their parameters and whether they need approval.", _obj({}, []), "read", _list))
    reg.register(Tool("ops_call_function", "Call a registered business function with parameters. Functions that"
                      " change data first request a human approval and run only when called again with the approved"
                      " approval_id.", _obj({"name": {"type": "string"}, "params": {"type": "object"},
                                             "approval_id": {"type": "integer"}}, ["name"]), "external", _call))
