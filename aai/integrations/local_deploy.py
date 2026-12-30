"""Test deployment of a finished application on this PC.

A Java application is deployed as described first. Every other application (Python, PHP, Node.js, .NET) is deployed
from its docs/aai/run.json: a copy of the project in `.aai_deploy/test/app`, built with "build" and started with
"start" on 127.0.0.1. Its data folder (APP_DATA) is `.aai_deploy/test/data`, which stays between deployments.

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

from ..proc import run as run_tree

PORT = 18080
MARKER = "--aai.deploy=test"
AAI_ROOT = Path(__file__).resolve().parents[2]


def run_config(ws: Path) -> dict[str, Any]:
    try:
        cfg = json.loads((ws / "docs/aai/run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def deployable(ws: Path) -> bool:
    return (ws / "pom.xml").is_file() or bool(run_config(ws).get("start"))


def local_target(port: int = PORT, health: str = "/login") -> dict[str, Any]:
    """The deploy_target configuration for "this PC"."""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from aai.integrations.local_deploy import main;"
            " sys.exit(main(sys.argv[2:]))")
    return {"environment": "test", "command": [sys.executable, "-c", code, str(AAI_ROOT), "--port", str(port)],
            "workdir": ".", "url": f"http://127.0.0.1:{port}", "health_path": health, "timeout_seconds": 1500}


def define_target(connections: Any, audit: Any, project_id: int, ws: Path, *, by: str) -> dict[str, Any]:
    """Make this PC the project's test server (127.0.0.1 only). ValueError: AAI cannot start this application here."""
    if not deployable(ws):
        raise ValueError("AAI cannot start this application on this PC: it is not a Java (Maven) application and"
                         " docs/aai/run.json has no 'start' command. Define a test target on the Integration page.")
    target = local_target() if (ws / "pom.xml").is_file() else local_target(health=str(run_config(ws).get("health") or "/"))
    name = f"This PC (project {project_id}, test)"
    if not any(c["name"] == name for c in connections.list(project_id, "deploy_target")):
        connections.create(kind="deploy_target", name=name, project_id=project_id, config=target, created_by=by)
    audit.record(actor=by, action="deploy.local_test_target", project_id=project_id, target=f"project:{project_id}",
                 details={"url": target["url"]})
    return target


def _say(msg: str) -> None:
    print(msg, flush=True)


def _process_command(pid: int) -> str | None:
    try:
        from ..cli import _process_command as pc
        return pc(pid)
    except Exception:  # noqa: BLE001
        return None


def _ours(pid: int, program: str | None = None) -> bool:
    """Is this still the server that a deployment started? ``program`` is what it was (None: a Java application)."""
    cmd = _process_command(pid)
    if not cmd:
        return False
    if os.name == "nt":
        name = Path(cmd).name.lower()
        return name == program.lower() if program else name in ("java.exe", "javaw.exe")
    if program is None:
        return MARKER in cmd
    try:
        return b"AAI_DEPLOY=test" in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
    except OSError:
        return False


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
        state = json.loads(state_file.read_text(encoding="utf-8"))
        pid, program = int(state["pid"]), state.get("program")
    except (OSError, ValueError, KeyError, TypeError):
        state_file.unlink(missing_ok=True)
        return "unreadable state of the earlier deployment removed"
    if not (_ours(pid, program) if program else _ours(pid)):
        state_file.unlink(missing_ok=True)
        return f"the earlier deployment (process {pid}) is no longer running"
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=60)
        else:
            import signal
            (os.killpg if program else os.kill)(pid, signal.SIGTERM)
    except (OSError, subprocess.SubprocessError) as e:
        return f"could not stop process {pid}: {e}"
    for _ in range(60):
        if _process_command(pid) is None:
            break
        time.sleep(0.5)
    state_file.unlink(missing_ok=True)
    return f"stopped the earlier deployment (process {pid})"


TRIAL = "tester"


def _add_trial_person(ws: Path, cfg: dict[str, Any], port: int) -> None:
    """An application made by AAI starts with an administrator, who sees no business page. So the trial gets a person with every
    role as well, with the trial password of the administrator. What is there already stays as it is, and a failure stops nothing."""
    from ..generators import output
    admin = next((u for u in cfg.get("users") or [] if u.get("role") == "administrator"), None)
    if not admin or output.record(ws) is None:
        return
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}/api/", timeout=30, trust_env=False) as http:
            got = http.post("login", json={"username": admin["username"], "password": admin["password"]})
            if got.status_code != 200 or got.json().get("must_change"):
                return _say("5. No trial person was added: the password of the administrator was changed.")
            http.cookies.clear()
            http.headers["Authorization"] = f"Bearer {got.json()['token']}"
            if not any(u["username"] == TRIAL for u in http.get("users").raise_for_status().json()):
                roles = [{"role": k, "until": None} for k, r in http.get("meta").raise_for_status().json()["roles"].items() if not r.get("closed")]
                made = http.post("users", json={"username": TRIAL, "name": "Trial with every role", "org": None, "active": True, "admin": False,
                                                "password": admin["password"], "must_change": False, "roles": roles})
                if made.status_code >= 300:
                    return _say(f"5. No trial person was added: {made.text[:300]}")
            http.post("logout")
        _say(TRIAL_READY)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        _say(f"5. No trial person was added: {e}")


