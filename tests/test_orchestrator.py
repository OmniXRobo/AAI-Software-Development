import sys
from pathlib import Path

import pytest

from aai.approvals.engine import ApprovalError
from conftest import act

PY = Path(sys.executable).name


def admin_and_approvers(f):
    users = f.users
    admin = users.create("admin", "Adm1n!Passw0rd", roles=["administrator"])
    ba = users.create("ba", "Bus1ness!Analyst", roles=["business_analyst"])
    tl = users.create("lead", "Arch!Tect2026x", roles=["technical_lead"])
    rm = users.create("release", "Sh1p!It2026xx", roles=["release_manager"])
    return admin, ba, tl, rm


def test_task_runs_and_records_evidence(factory, fake_server):
    o = factory.orchestrator
    pid = o.create_project(name="Demo", created_by="admin", automation_mode="fully_automatic")
    (o.workspace(pid) / "check.py").write_text("import hello\nassert hello.greet() == 'hi'\n")
    fake_server.replies = [act("write_file", path="hello.py", content="def greet():\n    return 'hi'\n"),
                           act("finish", summary="greet implemented")]
    tid = o.create_task(project_id=pid, title="Add greet", agent_id="backend_development",
                        verify_commands=[[PY, "check.py"]], created_by="admin")
    assert o.run_once() == "succeeded"
    t = o.task(tid)
    assert t["status"] == "succeeded" and t["result"]["verification"][0]["exit_code"] == 0
    kinds = [e["kind"] for e in o.events(tid)]
    assert {"created", "started", "action", "observation", "verification", "succeeded"} <= set(kinds)
    diff = [e for e in o.events(tid) if e["kind"] == "observation"][0]["data"]["data"]["diff"]
    assert "+def greet" in diff
    assert factory.audit.verify()["ok"]


def test_semi_automatic_approval_gate_and_other_work_continues(factory, fake_server):
    admin, ba, tl, rm = admin_and_approvers(factory)
    o = factory.orchestrator
    pid = o.create_project(name="Semi", created_by="admin", automation_mode="semi_automatic")
    gated = o.create_task(project_id=pid, title="Write BRD", agent_id="business_requirements", created_by="admin")
    free = o.create_task(project_id=pid, title="Write code", agent_id="autonomous_coding", created_by="admin")
    assert o.task(gated)["status"] == "waiting_approval"
    # other authorised work continues while waiting
    assert o.run_once() == "succeeded"
    assert o.task(free)["status"] == "succeeded" and o.task(gated)["status"] == "waiting_approval"
    assert o.run_once() is None
    aid = o.task(gated)["approval_id"]
    sha = o.task_hash(gated)
    # wrong role cannot approve; admin is not an automatic business approver; requester cannot approve
    with pytest.raises(ApprovalError):
        factory.approvals.decide(aid, tl, "approve", artifact_sha=sha)
    with pytest.raises(ApprovalError):
        factory.approvals.decide(aid, admin, "approve", artifact_sha=sha)
    assert factory.approvals.decide(aid, ba, "approve", artifact_sha=sha) == "approved"
    assert o.run_once() == "succeeded"  # resumed automatically after approval


def test_changed_artifact_invalidates_approval(factory):
    admin, ba, tl, rm = admin_and_approvers(factory)
    o = factory.orchestrator
    pid = o.create_project(name="Inv", created_by="admin", automation_mode="semi_automatic")
    tid = o.create_task(project_id=pid, title="Architecture", agent_id="enterprise_architecture",
                        stage="architecture", created_by="admin")
    old_aid, old_sha = o.task(tid)["approval_id"], o.task_hash(tid)
    o.update_task_plan(tid, instructions="Use microservices", actor="admin")
    assert factory.approvals.get(old_aid)["status"] == "invalidated"
    with pytest.raises(ApprovalError):
        factory.approvals.decide(o.task(tid)["approval_id"], tl, "approve", artifact_sha=old_sha)
    assert factory.approvals.decide(o.task(tid)["approval_id"], tl, "approve",
                                    artifact_sha=o.task_hash(tid)) == "approved"


