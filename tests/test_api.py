import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aai.web.server import create_app
from conftest import act

PY = Path(sys.executable).name


@pytest.fixture
def client(factory):
    factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"], projects=["*"])
    factory.users.create("dev", "Dev3loper!Pass", roles=["developer"])
    factory.users.create("viewer", "V1ewer!OnlyPass", roles=["viewer"])
    factory.users.create("ba", "Bus1ness!Analyst", roles=["business_analyst"])
    app = create_app(factory, start_workers=False)
    with TestClient(app) as c:
        yield c


def login(c, user, pw):
    r = c.post("/api/auth/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf"]
    return r.json()


def test_requires_login_and_security_headers(client):
    r = client.get("/api/dashboard")
    assert r.status_code == 401
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert client.get("/api/health").json()["setup_required"] is False
    assert client.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401


def test_csrf_required_for_writes(client):
    login(client, "admin", "Adm1n!Passw0rd")
    token = client.headers.pop("X-CSRF-Token")
    assert client.post("/api/projects", json={"name": "X"}).status_code == 403
    client.headers["X-CSRF-Token"] = token
    assert client.post("/api/projects", json={"name": "X"}).status_code == 200


def test_cookie_flags(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "Adm1n!Passw0rd"})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_end_to_end_task_via_api(client, factory, fake_server):
    login(client, "admin", "Adm1n!Passw0rd")
    p = client.post("/api/projects", json={"name": "Trips", "automation_mode": "fully_automatic",
                                           "technology": {"language": "python"}}).json()
    fake_server.replies = [act("write_file", path="trip.py", content="def ok():\n    return True\n"),
                           act("finish", summary="done")]
    t = client.post("/api/tasks", json={"project_id": p["id"], "title": "Add trip", "agent_id": "backend_development",
                                        "verify_commands": [[PY, "-c", "import trip; assert trip.ok()"]]}).json()
    assert t["status"] == "queued"
    factory.orchestrator.run_until_idle()
    t2 = client.get(f"/api/tasks/{t['id']}").json()
    assert t2["status"] == "succeeded" and t2["result"]["verified"] is True
    events = client.get(f"/api/tasks/{t['id']}/events").json()
    assert any(e["kind"] == "verification" for e in events)
    d = client.get("/api/dashboard").json()
    assert d["tasks_by_status"]["succeeded"] == 1 and d["data_label"] == "live" and d["audit_chain"]["ok"]
    idx = client.post(f"/api/projects/{p['id']}/index").json()
    assert idx["indexed"] == 1
    assert client.get(f"/api/projects/{p['id']}/search", params={"q": "ok"}).json()[0]["path"] == "trip.py"


def test_project_isolation(client):
    login(client, "admin", "Adm1n!Passw0rd")
    pid = client.post("/api/projects", json={"name": "Secret"}).json()["id"]
    client.cookies.clear()
    login(client, "dev", "Dev3loper!Pass")
    assert client.get(f"/api/projects/{pid}").status_code == 403
    assert client.get("/api/projects").json() == []
    assert client.post("/api/tasks", json={"project_id": pid, "title": "x", "agent_id": "autonomous_coding"}
                       ).status_code == 403


def test_viewer_cannot_act(client):
    login(client, "viewer", "V1ewer!OnlyPass")
    assert client.get("/api/dashboard").status_code == 200
    assert client.post("/api/projects", json={"name": "Nope"}).status_code == 403
    assert client.get("/api/users").status_code == 403
    assert client.get("/api/audit").status_code == 403


def test_approval_flow_via_api(client, factory):
    login(client, "admin", "Adm1n!Passw0rd")
    pid = client.post("/api/projects", json={"name": "Semi", "automation_mode": "semi_automatic"}).json()["id"]
    factory.users.update(factory.db.one("SELECT id FROM users WHERE username='ba'")["id"], projects=[pid])
    t = client.post("/api/tasks", json={"project_id": pid, "title": "BRD", "agent_id": "business_requirements"}).json()
    assert t["status"] == "waiting_approval"
    a = client.get(f"/api/approvals/{t['approval_id']}").json()
    # admin is not an approver for business stages
    r = client.post(f"/api/approvals/{a['id']}/decide", json={"decision": "approve", "artifact_sha": a["artifact_hash"]})
    assert r.status_code == 400
    client.cookies.clear()
    login(client, "ba", "Bus1ness!Analyst")
    r = client.post(f"/api/approvals/{a['id']}/decide", json={"decision": "approve", "artifact_sha": "0" * 64})
    assert r.status_code == 400 and "changed" in r.json()["message"]
    r = client.post(f"/api/approvals/{a['id']}/decide", json={"decision": "approve", "artifact_sha": a["artifact_hash"]})
    assert r.json()["status"] == "approved"
    assert client.get(f"/api/tasks/{t['id']}").json()["status"] == "queued"


def test_settings_reject_secrets_and_llm_update(client):
    login(client, "admin", "Adm1n!Passw0rd")
    r = client.patch("/api/settings", json={"smtp": {"password": "x"}})
    assert r.status_code == 400
    cfg = client.get("/api/llm").json()["config"]
    cfg["models"][0]["model"] = "glm-4-coder"
    assert client.put("/api/llm", json=cfg).status_code == 200
    assert client.get("/api/llm").json()["config"]["models"][0]["model"] == "glm-4-coder"
    bad = dict(cfg, routes={"default": ["nope"]})
    assert client.put("/api/llm", json=bad).status_code == 400


