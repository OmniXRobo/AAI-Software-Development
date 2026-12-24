"""Browser automation and TFS adapters.

Browser tests drive a real Chromium against a small local web application served by this test.
TFS tests use an httpx MockTransport that implements the TFS REST endpoints used by the adapter
(wire format from the Azure DevOps Server REST API 5.0); no real TFS server is involved.
"""

import base64
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from aai.integrations import tfs as tfs_adapter
from aai.integrations.connections import ConnectionError_
from conftest import act

CHROME = os.environ.get("AAI_TEST_BROWSER", "/opt/pw-browsers/chromium-1243/chrome-linux64/chrome")
needs_browser = pytest.mark.skipif(not Path(CHROME).exists(), reason="no Chromium for browser tests")

LOGIN = b"""<html><head><title>Fleet Legacy</title></head><body>
<h1>Fleet Management - Sign in</h1>
<form method="post" action="/login">
 <label for="u">User</label><input id="u" name="user">
 <label for="p">Password</label><input id="p" name="password" type="password">
 <button data-testid="signin" type="submit">Sign in</button>
</form><img src="http://exfil.example.com/leak.png"></body></html>"""
HOME = b"""<html><head><title>Trips</title></head><body><h1>Trip Planning</h1>
<label for="region">Region</label><select id="region" name="region"><option>North</option><option>South</option></select>
<label for="depot">Depot</label><select id="depot" name="depot" required><option>Depot A</option></select>
<button data-testid="save-trip">Save trip</button></body></html>"""


class LegacyApp(BaseHTTPRequestHandler):
    logins: list[str] = []

    def log_message(self, *a):
        pass

    def _send(self, body, status=200, headers=None):
        self.send_response(status)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(HOME if self.path.startswith("/home") else LOGIN)

    def do_POST(self):
        form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        LegacyApp.logins.append(form.get("user", [""])[0])
        if form.get("password", [""])[0] == "S3cret!Legacy":
            self._send(b"", 303, {"Location": "/home"})
        else:
            self._send(b"<h1>Wrong password</h1>", 401)


@pytest.fixture
def legacy_app():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), LegacyApp)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _web_conn(factory, url, pid=None, **cfg):
    return factory.connections.create(kind="web_app", name=cfg.pop("name", "fleet"), project_id=pid,
                                      created_by="admin", secret="S3cret!Legacy",
                                      config={"base_url": url, "executable_path": CHROME, "username": "tester",
                                              **cfg})


def test_agents_unavailable_until_connection_configured(factory):
    ok, missing = factory.catalog.availability("playwright_automation")
    assert not ok and missing == ["browser_automation"]
    assert factory.catalog.availability("tfs_management") == (False, ["tfs"])
    factory.connections.create(kind="tfs", name="tfs", created_by="admin", secret="pat",
                               config={"collection_url": "https://tfs.local/tfs/DefaultCollection", "project": "Fleet"})
    assert factory.catalog.availability("tfs_management") == (True, [])
    assert "tfs_query_work_items" in factory.catalog.agents["tfs_management"]["tools"]


def test_connection_validation_and_secret_never_listed(factory):
    with pytest.raises(ConnectionError_):
        factory.connections.create(kind="web_app", name="x", created_by="a", config={"base_url": "file:///etc"})
    with pytest.raises(ConnectionError_):
        factory.connections.create(kind="tfs", name="x", created_by="a", config={"collection_url": "https://t"})
    cid = factory.connections.create(kind="web_app", name="prod", created_by="a", secret="pw",
                                     config={"base_url": "https://legacy.local", "environment": "production"})
    c = factory.connections.get(cid)
    assert c["has_secret"] and "pw" not in json.dumps(c)
    assert c["config"]["allow_interaction"] is False  # production defaults to read-only


