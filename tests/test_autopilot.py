"""The "Fully automated (no approvals)" mode, and the check for a story breakdown that is too thin."""

import hashlib
import io
import json
import sys
import zipfile

import pytest
from fastapi.testclient import TestClient
from test_api import login
from test_pipeline import (PYN, STORIES, Model, act, approve, drive, env, server, stage, status,  # noqa: F401
                           tone_voice)

from aai.approvals.engine import ApprovalError
from aai.integrations import deploy as deploy_mod
from aai.pipeline import breakdown, full_auto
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


def test_a_failed_row_is_tried_in_different_ways_then_set_aside_and_never_hidden(factory, fake_server, env,  # noqa: F811
                                                                                python_stack):
    users, fake, pid = env
    f, P = factory, factory.pipelines
    fake.types = ["Epic", "Task"]  # TFS refuses the stories every time
    model = Model()
    model.review = "VERDICT: FAIL\ntrip.py: the clearance rule is wrong."
    fake_server.replies = model
    f.approvals.autopilot.set(pid, "autopilot", user=users["administrator"])
    p = start(f, pid)
    for _ in range(25):  # the service calls this every few seconds; one step may only skip a row
        drive(f)
    st, row = status(f, p), P.get(p)
    assert st["tfs_stories"] == "skipped" and "Create in TFS now" in stage(f, p, "tfs_stories")["message"]
    assert st["code_review"] == "failed"  # a failed review is never overridden
    assert [r["strategy"] for r in row["context"]["recovery"]["code_review"]] == ["retry", "new_start"]  # one model only
    # what does not depend on the review went on to its end; there is no release without the review
    assert all(st[k] == "succeeded" for k in ("security_scan", "system_test", "performance", "publish_manual")), st
    assert st["approve_production"] == st["deploy_production"] == "pending" and row["status"] == "needs_attention"
    assert any(f.orchestrator.task(t)["agent_id"] == "technical_recovery" for t in row["context"]["fix_tasks"])
    before = row["cycle"]
    drive(f)
    assert P.get(p)["cycle"] == before  # it stopped: no endless retries
    done = P.completion(p)
    state = {c["key"]: c["state"] for c in done["checks"]}
    assert done["verdict"] == "partially_completed" and state["defects"] == "failed" and state["tests"] == "done"
    assert "the clearance rule is wrong" in done["markdown"] and "new_start" in done["markdown"]
    prog = P.progress(p)
    assert prog["states"]["approve_production"] == "held_back" and 80 < prog["percent"] < 100
    assert prog["set_aside"][0]["key"] == "code_review" and prog["retries"] >= 2
    # a person has the review corrected: the review and what needs it go on, the finished rows stay
    manual = stage(f, p, "publish_manual")["finished_at"]
    model.review = "VERDICT: PASS\nThe clearance rule in trip.py is correct now."
    P.retry(p, "code_review", user=users["technical_lead"])
    drive(f)
    assert status(f, p)["approve_production"] == "waiting" and stage(f, p, "publish_manual")["finished_at"] == manual
    assert not P.get(p)["context"]["set_aside"]


def test_retry_of_half_written_requirements_brings_the_delivery_back(factory, fake_server, env):  # noqa: F811
    """The task went on and ended well, but the delivery stayed on "needs attention": the step was still set aside."""
    users, _, pid = env
    f, P = factory, factory.pipelines
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = P.start(project_id=pid, request="A small system for trips", created_by="admin")
    row = stage(f, p, "requirements")
    f.db.execute("UPDATE tasks SET status='failed', result=? WHERE id=?", (json.dumps({"summary": "Model unavailable"}), row["task_id"]))
    f.db.execute("INSERT INTO checkpoints (task_id, step, state, updated_at) VALUES (?,?,?,?)", (row["task_id"], 1, json.dumps({"requirements_work": {"sections": []}}), "2026-01-01T00:00:00+00:00"))
    P._set_stage(row["id"], "failed", message="gone")
    ctx = P.get(p)["context"] | {"set_aside": {"requirements": {"reason": "gone", "tried": ["retry"]}}, "recovery": {"requirements": [{"strategy": "retry"}]}}
    P._save_ctx(p, ctx, "needs_attention")
    P.retry(p, "requirements", user=users["technical_lead"])
    now = P.get(p)
    assert not now["context"]["set_aside"] and now["status"] == "running" and stage(f, p, "requirements")["status"] == "running"


def test_a_new_start_stops_the_agents_that_write_the_model(factory, env):  # noqa: F811
    users, _, pid = env
    f, P = factory, factory.pipelines
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = P.start(project_id=pid, request="A small system for trips", created_by="admin")
    old = [f.orchestrator.create_task(project_id=pid, title=t, agent_id="data_matrix", instructions=t, created_by=f"pipeline:{p}", requires_approval=False) for t in "ab"]
    P._set_stage(stage(f, p, "engineering_model")["id"], "running", evidence={"proposals": dict(zip(("data_model", "workflow"), old, strict=True))})
    P._restart(p, "technology", actor="po", reason="another technology")
    assert [f.orchestrator.task(t)["status"] for t in old] == ["cancelled"] * 2


