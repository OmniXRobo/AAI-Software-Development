"""CI/CD and Deployment Agents: Jenkins and TFS build REST test doubles, real deployment commands and health
checks against a local HTTP server, and the production rule."""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from aai.harness.policy import Policy
from aai.harness.tools import ToolContext
from aai.integrations.connections import ConnectionError_


class JenkinsDouble:
    """Speaks the Jenkins JSON API paths AAI uses; records POSTs."""

    def __init__(self) -> None:
        self.posts: list[str] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if req.headers.get("authorization") is None:
            return httpx.Response(401)
        if p == "/api/json":
            return httpx.Response(200, json={"mode": "NORMAL", "nodeDescription": "the master Jenkins node"})
        if p == "/crumbIssuer/api/json":
            return httpx.Response(200, json={"crumbRequestField": "Jenkins-Crumb", "crumb": "c1"})
        if p == "/job/fleet-build/api/json":
            return httpx.Response(200, json={"name": "fleet-build", "color": "red",
                                             "lastBuild": {"number": 41, "result": "FAILURE", "building": False}})
        if p in ("/job/fleet-build/build", "/job/fleet-build/buildWithParameters") and req.method == "POST":
            assert req.headers.get("Jenkins-Crumb") == "c1"
            self.posts.append(str(req.url))
            return httpx.Response(201, headers={"location": "http://jenkins.local/queue/item/7/"})
        if p == "/queue/item/7/api/json":
            return httpx.Response(200, json={"executable": {"number": 42}})
        if p == "/job/fleet-build/42/api/json":
            return httpx.Response(200, json={"number": 42, "result": "SUCCESS", "building": False, "duration": 61000,
                                             "url": "http://jenkins.local/job/fleet-build/42/"})
        if p == "/job/fleet-build/41/consoleText":
            return httpx.Response(200, text="[ERROR] FleetServiceTest.testFare: expected 17.0\npassword=hunter2\n")
        return httpx.Response(404)


def tfs_handler(req: httpx.Request) -> httpx.Response:
    p = req.url.path
    if p.endswith("/_apis/build/definitions"):
        return httpx.Response(200, json={"value": [{"id": 12, "name": "Fleet-CI"}]})
    if p.endswith("/_apis/build/builds") and req.method == "POST":
        assert json.loads(req.content)["definition"]["id"] == 12
        return httpx.Response(200, json={"id": 900, "status": "notStarted"})
    if p.endswith("/_apis/build/builds"):
        return httpx.Response(200, json={"value": [{"id": 899, "result": "succeeded", "status": "completed",
                                                    "definition": {"id": 12, "name": "Fleet-CI"}}]})
    if p.endswith("/_apis/build/builds/900"):
        return httpx.Response(200, json={"id": 900, "status": "completed", "result": "failed",
                                         "definition": {"id": 12}})
    if p.endswith("/_apis/build/builds/77"):
        return httpx.Response(200, json={"id": 77, "status": "completed", "result": "succeeded",
                                         "definition": {"id": 99}})
    return httpx.Response(404)


def _ctx(f, agent_id, tmp_path, pid):
    spec = f.catalog.spec(agent_id)
    ws = tmp_path / f"ws-{agent_id}"
    ws.mkdir(exist_ok=True)
    return ToolContext(Policy(ws, spec.tools, read_only=spec.read_only), task_id=5, project_id=pid,
                       services=f.orchestrator.services), ws


