"""A crew for the tests of the AI team: it answers instead of the language model, with the real tools, in the real folders.

Everything around it is the product: the queue, the scope limits, Git, the build, the checks, the reviews and the merges."""

from __future__ import annotations

import json
from typing import Any, Callable

from aai.harness.loop import RunResult
from aai.security.auth import User
from tests.conftest import act  # noqa: F401 - for the tests that use the model too

REQUEST = "A small shop application: staff keep products and take orders. Two roles: seller and manager."


def story(sid: str, epic: str, feature: str = "", depends: list[str] | None = None) -> dict[str, Any]:
    return {"id": sid, "epic": epic, "feature": feature or epic, "title": f"{epic} story {sid}", "as_a": "seller", "i_want": f"to work with {epic.lower()}",
            "so_that": "customers are served", "acceptance_criteria": [f"A {epic.lower()} record is saved and shown again"], "depends_on": depends or [], "priority": 2}


STORIES = [story("US-1", "Products"), story("US-2", "Orders")]
REQUIREMENTS = "# Shop\n\nSellers keep products and take orders. Managers see all. A product has a code, a name and a price.\n" * 3
TEXT = "# Document\n\n" + "This section describes the real decision for the shop: products and orders have their own folder. " * 5
VERIFY = [["python", "-m", "pytest", "-q"]]


def members(*codes: str, **extra: dict[str, Any]) -> list[dict[str, Any]]:
    role = {"BA": "business_analyst", "ARCH": "solution_architect", "UX": "ui_ux_designer", "DEV": "developer", "TEST": "tester", "QA": "qa_automation",
            "PERF": "performance_tester", "OPS": "devops_engineer", "DOC": "technical_writer"}
    return [{"code": c, "role": role[c.split("-")[0]], **extra.get(c.replace("-", "_"), {})} for c in codes]