def test_full_auto_writes_the_model_and_ends_with_a_report_that_can_be_checked(factory, fake_server, env,  # noqa: F811
                                                                              python_stack):
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Model()
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = start(f, pid)
    drive(f)
    ws = f.orchestrator.workspace(pid)
    row = stage(f, p, "engineering_model")
    assert row["evidence"]["versions"] == {"data_model main": 1, "workflow trip": 1} and "no person reviewed" in row["message"]
    assert (ws / "docs/aai/model/schema").is_dir() and f.knowledge.rules(pid)[0]["status"] == "approved"
    assert f.knowledge.rules(pid)[0]["decided_by"] == "autopilot"
    assert sum(e["action"] == "model.approved_automatically" for e in f.audit.list(limit=500)) == 3
    done = P.completion(p)
    assert done["verdict"] == "ready_for_deployment" and P.progress(p)["percent"] < 100
    assert "Manual testing" in done["markdown"] and "not reviewed by a person" in done["markdown"]
    assert "| Trip rules |" in (ws / "docs/aai/TECHNICAL_DOCUMENTATION.md").read_text(encoding="utf-8")
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "dev", "Dev3loper!Pass")
        assert c.get(f"/api/pipelines/{p}/progress").json()["remaining"][0]["key"] == "approve_production"
        assert c.get(f"/api/pipelines/{p}/completion?format=md").text.startswith("# Completion report: Fleet")
        data = c.get(f"/api/pipelines/{p}/package").content
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
        assert "INSTALL.md" in names and "application/trip.py" in names and "application/docs/aai/USER_MANUAL.md" in names
        assert hashlib.sha256(data).hexdigest() == done["package"]["sha256"] and not any(".aai/" in n for n in names)
    approve(f, p, "approve_production", users["release_manager"])
    done = P.completion(p)
    # the scripted agent wrote a rule without logic: the report says so instead of claiming it
    assert P.get(p)["status"] == "completed" and P.progress(p)["percent"] == 100
    assert {c["key"]: c["state"] for c in done["checks"] if c["state"] != "done"} == {"rules": "partial"}
    assert done["verdict"] == "completed_with_gaps"


def test_without_a_test_server_this_pc_is_used_and_without_production_a_package_is_ready(  # noqa: F811
        factory, fake_server, env, python_stack, server, monkeypatch):
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Model()
    f.db.execute("DELETE FROM connections WHERE kind='deploy_target'")
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    f.settings.update({"pipeline": {"local_test_server": False}})
    p = start(f, pid)
    for _ in range(4):
        drive(f)
    st = status(f, p)
    assert st["deploy_test"] == "blocked" and st["system_test"] == "pending"  # the administrator's setting counts
    assert st["publish_manual"] == "succeeded"  # needs no server
    assert P.progress(p)["set_aside"][0]["blocked_on"] == "test server"

    def define(connections, audit, project_id, ws, *, by):
        assert by == "po"
        connections.create(kind="deploy_target", name="This PC", project_id=project_id, created_by=by, config={
            "environment": "test", "command": [sys.executable, "-c", "print('up')"], "url": server})
    monkeypatch.setattr("aai.app.define_target", define)
    f.settings.update({"pipeline": {"local_test_server": True}})
    P.retry(p, "deploy_test", user=users["technical_lead"])
    for _ in range(4):
        drive(f)
    st, row = status(f, p), P.get(p)
    assert st["system_test"] == "succeeded" and st["approve_production"] == "blocked", row["stages"]
    assert not f.db.one("SELECT id FROM approvals WHERE stage='production_release'")  # nobody is asked in vain
    done = P.completion(p)
    assert done["verdict"] == "ready_for_deployment" and done["package"]["files"] > 3
    # a production server is added later: the delivery goes on by itself and asks for the release
    f.connections.create(kind="deploy_target", name="live", created_by="admin", config={
        "environment": "production", "command": [sys.executable, "-c", "print('live')"], "url": server})
    drive(f)
    assert status(f, p)["approve_production"] == "blocked"  # looked at every ten minutes
    ctx = P.get(p)["context"]
    ctx["set_aside"]["approve_production"]["checked"] = "2026-01-01T00:00:00+00:00"
    P._save_ctx(p, ctx)
    drive(f)
    drive(f)
    assert status(f, p)["approve_production"] == "waiting"
    approve(f, p, "approve_production", users["release_manager"])
    assert P.get(p)["status"] == "completed"


