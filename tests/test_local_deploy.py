"""'Use this PC as the test server' (fix v18): found on the intranet PC, row 18 was blocked with no test target."""
import json
import socket
import sys
from pathlib import Path

from aai.integrations import deploy, local_deploy

SERVER = r"""
import http.server, sys
port = int([a for a in sys.argv if a.startswith('--server.port=')][0].split('=')[1])
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == '/login' else 302)
        self.send_header('Location', '/login'); self.end_headers()
    def log_message(self, *a): pass
http.server.HTTPServer(('127.0.0.1', port), H).serve_forever()
"""


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_the_target_is_valid_local_and_checks_the_sign_in_page():
    cfg = deploy.validate_deploy_target(local_deploy.local_target(18080))
    assert cfg["environment"] == "test" and cfg["url"] == "http://127.0.0.1:18080" and cfg["health_path"] == "/login"
    assert cfg["command"][0] == sys.executable and "--port" in cfg["command"]


def test_deploy_builds_copies_starts_on_localhost_and_replaces_only_its_own_copy(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    (ws / "docs/aai").mkdir(parents=True)
    (ws / "docs/aai/run.json").write_text(json.dumps({"env": {"AAI_TEST_USERS": "true"}}))
    server = tmp_path / "server.py"
    server.write_text(SERVER)
    seen = []

    def portable(env, argv):
        seen.append((argv, env.get("AAI_TEST_USERS")))
        if argv[0] == "mvn":
            return env, [sys.executable, "-c", "import pathlib; p = pathlib.Path('target'); p.mkdir(exist_ok=True);"
                                              " (p / 'app.jar').write_text('jar')"]
        return env, [sys.executable, str(server), *argv[3:]]
    monkeypatch.setattr("aai.quality.evidence._portable", portable)
    monkeypatch.setattr(local_deploy, "_ours", lambda pid: True)
    monkeypatch.setenv("AAI_WORKSPACE", str(ws))
    port = _free_port()
    try:
        assert local_deploy.main(["--port", str(port), "--wait", "30"]) == 0
        state = json.loads((ws / ".aai_deploy/test/server.json").read_text())
        assert (ws / ".aai_deploy/test/app.jar").read_text() == "jar"
        java = seen[-1][0]
        assert "--server.address=127.0.0.1" in java and local_deploy.MARKER in java and seen[-1][1] == "true"
        ok, msg = deploy.health_check(f"http://127.0.0.1:{port}/login", attempts=1)
        assert ok, msg
        # a second deployment stops the first one it started, then starts again
        assert local_deploy.main(["--port", str(port), "--wait", "30"]) == 0
        assert json.loads((ws / ".aai_deploy/test/server.json").read_text())["pid"] != state["pid"]
    finally:
        local_deploy.stop(ws / ".aai_deploy/test/server.json")


def test_a_pid_that_is_not_ours_is_never_stopped(tmp_path, monkeypatch):
    f = tmp_path / "server.json"
    f.write_text(json.dumps({"pid": 1}))
    monkeypatch.setattr(local_deploy, "_ours", lambda pid: False)
    assert "no longer running" in local_deploy.stop(f) and not f.exists()


def test_an_administrator_sets_this_pc_as_the_test_target_from_the_pipeline(factory, monkeypatch):
    from fastapi.testclient import TestClient
    from aai.web.server import create_app
    factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"], projects=["*"])
    factory.users.create("dev", "Dev3loper!Pass", roles=["developer"], projects=["*"])
    pid = factory.orchestrator.create_project(name="Bus", created_by="admin", automation_mode="fully_automatic")
    pl = factory.pipelines.start(project_id=pid, request="Bus trips", created_by="admin")
    retried = []
    monkeypatch.setattr(factory.pipelines, "retry", lambda p, key, user, note="": retried.append(key))
    with TestClient(create_app(factory, start_workers=False)) as c:
        def login(u, pw):
            r = c.post("/api/auth/login", json={"username": u, "password": pw})
            c.headers["X-CSRF-Token"] = r.json()["csrf"]
        login("dev", "Dev3loper!Pass")
        assert c.post(f"/api/pipelines/{pl}/local_test_target").status_code == 403  # an administrator's choice
        login("admin", "Adm1n!Passw0rd")
        r = c.post(f"/api/pipelines/{pl}/local_test_target")
        assert r.status_code == 400 and "Java" in r.text  # no pom.xml yet
        (factory.orchestrator.workspace(pid) / "pom.xml").write_text("<project/>")
        assert c.post(f"/api/pipelines/{pl}/local_test_target").status_code == 200
        assert c.post(f"/api/pipelines/{pl}/local_test_target").status_code == 200  # twice: one target
    targets = factory.connections.list(pid, "deploy_target")
    assert [t["config"]["url"] for t in targets] == ["http://127.0.0.1:18080"] and retried == ["deploy_test"] * 2
