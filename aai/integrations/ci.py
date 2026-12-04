"""CI servers (Jenkins, TFS / Azure DevOps Server builds) and deployment tools for the CI/CD and Deployment Agents.

A ``ci_server`` connection is defined by an administrator:

    {"type": "jenkins", "url": "https://jenkins.company.local/", "username": "aai", "jobs": ["fleet-build"],
     "allow_trigger": true}
    {"type": "tfs_build", "url": "https://tfs.company.local/tfs/DefaultCollection", "project": "Fleet",
     "definitions": [12, 14], "allow_trigger": true}

The API token (Jenkins) or personal access token (TFS) lives in the secret store. Agents can only see and start
the jobs / build definitions listed in the connection, and only when ``allow_trigger`` is on.

Deployment tools reuse ``deploy_target`` connections. Agents may deploy to development, test or uat targets;
production deployment is refused here and only happens in the delivery pipeline after a release-manager approval.
"""

from __future__ import annotations

import base64
import re
import time
from typing import Any
from urllib.parse import quote

import httpx

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj
from ..security.redaction import redact
from . import deploy as deploy_mod

CI_TOOLS = {"ci_list_jobs", "ci_trigger_build", "ci_build_status", "ci_build_log"}
DEPLOY_TOOLS = {"deploy_list_targets", "deploy_run", "deploy_health_check"}
JOB_RX = re.compile(r"^[A-Za-z0-9 _.()/-]{1,200}$")


class CIError(RuntimeError):
    pass


def validate_ci(cfg: dict[str, Any]) -> dict[str, Any]:
    from .connections import ConnectionError_, _http_url

    typ = cfg.get("type", "jenkins")
    if typ not in ("jenkins", "tfs_build", "teamcity"):
        raise ConnectionError_("type must be jenkins, tfs_build or teamcity")
    out: dict[str, Any] = {"type": typ, "url": _http_url(cfg.get("url"), "url"),
                           "allow_trigger": bool(cfg.get("allow_trigger", False)),
                           "verify_tls": bool(cfg.get("verify_tls", True)), "ca_bundle": cfg.get("ca_bundle") or None,
                           "environment": "ci"}
    if typ == "jenkins":
        jobs = [str(j).strip() for j in cfg.get("jobs") or [] if str(j).strip()]
        if not jobs or not all(JOB_RX.match(j) for j in jobs):
            raise ConnectionError_("List the Jenkins jobs agents may use in 'jobs' (e.g. [\"fleet-build\"])")
        out.update(jobs=jobs, username=str(cfg.get("username", "")).strip())
    elif typ == "teamcity":
        bts = [str(j).strip() for j in cfg.get("build_types") or [] if str(j).strip()]
        if not bts or not all(re.match(r"^[A-Za-z0-9_]{1,120}$", b) for b in bts):
            raise ConnectionError_("List the TeamCity build configuration ids agents may use in 'build_types'")
        out.update(build_types=bts)
    else:
        project = str(cfg.get("project", "")).strip()
        defs = cfg.get("definitions") or []
        if not project:
            raise ConnectionError_("'project' is required for tfs_build")
        try:
            defs = [int(d) for d in defs]
        except (TypeError, ValueError):
            raise ConnectionError_("'definitions' must be build definition ids (numbers)") from None
        if not defs:
            raise ConnectionError_("List the build definition ids agents may use in 'definitions'")
        out.update(project=project, definitions=defs, api_version=str(cfg.get("api_version", "5.0")))
    return out


