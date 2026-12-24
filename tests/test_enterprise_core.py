"""Phase 3 of the enterprise transformation: each test failed on 1.2.0 (docs/enterprise/01_AUDIT_REPORT.md)."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from aai.agents.catalog import AgentCatalog
from aai.agents.contracts import GROUPS, contract
from aai.app import Factory
from aai.approvals.engine import ApprovalError
from aai.web.server import create_app
from tests.conftest import act

PW = "Correct-Horse-Battery-9"


def user(f, name, *roles, projects=("*",)):
    return f.users.create(name, PW, roles=list(roles), projects=list(projects))


def project(f, name="P"):
    return f.orchestrator.create_project(name=name, created_by="admin", automation_mode="fully_automatic")


def task(f, pid, agent="autonomous_coding", **kw):
    return f.orchestrator.create_task(project_id=pid, title=kw.pop("title", "T"), agent_id=agent,
                                      created_by=kw.pop("created_by", "admin"), requires_approval=False, **kw)


# --- D-01, D-09, D-10: segregation of duties ------------------------------------------------------------------------
@pytest.fixture
def release(factory, monkeypatch):
    """A delivery started by a release manager, with its production release waiting."""
    f = factory
    monkeypatch.setattr(f.pipelines, "advance", lambda _pid: "running")
    pid = project(f)
    boss = user(f, "boss", "product_owner", "release_manager", "technical_lead")
    plid = f.pipelines.start(project_id=pid, request="An application", created_by="boss")
    aid = f.approvals.request(project_id=pid, stage="production_release", title="Release", artifact_ref="x",
                              artifact_sha="abc", requested_by=f"pipeline:{plid}")
    return SimpleNamespace(f=f, pid=pid, plid=plid, aid=aid, boss=boss)


def test_who_starts_a_delivery_cannot_release_it(release):
    f = release.f
    with pytest.raises(ApprovalError, match="you started this delivery.*release manager"):
        f.approvals.decide(release.aid, release.boss, "approve", artifact_sha="abc")
    assert "NOBODY CAN APPROVE THIS YET" in f.pipelines._nobody_can(release.aid)
    other = user(f, "second", "release_manager")
    assert f.approvals.approvers(f.approvals.get(release.aid)) == ["second"]
    assert f.pipelines._nobody_can(release.aid) == ""
    assert f.approvals.decide(release.aid, other, "approve", artifact_sha="abc") == "approved"


def test_who_changed_the_code_by_hand_cannot_release_it(release):
    f = release.f
    coder = user(f, "Coder", "release_manager", "developer")
    f.audit.record(actor="coder", action="workspace.save", project_id=release.pid, target="app.py")
    with pytest.raises(ApprovalError, match="changed files of this application by hand"):
        f.approvals.decide(release.aid, coder, "approve", artifact_sha="abc")


def test_an_administrator_can_change_the_rule_and_a_rejection_needs_a_reason(release):
    f = release.f
    with pytest.raises(ApprovalError, match="reason"):
        f.approvals.decide(release.aid, release.boss, "reject", artifact_sha="abc", comment="  ")
    f.approvals.separated = set()  # settings "approvals.separation_of_duties": []
    assert f.approvals.decide(release.aid, release.boss, "approve", artifact_sha="abc") == "approved"


def test_the_starter_may_still_reject(release):
    f = release.f
    assert f.approvals.decide(release.aid, release.boss, "reject", artifact_sha="abc", comment="Not ready") == "rejected"


def test_the_person_behind_an_agents_task_is_known(factory):
    f = factory
    pid = project(f)
    boss = user(f, "boss", "release_manager")
    root = task(f, pid, "master_orchestrator", created_by="boss")
    child = f.orchestrator.create_task(project_id=pid, title="Release", agent_id="deployment", created_by="agent",
                                       parent_id=root, stage="production_release")
    a = f.approvals.get(f.orchestrator.task(child)["approval_id"])
    with pytest.raises(ApprovalError, match="you started this work"):
        f.approvals.decide(a["id"], boss, "approve", artifact_sha=a["artifact_hash"])


def test_the_api_enforces_it_and_says_so(release):
    c = TestClient(create_app(release.f))
    c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "boss", "password": PW}).json()["csrf"]
    a = c.get(f"/api/approvals/{release.aid}").json()
    assert "segregation of duties" in a["conflict"]
    r = c.post(f"/api/approvals/{release.aid}/decide", json={"decision": "approve", "artifact_sha": "abc"})
    assert r.status_code == 400 and "segregation of duties" in r.text
    assert release.f.approvals.get(release.aid)["status"] == "pending"


# --- D-02, D-07: business rules ----------------------------------------------------------------------------------------
def test_an_approved_rule_is_never_changed_in_place(factory):
    k = factory.knowledge
    pid = project(factory)
    v1 = k.upsert_rule(pid, "BR-1", "Limit", "At most 100", body={"max": 100}, source="", created_by="ana")
    with pytest.raises(ValueError, match="You wrote this version"):
        k.set_rule_status(v1, "approved", by="Ana")
    k.set_rule_status(v1, "approved", by="po")
    with pytest.raises(ValueError, match="cannot become draft"):
        k.set_rule_status(v1, "draft", by="po")
    v2 = k.upsert_rule(pid, "BR-1", "Limit", "At most 999", body={"max": 999}, source="", created_by="ana")
    assert v2 != v1
    assert [r["body"]["max"] for r in k.effective_rules(pid)] == [100]
    assert "At most 100" in k.build_context(pid, "limit") and "At most 999" not in k.build_context(pid, "limit")
    k.upsert_rule(pid, "BR-1", "Limit", "At most 900", body={"max": 900}, source="", created_by="ben")
    for writer in ("ana", "ben"):  # both wrote this version
        with pytest.raises(ValueError, match="You wrote"):
            k.set_rule_status(v2, "approved", by=writer)
    k.set_rule_status(v2, "approved", by="po", comment="Agreed on Monday")
    assert [(r["version"], r["status"], r["decided_by"]) for r in k.rules(pid, all_versions=True)] == [
        (2, "approved", "po"), (1, "superseded", "po")]
    k.set_rule_status(v2, "retired", by="po")
    assert k.effective_rules(pid) == []


def test_a_developer_cannot_retire_a_rule(factory):
    f = factory
    pid = project(f)
    rid = f.knowledge.upsert_rule(pid, "BR-1", "Limit", "At most 100", body={}, source="", created_by="agent:task1")
    f.knowledge.set_rule_status(rid, "approved", by="po")
    user(f, "dev", "developer")
    c = TestClient(create_app(f))
    c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "dev", "password": PW}).json()["csrf"]
    assert c.post(f"/api/rules/{rid}/status", json={"status": "retired"}).status_code == 403
    assert c.post(f"/api/rules/{rid}/status", json={"status": "draft"}).status_code == 409
    assert len(f.knowledge.effective_rules(pid)) == 1


def test_rules_that_do_not_fit_are_named_not_dropped(factory):
    k = factory.knowledge
    pid = project(factory)
    for i in range(80):
        k.set_rule_status(k.upsert_rule(pid, f"BR-{i:03}", "Rule", "x" * 300, body={}, source="", created_by="a"),
                          "approved", by="po")
    text = k.build_context(pid, "rule")
    assert "BR-000 v1" in text and "MORE APPROVED RULES" in text and "BR-060" in text


# --- D-03: approved documents ------------------------------------------------------------------------------------------
def test_a_document_changed_after_its_approval_goes_back(factory, monkeypatch):
    f, P = factory, factory.pipelines
    monkeypatch.setattr(P, "advance", lambda _pid: "running")
    pid = project(f)
    plid = P.start(project_id=pid, request="An application", created_by="admin")
    doc = f.orchestrator.workspace(pid) / "docs/aai/REQUIREMENTS.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("Approved text")
    p = P.get(plid)
    aid = f.approvals.request(project_id=pid, stage="requirements", title="R", artifact_ref="r",
                              artifact_sha=P._artifact_content(p, ["requirements"])[0], requested_by=f"pipeline:{plid}")
    analyst = user(f, "ana", "business_analyst")
    f.approvals.decide(aid, analyst, "approve", artifact_sha=f.approvals.get(aid)["artifact_hash"])
    by_key = {s["key"]: s for s in p["stages"]}
    P._set_stage(by_key["approve_requirements"]["id"], "succeeded", approval_id=aid,
                 evidence={"artifact_sha256": f.approvals.get(aid)["artifact_hash"]})
    assert not P._reopen_changed(P.get(plid), by_key["development"])
    doc.write_text("Changed text")
    for key in ("development", "deploy_test", "deploy_production"):
        P._set_stage(by_key["approve_requirements"]["id"], "succeeded", approval_id=aid)
        assert P._reopen_changed(P.get(plid), by_key[key]), key
    now = {s["key"]: s for s in P.get(plid)["stages"]}["approve_requirements"]
    assert now["status"] == "pending" and "approved again" in now["message"]
    assert f.approvals.get(aid)["status"] == "invalidated"


# --- D-04, D-05, D-11: agents ------------------------------------------------------------------------------------------
def test_every_agent_has_a_contract_and_every_group_a_leader():
    agents = AgentCatalog().list()
    assert len(agents) == 53
    leaders = [a["contract"]["group"] for a in agents if a["contract"]["lead"]]
    assert sorted(leaders) == sorted(GROUPS) and len(GROUPS) == 20
    texts = [a["contract"]["responsibility"] for a in agents]
    assert len(set(texts)) == 53  # unique duties
    for a in agents:
        c = a["contract"]
        assert c["inputs"] and c["outputs"] and c["permissions"] and c["retry"] and c["communication"], a["id"]
        assert ("Change files in the project folder" in c["permissions"]) == (not a["read_only"]), a["id"]
        assert c["delegates"] == ("delegate" in a["tools"])
        if c["deliverable"] == "file":
            assert "save_artifact" in a["tools"]
    assert contract({"id": "own_agent", "name": "Own", "profile": "developer", "tools": ["write_file"]})["deliverable"] == "code"


def test_delegation_has_limits(factory, fake_server):
    f, o = factory, factory.orchestrator
    pid = project(f)
    fake_server.replies = [
        act("delegate", title="again", instructions="split it", agent_id="master_orchestrator"),
        act("delegate", title="one", instructions="x", agent_id="code_review"),
        act("delegate", title="two", instructions="x", agent_id="code_review", depends_on=[2]),
        act("delegate", title="bad", instructions="x", agent_id="code_review", depends_on=[1]),
        act("finish", summary="planned")]
    root = task(f, pid, "master_orchestrator")
    assert o.run_once() == "succeeded"
    subs = [t for t in o.tasks(pid) if t["parent_id"] == root]
    assert sorted((t["title"], t["depends_on"]) for t in subs) == [("one", []), ("two", [min(t["id"] for t in subs)])]
    seen = [e["data"]["output"] for e in o.events(root) if e["kind"] == "observation"]
    assert "only splits work" in seen[0] and "not one of the sub-tasks you created" in seen[3]


@pytest.mark.parametrize("limit,text", [("max_children", "the most one task may have"), ("max_total", "the most allowed"),
                                        ("max_depth", "levels below")])
def test_each_delegation_limit(factory, limit, text):
    from aai.harness.tools import _delegate
    f, o = factory, factory.orchestrator
    pid = project(f)
    root = task(f, pid, "master_orchestrator")
    leaf = task(f, pid, "master_orchestrator", parent_id=root)
    o.harness_cfg["delegation"] = {limit: 1}
    ctx = SimpleNamespace(services={"orchestrator": o}, project_id=pid, task_id=root if limit == "max_children" else leaf)
    r = _delegate(ctx, {"title": "x", "instructions": "x", "agent_id": "code_review"})
    assert not r.ok and text in r.output


def test_a_design_task_without_a_file_fails(factory, fake_server):
    f, o = factory, factory.orchestrator
    pid = project(f)
    fake_server.replies = lambda _b: act("finish", summary="I designed everything")
    tid = task(f, pid, "enterprise_architecture", max_attempts=1)
    assert o.run_once() == "failed"
    assert "Nothing was delivered" in o.task(tid)["error"]
    fake_server.replies = [act("record_decision", title="No change", body="The document is up to date"),
                           act("finish", summary="nothing to do")]
    task(f, pid, "enterprise_architecture", max_attempts=1)
    assert o.run_once() == "succeeded"


def test_a_task_gets_the_result_of_the_task_before(factory, fake_server):
    f, o = factory, factory.orchestrator
    pid = project(f)
    fake_server.replies = [act("write_file", path="trips.py", content="LIMIT = 40\n"),
                           act("record_decision", title="Seats", body="A bus has 40 seats"),
                           act("finish", summary="The limit is in trips.py")]
    first = task(f, pid, title="Build the limit")
    second = task(f, pid, "code_review", title="Review it", depends_on=[first])
    assert o.run_once() == "succeeded"
    fake_server.requests.clear()
    fake_server.replies = [act("finish", summary="fine"), act("finish", summary="fine")]
    o.run_once()
    sent = str(fake_server.requests[0]["body"])
    assert "The limit is in trips.py" in sent and "Files: trips.py" in sent and "A bus has 40 seats" in sent
    assert "Your responsibility: Judge a change independently" in sent
    assert o.task(second)["status"] == "succeeded"


# --- D-06: several servers -----------------------------------------------------------------------------------------------
def test_two_servers_never_start_the_same_work(factory, tmp_path):
    f = factory
    other = Factory(f.settings)
    try:
        pids = [project(f, f"P{i}") for i in range(12)]
        for pid in pids:
            for _ in range(3):
                task(f, pid, "code_review")          # reads: may run together
            task(f, pid), task(f, pid)               # writers: one at a time in each project
        got, start = [], threading.Barrier(2)

        def work(orch, name):
            start.wait()
            for _ in range(200):
                t = orch.claim(name)
                if t is None:
                    break
                got.append((t["id"], t["project_id"], t["agent_id"]))

        ts = [threading.Thread(target=work, args=a) for a in ((f.orchestrator, "a-w1"), (other.orchestrator, "b-w1"))]
        [t.start() for t in ts]
        [t.join() for t in ts]
        ids = [g[0] for g in got]
        assert len(ids) == len(set(ids)) == 12 * 4
        writers = [g[1] for g in got if g[2] == "autonomous_coding"]
        assert sorted(writers) == sorted(pids)
    finally:
        other.db.close()


def test_another_servers_running_task_is_left_alone_until_it_is_silent(factory):
    f, o = factory, factory.orchestrator
    pid = project(f)
    tid = task(f, pid, "code_review")
    theirs = o.claim("other-server-w1")
    assert o.recover() == 0 and o.task(tid)["status"] == "running"
    old = (datetime.now(timezone.utc) - timedelta(minutes=60)).isoformat()
    f.db.execute("UPDATE tasks SET heartbeat_at=? WHERE id=?", (old, tid))
    assert o._requeue(own=False) == 1 and o.task(tid)["status"] == "queued"
    mine = o.claim(f"{o.worker_prefix}-w1")
    assert o._finish(theirs, "succeeded", result={"summary": "late"}) == "lost"  # the silent server comes back
    assert o.task(tid)["status"] == "running" and o.task(tid)["worker"] == mine["worker"]
    assert o.recover() == 1  # this server's own task after a restart


def test_a_running_task_says_it_is_alive(factory):
    from aai.orchestrator.engine import _TaskHooks
    f, o = factory, factory.orchestrator
    pid = project(f)
    tid = task(f, pid, "code_review")
    t = o.claim("s-w1")
    f.db.execute("UPDATE tasks SET heartbeat_at='2000-01-01' WHERE id=?", (tid,))
    assert _TaskHooks(o, tid, t["worker"]).control() is None
    assert o.task(tid)["heartbeat_at"] > "2020"
    f.db.execute("UPDATE tasks SET worker='x-w1' WHERE id=?", (tid,))
    assert _TaskHooks(o, tid, t["worker"]).control() == "cancel"
