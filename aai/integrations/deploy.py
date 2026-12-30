"""Deployment targets and post-deployment checks.

A ``deploy_target`` connection is defined by an administrator (permission ``integrations.manage``):

    {"environment": "test" | "production", "command": ["powershell", "-File", "deploy\\\\to-iis.ps1"],
     "workdir": ".", "url": "http://test-server/fleet", "health_path": "/", "timeout_seconds": 900}

The command is an argv list run without a shell in the project workspace, with ``AAI_ENVIRONMENT``,
``AAI_TARGET_URL`` and ``AAI_WORKSPACE`` set, plus the connection secret (if any) as ``AAI_DEPLOY_SECRET``.
Agents cannot define or change it. A deployment succeeds only when the command exits 0 **and** the
health check of ``url + health_path`` answers below HTTP 400. Production targets are only used by the
pipeline after a release-manager approval.

``load_test`` performs a basic, real HTTP load test against the deployed URL (concurrency, requests,
latency percentiles, error rate) for performance evidence when JMeter is not available.
"""

from __future__ import annotations

import os
import statistics
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .. import proc
from ..security.redaction import redact


def validate_deploy_target(cfg: dict[str, Any]) -> dict[str, Any]:
    from .connections import ConnectionError_, _http_url

    cmd = cfg.get("command")
    if not isinstance(cmd, list) or not cmd or not all(isinstance(c, str) and c for c in cmd):
        raise ConnectionError_("'command' must be a non-empty argv list, e.g. [\"powershell\", \"-File\", \"deploy.ps1\"]")
    env = cfg.get("environment", "test")
    if env not in ("test", "uat", "production"):
        raise ConnectionError_("environment must be test, uat or production")
    workdir = str(cfg.get("workdir", "."))
    if Path(workdir).is_absolute() or ".." in Path(workdir).parts:
        raise ConnectionError_("'workdir' must be relative to the project workspace")
    return {"environment": env, "command": cmd, "workdir": workdir, "url": _http_url(cfg.get("url"), "url"),
            "health_path": str(cfg.get("health_path", "/")), "timeout_seconds": int(cfg.get("timeout_seconds", 900)),
            "verify_tls": bool(cfg.get("verify_tls", True))}


def health_check(url: str, *, verify: bool = True, attempts: int = 5, delay: float = 2.0,
                 transport: httpx.BaseTransport | None = None) -> tuple[bool, str]:
    last = ""
    with httpx.Client(timeout=15, trust_env=False, verify=verify, transport=transport, follow_redirects=True) as c:
        for i in range(attempts):
            try:
                r = c.get(url)
                if r.status_code < 400:
                    return True, f"HTTP {r.status_code} from {url}"
                last = f"HTTP {r.status_code} from {url}"
            except httpx.HTTPError as e:
                last = f"{type(e).__name__}: {e}"
            if i < attempts - 1:
                time.sleep(delay)
    return False, last


# What a deployment command gets of AAI's own environment: where the programs are, and no secret. A build on Windows needs the
# folders of the system too: without Program Files NuGet ends with "Value cannot be null. (Parameter 'path1')".
FOR_THE_COMMAND = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME", "PATHEXT", "COMSPEC", "AAI_TOOLS_DIR", "AAI_MAVEN_REPO",
                   "JAVA_HOME", "MAVEN_OPTS", "OS", "SYSTEMDRIVE", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES",
                   "COMMONPROGRAMFILES(X86)", "PROGRAMDATA", "ALLUSERSPROFILE", "APPDATA", "LOCALAPPDATA", "PROCESSOR_ARCHITECTURE",
                   "NUMBER_OF_PROCESSORS", "DOTNET_ROOT", "NUGET_PACKAGES"}


