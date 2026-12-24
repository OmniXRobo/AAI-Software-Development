"""AAI command line: service lifecycle, setup and maintenance.

    aai init                     create AAI_HOME with default configuration
    aai create-admin             create the first administrator (interactive, no default password)
    aai serve                    run the web server and agent workers in the foreground
    aai launch                   start the service if needed, wait for health, open the browser
    aai stop | status            stop the background service / show its state
    aai prereq                   detect prerequisites (JSON)
    aai index <project_id>       index a project's workspace
    aai backup | restore <zip>   backup and restore (restore with the service stopped)
    aai verify-audit             verify the audit hash chain
"""

from __future__ import annotations

import argparse
import getpass
import json
import re
import os
import signal
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import httpx

from . import PRODUCT_NAME, __version__
from .config import default_home, load_settings


def _url(settings) -> str:
    host = settings.get("server.host")
    return f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{settings.get('server.port')}/"


def _pid_file(settings) -> Path:
    return settings.home / "data" / "aai.pid"


def _healthy(url: str) -> bool:
    try:
        r = httpx.get(url + "api/health", timeout=2, trust_env=False)
        return r.status_code == 200 and r.json().get("ok") is True and r.json().get("product") == PRODUCT_NAME
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def _port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name == "posix":  # like uvicorn: a socket in TIME_WAIT after a restart is not "in use"
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def _who_answers(url: str) -> str:
    try:
        r = httpx.get(url, timeout=3, trust_env=False)
    except httpx.HTTPError as e:
        return f"no web page ({type(e).__name__})"
    m = re.search(r"<title>(.*?)</title>", r.text, re.I | re.S)
    text = (m.group(1) if m else r.text).strip().replace("\n", " ")
    return f"HTTP {r.status_code}: {text[:100]}"


def ensure_port(settings) -> int:
    """Keep the configured port when it is free or already serving AAI; otherwise move AAI to the next free port
    and save it, so another program on the default port (seen with a SkyGuard service) cannot block start-up."""
    host, port = settings.get("server.host"), int(settings.get("server.port"))
    if _port_free(host, port) or _healthy(_url(settings)):
        return port
    who = _who_answers(_url(settings))
    for cand in range(port + 1, port + 40):
        if _port_free(host, cand):
            settings.update({"server": {"port": cand}})
            print(f"Port {port} is used by another program ({who}). AAI now uses port {cand}; saved in "
                  f"{settings.config_path}.")
            return cand
    raise SystemExit(f"No free port found between {port} and {port + 39}; set server.port in {settings.config_path}")


def cmd_ensure_port(args) -> int:
    print(ensure_port(load_settings(args.home)))
    return 0


def cmd_init(args) -> int:
    settings = load_settings(args.home)
    settings.save()
    for key in ("workspaces", "backups"):
        settings.path(key).mkdir(parents=True, exist_ok=True)
    settings.path("database").parent.mkdir(parents=True, exist_ok=True)
    from .storage.db import Database
    Database(settings.path("database")).close()
    print(f"Initialised {PRODUCT_NAME} {__version__} at {settings.home}")
    return 0


def cmd_create_admin(args) -> int:
    from .app import Factory
    f = Factory.from_home(args.home)
    username = args.username or input("Administrator user name: ").strip()
    password = os.environ.get("AAI_ADMIN_PASSWORD") if args.password_from_env else None
    if not password:
        password = getpass.getpass("Password (12+ characters, mixed): ")
        if password != getpass.getpass("Repeat password: "):
            print("Passwords do not match.")
            return 1
    try:
        u = f.users.create(username, password, display_name=args.display_name or username, roles=["administrator"],
                           projects=["*"])
    except Exception as e:
        print(f"Error: {e}")
        return 1
    f.audit.record(actor="installer", actor_type="system", action="user.create_admin", target=u.username)
    print(f"Administrator '{u.username}' created.")
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    from .app import Factory
    from .web.server import create_app, idle_monitor

    settings = load_settings(args.home)
    host, port = settings.get("server.host"), int(settings.get("server.port"))
    if not _port_free(host, port):
        print(f"Port {port} on {host} is already in use. Is AAI already running? Change server.port in "
              f"{settings.config_path}.")
        return 2
    f = Factory(settings)
    app = create_app(f, secure_cookie=bool(settings.get("server.tls")))
    _pid_file(settings).parent.mkdir(parents=True, exist_ok=True)
    _pid_file(settings).write_text(str(os.getpid()))
    config = uvicorn.Config(app, host=host, port=port, log_level="info", proxy_headers=False,
                            server_header=False, date_header=False)
    server = uvicorn.Server(config)
    idle_monitor(app, server)
    try:
        server.run()
    finally:
        _pid_file(settings).unlink(missing_ok=True)
    return 0