class CIClient:
    def __init__(self, cfg: dict[str, Any], secret: str | None, *, transport: httpx.BaseTransport | None = None):
        self.cfg = cfg
        self.base = cfg["url"].rstrip("/")
        user = cfg.get("username", "") if cfg["type"] == "jenkins" else ""
        headers = {"Accept": "application/json"}
        if secret and cfg["type"] == "teamcity":
            headers["Authorization"] = f"Bearer {secret}"
        elif secret:
            headers["Authorization"] = "Basic " + base64.b64encode(f"{user}:{secret}".encode()).decode()
        verify: Any = cfg.get("ca_bundle") or cfg.get("verify_tls", True)
        self.http = httpx.Client(headers=headers, timeout=30, trust_env=False, verify=verify, transport=transport,
                                 follow_redirects=False)

    def close(self) -> None:
        self.http.close()

    def _req(self, method: str, url: str, **kw: Any) -> httpx.Response:
        r = self.http.request(method, url, **kw)
        if r.status_code in (401, 403):
            raise CIError(f"The CI server refused access (HTTP {r.status_code}). Check the user and token.")
        if r.status_code in (301, 302, 303, 307, 308) and method == "GET":
            raise CIError(f"The CI server redirected to {r.headers.get('location')} (often a sign-in page).")
        if r.status_code >= 400:
            raise CIError(f"CI server error HTTP {r.status_code}: {r.text[:300]}")
        return r

    # -- Jenkins -------------------------------------------------------------------------------
    def _job(self, job: str) -> str:
        if job not in self.cfg["jobs"]:
            raise PermissionError(f"Job '{job}' is not in this connection's allowed jobs: {', '.join(self.cfg['jobs'])}")
        return self.base + "".join(f"/job/{quote(p, safe='')}" for p in job.split("/"))

    def _crumb(self) -> dict[str, str]:
        try:
            r = self.http.get(f"{self.base}/crumbIssuer/api/json")
            if r.status_code == 200:
                d = r.json()
                return {d["crumbRequestField"]: d["crumb"]}
        except (httpx.HTTPError, ValueError, KeyError):
            pass
        return {}

    # -- common --------------------------------------------------------------------------------
    def _bt(self, bt: str) -> str:
        if bt not in self.cfg["build_types"]:
            raise PermissionError(f"Build configuration '{bt}' is not in this connection's allowed build_types.")
        return bt

    def test(self) -> str:
        if self.cfg["type"] == "teamcity":
            d = self._req("GET", f"{self.base}/app/rest/server").json()
            return f"Connected to TeamCity {d.get('version', '')}".strip()
        if self.cfg["type"] == "jenkins":
            d = self._req("GET", f"{self.base}/api/json", params={"tree": "mode,nodeDescription"}).json()
            return f"Connected to Jenkins ({d.get('nodeDescription') or d.get('mode', 'ok')})"
        d = self._req("GET", f"{self.base}/{self.cfg['project']}/_apis/build/definitions",
                      params={"api-version": self.cfg["api_version"], "$top": 200}).json()
        names = {x["id"]: x["name"] for x in d.get("value", [])}
        missing = [i for i in self.cfg["definitions"] if i not in names]
        return f"Connected to TFS builds of '{self.cfg['project']}'" + (f"; unknown definitions {missing}" if missing else "")

    def jobs(self) -> list[dict[str, Any]]:
        out = []
        if self.cfg["type"] == "teamcity":
            for bt in self.cfg["build_types"]:
                d = self._req("GET", f"{self.base}/app/rest/builds",
                              params={"locator": f"buildType:(id:{bt}),count:1,defaultFilter:false"}).json()
                b = (d.get("build") or [{}])[0]
                out.append({"job": bt, "last_build": b.get("id"), "result": b.get("status"), "status": b.get("state"),
                            "number": b.get("number")})
            return out
        if self.cfg["type"] == "jenkins":
            for j in self.cfg["jobs"]:
                d = self._req("GET", self._job(j) + "/api/json",
                              params={"tree": "name,color,lastBuild[number,result,timestamp,building]"}).json()
                lb = d.get("lastBuild") or {}
                out.append({"job": j, "last_build": lb.get("number"), "result": lb.get("result"),
                            "building": lb.get("building"), "status": d.get("color")})
            return out
        for i in self.cfg["definitions"]:
            d = self._req("GET", f"{self.base}/{self.cfg['project']}/_apis/build/builds",
                          params={"definitions": i, "$top": 1, "api-version": self.cfg["api_version"]}).json()
            b = (d.get("value") or [{}])[0]
            out.append({"job": str(i), "last_build": b.get("id"), "result": b.get("result"), "status": b.get("status"),
                        "name": (b.get("definition") or {}).get("name")})
        return out

    def trigger(self, job: str, params: dict[str, str]) -> dict[str, Any]:
        if not self.cfg.get("allow_trigger"):
            raise PermissionError("This CI connection does not allow starting builds (allow_trigger is off).")
        if self.cfg["type"] == "teamcity":
            body: dict[str, Any] = {"buildType": {"id": self._bt(job)}}
            if params:
                body["properties"] = {"property": [{"name": k, "value": str(v)} for k, v in params.items()]}
            d = self._req("POST", f"{self.base}/app/rest/buildQueue", json=body).json()
            return {"job": job, "build": d.get("id"), "status": d.get("state")}
        if self.cfg["type"] == "jenkins":
            url = self._job(job) + ("/buildWithParameters" if params else "/build")
            r = self._req("POST", url, params=params or None, headers=self._crumb())
            queue = r.headers.get("location", "")
            number = None
            for _ in range(10):  # wait briefly for the queue item to become a build
                if not queue:
                    break
                q = self.http.get(queue.rstrip("/") + "/api/json")
                if q.status_code == 200 and (q.json().get("executable") or {}).get("number"):
                    number = q.json()["executable"]["number"]
                    break
                time.sleep(1)
            return {"job": job, "queued": queue, "build": number}
        try:
            defid = int(job)
        except ValueError:
            raise PermissionError("For TFS builds give the build definition id.") from None
        if defid not in self.cfg["definitions"]:
            raise PermissionError(f"Definition {defid} is not in this connection's allowed definitions.")
        body: dict[str, Any] = {"definition": {"id": defid}}
        if params:
            import json
            body["parameters"] = json.dumps(params)
        d = self._req("POST", f"{self.base}/{self.cfg['project']}/_apis/build/builds",
                      params={"api-version": self.cfg["api_version"]}, json=body).json()
        return {"job": job, "build": d.get("id"), "status": d.get("status")}

    def status(self, job: str, build: int) -> dict[str, Any]:
        if self.cfg["type"] == "teamcity":
            d = self._req("GET", f"{self.base}/app/rest/builds/id:{int(build)}").json()
            self._bt(d.get("buildTypeId", ""))
            return {"job": d.get("buildTypeId"), "build": d.get("id"), "number": d.get("number"),
                    "result": d.get("status"), "building": d.get("state") != "finished", "status": d.get("state"),
                    "url": d.get("webUrl")}
        if self.cfg["type"] == "jenkins":
            d = self._req("GET", f"{self._job(job)}/{int(build)}/api/json",
                          params={"tree": "number,result,building,duration,timestamp,url"}).json()
            return {"job": job, "build": d.get("number"), "result": d.get("result"), "building": d.get("building"),
                    "duration_s": round((d.get("duration") or 0) / 1000, 1), "url": d.get("url")}
        d = self._req("GET", f"{self.base}/{self.cfg['project']}/_apis/build/builds/{int(build)}",
                      params={"api-version": self.cfg["api_version"]}).json()
        if (d.get("definition") or {}).get("id") not in self.cfg["definitions"]:
            raise PermissionError("That build does not belong to an allowed definition.")
        return {"job": str(d["definition"]["id"]), "build": d.get("id"), "result": d.get("result"),
                "building": d.get("status") != "completed", "status": d.get("status")}

    def log(self, job: str, build: int, max_chars: int = 8000) -> str:
        if self.cfg["type"] == "teamcity":
            self.status(job, build)
            text = self._req("GET", f"{self.base}/downloadBuildLog.html", params={"buildId": int(build)}).text
            return redact(text)[-max_chars:]
        if self.cfg["type"] == "jenkins":
            text = self._req("GET", f"{self._job(job)}/{int(build)}/consoleText").text
        else:
            self.status(job, build)
            logs = self._req("GET", f"{self.base}/{self.cfg['project']}/_apis/build/builds/{int(build)}/logs",
                             params={"api-version": self.cfg["api_version"]}).json().get("value", [])
            text = ""
            for lg in logs[-3:]:
                text += self._req("GET", lg["url"]).text + "\n"
        return redact(text)[-max_chars:]