@needs_browser
def test_discovery_agent_explores_real_app_and_blocks_other_hosts(factory, fake_server, legacy_app):
    o = factory.orchestrator
    pid = o.create_project(name="Legacy", created_by="admin", automation_mode="fully_automatic")
    _web_conn(factory, legacy_app, pid)
    fake_server.replies = [
        act("browser_open", url="/"),
        act("browser_fill_secret", selector="#u", field="username"),
        act("browser_fill_secret", selector="#p", field="password"),
        act("browser_click", selector='[data-testid="signin"]'),
        act("browser_screenshot", name="trip-screen"),
        act("browser_open", url="http://exfil.example.com/steal"),
        act("finish", summary="Trip screen has Region and Depot lookups"),
    ]
    tid = o.create_task(project_id=pid, title="Discover trip screen", agent_id="legacy_discovery", created_by="admin")
    assert o.run_once() == "succeeded", o.task(tid)
    obs = [e["data"] for e in o.events(tid) if e["kind"] == "observation"]
    text = "\n".join(json.dumps(d) for d in obs)
    assert "Fleet Management - Sign in" in text and "Blocked requests to non-allowed hosts" in text
    assert "Trip Planning" in text and "#depot" in text and "required" in text
    assert "S3cret!Legacy" not in text  # the password never reaches the model or the events
    assert "is not allowed for connection" in text  # navigation to another host refused
    assert LegacyApp.logins[-1] == "tester"
    assert (o.workspace(pid) / f".aai/screens/task-{tid}/trip-screen.png").stat().st_size > 1000
    # read-only analyst could not export a script (write tool)
    assert factory.registry.get("browser_export_script").mode == "write"


@needs_browser
def test_automation_agent_records_script_that_replays(factory, fake_server, legacy_app):
    o = factory.orchestrator
    pid = o.create_project(name="Auto", created_by="admin", automation_mode="fully_automatic")
    _web_conn(factory, legacy_app, pid)
    fake_server.replies = [
        act("browser_open"),
        act("browser_fill_secret", selector="#u", field="username"),
        act("browser_fill_secret", selector="#p", field="password"),
        act("browser_click", selector='[data-testid="signin"]'),
        act("browser_select", selector="#region", label="South"),
        act("browser_export_script", path="tests/e2e/test_trip_login.py", expect_texts=["Trip Planning"]),
        act("finish", summary="Recorded login + trip screen script"),
    ]
    tid = o.create_task(project_id=pid, title="Automate login", agent_id="playwright_automation", created_by="admin")
    assert o.run_once() == "succeeded", o.task(tid)
    script = (o.workspace(pid) / "tests/e2e/test_trip_login.py").read_text()
    assert "S3cret!Legacy" not in script and 'os.environ["AAI_FLEET_PASSWORD"]' in script
    env = {**os.environ, "AAI_FLEET_PASSWORD": "S3cret!Legacy", "AAI_BROWSER_EXECUTABLE": CHROME, "AAI_HEADLESS": "1"}
    run = subprocess.run([sys.executable, str(o.workspace(pid) / "tests/e2e/test_trip_login.py")], env=env,
                         capture_output=True, text=True, timeout=120)
    assert run.returncode == 0 and "PLAYBACK OK" in run.stdout, run.stderr
    bad = subprocess.run([sys.executable, str(o.workspace(pid) / "tests/e2e/test_trip_login.py")],
                         env={**env, "AAI_FLEET_PASSWORD": "wrong"}, capture_output=True, text=True, timeout=120)
    assert bad.returncode != 0  # a failed login makes the replay fail, it is not faked


@needs_browser
def test_production_connection_blocks_interaction(factory, fake_server, legacy_app):
    o = factory.orchestrator
    pid = o.create_project(name="Prod", created_by="admin", automation_mode="fully_automatic")
    _web_conn(factory, legacy_app, pid, environment="production")
    fake_server.replies = [act("browser_open"), act("browser_click", selector='[data-testid="signin"]'),
                           act("finish", summary="done")]
    tid = o.create_task(project_id=pid, title="Look", agent_id="legacy_discovery", created_by="admin")
    o.run_once()
    text = json.dumps([e["data"] for e in o.events(tid)])
    assert "read-only: clicking and typing are disabled" in text
    assert LegacyApp.logins == [] or LegacyApp.logins[-1] != "prod"


