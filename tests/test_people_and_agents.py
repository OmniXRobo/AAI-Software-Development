"""People and agents in one project: pausing, edits by hand that nobody overwrites, live progress, one project's data."""

import hashlib
import threading
import time

import pytest
from conftest import act
from fastapi.testclient import TestClient
from test_api import login

from aai.harness import java_app
from aai.web.server import create_app
from aai.workspace import human

PW = "Str0ng!Passw0rd#1"


@pytest.fixture
def two(factory):
    """Two projects; dana may only see the first."""
    f = factory
    f.users.create("admin", PW, roles=["administrator"], projects=["*"])
    a, b = (f.orchestrator.create_project(name=n, created_by="admin", automation_mode="fully_automatic") for n in ("One", "Two"))
    f.users.create("dana", PW, roles=["developer"], projects=[a])
    return f, a, b


def web(f, user="admin"):
    c = TestClient(create_app(f, start_workers=False))
    login(c, user, PW)
    return c


def task(f, pid, **kw):
    return f.orchestrator.create_task(**{"project_id": pid, "title": "Work", "agent_id": "backend_development", "created_by": "admin", **kw})


# ------------------------------------------------------------------ pausing
def test_pause_ends_a_running_model_call_at_once_and_resume_loses_nothing(two, fake_server):
    f, a, _ = two
    o, asked, free = f.orchestrator, threading.Event(), threading.Event()
    answers = [act("write_file", path="hello.py", content="x = 1\n"), act("finish", summary="done")]

    def model(body):
        if not asked.is_set():
            asked.set()
            free.wait(30)  # a local model that writes for a long time
            return act("write_file", path="late.py", content="never\n")
        return answers.pop(0)
    fake_server.replies = model
    tid = task(f, a)
    done = []
    worker = threading.Thread(target=lambda: done.append(o.run_once()))
    worker.start()
    assert asked.wait(10)
    start = time.monotonic()
    held = o.hold(a, "admin")
    worker.join(10)
    assert done == ["paused"] and time.monotonic() - start < 8 and held["tasks"] == [tid]
    free.set()
    assert o.run_once() is None and o.task(tid)["status"] == "paused"  # nothing starts while the person edits
    assert not (o.workspace(a) / "late.py").exists()
    assert o.release(a, "admin") == [tid]
    assert o.run_once() == "succeeded" and o.task(tid)["attempts"] == 1
    assert (o.workspace(a) / "hello.py").read_text() == "x = 1\n"


def test_a_pause_is_for_one_project_and_leaves_earlier_pauses_alone(two, fake_server):
    f, a, b = two
    o = f.orchestrator
    early = task(f, a)
    o.control(early, "pause", "admin")
    waiting, other = task(f, a), task(f, b)
    o.hold(a, "admin")
    assert o.run_once() is not None and o.task(other)["status"] == "succeeded"
    assert o.run_once() is None and o.task(waiting)["status"] == "queued"
    o.release(a, "admin")
    assert o.run_once() and o.task(waiting)["status"] == "succeeded"
    assert o.task(early)["status"] == "paused"
    assert {"workspace.hold", "workspace.release"} <= {e["action"] for e in f.audit.list(limit=50)}


# ------------------------------------------------------------------ edits by hand
def test_saving_never_loses_somebody_elses_change(two):
    f, a, _ = two
    ws, c = f.orchestrator.workspace(a), web(f)
    (ws / "a.py").write_bytes(b"x = 1\r\ny = 2\r\n")
    got = c.get(f"/api/projects/{a}/ws/file?path=a.py").json()
    r = c.put(f"/api/projects/{a}/ws/file", json={"path": "a.py", "content": "x = 1\ny = 3\n", "base_sha": got["sha"]})
    assert r.status_code == 200 and (ws / "a.py").read_bytes() == b"x = 1\r\ny = 3\r\n"  # the file's own line ends
    assert r.json()["sha"] == hashlib.sha256((ws / "a.py").read_bytes()).hexdigest()
    r = c.put(f"/api/projects/{a}/ws/file", json={"path": "a.py", "content": "old", "base_sha": got["sha"]})
    assert r.status_code == 409 and b"y = 3" in (ws / "a.py").read_bytes()
    r = c.put(f"/api/projects/{a}/ws/file", json={"path": "a.py", "content": "", "new": True})
    assert r.status_code >= 400 and b"y = 3" in (ws / "a.py").read_bytes()
    assert c.get(f"/api/projects/{a}/ws/tree").json()["by_hand"]["a.py"]["by"] == "admin"
    assert not any(x["path"].startswith(human.FOLDER) for x in c.get(f"/api/projects/{a}/ws/tree").json()["files"])


def test_a_deleted_file_can_be_brought_back_and_a_running_task_blocks_saving(two):
    f, a, _ = two
    ws, c = f.orchestrator.workspace(a), web(f)
    (ws / "b.py").write_text("keep = 1\n")
    cp = c.delete(f"/api/projects/{a}/ws/file?path=b.py").json()["checkpoint"]
    assert not (ws / "b.py").exists()
    assert c.post(f"/api/ws/checkpoints/{cp}/review", json={"action": "revert"}).status_code == 200
    assert (ws / "b.py").read_text() == "keep = 1\n"
    tid = task(f, a)
    f.db.execute("UPDATE tasks SET status='running' WHERE id=?", (tid,))
    r = c.put(f"/api/projects/{a}/ws/file", json={"path": "b.py", "content": "x"})
    assert r.status_code >= 400 and "Pause agents and edit" in r.text


