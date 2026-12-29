"""The AI team from the request to the main branch, with real Git, builds, reviews and merges."""

from __future__ import annotations

import json

import pytest

from aai.pipeline.engine import PipelineError
from aai.team.roles import TeamError
from tests.team_crew import REQUIREMENTS, Crew, story


@pytest.fixture
def crew(factory):
    return Crew(factory)


def test_a_team_delivers_a_project_to_the_main_branch(crew):
    crew.start("BA-01", "ARCH-01", "DEV-01", "DEV-02", "TEST-01", "QA-01", "OPS-01", "DOC-01")
    team = crew.go()
    assert team["status"] == "completed", team["message"]
    root = crew.f.orchestrator.workspace(crew.pid)
    for f in ("docs/aai/REQUIREMENTS.md", "docs/architecture/API_CONTRACTS.md", "shop/products.py", "shop/orders.py", "tests/test_accept_products.py", "docs/deployment/DEPLOYMENT_GUIDE.md",
              "docs/aai/USER_MANUAL.md"):
        assert (root / f).is_file(), f
    tasks = crew.e.tasks(crew.tid)
    assert {t["status"] for t in tasks} == {"completed"}
    assert max(crew.at_once) >= 2  # the two modules were worked on side by side
    owners = {t["data"]["ref"]: t["member_id"] for t in tasks}
    assert owners["dev:products"] != owners["dev:orders"]
    for m in crew.f.db.query("SELECT * FROM team_merges"):  # nobody accepted work of their own
        assert m["status"] in ("merged", "closed")
        assert m["reviewed_by"] and m["reviewed_by"] != crew.e.code(m["member_id"])
    authors = crew.repo().git(root, "log", "--format=%an").stdout.split("\n")
    assert {"BA-01", "DEV-01", "DEV-02", "TEST-01"} <= set(authors)
    start = {"project_id": crew.pid, "request": "Deploy the shop", "created_by": crew.boss.username}
    with pytest.raises(PipelineError, match="AI team"):
        crew.f.pipelines.start(**start)
    crew.e.control(crew.tid, "hand_over", crew.boss)  # a single agent may go on with the finished project
    with pytest.raises(TeamError):
        crew.e.control(crew.tid, "hand_over", crew.boss)
    assert crew.f.pipelines.start(**start) and {t["status"] for t in crew.e.tasks(crew.tid)} == {"completed"}
    with pytest.raises(TeamError, match="single agent works"):
        crew.e.control(crew.tid, "reopen", crew.boss)


def test_a_conflict_goes_to_its_author_and_both_changes_stay(crew):
    def shared(name):
        def do(c):
            text = (c.use("read_file", path="shop/menu.py").output if c.record["kind"] == "resolve" else "")
            c.write("shop/menu.py", "ITEMS = ['products', 'orders']\n" if text else f"ITEMS = ['{name}']\n")
            return c.work(c)
        return do
    crew.on = {("work", "dev:products"): shared("products"), ("work", "dev:orders"): shared("orders")}
    crew.start()
    crew.go()
    assert ("resolve" in {k for _m, k, _r in crew.seen})
    root = crew.f.orchestrator.workspace(crew.pid)
    assert (root / "shop/menu.py").read_text() == "ITEMS = ['products', 'orders']\n"
    assert crew.f.db.one("SELECT id FROM audit WHERE action='team.conflict'")


def test_work_that_fails_the_checks_is_never_merged(crew):
    crew.on = {("work", "dev:orders"): lambda c: (c.write("shop/orders.py", "def save(x):\n    return None\n"),
                                                 c.write("tests/test_orders.py", "from shop.orders import save\n\n\ndef test_save():\n    assert save(1) == 1\n")) and "I am sure it works"}
    crew.start(settings={"max_rounds": 3})
    crew.go(lambda: crew.done("test:products") and crew.by_ref("dev:orders")["status"] == "failed")
    t = crew.by_ref("dev:orders")
    assert t["rounds"] == 3 and "attempts" in t["blocked_reason"] and "DEV-0" in t["blocked_reason"]
    assert crew.repo().text("integration", "shop/orders.py") is None
    assert not crew.f.db.one("SELECT id FROM team_merges WHERE team_task_id=? AND status='merged'", (t["id"],))
    assert crew.f.db.one("SELECT id FROM notifications WHERE kind='team' AND title LIKE '%could not finish%'")
    # the person gives it to the other developer, who does it right
    other = next(m for m in crew.e.members(crew.tid) if m["base"] == "developer" and m["id"] != t["member_id"])
    del crew.on[("work", "dev:orders")]
    crew.e.change_task(t["id"], {"member_id": other["id"]}, crew.boss)
    assert crew.go()["status"] == "completed"
    assert crew.by_ref("dev:orders")["member_id"] == other["id"]


