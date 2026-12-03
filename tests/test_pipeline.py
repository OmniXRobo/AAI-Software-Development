"""End-to-end lifecycle pipeline: request → requirements → stories → TFS → test cases → TFS → technology →
UI/UX → development (verified) → review → test deployment → system tests → performance → manual testing →
PO acceptance → production → support, plus fix cycles and change requests.

The model is the scripted test double; TFS is the REST test double; deployment runs a real command and a
real health check / load test against a local HTTP server.
"""

import json
import sys
from pathlib import Path
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from aai.pipeline.engine import PipelineError
from conftest import act
from test_integrations import TFS_CFG, FakeTfs

PY = sys.executable
PYN = Path(sys.executable).name  # verification commands give executables by name

STORIES = [
    {"id": "US-001", "title": "Plan a trip", "as_a": "dispatcher", "i_want": "to create a trip with a bus and driver",
     "so_that": "routes are covered", "acceptance_criteria": ["Driver must have valid medical clearance",
                                                               "Bus must not be in maintenance"], "priority": 1},
    {"id": "US-002", "title": "Search trips", "as_a": "manager", "i_want": "to search trips by date",
     "so_that": "I can review operations", "acceptance_criteria": ["Results filter by date range"]},
]
TESTS = [
    {"id": "TC-001", "story_id": "US-001", "title": "Reject driver without clearance", "type": "functional",
     "steps": [{"action": "Select driver D-7 (clearance expired)", "expected": "Error 'Medical clearance expired'"}],
     "test_data": {"driver": "D-7", "clearance_until": "2026-01-01"}},
    {"id": "TC-002", "story_id": "US-002", "title": "Search by date", "type": "ui",
     "steps": [{"action": "Search 2026-12-01..2026-12-03", "expected": "Only trips in range are listed"}],
     "test_data": [{"trip": "T1", "date": "2026-12-02"}, {"trip": "T2", "date": "2026-11-01"}]},
]


class App(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"<h1>Fleet</h1>")


@pytest.fixture
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), App)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture
def env(factory, server):
    u = factory.users
    users = {r: u.create(n, p, roles=[r]) for r, n, p in [
        ("administrator", "admin", "Adm1n!Passw0rd"), ("business_analyst", "ba", "Bus1ness!Analyst"),
        ("product_owner", "po", "Pr0duct!Owner26"), ("technical_lead", "lead", "Arch!Tect2026x"),
        ("developer", "dev", "Dev3loper!Pass"), ("qa_lead", "qalead", "Qa!Lead2026xx"),
        ("qa_engineer", "tester", "Manual!Qa2026xx"), ("release_manager", "release", "Sh1p!It2026xx")]}
    fake = FakeTfs()
    factory.pipelines.tfs_transport = httpx.MockTransport(fake.handler)
    factory.pipelines.health_attempts = 1
    c = factory.connections
    c.create(kind="tfs", name="tfs", created_by="admin", secret="pat-123", config={**TFS_CFG, "allow_write": True})
    for envname in ("test", "production"):
        c.create(kind="deploy_target", name=f"{envname}-server", created_by="admin",
                 config={"environment": envname, "command": [PY, "-c", f"print('deployed to {envname}')"],
                         "url": server})
    pid = factory.orchestrator.create_project(name="Fleet", created_by="admin", automation_mode="fully_automatic")
    return users, fake, pid


def drive(f, limit=60):
    for _ in range(limit):
        f.pipelines.advance_all()
        if f.orchestrator.run_once() is None:
            f.pipelines.advance_all()
            if f.orchestrator.run_once() is None:
                return


def approve(f, p, key, user):
    stage = next(s for s in f.pipelines.get(p)["stages"] if s["key"] == key)
    assert stage["status"] == "waiting", stage
    a = f.approvals.get(stage["approval_id"])
    f.approvals.decide(a["id"], user, "approve", artifact_sha=a["artifact_hash"])
    drive(f)


def status(f, p):
    return {s["key"]: s["status"] for s in f.pipelines.get(p)["stages"]}


DEV = [act("write_file", path="trip.py", content="def can_assign(clearance_ok):\n    return clearance_ok\n"),
       act("write_file", path="check.py", content="import trip\nassert trip.can_assign(True)\nprint('ok')\n"),
       act("finish", summary="implemented trip rules")]


def first_cycle_replies():
    return [act("save_artifact", kind="requirements", content="# Fleet transport system\n\nTrip planning, drivers,"
                " buses, medical clearance rules, maintenance blocks, reporting."), act("finish", summary="spec"),
            act("save_artifact", kind="user_stories", content=json.dumps(STORIES)), act("finish", summary="stories"),
            act("save_artifact", kind="test_cases", content=json.dumps(TESTS)), act("finish", summary="tests")]


