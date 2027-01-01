"""AAI Commander through the real factory: messages become project instructions, tasks, deliveries, approvals and deployments.
Only the language model is scripted; the orchestrator, pipeline, approvals and deployments are the real ones."""

from __future__ import annotations

import json
import sys
import time

import pytest

from aai.commander import brief as briefs
from aai.commander import planner
from aai.approvals.engine import ApprovalError
from aai.llm.types import LLMError

from conftest import act

SHOP = ("Create an e-commerce website. It should sell electronics and home appliances. Use a premium black and gold design. Add product categories, shopping cart, payment gateway,"
        " customer login, admin dashboard and inventory management. Delivery costs AED 25.50 and is free above 500 AED. Call us at +971 4 123 4567 or write to sales@goldshop.ae."
        " Create the website, test it and deploy it.")
DONE = act("finish", summary="Done.")


class Agents:
    """Scripted agents: ``say[agent name]`` is a list of answers; the last one repeats. The planner fails, so the rules plan."""

    def __init__(self, server):
        self.say, self.seen, self.plan = {}, [], None
        server.replies = self.answer

    def answer(self, body):
        system, user = body["messages"][0]["content"], body["messages"][-1]["content"]
        if system.startswith("You are AAI Commander"):
            return json.dumps(self.plan(user) if self.plan else {"no": "plan"})
        if "senior business analyst" in system[:80]:
            return "not json"
        everything = "\n".join(str(m["content"]) for m in body["messages"])
        self.seen.append(everything)
        for name, answers in self.say.items():
            if f"[{name}]" in everything:
                return answers.pop(0) if len(answers) > 1 else answers[0]
        return DONE


@pytest.fixture
def talk(factory, fake_server):
    factory.users.create("boss", "Pr0duct!Owner26", roles=["product_owner", "project_manager", "technical_lead"])
    return Talk(factory, Agents(fake_server))


class Talk:
    def __init__(self, factory, agents, who="boss", mode="assisted"):
        self.f, self.c, self.agents, self.who = factory, factory.commander, agents, who
        self.c.watch.patience = 0
        self.cid = self.c.start_talk(self.user, mode=mode)["id"]

    @property
    def user(self):
        return self.c.orders.user(self.who)

    def say(self, text, **kw):
        before = (self.c.store.messages(self.cid) or [{"id": 0}])[-1]["id"]
        self.c.send(self.cid, self.user, text, **kw)
        self.c.process_waiting()
        self.c.tick()
        return "\n".join(m["text"] for m in self.c.store.messages(self.cid, after=before) if m["author"] == "commander")

    def project(self, name="Shop", code=True, **kw):
        pid = self.f.orchestrator.create_project(name=name, created_by="admin", automation_mode=kw.pop("automation_mode", "fully_automatic"), **kw)
        self.f.users.update(self.user.id, projects=[*self.user.projects, pid])
        ws = self.f.orchestrator.workspace(pid)
        ws.mkdir(parents=True, exist_ok=True)
        if code:
            (ws / "app.py").write_text("print('shop')\n")
        self.c.change_talk(self.cid, self.user, project_id=pid)
        return pid

    def order(self):
        return self.c.store.orders(conversation_id=self.cid)[-1]

    def ok(self):
        self.c.decide(self.order()["id"], self.user, True)
        self.c.tick()

    def tasks(self, pid):
        return [self.f.orchestrator.task(r["id"]) for r in self.f.db.query("SELECT id FROM tasks WHERE project_id=? ORDER BY id", (pid,))]

    def work(self, rounds=12):
        """Agents work and Commander follows, until nothing moves any more."""
        for _ in range(rounds):
            ran = self.f.orchestrator.run_until_idle()
            self.c.tick()
            if not ran and not self.f.db.one("SELECT id FROM tasks WHERE status='queued'"):
                break
        self.c.tick()

    def heard(self):
        return "\n".join(m["text"] for m in self.c.store.messages(self.cid) if m["author"] == "commander")


PASSED = [act("run_command", argv=[sys.executable, "-c", "print('12 passed')"]), act("finish", summary="12 tests ran.\nRESULT: PASSED")]