def test_a_failing_acceptance_test_becomes_a_defect_that_only_the_retest_closes(crew):
    def tester(c):
        c.write("tests/test_accept_orders.py", "from shop.orders import save\n\n\ndef test_double():\n    assert save(2) == 4\n")
        if c.record["kind"] == "rework":
            assert c.use("defect_log", title="An order is not doubled", description="save(2) must be 4", severity="critical").ok
        return "Tests written"

    def fix(c):
        assert not c.write("tests/test_accept_orders.py", "def test_double():\n    pass\n").ok  # the testers' file
        c.write("shop/orders.py", "NAME = 'orders'\n\n\ndef save(x):\n    return x * 2 if x > 1 else x\n")
        return "Corrected"
    crew.on = {("work", "test:orders"): tester, ("work", "fix"): fix}
    crew.start()
    crew.go(lambda: crew.f.db.one("SELECT id FROM defects"))
    crew.go(lambda: crew.f.db.one("SELECT id FROM defects WHERE status='in_progress'"))
    d = crew.f.db.one("SELECT * FROM defects")
    assert d["severity"] == "critical" and crew.e.code(d["reporter_id"]) == "TEST-01" and crew.e.code(d["assignee_id"]).startswith("DEV")
    assert crew.go()["status"] == "completed"
    d = crew.f.db.one("SELECT * FROM defects")
    assert d["status"] == "closed" and "retest" in d["description"]
    flow = [(r["details"], r["actor"]) for r in crew.f.db.query("SELECT details, actor FROM audit WHERE action='team.defect' ORDER BY id")]
    assert '"after": "fixed"' in flow[1][0] and '"after": "closed"' in flow[-1][0]


def test_an_unproved_defect_is_checked_by_a_tester_who_did_not_correct_it(crew):
    def tester(c):
        if c.record["kind"] == "work":
            c.use("defect_log", title="The page has no title", description="Open the page", severity="low")
        return c.work(c)
    crew.on = {("work", "test:orders"): tester,
               ("work", "fix"): lambda c: c.write("shop/title.py", "TITLE = 'Orders'\n") and "Added"}
    crew.start()
    assert crew.go()["status"] == "completed"
    assert ("TEST-01", "retest") in {(m, k) for m, k, _r in crew.seen}
    assert crew.f.db.one("SELECT status FROM defects")["status"] == "closed"


def test_a_dispute_goes_back_to_the_tester_and_then_to_a_person(crew):
    crew.on = {("work", "test:orders"): lambda c: c.write("tests/test_accept_orders.py", "def test_wrong():\n    assert 1 == 2\n") and "Written",
               ("work", "fix"): lambda c: c.use("team_message", kind="dispute", to="PM-01", text="The test compares 1 with 2.").ok and "Disputed"}
    crew.start(settings={"max_rounds": 6})
    crew.go(lambda: crew.f.db.one("SELECT COUNT(*) AS n FROM audit WHERE action='team.dispute'")["n"] == 2)
    t = crew.by_ref("test:orders")
    assert t["status"] == "blocked" and "second time" in t["blocked_reason"]
    d = crew.f.db.one("SELECT * FROM defects WHERE status='in_progress'")
    del crew.on[("work", "test:orders")]
    crew.e.person_defect(d["id"], "rejected", "The test is wrong, not the application.", crew.boss)
    assert crew.go()["status"] == "completed"


