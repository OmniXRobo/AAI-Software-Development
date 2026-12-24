"""The "Fully automated (no approvals)" mode, and the check for a story breakdown that is too thin."""

import json

import pytest
from fastapi.testclient import TestClient
from test_api import login
from test_pipeline import (PYN, STORIES, Model, act, approve, drive, env, server, stage, status,  # noqa: F401
                           tone_voice)

from aai.approvals.engine import ApprovalError
from aai.pipeline import breakdown
from aai.web.server import create_app


@pytest.fixture
def python_stack(factory):
    """The test application is no real web application: it is checked by its own check.py."""
    factory.pipelines._own_technology = lambda p: ({"id": "custom", "label": "Python test stack", "language": "python",
                                                    "verify": [[PYN, "check.py"]]}, "the project's programming language")


def start(f, pid, **kw):
    return f.pipelines.start(project_id=pid, request="Create transport software in Python for trips.",
                             created_by="admin", options={"performance": {"requests": 20, "concurrency": 2}}, **kw)


def test_no_approval_is_asked_until_production_and_every_one_is_recorded(factory, fake_server, env, python_stack):  # noqa: F811
    users, fake, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Model()
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    mails = []
    f.approvals.listeners.append(mails.append)
    p = start(f, pid)
    drive(f)
    st = status(f, p)
    waiting = [k for k, v in st.items() if v == "waiting"]
    assert waiting == ["approve_production"], [(s["key"], s["status"], s["message"]) for s in P.get(p)["stages"]]
    assert "python" in stage(f, p, "technology")["message"].lower() and "automatically" in stage(f, p, "technology")["message"]
    for key in ("approve_requirements", "approve_stories", "approve_tests", "approve_design", "approve_test_deploy"):
        a = f.approvals.get(stage(f, p, key)["approval_id"])
        assert a["status"] == "approved" and a["automatic"]["by"] == "po" and a["decisions"] == []  # nobody's decision
        assert "No person reviewed it" in stage(f, p, key)["message"]
    assert "Nobody tested the application by hand" in stage(f, p, "manual_testing")["message"]
    assert len(mails) == 1  # only the production release is waiting for somebody
    log = f.audit.list(limit=500)
    assert sum(e["action"] == "approval.automatic" for e in log) == 5
    assert sum(e["action"] == "pipeline.confirm_automatic" for e in log) == 2 and f.audit.verify()["ok"]
    # production still belongs to the release manager
    approve(f, p, "approve_production", users["release_manager"])
    assert P.get(p)["status"] == "completed"
    assert stage(f, p, "approve_production")["message"] == "Approved"


def test_the_permission_of_1_2_0_to_release_without_asking_has_ended(factory, fake_server, env, python_stack):  # noqa: F811
    """Owner's decision of 24 December 2026: a person approves production, also where the old option was already on."""
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Model()
    mode = f.approvals.autopilot
    mode.set(pid, "autopilot", user=users["product_owner"])
    f.db.execute("UPDATE system_state SET value=? WHERE key=?",
                 (json.dumps({"by": "po", "live_by": "rm", "at": "2026-12-24"}), f"autopilot:{pid}"))
    assert mode.covers(pid, "production_release") is None and mode.covers(pid, "operations") is None
    assert mode.end_live_permission() == 1 and mode.end_live_permission() == 0
    assert any(e["action"] == "project.production_asks_again" for e in f.audit.list(limit=20))
    p = start(f, pid)
    drive(f)
    row = stage(f, p, "approve_production")
    assert row["status"] == "waiting" and mode.state(pid)["on"]
    # A release that 1.2.0 had already approved by itself, but not deployed yet, goes to a person.
    f.db.execute("UPDATE approvals SET status='approved', policy=? WHERE id=?",
                 (json.dumps({"type": "any", "automatic": {"by": "rm"}}), row["approval_id"]))
    drive(f)
    again = stage(f, p, "approve_production")
    assert again["status"] == "waiting" and again["approval_id"] != row["approval_id"]
    assert status(f, p)["deploy_production"] == "pending"
    with pytest.raises(ApprovalError):
        f.approvals.require_approved(row["approval_id"], f.approvals.get(row["approval_id"])["artifact_hash"],
                                     "production_release")
    approve(f, p, "approve_production", users["release_manager"])
    assert P.get(p)["status"] == "completed"


def test_the_mode_ends_with_the_account_of_the_person_who_allowed_it(factory, env):  # noqa: F811
    users, _, pid = env
    mode = factory.approvals.autopilot
    mode.set(pid, "autopilot", user=users["product_owner"])
    factory.users.update(users["product_owner"].id, active=False)
    assert mode.state(pid)["on"] is False and mode.covers(pid, "requirements") is None