@needs_browser
def test_web_app_connection_test_reports_real_status(factory, legacy_app):
    cid = _web_conn(factory, legacy_app)
    ok, msg = factory.connections.test(cid, actor="admin")
    assert ok and "Fleet Legacy" in msg
    bad = _web_conn(factory, "http://127.0.0.1:9", name="down")
    ok, msg = factory.connections.test(bad, actor="admin")
    assert not ok and factory.connections.get(bad)["last_test_ok"] == 0


# --------------------------------------------------------------------------- TFS
class FakeTfs:
    """Implements the TFS REST endpoints the adapter uses, checking auth, api-version and payloads."""

    def __init__(self, pat="pat-123"):
        self.auth = "Basic " + base64.b64encode(f":{pat}".encode()).decode()
        self.items = {101: {"System.WorkItemType": "User Story", "System.Title": "Driver eligibility",
                            "System.State": "Active", "System.AssignedTo": {"displayName": "Huda"},
                            "Microsoft.VSTS.Common.AcceptanceCriteria": "Medical clearance required"}}
        self.calls = []
        self.ops = []
        self.plans = []
        self.suites = []
        self.fields: dict[str, list[str]] = {}  # type -> its fields; a type not listed: the server does not say
        self.links: list[tuple[int, str, int]] = []
        self.types = ["Epic", "Feature", "User Story", "Test Case", "Acceptance Criteria", "Bug", "Task"]
        self.members: dict[int, list[int]] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path))
        if request.headers.get("authorization") != self.auth:
            return httpx.Response(401)
        path = request.url.path
        if "/_apis/test/" in path or "/_apis/testplan/" in path:
            return self.test_management(request, path)
        assert request.url.params.get("api-version") == "5.0"
        if path.endswith("/_apis/projects/Fleet"):
            return httpx.Response(200, json={"id": "p-1", "name": "Fleet"})
        if path.endswith("/Fleet/_apis/wit/wiql"):
            assert "SELECT" in json.loads(request.content)["query"]
            return httpx.Response(200, json={"workItems": [{"id": i} for i in self.items]})
        if path.endswith("/Fleet/_apis/wit/workitemtypes"):
            return httpx.Response(200, json={"value": [
                {"name": n, **({"fields": [{"referenceName": x} for x in self.fields[n]]} if n in self.fields else {})}
                for n in self.types]})
        if path.endswith("/_apis/wit/workitems") and request.method == "GET":
            ids = [int(i) for i in request.url.params["ids"].split(",")]
            return httpx.Response(200, json={"value": [{"id": i, "fields": self.items[i]} for i in ids if i in self.items]})
        if "/_apis/wit/workitems/$" in path and request.method == "PATCH":
            assert request.headers["content-type"] == "application/json-patch+json"
            ops = json.loads(request.content)
            kind = path.rsplit("$", 1)[1]
            if kind not in self.types:
                return httpx.Response(404, json={"message": f"VS402323: Work item type {kind} does not exist in project"})
            self.ops.append(ops)
            new_id = max(self.items) + 1
            self.items[new_id] = {"System.WorkItemType": path.rsplit("$", 1)[1],
                                  **{o["path"].split("/")[-1]: o["value"] for o in ops if o["path"].startswith("/fields")}}
            return httpx.Response(200, json={"id": new_id, "rev": 1, "url": f"https://tfs/{new_id}"})
        if "/_apis/wit/workitems/" in path and request.method == "PATCH":
            for o in json.loads(request.content):
                if o["path"] == "/relations/-":
                    self.links.append((int(path.rsplit("/", 1)[1]), o["value"]["rel"],
                                       int(o["value"]["url"].rsplit("/", 1)[1])))
            return httpx.Response(200, json={"id": int(path.rsplit("/", 1)[1]), "rev": 2})
        return httpx.Response(404, json={"message": "not found"})

    def test_management(self, request: httpx.Request, path: str) -> httpx.Response:
        """The legacy Test Plans API ("test" family, api-version 5.0) as TFS 2018/2019 serve it, with state."""
        if "/_apis/test/" not in path or request.url.params.get("api-version") != "5.0":
            return httpx.Response(404, json={"message": "not found"})  # other families/versions: the client probes on
        route = path.split("/_apis/test/", 1)[1].lower().split("/")
        if request.method == "GET":
            if route == ["plans"]:
                return httpx.Response(200, json={"value": [{"id": 501 + i, "name": b["name"], "rootSuite": {"id": 900}}
                                                           for i, b in enumerate(self.plans)]})
            if route[2:] == ["suites"]:
                return httpx.Response(200, json={"value": [{"id": 901 + i, "name": s["name"], "parent": {"id": s["parent"]},
                                                            "suiteType": s["suiteType"]}
                                                           for i, s in enumerate(self.suites)]})
            if route[-1] == "testcases":
                return httpx.Response(200, json={"value": [{"testCase": {"id": i}}
                                                           for i in self.members.get(int(route[3]), [])]})
        elif request.method == "POST":
            if route == ["plans"]:
                self.plans.append(json.loads(request.content))
                return httpx.Response(200, json={"id": 500 + len(self.plans), "rootSuite": {"id": 900}})
            if route[2] == "suites" and len(route) == 4:
                self.suites.append({"parent": int(route[3]), **json.loads(request.content)})
                return httpx.Response(200, json={"value": [{"id": 900 + len(self.suites)}]})
            if route[-2] == "testcases":
                self.members.setdefault(int(route[3]), []).extend(int(i) for i in route[-1].split(","))
                return httpx.Response(200, json={"value": []})
        return httpx.Response(404, json={"message": "not found"})


