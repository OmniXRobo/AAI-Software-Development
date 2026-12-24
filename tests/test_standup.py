"""AI stand-up meetings: facts come only from execution history, controlled turn-taking, dependency turns from real
task dependencies, manager questions and permission-checked instructions, meeting memory, minutes, TFS publishing,
blockers and schedules."""

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from aai.standup.identities import IdentityError
from aai.standup.meetings import MeetingError
from conftest import act
from test_integrations import TFS_CFG, FakeTfs

PY = Path(sys.executable).name


def build_history(f, fake_server):
    """One real task that fails verification, is fixed and succeeds; then two queued dependent tasks."""
    o = f.orchestrator
    pid = o.create_project(name="Transport Management", created_by="admin", automation_mode="fully_automatic")
    (o.workspace(pid) / "check.py").write_text("import hello\nassert hello.greet() == 'hi'\n")
    fake_server.replies = [act("write_file", path="hello.py", content="def greet():\n    return 'bye'\n"),
                           act("finish", summary="first try"),
                           act("edit_file", path="hello.py", old_text="'bye'", new_text="'hi'"),
                           act("finish", summary="greet implemented")]
    done = o.create_task(project_id=pid, title="Trip status API", agent_id="backend_development",
                         verify_commands=[[PY, "check.py"]], created_by="admin")
    assert o.run_once() == "succeeded"
    dep = o.create_task(project_id=pid, title="DB2 vehicle feed", agent_id="enterprise_integration", created_by="admin")
    waiting = o.create_task(project_id=pid, title="Vehicle table migration", agent_id="database_development",
                            depends_on=[dep], created_by="admin", priority=4)
    return pid, done, dep, waiting


def test_identities_example_team_and_validation(factory):
    ids = factory.identities
    assert "scrum_master" in factory.catalog.agents
    applied = ids.apply_example_team(actor="admin")
    assert "scrum_master" in applied and ids.name("backend_development") == "Alex"
    a = ids.get("database_development")
    assert a["display_name"] == "Ahmed" and a["is_ai"] is True and a["agent_id"] == "database_development"
    with pytest.raises(IdentityError):
        ids.update("frontend_development", {"display_name": "Alex"}, actor="admin")  # unique names
    with pytest.raises(IdentityError):
        ids.update("frontend_development", {"display_name": "<b>x</b>"}, actor="admin")
    with pytest.raises(IdentityError):
        ids.update("frontend_development", {"agent_id": "other"}, actor="admin")  # internal id is immutable
    with pytest.raises(IdentityError):
        ids.update("frontend_development", {"speaking_rate": 3}, actor="admin")
    ids.reset("database_development", actor="admin")
    assert ids.name("database_development") == "Database Development Agent"