def test_production_release_always_needs_approval_even_fully_automatic(factory):
    admin, ba, tl, rm = admin_and_approvers(factory)
    o = factory.orchestrator
    pid = o.create_project(name="Auto", created_by="admin", automation_mode="fully_automatic")
    tid = o.create_task(project_id=pid, title="Release 1.0", agent_id="autonomous_coding",
                        stage="production_release", created_by="admin", requires_approval=None)
    assert o.task(tid)["status"] == "waiting_approval"
    with pytest.raises(ApprovalError):
        factory.approvals.require_approved(None, "x", "production_release")


def test_multi_role_approval_policy(factory):
    admin, ba, tl, rm = admin_and_approvers(factory)
    po = factory.users.create("po", "Pr0duct!Vision9", roles=["product_owner"])
    pid = factory.orchestrator.create_project(name="P", created_by="admin")
    aid = factory.approvals.request(project_id=pid, stage="requirements", title="BRD", artifact_ref="doc",
                                    artifact_sha="h1", requested_by="admin",
                                    policy={"type": "roles", "roles": ["business_analyst", "product_owner"]})
    assert factory.approvals.decide(aid, ba, "approve", artifact_sha="h1") == "pending"
    with pytest.raises(ApprovalError):
        factory.approvals.decide(aid, ba, "approve", artifact_sha="h1")  # no duplicate decision
    assert factory.approvals.decide(aid, po, "approve", artifact_sha="h1") == "approved"
    # idempotent request: same artifact while pending returns the same id
    a2 = factory.approvals.request(project_id=pid, stage="requirements", title="BRD", artifact_ref="doc",
                                   artifact_sha="h2", requested_by="admin")
    assert a2 == factory.approvals.request(project_id=pid, stage="requirements", title="BRD",
                                           artifact_ref="doc", artifact_sha="h2", requested_by="admin")


def test_dependencies_and_blocking(factory, fake_server):
    o = factory.orchestrator
    pid = o.create_project(name="Deps", created_by="admin", automation_mode="fully_automatic")
    fake_server.replies = lambda body: act("finish", summary="ok")
    a = o.create_task(project_id=pid, title="A", agent_id="autonomous_coding", created_by="admin",
                      verify_commands=[[PY, "-c", "raise SystemExit(1)"]], max_attempts=1)
    b = o.create_task(project_id=pid, title="B", agent_id="autonomous_coding", created_by="admin", depends_on=[a])
    o.run_until_idle()
    assert o.task(a)["status"] == "failed"
    assert o.task(b)["status"] == "blocked"


def test_retry_bounded(factory, fake_server):
    o = factory.orchestrator
    pid = o.create_project(name="Retry", created_by="admin", automation_mode="fully_automatic")
    fake_server.replies = lambda body: act("finish", summary="claimed")
    tid = o.create_task(project_id=pid, title="never passes", agent_id="backend_development", created_by="admin",
                        verify_commands=[[PY, "-c", "raise SystemExit(2)"]], max_attempts=2)
    o.run_until_idle()
    t = o.task(tid)
    assert t["status"] == "failed" and t["attempts"] == 2
    # V1.0.25: a long coding run is not restarted from scratch automatically; Retry resumes it from its checkpoint
    # (and a pipeline moves the plan item to a fresh task, then to the recovery agent).
    tid = o.create_task(project_id=pid, title="never passes", agent_id="autonomous_coding", created_by="admin",
                        verify_commands=[[PY, "-c", "raise SystemExit(2)"]], max_attempts=2)
    o.run_until_idle()
    t = o.task(tid)
    assert t["status"] == "failed" and t["attempts"] == 1


def test_recovery_after_crash(factory):
    o = factory.orchestrator
    pid = o.create_project(name="Crash", created_by="admin", automation_mode="fully_automatic")
    tid = o.create_task(project_id=pid, title="x", agent_id="autonomous_coding", created_by="admin")
    assert o.claim("w1")["id"] == tid  # simulate: claimed, then the process died
    assert o.task(tid)["status"] == "running"
    assert o.recover() == 1
    assert o.task(tid)["status"] == "queued"
    assert any(e["kind"] == "recovered" for e in o.events(tid))


