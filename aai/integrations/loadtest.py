"""Performance and load testing for the Performance and Load Testing Agent.

Three engines, all producing the same result shape (requests, throughput, p50/p95/max latency, error rate, ok):

* ``builtin``: real HTTP GET load from AAI itself (``deploy.load_test``). Always available.
* ``jmeter``: Apache JMeter in non-GUI mode with a ``.jmx`` plan from the project workspace; results are read from
  the JTL file JMeter writes. Needs ``jmeter`` (and Java) on this PC.
* ``k6``: a k6 script from the workspace; results from ``--summary-export``. Needs ``k6`` on this PC.

Load is only ever sent to a **non-production** target that an administrator configured: a ``deploy_target`` or
``web_app`` connection with environment development, test or uat. JMeter plans and k6 scripts are checked so they
cannot address other hosts; the target is passed to them as ``-Jtarget_*`` properties / ``TARGET_URL``.
Requests, concurrency and duration are capped. Every run is audited and saved under ``reports/load/``.
"""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from xml.etree import ElementTree as ET  # nosec B405 - parses the project's own plan; no entity expansion used

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj
from ..security.redaction import redact
from . import deploy as deploy_mod

TOOL_NAMES = {"load_test_targets", "load_test_run", "jmeter_run", "k6_run"}
MAX_REQUESTS, MAX_CONCURRENCY, MAX_SECONDS = 5000, 50, 1800
LOAD_KINDS = ("deploy_target", "web_app")


class LoadTestError(ValueError):
    pass


def tool_path(name: str) -> str | None:
    exe = shutil.which(name)
    if exe:
        return exe
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), r"C:\tools", r"C:\apache"):
            for p in Path(base).glob(f"*{name}*/bin/{name}.bat") if Path(base).exists() else []:
                return str(p)
            for p in Path(base).glob(f"*{name}*/{name}.exe") if Path(base).exists() else []:
                return str(p)
    return None


def engines() -> dict[str, dict[str, Any]]:
    return {"builtin": {"available": True, "path": None},
            "jmeter": {"available": bool(tool_path("jmeter")), "path": tool_path("jmeter")},
            "k6": {"available": bool(tool_path("k6")), "path": tool_path("k6")}}


def targets(connections: Any, project_id: int | None) -> list[dict[str, Any]]:
    out = []
    for kind in LOAD_KINDS:
        for c in connections.list(project_id, kind):
            cfg = c["config"]
            url = cfg.get("url") or cfg.get("base_url")
            if c["enabled"] and url and cfg.get("environment", "test") != "production":
                out.append({"name": c["name"], "kind": kind, "url": url.rstrip("/"),
                            "environment": cfg.get("environment", "test"), "verify_tls": cfg.get("verify_tls", True)})
    return out


def _target(ctx: ToolContext, name: str) -> dict[str, Any]:
    store = ctx.services.get("connections")
    if store is None:
        raise RuntimeError("Connection store not available.")
    found = [t for t in targets(store, ctx.project_id) if t["name"] == name]
    if not found:
        names = ", ".join(t["name"] for t in targets(store, ctx.project_id)) or "none"
        raise PermissionError(f"'{name}' is not a non-production target of this project. Allowed targets: {names}."
                              " Production is never load tested.")
    return found[0]


def _bounds(requests: int, concurrency: int) -> tuple[int, int]:
    if not 1 <= requests <= MAX_REQUESTS:
        raise LoadTestError(f"requests must be between 1 and {MAX_REQUESTS}")
    if not 1 <= concurrency <= MAX_CONCURRENCY:
        raise LoadTestError(f"concurrency must be between 1 and {MAX_CONCURRENCY}")
    return requests, concurrency


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    return round(v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))], 1)


def summarize(latencies: list[float], errors: list[str], seconds: float, *, p95_ms_max: float,
              error_rate_max: float, engine: str) -> dict[str, Any]:
    n = len(latencies)
    rate = len(errors) / max(1, n)
    res = {"engine": engine, "requests": n, "seconds": round(seconds, 2),
           "throughput_rps": round(n / seconds, 1) if seconds else 0.0, "p50_ms": _pct(latencies, 50),
           "p95_ms": _pct(latencies, 95), "max_ms": round(max(latencies), 1) if latencies else 0.0,
           "error_rate": round(rate, 4), "errors_sample": errors[:5],
           "thresholds": {"p95_ms_max": p95_ms_max, "error_rate_max": error_rate_max}}
    res["ok"] = n > 0 and res["p95_ms"] <= p95_ms_max and rate <= error_rate_max
    return res