def test_meeting_reports_only_recorded_facts(factory, fake_server):
    factory.identities.apply_example_team(actor="admin")
    pid, done, dep, waiting = build_history(factory, fake_server)
    me = factory.meetings
    mid = me.prepare(pid, organizer="pm")
    m = me.get(mid)
    assert m["status"] == "ready" and m["previous_meeting_id"] is None  # first meeting
    today = datetime.now().astimezone().date()  # the meeting is about yesterday and today
    assert datetime.fromisoformat(m["period_start"]).astimezone().date() == today - timedelta(days=1)
    assert set(m["participants"]) == {"scrum_master", "backend_development", "enterprise_integration",
                                      "database_development"}
    edges = [i for i in m["agenda"] if i["type"] == "edge"]
    assert len(edges) == 1 and edges[0]["from_agent"] == "database_development" and edges[0]["dep_id"] == dep

    facts = m["summary"]["facts"]["backend_development"]
    assert [c["task_id"] for c in facts["completed"]] == [done] and facts["completed"][0]["verified"]
    assert facts["files_changed"] == ["hello.py"] and facts["tests_failed"] == 1 and facts["tests_passed"] == 1
    assert len(facts["fixed"]) == 1 and facts["fixed"][0]["task_id"] == done
    dbf = m["summary"]["facts"]["database_development"]
    assert dbf["completed"] == [] and dbf["waiting"] and dbf["waiting"][0]["waiting_on"] == "enterprise_integration"
    assert dbf["estimate"] == {"available": False, "samples": 0}  # no fabricated estimate

    v = me.start(mid, actor="pm")
    assert v["status"] == "live" and v["turns"][0]["speaker_id"] == "scrum_master"
    assert "first stand-up" in v["turns"][0]["text"]
    while v["status"] == "live":
        v = me.advance(mid, actor="pm")
    assert v["status"] == "ended" and v["remaining"] == 0
    texts = {(t["speaker_id"], t["topic"]): t["text"] for t in v["turns"]}
    assert texts[("backend_development", "completed")] == "Today I have already finished “Trip status API”."
    assert texts[("backend_development", "problems")] == (
        "Today: the result of “Trip status API” did not pass our checks. This is solved.")
    assert texts[("backend_development", "help")] == "I do not need any help from you."
    assert "I did not finish any work" in texts[("database_development", "completed")]
    assert "Alex" in texts[("database_development", "dependency")] or "Zaid" in texts[("database_development", "dependency")]
    assert "“Vehicle table migration” when" in texts[("database_development", "current")]
    assert not [t["text"] for t in v["turns"] if re.search(r"#\d|\w+\.py|check\.py|task_|_", t["text"])]  # everyday words only
    assert ("enterprise_integration", "dependency") in texts
    # every agent statement about tasks cites a task that exists in this project
    task_ids = {t["id"] for t in factory.orchestrator.tasks(pid)}
    for t in v["turns"]:
        for ref in t["evidence"]:
            if ref.startswith("task:"):
                assert int(ref[5:]) in task_ids
    cards = {c["agent_id"]: c for c in v["cards"]}
    assert cards["backend_development"]["name"] == "Alex" and cards["database_development"]["status"] == "waiting"
    assert all(c["is_ai"] for c in v["cards"])


def test_controls_questions_and_instructions(factory, fake_server):
    pid, done, dep, waiting = build_history(factory, fake_server)
    factory.users.create("viewer1", "View!er2026xx", roles=["viewer"])
    me = factory.meetings
    mid = me.prepare(pid, organizer="pm")
    me.start(mid, actor="pm")
    v = me.select(mid, "database_development", actor="pm")
    assert v["turns"][-1]["speaker_id"] == "database_development"
    me.mute(mid, "enterprise_integration", True, actor="pm")
    v = me.ask(mid, actor="pm", question="What did you complete?", target="backend_development")
    assert "Trip status API" in v["turns"][-1]["text"] and v["turns"][-1]["evidence"] == [f"task:{done}"] and v["turns"][-2]["speaker_type"] == "human"
    v = me.ask(mid, actor="pm", question="Who are you waiting for?", target="database_development")
    assert "enterprise_integration" in v["turns"][-1]["text"] or "Enterprise Integration" in v["turns"][-1]["text"]
    fake_server.fail_times = 50  # no model available: say so, do not guess
    v = me.ask(mid, actor="pm", question="Tell me a joke", target="backend_development")
    assert "no local model is available" in v["turns"][-1]["text"]
    fake_server.fail_times = 0

    with pytest.raises(PermissionError):
        me.instruct(mid, actor="viewer1", roles=["viewer"], action="prioritize", args={"task_id": waiting, "priority": 1})
    r = me.instruct(mid, actor="pm", roles=["project_manager"], action="prioritize",
                    args={"task_id": waiting, "priority": 1})
    assert factory.orchestrator.task(waiting)["priority"] == 1 and "from 4 to 1" in r["result"]
    with pytest.raises(MeetingError):  # finished work is not re-prioritised
        me.instruct(mid, actor="pm", roles=["project_manager"], action="prioritize", args={"task_id": done, "priority": 1})
    me.instruct(mid, actor="pm", roles=["project_manager"], action="remind",
                args={"recipient_type": "role", "recipient": "integration_engineer", "text": "DB2 feed"})
    notes = factory.notifier.for_user("zaid", ["integration_engineer"])
    assert any(n["kind"] == "meeting_reminder" for n in notes)
    me.instruct(mid, actor="pm", roles=["project_manager"], action="action_item",
                args={"text": "Provide DB2 test credentials", "owner_type": "role", "owner": "integration_engineer",
                      "due_date": "2026-12-10", "related": "TFS #101"})
    me.instruct(mid, actor="pm", roles=["project_manager"], action="action_item",
                args={"text": "Review vehicle schema", "owner_type": "agent", "owner": "database_development"})
    me.pause(mid, actor="pm")
    with pytest.raises(MeetingError):
        me.advance(mid, actor="pm")
    me.resume(mid, actor="pm")
    v = me.end(mid, actor="pm")
    assert v["status"] == "ended" and v["turns"][-1]["topic"] == "closing" and v["minutes_status"] == "draft"
    acts = [a["action"] for a in factory.db.query("SELECT action FROM audit")]
    assert "meeting.instruct.prioritize" in acts and factory.audit.verify()["ok"]

    # minutes: draft -> approve -> publish to TFS (existing item gets a comment, the other is created)
    html = me.minutes_html(mid, "ar")
    assert "dir='rtl'" in html and "بنود العمل" in html and "Provide DB2 test credentials" in html
    assert "Provide DB2 test credentials" in me.action_items_csv(mid)
    with pytest.raises(MeetingError):
        me.publish_action_items(mid, actor="pm")
    me.approve_minutes(mid, actor="pm")
    fake = FakeTfs()
    me.tfs_transport = httpx.MockTransport(fake.handler)
    factory.connections.create(kind="tfs", name="tfs", project_id=pid, created_by="admin", secret="pat-123",
                               config=TFS_CFG)
    res = me.publish_action_items(mid, actor="pm")
    assert res[0]["tfs_id"] == 101 and res[0]["result"].startswith("comment")
    assert res[1]["tfs_id"] == 102 and fake.items[102]["System.Title"] == "Review vehicle schema"
    assert me.publish_action_items(mid, actor="pm")[1]["result"] == "already published"