def test_full_lifecycle_to_production(factory, fake_server, env):
    users, fake, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = first_cycle_replies()
    p = P.start(project_id=pid, request="Create transport software for trips, drivers and buses.", created_by="admin",
                options={"performance": {"requests": 40, "concurrency": 4}})
    drive(f)
    assert status(f, p)["approve_requirements"] == "waiting"
    approve(f, p, "approve_requirements", users["business_analyst"])
    approve(f, p, "approve_stories", users["business_analyst"])
    # stories are in TFS with acceptance criteria, before test design approval
    st = status(f, p)
    assert st["tfs_stories"] == "succeeded" and st["approve_tests"] == "waiting"
    story_ops = fake.ops[0]
    assert any(o["path"] == "/fields/Microsoft.VSTS.Common.AcceptanceCriteria" and "medical clearance" in o["value"]
               for o in story_ops)
    with pytest.raises(Exception):  # business analyst cannot approve test cases
        a = f.approvals.get(next(s for s in P.get(p)["stages"] if s["key"] == "approve_tests")["approval_id"])
        f.approvals.decide(a["id"], users["business_analyst"], "approve", artifact_sha=a["artifact_hash"])
    approve(f, p, "approve_tests", users["qa_lead"])
    tc_ops = fake.ops[2]
    steps = next(o["value"] for o in tc_ops if o["path"] == "/fields/Microsoft.VSTS.TCM.Steps")
    assert "Medical clearance expired" in steps and "<steps" in steps
    rel = next(o for o in tc_ops if o["path"] == "/relations/-")
    assert rel["value"]["rel"] == "Microsoft.VSTS.Common.TestedBy-Reverse" and rel["value"]["url"].endswith("/102")
    assert P.get(p)["context"]["tfs"]["test_cases"] == {"TC-001": 104, "TC-002": 105}

    # technology question: only deciders may answer
    assert P.get(p)["status"] == "waiting" and status(f, p)["technology"] == "waiting"
    with pytest.raises(PipelineError):
        P.answer(p, "technology", user=users["developer"], option_id="dotnet")
    fake_server.replies = [act("save_artifact", kind="ui_ux_design", content="# Screens\nTrip planning screen with"
                               " data-testid trip-save, driver lookup, bus lookup; Arabic RTL."), act("finish", summary="ui"),
                           *DEV,
                           act("save_artifact", kind="review_report", content="VERDICT: PASS\nNo blocking issues found in"
                               " trip.py."), act("finish", summary="reviewed")]
    P.answer(p, "technology", user=users["product_owner"], notes="Simple admin UI",
             custom={"label": "Python test stack", "language": "python", "verify": [[PYN, "check.py"]]})
    drive(f)
    st = status(f, p)
    assert st["development"] == "succeeded" and st["code_review"] == "succeeded", [
        (s["key"], s["message"], f.orchestrator.task(s["task_id"]).get("error") if s["task_id"] else None)
        for s in P.get(p)["stages"] if s["status"] not in ("succeeded", "pending")]
    dev = next(s for s in P.get(p)["stages"] if s["key"] == "development")
    assert dev["evidence"]["verification"][0]["exit_code"] == 0
    assert st["approve_test_deploy"] == "waiting"
    fake_server.replies = [act("save_artifact", kind="test_report", content="VERDICT: PASS\nTC-001 PASS (error shown)\nTC-002 PASS (2 rows listed)"),
                           act("finish", summary="tests pass")]
    approve(f, p, "approve_test_deploy", users["technical_lead"])
    st = status(f, p)
    assert st["deploy_test"] == "succeeded" and st["system_test"] == "succeeded" and st["performance"] == "succeeded", [
        (s["key"], s["message"], s["evidence"]) for s in P.get(p)["stages"] if s["status"] not in ("succeeded", "pending")]
    perf = next(s for s in P.get(p)["stages"] if s["key"] == "performance")["evidence"]
    assert perf["requests"] == 40 and perf["error_rate"] == 0
    deploy_ev = next(s for s in P.get(p)["stages"] if s["key"] == "deploy_test")["evidence"]
    assert deploy_ev["exit_code"] == 0 and "deployed to test" in deploy_ev["output"]

    with pytest.raises(PipelineError):  # developers cannot sign off manual testing
        P.confirm(p, "manual_testing", user=users["developer"], ok=True)
    P.confirm(p, "manual_testing", user=users["qa_engineer"], ok=True, note="Smoke-tested trip screen")
    P.confirm(p, "po_acceptance", user=users["product_owner"], ok=True)
    drive(f)
    assert status(f, p)["approve_production"] == "waiting"
    fake_server.replies = [act("save_artifact", kind="support_runbook", content="# Support\nMonitor /health; FAQ:"
                               " how to reset a trip."), act("finish", summary="runbook")]
    approve(f, p, "approve_production", users["release_manager"])
    pl = P.get(p)
    assert pl["status"] == "completed", status(f, p)
    assert pl["context"]["deployments"]["production"]["url"]
    actions = {e["action"] for e in f.audit.list(limit=500)}
    assert {"pipeline.start", "tfs.sync_user_stories", "tfs.sync_test_cases", "deploy.test", "deploy.production",
            "pipeline.answer", "pipeline.confirm", "pipeline.completed"} <= actions
    assert f.audit.verify()["ok"]

    # ---- change request after release: impact analysis -> developer approval -> rebuild + retest everything
    cid = P.create_change_request(p, title="Add trip cancellation", prompt="Dispatchers must cancel trips with a reason.",
                                  user=users["product_owner"])
    fake_server.replies = [act("save_artifact", kind="impact_analysis", content="# Impact\nAffects trip.py, trip screen,"
                               " US-001, TC-001. Add cancel(reason)."), act("finish", summary="impact")]
    drive(f)
    cr = P.change_requests(pipeline_id=p)[0]
    assert cr["status"] == "awaiting_approval"
    a = f.approvals.get(cr["approval_id"])
    with pytest.raises(Exception):  # the product owner who raised it is not a change-request approver
        f.approvals.decide(a["id"], users["product_owner"], "approve", artifact_sha=a["artifact_hash"])
    fake_server.replies = [
        act("write_file", path="trip.py", content="def can_assign(clearance_ok):\n    return clearance_ok\n\n\n"
            "def cancel(reason):\n    return bool(reason)\n"),
        act("finish", summary="cancel added"),
        act("save_artifact", kind="review_report", content="VERDICT: PASS\ncancel() reviewed."), act("finish", summary="ok")]
    f.approvals.decide(a["id"], users["developer"], "approve", artifact_sha=a["artifact_hash"])
    drive(f)
    pl = P.get(p)
    assert P.change_requests(pipeline_id=p)[0]["status"] == "implementing" and pl["status"] == "waiting"
    dev_task = f.orchestrator.task(next(s for s in pl["stages"] if s["key"] == "development")["task_id"])
    assert "CR-1: Add trip cancellation" in dev_task["instructions"]
    # source changed -> a new test-deployment approval is required, and everything is retested
    assert status(f, p)["approve_test_deploy"] == "waiting"
    assert pl["context"]["history"], "previous results are kept"