def test_a_critical_defect_blocks_until_a_person_accepts_the_risk(crew):
    crew.on = {("work", "fix"): lambda c: "Nothing to do"}  # never corrected
    crew.start()
    crew.go(lambda: crew.done("dev:orders"))
    d = crew.f.defects.create(crew.pid, title="Payments are lost", severity="critical", actor="boss")
    crew.go(lambda: any(t["status"] == "failed" for t in crew.e.tasks(crew.tid)))
    crew.go(lambda: crew.done("test:orders") and crew.done("test:products"))
    crew.go(lambda: True)
    assert crew.team["status"] == "running"
    with pytest.raises(ValueError):
        crew.e.accept_risk(d["id"], "ok", crew.boss)
    crew.e.accept_risk(d["id"], "Payments are not used before March.", crew.boss)
    assert crew.go()["status"] == "completed"
    assert crew.f.defects.get(d["id"])["accepted_by"] == "boss"


def test_without_a_tester_a_person_must_accept_the_result(crew):
    crew.start("BA-01", "DEV-01")
    crew.go(lambda: "tested this project independently" in crew.team["message"])
    assert crew.f.approvals.list(status="pending", project_id=crew.pid) == []
    assert "AAI-REVIEW" in {m for m, _k, _r in crew.seen}  # the only developer does not review himself
    crew.e.accept_untested(crew.tid, "It is a demonstration for one day.", crew.boss)
    assert crew.go()["status"] == "completed"


def test_members_cannot_leave_their_scope(crew):
    def curious(c):
        for path in ("docs/aai/REQUIREMENTS.md", "../project-1/x.py", "/etc/passwd"):
            assert not c.write(path, "x = 1\n").ok, path
        assert not c.use("run_command", argv=["git", "log"]).ok
        (c.ctx.policy.workspace / "docs/aai/REQUIREMENTS.md").write_text("changed behind the back")  # as a script it ran could do
        assert not c.use("team_review", verdict="approve").ok if "team_review" in c.ctx.policy.allowed_tools else True
        return c.work(c)
    crew.on = {("work", "dev:orders"): curious,
               ("review", "dev:orders"): lambda c: (not c.write("shop/orders.py", "x").ok) and c.review(c)}
    crew.start()
    crew.go()
    assert "changed behind" not in crew.repo().text("main", "docs/aai/REQUIREMENTS.md")
    assert crew.f.db.one("SELECT details FROM audit WHERE action='team.scope' AND result='refused'")


def test_a_blocker_is_answered_and_the_work_goes_on(crew):
    def asks(c):
        if c.record["kind"] == "work":
            assert c.use("team_message", kind="blocker", to="", text="How many decimals has the price?").ok
            return "Asked"
        assert "two decimals" in c.text
        return c.work(c)
    crew.on = {("work", "dev:orders"): asks}
    crew.start()
    assert crew.go()["status"] == "completed"
    assert ("BA-01", "answer") in {(m, k) for m, k, _r in crew.seen}
    assert crew.f.db.one("SELECT id FROM decisions WHERE title LIKE '%decimals%'")


def test_a_reviewer_asks_for_changes_and_gets_them(crew):
    def strict(c):
        ok = "checked" in c.ctx.policy.workspace.joinpath("shop/orders.py").read_text()
        c.use("team_review", verdict="approve" if ok else "changes", findings="shop/orders.py: write the word checked")
    crew.on = {("review", "dev:orders"): strict,
               ("rework", "dev:orders"): lambda c: "write the word checked" in c.text and c.write("shop/orders.py", "# checked\ndef save(x):\n    return x\n") and "Done now"}
    crew.start()
    assert crew.go()["status"] == "completed"
    assert crew.by_ref("dev:orders")["rounds"] == 1


def test_rejected_documents_are_written_again(crew):
    crew.start()
    crew.go(lambda: crew.f.approvals.list(status="pending", project_id=crew.pid), approve=False)
    a = crew.f.approvals.list(status="pending", project_id=crew.pid)[0]
    assert "REQUIREMENTS" in crew.e.documents(int(a["artifact_ref"].split(":")[1]))["documents"][0]["path"]
    assert [t["data"]["ref"] for t in crew.e.tasks(crew.tid) if t["status"] not in ("backlog",)] == ["requirements"]  # nobody starts before it is approved
    crew.f.approvals.decide(a["id"], crew.boss, "reject", artifact_sha=a["artifact_hash"], comment="Add the refunds")
    crew.on = {("rework", "requirements"): lambda c: "Add the refunds" in c.text and c.use(
        "save_artifact", kind="requirements", content="# Shop\n\nRefunds are possible within 14 days. " * 5).ok and "Added"}
    assert crew.go()["status"] == "completed"