# ------------------------------------------------------------------ a new project
def test_a_spoken_request_becomes_complete_instructions_and_starts_the_real_delivery(talk):
    heard = talk.say(SHOP, via="voice")
    assert "Yes, I understand." in heard and "AED 25.50" in heard and "+971 4 123 4567" in heard
    assert "MASTER INSTRUCTION" not in heard  # the long text is in the panel, not in the conversation
    b = talk.c.store.brief(conversation_id=talk.cid)
    text = json.dumps(b["body"], ensure_ascii=False)
    for fact in ("AED 25.50", "500 AED", "+971 4 123 4567", "sales@goldshop.ae", "black and gold", "payment gateway"):
        assert fact in text
    o = talk.order()
    assert o["status"] == "waiting_confirmation" and not talk.f.db.one("SELECT id FROM projects")  # nothing starts unasked
    talk.ok()
    o = talk.order()
    pid = o["project_id"]
    assert talk.f.orchestrator.project(pid)["name"] == "E-commerce website"
    p = talk.f.pipelines.get(o["data"]["pipeline"])
    assert p["stages"][0]["status"] == "running" and SHOP in p["context"]["request"]  # every word reaches the agents
    assert p["context"]["options"]["design"]["primary_color"] == "#111111" and p["context"]["options"]["design"]["secondary_color"] == "#c9a227"
    first = talk.f.orchestrator.task(p["stages"][0]["task_id"])
    assert first["agent_id"] == "business_requirements" and "goldshop.ae" in first["instructions"]
    assert talk.c.store.brief(project_id=pid)["status"] == "approved"
    assert (talk.f.orchestrator.workspace(pid) / "docs/aai/commander/PROJECT_INSTRUCTIONS.md").read_text(encoding="utf-8").count(SHOP) == 1


def test_arabic_is_answered_in_arabic(talk):
    heard = talk.say("أنشئ متجراً إلكترونياً لبيع الأجهزة. استخدم اللونين الأسود والذهبي. سعر التوصيل 25 درهم.")
    assert heard.startswith("نعم، فهمت") and "25 درهم" in heard
    assert talk.c.store.brief(conversation_id=talk.cid)["body"]["branding"] == ["استخدم اللونين الأسود والذهبي."]


def test_arabic_sentences_that_speech_recognition_joined_are_sorted(talk):
    """What Whisper really wrote for five spoken sentences: commas instead of full stops."""
    talk.say("انشئ متجرًا الكترونيًا لبيع الأجهزة الكهربائية، يحتاج العملاء إلى سلة مشتريات وتوصيل ودفع بالبطاقة، سعر التوصيل 25 درهماً، استخدام اللون الأسود والذهب، يوافق المدير على كل استرجاع.")
    body = talk.c.store.brief(conversation_id=talk.cid)["body"]
    assert body["objective"] == ["انشئ متجرًا الكترونيًا لبيع الأجهزة الكهربائية"]
    assert body["branding"] == ["استخدام اللون الأسود والذهب"]
    assert any("يوافق المدير" in x for x in body["rules"])
    assert "سلة مشتريات" in json.dumps(body, ensure_ascii=False)


def test_a_very_long_instruction_is_never_shortened(talk):
    long = "Create a booking system. " + " ".join(f"Rule {i}: room type R{i} costs AED {100 + i} per night." for i in range(1500))
    talk.say(long)
    body = json.dumps(talk.c.store.brief(conversation_id=talk.cid)["body"])
    assert "AED 1599 per night" in body
    talk.ok()
    p = talk.f.pipelines.get(talk.order()["data"]["pipeline"])
    assert long in p["context"]["request"]


def test_full_auto_starts_without_asking_and_people_still_approve_production(talk):
    talk.c.change_talk(talk.cid, talk.user, mode="full_auto")
    talk.say(SHOP)
    pid = talk.order()["project_id"]
    assert pid and talk.f.approvals.autopilot.state(pid)["on"]
    assert talk.f.approvals.autopilot.covers(pid, "requirements") and not talk.f.approvals.autopilot.covers(pid, "production_release")