def parse_jtl(path: Path) -> tuple[list[float], list[str], float]:
    """JMeter CSV results: timeStamp, elapsed, label, responseCode, ..., success."""
    lat, errs, first, last = [], [], None, None
    with path.open(newline="", encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh):
            try:
                ts, el = int(row["timeStamp"]), float(row["elapsed"])
            except (KeyError, ValueError):
                continue
            lat.append(el)
            first = ts if first is None else min(first, ts)
            last = ts + el if last is None else max(last, ts + el)
            if str(row.get("success", "true")).lower() != "true":
                errs.append(f"{row.get('responseCode', '')} {row.get('label', '')} {row.get('failureMessage', '')}".strip())
    return lat, errs, ((last - first) / 1000 if first is not None and last is not None else 0.0)


def check_jmx(path: Path, host: str) -> None:
    """Refuse plans whose HTTP samplers name another host (the target must come from ${__P(target_host)})."""
    tree = ET.parse(path)  # nosec B314 - the plan is a workspace file; ElementTree does not resolve external entities
    for el in tree.iter():
        if el.tag == "stringProp" and el.get("name") in ("HTTPSampler.domain", "HTTPsampler.domain"):
            val = (el.text or "").strip()
            if val and "${" not in val and val.lower() != host.lower():
                raise PermissionError(f"The plan addresses host '{val}'; only the target host '{host}' or"
                                      " ${__P(target_host)} is allowed.")
        if el.tag == "stringProp" and el.get("name") in ("HTTPSampler.path",):
            m = re.match(r"^\s*https?://([^/:]+)", el.text or "")
            if m and m.group(1).lower() != host.lower():
                raise PermissionError(f"The plan addresses host '{m.group(1)}' in a path.")


def check_k6(script: str, host: str) -> None:
    for m in re.finditer(r"""https?://([A-Za-z0-9.-]+)""", script):
        if m.group(1).lower() != host.lower():
            raise PermissionError(f"The script addresses host '{m.group(1)}'; use __ENV.TARGET_URL for the target.")


def _ws_file(ctx: ToolContext, rel: str, suffix: str) -> Path:
    p = ctx.policy.resolve(rel) if hasattr(ctx.policy, "resolve") else (ctx.policy.workspace / rel).resolve()
    if ctx.policy.workspace not in (p, *p.parents):
        raise PermissionError("The file must be inside the project workspace.")
    if p.suffix.lower() != suffix or not p.is_file():
        raise LoadTestError(f"{rel} is not a {suffix} file in the workspace.")
    return p


def _run(argv: list[str], cwd: Path, env_extra: dict[str, str], timeout: int) -> tuple[int | None, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME",
                                                                 "USERPROFILE", "PATHEXT", "COMSPEC", "JAVA_HOME")}
    env.update(env_extra)
    try:
        p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, shell=False,
                           stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace", check=False)
        return p.returncode, redact((p.stdout or "") + (p.stderr or ""))[-4000:]
    except FileNotFoundError:
        return None, f"not found: {argv[0]}"
    except subprocess.TimeoutExpired:
        return None, f"stopped after {timeout} s"


def _save(ctx: ToolContext, res: dict[str, Any]) -> str:
    out = ctx.policy.workspace / "reports" / "load"
    out.mkdir(parents=True, exist_ok=True)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{res['engine']}.json"
    (out / name).write_text(json.dumps(res, indent=2), encoding="utf-8")
    audit = ctx.services.get("audit")
    if audit:
        audit.record(actor=f"agent:task{ctx.task_id}", actor_type="agent", action="loadtest.run",
                     project_id=ctx.project_id, target=res.get("target"), result="ok" if res["ok"] else "failed",
                     details={k: res.get(k) for k in ("engine", "requests", "p95_ms", "error_rate")})
    return f"reports/load/{name}"