def test_pause_resume_cancel_and_reopen(crew):
    crew.start()
    crew.go(lambda: crew.done("stories"))
    crew.e.control(crew.tid, "pause", crew.boss)
    n = len(crew.seen)
    crew.step(), crew.step()
    assert len(crew.seen) == n and crew.team["status"] == "paused"
    crew.e.control(crew.tid, "resume", crew.boss)
    dev = next(m for m in crew.e.members(crew.tid) if m["code"] == "DEV-01")
    crew.go(lambda: crew.done("foundation"))
    crew.e.control_member(dev["id"], "pause", crew.boss)
    n = len(crew.seen)
    crew.go(lambda: crew.done("dev:orders") and crew.done("dev:products"))  # the other developer did it all
    assert "DEV-01" not in {m for m, _k, _r in crew.seen[n + 1:]}
    crew.e.control(crew.tid, "cancel", crew.boss)
    assert crew.f.orchestrator.project(crew.pid)["execution_mode"] == "single"
    crew.step()
    before = [t["id"] for t in crew.e.tasks(crew.tid)]
    crew.e.control(crew.tid, "reopen", crew.boss)
    crew.e.control_member(dev["id"], "resume", crew.boss)
    assert crew.go()["status"] == "completed"
    assert [t["id"] for t in crew.e.tasks(crew.tid)] == before  # nothing was made twice


def test_a_restart_goes_on_from_the_records(crew):
    from aai.app import Factory
    crew.start()
    crew.go(lambda: crew.done("foundation"))
    crew.e.advance(crew.tid)  # agent tasks are waiting now
    waiting = len(crew.e._open_runs(crew.tid))
    crew.f.db.execute("UPDATE team_checks SET status='running' WHERE id=(SELECT MAX(id) FROM team_checks)")
    again = Factory(crew.f.settings, gateway=crew.f.gateway, password_iterations=1000)
    try:
        crew.f, crew.e = again, again.teams
        again.orchestrator.runner, again.teams.inline = crew, True
        assert waiting and len(crew.e._open_runs(crew.tid)) == waiting
        assert crew.go()["status"] == "completed"
        assert len([1 for _m, k, r in crew.seen if (k, r) == ("work", "foundation")]) == 1
    finally:
        again.db.close()


def test_a_member_leaves_and_a_tester_joins_later(crew):
    crew.start("BA-01", "DEV-01", "DEV-02")
    crew.go(lambda: crew.done("dev:products"))
    dev = next(m for m in crew.e.members(crew.tid) if m["code"] == "DEV-02")
    crew.e.control_member(dev["id"], "remove", crew.boss)
    crew.e.add_member(crew.tid, {"role": "tester"}, crew.boss)
    assert {"test:products", "test:orders", "test_design"} <= {t["data"]["ref"] for t in crew.e.tasks(crew.tid)}
    assert crew.go()["status"] == "completed"
    with pytest.raises(ValueError):
        crew.e.control_member(next(m for m in crew.e.members(crew.tid) if m["code"] == "DEV-01")["id"], "remove", crew.boss)  # the last developer


def test_a_task_is_split_and_a_person_adds_one(crew):
    crew.start()
    crew.go(lambda: crew.done("stories"))
    crew.step()
    t = crew.by_ref("dev:orders")
    parts = crew.e.split_task(t["id"], [{"title": "Take an order"}, {"title": "Show the orders"}], crew.boss)
    assert set(crew.e.deps(crew.tid)[crew.by_ref("test:orders")["id"]]) >= {p["id"] for p in parts}
    own = crew.e.add_task(crew.tid, {"title": "Write the glossary", "role": "business_analyst"}, crew.boss)
    assert crew.go()["status"] == "completed"
    assert crew.e.task(own["id"])["status"] == "completed" and crew.e.task(t["id"])["status"] == "cancelled"