def test_later_words_change_the_draft_and_the_change_is_recorded(talk):
    talk.say(SHOP)
    heard = talk.say("Use a blue and white design instead. Also add a wish list.")
    assert "updated the project instructions" in heard
    b = talk.c.store.brief(conversation_id=talk.cid)
    assert b["body"]["branding"] == ["Use a blue and white design instead."] and "Also add a wish list." in b["body"]["functional"]
    assert {"section": "branding", "op": "replace", "old": "Use a premium black and gold design.", "text": "Use a blue and white design instead."} in b["changes"]
    talk.say("yes")
    talk.c.tick()
    p = talk.f.pipelines.get(talk.order()["data"]["pipeline"])
    assert p["context"]["options"]["design"]["primary_color"] == "#1d4fc4"


def test_the_panel_edits_the_instructions_before_the_start(talk):
    talk.say(SHOP)
    b = talk.c.store.brief(conversation_id=talk.cid)
    b["body"]["technology"] = ["PHP with Laravel and MySQL"]
    talk.c.edit_brief(talk.user, b["body"], conversation_id=talk.cid, version=b["version"])
    with pytest.raises(ValueError, match="changed in the meantime"):
        talk.c.edit_brief(talk.user, b["body"], conversation_id=talk.cid, version=b["version"])
    talk.ok()
    assert talk.f.pipelines.get(talk.order()["data"]["pipeline"])["context"]["options"]["technology"] == "php"


def test_the_model_writes_the_sections_and_lost_facts_come_back(talk, fake_server):
    body = {k: [] for k in briefs.KEYS} | {"objective": ["A shop for electronics"], "stories": ["As a customer I want a cart so that I can order."]}
    fake_server.replies = lambda b: json.dumps(body if "senior business analyst" in b["messages"][0]["content"] else {"actions": [{"action": "create_project", "args": {"name": "Gold Shop"}}]})
    talk.say(SHOP)
    b = talk.c.store.brief(conversation_id=talk.cid)
    assert b["body"]["stories"] and "sales@goldshop.ae" in json.dumps(b["body"]) and "AED 25.50" in json.dumps(b["body"])
    assert "put back" in b["reason"] and talk.order()["title"] == "Gold Shop"


# ------------------------------------------------------------------ the right people
@pytest.mark.parametrize("text, agents", [
    ("Improve the UI and make it more professional.", ["ui_ux_design", "frontend_development", "regression_testing"]),
    ("Fix the login issue.", ["backend_development", "regression_testing"]),
    ("Improve the database performance.", ["database_development", "backend_development", "performance_load_testing"]),
])
def test_work_goes_to_the_specialists_that_it_needs_in_order(talk, text, agents, monkeypatch):
    monkeypatch.setattr(talk.f.catalog, "availability", lambda a, status=None: (True, []))
    pid = talk.project()
    talk.say(text)
    assert talk.tasks(pid) == [] and talk.order()["status"] == "waiting_confirmation"
    talk.ok()
    tasks = talk.tasks(pid)
    assert [t["agent_id"] for t in tasks] == agents
    assert [t["depends_on"] for t in tasks] == [[], *[[t["id"]] for t in tasks[:-1]]]
    assert text in tasks[0]["instructions"]


def test_the_whole_project_is_tested_by_four_specialists(talk, monkeypatch):
    monkeypatch.setattr(talk.f.catalog, "availability", lambda a, status=None: (True, []))
    pid = talk.project()
    talk.say("Test the complete project.")
    assert [t["agent_id"] for t in talk.tasks(pid)] == ["regression_testing", "playwright_automation", "security_testing", "performance_load_testing"]


def test_a_plan_of_the_model_is_checked(talk):
    """Invented agents and actions are dropped, and code is always tested."""
    known = talk.f.catalog.agents
    raw = {"actions": [{"action": "format_disk", "args": {}}, {"action": "assign", "args": {"title": "x", "agents": ["magician", "backend_development"]}}, {"action": "deploy", "args": {"environment": "production"}}]}
    plan = planner.checked(raw, "Fix the login", known=known, situation={"project": {"id": 1}}, names=[])
    assert [a["action"] for a in plan["actions"]] == ["assign"] and plan["actions"][0]["args"]["agents"] == ["backend_development"]
    assert planner.staff(["backend_development"], known=known, available=lambda a: (True, []))[0] == ["backend_development", "regression_testing"]
    no = planner.checked({"actions": [{"action": "deploy", "args": {"environment": "production"}}]}, "Do not deploy yet", known=known, situation={}, names=[])
    assert [a["action"] for a in no["actions"]] == ["hold_deployment"]
    assert planner.checked({"actions": [{"action": "approve", "args": {"what": "all"}}]}, "How is it going?", known=known, situation={}, names=[])["actions"][0]["action"] == "answer"