def test_kill_switch_stops_claiming(factory):
    o = factory.orchestrator
    pid = o.create_project(name="Kill", created_by="admin", automation_mode="fully_automatic")
    o.create_task(project_id=pid, title="x", agent_id="autonomous_coding", created_by="admin")
    o.set_kill_switch(True, "admin")
    assert o.claim("w1") is None
    o.set_kill_switch(False, "admin")
    assert o.claim("w1") is not None


def test_unavailable_adapter_agent_fails_honestly(factory):
    o = factory.orchestrator
    pid = o.create_project(name="TFS", created_by="admin", automation_mode="fully_automatic")
    tid = o.create_task(project_id=pid, title="Sync TFS", agent_id="tfs_management", created_by="admin")
    o.run_until_idle()
    t = o.task(tid)
    assert t["status"] == "failed" and "tfs" in t["error"]


def test_one_writer_per_project(factory):
    o = factory.orchestrator
    pid = o.create_project(name="Lock", created_by="admin", automation_mode="fully_automatic")
    o.create_task(project_id=pid, title="w1", agent_id="autonomous_coding", created_by="admin")
    o.create_task(project_id=pid, title="w2", agent_id="autonomous_coding", created_by="admin")
    r = o.create_task(project_id=pid, title="review", agent_id="code_review", created_by="admin")
    first = o.claim("a")
    second = o.claim("b")
    assert first["title"] == "w1" and second["id"] == r  # w2 waits; read-only reviewer runs in parallel


def test_background_workers_continue_without_clients(factory, fake_server):
    import time
    o = factory.orchestrator
    pid = o.create_project(name="BG", created_by="admin", automation_mode="fully_automatic")
    fake_server.replies = lambda body: act("finish", summary="ok")
    tids = [o.create_task(project_id=pid, title=f"t{i}", agent_id="code_review", created_by="admin")
            for i in range(3)]
    o.start_workers(2, poll_seconds=0.05)
    deadline = time.time() + 10
    while time.time() < deadline and any(o.task(t)["status"] != "succeeded" for t in tids):
        time.sleep(0.05)
    o.stop_workers()
    assert all(o.task(t)["status"] == "succeeded" for t in tids)


def test_source_folder_copied_not_modified(factory, tmp_path, fake_server):
    src = tmp_path / "legacy"
    src.mkdir()
    (src / "Main.java").write_text("class Main {}")
    o = factory.orchestrator
    pid = o.create_project(name="Legacy", created_by="admin", source_path=str(src), scenario="maintenance",
                           automation_mode="fully_automatic")
    fake_server.replies = [act("write_file", path="Main.java", content="class Main { int x; }"),
                           act("finish", summary="changed")]
    o.create_task(project_id=pid, title="edit", agent_id="backend_development", created_by="admin")
    o.run_until_idle()
    assert (src / "Main.java").read_text() == "class Main {}"
    assert "int x" in (o.workspace(pid) / "Main.java").read_text()


def test_restart_does_not_use_up_a_retry(factory):
    o = factory.orchestrator
    pid = o.create_project(name="Restart", created_by="admin", automation_mode="fully_automatic")
    tid = o.create_task(project_id=pid, title="x", agent_id="autonomous_coding", created_by="admin")
    o.claim("w1")
    assert o.task(tid)["attempts"] == 1
    o.recover()
    o.claim("w1")  # resumed after the restart: still the first attempt
    assert o.task(tid)["attempts"] == 1


def test_model_outage_pauses_and_resumes_without_using_an_attempt(factory, fake_server):
    o = factory.orchestrator
    pid = o.create_project(name="Outage", created_by="admin", automation_mode="fully_automatic")
    fake_server.fail_times = 50  # the local model server is down
    tid = o.create_task(project_id=pid, title="x", agent_id="autonomous_coding", created_by="admin", max_attempts=1)
    o.run_until_idle()
    t = o.task(tid)
    assert t["status"] == "paused" and t["attempts"] == 0 and t["error"].startswith("model_unavailable")
    assert any(e["kind"] == "model_unavailable" for e in o.events(tid))
    fake_server.fail_times = 0  # the model is back
    o.model_retry_seconds = 0
    fake_server.replies = lambda body: act("finish", summary="done")
    o.run_until_idle()
    assert o.task(tid)["status"] == "succeeded"