def _fmt(res: dict[str, Any], saved: str) -> str:
    verdict = "PASSED" if res["ok"] else "FAILED"
    return (f"{verdict} ({res['engine']} on {res['target']}): {res['requests']} requests in {res['seconds']} s,"
            f" {res['throughput_rps']} req/s, p50 {res['p50_ms']} ms, p95 {res['p95_ms']} ms (max allowed"
            f" {res['thresholds']['p95_ms_max']}), max {res['max_ms']} ms, errors {res['error_rate']:.1%}"
            f" (max allowed {res['thresholds']['error_rate_max']:.1%})"
            + (f"; sample errors: {res['errors_sample']}" if res["errors_sample"] else "") + f". Saved to {saved}")


# ---------------------------------------------------------------------- tools
def _list(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    ts = targets(ctx.services["connections"], ctx.project_id)
    eng = engines()
    lines = [f"{t['name']}: {t['url']} ({t['environment']})" for t in ts] or ["No non-production target configured."]
    lines.append("Engines: " + ", ".join(f"{k} {'available' if v['available'] else 'not installed'}"
                                         for k, v in eng.items()))
    return ToolResult(True, "\n".join(lines), {"targets": ts, "engines": eng})


def _builtin(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    t = _target(ctx, args["target"])
    req, conc = _bounds(int(args.get("requests", 200)), int(args.get("concurrency", 10)))
    paths = [str(p) for p in args.get("paths") or ["/"]]
    if any(re.match(r"^\s*[a-z]+://", p, re.I) for p in paths):
        raise PermissionError("Paths are relative to the target URL.")
    res = deploy_mod.load_test(t["url"], paths, requests=req, concurrency=conc,
                               p95_ms_max=float(args.get("p95_ms_max", 2000)),
                               error_rate_max=float(args.get("error_rate_max", 0.01)), verify=t["verify_tls"],
                               transport=ctx.services.get("loadtest_transport"))
    res.update(engine="builtin", target=t["name"], url=t["url"])
    res.pop("mean_ms", None)
    saved = _save(ctx, res)
    return ToolResult(True, _fmt(res, saved), {**res, "saved": saved})


def _jmeter(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    exe = tool_path("jmeter")
    if not exe:
        raise LoadTestError("JMeter is not installed on this PC (jmeter not found). Use load_test_run instead.")
    t = _target(ctx, args["target"])
    plan = _ws_file(ctx, args["plan"], ".jmx")
    u = urlparse(t["url"])
    check_jmx(plan, u.hostname or "")
    _bounds(int(args.get("threads", 10)) * int(args.get("loops", 10)), int(args.get("threads", 10)))
    out = ctx.policy.workspace / "reports" / "load"
    out.mkdir(parents=True, exist_ok=True)
    jtl = out / f"{time.strftime('%Y%m%d-%H%M%S')}-jmeter.jtl"
    port = str(u.port or (443 if u.scheme == "https" else 80))
    argv = [exe, "-n", "-t", str(plan), "-l", str(jtl), "-Jjmeter.save.saveservice.output_format=csv",
            f"-Jtarget_host={u.hostname}", f"-Jtarget_port={port}", f"-Jtarget_protocol={u.scheme}",
            f"-Jtarget_path={u.path or '/'}", f"-Jthreads={int(args.get('threads', 10))}",
            f"-Jloops={int(args.get('loops', 10))}"]
    code, log = _run(argv, ctx.policy.workspace, {}, MAX_SECONDS)
    if code != 0 or not jtl.is_file():
        return ToolResult(False, f"JMeter did not complete (exit {code}): {log[-1500:]}", {"exit_code": code})
    lat, errs, secs = parse_jtl(jtl)
    res = summarize(lat, errs, secs, p95_ms_max=float(args.get("p95_ms_max", 2000)),
                    error_rate_max=float(args.get("error_rate_max", 0.01)), engine="jmeter")
    res.update(target=t["name"], url=t["url"], plan=args["plan"], jtl=str(jtl.relative_to(ctx.policy.workspace)))
    saved = _save(ctx, res)
    return ToolResult(True, _fmt(res, saved), {**res, "saved": saved})


def _k6(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    exe = tool_path("k6")
    if not exe:
        raise LoadTestError("k6 is not installed on this PC (k6 not found). Use load_test_run instead.")
    t = _target(ctx, args["target"])
    script = _ws_file(ctx, args["script"], ".js")
    check_k6(script.read_text(encoding="utf-8", errors="replace"), urlparse(t["url"]).hostname or "")
    vus = _bounds(1, int(args.get("vus", 10)))[1]
    duration = int(args.get("duration_seconds", 30))
    if not 1 <= duration <= MAX_SECONDS:
        raise LoadTestError(f"duration_seconds must be between 1 and {MAX_SECONDS}")
    out = ctx.policy.workspace / "reports" / "load"
    out.mkdir(parents=True, exist_ok=True)
    summary = out / f"{time.strftime('%Y%m%d-%H%M%S')}-k6-summary.json"
    argv = [exe, "run", "--no-usage-report", "--vus", str(vus), "--duration", f"{duration}s",
            "--summary-export", str(summary), str(script)]
    code, log = _run(argv, ctx.policy.workspace, {"TARGET_URL": t["url"], "K6_NO_USAGE_REPORT": "true"},
                     duration + 120)
    if not summary.is_file():
        return ToolResult(False, f"k6 did not complete (exit {code}): {log[-1500:]}", {"exit_code": code})
    m = json.loads(summary.read_text(encoding="utf-8")).get("metrics", {})
    dur, reqs = m.get("http_req_duration", {}), m.get("http_reqs", {})
    failed = m.get("http_req_failed", {})
    n = int(reqs.get("count", 0))
    p95_max = float(args.get("p95_ms_max", 2000))
    rate_max = float(args.get("error_rate_max", 0.01))
    rate = float(failed.get("value", failed.get("rate", 0.0)))
    res = {"engine": "k6", "requests": n, "seconds": duration, "throughput_rps": round(float(reqs.get("rate", 0)), 1),
           "p50_ms": round(float(dur.get("med", 0)), 1), "p95_ms": round(float(dur.get("p(95)", 0)), 1),
           "max_ms": round(float(dur.get("max", 0)), 1), "error_rate": round(rate, 4), "errors_sample": [],
           "thresholds": {"p95_ms_max": p95_max, "error_rate_max": rate_max}, "exit_code": code,
           "target": t["name"], "url": t["url"], "script": args["script"]}
    res["ok"] = n > 0 and res["p95_ms"] <= p95_max and rate <= rate_max
    saved = _save(ctx, res)
    return ToolResult(True, _fmt(res, saved), {**res, "saved": saved})


def register(reg: ToolRegistry) -> None:
    s, i, n = {"type": "string"}, {"type": "integer"}, {"type": "number"}
    thr = {"p95_ms_max": n, "error_rate_max": n}
    reg.register(Tool("load_test_targets", "List the non-production targets this project may load test, and which"
                      " engines (builtin, JMeter, k6) are installed.", _obj({}, []), "read", _list))
    reg.register(Tool("load_test_run", "Run a real HTTP load test (GET) against a non-production target with the"
                      f" built-in engine. Max {MAX_REQUESTS} requests and {MAX_CONCURRENCY} concurrent users.",
                      _obj({"target": s, "paths": {"type": "array", "items": s}, "requests": i, "concurrency": i, **thr},
                           ["target"]), "execute", _builtin))
    reg.register(Tool("jmeter_run", "Run a JMeter .jmx plan from the workspace in non-GUI mode against a"
                      " non-production target. The plan must use ${__P(target_host)}, ${__P(target_port)} and"
                      " ${__P(target_protocol)}; threads and loops are passed as ${__P(threads)} and ${__P(loops)}.",
                      _obj({"target": s, "plan": s, "threads": i, "loops": i, **thr}, ["target", "plan"]),
                      "execute", _jmeter))
    reg.register(Tool("k6_run", "Run a k6 script from the workspace against a non-production target; the script"
                      " must use __ENV.TARGET_URL.", _obj({"target": s, "script": s, "vus": i, "duration_seconds": i,
                                                           **thr}, ["target", "script"]), "execute", _k6))