@pytest.mark.parametrize("text, answer, want", [  # answers that a real small model (Qwen2.5 3B) gave
    ("Stop the current UI changes. Use a blue and white theme instead.",
     [("change", {"title": "UI Changes", "area": "ui"}), ("pause", {"what": "UI Changes"})], ["pause", "change"]),
    ("Customers should be able to leave a star rating on each product.", [("create_project", {"name": "Star Rating System"})], ["change"]),
    ("The checkout is very slow and sometimes the payment page shows an error. Please look after it.",
     [("change", {"title": "Checkout", "instructions": "The checkout process is slow.", "area": "functional"})], ["assign"]),
    ("What is the tester doing at the moment?", [("answer", {})], ["report"]),
])
def test_mistakes_of_a_small_model_are_corrected(factory, text, answer, want):
    raw = {"actions": [{"action": a, "args": args} for a, args in answer], "changes": [], "planner": "small"}
    where = {"known": factory.catalog.agents, "situation": {"project": {"id": 1}, "built": True, "has_frontend": True}, "names": ["Shop"]}
    plan = planner._not_less(planner.checked(raw, text, **where), planner.checked(planner.by_rules(text, where["situation"], ["Shop"]), text, **where), where["situation"])
    assert [a["action"] for a in plan["actions"]] == want
    assert all(text[:30] in a["args"]["instructions"] for a in plan["actions"] if a["action"] in ("change", "assign"))


def test_an_unavailable_agent_is_named_and_replaced(talk, monkeypatch):
    pid = talk.project()
    monkeypatch.setattr(talk.f.catalog, "availability", lambda a, status=None: (False, ["browser"]) if a == "playwright_automation" else (True, []))
    heard = talk.say("Run the automation tests.")
    assert "Playwright Automation Agent cannot work here (browser missing)" in heard
    assert [t["agent_id"] for t in talk.tasks(pid)] == ["regression_testing"]


# ------------------------------------------------------------------ results, corrections, no false success
def test_defects_are_corrected_and_tested_again_before_anything_is_called_finished(talk):
    pid = talk.project()
    talk.agents.say["Regression Testing Agent"] = [
        act("run_command", argv=[sys.executable, "-c", "print('1 failed')"]), act("finish", summary="DEFECT: Login accepts an empty password\nRESULT: FAILED"), *PASSED]
    talk.say("Fix the login issue.")
    talk.ok()
    talk.work()
    agents = [t["agent_id"] for t in talk.tasks(pid)]
    assert agents == ["backend_development", "regression_testing", "debugging_self_healing", "regression_testing"]
    assert "Login accepts an empty password" in talk.tasks(pid)[2]["instructions"]
    o = talk.order()
    assert o["status"] == "done" and "found 1 defects" in talk.heard() and "Tests: passed" in talk.heard()
    kinds = [(n["sender"], n["kind"]) for n in talk.c.store.notes(pid)]
    assert ("commander", "assign") in kinds and ("backend_development", "result") in kinds  # what was really exchanged


def test_a_test_without_proof_does_not_count(talk):
    talk.project()
    talk.agents.say["Regression Testing Agent"] = [act("finish", summary="All tests passed.\nRESULT: PASSED")]
    talk.say("Run the functional tests.")
    talk.work()
    assert talk.order()["status"] == "attention" and "gave no proof" in talk.heard() and "Finished:" not in talk.heard()


def test_failed_work_is_sent_back_twice_and_then_a_person_is_asked(talk, monkeypatch):
    pid = talk.project()
    orch = talk.f.orchestrator
    real = orch.runner.run
    monkeypatch.setattr(orch.runner, "run", lambda agent, task, *a, **k: (_ for _ in ()).throw(RuntimeError("the disk is full")) if agent.id == "backend_development" else real(agent, task, *a, **k))
    talk.say("Fix the login issue.")
    talk.ok()
    talk.work()
    o, tasks = talk.order(), talk.tasks(pid)
    assert o["status"] == "attention" and tasks[0]["status"] == "failed" and tasks[-1]["status"] == "blocked"
    assert talk.heard().count("I have sent a correction") == 2 and "the disk is full" in talk.heard() and "Finished:" not in talk.heard()
    assert "CORRECTION FROM AAI COMMANDER" in tasks[0]["instructions"]
    assert "the disk is full" in talk.say("Explain the latest failure")
    monkeypatch.setattr(orch.runner, "run", real)
    talk.agents.say["Regression Testing Agent"] = PASSED[:]
    talk.say("Try again")
    talk.work()
    assert {t["status"] for t in talk.tasks(pid)} == {"succeeded"} and talk.order()["status"] == "done"


