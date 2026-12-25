"""Load, stress, spike and endurance test of a generated application on its test server, with the real Apache JMeter.

The plans are the ``tests/load/*.jmx`` of the application. AAI makes one account for the run with every business role, and switches it
off afterwards. Only a test server on this computer is used, because only there AAI knows the trial password of the administrator."""

from __future__ import annotations

import csv
import json
import secrets
import subprocess  # nosec B404 - only for the exception class
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .. import proc
from ..generators import output
from ..generators.extras import LOADS
from ..integrations.local_deploy import run_config
from ..integrations.loadtest import LoadTestError, check_jmx, parse_jtl, summarize, tool_path
from . import generated

SECONDS = {"load": 60, "stress": 150, "spike": 120, "endurance": 1700}
REPORTS = "reports/load"


def possible(ws: Path, url: str) -> str:
    """Why these tests cannot run here, or an empty text."""
    if output.record(ws) is None:
        return "The project holds no application made by AAI."
    if urlparse(url).hostname not in ("127.0.0.1", "localhost"):
        return "The test server is another computer. Run the plans in tests/load there with an account of your own (docs/DEPLOYMENT.md)."
    if not tool_path("jmeter"):
        return "Apache JMeter is not installed on this computer."
    return ""


def _account(url: str, ws: Path) -> tuple[httpx.Client, dict[str, Any], str]:
    config = run_config(ws)
    admin = next((u for u in config.get("users") or [] if u.get("role") == "administrator"), None)
    if not admin:
        raise LoadTestError("docs/aai/run.json names no trial administrator.")
    http = httpx.Client(base_url=url.rstrip("/") + "/api/", timeout=60, trust_env=False)
    got = http.post("login", json={"username": admin["username"], "password": admin["password"]})
    if got.status_code != 200 or got.json().get("must_change"):
        http.close()
        raise LoadTestError("AAI cannot sign in as the trial administrator: the password on the test server was changed. Run the plans in tests/load with an account of your own.")
    http.cookies.clear()
    http.headers["Authorization"] = f"Bearer {got.json()['token']}"
    roles = list((output.last_blueprint(ws) or {}).get("roles", []))
    name, password = f"load-test-{secrets.token_hex(4)}", secrets.token_urlsafe(18)
    account = {"username": name, "name": "Load test by AAI", "must_change": False, "org": None, "roles": [{"role": r["key"], "until": None} for r in roles]}
    made = http.post("users", json={**account, "password": password})
    if made.status_code != 200:
        http.close()
        raise LoadTestError(f"The account for the test could not be made: HTTP {made.status_code} {made.text[:200]}")
    account["id"] = next(u["id"] for u in made.json() if u["username"] == name)
    return http, account, password


def timeline(path: Path, points: int = 60) -> list[dict[str, Any]]:
    """The run in equal parts of time: people at work, requests in a second, the slow end of the answers, errors."""
    rows = []
    with path.open(newline="", encoding="utf-8", errors="replace") as fh:
        for r in csv.DictReader(fh):
            try:
                rows.append((int(r["timeStamp"]), float(r["elapsed"]), r.get("success", "true").lower() == "true", int(r.get("allThreads") or 0)))
            except (KeyError, ValueError):
                continue
    if not rows:
        return []
    first, last = min(r[0] for r in rows), max(r[0] for r in rows)
    width = max(1000, (last - first + 1) / points)
    parts: dict[int, list[tuple[int, float, bool, int]]] = {}
    for r in rows:
        parts.setdefault(int((r[0] - first) // width), []).append(r)
    out = []
    for i in range(int((last - first) // width) + 1):
        got = parts.get(i, [])
        slow = sorted(x[1] for x in got)
        out.append({"second": round(i * width / 1000, 1), "people": max((x[3] for x in got), default=0), "requests_per_second": round(len(got) / (width / 1000), 1),
                    "p95_ms": slow[min(len(slow) - 1, int(0.95 * len(slow)))] if slow else None, "errors": sum(not x[2] for x in got)})
    return out


def run(ws: Path, url: str, profile: str = "load", *, seconds: int | None = None, p95_ms_max: float = 2000, error_rate_max: float = 0.01) -> dict[str, Any]:
    if profile not in LOADS:
        raise LoadTestError(f"The kinds of test are {', '.join(LOADS)}.")
    if why := possible(ws, url):
        raise LoadTestError(why)
    plan, where = ws / "tests/load" / f"{profile}.jmx", urlparse(url)
    if not plan.is_file():
        raise LoadTestError(f"tests/load/{profile}.jmx is missing. Generate the application again.")
    check_jmx(plan, where.hostname or "")
    folder = ws / REPORTS
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-jmeter-{profile}"
    jtl, limit = folder / f"{name}.jtl", (seconds or SECONDS[profile]) + 240
    http, account, password = _account(url, ws)
    secret = folder / f".{name}.properties"
    try:
        # In a file and not on the command line, where every program on the computer could read the password.
        secret.write_text(f"username={account['username']}\npassword={password}\n", encoding="utf-8")
        words = [str(tool_path("jmeter")), "-n", "-t", str(plan), "-q", str(secret), "-l", str(jtl), "-j", str(folder / f"{name}.log"), "-Jjmeter.save.saveservice.output_format=csv",
                 f"-Jtarget_host={where.hostname}", f"-Jtarget_port={where.port or 80}", f"-Jtarget_protocol={where.scheme}", *([f"-Jseconds={int(seconds)}"] if seconds else [])]
        try:
            done = proc.run(words, cwd=ws, env=generated.environment(), timeout=limit)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise LoadTestError(f"JMeter did not finish: {e}") from None
    finally:
        secret.unlink(missing_ok=True)
        try:
            http.put(f"users/{account['id']}", json={**account, "active": False})
        except httpx.HTTPError:
            pass
        http.close()
    if done.returncode or not jtl.is_file():
        raise LoadTestError(f"JMeter did not complete (exit {done.returncode}): {(done.stdout + done.stderr)[-1000:]}")
    res = summarize(*parse_jtl(jtl), p95_ms_max=p95_ms_max, error_rate_max=error_rate_max, engine="jmeter")
    res |= {"profile": profile, "question": LOADS[profile][0], "url": url, "started": name[:15], "timeline": timeline(jtl), "jtl": f"{REPORTS}/{jtl.name}", "blueprint": (output.record(ws) or {}).get("blueprint")}
    (folder / f"{name}.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    return res


def history(ws: Path, limit: int = 30) -> list[dict[str, Any]]:
    out = []
    for f in sorted((ws / REPORTS).glob("*.json"), reverse=True)[:limit]:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(r, dict) and "requests" in r:
            out.append({**r, "file": f"{REPORTS}/{f.name}"})
    return out
