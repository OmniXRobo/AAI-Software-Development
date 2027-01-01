"""A delivery in which AAI makes the application from the approved blueprint, from the idea to the test server.

The model is the scripted test double. The fast tests replace only the verification run; ``test_real_*`` build, start, deploy and
check the application for real and need its tools (set AAI_REAL_APPS=1, about three minutes)."""

import json
import os
import shutil

import pytest
from test_autopilot import start  # noqa: F401
from test_pipeline import Model, act, approve, drive, env, server, stage, status  # noqa: F401

from aai.engineering import blueprint
from aai import generators
from aai.generators import definition, output, references
from aai.integrations import local_deploy
from aai.pipeline import generated_manual, generation, manual, repairs
from aai.pipeline.engine import PipelineError, check_details
from aai.quality import performance

VISA = references.REFERENCES["visa"]()
STORIES = [
    {"id": "US-001", "epic": "Customers", "feature": "Customer file", "title": "Register an applicant", "as_a": "visa officer", "i_want": "to create an applicant with name and passport",
     "so_that": "applications can be opened", "acceptance_criteria": ["An applicant is created and shown in the list", "The list of applicants can be searched"], "priority": 1},
    {"id": "US-002", "epic": "Applications", "feature": "Application stages", "title": "Submit a visa application", "as_a": "visa officer", "i_want": "to submit a visa application",
     "so_that": "it is decided", "acceptance_criteria": ["A visa application can be submitted and its state is shown"], "priority": 1}]
SMS = {"id": "US-003", "epic": "Customers", "feature": "Customer file", "title": "Tell the customer by SMS", "as_a": "visa officer", "i_want": "to send an SMS to the customer",
       "so_that": "the customer knows the state", "acceptance_criteria": ["The customer receives an SMS after the decision"], "priority": 2}


class Agents(Model):
    """The analysts write what the visa example holds; the coding agent adds one file of its own."""

    def __init__(self, stories):
        super().__init__()
        self.stories, self.coding, self.fail_first = stories, [], False

    def __call__(self, body):
        if "You review ONE source file" in json.dumps(body):
            return json.dumps({"issues": []})
        return super().__call__(body)

    def scripts(self, task=""):
        out = super().scripts(task)
        flows = [act("propose_workflow", name=k, model=w) for k, w in VISA["workflows"].items()]
        code = "// US-003\nexport function smsText(state: string): string {\n  const text = `Your application is ${state}`;\n  return text;\n}\n"
        test = "import { expect, it } from 'vitest';\nimport { smsText } from './sms';\n\nit('US-003 names the state', () => {\n  expect(smsText('approved')).toContain('approved');\n});\n"
        item = [{"id": "ADD-US-003", "status": "done", "files": ["frontend/src/sms.ts"], "tests": ["frontend/src/sms.test.ts"], "stories": ["US-003"]}]
        return out | {
            "Break down into epics": [act("save_artifact", kind="user_stories", content=json.dumps(self.stories)), act("finish", summary="stories")],
            "Propose the data model": [act("propose_data_model", name="Visa", model=VISA["data_model"]), act("finish", summary="model")],
            "Propose the workflows": [*flows, act("finish", summary="workflows")],
            "Build the application": [act("write_file", path="frontend/src/sms.ts", content=code), act("write_file", path="frontend/src/sms.test.ts", content=test),
                                      act("save_artifact", kind="dev_plan", mode="append", content=json.dumps(item)), act("finish", summary="The text of the message was missing; added it")]}


@pytest.fixture
def without_builds(factory, monkeypatch):
    """The programs count as installed; the builds and the test of the deployed application are replaced."""
    factory.pipelines._tools = lambda p, commands: {"missing": [], "tools": [], "auto_install": []}
    monkeypatch.setattr("aai.harness.loop.AgentRunner._verify", lambda self, ctx, commands: [{"argv": c, "ok": True, "exit_code": 0, "output": "ok"} for c in commands])
    monkeypatch.setattr("aai.harness.build_packages.lacking", lambda ws, env=None: [])
    monkeypatch.setattr("aai.harness.driven_review.verified", lambda ws: True)  # the replaced verification leaves no record
    monkeypatch.setattr(performance, "possible", lambda ws, url: "The deployed application is a stand-in.")
    monkeypatch.setattr("aai.quality.system_test.run", lambda ws, url, commands=None: ("PASS", "VERDICT: PASS\n\nThe checks on the test server are replaced in this test.\n", {}))


