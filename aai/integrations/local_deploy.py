"""Test deployment of a scaffolded Spring Boot app on this PC (fix v18).

Found on the intranet PC: row 18 ("Deploy to the test server") was blocked because no test deployment target
existed, and AAI offered no deploy command for the apps its scaffold builds. An administrator can now press "Use
this PC as the test server" on that row. AAI then defines a deploy_target connection (`local_target`) whose command
runs `main()` below:

1. It builds the jar (`mvn -q package -DskipTests`, with the portable Java and Maven, offline).
2. It copies the jar to `.aai_deploy/test/app.jar` in the project, so later builds can replace target/app.jar
   while the test server runs (Windows locks a running jar).
3. It stops the earlier copy only if this script started it: the pid in `.aai_deploy/test/server.json` must
   still be a Java process, and on Linux its command line must carry the marker `--aai.deploy=test`.
4. It starts the new jar in the background on 127.0.0.1 only (the test accounts have known passwords), on the
   fixed port, with the same in-memory H2 database and test accounts as the app verification. Data is NOT kept
   between deployments or restarts.
5. It waits until /login answers, then exits 0, so the pipeline's health check and load test can run.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

PORT = 18080
MARKER = "--aai.deploy=test"
AAI_ROOT = Path(__file__).resolve().parents[2]


def local_target(port: int = PORT) -> dict[str, Any]:
    """The deploy_target configuration for "this PC"."""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from aai.integrations.local_deploy import main;"
            " sys.exit(main(sys.argv[2:]))")
    return {"environment": "test", "command": [sys.executable, "-c", code, str(AAI_ROOT), "--port", str(port)],
            "workdir": ".", "url": f"http://127.0.0.1:{port}", "health_path": "/login", "timeout_seconds": 1500}


def _say(msg: str) -> None:
    print(msg, flush=True)


def _process_command(pid: int) -> str | None:
    try:
        from ..cli import _process_command as pc
        return pc(pid)
    except Exception:  # noqa: BLE001
        return None


def _ours(pid: int) -> bool:
    cmd = _process_command(pid)
    if not cmd:
        return False
    if os.name == "nt":
        return Path(cmd).name.lower() in ("java.exe", "javaw.exe")
    return MARKER in cmd


def _port_free(port: int) -> bool:
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def stop(state_file: Path) -> str:
    if not state_file.is_file():
        return "no earlier test deployment"
    try:
        pid = int(json.loads(state_file.read_text(encoding="utf-8"))["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        state_file.unlink(missing_ok=True)
        return "unreadable state of the earlier deployment removed"
    if not _ours(pid):
        state_file.unlink(missing_ok=True)
        return f"the earlier deployment (process {pid}) is no longer running"
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=60)
        else:
            import signal
            os.kill(pid, signal.SIGTERM)
    except (OSError, subprocess.SubprocessError) as e:
        return f"could not stop process {pid}: {e}"
    for _ in range(60):
        if _process_command(pid) is None:
            break
        time.sleep(0.5)
    state_file.unlink(missing_ok=True)
    return f"stopped the earlier deployment (process {pid})"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deploy a scaffolded Spring Boot app on this PC for testing.")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--wait", type=float, default=240.0)
    args = ap.parse_args(argv)
    ws = Path(os.environ.get("AAI_WORKSPACE") or ".").resolve()
    from ..quality.evidence import _portable
    run_cfg: dict[str, Any] = {}
    try:
        run_cfg = json.loads((ws / "docs/aai/run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    deploy = ws / ".aai_deploy" / "test"
    deploy.mkdir(parents=True, exist_ok=True)
    state_file = deploy / "server.json"
    _say("1. " + stop(state_file))
    if not _port_free(args.port):
        _say(f"FAILED: port {args.port} on 127.0.0.1 is used by another program. Free it, or choose another port"
             " for the test target on the Integration page.")
        return 2
    from ..harness import java_app
    if java_app.applies(ws):
        # fix v19: the deployed app gets AAI's current screens, sign-in and settings (a project scaffolded by an
        # earlier version still had the copied mock-ups)
        made = java_app.foundation(ws)
        _say("   Screens: " + str(len(made.get("screens") or [])) + ", not built yet: "
             + (", ".join(made.get("not_built") or []) or "none"))
    env = {**os.environ}
    env, build = _portable(env, ["mvn", "-q", "package", "-DskipTests"])
    _say("2. Building: " + " ".join(build))
    r = subprocess.run(build, cwd=ws, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=1200, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        _say("FAILED: the build failed:\n" + (r.stdout + r.stderr)[-3000:])
        return 3
    jars = sorted((ws / "target").glob("*.jar"), key=lambda p: p.stat().st_mtime, reverse=True)
    jars = [j for j in jars if not j.name.endswith(("-sources.jar", "-javadoc.jar", ".original"))]
    if not jars:
        _say("FAILED: the build made no jar in target/")
        return 3
    jar = deploy / "app.jar"
    shutil.copy2(jars[0], jar)
    app_env = {**env, **{k: str(v) for k, v in (run_cfg.get("env") or {}).items()}}
    if not run_cfg.get("env"):
        app_env.update({"AAI_TEST_USERS": "true", "SPRING_DATASOURCE_URL": "jdbc:h2:mem:aai;DB_CLOSE_DELAY=-1",
                        "SPRING_DATASOURCE_DRIVER_CLASS_NAME": "org.h2.Driver", "SPRING_JPA_HIBERNATE_DDL_AUTO": "create-drop"})
    env2, cmd = _portable(app_env, ["java", "-jar", str(jar), f"--server.port={args.port}",
                                    "--server.address=127.0.0.1", MARKER])
    log = open(deploy / "server.log", "w", encoding="utf-8")  # noqa: SIM115 - handed to the server process
    kw: dict[str, Any] = {"cwd": str(deploy), "env": env2, "stdout": log, "stderr": subprocess.STDOUT,
                          "stdin": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    else:
        kw["start_new_session"] = True
    proc = subprocess.Popen(cmd, **kw)
    state_file.write_text(json.dumps({"pid": proc.pid, "port": args.port, "jar": str(jar), "started": time.time()}),
                          encoding="utf-8")
    _say(f"3. Started the application (process {proc.pid}) on http://127.0.0.1:{args.port}"
         " with an in-memory test database: data is not kept between deployments.")
    deadline = time.time() + args.wait
    url = f"http://127.0.0.1:{args.port}/login"
    while time.time() < deadline:
        if proc.poll() is not None:
            log.flush()
            _say(f"FAILED: the application stopped (exit {proc.returncode}). Log:\n"
                 + (deploy / "server.log").read_text(encoding="utf-8", errors="replace")[-3000:])
            state_file.unlink(missing_ok=True)
            return 4
        try:
            if httpx.get(url, timeout=5, trust_env=False).status_code < 500:
                _say(f"4. The application answers at {url}.")
                return 0
        except httpx.HTTPError:
            pass
        time.sleep(2)
    _say(f"FAILED: the application did not answer at {url} within {int(args.wait)} s. Log: {deploy / 'server.log'}")
    return 5


if __name__ == "__main__":
    sys.exit(main())