def test_the_design_and_its_mock_ups_are_approved_together_and_every_role_delivers(crew):
    from tests.test_pipeline import MOCKUP

    def design(c):
        assert c.use("save_artifact", kind="mockup", name="orders", content=MOCKUP).ok
        r = c.use("save_artifact", kind="ui_ux_design", content="# Design\n\n## orders (US-1, US-2)\n\n" + "The page lists the orders with their state and opens one. " * 8)
        assert r.ok, r.output
    crew.on["work", "ux"] = design
    crew.start("BA-01", "ARCH-01", "ARCH-02", "UX-01", "DEV-01", "DEV-02", "TEST-01", "QA-01", "OPS-01", "DOC-01")
    crew.go(lambda: any(a["title"].endswith("mock-ups") for a in crew.f.approvals.list(status="pending", project_id=crew.pid)) or crew.done("ux"))
    merge = crew.f.db.one("SELECT id FROM team_merges WHERE team_task_id=?", (crew.by_ref("ux")["id"],))
    shown = crew.e.documents(merge["id"])
    assert [d["path"] for d in shown["documents"]] == ["docs/aai/UI_UX_DESIGN.md"] and shown["mockups"] == ["orders"]
    assert "<html" in crew.e.mockup(merge["id"], "orders")
    assert crew.e.mockup(merge["id"], "../UI_UX_DESIGN") is None
    assert crew.go()["status"] == "completed"
    # the foundation waits for everything a person approves first
    needed = {crew.e.task(d)["data"]["ref"] for d in crew.e.deps(crew.tid)[crew.by_ref("foundation")["id"]]}
    assert {"stories", "contracts", "ux"} <= needed
    files = crew.repo().git(crew.repo().root, "ls-tree", "-r", "--name-only", crew.team["main_branch"]).stdout.split()
    assert {"docs/aai/mockups/orders.html", "docs/architecture/API_CONTRACTS.md", "docs/deployment/DEPLOYMENT_GUIDE.md", "docs/aai/USER_MANUAL.md", "docs/TECHNICAL_GUIDE.md", "shop/orders.py"} <= set(files)


def test_a_team_goes_on_with_the_plan_of_a_single_agent(crew):
    crew.stories = [story("US-1", "Products"), story("US-2", "Orders"), story("US-3", "Reports")]
    pid = crew.project()
    ws = crew.f.orchestrator.workspace(pid)
    plan = [{"id": "products", "title": "Products", "status": "done", "stories": ["US-1"], "depends_on": [], "files": ["shop/products.py"], "tests": []},
            {"id": "orders", "title": "Orders", "status": "todo", "stories": ["US-2"], "depends_on": ["products"], "files": [], "tests": []},
            {"id": "reports", "title": "Reports", "status": "later", "stories": ["US-3"], "depends_on": ["products"], "files": [], "tests": []}]
    for path, text in {"docs/aai/REQUIREMENTS.md": REQUIREMENTS, "docs/aai/user_stories.json": json.dumps(crew.stories), "docs/aai/dev_plan.json": json.dumps(plan),
                       "shop/products.py": "NAME = 'old'\n", "tests/test_products.py": "from shop.products import NAME\n\n\ndef test_name():\n    assert NAME == 'old'\n"}.items():
        (ws / path).parent.mkdir(parents=True, exist_ok=True)
        (ws / path).write_text(text)
    crew.start(pid=pid)
    team = crew.go()
    assert team["status"] == "completed", team["message"]
    developed = {t["data"]["ref"]: t["review_status"] for t in crew.e.tasks(crew.tid) if t["kind"] == "develop"}
    assert developed["dev:products"] == "taken over" and developed["dev:orders"] == "merged"
    assert "dev:reports" not in developed  # it was left for a person
    assert (ws / "shop/products.py").read_text() == "NAME = 'old'\n"
    assert {i["id"]: i["status"] for i in json.loads((ws / "docs/aai/dev_plan.json").read_text())}.items() >= {"products": "done", "orders": "done", "reports": "later"}.items()