def test_the_technology_names_what_a_generated_application_can_be():
    details, verify = check_details("php", {"framework": generation.label("laravel"), "database": "PostgreSQL"})
    assert generation.chosen("php", details) == "laravel" and verify[0][0] == "composer" and any("npm" in c for c in verify)
    with pytest.raises(PipelineError, match="Microsoft SQL Server"):
        check_details("php", {"framework": generation.label("laravel"), "database": "Microsoft SQL Server"})
    with pytest.raises(PipelineError, match="Gradle"):
        check_details("java", {"framework": generation.label("spring"), "build_tool": "Gradle"})
    assert generation.chosen("php", check_details("php", {"framework": "Laravel", "database": "Oracle"})[0]) is None


@pytest.mark.parametrize("words,stack", [("PHP", "laravel"), ("Spring Boot", "spring"), ("C#", "aspnet")])
def test_an_idea_becomes_an_application_without_a_coding_agent(factory, fake_server, env, without_builds, words, stack):  # noqa: F811
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = model = Agents(STORIES)
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = P.start(project_id=pid, request=f"A visa processing system, made with {words}.", created_by="admin", options={"performance": {"requests": 20, "concurrency": 2}})
    drive(f)
    ws = f.orchestrator.workspace(pid)
    tech = P.get(p)["context"]["technology"]
    assert tech["generator"] == stack
    assert stage(f, p, "engineering_model")["status"] == "succeeded" and "blueprint version 1" in stage(f, p, "engineering_model")["message"]
    dev = stage(f, p, "development")
    assert dev["status"] == "succeeded" and dev["task_id"] is None and "no agent had to write code" in dev["message"], dev["message"]
    assert "Build the application" not in model.seen
    record = output.record(ws)
    assert record["stack"] == stack and (ws / "docs/openapi.json").is_file()
    plan = json.loads((ws / "docs/aai/dev_plan.json").read_text(encoding="utf-8"))
    assert all(i["status"] == "done" for i in plan) and {s for i in plan for s in i["stories"]} == {"US-001", "US-002"}
    m = f.models.in_effect(pid, "blueprint")[0]
    assert blueprint.digest(m["body"]) == record["blueprint"] and m["body"]["stack"]["framework"] == stack
    assert "No person reviewed it" in f.models.versions(pid, "blueprint")[0]["decision_comment"]
    assert status(f, p)["approve_production"] == "waiting", {s["key"]: (s["status"], s["message"]) for s in P.get(p)["stages"]}


def test_the_manual_of_a_generated_application_needs_no_agent(factory, fake_server, env, without_builds):  # noqa: F811
    """Its manual does not fit in the answer of a small model, whose attempts held up the tests behind it for hours."""
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = model = Agents(STORIES)
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = P.start(project_id=pid, request="A visa processing system, made with C#.", created_by="admin", options={"performance": {"requests": 20, "concurrency": 2}})
    drive(f)
    ws, row = f.orchestrator.workspace(pid), stage(f, p, "user_manual")
    assert row["status"] == "succeeded" and row["task_id"] is None and "Written by AAI" in row["message"], row["message"]
    assert "Write the user manual" not in model.seen
    english, arabic = ((ws / f"docs/aai/USER_MANUAL{x}.md").read_text(encoding="utf-8") for x in ("", ".ar"))
    app = definition.define(output.last_blueprint(ws))
    for e in app["entities"].values():
        assert e["screen"]["hidden"] or (e["plural"] in english and e["plural_ar"] in arabic), e["label"]
    assert manual.section_ids(english) == manual.section_ids(arabic)
    book = generated_manual.runbook(ws, "https://visa.example")
    assert "https://visa.example" in book and "/api/health" in book and "### 6. Backup and restore" in book
    # an earlier version gave the manual to an agent, which is still at it: its task ends and AAI writes the manual
    (ws / "docs/aai/USER_MANUAL.md").unlink()
    task = f.orchestrator.create_task(project_id=pid, agent_id="documentation", title="Write the user manual", instructions="x", created_by=f"pipeline:{p}")
    f.db.execute("UPDATE pipeline_stages SET status='running', task_id=? WHERE id=?", (task, row["id"]))
    f.db.execute("UPDATE pipelines SET status='running' WHERE id=?", (p,))
    P.advance(p)
    assert f.orchestrator.task(task)["status"] == "cancelled"
    assert stage(f, p, "user_manual")["status"] == "succeeded" and (ws / "docs/aai/USER_MANUAL.md").read_text(encoding="utf-8") == english