class Crew:
    """``on``: {(kind of run, ref or kind of task): function(crew)} replaces what a member does by default."""

    def __init__(self, factory: Any, stories: list[dict[str, Any]] | None = None) -> None:
        self.f, self.e, self.stories = factory, factory.teams, stories or STORIES
        self.on: dict[tuple[str, str], Callable[[Crew], Any]] = {}
        self.seen: list[tuple[str, str, str]] = []  # (member, kind of run, task ref)
        self.at_once: list[int] = []
        self.texts: list[str] = []
        factory.orchestrator.runner = self
        factory.teams.inline = True
        self.boss = factory.users.create("boss", "B0ss!Passw0rd26", roles=["administrator", "product_owner", "technical_lead", "qa_lead"])

    # --- the runner interface of the orchestrator
    def run(self, agent: Any, task: dict[str, Any], ctx: Any, hooks: Any = None, resume_state: Any = None) -> RunResult:
        run = ctx.services["team"]["run"]
        self.agent, self.ctx, self.record, self.text = agent, ctx, run, task["instructions"] + "\n" + (task.get("context") or "")
        self.texts.append(self.text)
        self.job = self.e.task(run["team_task_id"])
        ref = self.job["data"]["ref"]
        self.seen.append((self.e.code(run["member_id"]) or "AAI-REVIEW", run["kind"], ref))
        kind = "work" if run["kind"] in ("rework", "resolve") else run["kind"]
        do = next((self.on[k] for k in ((run["kind"], ref), (kind, ref), (run["kind"], self.job["kind"]), (kind, self.job["kind"])) if k in self.on), None)
        out = (do or getattr(self, kind))(self)
        unmet = self.f.orchestrator._deliverable_check(task["id"]) or hooks.finish_check()
        if isinstance(out, RunResult):
            return out
        return RunResult("failed", "", 1, error=f"NOT DONE: {unmet}") if unmet else RunResult("succeeded", out or "Done as asked.", 1)

    # --- tools, exactly as an agent calls them
    def use(self, name: str, /, **args: Any) -> Any:
        return self.f.registry.execute(self.ctx, name, args)

    def write(self, path: str, text: str) -> Any:
        return self.use("write_file", path=path, content=text)

    # --- what each member does when a test says nothing else
    def work(self, _c: Any) -> str:
        kind, data, slug = self.job["kind"], self.job["data"], (self.job["data"].get("slug") or "x").replace("-", "_")
        if kind == "requirements":
            assert self.use("save_artifact", kind="requirements", content=REQUIREMENTS).ok
        elif kind == "stories":
            r = self.use("save_artifact", kind="user_stories", content=json.dumps(self.stories))
            assert r.ok, r.output
        elif kind == "test_design":
            r = self.use("save_artifact", kind="test_cases", content=json.dumps([
                {"id": f"TC-{s['id']}", "story_id": s["id"], "title": f"Save and show {s['epic']}", "type": "functional", "test_data": {"code": "A1"},
                 "steps": [{"action": "Save the record", "expected": "The record is shown"}]} for s in self.stories]))
            assert r.ok, r.output
        elif kind == "manual":
            assert self.use("save_artifact", kind="user_manual", content="# Manual\n\n## Products {#products}\n\n" + "Open the page and save the product. " * 10).ok
        elif data.get("document"):
            assert self.use("team_document", content=TEXT).ok
        elif kind in ("test", "automation"):
            assert self.write(f"tests/test_accept_{slug}.py", "from pathlib import Path\n\n\ndef test_there():\n    assert list(Path('shop').glob('*.py'))\n").ok
        else:
            assert self.write(f"shop/{slug}.py", f"NAME = '{slug}'\n\n\ndef save(x):\n    return x\n").ok
            assert self.write(f"tests/test_{slug}.py", f"from shop.{slug} import save\n\n\ndef test_save():\n    assert save(1) == 1\n").ok
        return f"{kind} done"

    def review(self, _c: Any) -> None:
        assert self.use("team_review", verdict="approve", findings="Read and tested.").ok

    retest = review

    def answer(self, _c: Any) -> None:
        assert self.use("team_message", kind="answer", to="", text="The price has two decimals (REQUIREMENTS.md).").ok

    # --- running the team
    def project(self, **kw: Any) -> int:
        tech = {"id": "python", "language": "python", "details": {"framework": "none"}, "verify": VERIFY}
        return self.f.orchestrator.create_project(name=kw.pop("name", "Shop"), description=kw.pop("description", REQUEST), technology=kw.pop("technology", tech),
                                                  created_by="boss", automation_mode=kw.pop("mode", "semi_automatic"), **kw)

    def start(self, *codes: str, pid: int | None = None, settings: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
        self.pid = pid or self.project()
        t = self.e.create(self.pid, members(*(codes or ("BA-01", "DEV-01", "DEV-02", "TEST-01")), **extra), user=self.boss, settings=settings, confirmed=pid is not None)
        self.tid = t["id"]
        return t

    def step(self) -> None:
        """The project manager looks once, then the agents work on everything that waits."""
        self.e.advance(self.tid)
        self.at_once.append(len(self.e._open_runs(self.tid)))
        self.f.orchestrator.run_until_idle()

    def approve_all(self, user: User | None = None) -> int:
        n = 0
        for a in self.f.approvals.list(status="pending", project_id=self.pid):
            self.f.approvals.decide(a["id"], user or self.boss, "approve", artifact_sha=a["artifact_hash"], comment="Read it, it is right.")
            n += 1
        return n

    def go(self, until: Callable[[], Any] | None = None, *, steps: int = 60, approve: bool = True) -> dict[str, Any]:
        for _ in range(steps):
            self.step()
            if until and until():
                break
            if approve:
                self.approve_all()
            if not until and self.team["status"] in ("completed", "cancelled"):
                break
        else:
            raise AssertionError(f"not there after {steps} steps: {self.team['message']}\n" + "\n".join(
                f"{t['code']} {t['data']['ref']} {t['status']} {t['blocked_reason'][:300]}" for t in self.e.tasks(self.tid)))
        return self.team

    @property
    def team(self) -> dict[str, Any]:
        return self.e.team(self.tid)

    def by_ref(self, ref: str) -> dict[str, Any]:
        return next(t for t in self.e.tasks(self.tid) if t["data"]["ref"] == ref)

    def done(self, ref: str) -> bool:
        return any(t["data"]["ref"] == ref and t["status"] == "completed" for t in self.e.tasks(self.tid))

    def repo(self) -> Any:
        return self.e.repo(self.team)
