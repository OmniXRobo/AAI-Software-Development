"""Windows 11 and offline acceptance test utility (spec 43).

Run on the target PC after installation (``ACCEPTANCE_TEST_AAI.cmd`` or ``aai acceptance``). Every check is
executed for real on that PC; nothing is assumed. A check reports one of:

* ``passed``        the utility executed it and the result met the criterion;
* ``failed``        executed, criterion not met (the detail says why);
* ``not_available`` a prerequisite is missing (for example no speech model installed), so it could not run;
* ``confirmed``     a manual step the tester performed and confirmed (for example "I heard a female Arabic voice");
* ``rejected``      a manual step the tester performed and reported as not working;
* ``skipped``       not run (excluded with --only/--skip, or no tester answer in --no-manual mode).

The report (JSON and Markdown) goes to ``<AAI_HOME>/acceptance/``. Send both files back to the development team.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

STATUSES = ("passed", "failed", "not_available", "confirmed", "rejected", "skipped")


class Ctx:
    def __init__(self, home: Path, *, manual: bool, ask: Callable[[str], str] = input,
                 say: Callable[[str], None] = print) -> None:
        self.home, self.manual, self._ask, self.say = home, manual, ask, say
        self.out = home / "acceptance"
        self.out.mkdir(parents=True, exist_ok=True)
        self._factory: Any = None
        self.state: dict[str, Any] = {}

    @property
    def factory(self) -> Any:
        if self._factory is None:
            from .app import Factory
            self._factory = Factory.from_home(self.home)
        return self._factory

    def confirm(self, question: str) -> str:
        """Ask the tester; returns confirmed, rejected or skipped."""
        if not self.manual:
            return "skipped"
        while True:
            a = self._ask(f"\n>>> {question}\n    Answer y (yes), n (no) or s (skip): ").strip().lower()
            if a in ("y", "yes"):
                return "confirmed"
            if a in ("n", "no"):
                return "rejected"
            if a in ("s", "skip", ""):
                return "skipped"


def _r(status: str, detail: str, /, **evidence: Any) -> dict[str, Any]:
    assert status in STATUSES
    return {"status": status, "detail": detail, "evidence": evidence}


def _aai(ctx: Ctx, *args: str, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "aai", "--home", str(ctx.home), *args], capture_output=True,
                          text=True, timeout=timeout)


def _url(ctx: Ctx) -> str:
    s = ctx.factory.settings
    return f"http://{s.get('server.host', '127.0.0.1')}:{s.get('server.port', 8765)}"


def _health(url: str) -> dict[str, Any] | None:
    import httpx
    try:
        r = httpx.get(url + "/api/health", timeout=3)
        return r.json() if r.status_code == 200 else None
    except Exception:
        return None


# ---------------------------------------------------------------------------------------------- checks
def check_windows(ctx: Ctx) -> dict[str, Any]:
    if sys.platform != "win32":
        return _r("not_available", f"Not Windows ({platform.platform()})")
    ver = platform.version()  # e.g. 10.0.22631
    build = int(ver.split(".")[-1]) if ver.split(".")[-1].isdigit() else 0
    ev = {"version": ver, "edition": platform.win32_edition(), "build": build}
    return _r("passed" if build >= 22000 else "failed",
              "Windows 11 (build 22000 or later)" if build >= 22000 else "This is not Windows 11", **ev)


def check_normal_user(ctx: Ctx) -> dict[str, Any]:
    if sys.platform != "win32":
        return _r("not_available", "Windows only")
    import ctypes
    admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    inside_profile = str(Path(sys.prefix).resolve()).lower().startswith(str(Path.home().resolve()).lower())
    ok = not admin and inside_profile
    return _r("passed" if ok else "failed",
              "Running without administrator rights from the user profile" if ok else
              ("Run the acceptance test from a normal (non-elevated) window" if admin else
               "AAI is not installed under the user profile"), elevated=admin, runtime=sys.prefix)


def check_offline(ctx: Ctx) -> dict[str, Any]:
    """The offline test needs the internet disabled: this check passes only if outside hosts are unreachable."""
    reached = []
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53), ("pypi.org", 443), ("huggingface.co", 443)):
        try:
            with socket.create_connection((host, port), timeout=3):
                reached.append(f"{host}:{port}")
        except OSError:
            pass
    return _r("failed" if reached else "passed",
              f"Internet reachable ({', '.join(reached)}): disable it and run again" if reached else
              "No internet host reachable; the run below is offline", reached=reached)


def check_install_integrity(ctx: Ctx) -> dict[str, Any]:
    root = Path(sys.prefix).resolve()
    for cand in (root, *root.parents):
        man = cand / "MANIFEST.json"
        if man.exists():
            break
    else:
        return _r("not_available", "No MANIFEST.json found above the runtime (not an installed package)")
    import hashlib
    files = json.loads(man.read_text(encoding="utf-8"))["files"]
    bad = [n for n, sha in files.items() if n != "MANIFEST.json" and (cand / n).exists()
           and hashlib.sha256((cand / n).read_bytes()).hexdigest() != sha]
    missing = [n for n in files if not (cand / n).exists() and not n.startswith("runtime/")]
    return _r("passed" if not bad and not missing else "failed",
              f"{len(files)} files checked" if not bad and not missing else "Package files changed or missing",
              changed=bad[:20], missing=missing[:20], folder=str(cand))


def check_shortcut(ctx: Ctx) -> dict[str, Any]:
    if sys.platform != "win32":
        return _r("not_available", "Windows only")
    desk = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
    cands = [desk / "AAI Software Development.lnk", Path(os.environ.get("OneDrive", "")) / "Desktop" / "AAI Software Development.lnk"]
    found = [str(p) for p in cands if p.exists()]
    if not found:
        return _r("failed", "Desktop shortcut 'AAI Software Development' not found", looked_in=[str(c) for c in cands])
    ans = ctx.confirm("Double-click the 'AAI Software Development' desktop shortcut. Does AAI open in the browser?")
    return _r("passed" if ans == "skipped" else ans, "Shortcut present" + ("" if ans == "skipped" else
                                                                           f"; tester: {ans}"), shortcut=found[0])


def check_service(ctx: Ctx) -> dict[str, Any]:
    url = _url(ctx)
    was_running = _health(url) is not None
    if was_running:
        st = _aai(ctx, "stop")
        time.sleep(2)
        if _health(url) is not None:
            return _r("failed", "Could not stop the running service", output=st.stdout[-500:])
    t0 = time.monotonic()
    st = _aai(ctx, "launch", "--no-browser", timeout=180)
    up = None
    for _ in range(90):
        up = _health(url)
        if up:
            break
        time.sleep(1)
    started = time.monotonic() - t0
    if not up:
        return _r("failed", "The service did not start", output=(st.stdout + st.stderr)[-1500:])
    stop = _aai(ctx, "stop")
    down = False
    for _ in range(30):
        if _health(url) is None:
            down = True
            break
        time.sleep(1)
    ev = {"url": url, "start_seconds": round(started, 1), "version": up.get("version"), "stop_output": stop.stdout[-300:]}
    if not down:
        return _r("failed", "The service did not stop", **ev)
    _aai(ctx, "launch", "--no-browser", timeout=180)  # leave it running for the following checks
    for _ in range(90):
        if _health(url):
            break
        time.sleep(1)
    return _r("passed", f"Started in {started:.0f} s and stopped cleanly", **ev)


def _browser(ctx: Ctx, bid: str, label: str) -> dict[str, Any]:
    from .browsers import find_browsers
    b = next((x for x in find_browsers() if x["id"] == bid), None)
    if not b:
        return _r("not_available", f"{label} not found on this PC")
    url = _url(ctx)
    if _health(url) is None:
        return _r("failed", "AAI is not running (the service check must pass first)", browser=b)
    try:
        subprocess.Popen([b["path"], url])
    except OSError as e:
        return _r("failed", f"Could not open {label}: {e}", browser=b)
    ans = ctx.confirm(f"{label} opened {url}. Sign in, switch to Arabic and to the dark theme, open the Dashboard "
                      "and the Projects page. Did everything display correctly?")
    return _r(ans if ans != "skipped" else "skipped", f"{label} {b.get('version') or ''} opened AAI", browser=b)


def check_edge(ctx: Ctx) -> dict[str, Any]:
    return _browser(ctx, "edge", "Microsoft Edge")


def check_chrome(ctx: Ctx) -> dict[str, Any]:
    return _browser(ctx, "chrome", "Google Chrome")


def check_model_endpoint(ctx: Ctx) -> dict[str, Any]:
    gw = ctx.factory.gateway
    health = gw.health()
    ok = [h for h in health if h.get("ok") and not h.get("missing_models")]
    if not health:
        return _r("not_available", "No model endpoint configured (LLM Manager)")
    return _r("passed" if ok else "failed",
              "Local model server answering with the registered models" if ok else
              "No endpoint answers with all its registered models: start the model in LLM Manager", endpoints=health)


def check_inference(ctx: Ctx) -> dict[str, Any]:
    from .llm.types import ChatMessage, ChatRequest, LLMError
    gw = ctx.factory.gateway
    hosts = {h["endpoint"]: h["base_url"] for h in gw.health()}
    results = []
    for lang, prompt, expect in (("en", "Reply with exactly one word: READY", "ready"),
                                 ("ar", "أجب بكلمة واحدة فقط: جاهز", "جاهز")):
        t0 = time.monotonic()
        try:
            resp = gw.chat("default", ChatRequest(messages=[ChatMessage(role="user", content=prompt)], max_tokens=64))
        except LLMError as e:
            return _r("failed", f"Inference failed: {e}", results=results)
        secs = time.monotonic() - t0
        results.append({"language": lang, "model": resp.model_id, "endpoint": hosts.get(resp.endpoint_id),
                        "seconds": round(secs, 1), "completion_tokens": resp.completion_tokens,
                        "reply": resp.content[:200], "expected_word_found": expect in resp.content.lower()})
    good = all(r["reply"].strip() for r in results)
    return _r("passed" if good else "failed",
              "Real replies from the local model in English and Arabic" if good else "Empty reply", results=results)


def _project(ctx: Ctx) -> int:
    if "pid" not in ctx.state:
        f = ctx.factory
        ctx.state["pid"] = f.orchestrator.create_project(
            name=f"Acceptance {datetime.now().strftime('%Y-%m-%d %H%M%S')}",
            description="Created by the acceptance test utility", created_by="acceptance")
    return ctx.state["pid"]


def check_agent_execution(ctx: Ctx) -> dict[str, Any]:
    f = ctx.factory
    pid = _project(ctx)
    tid = f.orchestrator.create_task(
        project_id=pid, title="Acceptance: write a short README", agent_id="documentation",
        instructions="Create the file README.md in the workspace with a title line '# Acceptance' and one sentence "
                     "describing that this project checks the AAI installation. Then finish.",
        created_by="acceptance", requires_approval=False, max_attempts=1)
    t0 = time.monotonic()
    f.orchestrator.run_until_idle(max_tasks=5)
    task = f.orchestrator.task(tid)
    readme = f.orchestrator.workspace(pid) / "README.md"
    ev = {"task": tid, "status": task["status"], "seconds": round(time.monotonic() - t0, 1),
          "tool_events": len([e for e in f.orchestrator.events(tid) if e["kind"] == "action"]),
          "file_written": readme.exists()}
    ctx.state["agent_task"] = tid
    ok = task["status"] == "succeeded" and readme.exists()
    return _r("passed" if ok else "failed", "The documentation agent wrote README.md with the local model" if ok
              else f"Task ended {task['status']}", **ev)


def check_agent_communication(ctx: Ctx) -> dict[str, Any]:
    f = ctx.factory
    if "agent_task" not in ctx.state:
        return _r("not_available", "Needs a successful agent execution first")
    pid = _project(ctx)
    first = ctx.state["agent_task"]
    tid = f.orchestrator.create_task(
        project_id=pid, title="Acceptance: review the README", agent_id="code_review",
        instructions="Read README.md written by the previous task and report in one sentence whether it says what "
                     "the project checks.", depends_on=[first], created_by="acceptance", requires_approval=False,
        max_attempts=1)
    f.orchestrator.run_until_idle(max_tasks=5)
    task = f.orchestrator.task(tid)
    read = any("README" in json.dumps(e.get("data", "")) for e in f.orchestrator.events(tid))
    ok = task["status"] == "succeeded" and read
    return _r("passed" if ok else "failed", "A second agent read the first agent's output (dependency hand-over)"
              if ok else f"Task ended {task['status']}, README read: {read}", task=tid, status=task["status"])


def check_standup(ctx: Ctx) -> dict[str, Any]:
    f = ctx.factory
    if "agent_task" not in ctx.state:
        return _r("not_available", "Needs agent execution history first")
    pid = _project(ctx)
    try:
        mid = f.meetings.prepare(pid, organizer="acceptance", language="bilingual")
        f.meetings.start(mid, actor="acceptance")
        for _ in range(60):
            m = f.meetings.get(mid)
            if m["status"] != "live":
                break
            f.meetings.advance(mid, actor="acceptance")
        m = f.meetings.end(mid, actor="acceptance") if f.meetings.get(mid)["status"] in (
            "live", "paused") else f.meetings.get(mid)
    except Exception as e:  # report the actual error
        return _r("failed", f"Stand-up meeting failed: {e}")
    return _r("passed" if m.get("status") in ("ended", "reported") else "failed",
              f"Bilingual stand-up from recorded history ended with status {m.get('status')}", meeting=mid)


def _voices(ctx: Ctx) -> dict[str, Any]:
    return ctx.factory.speech.status()


def check_tts(ctx: Ctx) -> dict[str, Any]:
    from .voice.speech import SpeechError
    st = _voices(ctx)
    if not st["available"]:
        return _r("not_available", f"Spoken replies not available: {st['reason']}")
    made, missing = [], []
    for lang, text in (("en", "Good morning. The build passed and two tasks are waiting for approval."),
                       ("ar", "صباح الخير. نجح البناء وهناك مهمتان بانتظار الموافقة.")):
        for gender in ("male", "female"):
            v = next((x for x in st["voices"] if x["lang"] == lang and x["gender"] == gender), None)
            if not v:
                missing.append(f"{lang}/{gender}")
                continue
            try:
                wav, voice = ctx.factory.speech.synthesize(text, language=lang, voice_id=v["id"])
            except SpeechError as e:
                return _r("failed", f"Synthesis failed for {lang}/{gender}: {e}")
            p = ctx.out / f"tts_{lang}_{gender}.wav"
            p.write_bytes(wav)
            made.append({"language": lang, "gender": gender, "voice": voice["id"], "file": str(p), "bytes": len(wav)})
    if not made:
        return _r("not_available", "No English or Arabic voices installed")
    ctx.state["tts"] = made
    for m in made:
        if sys.platform == "win32" and ctx.manual:
            try:
                import winsound
                winsound.PlaySound(m["file"], winsound.SND_FILENAME)
            except Exception:
                pass
    ans = ctx.confirm("You heard " + ", ".join(f"{m['language']} {m['gender']}" for m in made) +
                      " (files in the acceptance folder). Did each sound like the right language and voice, clearly?")
    status = "failed" if missing else ("passed" if ans == "skipped" else ans)
    return _r(status, f"{len(made)} voices synthesised" + (f"; missing {missing}" if missing else "") +
              ("" if ans == "skipped" else f"; tester: {ans}"), files=made, missing=missing)


def check_stt(ctx: Ctx) -> dict[str, Any]:
    from .voice.transcriber import VoiceError
    st = ctx.factory.voice.status()
    if not st["available"]:
        return _r("not_available", f"Speech recognition not available: {st['reason']}")
    rounds = []
    for m in ctx.state.get("tts", []):
        if m["gender"] != "male" and any(r["language"] == m["language"] for r in rounds):
            continue
        try:
            res = ctx.factory.voice.transcribe(Path(m["file"]).read_bytes(), m["language"])
        except VoiceError as e:
            return _r("failed", f"Transcription failed: {e}")
        rounds.append({"language": m["language"], "source": Path(m["file"]).name, "text": res["text"],
                       "detected": res["language"], "seconds": res["seconds"]})
    ans = ctx.confirm("In AAI, open AI Stand-Up Meetings or the Command Center, press the microphone and say in "
                      "English 'show the blockers', then in Arabic 'اعرض العوائق'. Was each transcribed correctly?")
    got = {r["language"] for r in rounds if r["text"].strip()}
    status = ans if ans != "skipped" else ("passed" if got >= {"en", "ar"} else "failed" if rounds else "skipped")
    return _r(status, ("Synthetic round trip transcribed: " + ", ".join(sorted(got)) if rounds else
                       "No synthesised audio to transcribe") + ("" if ans == "skipped" else f"; live microphone: {ans}"),
              round_trip=rounds, model=st.get("model"))


def check_background(ctx: Ctx) -> dict[str, Any]:
    ans = ctx.confirm("Start any agent task in AAI, close every browser window, wait until it should have finished, "
                      "then open AAI again. Did the task complete while the browser was closed?")
    return _r(ans, "Tester-performed background execution check" if ans != "skipped" else "Not performed")


def check_restart_recovery(ctx: Ctx) -> dict[str, Any]:
    f = ctx.factory
    url = _url(ctx)
    if _health(url) is None:
        return _r("failed", "AAI is not running (the service check must pass first)")
    pid = _project(ctx)
    tid = f.orchestrator.create_task(project_id=pid, title="Acceptance: survive a restart", agent_id="documentation",
                                     instructions="Create NOTES.md with one line 'restart check'.",
                                     created_by="acceptance", requires_approval=False, max_attempts=2)
    for _ in range(120):
        if f.orchestrator.task(tid)["status"] != "queued":
            break
        time.sleep(1)
    before = f.orchestrator.task(tid)["status"]
    _aai(ctx, "stop")
    time.sleep(2)
    _aai(ctx, "launch", "--no-browser", timeout=180)
    for _ in range(90):
        if _health(url):
            break
        time.sleep(1)
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline and f.orchestrator.task(tid)["status"] in ("queued", "running"):
        time.sleep(5)
    after = f.orchestrator.task(tid)
    recovered = any(e["kind"] == "recovered" for e in f.orchestrator.events(tid))
    ok = after["status"] == "succeeded"
    return _r("passed" if ok else "failed", f"Task was {before} at the stop, then {after['status']} after restart"
              + (" (resumed by recovery)" if recovered else ""), task=tid, recovered=recovered)


def check_backup_restore(ctx: Ctx) -> dict[str, Any]:
    import sqlite3

    from .backup import create_backup, restore_backup, verify_backup
    f = ctx.factory
    path = create_backup(f)
    v = verify_backup(path)
    if not v["ok"]:
        return _r("failed", "Backup failed its own verification", **v)
    if getattr(f.db, "dialect", "sqlite") == "postgresql":
        return _pg_backup_check(f, path, v)
    with tempfile.TemporaryDirectory() as tmp:
        restore_backup(path, Path(tmp))
        db = next(Path(tmp).rglob("*.db"), None)
        if db is None:
            return _r("failed", "Restored copy has no database")
        con = sqlite3.connect(db)
        n = con.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        con.close()
    live = f.db.one("SELECT COUNT(*) AS n FROM projects")["n"]
    ok = integrity == "ok" and n == live
    return _r("passed" if ok else "failed", f"Backup verified and restored to a scratch folder ({n} projects)",
              backup=str(path), files=v["files"], integrity=integrity, projects_restored=n, projects_live=live)


def _pg_backup_check(f: Any, path: Path, v: dict[str, Any]) -> dict[str, Any]:
    """Server mode: read the pg_dump archive back with pg_restore and count the projects rows it holds."""
    import re
    import shutil
    import subprocess
    import zipfile

    exe = shutil.which("pg_restore")
    if not exe:
        return _r("not_available", "pg_restore is not installed on this server, so the dump cannot be read back")
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(path) as z:
            z.extract("data/aai.pgdump", tmp)
        res = subprocess.run([exe, "-f", "-", str(Path(tmp) / "data/aai.pgdump")], capture_output=True, text=True,
                             timeout=600)
    if res.returncode != 0:
        return _r("failed", "pg_restore could not read the backup", error=res.stderr[:500])
    m = re.search(r"^COPY \S*projects \(.*?\n(.*?)^\\\.$", res.stdout, re.M | re.S)
    n = len([ln for ln in (m.group(1) if m else "").splitlines() if ln.strip()])
    live = f.db.one("SELECT COUNT(*) AS n FROM projects")["n"]
    ok = m is not None and n == live
    return _r("passed" if ok else "failed", f"PostgreSQL backup verified and read back with pg_restore ({n} projects)",
              backup=str(path), files=v["files"], projects_restored=n, projects_live=live)


CHECKS: list[tuple[str, str, Callable[[Ctx], dict[str, Any]]]] = [
    ("windows11", "Windows 11", check_windows),
    ("normal_user", "Installed and running with normal user permissions", check_normal_user),
    ("offline", "External internet disabled", check_offline),
    ("integrity", "Installed files match the package manifest", check_install_integrity),
    ("shortcut", "Desktop shortcut", check_shortcut),
    ("service", "Service startup and shutdown", check_service),
    ("edge", "Microsoft Edge", check_edge),
    ("chrome", "Google Chrome", check_chrome),
    ("model_startup", "Local model server and models", check_model_endpoint),
    ("inference", "Real model inference (English and Arabic)", check_inference),
    ("agent_execution", "Agent execution", check_agent_execution),
    ("agent_communication", "Agent-to-agent hand-over", check_agent_communication),
    ("standup", "AI stand-up meeting from recorded history", check_standup),
    ("tts", "Spoken replies: English and Arabic, male and female voices", check_tts),
    ("stt", "Speech recognition: English and Arabic", check_stt),
    ("background", "Background execution with the browser closed", check_background),
    ("restart_recovery", "Restart recovery of a running task", check_restart_recovery),
    ("backup_restore", "Backup and restore", check_backup_restore),
]


def environment() -> dict[str, Any]:
    from . import __version__
    gpu = ""
    if shutil.which("nvidia-smi"):
        try:
            gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                                 capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return {"aai_version": __version__, "python": sys.version.split()[0], "platform": platform.platform(),
            "machine": platform.machine(), "processor": platform.processor(), "cpus": os.cpu_count(), "gpu": gpu}


def run(home: Path, *, only: list[str] | None = None, skip: list[str] | None = None, manual: bool = True,
        ask: Callable[[str], str] = input, say: Callable[[str], None] = print, factory: Any = None) -> dict[str, Any]:
    ctx = Ctx(home, manual=manual, ask=ask, say=say)
    ctx._factory = factory
    started = datetime.now(timezone.utc)
    results = []
    for cid, title, fn in CHECKS:
        if (only and cid not in only) or (skip and cid in skip):
            res = _r("skipped", "Excluded from this run")
        else:
            say(f"[{len(results) + 1:2}/{len(CHECKS)}] {title} ...")
            t0 = time.monotonic()
            try:
                res = fn(ctx)
            except Exception as e:  # an unexpected error is a failure, reported as such
                res = _r("failed", f"{type(e).__name__}: {e}")
            res["seconds"] = round(time.monotonic() - t0, 1)
            say(f"        {res['status'].upper():13} {res['detail']}")
        results.append({"id": cid, "title": title} | res)
    counts = {s: sum(1 for r in results if r["status"] == s) for s in STATUSES}
    report = {"utility": "AAI acceptance test", "started": started.isoformat(),
              "finished": datetime.now(timezone.utc).isoformat(), "environment": environment(),
              "manual_steps": manual, "counts": counts, "results": results}
    stamp = started.strftime("%Y%m%d-%H%M%S")
    jp = ctx.out / f"acceptance-{stamp}.json"
    jp.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    (ctx.out / f"acceptance-{stamp}.md").write_text(markdown(report), encoding="utf-8")
    report["files"] = [str(jp), str(jp.with_suffix(".md"))]
    return report


def markdown(rep: dict[str, Any]) -> str:
    env = rep["environment"]
    lines = [f"# AAI acceptance test, {rep['started'][:19].replace('T', ' ')} UTC", "",
             f"AAI {env['aai_version']} on {env['platform']}, Python {env['python']}, {env['cpus']} CPUs"
             + (f", GPU {env['gpu']}" if env['gpu'] else ""), "",
             "Counts: " + ", ".join(f"{k} {v}" for k, v in rep["counts"].items() if v), "",
             "| # | Check | Result | Detail |", "|---|---|---|---|"]
    for i, r in enumerate(rep["results"], 1):
        lines.append(f"| {i} | {r['title']} | {r['status']} | {r['detail'].replace('|', '/')} |")
    lines += ["", "Statuses: passed and failed were executed by the utility; confirmed and rejected are the tester's "
              "answers to manual steps; not_available means a prerequisite was missing; skipped was not run.", ""]
    return "\n".join(lines)
