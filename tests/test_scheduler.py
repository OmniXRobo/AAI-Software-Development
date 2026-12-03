from datetime import datetime, timedelta, timezone

import pytest

from aai.orchestrator.engine import OrchestratorError


def _project(f):
    return f.orchestrator.create_project(name="Sched", created_by="admin", automation_mode="fully_automatic")


def test_due_schedule_creates_a_real_task_and_never_overlaps(factory):
    s, o = factory.scheduler, factory.orchestrator
    pid = _project(factory)
    sid = s.create(project_id=pid, name="Nightly review", interval_minutes=60, created_by="admin",
                   template={"title": "Review", "agent_id": "code_review"})
    now = datetime.now(timezone.utc)  # after create: the first run is due "now" as stored by create()
    first = s.tick(now)
    assert len(first) == 1 and "task_id" in first[0]
    tid = first[0]["task_id"]
    assert o.task(tid)["status"] == "queued" and o.task(tid)["title"] == "Review (scheduled)"
    # not due yet
    assert s.tick(now + timedelta(minutes=30)) == []
    # due again but the previous run is still queued -> skipped, recorded
    skipped = s.tick(now + timedelta(minutes=61))
    assert skipped == [{"schedule_id": sid, "skipped": "previous run still active"}]
    assert o.run_once() == "succeeded"
    again = s.tick(now + timedelta(minutes=125))
    assert again[0]["task_id"] != tid
    actions = [e["action"] for e in factory.audit.list(limit=50)]
    assert {"schedule.create", "schedule.run", "schedule.skipped"} <= set(actions)


def test_no_catch_up_storm_and_kill_switch_and_disable(factory):
    s, o = factory.scheduler, factory.orchestrator
    pid = _project(factory)
    long_ago = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    sid = s.create(project_id=pid, name="Hourly", interval_minutes=60, created_by="admin", first_run_at=long_ago,
                   template={"title": "Check", "agent_id": "code_review"})
    o.set_kill_switch(True, "admin")
    assert s.tick() == []
    o.set_kill_switch(False, "admin")
    assert len(s.tick()) == 1  # one run after 3 days down, not 72
    assert _parse_next(s.get(sid)) > datetime.now(timezone.utc)
    s.set_enabled(sid, False, "admin")
    assert s.tick(datetime.now(timezone.utc) + timedelta(days=1)) == []


def _parse_next(sched):
    return datetime.fromisoformat(sched["next_run_at"])


def test_schedule_validation(factory):
    s = factory.scheduler
    pid = _project(factory)
    with pytest.raises(OrchestratorError):
        s.create(project_id=pid, name="x", interval_minutes=1, created_by="a", template={"title": "t", "agent_id": "code_review"})
    with pytest.raises(OrchestratorError):
        s.create(project_id=pid, name="x", interval_minutes=10, created_by="a", template={"title": "t", "agent_id": "nope"})
    with pytest.raises(OrchestratorError):
        s.create(project_id=pid, name="x", interval_minutes=10, created_by="a",
                 template={"title": "t", "agent_id": "code_review", "created_by": "someone-else"})


def test_scheduled_gated_task_still_needs_approval(factory):
    s, o = factory.scheduler, factory.orchestrator
    pid = o.create_project(name="Semi", created_by="admin", automation_mode="semi_automatic")
    s.create(project_id=pid, name="BRD refresh", interval_minutes=1440, created_by="admin",
             template={"title": "BRD", "agent_id": "business_requirements"})
    tid = s.tick()[0]["task_id"]
    assert o.task(tid)["status"] == "waiting_approval"