def _browser_cmd(settings) -> list[str] | None:
    from .browsers import find_browsers

    pref = settings.get("ui.browser", "edge")
    found = sorted(find_browsers(), key=lambda b: 0 if b["id"].startswith(pref) else 1)
    return [found[0]["path"]] if found else None


def _start_failure(code: int, log: Path, start: int) -> str:
    """Explain why the service process ended, with the end of its log."""
    try:
        with open(log, "rb") as f:
            f.seek(start)
            tail = f.read().decode("utf-8", "replace").strip().splitlines()[-15:]
    except OSError:
        tail = []
    code32 = code & 0xFFFFFFFF
    msg = [f"The service stopped during start-up (exit code {code} / 0x{code32:08X})."]
    if code32 == 0xC0000005:
        msg.append("0xC0000005 is a native crash. The usual cause is an old Microsoft Visual C++ runtime: run AAI's "
                   "patch installer (v31 or later), which puts AAI's own C++ runtime 14.51 into runtime\\python "
                   "without administrator rights, then start AAI again.")
    if tail:
        msg.append("Last lines of " + str(log) + ":")
        msg += ["  " + line for line in tail]
    else:
        msg.append(f"The log {log} has no output from this start.")
    return "\n".join(msg)


def cmd_launch(args) -> int:
    settings = load_settings(args.home)
    url = _url(settings)
    if not _healthy(url):
        ensure_port(settings)
        url = _url(settings)
    if not _healthy(url):
        py = Path(sys.executable)
        pyw = py.with_name("pythonw.exe")
        exe = str(pyw if os.name == "nt" and pyw.exists() else py)
        log = settings.home / "logs" / "service.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        flags = 0
        if os.name == "nt":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | 0x00000008  # DETACHED_PROCESS
        start = log.stat().st_size if log.exists() else 0
        with open(log, "ab") as out:
            proc = subprocess.Popen([exe, "-m", "aai", "--home", str(settings.home), "serve"], stdout=out,
                                    stderr=out, stdin=subprocess.DEVNULL, creationflags=flags,
                                    start_new_session=os.name != "nt", cwd=str(Path(__file__).resolve().parents[1]))
        # The first start on Windows can be slow (antivirus scans every new file), so wait up to 3 minutes,
        # but stop waiting as soon as the service process exits.
        deadline = time.monotonic() + float(os.environ.get("AAI_START_TIMEOUT", "180"))
        while not _healthy(url):
            code = proc.poll()
            if code is not None:
                print(_start_failure(code, log, start))
                return 1
            if time.monotonic() > deadline:
                print(f"The service did not become healthy within the time limit. See {log}")
                return 1
            time.sleep(0.5)
    if not args.no_browser:
        cmd = _browser_cmd(settings)
        if cmd:
            subprocess.Popen(cmd + [url])
        else:
            webbrowser.open(url)
    print(f"{PRODUCT_NAME} is running at {url}")
    return 0