def tester(config: dict[str, Any], secret: str | None, transport: httpx.BaseTransport | None = None) -> tuple[bool, str]:
    c = CIClient(config, secret, transport=transport)
    try:
        return True, c.test()
    except (CIError, httpx.HTTPError) as e:
        return False, str(e)
    finally:
        c.close()


# ---------------------------------------------------------------------- CI tools
def _client(ctx: ToolContext) -> tuple[CIClient, dict[str, Any]]:
    store = ctx.services.get("connections")
    if store is None:
        raise RuntimeError("Connection store not available.")
    conn = store.for_project(ctx.project_id, "ci_server")
    return CIClient(conn["config"], store.secret(conn["id"]), transport=ctx.services.get("ci_transport")), conn


def _with_client(fn: Any) -> Any:
    def run(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        c, conn = _client(ctx)
        try:
            return fn(ctx, args, c, conn)
        finally:
            c.close()
    return run


def _audit(ctx: ToolContext, action: str, target: str, result: str, details: dict[str, Any]) -> None:
    audit = ctx.services.get("audit")
    if audit:
        audit.record(actor=f"agent:task{ctx.task_id}", actor_type="agent", action=action, project_id=ctx.project_id,
                     target=target, result=result, details=details)


@_with_client
def _jobs(ctx, args, c, conn) -> ToolResult:
    rows = c.jobs()
    lines = [f"{r['job']}: last build {r['last_build']} {r.get('result') or r.get('status') or ''}"
             + (" (running)" if r.get("building") else "") for r in rows]
    return ToolResult(True, f"CI server {conn['name']} ({conn['config']['type']}), starting builds "
                      f"{'allowed' if conn['config']['allow_trigger'] else 'not allowed'}:\n" + "\n".join(lines),
                      {"jobs": rows})


@_with_client
def _trigger(ctx, args, c, conn) -> ToolResult:
    params = {str(k): str(v) for k, v in (args.get("parameters") or {}).items()}
    res = c.trigger(str(args["job"]), params)
    _audit(ctx, "ci.trigger", f"connection:{conn['id']}", "ok", {"job": args["job"], "build": res.get("build")})
    return ToolResult(True, f"Build started for {args['job']}" + (f": build {res['build']}" if res.get("build")
                                                                   else f" (queued: {res.get('queued')})"), res)


@_with_client
def _status(ctx, args, c, conn) -> ToolResult:
    res = c.status(str(args["job"]), int(args["build"]))
    state = "running" if res.get("building") else (res.get("result") or res.get("status"))
    return ToolResult(True, f"{res['job']} build {res['build']}: {state}", res)


@_with_client
def _log(ctx, args, c, conn) -> ToolResult:
    text = c.log(str(args["job"]), int(args["build"]))
    return ToolResult(True, text or "(empty log)", {"chars": len(text)})


# ---------------------------------------------------------------------- deployment tools
def deploy_targets(connections: Any, project_id: int | None, *, include_production: bool = False) -> list[dict]:
    return [c for c in connections.list(project_id, "deploy_target")
            if c["enabled"] and (include_production or c["config"]["environment"] != "production")]


def _deploy_target(ctx: ToolContext, name: str) -> dict[str, Any]:
    store = ctx.services["connections"]
    allc = deploy_targets(store, ctx.project_id, include_production=True)
    c = next((x for x in allc if x["name"] == name), None)
    if c is None:
        raise PermissionError(f"No deployment target '{name}' for this project. Targets: "
                              + (", ".join(x["name"] for x in allc) or "none"))
    if c["config"]["environment"] == "production":
        raise PermissionError("Production deployment is never done by an agent. It runs only in the delivery"
                              " pipeline after the release manager approves the exact build.")
    return c


def _deploy_list(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    rows = deploy_targets(ctx.services["connections"], ctx.project_id, include_production=True)
    lines = [f"{c['name']}: {c['config']['environment']} {c['config']['url']}"
             + (" (agents may not deploy here)" if c["config"]["environment"] == "production" else "") for c in rows]
    return ToolResult(True, "\n".join(lines) or "No deployment target configured.",
                      {"targets": [{"name": c["name"], "environment": c["config"]["environment"],
                                    "url": c["config"]["url"]} for c in rows]})


def _deploy_run(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    c = _deploy_target(ctx, str(args["target"]))
    store = ctx.services["connections"]
    res = deploy_mod.run_deployment(c, ctx.policy.workspace, store.secret(c["id"]),
                                    health_attempts=int(ctx.services.get("deploy_health_attempts", 5)))
    _audit(ctx, "deploy.run", f"connection:{c['id']}", "ok" if res["ok"] else "failed",
           {"environment": res["environment"], "exit_code": res["exit_code"], "health": res["health"]})
    verdict = "DEPLOYED" if res["ok"] else "FAILED"
    return ToolResult(True, f"{verdict} to {res['target']} ({res['environment']}): command exit {res['exit_code']},"
                      f" health {res['health']}, {res['seconds']} s.\nOutput (last part):\n{res['output'][-2000:]}", res)


def _deploy_health(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    rows = deploy_targets(ctx.services["connections"], ctx.project_id, include_production=True)
    c = next((x for x in rows if x["name"] == args["target"]), None)
    if c is None:
        raise PermissionError(f"No deployment target '{args['target']}' for this project.")
    cfg = c["config"]
    ok, msg = deploy_mod.health_check(cfg["url"].rstrip("/") + "/" + cfg["health_path"].lstrip("/"),
                                      verify=cfg.get("verify_tls", True), attempts=1)
    return ToolResult(True, f"{'HEALTHY' if ok else 'UNHEALTHY'}: {msg}", {"ok": ok, "message": msg})


def register(reg: ToolRegistry) -> None:
    s, i = {"type": "string"}, {"type": "integer"}
    reg.register(Tool("ci_list_jobs", "List the CI jobs / build definitions this project may use, with their last"
                      " build result.", _obj({}, []), "read", _jobs))
    reg.register(Tool("ci_trigger_build", "Start a build of an allowed CI job (Jenkins job name or TFS build"
                      " definition id), optionally with parameters. Only when the connection allows it.",
                      _obj({"job": s, "parameters": {"type": "object"}}, ["job"]), "external", _trigger))
    reg.register(Tool("ci_build_status", "Get the result of a CI build.", _obj({"job": s, "build": i},
                                                                                 ["job", "build"]), "read", _status))
    reg.register(Tool("ci_build_log", "Read the end of a CI build's log.", _obj({"job": s, "build": i},
                                                                                  ["job", "build"]), "read", _log))
    reg.register(Tool("deploy_list_targets", "List this project's deployment targets and their environments.",
                      _obj({}, []), "read", _deploy_list))
    reg.register(Tool("deploy_run", "Deploy the workspace to a development, test or UAT target with the"
                      " administrator-defined command, then check its health URL. Production is refused.",
                      _obj({"target": s}, ["target"]), "external", _deploy_run))
    reg.register(Tool("deploy_health_check", "Check the health URL of a deployment target once (any environment,"
                      " read only).", _obj({"target": s}, ["target"]), "read", _deploy_health))