def test_meeting_memory_blockers_and_async_report(factory, fake_server):
    pid, done, dep, waiting = build_history(factory, fake_server)
    me = factory.meetings
    first = me.async_report(pid, organizer="pm")
    assert me.get(first)["status"] == "reported"
    # the integration task now completes; the next stand-up only reports what is new
    fake_server.replies = [act("finish", summary="feed ready")]
    assert factory.orchestrator.run_once() == "succeeded"
    second = me.prepare(pid, organizer="pm")
    m2 = me.get(second)
    assert m2["previous_meeting_id"] == first and m2["summary"]["last_meeting"] == me.get(first)["period_end"]
    assert [c["task_id"] for c in m2["summary"]["facts"]["enterprise_integration"]["completed"]] == [dep]
    cmp = me.compare(second)
    assert not cmp["baseline"] and any(b["task_id"] == waiting for b in cmp["resolved_blockers"])
    b = factory.db.one("SELECT * FROM blockers WHERE task_id=?", (waiting,))
    assert b["status"] == "resolved" and "now succeeded" in b["resolution_evidence"]

    # manual blocker, chain and escalation
    bid = factory.blockers.create_manual(project_id=pid, description="DB2 test environment is down",
                                         waiting_on_type="role", waiting_on="integration_engineer",
                                         required_action="Restore DB2 test", severity="high", user="pm")
    assert factory.blockers.chain(bid)["root"]["id"] == bid
    factory.db.execute("UPDATE blockers SET created_at=? WHERE id=?",
                       ((datetime.now(timezone.utc) - timedelta(hours=30)).isoformat(), bid))
    out = factory.blockers.sync(pid)
    assert out["escalated"] >= 1
    assert any(n["kind"].startswith("blocker") for n in factory.notifier.for_user("x", ["project_manager"]))