def test_a_person_approves_the_blueprint_and_the_agent_adds_only_what_is_missing(factory, fake_server, env, without_builds):  # noqa: F811
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = model = Agents([*STORIES, SMS])
    p = P.start(project_id=pid, request="A visa processing system.", created_by="admin", options={"performance": {"requests": 20, "concurrency": 2}})
    drive(f)
    approve(f, p, "approve_requirements", users["business_analyst"])
    approve(f, p, "approve_stories", users["business_analyst"])
    approve(f, p, "approve_design", users["ui_ux_designer"])
    approve(f, p, "approve_tests", users["qa_lead"])
    P.answer(p, "technology", user=users["technical_lead"], option_id="php", details={"framework": generation.label("laravel"), "database": "PostgreSQL"})
    drive(f)
    row = stage(f, p, "engineering_model")  # agents wrote drafts, because the blueprint needs them; people decide
    assert row["status"] == "waiting" and "Approve or reject these drafts" in row["message"]
    for kind in ("data_model", "workflow"):
        for m in f.models.versions(pid, kind):
            f.models.decide(m["id"], "approved", by="lead")
    for r in f.knowledge.rules(pid):
        if r["status"] == "draft":
            f.knowledge.set_rule_status(r["id"], "rejected", by="lead", comment="Not needed")
    drive(f)
    row = stage(f, p, "engineering_model")
    assert row["status"] == "waiting" and "Approve the blueprint, version 1" in row["message"] and "assumptions of AAI" in row["message"]
    draft = f.models.versions(pid, "blueprint")[0]
    drive(f)
    assert len(f.models.versions(pid, "blueprint")) == 1  # looking again makes no new version
    f.models.decide(draft["id"], "approved", by="lead")
    drive(f)
    dev = stage(f, p, "development")
    task = f.orchestrator.task(dev["task_id"])
    assert "ADD-US-003" in task["title"] and "SMS" in task["instructions"] and "The application exists already" in task["instructions"]
    assert model.seen.count("Build the application") == 1 and dev["status"] == "succeeded", dev["message"]
    ws = f.orchestrator.workspace(pid)
    assert (ws / "frontend/src/sms.ts").is_file() and not (ws / "check.py").exists()


def test_without_a_data_model_the_agent_writes_it_and_the_delivery_says_so(factory, fake_server, env, without_builds):  # noqa: F811
    users, _, pid = env
    f, P = factory, factory.pipelines
    model = Agents(STORIES)
    base = model.scripts
    model.scripts = lambda task="": {**base(task), "Propose the data model": [act("finish", summary="The documents name no data")]}
    fake_server.replies = model
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = P.start(project_id=pid, request="A visa processing system in PHP.", created_by="admin")
    for _ in range(4):
        drive(f)
    row, tech = stage(f, p, "engineering_model"), P.get(p)["context"]["technology"]
    assert row["status"] == "succeeded" and "The development agent writes it, with the same technology" in row["message"]
    assert tech["generator"] is None and tech["id"] == "php" and tech["verify"] == [["composer", "install"], ["php", "artisan", "test"]]
    assert "Build the application" in model.seen and output.record(f.orchestrator.workspace(pid)) is None


def test_a_failed_check_leaves_a_repair_record_with_its_facts(factory, fake_server, env, without_builds):  # noqa: F811
    users, _, pid = env
    f, P = factory, factory.pipelines
    gate, calls = P.evidence_gate, []

    def once_broken(ws, **kw):
        calls.append(1)
        good = gate(ws, **kw)
        if len(calls) > 1:
            return good
        finding = {"check": "test", "key": "US-002:x", "message": "US-002: TC-002 failed in sms.test.ts, the state is not shown", "severity": "blocker"}
        return {**good, "verdict": "FAIL", "findings": [finding]}
    P.evidence_gate = once_broken
    fake_server.replies = Agents(STORIES)
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = P.start(project_id=pid, request="A visa processing system in PHP.", created_by="admin", options={"performance": {"requests": 20, "concurrency": 2}})
    drive(f)
    r = P.get(p)["context"]["repairs"][0]
    assert (r["stage"], r["iteration"], r["limit"], r["outcome"]) == ("verify_app", 1, 5, "repaired"), r
    assert "US-002" in r["requirements"] and "TC-002" in r["tests"] and "frontend/src/sms.ts" in r["files"]
    assert r["cause"]["said_by"] and r["patch"]["added"] >= 5 and r["patch"]["checkpoint"] and r["checked_again"] == r["regression"] == "passed"
    text = repairs.markdown([r])
    assert "attempt 1 of 5" in text and "| Outcome | repaired |" in text