def run_deployment(connection: dict[str, Any], workspace: Path, secret: str | None,
                   health_attempts: int = 5) -> dict[str, Any]:
    cfg = connection["config"]
    workdir = (workspace / cfg["workdir"]).resolve()
    if workspace.resolve() not in (workdir, *workdir.parents):
        raise PermissionError("Deployment workdir escapes the workspace")
    env = {k: v for k, v in os.environ.items() if k.upper() in FOR_THE_COMMAND}
    env.update({"AAI_ENVIRONMENT": cfg["environment"], "AAI_TARGET_URL": cfg["url"], "AAI_WORKSPACE": str(workspace)})
    if secret:
        env["AAI_DEPLOY_SECRET"] = secret
    started = time.time()
    try:
        done = proc.run(cfg["command"], cwd=workdir, env=env, timeout=cfg["timeout_seconds"])
        exit_code, output = done.returncode, (done.stdout + done.stderr)
    except FileNotFoundError:
        exit_code, output = None, f"Deployment command not found: {cfg['command'][0]}"
    except subprocess.TimeoutExpired:
        exit_code, output = None, f"Deployment timed out after {cfg['timeout_seconds']} s"
    output = redact(output.replace(secret, "***") if secret else output)[-8000:]
    result = {"target": connection["name"], "environment": cfg["environment"], "command": cfg["command"],
              "exit_code": exit_code, "seconds": round(time.time() - started, 1), "output": output, "url": cfg["url"]}
    if exit_code == 0:
        ok, msg = health_check(cfg["url"].rstrip("/") + "/" + cfg["health_path"].lstrip("/"),
                               verify=cfg.get("verify_tls", True), attempts=health_attempts)
        result.update(health_ok=ok, health=msg, ok=ok)
    else:
        result.update(health_ok=False, health="not checked (deployment command failed)", ok=False)
    return result


def load_test(base_url: str, paths: list[str], *, requests: int = 200, concurrency: int = 10,
              p95_ms_max: float = 2000, error_rate_max: float = 0.01, verify: bool = True,
              transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    """Real HTTP load against the deployed application (GET requests, round-robin over paths)."""
    host = urlparse(base_url).hostname
    if not host:
        raise ValueError("A valid base URL is required")
    urls = [base_url.rstrip("/") + "/" + p.lstrip("/") for p in (paths or ["/"])]
    latencies: list[float] = []
    errors: list[str] = []
    lock = threading.Lock()
    counter = iter(range(requests))

    def worker() -> None:
        with httpx.Client(timeout=30, trust_env=False, verify=verify, transport=transport) as c:
            for i in counter:
                url = urls[i % len(urls)]
                t0 = time.perf_counter()
                try:
                    r = c.get(url)
                    ok = r.status_code < 400
                    err = None if ok else f"HTTP {r.status_code} {url}"
                except httpx.HTTPError as e:
                    err = f"{type(e).__name__} {url}"
                dt = (time.perf_counter() - t0) * 1000
                with lock:
                    latencies.append(dt)
                    if err:
                        errors.append(err)

    started = time.perf_counter()
    threads = [threading.Thread(target=worker) for _ in range(max(1, concurrency))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    total_s = time.perf_counter() - started
    lat = sorted(latencies)

    def pct(p: float) -> float:
        return round(lat[min(len(lat) - 1, int(round(p / 100 * (len(lat) - 1))))], 1) if lat else 0.0

    error_rate = len(errors) / max(1, len(lat))
    result = {"requests": len(lat), "concurrency": concurrency, "seconds": round(total_s, 2),
              "throughput_rps": round(len(lat) / total_s, 1) if total_s else 0.0,
              "p50_ms": pct(50), "p95_ms": pct(95), "max_ms": round(lat[-1], 1) if lat else 0.0,
              "mean_ms": round(statistics.fmean(lat), 1) if lat else 0.0, "error_rate": round(error_rate, 4),
              "errors_sample": errors[:5], "thresholds": {"p95_ms_max": p95_ms_max, "error_rate_max": error_rate_max}}
    result["ok"] = bool(lat) and result["p95_ms"] <= p95_ms_max and error_rate <= error_rate_max
    return result