def test_an_agent_reads_a_persons_version_before_it_changes_the_file(two, fake_server):
    f, a, _ = two
    o, ws = f.orchestrator, f.orchestrator.workspace(a)
    (ws / "fee.py").write_text("FEE = 12  # agreed with finance\n")
    human.remember(ws, "fee.py", by="dana", at="2026-12-24T00:00:00+00:00")
    seen = []
    script = [act("write_file", path="fee.py", content="FEE = 10\n"), act("read_file", path="fee.py"),
              act("write_file", path="fee.py", content="FEE = 12  # agreed with finance\nTAX = 5\n"), act("finish", summary="ok")]

    def model(body):
        seen.append("\n".join(str(m["content"]) for m in body["messages"]))
        return script.pop(0) if script else act("finish", summary="ok")
    fake_server.replies = model
    tid = task(f, a)
    assert o.run_once() == "succeeded"
    assert "fee.py" in seen[0] and "by hand" in seen[0]
    looks = [e["data"] for e in o.events(tid) if e["kind"] == "observation"]
    assert not looks[0]["ok"] and "dana changed fee.py by hand" in looks[0]["output"]
    assert (ws / "fee.py").read_text() == "FEE = 12  # agreed with finance\nTAX = 5\n"
    assert not human.owns(ws, "fee.py")  # the agent built on it, so it is ordinary code again


def test_the_platforms_own_writers_keep_a_persons_file(two):
    f, a, _ = two
    ws = f.orchestrator.workspace(a)
    pom = ws / "pom.xml"
    text = "<project><!-- mine --><dependencies>\n</dependencies></project>\n"
    pom.write_text(text)
    java_app.ensure_pom(ws)
    changed_without_protection = pom.read_text() != text
    pom.write_text(text)
    human.remember(ws, "pom.xml", by="dana", at="")
    java_app.ensure_pom(ws)
    assert changed_without_protection and pom.read_text() == text


# ------------------------------------------------------------------ live progress and one project's data
def test_live_shows_run_time_and_activity_without_file_contents(two):
    f, a, b = two
    tid = task(f, a, title="Build the booking screen")
    f.orchestrator.claim("w1")
    f.orchestrator.add_event(tid, "started", {})
    f.orchestrator.add_event(tid, "action", {"step": 1, "tool": "write_file", "args": {"path": "a/B.java", "content": "hidden"}})
    c = web(f)
    d = c.get("/api/live").json()
    x = d["tasks"][0]
    assert (x["id"], x["doing"], x["tool"], x["target"]) == (tid, "tool", "write_file", "a/B.java")
    assert 0 <= x["run_seconds"] < 60 and "hidden" not in str(d) and len(d["projects"]) == 2
    assert c.get(f"/api/live?project_id={b}").json()["tasks"] == []
    f.orchestrator.add_event(tid, "observation", {"ok": True})
    assert c.get("/api/live").json()["tasks"][0]["doing"] == "thinking"


def test_every_filter_gives_one_projects_data_and_respects_access(two):
    f, a, b = two
    for pid, name in ((a, "first"), (b, "second")):
        t = task(f, pid, title=name, requires_approval=True)
        assert f.orchestrator.task(t)["status"] == "waiting_approval"
    c, dana = web(f), web(f, "dana")
    assert len(c.get("/api/approvals").json()) == 2
    assert [x["project_id"] for x in c.get(f"/api/approvals?project_id={b}").json()] == [b]
    d = c.get(f"/api/dashboard?project_id={b}").json()
    assert (d["projects_total"], d["approvals_pending"], d["approvals_pending_all"]) == (1, 1, 2)
    assert {r["project_id"] for r in c.get(f"/api/audit?project_id={b}").json()["records"]} == {b}
    paths = ["/api/dashboard", "/api/approvals", "/api/live", "/api/cicd", "/api/applications", "/api/notifications", "/api/audit", "/api/reports"]
    for path in paths:
        assert c.get(f"{path}?project_id={a}").status_code == 200, path
        if path != "/api/notifications":  # these are always the person's own
            assert dana.get(f"{path}?project_id={b}").status_code in (403, 404), path
    assert dana.post(f"/api/projects/{b}/ws/hold").status_code in (403, 404)
    assert dana.get(f"/api/projects/{b}/ws/jobs").status_code in (403, 404)


# ------------------------------------------------------------------ causes found in the user's log
def test_an_invented_agent_is_answered_with_the_real_ones(two, fake_server):
    f, a, _ = two
    fake_server.replies = [act("delegate", agent_id="Backend Developer", title="x", instructions="y"),
                           act("finish", summary="ok")]
    tid = task(f, a, agent_id="master_orchestrator")
    f.orchestrator.run_once()
    out = next(e["data"] for e in f.orchestrator.events(tid) if e["kind"] == "observation")
    assert not out["ok"] and "There is no agent 'Backend Developer'" in out["output"] and "backend_development" in out["output"]


def test_run_and_debug_requests_are_checked(two):
    f, a, _ = two
    c = web(f)
    assert c.post(f"/api/projects/{a}/ws/jobs", json={"kind": "format_disk"}).status_code == 422
    r = c.post(f"/api/projects/{a}/ws/jobs", json={"kind": "test", "file": "../../etc/passwd"})
    assert r.status_code in (400, 403, 409, 422) and "root:" not in r.text
    assert c.get("/api/ws/jobs/99").status_code in (400, 404)
