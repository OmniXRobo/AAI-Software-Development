"""Verifies an application that AAI generated from a blueprint: builds a copy, runs its own tests, starts it with an empty
database, checks it from outside and in a browser, and puts a short load on it.

Every check ends as passed, failed, blocked (something is missing on this computer), not_executed or not_applicable, and
only an executed check can be passed. The answer has the form of ``evidence.run_gate``, so the pipeline, the fix cycle and the
reports use both in the same way."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .. import browsers, proc
from ..generators import FRONT_OWN, conformance, definition, output, serve
from ..generators.stacks import FRONT_BUILD, FRONT_TEST, STACKS
from ..harness import build_packages
from ..integrations.loadtest import parse_jtl, summarize, tool_path
from ..limits import Limits
from . import evidence as ev_mod

Finding = dict[str, Any]
RESULTS = ("passed", "failed", "blocked", "not_executed", "not_applicable")
# Names of settings that the generated application must never get from AAI.
PRIVATE = re.compile(r"^(AAI_|APP_|DB_)|SECRET|TOKEN|PASSWORD|PASSWD|API_?KEY|CREDENTIAL", re.I)


def applies(ws: Path) -> bool:
    return (output.record(ws) or {}).get("stack") in STACKS


def environment() -> dict[str, str]:
    env = {k: v for k, v in ev_mod._env().items() if not PRIVATE.search(k)}
    return env | {"DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1", "COMPOSER_NO_INTERACTION": "1"}


def browser() -> str | None:
    """A Chromium, Edge or Chrome on this computer: the one named for AAI, then Playwright's own, then an installed one."""
    if (named := os.environ.get("AAI_BROWSER")) and Path(named).is_file():
        return named
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            if Path(p.chromium.executable_path).is_file():
                return p.chromium.executable_path
    except Exception:  # noqa: BLE001 - Playwright for Python is optional
        pass
    return next((str(b["path"]) for b in browsers.find_browsers() if b.get("path")), None)


class _Run:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []
        self.findings: list[Finding] = []
        self.packages = False  # the build stopped at a package that is not on this computer

    def add(self, area: str, check: str, result: str, detail: str = "", *, severity: str = "blocker") -> bool:
        assert result in RESULTS
        self.rows.append({"area": area, "check": check, "result": result, "detail": detail[-1500:]})
        if result in ("failed", "blocked"):
            self.findings.append(ev_mod._finding(area, check, f"{check}: {'cannot be checked. ' if result == 'blocked' else ''}{detail[-900:]}", severity=severity))
        return result == "passed"


def _cause(text: str, limit: int = 1300) -> str:
    """The lines of a long output that say what went wrong; without any, its end."""
    lines = list(dict.fromkeys(ln.strip() for ln in text.splitlines() if re.search(r"\berror\b|\bFAIL|Exception\b|\bexpected\b|Assert|Caused by", ln, re.I) and not re.match(r"\s*(at |- @)", ln)))
    return "\n".join(lines)[:limit] or text[-limit:]


def _command(run: _Run, area: str, check: str, words: list[str], work: Path, timeout: int = 1800) -> str | None:
    """The output, or None when the command failed."""
    try:
        env, argv = ev_mod._portable(environment(), words)
        done = proc.run(argv, cwd=work, env=env, timeout=timeout, limits=Limits.of({}))
    except subprocess.TimeoutExpired:
        run.add(area, check, "failed", f"{' '.join(words)} did not end in {timeout} s")
        return None
    except OSError as e:
        run.add(area, check, "blocked", f"{words[0]} could not run: {e}")
        return None
    text = re.sub(r"\x1b\[[0-9;]*m", "", done.stdout + done.stderr)
    if done.returncode and build_packages.said_missing(text):
        run.packages = True
        run.add(area, check, "blocked", f"A package is not on this computer, and AAI builds without internet.\n{_cause(text)}")
        return None
    run.add(area, check, "failed" if done.returncode else "passed", f"{' '.join(words)}\n{_cause(text)}" if done.returncode else "")
    return None if done.returncode else text