@pytest.mark.skipif(not os.environ.get("AAI_REAL_APPS") or not all(map(shutil.which, ("php", "composer", "npm"))), reason="needs AAI_REAL_APPS=1, PHP, Composer and Node.js")
def test_real_application_from_the_idea_to_the_test_server(factory, fake_server, env):  # noqa: F811
    users, _, pid = env
    f, P = factory, factory.pipelines
    P.evidence_gate = None
    P.health_attempts = 30
    f.db.execute("DELETE FROM connections WHERE kind='deploy_target'")  # AAI makes this computer the test server
    fake_server.replies = model = Agents(STORIES)
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = P.start(project_id=pid, request="A visa processing system in PHP.", created_by="admin")
    ws = f.orchestrator.workspace(pid)
    try:
        drive(f)
        steps = {s["key"]: (s["status"], s["message"]) for s in P.get(p)["stages"]}
        assert "Build the application" not in model.seen
        assert steps["performance"][0] == steps["user_manual"][0] == "succeeded", steps
        assert "checks passed" in steps["verify_app"][1] and "verdict PASS" in steps["system_test"][1], steps
        found = performance.history(ws)
        if shutil.which("jmeter"):
            assert found[0]["profile"] == "load" and found[0]["error_rate"] == 0 and len(found[0]["timeline"]) > 5
            logs = "".join(x.read_text(encoding="utf-8", errors="replace") for x in (ws / "reports/load").iterdir())
            assert "Bearer" not in logs and "password=" not in logs.lower()
    finally:
        local_deploy.stop(ws / ".aai_deploy/test/server.json")


def test_a_delivery_that_an_old_limit_sent_to_an_agent_comes_back_to_the_generator(factory, fake_server, env, without_builds, monkeypatch):  # noqa: F811
    """An earlier version refused more than 5,000 acceptance criteria, so an agent began the application by hand."""
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Agents(STORIES)
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    ready = P._blueprint_state
    monkeypatch.setattr(P, "_blueprint_state", lambda *a: ("impossible", "acceptance_criteria: must have 0 to 5000 entries.", None), raising=False)
    monkeypatch.setattr(P, "_generator_again", lambda *a: "no", raising=False)
    p = P.start(project_id=pid, request="A visa processing system, made with C#.", created_by="admin", options={"performance": {"requests": 20, "concurrency": 2}})
    for _ in range(4):
        drive(f)
    ws, tech = f.orchestrator.workspace(pid), P.get(p)["context"]["technology"]
    assert tech["generator"] is None and "5000" in tech["not_generated"]
    old = stage(f, p, "development")["task_id"]
    assert old
    f.orchestrator.add_event(old, "action", {"tool": "write_file", "args": {"path": "frontend/src/sms.ts"}})
    (ws / "frontend/src").mkdir(parents=True, exist_ok=True)  # without the .NET tools the agent stops before it writes
    (ws / "frontend/src/sms.ts").write_text("export {}\n", encoding="utf-8")
    (ws / "notes of a person").mkdir()
    # A new agent task waits when the new version of AAI starts.
    f.db.execute("UPDATE pipeline_stages SET status='running' WHERE pipeline_id=? AND key='development'", (p,))
    f.db.execute("UPDATE pipeline_stages SET status='pending' WHERE pipeline_id=? AND seq > (SELECT seq FROM pipeline_stages WHERE pipeline_id=? AND key='development')", (p, p))
    f.db.execute("UPDATE tasks SET status='queued' WHERE id=?", (old,))
    f.db.execute("UPDATE pipelines SET status='running' WHERE id=?", (p,))
    monkeypatch.setattr(P, "_blueprint_state", ready, raising=False)
    monkeypatch.delattr(P, "_generator_again")
    drive(f)
    assert f.orchestrator.task(old)["status"] == "cancelled"
    ctx, dev = P.get(p)["context"], stage(f, p, "development")
    assert ctx["technology"]["generator"] == "aspnet" and "not_generated" not in ctx["technology"]
    assert dev["status"] == "succeeded" and dev["task_id"] is None, dev["message"]
    assert output.record(ws)["stack"] == "aspnet" and (ws / "notes of a person").is_dir()
    aside = ctx["generator_again"]["set_aside"]
    assert "frontend" in aside and "docs" not in aside and "notes of a person" not in aside
    assert len(list((ws / generation.ASIDE).glob("*/frontend/src/sms.ts"))) == 1 and not (ws / "frontend/src/sms.ts").exists()
    assert stage(f, p, "requirements")["status"] == "succeeded" and ctx["history"][-1]["from"] == "engineering_model"