def test_schedule_prepares_then_reports_asynchronously(factory, fake_server):
    pid, *_ = build_history(factory, fake_server)
    me = factory.meetings
    sid = me.create_schedule(pid, actor="pm", time_of_day="09:00", tz="+04:00", weekdays=[0, 1, 2, 3, 4, 5, 6],
                             recipients=["project_manager"])
    s = me.schedules(pid)[0]
    nr = datetime.fromisoformat(s["next_run_at"])
    assert nr.astimezone(timezone(timedelta(hours=4))).hour == 9
    with pytest.raises(MeetingError):
        me.create_schedule(pid, actor="pm", time_of_day="25:00")
    with pytest.raises(MeetingError):
        me.create_schedule(pid, actor="pm", time_of_day="09:00", tz="Mars/Base")
    [mid] = me.tick(now=nr + timedelta(seconds=1))
    assert me.get(mid)["status"] == "ready"  # prepared; nothing is spoken until a person starts it
    assert me.turns(mid) == []
    assert me.tick(now=nr + timedelta(minutes=90)) == []
    assert me.get(mid)["status"] == "reported" and me.turns(mid)
    assert json.loads(factory.db.one("SELECT weekdays FROM standup_schedules WHERE id=?", (sid,))["weekdays"])


def test_standup_api_permissions_and_exports(factory, fake_server):
    from fastapi.testclient import TestClient

    from aai.web.server import create_app
    from test_api import login

    pid, done, dep, waiting = build_history(factory, fake_server)
    factory.users.create("pm", "Pm!Manager2026", roles=["project_manager"], projects=[pid])
    factory.users.create("dev", "Dev!Eloper2026", roles=["developer"], projects=[pid])
    with TestClient(create_app(factory, start_workers=False)) as c:
        login(c, "dev", "Dev!Eloper2026")
        assert c.post(f"/api/projects/{pid}/standup/meetings", json={}).status_code == 403  # no standup.run
        assert c.patch("/api/agents/identities/backend_development", json={"display_name": "X"}).status_code == 403
        login(c, "pm", "Pm!Manager2026")
        assert c.post("/api/agents/identities-example-team").status_code == 200
        r = c.post(f"/api/projects/{pid}/standup/meetings", json={"kind": "daily", "language": "bilingual"})
        assert r.status_code == 200, r.text
        v = r.json()
        mid = v["id"]
        assert v["status"] == "ready" and {x["name"] for x in v["cards"]} >= {"Adam", "Alex", "Ahmed", "Zaid"}
        v = c.post(f"/api/meetings/{mid}/control/start").json()
        assert {t["language"] for t in v["turns"]} == {"en", "ar"}
        r = c.post(f"/api/meetings/{mid}/ask", json={"question": "ماذا أنجزت؟", "target": "backend_development"})
        assert "Trip status API" in r.json()["turns"][-1]["text"] and r.json()["turns"][-1]["language"] == "ar"
        r = c.post(f"/api/meetings/{mid}/instruct", json={"action": "prioritize",
                                                          "args": {"task_id": waiting, "priority": 2}})
        assert r.status_code == 200, r.text
        c.post(f"/api/meetings/{mid}/instruct", json={"action": "remind", "args": {
            "recipient_type": "role", "recipient": "project_manager", "text": "Follow up DB2"}})
        c.post(f"/api/meetings/{mid}/action-items", json={"text": "Share DB2 schema", "owner": "integration_engineer",
                                                           "owner_type": "role"})
        assert c.post(f"/api/meetings/{mid}/control/end").json()["status"] == "ended"
        assert "Share DB2 schema" in c.get(f"/api/meetings/{mid}/minutes.csv").text
        h = c.get(f"/api/meetings/{mid}/minutes.html?lang=ar")
        assert h.status_code == 200 and "attachment" in h.headers["content-disposition"] and "dir='rtl'" in h.text
        assert c.get(f"/api/projects/{pid}/blockers?sync=true").json()[0]["agent_name"] == "Ahmed"
        assert c.get(f"/api/projects/{pid}/standup").json()["meetings"][0]["id"] == mid
        notes = c.get("/api/notifications").json()
        assert any(n["kind"] == "meeting_reminder" for n in notes)
        assert c.post(f"/api/notifications/{notes[0]['id']}/read").status_code == 200
        assert not c.get("/api/notifications?unread=true").json()