# ------------------------------------------------------------------ interruption
def test_an_interruption_stops_safely_changes_the_requirement_and_starts_the_right_work(talk):
    """ "Stop the current UI changes. Use a blue and white theme instead." while the designer is at work."""
    talk.say(SHOP)
    talk.ok()
    pid = talk.order()["project_id"]
    pipe = talk.order()["data"]["pipeline"]
    f = talk.f
    for s in f.pipelines.get(pipe)["stages"]:  # the delivery is at the design
        if s["key"] in ("requirements", "approve_requirements", "user_stories", "approve_stories", "tfs_stories"):
            if s["task_id"]:
                f.orchestrator.control(s["task_id"], "cancel", "test")
            f.pipelines._set_stage(s["id"], "succeeded")
    f.pipelines.advance(pipe)
    ui = next(s for s in f.pipelines.get(pipe)["stages"] if s["key"] == "ui_ux")
    f.db.execute("UPDATE tasks SET status='running', worker='w' WHERE id=?", (ui["task_id"],))
    other = [t for t in talk.tasks(pid) if t["status"] == "queued"]
    talk.say("Stop the current UI changes. Use a blue and white theme instead.")
    assert f.orchestrator.task(ui["task_id"])["status"] == "pause_requested"  # it finishes its step first
    assert all(f.orchestrator.task(t["id"])["status"] == "queued" for t in other)  # other work goes on
    talk.ok()
    assert "waiting until the running step has stopped" in talk.heard()
    f.db.execute("UPDATE tasks SET status='paused', worker=NULL WHERE id=?", (ui["task_id"],))  # the agent has stopped
    talk.c.tick()
    p = f.pipelines.get(pipe)
    new = next(s for s in p["stages"] if s["key"] == "ui_ux")
    assert new["task_id"] != ui["task_id"] and f.orchestrator.task(ui["task_id"])["status"] == "cancelled"
    assert p["context"]["options"]["design"]["primary_color"] == "#1d4fc4" and "blue and white" in f.orchestrator.task(new["task_id"])["instructions"]
    b = talk.c.store.brief(project_id=pid)
    assert b["version"] > 1 and b["changes"][0]["old"] == "Use a premium black and gold design." and "blue and white" in b["body"]["branding"][0]
    assert talk.c.store.brief(project_id=pid, version=b["version"] - 1)["body"]["branding"] == ["Use a premium black and gold design."]


def test_pause_and_resume_everything(talk):
    talk.say(SHOP)
    talk.ok()
    pipe = talk.order()["data"]["pipeline"]
    assert "Paused" in talk.say("Pause all work")
    p = talk.f.pipelines.get(pipe)
    assert p["status"] == "paused" and talk.f.orchestrator.task(p["stages"][0]["task_id"])["status"] == "paused"
    talk.say("Continue the work")
    p = talk.f.pipelines.get(pipe)
    assert p["status"] == "running" and talk.f.orchestrator.task(p["stages"][0]["task_id"])["status"] == "queued"


def test_cancel_asks_first_and_never_guesses(talk):
    pid = talk.project()
    talk.say("Fix the login issue.")
    talk.ok()
    talk.say("Cancel the kitchen task")
    talk.ok()
    assert "Which work do you mean?" in talk.heard() and talk.tasks(pid)[0]["status"] == "queued"
    talk.say("Cancel all work")
    assert talk.tasks(pid)[0]["status"] == "queued" and talk.order()["status"] == "waiting_confirmation"
    talk.ok()
    assert talk.tasks(pid)[0]["status"] == "cancelled"


