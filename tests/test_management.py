"""Management Command Center and Agent Performance Scorecard: answers come from real task records."""

from __future__ import annotations

import sys
from pathlib import Path

from conftest import act

from aai.management.command_center import classify

PY = Path(sys.executable).name


def _run_tasks(f, fake_server):
    o = f.orchestrator
    pid = o.create_project(name="Fleet", created_by="admin", automation_mode="fully_automatic")
    other = o.create_project(name="Secret HR", created_by="admin", automation_mode="fully_automatic")
    (o.workspace(pid) / "test_greet.py").write_text("import hello\nassert hello.greet() == 'hi'\n")
    fake_server.replies = [act("write_file", path="hello.py", content="def greet():\n    return 'hi'\n"),
                           act("finish", summary="greet implemented")]
    good = o.create_task(project_id=pid, title="Add greet", agent_id="backend_development",
                         verify_commands=[[PY, "test_greet.py"], [PY, "-m", "py_compile", "hello.py"]], created_by="admin")
    assert o.run_once() == "succeeded"
    fake_server.replies = lambda body: act("finish", summary="claimed")
    bad = o.create_task(project_id=pid, title="never passes", agent_id="backend_development", created_by="admin",
                        verify_commands=[[PY, "-c", "raise SystemExit(2)"]], max_attempts=1)
    o.run_until_idle()
    o.create_task(project_id=other, title="Payroll export", agent_id="autonomous_coding", created_by="admin")
    return pid, other, good, bad


def test_scorecard_is_quality_weighted_from_records(factory, fake_server):
    f = factory
    pid, other, good, bad = _run_tasks(f, fake_server)
    rows = f.scorecard.compute(project_ids=[pid])
    be = next(r for r in rows if r["key"] == "backend_development")
    assert be["assigned"] == 2 and be["verified_successful"] == 1 and be["failed"] == 1
    assert be["tests_run"] >= 1 and be["builds_run"] >= 1 and be["build_success"] == 1.0
    # quality is the complexity-weighted share of finished work that was verified, never lines of code
    m_good = f.scorecard.task_measures(f.orchestrator.task(good), f.scorecard._events([good])[good])
    m_bad = f.scorecard.task_measures(f.orchestrator.task(bad), f.scorecard._events([bad])[bad])
    assert m_good["verified"] and not m_bad["verified"] and m_good["complexity"] > m_bad["complexity"]
    assert be["quality_score"] == round(m_good["complexity"] / (m_good["complexity"] + m_bad["complexity"]), 3)
    assert any("defects introduced" in x for x in be["not_measured"])
    assert be["recommendations"][0]["area"] == "data"  # fewer than 3 tasks
    # the other project's agent is not visible in this scope
    assert all(r["key"] != "autonomous_coding" for r in rows)
    by_model = f.scorecard.compute(project_ids=[pid], group="model")
    assert by_model and all("recommendations" not in r for r in by_model)


def test_scorecard_recommendations():
    from aai.management.scorecard import Scorecard
    base = {"assigned": 10, "completed": 2, "failed": 6, "invalid_replies": 12, "llm_errors": 0,
            "first_time_right": 0.2, "test_success": None, "retry_frequency": 0.8, "blocked_calls": 2,
            "tool_error_rate": 0.5, "avg_wait_seconds": 3600}
    areas = {r["area"] for r in Scorecard.recommend(base)}
    assert {"model selection", "testing strategy", "execution strategy", "tool configuration",
            "context retrieval", "agent instructions"} <= areas


def test_classify_english_and_arabic():
    assert classify("Which projects are delayed?") == "delayed"
    assert classify("Which agents are blocked?") == "blocked_agents"
    assert classify("How many defects were fixed this week?") == "defects"
    assert classify("Which project has the highest security risk?") == "security"
    assert classify("ما هي المشاريع المتأخرة؟") == "delayed"
    assert classify("كم عدد الموافقات المعلقة") == "approvals"
    assert classify("tell me a joke") is None


def test_command_center_answers_with_references_and_scope(factory, fake_server):
    f = factory
    pid, other, good, bad = _run_tasks(f, fake_server)
    res = f.command.ask("Which projects are active? status please", user="pm", project_ids=[pid])
    assert res["mode"] == "records" and res["intent"] == "status" and res["scope"] == ["Fleet"]
    assert "Secret HR" not in str(res)
    fact = res["facts"][0]
    assert fact["status"] == "verified" and fact["references"][0]["link"] == f"#/projects/{pid}"
    res = f.command.ask("Which projects have the highest security risk?", user="pm", project_ids=[pid])
    assert res["facts"][0]["status"] == "unavailable"  # no scan yet: said so, not guessed
    res = f.command.ask("What is consuming the GPU?", user="pm", project_ids=[pid])
    assert any(x["status"] == "unavailable" for x in res["facts"])
    res = f.command.ask("Show build and test results", user="pm", project_ids=[pid])
    assert ": 1 passed," in res["answer"] and "verification runs" in res["answer"]
    for q in ("Which projects are delayed?", "Which agents are blocked?", "pending approvals",
              "defects fixed this week", "ready for demonstration", "ready for production", "java projects",
              "recent deployments", "last meeting", "agent performance", "weekly report"):
        r = f.command.ask(q, user="pm", project_ids=[pid])
        assert r["mode"] == "records" and r["intent"], q
    # unknown question: the local model answers from numbered records and cites them
    fake_server.replies = ["Fleet has one failed task [1]."]
    r = f.command.ask("Write a short note for the board", user="pm", project_ids=[pid])
    assert r["mode"] == "model_summary" and r["facts"]
    assert len(f.command.history("pm")) == 16 and f.command.history("someone_else") == []


def test_command_and_scorecard_api_permissions(factory, fake_server):
    from fastapi.testclient import TestClient

    from aai.web.server import create_app
    from test_api import login
    f = factory
    pid, other, good, bad = _run_tasks(f, fake_server)
    f.users.create("pm1", "Pr0ject!Mgr2026", roles=["project_manager"], projects=[pid])
    f.users.create("dev1", "Dev3loper!2026", roles=["developer"], projects=[pid])
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "dev1", "Dev3loper!2026")
        assert c.post("/api/command/ask", json={"question": "status"}).status_code == 403
        assert c.get("/api/scorecard").status_code == 403
        login(c, "pm1", "Pr0ject!Mgr2026")
        r = c.post("/api/command/ask", json={"question": "project status"}).json()
        assert r["scope"] == ["Fleet"]
        sc = c.get("/api/scorecard?group=agent&days=30").json()
        assert [x["key"] for x in sc["rows"]] == ["backend_development"]
        assert c.get("/api/scorecard?group=x").status_code == 400
        assert len(c.get("/api/command/history").json()) == 1
