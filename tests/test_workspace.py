"""Development Workspace: explorer and editor with safe paths, search, checkpoints taken before agent tasks,
change review (accept, reject, accept selected blocks, revert), commands with the allow-list, agent chat with
answers from history and confirmed orchestrator plans."""

import sys
from pathlib import Path

import pytest

from aai.workspace.chat import ChatError
from aai.workspace.checkpoints import CheckpointError
from conftest import act

PY = Path(sys.executable).name


def project(f):
    o = f.orchestrator
    pid = o.create_project(name="Fleet", created_by="admin", automation_mode="fully_automatic")
    ws = o.workspace(pid)
    (ws / "src").mkdir(parents=True)
    (ws / "src/eligibility.py").write_text("def eligible(d):\n    return True\n\n\ndef reason(d):\n    return ''\n")
    (ws / "src/report.py").write_text("from eligibility import eligible\n\nTITLE = 'Report'\n")
    return pid


def test_explorer_editor_search_and_paths(factory):
    pid = project(factory)
    wf = factory.ws_files
    assert {f["path"] for f in wf.tree(pid)} == {"src/eligibility.py", "src/report.py"}
    assert wf.read(pid, "src/report.py")["language"] == "python"
    for bad in ("../x.py", "/etc/passwd", ".git/config"):
        with pytest.raises(Exception):
            wf.write(pid, bad, "x", actor="dev", checkpoints=factory.checkpoints)
    r = wf.write(pid, "src/new.py", "VALUE = 1\n", actor="dev", checkpoints=factory.checkpoints)
    assert r["checkpoint"] and wf.read(pid, "src/new.py")["content"] == "VALUE = 1\n"
    assert wf.find_files(pid, "elig") == ["src/eligibility.py"]
    hits = wf.grep(pid, "eligible")
    assert {(h["path"], h["line"]) for h in hits} == {("src/eligibility.py", 1), ("src/report.py", 1)}
    factory.knowledge.index(pid, factory.orchestrator.workspace(pid))
    assert wf.symbols(pid, "eligib")[0]["name"] == "eligible"
    deps = wf.dependencies(pid, "src/report.py")
    assert deps["imports"][0]["files"] == ["src/eligibility.py"]
    assert "src/report.py" in wf.dependencies(pid, "src/eligibility.py")["imported_by"]
    out = wf.run(pid, [PY, "-c", "print('built ok')"], actor="dev")
    assert out["ok"] and "built ok" in out["output"]
    with pytest.raises(CheckpointError):
        wf.run(pid, ["cmd", "/c", "dir"], actor="dev")  # shells are refused


def test_agent_changes_review_accept_selected_reject_revert(factory, fake_server):
    pid = project(factory)
    o, cps = factory.orchestrator, factory.checkpoints
    new = "def eligible(d):\n    return d['medical_valid']\n\n\ndef reason(d):\n    return 'medical'\n"
    fake_server.replies = [act("write_file", path="src/eligibility.py", content=new),
                           act("write_file", path="src/extra.py", content="X = 1\n"),
                           act("finish", summary="done")]
    tid = o.create_task(project_id=pid, title="Eligibility rule", agent_id="backend_development", created_by="admin")
    assert o.run_once() == "succeeded"
    cp = cps.for_task(tid)
    assert cp and cp["label"].startswith(f"Before task #{tid}")
    ch = {c["path"]: c["status"] for c in cps.changes(cp["id"])}
    assert ch == {"src/eligibility.py": "modified", "src/extra.py": "added"}
    d = cps.file_diff(cp["id"], "src/eligibility.py")
    assert len(d["hunks"]) == 2
    # keep the first change block only
    cps.apply_selected(cp["id"], "src/eligibility.py", [d["hunks"][0]["id"]], actor="lead")
    text = (o.workspace(pid) / "src/eligibility.py").read_text()
    assert "medical_valid" in text and "return ''" in text and "'medical'" not in text
    # reject the added file
    assert cps.restore(cp["id"], actor="lead", paths=["src/extra.py"]) == ["src/extra.py"]
    assert not (o.workspace(pid) / "src/extra.py").exists()
    # revert everything to the checkpoint, then the revert itself can be undone from the safety checkpoint
    cps.restore(cp["id"], actor="lead")
    assert (o.workspace(pid) / "src/eligibility.py").read_text().endswith("return ''\n")
    safety = cps.list(pid)[0]
    assert safety["label"].startswith("Before restoring")
    cps.restore(safety["id"], actor="lead")
    assert "medical_valid" in (o.workspace(pid) / "src/eligibility.py").read_text()


def test_writes_refused_while_agent_runs(factory):
    pid = project(factory)
    o = factory.orchestrator
    tid = o.create_task(project_id=pid, title="busy", agent_id="backend_development", created_by="admin")
    factory.db.execute("UPDATE tasks SET status='running' WHERE id=?", (tid,))
    cid = factory.checkpoints.create(pid, label="x", actor="dev")
    with pytest.raises(CheckpointError, match="running"):
        factory.ws_files.write(pid, "src/a.py", "x", actor="dev", checkpoints=factory.checkpoints)
    with pytest.raises(CheckpointError, match="running"):
        factory.checkpoints.restore(cid, actor="dev")