TFS_CFG = {"collection_url": "https://tfs.local/tfs/DefaultCollection", "project": "Fleet"}


def test_tfs_client_reads_and_reports_auth_errors():
    fake = FakeTfs()
    t = httpx.MockTransport(fake.handler)
    assert tfs_adapter.tester(TFS_CFG, "pat-123", transport=t) == (True, "Connected to project 'Fleet' (id p-1)")
    ok, msg = tfs_adapter.tester(TFS_CFG, "wrong", transport=t)
    assert not ok and "HTTP 401" in msg
    c = tfs_adapter.TfsClient(TFS_CFG, "pat-123", transport=t)
    items = c.query("SELECT [System.Id] FROM WorkItems")
    assert items[0]["title"] == "Driver eligibility" and items[0]["assigned_to"] == "Huda"


def test_tfs_agent_reads_and_writes_only_when_allowed(factory, fake_server):
    fake = FakeTfs()
    factory.orchestrator.services["tfs_transport"] = httpx.MockTransport(fake.handler)
    o = factory.orchestrator
    pid = o.create_project(name="T", created_by="admin", automation_mode="fully_automatic")
    cid = factory.connections.create(kind="tfs", name="tfs", project_id=pid, created_by="admin", secret="pat-123",
                                     config=TFS_CFG)
    fake_server.replies = [act("tfs_query_work_items", wiql="SELECT [System.Id] FROM WorkItems"),
                           act("tfs_create_work_item", type="Task", title="Implement eligibility"),
                           act("finish", summary="read 1 item")]
    tid = o.create_task(project_id=pid, title="Sync", agent_id="tfs_management", created_by="admin")
    assert o.run_once() == "succeeded"
    text = json.dumps([e["data"] for e in o.events(tid)])
    assert "#101 [User Story] Driver eligibility" in text and "Medical clearance required" in text
    assert "is read-only (allow_write is off)" in text and len(fake.items) == 1
    factory.connections.update(cid, actor="admin", config={**TFS_CFG, "allow_write": True})
    fake_server.replies = [act("tfs_create_work_item", type="Task", title="Implement eligibility", parent_id=101),
                           act("tfs_add_comment", id=101, text="Task created by AAI"),
                           act("finish", summary="created")]
    tid = o.create_task(project_id=pid, title="Create", agent_id="tfs_management", created_by="admin")
    assert o.run_once() == "succeeded"
    assert fake.items[102]["System.Title"] == "Implement eligibility"
    assert {"tfs.create_work_item", "tfs.add_comment"} <= {e["action"] for e in factory.audit.list(limit=100)}