def test_a_failed_test_deployment_is_tried_again_once_after_an_upgrade(factory, fake_server, env, python_stack, monkeypatch):  # noqa: F811
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Model()
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    good, calls = deploy_mod.run_deployment, []

    def bad(connection, *a, **kw):
        calls.append(connection["name"])
        return {"ok": False, "exit_code": 3, "health": "not checked", "health_ok": False, "output": "FAILED: the build failed", "url": "", "target": "x", "environment": "test", "command": [], "seconds": 0}
    monkeypatch.setattr(deploy_mod, "run_deployment", bad)
    p = start(f, pid)
    for _ in range(12):
        drive(f)
    tried = len(calls)
    assert status(f, p)["deploy_test"] == "failed" and P.get(p)["context"]["set_aside"]["deploy_test"]["version"] == full_auto.__version__
    for _ in range(3):
        drive(f)
    assert len(calls) == tried  # the same version does not try for ever
    monkeypatch.setattr(full_auto, "__version__", "99.0.0")
    for _ in range(12):
        drive(f)
    assert len(calls) == tried + 1 and status(f, p)["deploy_test"] == "failed"
    monkeypatch.setattr(deploy_mod, "run_deployment", good)
    monkeypatch.setattr(full_auto, "__version__", "99.0.1")
    for _ in range(4):
        drive(f)
    assert status(f, p)["system_test"] == "succeeded" and "deploy_test" not in P.get(p)["context"]["set_aside"]


def test_the_other_model_is_used_when_the_first_cannot_do_it(factory, fake_server, env, python_stack):  # noqa: F811
    users, _, pid = env
    f, P = factory, factory.pipelines
    good, used = Model(), []

    class Two:
        def __call__(self, body):
            task = next((m["content"] for m in body["messages"] if m["role"] == "user"), "")
            if "Write the user manual" in task:
                used.append(body["model"])
                if body["model"] != "second":
                    return act("finish", summary="I cannot do this")
            return good(body)
    fake_server.replies = Two()
    cfg = json.loads(json.dumps(f.gateway.config))
    first = next(m for m in cfg["models"] if m["id"] == cfg["routes"]["default"][0])
    cfg["models"].append({**first, "id": "other", "model": "second"})
    f.gateway.reload(cfg)
    health = f.gateway.health
    f.gateway.health = lambda: [{**e, "ok": True, "missing_models": []} for e in health()]
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = start(f, pid)
    for _ in range(6):
        drive(f)
    assert status(f, p)["user_manual"] == "succeeded", stage(f, p, "user_manual")
    assert [r["strategy"] for r in P.get(p)["context"]["recovery"]["user_manual"]] == ["retry", "new_start", "other_model"]
    assert used[-1] == "second" and "second" not in used[:3]
    assert f.gateway.chain("default")[0] == first["id"]  # only for that work


def test_pause_keeps_everything_and_resume_goes_on(factory, fake_server, env, python_stack):  # noqa: F811
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Model()
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = start(f, pid)
    for _ in range(3):
        f.orchestrator.run_once()
        P.advance_all()
    done = [k for k, v in status(f, p).items() if v == "succeeded"]
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "dev", "Dev3loper!Pass")
        assert c.post(f"/api/pipelines/{p}/pause").status_code == 400
        login(c, "po", "Pr0duct!Owner26")
        r = c.post(f"/api/pipelines/{p}/pause").json()
        assert r["status"] == "paused" and r["context"]["paused"]["by"] == "po" and r["context"]["paused"]["tasks"]
        assert c.post(f"/api/pipelines/{p}/pause").status_code == 400
        drive(f)
        assert [k for k, v in status(f, p).items() if v == "succeeded"] == done  # nothing moved
        assert c.get(f"/api/pipelines/{p}/progress").json()["paused"]["by"] == "po"
        assert c.post(f"/api/pipelines/{p}/resume").json()["status"] == "running"
        assert c.post(f"/api/pipelines/{p}/resume").status_code == 400
    assert P.get(p)["cycle"] == 1  # it went on, it did not start again
    drive(f)
    assert status(f, p)["approve_production"] == "waiting"
    assert set(done) <= {k for k, v in status(f, p).items() if v == "succeeded"}


def test_technology_follows_the_request_then_the_project(factory, env):  # noqa: F811
    _, _, pid = env
    own = factory.pipelines._own_technology
    ask = lambda text: own({"project_id": pid, "request": text})[0]["id"]  # noqa: E731
    assert ask("A web application in C# for trips") == "dotnet" and ask("Use Spring Boot") == "java"
    here: set[str] = {"php", "composer", "node", "npm"}
    missing = lambda p, commands: {"missing": sorted({c[0] for c in commands} - here)}  # noqa: E731
    factory.pipelines._tools = missing
    assert ask("Trips") == "php"  # nothing named: AAI's standard
    here.add("dotnet")
    assert ask("A driver has 30 annual leave days a year and cannot have two requests for the same days.") == "dotnet"  # its generator looks into other records
    here.remove("dotnet")
    assert ask("A driver has 30 annual leave days a year.") == "php"
    here.clear()
    here.update({"dotnet", "npm"})
    assert ask("Trips") == "dotnet"  # its tools are here
    here.clear()
    assert own({"project_id": pid, "request": "Trips"})[0].get("by_agent") and ask("Trips") == "java"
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
