"""Production Chatbot Agent tools and the business function registry of the AI Application Operations Agent."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

from aai.harness.policy import Policy
from aai.harness.tools import ToolContext
from aai.operations.registry import OpsError, check_params, validate_function


def _ctx(f, agent_id, pid):
    spec = f.catalog.spec(agent_id)
    ws = f.orchestrator.workspace(pid)
    ws.mkdir(parents=True, exist_ok=True)
    return ToolContext(Policy(ws, spec.tools, read_only=spec.read_only), task_id=9, project_id=pid,
                       services=f.orchestrator.services), ws


def test_production_chatbot_agent(factory, fake_server):
    f = factory
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin")
    assert next(a for a in f.catalog.list() if a["id"] == "production_chatbot")["available"]
    ctx, ws = _ctx(f, "production_chatbot", pid)
    assert "no approved support documentation" in f.registry.execute(ctx, "support_search_docs",
                                                                      {"query": "fuel card"}).output
    (ws / "docs" / "support").mkdir(parents=True)
    (ws / "docs" / "support" / "fuel.md").write_text("# Fuel cards\n\nA lost fuel card is blocked from the Cards"
                                                     " screen with the Block button.\n")
    r = f.registry.execute(ctx, "support_search_docs", {"query": "lost fuel card"})
    assert r.ok and "docs/support/fuel.md" in r.output and "Block button" in r.output
    fake_server.replies = ["NOT_IN_DOCUMENTATION"]
    res = f.support.ask(pid, "How do I change the vehicle odometer reading?", visitor="driver7", audience="public")
    assert not res["answered"]
    r = f.registry.execute(ctx, "support_unanswered", {})
    assert r.ok and "odometer" in r.output and f"conversation {res['conversation_id']}" in r.output
    r = f.registry.execute(ctx, "support_create_ticket", {"summary": "Odometer correction is not documented",
                                                          "conversation_id": res["conversation_id"]})
    assert r.ok and "Ticket #" in r.output
    assert "Odometer correction" in f.registry.execute(ctx, "support_tickets", {}).output
    r = f.registry.execute(ctx, "support_draft_guide", {"title": "Correcting the odometer",
                                                        "content": "Ask the fleet supervisor to correct it."})
    assert r.ok and (ws / "docs/support_drafts/correcting-the-odometer.md").is_file()
    # the draft is not used by the assistant until a person publishes it
    from aai.support.engine import PUBLIC_DOCS, load_chunks
    assert not any("support_drafts" in c["source"] for c in load_chunks(ws, PUBLIC_DOCS))


def test_function_definitions_are_validated():
    ok = validate_function({"name": "trips_of_driver", "connection": "fleet", "path": "/api/drivers/{driver}/trips",
                            "params": {"driver": {"type": "string", "pattern": "[0-9]{1,8}", "required": True}}})
    assert ok["risk"] == "read" and ok["method"] == "GET"
    bad = [
        {"name": "x", "connection": "fleet"},  # name too short
        {"name": "delete_all", "connection": "fleet", "method": "DELETE", "risk": "read"},  # change marked read
        {"name": "go_out", "connection": "fleet", "path": "http://other.host/x"},
        {"name": "undeclared", "connection": "fleet", "path": "/a/{b}"},
        {"name": "shell_in", "kind": "command", "command": ["cmd", "/c", "run {area}"],
         "params": {"area": {"type": "string"}}},
        {"name": "prog_param", "kind": "command", "command": ["{prog}"], "params": {"prog": {"type": "string"}}},
    ]
    for b in bad:
        with pytest.raises(OpsError):
            validate_function(b)
    fn = validate_function({"name": "set_status", "kind": "command", "risk": "change", "command": ["x", "{status}"],
                            "params": {"status": {"type": "string", "enum": ["open", "closed"], "required": True}}})
    with pytest.raises(OpsError):
        check_params(fn, {"status": "deleted"})
    with pytest.raises(OpsError):
        check_params(fn, {"status": "open", "extra": 1})
    with pytest.raises(OpsError):
        check_params(fn, {})


def test_operations_agent_read_and_approved_change(factory, tmp_path):
    f = factory
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin")
    assert next(a for a in f.catalog.list() if a["id"] == "ai_app_operations")["missing_adapters"] == \
        ["business_function_registry"]
    f.connections.create(kind="web_app", name="fleet-app", created_by="admin", secret="api-key-123",
                         config={"base_url": "http://fleet.local/", "environment": "production"})
    seen = []

    def app(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, str(req.url), req.headers.get("authorization"), req.content))
        if req.url.path == "/api/drivers/17/trips":
            return httpx.Response(200, json=[{"trip": 1, "km": 12}])
        if req.url.path == "/api/reports/monthly/2026-11/resend":
            return httpx.Response(202, json={"queued": True, "token": "api-key-123"})
        return httpx.Response(404)
    f.functions.transport = httpx.MockTransport(app)
    f.functions.create(pid, {"name": "driver_trips", "description": "Trips of a driver", "connection": "fleet-app",
                             "path": "/api/drivers/{driver}/trips", "auth": "bearer",
                             "params": {"driver": {"type": "string", "pattern": "[0-9]{1,8}", "required": True}}},
                       actor="admin")
    f.functions.create(pid, {"name": "resend_monthly_report", "risk": "change", "connection": "fleet-app",
                             "method": "POST", "path": "/api/reports/monthly/{month}/resend", "auth": "bearer",
                             "params": {"month": {"type": "string", "pattern": "2[0-9]{3}-[01][0-9]",
                                                  "required": True}}}, actor="admin")
    assert next(a for a in f.catalog.list() if a["id"] == "ai_app_operations")["available"]
    ctx, _ = _ctx(f, "ai_app_operations", pid)
    r = f.registry.execute(ctx, "ops_list_functions", {})
    assert "resend_monthly_report [change - needs approval]" in r.output
    r = f.registry.execute(ctx, "ops_call_function", {"name": "driver_trips", "params": {"driver": "17/../admin"}})
    assert not r.ok and "allowed format" in r.output and seen == []
    r = f.registry.execute(ctx, "ops_call_function", {"name": "driver_trips", "params": {"driver": "17"}})
    assert r.ok and "SUCCEEDED (code 200)" in r.output and seen[0][2] == "Bearer api-key-123"
    # a change: approval first, nothing sent yet
    r = f.registry.execute(ctx, "ops_call_function", {"name": "resend_monthly_report", "params": {"month": "2026-11"}})
    aid = r.data["approval_id"]
    assert r.ok and r.data["status"] == "awaiting_approval" and len(seen) == 1
    r = f.registry.execute(ctx, "ops_call_function", {"name": "resend_monthly_report", "params": {"month": "2026-11"},
                                                      "approval_id": aid})
    assert not r.ok and "No valid approval" in r.output and len(seen) == 1
    po = f.users.create("po1", "Pr0duct!Owner99", roles=["product_owner"], projects=["*"])
    f.approvals.decide(aid, po, "approve", artifact_sha=f.approvals.get(aid)["artifact_hash"])
    # the approval covers exactly these parameters
    r = f.registry.execute(ctx, "ops_call_function", {"name": "resend_monthly_report", "params": {"month": "2026-12"},
                                                      "approval_id": aid})
    assert not r.ok and len(seen) == 1
    r = f.registry.execute(ctx, "ops_call_function", {"name": "resend_monthly_report", "params": {"month": "2026-11"},
                                                      "approval_id": aid})
    assert r.ok and "SUCCEEDED (code 202)" in r.output and "api-key-123" not in r.output
    assert seen[1][0] == "POST" and seen[1][1].endswith("/api/reports/monthly/2026-11/resend")
    r = f.registry.execute(ctx, "ops_call_function", {"name": "resend_monthly_report", "params": {"month": "2026-11"},
                                                      "approval_id": aid})
    assert not r.ok and "already used" in r.output and len(seen) == 2
    calls = f.functions.calls(pid)
    assert [c["status"] for c in calls][:3] == ["succeeded", "awaiting_approval", "succeeded"]


def test_command_function_and_api(factory):
    from fastapi.testclient import TestClient

    from aai.web.server import create_app
    from test_api import login
    f = factory
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin")
    ws = f.orchestrator.workspace(pid)
    ws.mkdir(parents=True, exist_ok=True)
    script = "import sys; print('index rebuilt for', sys.argv[1])"
    f.users.create("viewer1", "View!er2026xx", roles=["viewer"], projects=["*"])
    f.users.create("boss", "Adm!nistrat0r26", roles=["administrator"])
    f.users.create("tl", "Tech!Lead20266", roles=["technical_lead"], projects=["*"])
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "viewer1", "View!er2026xx")
        body = {"name": "rebuild_index", "kind": "command", "command": [sys.executable, "-c", script, "{area}"],
                "params": {"area": {"type": "string", "enum": ["north", "south"], "required": True}}}
        assert c.post(f"/api/projects/{pid}/functions", json=body).status_code == 403
        login(c, "boss", "Adm!nistrat0r26")
        assert c.post(f"/api/projects/{pid}/functions", json={**body, "name": "Bad Name"}).status_code == 400
        fid = c.post(f"/api/projects/{pid}/functions", json=body).json()["id"]
        r = c.post(f"/api/functions/{fid}/call", json={"params": {"area": "north"}}).json()
        assert r["status"] == "succeeded" and "index rebuilt for north" in r["output"]
        assert c.post(f"/api/functions/{fid}/call", json={"params": {"area": "east"}}).status_code == 400
        chg = c.post(f"/api/projects/{pid}/functions", json={**body, "name": "rebuild_index_now",
                                                              "risk": "change"}).json()["id"]
        r = c.post(f"/api/functions/{chg}/call", json={"params": {"area": "south"}}).json()
        assert r["status"] == "awaiting_approval"
        detail = c.get(f"/api/approvals/{r['approval_id']}").json()
        assert detail["stage"] == "operations" and detail["artifact"]["parameters"] == {"area": "south"}
        login(c, "tl", "Tech!Lead20266")  # another person approves
        assert c.post(f"/api/approvals/{r['approval_id']}/decide",
                      json={"decision": "approve", "artifact_sha": detail["artifact_hash"]}).json()["status"] == "approved"
        login(c, "boss", "Adm!nistrat0r26")
        r2 = c.post(f"/api/functions/{chg}/call", json={"params": {"area": "south"},
                                                        "approval_id": r["approval_id"]}).json()
        assert r2["status"] == "succeeded"
        assert len(c.get(f"/api/projects/{pid}/functions").json()["calls"]) == 3