def test_more_instructions_reach_an_agent_that_is_at_work(talk):
    pid = talk.project()
    talk.say("Fix the login issue.")
    talk.ok()
    t = talk.tasks(pid)[0]
    f = talk.f
    f.db.execute("UPDATE tasks SET status='running', worker='w' WHERE id=?", (t["id"],))
    f.db.execute("INSERT INTO checkpoints (task_id, step, state, updated_at) VALUES (?,?,?,?)", (t["id"], 3, json.dumps({"step": 3, "messages": [{"role": "system", "content": "s"}]}), "now"))
    talk.agents.plan = lambda _t: {"actions": [{"action": "instruct", "args": {"what": "backend", "instructions": "Passwords have at least 12 characters."}}]}
    talk.say("Tell the backend developer that passwords have at least 12 characters.")
    assert f.orchestrator.task(t["id"])["status"] == "pause_requested"
    f.db.execute("UPDATE tasks SET status='paused', worker=NULL WHERE id=?", (t["id"],))
    talk.c.tick()
    now = f.orchestrator.task(t["id"])
    state = json.loads(f.db.one("SELECT state FROM checkpoints WHERE task_id=?", (t["id"],))["state"])
    assert now["status"] == "queued" and "at least 12 characters" in now["instructions"] and "at least 12 characters" in state["messages"][-1]["content"]


# ------------------------------------------------------------------ deployment
def target(talk, pid, env, url="http://127.0.0.1:9", code="print('ok')"):
    talk.f.connections.create(kind="deploy_target", name=f"{env}-server", created_by="admin", project_id=pid, config={"environment": env, "command": [sys.executable, "-c", code], "url": url})


@pytest.fixture
def healthy(monkeypatch):
    from aai.integrations import deploy
    monkeypatch.setattr(deploy, "health_check", lambda url, **k: (True, f"HTTP 200 from {url}"))


def test_production_needs_another_person_and_comes_after_build_and_tests(talk, healthy):
    pid = talk.project()
    talk.f.approvals.autopilot.set(pid, "autopilot", user=talk.user)
    talk.c.change_talk(talk.cid, talk.user, mode="full_auto")
    talk.f.users.update(talk.user.id, roles=["product_owner", "project_manager", "technical_lead", "release_manager"])
    release = talk.f.users.create("release", "Sh1p!It2026xx", roles=["release_manager"], projects=[pid])
    target(talk, pid, "production", code="open('live.txt','w').write('x')")
    talk.agents.say["Regression Testing Agent"] = PASSED[:]
    talk.say("Deploy the latest version to production.")
    assert talk.order()["status"] == "waiting_confirmation" and talk.tasks(pid) == []  # also in full automation
    talk.ok()
    assert [t["agent_id"] for t in talk.tasks(pid)] == ["build_compilation", "regression_testing"] and talk.f.approvals.list(project_id=pid) == []
    talk.work()
    live = talk.f.orchestrator.workspace(pid) / "live.txt"
    a = talk.f.approvals.list(status="pending", project_id=pid)[0]
    assert a["stage"] == "production_release" and not live.exists() and "waits for approval by: release" in talk.heard()
    with pytest.raises(ApprovalError, match="asked for this release"):
        talk.f.approvals.decide(a["id"], talk.user, "approve", artifact_sha=a["artifact_hash"])
    talk.f.approvals.decide(a["id"], release, "approve", artifact_sha=a["artifact_hash"])
    talk.c.tick()
    talk.c.tick()
    assert live.exists() and "Deployed to the production server" in talk.heard() and talk.order()["status"] == "done"


def test_do_not_deploy_yet_stops_the_deployment_and_runs_the_security_tests(talk, healthy):
    pid = talk.project()
    target(talk, pid, "test")
    talk.f.approvals.autopilot.set(pid, "autopilot", user=talk.user)
    talk.agents.say["Regression Testing Agent"] = PASSED[:]
    talk.agents.say["Security Testing Agent"] = [act("security_scan"), act("finish", summary="No open finding.\nRESULT: PASSED")]
    talk.say("Deploy the latest version.")
    talk.ok()
    heard = talk.say("Do not deploy yet. First run all security tests.")
    assert "Nothing will be deployed until you tell me to" in heard
    talk.work()
    assert {r["status"] for r in talk.c.releases.list(pid)} == {"held"} and "security_testing" in {t["agent_id"] for t in talk.tasks(pid)}
    assert talk.f.pipelines.deploy_hold(pid)
    talk.say("Resume the work")
    talk.work()
    assert talk.c.releases.list(pid)[0]["status"] == "succeeded" and not talk.f.pipelines.deploy_hold(pid)