def _process_command(pid: int) -> str | None:
    """The executable path (Windows) or command line (Linux) of a running process; None when it is not running.
    '' when it runs but cannot be read (another user's process)."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        handle = k32.OpenProcess(0x1000 | 0x00100000, False, pid)  # QUERY_LIMITED_INFORMATION | SYNCHRONIZE
        if not handle:
            return None if ctypes.get_last_error() == 87 else ""  # 87: no such process
        try:
            code = wintypes.DWORD()
            if k32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:  # 259: STILL_ACTIVE
                return None
            buf = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buf))
            ok = k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
            return buf.value if ok else ""
        finally:
            k32.CloseHandle(handle)
    try:
        if Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[-1].split()[0] == "Z":
            return None  # exited, only not yet collected by its parent
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
    except FileNotFoundError:
        return None
    except OSError:
        try:
            os.kill(pid, 0)
            return ""
        except OSError:
            return None


def _is_aai_process(pid: int) -> bool | None:
    """True: this installation's AAI. False: some other program (Windows reuses process ids, so an id left in a
    stale pid file can belong to anything). None: not running."""
    cmd = _process_command(pid)
    if cmd is None:
        return None
    if os.name == "nt":
        # The venv's python.exe is a launcher: the server process itself is the base interpreter (sys.base_prefix).
        return bool(cmd) and any(Path(cmd).resolve().is_relative_to(Path(p).resolve())
                                 for p in {sys.prefix, sys.base_prefix})
    return " -m aai " in f" {cmd} " and "serve" in cmd


def cmd_stop(args) -> int:
    settings = load_settings(args.home)
    pid_file = _pid_file(settings)
    if not pid_file.exists():
        print("AAI is not running (no pid file).")
        return 0
    try:
        pid = int(pid_file.read_text().strip())
    except ValueError:
        pid_file.unlink(missing_ok=True)
        print("Removed an unreadable pid file; AAI was not running from it.")
        return 0
    mine = _is_aai_process(pid)
    if not mine:
        # Never end another program: a pid file left by a crash or a forced stop can name a reused process id.
        pid_file.unlink(missing_ok=True)
        print(f"AAI is not running (stale pid file removed; process {pid} "
              f"{'does not exist' if mine is None else 'is another program and was left alone'}).")
        return 0
    try:
        os.kill(pid, signal.SIGTERM)  # on Windows this ends the process (TerminateProcess)
    except OSError as e:
        print(f"Could not stop process {pid}: {e}")
        return 1
    for _ in range(120):
        if _process_command(pid) is None:
            break
        time.sleep(0.25)
    else:
        print(f"Process {pid} did not exit within 30 seconds.")
        return 1
    pid_file.unlink(missing_ok=True)  # a terminated process cannot remove it itself
    print("AAI stopped. Running tasks resume from their checkpoints at next start.")
    return 0


def cmd_status(args) -> int:
    settings = load_settings(args.home)
    url = _url(settings)
    print(json.dumps({"url": url, "healthy": _healthy(url), "home": str(settings.home),
                      "pid_file": _pid_file(settings).exists()}, indent=2))
    return 0


def cmd_prereq(args) -> int:
    from .prereq.detector import detect_all
    from .voice.components import components
    settings = load_settings(args.home)
    out = detect_all(settings.data["llm"]["endpoints"])
    try:
        out["voice"] = components(settings.home, settings.data.get("voice", {}), settings.data.get("tts", {}))
    except Exception as exc:
        out["voice"] = [{"name": "Voice inventory", "kind": "diagnostics", "status": "probe_failed",
                         "detail": f"{type(exc).__name__}: {exc}"}]
    report = json.dumps(out, indent=2, ensure_ascii=True)
    if args.output:
        import tempfile
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent,
                                         prefix=".prereq-", delete=False) as tmp:
            tmp.write(report + "\n")
            temp = Path(tmp.name)
        try:
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    else:
        print(report)
    return 0


def cmd_voice_benchmark(args) -> int:
    """Measure speech recognition / synthesis on this PC (see aai/voice/benchmark.py)."""
    from .voice import benchmark
    return benchmark.main(["--home", str(args.home), *args.rest])


def cmd_voice_components(args) -> int:
    from .voice.components import components
    settings = load_settings(args.home)
    print(json.dumps(components(settings.home, settings.data.get("voice", {}), settings.data.get("tts", {}),
                                checksums=args.checksums), indent=2, ensure_ascii=False))
    return 0


def cmd_voice_import(args) -> int:
    from .voice.components import PackageError, import_package
    settings = load_settings(args.home)
    try:
        res = import_package(Path(args.file), settings.home)
    except PackageError as e:
        print(f"Error: {e}")
        return 1
    print(json.dumps(res, indent=2))
    return 0


def cmd_index(args) -> int:
    from .app import Factory
    f = Factory.from_home(args.home)
    print(json.dumps(f.knowledge.index(args.project_id, f.orchestrator.workspace(args.project_id)), indent=2))
    return 0


def cmd_backup(args) -> int:
    from .app import Factory
    from .backup import create_backup, verify_backup
    f = Factory.from_home(args.home)
    path = create_backup(f, include_workspaces=args.workspaces)
    print(json.dumps({"file": str(path), "verification": verify_backup(path)}, indent=2))
    return 0


def cmd_restore(args) -> int:
    from .backup import restore_backup
    settings = load_settings(args.home)
    if _healthy(_url(settings)):
        print("Stop AAI before restoring (aai stop).")
        return 1
    print(json.dumps(restore_backup(Path(args.file), settings.home), indent=2))
    return 0


def cmd_patch(args) -> int:
    """Offline patches: verify/upload any time; apply and roll back only while AAI is stopped."""
    from .app import Factory
    from .backup import create_backup, restore_backup
    from .patches.manager import PatchError
    settings = load_settings(args.home)
    if args.action in ("apply", "rollback") and _healthy(_url(settings)):
        print("Stop AAI first (aai stop); running tasks resume from their checkpoints afterwards.")
        return 1
    f = Factory.from_home(args.home)
    try:
        if args.action == "history":
            out: object = [{k: r[k] for k in ("id", "version", "file_name", "status", "message", "uploaded_at",
                                              "applied_at", "rolled_back_at")} for r in f.patches.history()]
        elif args.action == "upload":
            zp = Path(args.target)
            sha = args.sha256 or ""
            side = zp.with_name(zp.name + ".sha256")
            if not sha and side.exists():
                print(f"Using the checksum file {side.name}: make sure it came through your approved channel.")
                sha = side.read_text().split()[0]
            out = f.patches.upload(zp, sha, actor="cli")
        elif args.action == "apply":
            out = f.patches.apply(int(args.target), "cli", backup=lambda: create_backup(f))
        else:
            out = f.patches.rollback(int(args.target), "cli", restore=lambda p: restore_backup(p, settings.home))
    except PatchError as e:
        print(f"Error: {e}")
        return 1
    print(json.dumps(out, indent=2, default=str))
    return 0


ALLOWED_SECRETS = ("auth.ldap.bind_password", "auth.oidc.client_secret")


def cmd_reset_second_factor(args) -> int:
    """For the case that no administrator can sign in any more."""
    from .app import Factory
    f = Factory.from_home(args.home)
    row = f.db.one("SELECT id, username FROM users WHERE username=?", (args.username,))
    if not row:
        print("There is no such user.")
        return 1
    f.second_factor.remove(row["id"])
    f.audit.record(actor="cli", actor_type="system", action="auth.second_factor_reset", target=row["username"])
    print(f"The second factor of {row['username']} is off. The password is unchanged.")
    return 0


def cmd_secret(args) -> int:
    """Store a server secret (directory service account, SSO client secret) in the Windows Credential Manager."""
    from .app import Factory
    if args.name not in ALLOWED_SECRETS:
        print(f"Unknown secret. Choose one of: {', '.join(ALLOWED_SECRETS)}")
        return 1
    value = getpass.getpass(f"Value for {args.name} (not shown): ")
    if not value:
        print("Nothing stored.")
        return 1
    f = Factory.from_home(args.home)
    f.secrets.set(args.name, value)
    f.audit.record(actor="cli", actor_type="system", action="secret.set", target=args.name)
    print(f"Stored {args.name}.")
    return 0


def cmd_demo(args) -> int:
    """Create the synthetic transport demonstration project (spec 40)."""
    from .app import Factory
    from .demo.transport import seed_transport_demo
    from .orchestrator.engine import OrchestratorError
    f = Factory.from_home(args.home)
    try:
        out = seed_transport_demo(f, actor="cli", technology=args.technology, start_pipeline=args.start)
    except OrchestratorError as e:
        print(f"Error: {e}")
        return 1
    print(json.dumps(out, indent=2))
    if not args.start:
        print("Start the agents from the project's Pipeline page, or run again on a fresh home with --start.")
    return 0


def cmd_acceptance(args) -> int:
    """Windows 11 and offline acceptance test (spec 43): every result comes from an actual run on this PC."""
    from . import acceptance
    split = (lambda v: [x.strip() for x in v.split(",") if x.strip()] or None)
    if args.list:
        for cid, title, _ in acceptance.CHECKS:
            print(f"{cid:20} {title}")
        return 0
    rep = acceptance.run(args.home, only=split(args.only), skip=split(args.skip), manual=not args.no_manual)
    print("\nResult: " + ", ".join(f"{k} {v}" for k, v in rep["counts"].items() if v))
    print("Report: " + " and ".join(rep["files"]))
    return 1 if rep["counts"]["failed"] or rep["counts"]["rejected"] else 0


def cmd_verify_audit(args) -> int:
    from .app import Factory
    result = Factory.from_home(args.home).audit.verify()
    print(json.dumps(result))
    return 0 if result["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="aai", description=f"{PRODUCT_NAME} {__version__}")
    p.add_argument("--home", type=Path, default=None, help="AAI_HOME (default: $AAI_HOME or ./aai_home)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").set_defaults(fn=cmd_init)
    ca = sub.add_parser("create-admin")
    ca.add_argument("--username")
    ca.add_argument("--display-name")
    ca.add_argument("--password-from-env", action="store_true", help="read AAI_ADMIN_PASSWORD (installer use)")
    ca.set_defaults(fn=cmd_create_admin)
    sf = sub.add_parser("reset-second-factor", help="switch off the second factor of a user who lost the phone and the recovery codes")
    sf.add_argument("username")
    sf.set_defaults(fn=cmd_reset_second_factor)
    sub.add_parser("serve").set_defaults(fn=cmd_serve)
    sub.add_parser("ensure-port").set_defaults(fn=cmd_ensure_port)
    la = sub.add_parser("launch")
    la.add_argument("--no-browser", action="store_true")
    la.set_defaults(fn=cmd_launch)
    sub.add_parser("stop").set_defaults(fn=cmd_stop)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    pr = sub.add_parser("prereq")
    pr.add_argument("--output", type=Path, help="write a UTF-8 JSON report atomically")
    pr.set_defaults(fn=cmd_prereq)
    ix = sub.add_parser("index")
    ix.add_argument("project_id", type=int)
    ix.set_defaults(fn=cmd_index)
    bk = sub.add_parser("backup")
    bk.add_argument("--workspaces", action="store_true")
    bk.set_defaults(fn=cmd_backup)
    rs = sub.add_parser("restore")
    rs.add_argument("file")
    rs.set_defaults(fn=cmd_restore)
    sub.add_parser("verify-audit").set_defaults(fn=cmd_verify_audit)
    pa = sub.add_parser("patch", help="offline patches: history | upload ZIP [--sha256 X] | apply ID | rollback ID")
    pa.add_argument("action", choices=["history", "upload", "apply", "rollback"])
    pa.add_argument("target", nargs="?", default="")
    pa.add_argument("--sha256", default="")
    pa.set_defaults(fn=cmd_patch)
    ac = sub.add_parser("acceptance", help="run the Windows 11 / offline acceptance test on this PC")
    ac.add_argument("--only", default="", help="comma-separated check ids (see --list)")
    ac.add_argument("--skip", default="", help="comma-separated check ids to leave out")
    ac.add_argument("--no-manual", action="store_true", help="no tester questions (manual steps are skipped)")
    ac.add_argument("--list", action="store_true", help="list the checks")
    ac.set_defaults(fn=cmd_acceptance)
    de = sub.add_parser("demo", help="create the synthetic transport demonstration project")
    de.add_argument("name", choices=["transport"])
    de.add_argument("--technology", default="Java 17")
    de.add_argument("--start", action="store_true", help="also start the delivery pipeline (needs the local model)")
    de.set_defaults(fn=cmd_demo)
    vb = sub.add_parser("voice-benchmark", help="benchmark offline speech engines and voices on this PC"
                                               " (options: --audio-dir DIR --out DIR --concurrency 1,2,4 --models a,b)")
    vb.add_argument("rest", nargs=argparse.REMAINDER)
    vb.set_defaults(fn=cmd_voice_benchmark)
    vc = sub.add_parser("voice-components", help="list offline voice engines, models, voices and licences")
    vc.add_argument("--checksums", action="store_true", help="also compute SHA-256 of every model file")
    vc.set_defaults(fn=cmd_voice_components)
    vi = sub.add_parser("voice-import", help="install a verified offline voice resource package (.zip)")
    vi.add_argument("file")
    vi.set_defaults(fn=cmd_voice_import)
    se = sub.add_parser("secret-set", help="store the LDAP service account password or SSO client secret")
    se.add_argument("name", choices=ALLOWED_SECRETS)
    se.set_defaults(fn=cmd_secret)
    args = p.parse_args(argv)
    if args.home is None:
        args.home = default_home()
    return int(args.fn(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