def test_an_application_of_an_earlier_version_gets_the_safety_checks_that_it_lacks(factory, fake_server, env, without_builds, monkeypatch):  # noqa: F811
    """Once, in Full Auto, and not while the application is filled with demo data."""
    from test_safety_checks import ferry

    from aai.pipeline import blueprints, safety_checks
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Agents(STORIES)
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    complete = safety_checks.complete
    monkeypatch.setattr(safety_checks, "complete", lambda bp, more="": (bp, []))  # an earlier version
    p = P.start(project_id=pid, request="A ferry system, made with C#.", created_by="admin", options={"performance": {"requests": 20, "concurrency": 2}})
    for _ in range(3):
        drive(f)
    ws, models = f.orchestrator.workspace(pid), f.knowledge.models
    assert stage(f, p, "development")["status"] == "succeeded"
    last, more = models.get(blueprints.versions(f.knowledge, pid)[0]["id"]), ferry()
    body = last["body"]
    body["data_model"]["entities"] |= {n: e for n, e in more["data_model"]["entities"].items() if n not in body["data_model"]["entities"]}
    body["workflows"] |= more["workflows"]
    body["roles"] += [r for r in more["roles"] if r["key"] not in {x["key"] for x in body["roles"]}]
    models.decide(models.save(pid, "blueprint", blueprints.KEY, "Ferry", body, by="AAI", source=last["source"]), "approved", by="admin", comment="Good.")
    checks = lambda: output.last_blueprint(ws).get("entities", {}).get("crossing_boat", {}).get("checks", [])  # noqa: E731
    assert not checks()
    monkeypatch.setattr(safety_checks, "complete", complete)
    P._safe_seen.clear()
    f.db.execute("INSERT INTO tasks(project_id,title,agent_id,status,created_at,created_by) VALUES(?,'Demo data','demo_data','running','2026','admin')", (pid,))
    P._safer_again()
    assert "safer" not in P.get(p)["context"]
    f.db.execute("UPDATE tasks SET status='succeeded' WHERE agent_id='demo_data'")
    P._safer_again()
    ctx = P.get(p)["context"]
    assert ctx["history"][-1]["from"] == "engineering_model" and len(ctx["safer"]["added"]) > 10
    for _ in range(3):
        drive(f)
    dev = stage(f, p, "development")
    assert dev["status"] == "succeeded" and checks(), dev["message"]
    times = len(P.get(p)["context"]["history"])
    P._safe_seen.clear()
    P._safer_again()
    assert len(P.get(p)["context"]["history"]) == times


def test_more_open_stories_than_an_agent_can_build_do_not_hold_up_the_application(factory, fake_server, env, without_builds, monkeypatch):  # noqa: F811
    users, _, pid = env
    f, P = factory, factory.pipelines
    monkeypatch.setattr("aai.pipeline.blueprints.MANY", 0)
    fake_server.replies = model = Agents([*STORIES, SMS])
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = P.start(project_id=pid, request="A visa processing system, made with PHP.", created_by="admin", options={"performance": {"requests": 20, "concurrency": 2}})
    drive(f)
    dev = stage(f, p, "development")
    assert dev["status"] == "succeeded" and "1 stories may need more" in dev["message"], dev["message"]
    assert "Build the application" not in model.seen