def test_switching_it_on_moves_a_waiting_pipeline_and_off_asks_again(factory, fake_server, env, python_stack):  # noqa: F811
    users, _, pid = env
    f = factory
    fake_server.replies = Model()
    p = start(f, pid)
    drive(f)
    assert status(f, p)["approve_requirements"] == "waiting"
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "dev", "Dev3loper!Pass")
        assert c.post(f"/api/projects/{pid}/automation", json={"mode": "autopilot"}).status_code == 400
        assert c.post("/api/projects", json={"name": "X", "automation_mode": "autopilot"}).status_code == 403
        login(c, "po", "Pr0duct!Owner26")
        r = c.post(f"/api/projects/{pid}/automation", json={"mode": "autopilot"})
        assert r.status_code == 200 and r.json()["approved_now"] == 1, r.text
        assert c.get(f"/api/projects/{pid}").json()["autopilot"]["by"] == "po"
        assert c.post(f"/api/projects/{pid}/automation", json={"mode": "autopilot", "production": True}).status_code == 400
        assert c.post(f"/api/projects/{pid}/automation", json={"mode": "nonsense"}).status_code == 400
        f.pipelines.advance_all()
        assert status(f, p)["approve_requirements"] == "succeeded"
        assert c.post(f"/api/projects/{pid}/automation", json={"mode": "fully_automatic"}).status_code == 200
    drive(f)
    assert status(f, p)["approve_stories"] == "waiting"


def test_a_failed_row_is_tried_again_and_tfs_is_skipped_but_failures_are_not_hidden(factory, fake_server, env,  # noqa: F811
                                                                                   python_stack):
    users, fake, pid = env
    f, P = factory, factory.pipelines
    fake.types = ["Epic", "Task"]  # TFS refuses the stories every time
    model = Model()
    model.review = "VERDICT: FAIL\ntrip.py: the clearance rule is wrong."
    fake_server.replies = model
    f.approvals.autopilot.set(pid, "autopilot", user=users["administrator"])
    p = start(f, pid)
    for _ in range(12):  # the service calls this every few seconds; one step may only skip a row
        drive(f)
    st = status(f, p)
    assert st["tfs_stories"] == "skipped" and "Create in TFS now" in stage(f, p, "tfs_stories")["message"]
    assert st["code_review"] == "failed" and st["security_scan"] == "pending"  # a failed review is never overridden
    assert P.get(p)["status"] == "needs_attention"
    assert P.get(p)["context"]["autopilot_retries"]["code_review"] == P.AUTOPILOT_RETRIES
    before = P.get(p)["cycle"]
    drive(f)
    assert P.get(p)["cycle"] == before  # it stopped: no endless retries


def test_technology_follows_the_request_then_the_project(factory, env):  # noqa: F811
    _, _, pid = env
    own = factory.pipelines._own_technology
    ask = lambda text: own({"project_id": pid, "request": text})[0]["id"]  # noqa: E731
    assert ask("A web application in C# for trips") == "dotnet" and ask("Use Spring Boot") == "java"
    assert ask("Trips") == "java"  # nothing named: AAI's default
    for language, option in (("php", "php"), ("typescript", "node"), ("other", "java")):
        factory.db.execute("UPDATE projects SET technology=? WHERE id=?", (json.dumps({"language": language}), pid))
        assert ask("Trips") == option


REQ = """# Dubai public transport

## Purpose
Move people.

## Modules and screens
### Trip planning
### Driver roster
### Vehicle maintenance
- **Workshop orders**: open and close
### Fare collection

## Non-functional requirements
### Performance targets
- FR-900 fast

## Functional requirements
- FR-001 Passenger complaints. Record a complaint.
- FR-002: Depot fuel stock; count it
"""


def test_breakdown_check_names_the_areas_without_a_story():
    named = breakdown.areas(REQ)
    assert named == ["Trip planning", "Driver roster", "Vehicle maintenance", "Workshop orders", "Fare collection",
                     "Passenger complaints", "Depot fuel stock"]
    thin = breakdown.check("Build a complete Dubai public transport management system", REQ, STORIES)
    assert "Only 2 user stories" in thin["message"] and "Fare collection" in thin["missing"]
    assert "Trip planning" not in thin["missing"]
    full = [{"id": str(i), "title": a, "epic": "Ops", "feature": a} for i, a in enumerate(named)]
    assert breakdown.check("Build a complete management system", REQ, full) is None
    assert breakdown.check("Small trip form", "# Trips\n\nOne form.", STORIES[:1]) is None


def test_a_thin_breakdown_goes_back_to_the_agent_and_warns_the_approver(factory, fake_server, env):  # noqa: F811
    users, _, pid = env
    model = Model()
    base = model.scripts
    model.scripts = lambda task="": {**base(task), "Write the complete requirements": [
        act("save_artifact", kind="requirements", content=REQ), act("finish", summary="spec")]}
    fake_server.replies = model
    p = factory.pipelines.start(project_id=pid, request="A complete public transport management system",
                                created_by="admin")
    drive(factory)
    approve(factory, p, "approve_requirements", users["business_analyst"])
    row = stage(factory, p, "user_stories")
    reasons = [e["data"]["reason"] for e in factory.orchestrator.events(row["task_id"]) if e["kind"] == "finish_refused"]
    assert reasons and "Fare collection" in reasons[0]
    assert row["status"] == "succeeded" and row["message"].startswith("CHECK THIS: Only 2 user stories")
    waiting = stage(factory, p, "approve_stories")
    assert waiting["status"] == "waiting" and "CHECK THIS FIRST" in waiting["message"]
    assert json.loads(json.dumps(row["evidence"]["thin_breakdown"]))["stories"] == 2