TRIAL_READY = f"5. The person {TRIAL} is there for the trial and has every role."


def sign_in_hint(ws: Path, output: str) -> str:
    """How to sign in on the test server on this PC, for the message of the stage. The trial password is the same in every application."""
    if TRIAL_READY not in output:
        return ""
    admin = next((u for u in run_config(ws).get("users") or [] if u.get("role") == "administrator"), {})
    return (f". Open it on this PC. Sign in as {TRIAL} to see every page, or as {admin.get('username')} to manage people and settings."
            f" The first password of both is {admin.get('password')}")


def _serve(cmd: list[str], folder: Path, env: dict[str, str], port: int, health: str, wait: float,
           state: dict[str, Any], data: str) -> int:
    """Start the server in the background and wait until it answers. Returns the exit code of the deployment."""
    deploy = folder if "jar" in state else folder.parent
    state_file = deploy / "server.json"
    log = open(deploy / "server.log", "w", encoding="utf-8")  # noqa: SIM115 - handed to the server process
    kw: dict[str, Any] = {"cwd": str(folder), "env": env, "stdout": log, "stderr": subprocess.STDOUT,
                          "stdin": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    else:
        kw["start_new_session"] = True
    proc = subprocess.Popen(cmd, **kw)
    state_file.write_text(json.dumps({"pid": proc.pid, "port": port, **state, "started": time.time()}),
                          encoding="utf-8")
    _say(f"3. Started the application (process {proc.pid}) on http://127.0.0.1:{port}"
         + data)
    deadline = time.time() + wait
    url = f"http://127.0.0.1:{port}{health}"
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
    _say(f"FAILED: the application did not answer at {url} within {int(wait)} s. Log: {deploy / 'server.log'}")
    return 5


def _from_run_config(ws: Path, cfg: dict[str, Any], deploy: Path, port: int, wait: float) -> int:
    """Deploy an application from its docs/aai/run.json."""
    from ..quality.evidence import _copy_application, _portable, _python, build_commands, run_environment
    app = deploy / "app"
    shutil.rmtree(app, ignore_errors=True)
    if app.exists():
        _say(f"FAILED: the earlier copy in {app} is still used by a program. Close it, then deploy again.")
        return 3
    _copy_application(ws, app)
    (deploy / "data").mkdir(exist_ok=True)
    # AAI's own settings and secrets are no business of the application.
    env = {**{k: v for k, v in os.environ.items() if not k.upper().startswith("AAI_")}, "HOST": "127.0.0.1", "PORT": str(port), "APP_DATA": str(deploy / "data"),
           "AAI_DEPLOY": "test", **run_environment(cfg, port, deploy / "data")}
    for command in build_commands(cfg):
        env_b, build = _portable(env, command)
        _say("2. Building: " + " ".join(build))
        r = run_tree(build, cwd=app, env=env_b, timeout=1200)
        if r.returncode != 0:
            _say("FAILED: the build failed:\n" + (r.stdout + r.stderr)[-3000:])
            return 3
    if not cfg.get("build"):
        _say("2. Nothing to build.")
    # The test accounts have known passwords, so the application may only be reached from this PC.
    start = [str(c).replace("{port}", str(port)).replace("0.0.0.0", "127.0.0.1") for c in cfg["start"]]
    if start[0] in ("python", "python3"):
        start[0] = _python()
    env, cmd = _portable(env, start)
    program = Path(shutil.which(cmd[0], path=env.get("PATH")) or cmd[0]).resolve().name
    code = _serve(cmd, app, env, port, str(cfg.get("health") or "/"), wait, {"program": program},
                  f". Its data is kept in {deploy / 'data'} between deployments.")
    if code == 0:
        _add_trial_person(ws, cfg, port)
    return code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deploy the application on this PC for testing.")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--wait", type=float, default=240.0)
    args = ap.parse_args(argv)
    ws = Path(os.environ.get("AAI_WORKSPACE") or ".").resolve()
    from ..quality.evidence import _portable
    run_cfg = run_config(ws)
    deploy = ws / ".aai_deploy" / "test"
    deploy.mkdir(parents=True, exist_ok=True)
    state_file = deploy / "server.json"
    stopped = stop(state_file)
    _say("1. " + stopped)
    for _ in range(40 if stopped.startswith("stopped") else 0):  # the system frees the port a moment after the process ends
        if _port_free(args.port):
            break
        time.sleep(0.25)
    if not _port_free(args.port):
        _say(f"FAILED: port {args.port} on 127.0.0.1 is used by another program. Free it, or choose another port"
             " for the test target on the Integration page.")
        return 2
    if not (ws / "pom.xml").is_file() and run_cfg.get("start"):
        return _from_run_config(ws, run_cfg, deploy, args.port, args.wait)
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
    r = run_tree(build, cwd=ws, env=env, timeout=1200)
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
    return _serve(cmd, deploy, env2, args.port, "/login", args.wait, {"jar": str(jar)},
                  " with an in-memory test database: data is not kept between deployments.")


if __name__ == "__main__":
    sys.exit(main())
