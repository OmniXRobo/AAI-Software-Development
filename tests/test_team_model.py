"""One member of the AI team with the real agent loop: the model answers over HTTP, the tools, Git, the build and the merge are real."""

from __future__ import annotations

from typing import Any

from tests.conftest import act
from tests.team_crew import Crew


def test_a_developer_and_a_reviewer_work_through_the_model(factory, fake_server):
    real = factory.orchestrator.runner
    crew = Crew(factory)
    said: list[str] = []
    turn: dict[str, int] = {}

    def model(body: dict[str, Any]) -> str:
        text = "\n".join(str(m["content"]) for m in body["messages"])
        who = "review" if "team_review" in text else "work"
        said.append(text)
        n = turn[who] = turn.get(who, 0) + 1
        if who == "review":
            return act("team_review", verdict="approve", findings="The module is saved and tested.") if n == 1 else act("finish", summary="Reviewed.")
        return [act("write_file", path="shop/products.py", content="def save(x):\n    return x\n"),
                act("run_command", argv=["git", "push"]),
                act("write_file", path="../../outside.txt", content="x"),
                act("write_file", path="tests/test_products.py", content="from shop.products import save\n\n\ndef test_save():\n    assert save(1) == 1\n"),
                act("run_command", argv=["python", "-m", "pytest", "-q"])][n - 1] if n <= 5 else act("finish", summary="The products module is built and tested.")

    fake_server.replies = model
    script = crew.run

    def run(agent: Any, task: dict[str, Any], ctx: Any, hooks: Any = None, resume_state: Any = None) -> Any:
        mine = crew.e.task(ctx.services["team"]["run"]["team_task_id"])["data"]["ref"] == "dev:products"
        return (real.run if mine else script)(agent, task, ctx, hooks, resume_state)
    crew.run = run
    crew.start("BA-01", "DEV-01", "DEV-02")
    crew.go(lambda: crew.done("dev:products"))
    t = crew.by_ref("dev:products")
    runs = crew.f.db.query("SELECT r.kind, a.status FROM team_task_runs r JOIN tasks a ON a.id=r.task_id WHERE r.team_task_id=? ORDER BY r.id", (t["id"],))
    assert [r["kind"] for r in runs] == ["work", "review"] and all(r["status"] == "succeeded" for r in runs)
    assert "You are DEV-0" in said[0] and "ACCEPTANCE CRITERIA" in said[0]
    answers = said[turn["work"] - 1]
    assert "BLOCKED by policy" in answers.split('"git"')[1].split("RESULT")[1] and "outside the workspace" in answers
    assert not list(factory.orchestrator.workspaces.parent.rglob("outside.txt"))
    assert "def save" in (crew.repo().text(crew.team["integration_branch"], "shop/products.py") or "")