def test_jenkins_ci_agent(factory, tmp_path):
    f = factory
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin")
    assert next(a for a in f.catalog.list() if a["id"] == "ci_cd")["missing_adapters"] == ["ci_server"]
    with pytest.raises(ConnectionError_):
        f.connections.create(kind="ci_server", name="j", created_by="admin", config={"url": "http://jenkins.local"})
    cid = f.connections.create(kind="ci_server", name="jenkins", created_by="admin", secret="api-token", config={
        "type": "jenkins", "url": "http://jenkins.local", "username": "aai", "jobs": ["fleet-build"]})
    jd = JenkinsDouble()
    f.orchestrator.services["ci_transport"] = httpx.MockTransport(jd.handler)
    assert next(a for a in f.catalog.list() if a["id"] == "ci_cd")["available"]
    ctx, _ = _ctx(f, "ci_cd", tmp_path, pid)
    r = f.registry.execute(ctx, "ci_list_jobs", {})
    assert r.ok and "fleet-build: last build 41 FAILURE" in r.output and "not allowed" in r.output
    r = f.registry.execute(ctx, "ci_trigger_build", {"job": "fleet-build"})
    assert not r.ok and "allow_trigger is off" in r.output and jd.posts == []
    f.connections.update(cid, actor="admin", config={**f.connections.get(cid)["config"], "allow_trigger": True})
    r = f.registry.execute(ctx, "ci_trigger_build", {"job": "other-job"})
    assert not r.ok and "not in this connection's allowed jobs" in r.output
    r = f.registry.execute(ctx, "ci_trigger_build", {"job": "fleet-build", "parameters": {"BRANCH": "main"}})
    assert r.ok and r.data["build"] == 42 and "buildWithParameters?BRANCH=main" in jd.posts[0]
    r = f.registry.execute(ctx, "ci_build_status", {"job": "fleet-build", "build": 42})
    assert r.ok and r.output == "fleet-build build 42: SUCCESS"
    r = f.registry.execute(ctx, "ci_build_log", {"job": "fleet-build", "build": 41})
    assert r.ok and "testFare" in r.output and "hunter2" not in r.output
    assert any(x["action"] == "ci.trigger" for x in f.db.query("SELECT action FROM audit"))


def test_tfs_build_ci(factory, tmp_path):
    f = factory
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin")
    f.connections.create(kind="ci_server", name="tfs-build", created_by="admin", secret="pat", config={
        "type": "tfs_build", "url": "http://tfs.local/tfs/DefaultCollection", "project": "Fleet",
        "definitions": [12], "allow_trigger": True})
    f.orchestrator.services["ci_transport"] = httpx.MockTransport(tfs_handler)
    ctx, _ = _ctx(f, "ci_cd", tmp_path, pid)
    assert "12: last build 899 succeeded" in f.registry.execute(ctx, "ci_list_jobs", {}).output
    r = f.registry.execute(ctx, "ci_trigger_build", {"job": "12"})
    assert r.ok and r.data["build"] == 900
    assert f.registry.execute(ctx, "ci_build_status", {"job": "12", "build": 900}).output == "12 build 900: failed"
    r = f.registry.execute(ctx, "ci_build_status", {"job": "12", "build": 77})
    assert not r.ok and "allowed definition" in r.output


class _Health(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")


def test_deployment_agent(factory, tmp_path):
    f = factory
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Health)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        pid = f.orchestrator.create_project(name="Fleet", created_by="admin")
        assert not next(a for a in f.catalog.list() if a["id"] == "deployment")["available"]
        script = "import os, pathlib; pathlib.Path('deployed.txt').write_text(os.environ['AAI_ENVIRONMENT'])"
        cid = f.connections.create(kind="deploy_target", name="test-iis", created_by="admin", config={
            "environment": "test", "command": [sys.executable, "-c", script], "url": url, "health_path": "/health"})
        f.connections.create(kind="deploy_target", name="prod-iis", created_by="admin", config={
            "environment": "production", "command": [sys.executable, "-c", script], "url": url})
        f.connections.create(kind="deploy_target", name="broken", created_by="admin", config={
            "environment": "uat", "command": [sys.executable, "-c", "raise SystemExit(3)"], "url": url})
        assert next(a for a in f.catalog.list() if a["id"] == "deployment")["available"]
        assert f.connections.test(cid, actor="admin")[0]
        f.orchestrator.services["deploy_health_attempts"] = 1
        ctx, ws = _ctx(f, "deployment", tmp_path, pid)
        r = f.registry.execute(ctx, "deploy_list_targets", {})
        assert "prod-iis: production" in r.output and "agents may not deploy here" in r.output
        r = f.registry.execute(ctx, "deploy_run", {"target": "prod-iis"})
        assert not r.ok and "never done by an agent" in r.output and not (ws / "deployed.txt").exists()
        r = f.registry.execute(ctx, "deploy_run", {"target": "test-iis"})
        assert r.ok and r.data["ok"] and r.output.startswith("DEPLOYED") and (ws / "deployed.txt").read_text() == "test"
        r = f.registry.execute(ctx, "deploy_run", {"target": "broken"})
        assert r.ok and not r.data["ok"] and r.output.startswith("FAILED") and r.data["exit_code"] == 3
        r = f.registry.execute(ctx, "deploy_health_check", {"target": "prod-iis"})
        assert r.ok and r.output.startswith("UNHEALTHY")  # "/" answers 404
        actions = [x["action"] for x in f.db.query("SELECT action FROM audit")]
        assert actions.count("deploy.run") == 2
    finally:
        srv.shutdown()