def test_user_management_and_forced_password_change(client):
    login(client, "admin", "Adm1n!Passw0rd")
    r = client.post("/api/users", json={"username": "qa1", "password": "Qa!Engineer2026", "roles": ["qa_engineer"]})
    assert r.status_code == 200
    client.cookies.clear()
    login(client, "qa1", "Qa!Engineer2026")
    assert client.get("/api/dashboard").status_code == 403  # must change temporary password first
    assert client.post("/api/auth/password", json={"current_password": "Qa!Engineer2026",
                                                   "new_password": "N3w!SecurePass"}).status_code == 200


def test_static_ui_served_and_testids_unique(client):
    r = client.get("/")
    assert r.status_code == 200 and "AAI Software Development" in r.text
    import re
    ids = re.findall(r'data-testid="([^"]+)"', r.text)
    assert len(ids) == len(set(ids))
    assert client.get("/static/app.js").status_code == 200
    assert "cdn" not in r.text.lower() and "https://" not in r.text


def test_kill_switch_and_backup(client, factory):
    login(client, "admin", "Adm1n!Passw0rd")
    assert client.post("/api/system/kill-switch", json={"on": True}).json()["kill_switch"] is True
    assert factory.orchestrator.kill_switch()
    b = client.post("/api/system/backup").json()
    assert b["verification"]["ok"] is True


def test_schedules_api(client, factory):
    login(client, "admin", "Adm1n!Passw0rd")
    p = client.post("/api/projects", json={"name": "Sched", "automation_mode": "fully_automatic"}).json()
    bad = client.post("/api/schedules", json={"project_id": p["id"], "name": "x", "interval_minutes": 1,
                                              "template": {"title": "t", "agent_id": "code_review"}})
    assert bad.status_code == 422
    s = client.post("/api/schedules", json={"project_id": p["id"], "name": "Nightly", "interval_minutes": 1440,
                                            "template": {"title": "Review", "agent_id": "code_review"}}).json()
    assert s["enabled"] is True and s["interval_minutes"] == 1440
    assert [x["id"] for x in client.get(f"/api/schedules?project_id={p['id']}").json()] == [s["id"]]
    assert client.post(f"/api/schedules/{s['id']}/enabled", json={"enabled": False}).json()["enabled"] is False
    # viewer cannot create
    client.post("/api/auth/logout")
    login(client, "viewer", "V1ewer!OnlyPass")
    r = client.post("/api/schedules", json={"project_id": p["id"], "name": "n", "interval_minutes": 60,
                                            "template": {"title": "t", "agent_id": "code_review"}})
    assert r.status_code == 403


def test_connections_api_hides_secrets_and_checks_permission(client, factory):
    login(client, "admin", "Adm1n!Passw0rd")
    r = client.post("/api/connections", json={"kind": "tfs", "name": "main-tfs", "secret": "pat-SECRET-1",
                                              "config": {"collection_url": "https://tfs.local/tfs/Default",
                                                         "project": "Fleet"}})
    assert r.status_code == 200 and r.json()["has_secret"] is True
    listing = client.get("/api/connections")
    assert "pat-SECRET-1" not in listing.text
    assert listing.json()["adapters"]["tfs"]["available"] is True
    assert client.post("/api/connections", json={"kind": "nope", "name": "x", "config": {}}).status_code == 400
    assert factory.connections.secret(r.json()["id"]) == "pat-SECRET-1"
    client.post("/api/auth/logout")
    login(client, "dev", "Dev3loper!Pass")
    assert client.delete(f"/api/connections/{r.json()['id']}").status_code == 403


def test_pipeline_api_flow_and_roles(client, factory, fake_server):
    import json as _json
    login(client, "admin", "Adm1n!Passw0rd")
    p = client.post("/api/projects", json={"name": "Fleet", "automation_mode": "fully_automatic"}).json()
    fake_server.replies = [act("save_artifact", kind="requirements", content="# Fleet\nTrips, drivers, buses and"
                               " maintenance rules for the transport department."), act("finish", summary="spec")]
    pl = client.post("/api/pipelines", json={"project_id": p["id"], "request": "Create transport software"}).json()
    assert pl["stages"][0]["status"] == "running"
    factory.orchestrator.run_once()
    factory.pipelines.advance_all()
    pl = client.get(f"/api/pipelines/{pl['id']}").json()
    assert [s["status"] for s in pl["stages"][:2]] == ["succeeded", "waiting"]
    assert "technologies" in client.get("/api/pipelines/options").json()
    assert client.post(f"/api/pipelines/{pl['id']}/answer", json={"stage": "requirements", "option_id": "x"}).status_code == 400
    assert client.post(f"/api/pipelines/{pl['id']}/change-requests",
                       json={"title": "x", "prompt": "y"}).status_code == 400  # nothing built yet
    client.post("/api/auth/logout")
    login(client, "viewer", "V1ewer!OnlyPass")
    assert client.post("/api/pipelines", json={"project_id": p["id"], "request": "x"}).status_code == 403
    assert _json.dumps(client.get("/api/pipelines").json())