def test_roll_back_brings_the_earlier_files_to_the_server(talk, healthy, tmp_path):
    pid = talk.project()
    out = tmp_path / "server.txt"
    target(talk, pid, "test", code=f"import shutil; shutil.copy('app.py', {str(out)!r})")
    talk.f.approvals.autopilot.set(pid, "autopilot", user=talk.user)
    app = talk.f.orchestrator.workspace(pid) / "app.py"
    for version in ("one", "two"):
        app.write_text(version)
        rid = talk.c.releases.request(pid, "test", "boss")
        talk.c.tick()
        assert talk.c.releases.get(rid)["status"] == "succeeded", talk.c.releases.get(rid)
    assert out.read_text() == "two"
    talk.say("Roll back the deployment")
    assert out.read_text() == "two" and talk.order()["status"] == "waiting_confirmation"
    talk.ok()
    talk.c.tick()
    talk.c.tick()
    assert out.read_text() == "one" and app.read_text() == "two"  # the work of the agents stays
    assert "The database was not turned back" in talk.heard()


def test_nothing_is_deployed_when_the_tests_fail(talk, healthy):
    pid = talk.project()
    target(talk, pid, "test", code="raise SystemExit('must not run')")
    talk.f.approvals.autopilot.set(pid, "autopilot", user=talk.user)
    talk.agents.say["Regression Testing Agent"] = [act("run_command", argv=[sys.executable, "-c", "print('1 failed')"]), act("finish", summary="DEFECT: The cart loses items\nRESULT: FAILED")] * 6
    talk.say("Deploy the latest version.")
    talk.ok()
    talk.work(20)
    assert talk.order()["status"] == "attention" and "defects are still open after 3 rounds" in talk.heard()
    assert talk.c.releases.list(pid)[0]["status"] == "cancelled" and not talk.f.approvals.list(project_id=pid)


# ------------------------------------------------------------------ rights, projects, answers
def test_rights_and_projects_are_checked_when_it_happens(talk):
    pid = talk.project()
    talk.f.users.create("viewer", "V1ewer!Pass2026", roles=["viewer"], projects=[pid])
    other = Talk(talk.f, talk.agents, who="viewer")
    other.c.change_talk(other.cid, other.user, project_id=pid)
    assert "may not do this" in other.say("Test the complete project.") and talk.tasks(pid) == []
    with pytest.raises(LookupError):
        talk.c.talk(other.cid, talk.user)  # conversations belong to one person
    talk.f.users.update(other.user.id, projects=[])
    assert "no access" in other.say("What is the status?")
    with pytest.raises(PermissionError):
        other.c.change_talk(other.cid, other.user, mode="full_auto")


def test_switch_projects_and_ask_for_the_real_state(talk):
    a, b = talk.project("Bakery"), talk.project("Garage")
    talk.say("Fix the login issue.")
    talk.ok()
    assert "working on \"Bakery\"" in talk.say("Switch to the Bakery project") and talk.c.store.talk(talk.cid)["project_id"] == a
    heard = talk.say("Show the project status")
    assert "no delivery yet" in heard and "0 completed, 0 open" in heard and "No test has run yet" in heard
    talk.say("Go to Garage")
    assert "0 completed, 2 open" in talk.say("Show the project status") and b
    assert "Backend Development Agent: task #" in talk.say("What is the developer's progress?")
    talk.agents.say["Regression Testing Agent"] = PASSED[:]
    talk.work()
    s = talk.c.status.project(b)
    assert s["tasks"]["completed"] == 2 and s["percent"] == 100 and s["tests"]["state"] == "passed" and s["tests"]["evidence"] == "1 test action by the agent"


def test_secrets_never_reach_the_conversation(talk):
    pid = talk.project()
    talk.c.store.note(pid, "backend_development", "commander", "result", "password = Sup3rS3cret!x and api_key=sk-abcdefghijklmnopqrstuvwx1234")
    talk.c.store.say(talk.cid, "commander", "token: ghp_abcdefghijklmnopqrstuvwxyz0123456789")
    text = json.dumps(talk.c.store.notes(pid)) + talk.heard()
    assert "Sup3rS3cret" not in text and "sk-abcdef" not in text and "ghp_abc" not in text