def test_failed_system_test_goes_back_to_development_with_details(factory, fake_server, env):
    users, fake, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = first_cycle_replies()
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    drive(f)
    for key, who in (("approve_requirements", "business_analyst"), ("approve_stories", "business_analyst"),
                     ("approve_tests", "qa_lead")):
        approve(f, p, key, users[who])
    fake_server.replies = [act("save_artifact", kind="ui_ux_design", content="# UI\nscreens with data-testid values"
                               " for every control."), act("finish", summary="ui"), *DEV,
                           act("save_artifact", kind="review_report", content="VERDICT: PASS\nNo issues found in trip.py or check.py."), act("finish", summary="ok")]
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "check.py"]]})
    drive(f)
    fake_server.replies = [act("save_artifact", kind="test_report", content="VERDICT: FAIL\nTC-001 FAIL: driver with"
                               " expired clearance was accepted"), act("finish", summary="1 failure"),
                           *DEV,
                           act("save_artifact", kind="review_report", content="VERDICT: PASS\nThe clearance defect is fixed in trip.py."), act("finish", summary="ok")]
    approve(f, p, "approve_test_deploy", users["technical_lead"])
    pl = P.get(p)
    assert pl["context"]["fix_cycles"] == 1
    dev_task = f.orchestrator.task(next(s for s in pl["stages"] if s["key"] == "development")["task_id"])
    assert "driver with expired clearance was accepted" in dev_task["instructions"]
    assert status(f, p)["approve_test_deploy"] == "waiting"  # redeploy needs approval again


def test_missing_connections_block_honestly_and_tfs_skip_is_recorded(factory, fake_server):
    admin = factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"])
    ba = factory.users.create("ba", "Bus1ness!Analyst", roles=["business_analyst"])
    pid = factory.orchestrator.create_project(name="NoTfs", created_by="admin", automation_mode="fully_automatic")
    fake_server.replies = first_cycle_replies()[:4]
    P = factory.pipelines
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    drive(factory)
    approve(factory, p, "approve_requirements", ba)
    approve(factory, p, "approve_stories", ba)
    pl = P.get(p)
    stage = next(s for s in pl["stages"] if s["key"] == "tfs_stories")
    assert pl["status"] == "needs_attention" and stage["status"] == "blocked" and "No enabled tfs" in stage["message"]
    with pytest.raises(PipelineError):
        P.skip(p, "tfs_stories", user=admin, reason="")
    P.skip(p, "tfs_stories", user=admin, reason="TFS not available in the pilot")
    assert status(factory, p)["tfs_stories"] == "skipped"
    assert "pipeline.skip" in {e["action"] for e in factory.audit.list(limit=100)}
    with pytest.raises(PipelineError):
        P.start(project_id=pid, request="again", created_by="admin")  # one active pipeline per project
    with pytest.raises(PipelineError):
        P.create_change_request(p, title="x", prompt="y", user=admin)  # nothing built yet


def test_artifact_validation_feedback(factory):
    from aai.pipeline.artifacts import validate, cross_check
    assert validate("user_stories", "[]")
    probs = validate("user_stories", json.dumps([{"id": "US-1", "title": "t"}]))
    assert any("acceptance_criteria" in x for x in probs)
    assert validate("test_cases", json.dumps(TESTS)) == []
    assert cross_check(TESTS[:1], STORIES) == ["story US-002 has no test case"]