def test_chat_answers_from_history_and_confirmed_plan(factory, fake_server):
    pid = project(factory)
    o, chat = factory.orchestrator, factory.chat
    fake_server.replies = [act("finish", summary="report skeleton")]
    done = o.create_task(project_id=pid, title="Reporting module skeleton", agent_id="backend_development",
                         created_by="admin")
    assert o.run_once() == "succeeded"
    rep = o.create_task(project_id=pid, title="Reporting module export", agent_id="backend_development",
                        created_by="admin")
    cid = chat.create(pid, title="Backend", participants=["backend_development", "database_development"], actor="dev")
    c = chat.post(cid, actor="dev", text="What did you complete?", target="backend_development")
    assert "Reporting module skeleton" in c["messages"][-1]["text"] and c["messages"][-1]["evidence"] == [f"task:{done}"]
    c = chat.post(cid, actor="dev", text="What are you waiting for?", target="all")
    assert [m["author"] for m in c["messages"][-2:]] == ["backend_development", "database_development"]
    fake_server.fail_times = 50  # no model: rule-based planner
    c = chat.post(cid, actor="dev", target="backend_development",
                  text="Development Agent, stop working on the reporting module temporarily and investigate the"
                       " driver eligibility defect.")
    fake_server.fail_times = 0
    plan_msg = c["messages"][-1]
    assert plan_msg["status"] == "proposed" and plan_msg["author"] == "master_orchestrator"
    steps = plan_msg["plan"]["steps"]
    assert steps[0] == {"action": "pause", "task_id": rep, "title": "Reporting module export", "status": "queued",
                        "agent_id": "backend_development"}
    assert steps[1]["action"] == "create_task" and "driver eligibility defect" in steps[1]["title"]
    with pytest.raises(PermissionError):
        chat.confirm(plan_msg["id"], actor="viewer", roles=["viewer"], accept=True)
    c = chat.confirm(plan_msg["id"], actor="dev", roles=["developer"], accept=True)
    assert o.task(rep)["status"] == "paused"
    new = [t for t in o.tasks(pid) if "eligibility defect" in t["title"]][0]
    assert new["priority"] == 1 and c["messages"][-1]["evidence"] == [f"task:{rep}", f"task:{new['id']}"]
    with pytest.raises(ChatError):
        chat.confirm(plan_msg["id"], actor="dev", roles=["developer"], accept=True)  # applied once only
    # history is kept per project
    assert chat.conversations(pid)[0]["id"] == cid and len(chat.get(cid)["messages"]) >= 8


def test_workspace_api(factory):
    from fastapi.testclient import TestClient

    from aai.web.server import create_app
    from test_api import login
    pid = project(factory)
    factory.users.create("dev", "Dev!Eloper2026", roles=["developer"], projects=[pid])
    factory.users.create("viewer1", "View!er2026xx", roles=["viewer"], projects=[pid])
    with TestClient(create_app(factory, start_workers=False)) as c:
        login(c, "viewer1", "View!er2026xx")
        assert c.get(f"/api/projects/{pid}/ws/tree").status_code == 200
        assert c.put(f"/api/projects/{pid}/ws/file", json={"path": "a.py", "content": "x"}).status_code == 403
        login(c, "dev", "Dev!Eloper2026")
        cp = c.post(f"/api/projects/{pid}/ws/checkpoints", json={"note": "start"}).json()["id"]
        assert c.put(f"/api/projects/{pid}/ws/file", json={"path": "src/report.py", "content": "TITLE = 'R2'\n"}).status_code == 200
        assert c.put(f"/api/projects/{pid}/ws/file", json={"path": "../evil.py", "content": "x"}).status_code == 400
        ch = c.get(f"/api/ws/checkpoints/{cp}/changes").json()["changes"]
        assert ch == [{"path": "src/report.py", "status": "modified"}]
        assert c.get(f"/api/ws/checkpoints/{cp}/diff?path=src/report.py").json()["hunks"]
        assert c.post(f"/api/ws/checkpoints/{cp}/review", json={"action": "reject", "paths": ["src/report.py"]}).json()["restored"] == ["src/report.py"]
        assert c.get(f"/api/projects/{pid}/ws/search?q=TITLE").json()[0]["path"] == "src/report.py"
        r = c.post(f"/api/projects/{pid}/ws/run", json={"argv": ["powershell", "-c", "dir"]})
        assert r.status_code == 400
        conv = c.post(f"/api/projects/{pid}/ws/conversations", json={"title": "t", "participants": ["backend_development"]}).json()
        r = c.post(f"/api/ws/conversations/{conv['id']}/messages", json={"text": "What is next?", "target": "backend_development"})
        assert "nothing to work on" in r.json()["messages"][-1]["text"]