def test_dangerous_work_is_confirmed_in_full_automation_too(talk):
    pid = talk.project()
    talk.c.change_talk(talk.cid, talk.user, mode="full_auto")
    talk.say("Fix the import: delete all customer records before it runs.")
    assert talk.order()["status"] == "waiting_confirmation" and talk.tasks(pid) == []
    talk.say("no")
    assert talk.order()["status"] == "cancelled" and talk.tasks(pid) == []
    assert "I do not delete projects" in talk.say("Delete the project")
    talk.say("Fix the login issue.")
    assert len(talk.tasks(pid)) == 2  # ordinary work starts at once


def test_a_change_after_the_first_version_is_a_change_request(talk):
    talk.say(SHOP)
    talk.ok()
    pid, pipe, f = talk.order()["project_id"], talk.order()["data"]["pipeline"], talk.f
    for s in f.pipelines.get(pipe)["stages"]:
        if s["task_id"]:
            f.orchestrator.control(s["task_id"], "cancel", "test")
        f.pipelines._set_stage(s["id"], "succeeded")
    f.db.execute("UPDATE pipelines SET status='completed' WHERE id=?", (pipe,))
    talk.c.tick()
    heard = talk.say("Add customer registration.")
    talk.ok()
    cr = f.pipelines.change_requests(project_id=pid)
    assert len(cr) == 1 and cr[0]["prompt"].startswith("Add customer registration.") and "change request CR-" in talk.heard(), heard
    talk.say("Improve the UI and make it more professional.")
    talk.ok()
    assert [t["agent_id"] for t in talk.tasks(pid)][-3:] == ["ui_ux_design", "frontend_development", "regression_testing"]


def test_work_goes_on_after_a_restart_without_doing_anything_twice(talk):
    pid = talk.project()
    talk.say("Fix the login issue.")
    mid = talk.order()["message_id"]
    talk.c.store.set_message(mid, status="processing")  # AAI stopped here
    talk.c.recover()
    assert talk.c.store.message(mid)["status"] == "done" and talk.c.process_waiting() == 0
    talk.ok()
    talk.c.tick()
    talk.c.tick()
    assert len(talk.tasks(pid)) == 2


def test_commander_says_when_no_language_model_answers(talk, monkeypatch):
    talk.project()

    def down(*a, **k):
        raise LLMError("the local model is not running")
    monkeypatch.setattr(talk.f.gateway, "chat", down)
    heard = talk.say("Run the functional tests.")
    assert "the local model is not running" in heard and "I have started these tests" in heard


def test_a_slow_model_does_not_keep_the_person_waiting(talk):
    """The rules go on after the time that the setting allows; the call to the model is ended."""
    talk.project()
    talk.f.settings.data["commander"]["think_seconds"] = 1
    talk.agents.plan = lambda user: time.sleep(8) or {"actions": [{"action": "pause", "args": {}}]}
    start = time.monotonic()
    heard = talk.say("Add a login page to the website.")
    assert time.monotonic() - start < 6
    assert "no answer within 1 seconds" in heard
    assert talk.order()["status"] == "waiting_confirmation"


def test_start_takes_the_version_that_the_person_saw(talk, monkeypatch):
    """The model still writes the sections out when Start is pressed: the project starts at once, and the late answer changes nothing."""
    monkeypatch.setattr(talk.c, "_write", lambda oid: None)
    talk.say(SHOP)
    seen = talk.c.store.brief(conversation_id=talk.cid)
    o = talk.order()
    assert o["data"]["brief"] == "todo"
    talk.ok()
    pid = talk.order()["project_id"]
    assert pid and talk.c.store.brief(project_id=pid)["body"] == seen["body"]
    assert talk.c.orders.write_brief(talk.cid, "en") == "person"
    assert talk.c.store.brief(project_id=pid)["body"] == seen["body"]


def test_the_server_works_in_the_background(talk):
    import time
    pid = talk.project()
    talk.c.start(poll=0.05)
    try:
        talk.c.send(talk.cid, talk.user, "Run the functional tests.")
        end = time.time() + 20
        while time.time() < end and not talk.tasks(pid):
            time.sleep(0.05)
    finally:
        talk.c.stop()
    assert len(talk.tasks(pid)) == 1 and talk.c.errors == []