def test_packages_that_were_missing_on_the_computer_are_no_fault_of_the_code(factory, fake_server, env, without_builds, monkeypatch):  # noqa: F811
    """Up to 2.6.1 the build without its npm packages went to agents, who changed the generated application instead."""
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Agents(STORIES)
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    said = "npm error code ENOTCACHED\nnpm error request to https://registry.npmjs.org/x/-/x-1.0.0.tgz failed: cache mode is 'only-if-cached' but no cached response is available."
    good = P.evidence_gate

    def bad(ws, **kw):
        return {"findings": [{"key": "b", "check": "Build", "severity": "blocker", "message": said}], "verdict": "FAIL", "coverage": {"percent": 0}, "comparison": {}, "seconds": 1, "results": []}
    P.evidence_gate = bad
    monkeypatch.setattr(P, "_blamed_on_code", lambda: None, raising=False)
    ws = f.orchestrator.workspace(pid)
    (ws / "docs/aai").mkdir(parents=True, exist_ok=True)
    p = P.start(project_id=pid, request="A visa processing system, made with C#.", created_by="admin", options={"performance": {"requests": 20, "concurrency": 2}})
    for _ in range(30):
        drive(f)
        if stage(f, p, "development")["task_id"]:
            break
    tid = stage(f, p, "development")["task_id"]
    assert tid and any("ENOTCACHED" in n["detail"] for n in P.get(p)["context"]["fix_notes"])
    # What the agents did on the person's PC.
    for tool, path in (("write_file", "package.json"), ("write_file", "backend/Tests/NewTests.cs"), ("edit_file", "backend\\Application\\Program.cs"), ("delete_file", "backend/Application/Custom/Hooks.cs"),
                       ("write_file", "../outside.txt"), ("read_file", "README.md")):
        f.orchestrator.add_event(tid, "action", {"tool": tool, "args": {"path": path}})
    for name in ("package.json", "package-lock.json", "backend/Tests/NewTests.cs"):
        (ws / name).write_text("{}", encoding="utf-8")
    program = (ws / "backend/Application/Program.cs").read_bytes()
    (ws / "backend/Application/Program.cs").write_text("broken", encoding="utf-8")
    (ws / "backend/Application/Custom/Hooks.cs").unlink()
    (ws / "mine.txt").write_text("of a person", encoding="utf-8")
    # A task is still waiting when the new version of AAI starts.
    f.db.execute("UPDATE pipeline_stages SET status='pending' WHERE pipeline_id=? AND seq > (SELECT seq FROM pipeline_stages WHERE pipeline_id=? AND key='development')", (p, p))
    f.db.execute("UPDATE pipeline_stages SET status='running' WHERE pipeline_id=? AND key='development'", (p,))
    f.db.execute("UPDATE tasks SET status='queued' WHERE id=?", (tid,))
    f.db.execute("UPDATE pipelines SET status='running' WHERE id=?", (p,))
    monkeypatch.undo()
    without_builds_again(f, monkeypatch)
    P.evidence_gate = good
    for _ in range(4):
        drive(f)
    ctx, dev = P.get(p)["context"], stage(f, p, "development")
    assert dev["status"] == "succeeded" and dev["task_id"] is None and f.orchestrator.task(tid)["status"] == "cancelled", dev["message"]
    assert stage(f, p, "verify_app")["status"] == "succeeded", stage(f, p, "verify_app")["message"]
    assert set(ctx["written_again"]["set_aside"]) >= {"package.json", "package-lock.json", "backend/Tests/NewTests.cs", "backend/Application/Program.cs"} and "write_again" not in ctx
    assert (ws / "backend/Application/Program.cs").read_bytes() == program and (ws / "backend/Application/Custom/Hooks.cs").is_file()
    assert not (ws / "package.json").exists() and not (ws / "backend/Tests/NewTests.cs").exists() and (ws / "mine.txt").is_file()
    assert len(list((ws / generation.ASIDE).glob("*/backend/Tests/NewTests.cs"))) == 1