def _missing(stack: str) -> list[str]:
    out = []
    for tool, version in STACKS[stack].tools.items():
        env, argv = ev_mod._portable(environment(), [tool, "--version"])
        if not shutil.which(argv[0], path=env.get("PATH")) and not Path(argv[0]).is_file():
            out.append(f"{tool} {version} or newer")
    return out


def _browser_tests(run: _Run, work: Path, base: str, chromium: str, keep: Path) -> None:
    env = environment() | {"APP_URL": base, "APP_ADMIN_PASSWORD": conformance.ADMIN[1], "CHROMIUM": chromium, "CI": "1"}
    env, argv = ev_mod._portable(env, ["npm", "exec", "--", "playwright", "test"])
    try:
        done = proc.run(argv, cwd=work / "frontend", env=env, timeout=1800, limits=Limits.of({}))
    except (OSError, subprocess.TimeoutExpired) as e:
        run.add("Browser", "Playwright tests", "failed", str(e))
        return
    try:
        report = json.loads((work / "frontend/test-results/report.json").read_text(encoding="utf-8"))
        tests = [(s["title"], s["ok"], s) for suite in report["suites"] for s in suite["specs"]]
    except (OSError, ValueError, KeyError):
        tests = []
    if not tests:
        run.add("Browser", "Playwright tests", "failed", (done.stdout + done.stderr)[-1500:])
    for title, ok, spec in tests:
        errors = [e.get("message", "") for t in spec["tests"] for r in t["results"] for e in r.get("errors", [])]
        left_out = {t.get("status") for t in spec["tests"]} == {"skipped"}  # never counted as passed
        why = "; ".join(str(a.get("description") or "") for t in spec["tests"] for a in t.get("annotations", [])) if left_out else ""
        if left_out:
            run.add("Browser", title, "not_applicable", why)
            continue
        run.add("Browser", title, "passed" if ok else "failed", "" if ok else re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(errors)))
    shutil.copytree(work / "frontend/test-results", keep, dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.zip"))


def _load(run: _Run, work: Path, port: int, keep: Path) -> dict[str, Any] | None:
    exe = tool_path("jmeter")
    if not exe:
        run.add("Load", "JMeter: ten people for 20 seconds", "not_executed", "Apache JMeter is not installed on this computer.")
        return None
    jtl = keep / "load.jtl"
    jtl.unlink(missing_ok=True)
    try:
        done = proc.run([exe, "-n", "-t", str(work / "tests/load/load.jmx"), "-l", str(jtl), "-j", str(keep / "jmeter.log"), "-Jjmeter.save.saveservice.output_format=csv",
                         f"-Jtarget_port={port}", "-Jusername=everything", f"-Jpassword={conformance.PASSWORD}", "-Jseconds=20"], cwd=work, env=environment(), timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        run.add("Load", "JMeter: ten people for 20 seconds", "failed", str(e))
        return None
    if done.returncode or not jtl.is_file():
        run.add("Load", "JMeter: ten people for 20 seconds", "failed", (done.stdout + done.stderr)[-1000:])
        return None
    got = summarize(*parse_jtl(jtl), p95_ms_max=2000, error_rate_max=0.01, engine="jmeter")
    run.add("Load", "JMeter: ten people for 20 seconds", "passed" if got["ok"] else "failed",
            "" if got["ok"] else json.dumps({k: v for k, v in got.items() if not isinstance(v, (list, dict))}))
    return got


def _deployed(run: _Run, base: str, digest: str) -> None:
    """The application on a server, with data of people in it: only what changes nothing."""
    import httpx
    try:
        health = httpx.get(base.rstrip("/") + "/api/health", timeout=30)
        run.add("Server", "The application and its database answer", "passed" if health.status_code == 200 else "failed", f"HTTP {health.status_code} {health.text[:200]}")
        seen = health.json().get("blueprint") if health.status_code == 200 else None
        run.add("Server", "It is the approved version", "passed" if seen and digest.startswith(seen) else "failed", f"The server runs blueprint {seen}, approved is {digest}")
        for path in ("meta", "users", "audit"):
            status = httpx.get(f"{base.rstrip('/')}/api/{path}", timeout=30).status_code
            run.add("Server", f"/api/{path} without sign-in", "passed" if status == 401 else "failed", f"HTTP {status}")
    except (httpx.HTTPError, ValueError) as e:
        run.add("Server", "The application and its database answer", "failed", str(e))


def run_gate(ws: Path, *, previous: dict[str, Any] | None = None, browser_checks: bool = True, base_url: str | None = None) -> dict[str, Any]:
    t0, ws = time.time(), ws.resolve()
    keep = ws / ev_mod.EVIDENCE_DIR / ("test_server" if base_url else "")
    keep.mkdir(parents=True, exist_ok=True)
    record, bp = output.record(ws), output.last_blueprint(ws)
    if not record or not bp:
        raise ValueError("There is no generated application in this folder.")
    stack, app, run = STACKS[record["stack"]], definition.define(bp), _Run()
    ev: dict[str, Any] = {"started": time.strftime("%Y-%m-%dT%H:%M:%S"), "language": {"laravel": "php", "spring": "java", "aspnet": "dotnet"}[stack.id],
                          "generator": {"stack": stack.id, "blueprint": record["blueprint"]}}
    plan = ev_mod._load_json(ws / ev_mod.PLAN, [])
    claims, ev["claims"] = ev_mod.check_claims(ws, plan if isinstance(plan, list) else [])
    run.findings += claims
    waiting = sorted(p.relative_to(ws).as_posix() for p in ws.rglob("*.aai-new") if "node_modules" not in p.parts)
    run.add("Files", "Changes of people and of AAI are in one version", "failed" if waiting else "passed",
            f"These files were changed by hand and AAI has a newer version beside them (.aai-new). Bring both together and delete the .aai-new file: {', '.join(waiting[:20])}" if waiting else "")
    tests_ok, load = False, None
    if base_url:
        _deployed(run, base_url, str(record["blueprint"]))
    elif lacking := _missing(stack.id):
        run.add("Tools", f"Programs for {stack.framework}", "blocked", f"Missing on this computer: {', '.join(lacking)}. Install them from an offline package (page Offline packages).")
        for area in ("Build", "Own tests", "From outside", "Browser", "Load"):
            run.add(area, "All checks", "not_executed", "The programs are missing.")
    else:
        with tempfile.TemporaryDirectory(prefix="aai-generated-", ignore_cleanup_errors=True) as td:
            work = Path(td) / "app"
            shutil.copytree(ws, work, ignore=shutil.ignore_patterns(".git", ".aai", "node_modules", "vendor", "target", "bin", "obj", "out", "*.sqlite", "*.sqlite-*", "storage" if stack.id != "laravel" else ".none"))
            built = all(_command(run, "Build", name, words, work) is not None for name, words in (
                *(("Packages of the server part", w) for w in stack.install), ("Packages of the user interface", FRONT_BUILD[0]),
                ("User interface: types and build", FRONT_BUILD[1]), *(("Server part", w) for w in stack.build)))
            if built:
                front = _command(run, "Own tests", "User interface (Vitest)", FRONT_TEST[0], work) is not None
                back = all([_command(run, "Own tests", f"Server part ({stack.unit_test}): sign-in, tables, every rule case, every workflow step", w, work) is not None for w in stack.test])
                tests_ok = front and back
                chromium = browser() if browser_checks else None

                def fresh(name: str) -> Any:
                    db = Path(td) / f"{name}.sqlite"
                    db.touch()
                    return serve.running(work, stack.id, {"DB_CONNECTION": "sqlite", "DB_DATABASE": str(db)}, keep / f"server-{name}.log", environment=environment(), resolve=ev_mod._portable)
                try:
                    with fresh("checks") as server:
                        run.add("From outside", "The application starts with an empty database", "passed")
                        for row in conformance.run(server.base, "", app, server.set_back):
                            run.add("From outside", row["check"], row["result"], row["detail"])
                        load = _load(run, work, server.port, keep)
                    if chromium:
                        with fresh("browser") as server:
                            _browser_tests(run, work, server.base, chromium, keep / "browser")
                    else:
                        run.add("Browser", "Playwright tests", "not_executed" if browser_checks else "not_applicable",
                                "No Chromium, Edge or Chrome was found on this computer." if browser_checks else "Browser checks are switched off.")
                except Exception as e:  # noqa: BLE001 - whatever stops the application is the finding
                    run.add("From outside", "The application starts with an empty database", "failed", _cause(str(e)))
            else:
                for area in ("Own tests", "From outside", "Browser", "Load"):
                    run.add(area, "All checks", "not_executed", "The application could not be built.")
        run.add("From outside", "The same checks with PostgreSQL", "not_executed", "This run uses SQLite. AAI's own tests check every generator with PostgreSQL too.")

    stories = ev_mod._load_json(ws / ev_mod.STORIES, [])
    cases = ev_mod._load_json(ws / ev_mod.TEST_CASES, [])
    files = {p.relative_to(ws).as_posix(): {"passed": int(tests_ok), "failed": int(not tests_ok), "skipped": 0} for p in ev_mod._test_files(ws)}
    if base_url:
        # The stories were traced where the code was built and tested. It counts here when the server runs the same blueprint.
        local = ev_mod._load_json(ws / ev_mod.EVIDENCE_JSON, {})
        same = (local.get("generator") or {}).get("blueprint") == record["blueprint"]
        ev["traceability"], trace = local.get("traceability", []) if same else [], []
        if not same:
            run.add("Server", "This version was built and tested before", "not_executed", "Run the platform verification of this version first.")
            trace.append(ev_mod._finding("Server", "untested", "This version of the application was not verified before it was deployed."))
    else:
        trace, ev["traceability"] = ev_mod.traceability(ws, stories if isinstance(stories, list) else [], cases if isinstance(cases, list) else [], plan if isinstance(plan, list) else [],
                                                        ev["claims"], {"ran": any(r["area"] == "Own tests" and r["result"] != "not_executed" for r in run.rows), "files": files}, [])
    run.findings += trace
    done = [r["status"] for r in ev["traceability"]]
    ev["coverage"] = {"stories": len(done), "implemented": done.count("implemented"), "partial": done.count("partial"), "not_implemented": done.count("not implemented"),
                      "percent": round(100 * done.count("implemented") / len(done), 1) if done else 0.0}
    ev |= {"missing_packages": run.packages, "results": run.rows, "summary": {k: sum(r["result"] == k for r in run.rows) for k in RESULTS}, "load": load, "base_url": base_url,
           "tests": {"ran": not base_url, "files": files}, "logins": [], "access": [], "own_files": [*FRONT_OWN]}
    now, before = {f["key"] for f in run.findings}, {f["key"] for f in (previous or {}).get("findings", [])}
    ev["comparison"] = {"resolved": sorted(before - now), "remaining": sorted(before & now), "new": sorted(now - before) if previous else []}
    ev["findings"] = run.findings
    ev["verdict"] = "FAIL" if any(f["severity"] == "blocker" for f in run.findings) else "PASS"
    ev["seconds"] = round(time.time() - t0, 1)
    (keep / Path(ev_mod.EVIDENCE_JSON).name).write_text(json.dumps(ev, indent=2, ensure_ascii=False), encoding="utf-8")
    (keep / Path(ev_mod.REPORT_MD).name).write_text(ev_mod.report_markdown(ev), encoding="utf-8")
    return ev