def test_agent_replies_are_capped(factory, fake_server):
    o = factory.orchestrator
    pid = o.create_project(name="Cap", created_by="admin", automation_mode="fully_automatic")
    fake_server.replies = lambda body: act("finish", summary="ok")
    o.create_task(project_id=pid, title="x", agent_id="autonomous_coding", created_by="admin")
    o.run_until_idle()
    chat = [r for r in fake_server.requests if r["path"].endswith("/chat/completions") or r["path"] == "/api/chat"]
    assert chat and all((r["body"].get("max_tokens") or r["body"].get("options", {}).get("num_predict")) == 3000
                        for r in chat)


def test_usage_records_the_model_that_really_answered(factory):
    from aai.llm.types import ChatMessage, ChatRequest, ChatResponse
    gw = factory.gateway
    adapter = next(iter(gw._adapters.values()))
    adapter.chat = lambda model, req: ChatResponse(content="{}", raw={"model": "other-model"})
    resp = gw.chat("default", ChatRequest([ChatMessage("user", "hi")]))
    assert resp.served_model == "other-model"
    row = factory.db.one("SELECT ok, error FROM llm_usage ORDER BY id DESC LIMIT 1")
    assert row["ok"] == 1 and "served by 'other-model'" in row["error"]


def test_finish_before_any_tool_use_gets_one_reminder(factory, fake_server):
    o = factory.orchestrator
    pid = o.create_project(name="Early", created_by="admin", automation_mode="fully_automatic")
    fake_server.replies = lambda body: act("finish", summary="files missing, cannot proceed")
    tid = o.create_task(project_id=pid, title="x", agent_id="autonomous_coding", created_by="admin")
    o.run_until_idle()
    assert any(e["kind"] == "early_finish_refused" for e in o.events(tid))


def test_cut_off_native_tool_arguments_are_not_run(home, fake_server):
    # Found in the Bus Trip acceptance test: a native tool call cut off at the reply limit reached save_artifact as
    # "_unparsed" and the agent only heard "missing 'content'". It must be told its arguments were not valid JSON.
    from aai.app import Factory
    from aai.llm.gateway import Gateway
    from conftest import llm_config, make_settings
    settings = make_settings(home)
    settings.data["llm"] = llm_config(models=[{"id": "m1", "endpoint": "ep1", "model": "fake", "context_window": 32768,
                                               "capabilities": ["chat", "code", "json"], "native_tools": True}])
    gw = Gateway(settings.data["llm"], None, transports={"ep1": fake_server.transport()})
    f = Factory(settings, gateway=gw, password_iterations=1000)
    gw.db = f.db
    try:
        calls = iter([
            {"tool_calls": [{"id": "c1", "type": "function", "function": {
                "name": "write_file", "arguments": "{\"path\": \"a.html\", \"content\": \"<html><body"}}]},
            {"tool_calls": [{"id": "c2", "type": "function", "function": {
                "name": "finish", "arguments": "{\"summary\": \"done\"}"}}]},
        ])
        fake_server.replies = lambda body: next(calls)
        o = f.orchestrator
        pid = o.create_project(name="Cut", created_by="admin", automation_mode="fully_automatic")
        tid = o.create_task(project_id=pid, title="x", agent_id="autonomous_coding", created_by="admin")
        o.run_until_idle()
        ev = o.events(tid)
        assert any(e["kind"] == "invalid_reply" and "not valid JSON" in e["data"]["error"] for e in ev)
        assert not any(e["kind"] == "observation" and e["data"].get("tool") == "write_file" for e in ev)
        sent = [m["content"] for r in fake_server.requests for m in r["body"].get("messages", [])
                if m["role"] == "user" and m.get("content")]
        assert any("complete, valid JSON arguments" in c for c in sent)
    finally:
        f.orchestrator.stop_workers()
        f.db.close()