@pytest.mark.parametrize("made_by, again", [(1, True), (generators.VERSION, False)])
def test_a_newer_aai_writes_an_application_with_findings_again(factory, fake_server, env, without_builds, monkeypatch, made_by, again):  # noqa: F811
    """The findings came from the files that the earlier version wrote. No agent repairs those; the new version writes them."""
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Agents(STORIES)
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    good = P.evidence_gate
    P.evidence_gate = lambda ws, **kw: {"findings": [{"key": "b", "check": "Browser", "severity": "blocker", "message": "a page of the menu was not found"}], "verdict": "FAIL",
                                        "coverage": {"percent": 0}, "comparison": {}, "seconds": 1, "results": []}
    ws, mends = f.orchestrator.workspace(pid), P._blamed_on_code
    monkeypatch.setattr(P, "_blamed_on_code", lambda: None)
    p = P.start(project_id=pid, request="A visa processing system, made with C#.", created_by="admin", options={"performance": {"requests": 20, "concurrency": 2}})
    for _ in range(30):
        drive(f)
        if stage(f, p, "development")["task_id"]:
            break
    tid = stage(f, p, "development")["task_id"]
    spec = ws / "frontend/e2e/app.spec.ts"
    made = spec.read_bytes()
    spec.write_text("changed by an agent", encoding="utf-8")
    f.orchestrator.add_event(tid, "action", {"tool": "edit_file", "args": {"path": "frontend/e2e/app.spec.ts"}})
    # An earlier task of this delivery, which a person retried after the finding: one file from before it, one from after it.
    old = f.db.execute("INSERT INTO tasks (project_id, agent_id, title, instructions, status, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                       (pid, "autonomous_coding", "Earlier", "x", "queued", f"pipeline:{p}", "2020-01-01T00:00:00.000+00:00")).lastrowid
    for name in ("before.txt", "backend/Tests/After.cs"):
        (ws / name).write_text("x", encoding="utf-8")
        f.orchestrator.add_event(old, "action", {"tool": "write_file", "args": {"path": name}})
    f.db.execute("UPDATE task_events SET ts='2020-01-01T00:00:01.000+00:00' WHERE task_id=? AND data LIKE '%before.txt%'", (old,))
    record = json.loads((ws / output.RECORD).read_text(encoding="utf-8"))
    (ws / output.RECORD).write_text(json.dumps({**record, "generator": made_by}), encoding="utf-8")
    f.db.execute("UPDATE pipeline_stages SET status='pending' WHERE pipeline_id=? AND seq > (SELECT seq FROM pipeline_stages WHERE pipeline_id=? AND key='development')", (p, p))
    f.db.execute("UPDATE pipeline_stages SET status='running' WHERE pipeline_id=? AND key='development'", (p,))
    f.db.execute("UPDATE pipelines SET status='running' WHERE id=?", (p,))
    mends()
    ctx = P.get(p)["context"]
    assert ("written_again" in ctx) == again
    if again:
        assert "frontend/e2e/app.spec.ts" in ctx["written_again"]["set_aside"] and not ctx["fix_notes"]
        assert f.orchestrator.task(old)["status"] == "cancelled" and (ws / "before.txt").is_file() and not (ws / "backend/Tests/After.cs").exists()
        P.evidence_gate = good
        for _ in range(4):
            drive(f)
        assert spec.read_bytes() == made and output.record(ws)["generator"] == generators.VERSION
        assert stage(f, p, "verify_app")["status"] == "succeeded"
        mends()
        assert P.get(p)["context"]["written_again"] == ctx["written_again"]


def test_a_review_that_read_no_code_is_done_again_and_the_requirements_come_back(factory, fake_server, env, without_builds, monkeypatch):  # noqa: F811
    """The person's PC, 2.6.4: the review said that the requirements are missing, and the agent that had to repair this wrote its complaint over them."""
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Agents(STORIES)
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = P.start(project_id=pid, request="A visa processing system, made with C#.", created_by="admin", options={"performance": {"requests": 20, "concurrency": 2}})
    drive(f)
    assert stage(f, p, "code_review")["status"] == "succeeded", stage(f, p, "code_review")["message"]
    ws = f.orchestrator.workspace(pid)
    assert "No model judged them" in (ws / "docs/aai/CODE_REVIEW.md").read_text(encoding="utf-8")
    wanted = ws / "docs/aai/REQUIREMENTS.md"
    right = wanted.read_bytes()
    f.checkpoints.create(pid, label="Before the task", actor="test")
    tid = f.db.execute("INSERT INTO tasks (project_id, agent_id, title, instructions, status, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                       (pid, "technical_recovery", "Repair", "x", "succeeded", f"pipeline:{p}", "2020-01-01T00:00:00.000+00:00")).lastrowid
    for name in ("docs/aai/REQUIREMENTS.md", "backend/Tests/Wrong.cs"):
        (ws / name).write_text("The requirements are not provided.", encoding="utf-8")
        f.orchestrator.add_event(tid, "action", {"tool": "write_file", "args": {"path": name}})
    ctx = P.get(p)["context"]
    ctx["fix_notes"] = [{"stage": "code_review", "at": "2020-01-01T00:00:00.000+00:00", "detail": "Independent code review: verdict FAIL. The requirements are not provided."},
                        {"stage": "code_review", "at": "2020-01-01T00:00:01.000+00:00", "detail": "Task #9 failed: Agent repeated the same action (defect_log) without progress."}]
    ctx["written_again"], ctx["fix_cycles"], ctx["history"] = {"at": "2020-01-01"}, 2, []
    P._save_ctx(p, ctx, "running")
    f.db.execute("UPDATE pipeline_stages SET status='pending' WHERE pipeline_id=? AND seq >= (SELECT seq FROM pipeline_stages WHERE pipeline_id=? AND key='development')", (p, p))
    # A change by a person stays, and what an agent wrote does not.
    f.audit.record(actor="admin", action="workspace.save", project_id=pid, target="docs/aai/REQUIREMENTS.md")
    assert P._put_back(P.get(p)) == []
    f.db.execute("UPDATE audit SET target='x' WHERE action='workspace.save'")
    drive(f)
    ctx = P.get(p)["context"]
    assert wanted.read_bytes() == right and not (ws / "backend/Tests/Wrong.cs").exists() and not ctx["fix_notes"]
    assert ctx["written_again"]["set_aside"] == ["backend/Tests/Wrong.cs"] and stage(f, p, "code_review")["status"] == "succeeded"


def test_agents_that_write_code_cannot_change_an_approved_document(tmp_path):
    from aai.harness.policy import Policy, PolicyError
    from aai.pipeline.artifacts import approved_documents
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "docs/aai/REQUIREMENTS.md").write_text("what people approved", encoding="utf-8")
    policy = Policy(tmp_path, {"write_file"})
    policy.guard = approved_documents("technical_recovery", "pipeline:2", tmp_path)
    for name in ("docs/aai/REQUIREMENTS.md", "docs\\aai\\..\\aai\\REQUIREMENTS.md" if os.name == "nt" else "docs/aai/../aai/REQUIREMENTS.md"):
        with pytest.raises(PolicyError, match="is approved and stays as it is"):
            policy.resolve(name, for_write=True)
    policy.resolve("docs/aai/dev_plan.json", for_write=True)
    policy.resolve("docs/aai/REQUIREMENTS.md")
    assert approved_documents("business_requirements", "pipeline:2", tmp_path) is None and approved_documents("autonomous_coding", "admin", tmp_path) is None


def without_builds_again(factory, monkeypatch):
    monkeypatch.setattr("aai.harness.loop.AgentRunner._verify", lambda self, ctx, commands: [{"argv": c, "ok": True, "exit_code": 0, "output": "ok"} for c in commands])
    monkeypatch.setattr("aai.harness.driven_review.verified", lambda ws: True)  # the replaced verification leaves no record
    monkeypatch.setattr(performance, "possible", lambda ws, url: "The deployed application is a stand-in.")
    monkeypatch.setattr("aai.quality.system_test.run", lambda ws, url, commands=None: ("PASS", "VERDICT: PASS\n\nThe checks on the test server are replaced in this test.\n", {}))


def test_a_build_without_its_packages_waits_for_them_and_goes_on_by_itself(factory, fake_server, env, without_builds, monkeypatch):  # noqa: F811
    users, _, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = model = Agents(STORIES)
    f.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    ready, gone = P._tools, {"missing": ["npm-packages (missing, version xmlchars 2.2.0 and 60 more)"], "tools": [], "auto_install": []}
    P._tools = lambda p, commands: gone
    p = P.start(project_id=pid, request="A visa processing system, made with C#.", created_by="admin", options={"performance": {"requests": 20, "concurrency": 2}})
    for _ in range(3):
        drive(f)
    dev = stage(f, p, "development")
    assert dev["status"] == "blocked" and "AAI_App_Packages_DotNet_Windows_x64" in dev["message"] and dev["task_id"] is None
    assert "Build the application" not in model.seen
    P._tools = ready
    monkeypatch.setattr("aai.pipeline.full_auto.RECHECK_SECONDS", 0)
    for _ in range(4):
        drive(f)
    assert stage(f, p, "development")["status"] == "succeeded"
