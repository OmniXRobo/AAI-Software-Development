"""Task #100 on the intranet PC: requirements and stories that were only template text, a task that did nothing and was
shown as succeeded, and complete requirements that people wrote outside AAI and load in place of them."""

import io
import json
import zipfile

import pytest

from aai.agents.contracts import gave_up
from aai.harness.policy import Policy
from aai.harness.tools import ToolContext, builtin_registry
from aai.pipeline import template_text
from aai.pipeline.artifacts import register
from aai.pipeline.engine import PipelineError
from tests.test_pipeline import Model, act, approve, drive, env, server, stage, status  # noqa: F401

LONG = ("Given an active driver with a valid licence, when the planner opens the driver list of a trip, the driver is shown with"
        " the reason 'eligible'; when the licence is expired, the driver is not selectable and the reason is shown.")
TEMPLATE_DOC = ("# Requirements\n\n- **Business Rule 1:** [Description of Business Rule 1]\n- **User Story 1:** [Description of"
                " User Story 1]\n")
TEMPLATE = {"id": "US-001", "epic": "Business Requirements", "feature": "Business Rule 1", "title": "[Title of User Story 1 ...]",
            "as_a": "[specific user]", "i_want": "[specific functionality]", "so_that": "[business value]",
            "acceptance_criteria": ["[Acceptance criterion 1]"]}


def story(n, epic="Driver Management", **kw):
    return {"id": f"US-DPT-{n:04d}", "epic": epic, "feature": "Driver profile", "title": f"Register driver, part {n}",
            "as_a": "operations officer", "i_want": f"to register part {n} of a driver", "so_that": "the driver can be planned",
            "priority": 1, "rules": ["BR-DPT-0101"], "depends_on": [],
            "acceptance_criteria": [{"id": "AC 01", "ref": f"AC-DPT-{n:04d}", "title": f"Eligible driver {n}", "description": LONG}], **kw}


def case(n, sid=None, **kw):
    return {"id": f"TC-DPT-{n:04d}", "story_id": sid or f"US-DPT-{n:04d}", "criterion_id": "AC 01", "title": f"Driver {n} is shown",
            "type": "functional", "steps": [{"action": "Open the list", "expected": "The driver is shown"}], **kw}


RULE = {"rule_key": "BR-DPT-0101", "name": "Licence", "description": "A driver with an expired licence cannot be assigned.", "body": {"hard": True}}


def package(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, body in files.items():
            z.writestr(name, body if isinstance(body, (str, bytes)) else json.dumps(body))
    return buf.getvalue()


def epic(n, first, count=2, **kw):
    ids = range(first, first + count)
    return {f"EPIC-DPT-{n:03d}/requirements.md": f"## EPIC-DPT-{n:03d} Area {n}\n\nEvery driver has a profile with a licence.\n",
            f"EPIC-DPT-{n:03d}/user_stories.json": [story(i, epic=f"Area {n}", **kw) for i in ids],
            f"EPIC-DPT-{n:03d}/test_cases.json": [case(i) for i in ids]}


OVERVIEW = {"README.md": "ignored", "00-overview/requirements.md": "# Dubai Public Transport\n\nScope and roles of the system.\n",
            "00-overview/dropdowns.csv": "parent,child\nDepot,Bus\n"}


def write(ws, rel, content):
    f = ws / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")


def read(ws, rel):
    return json.loads((ws / rel).read_text(encoding="utf-8"))


def test_only_template_text_is_refused():
    find = template_text.find
    for bad in ("[Description of Business Rule 1]", "[Title of User Story 1 ...]", "[Insert the text here]", "[your company]",
                "Lorem ipsum dolor"):
        assert find(f"x {bad} y"), bad
    for good in ("Press [Add Driver] or [Enter].", "- [ ] open", "[the guide](https://x)", "see `[Title of page]`", "US-[001]",
                 "The list of drivers [see 4.2]", "Welcome, [user name]"):
        assert not find(good), good
    assert template_text.item_problems("user_stories", TEMPLATE)
    assert not template_text.item_problems("user_stories", story(1))
    assert template_text.item_problems("user_stories", {**story(1), "title": "User Story 1"})


def test_agents_cannot_save_templates_and_real_stories_take_their_place(tmp_path):
    reg = builtin_registry()
    register(reg)
    ctx = ToolContext(Policy(tmp_path, {"save_artifact", "propose_business_rule"}), task_id=7)

    def save(kind, content, **kw):
        return reg.execute(ctx, "save_artifact", {"kind": kind, "content": content if isinstance(content, str) else json.dumps(content), **kw})
    r = save("requirements", TEMPLATE_DOC)
    assert not r.ok and "Description of Business Rule 1" in r.output and "OPEN QUESTION" in r.output
    assert not save("user_stories", [TEMPLATE]).ok
    r = save("epic", {"id": "EPIC-1"})
    assert not r.ok and "'user_stories'" in r.output and "'epic'" in r.output
    # what an older AAI accepted does not block the real stories, and is kept
    write(tmp_path, "docs/aai/user_stories.json", [TEMPLATE, {**TEMPLATE, "id": "US-002"}])
    assert save("user_stories", [story(1)]).ok and save("user_stories", [story(2)], mode="append").ok
    assert [s["id"] for s in read(tmp_path, "docs/aai/user_stories.json")] == ["US-DPT-0001", "US-DPT-0002"]
    assert read(tmp_path, "docs/aai/history/user_stories.before-task-7.json")[0]["id"] == "US-001"
    assert not save("user_stories", [story(3)]).ok  # a real story is still not dropped by accident


def test_a_rule_about_aais_own_documents_is_refused(factory):
    pid = factory.orchestrator.create_project(name="P", created_by="a")
    ctx = ToolContext(Policy(factory.orchestrator.workspace(pid), {"propose_business_rule"}), project_id=pid, task_id=1,
                      services={"knowledge": factory.knowledge})
    reg = builtin_registry()

    def propose(name, text):
        return reg.execute(ctx, "propose_business_rule", {"rule_key": "BR-1", "name": name, "description": text}).ok
    assert not propose("Support for Epic Artifact Kind", "This business rule enables the creation and management of epic artifacts.")
    assert not propose("Business Rule 1", "[Description of Business Rule 1]")
    assert propose("Licence", RULE["description"])


def test_a_task_that_says_it_did_nothing_does_not_succeed(factory, fake_server):
    said = "The EPIC ID 'EPIC-DPT-001' is not found in the provided text. The task cannot be completed without this EPIC."
    assert gave_up(said) and gave_up("I am unable to complete this task.")
    assert not gave_up("Checked: a trip cannot be completed without an odometer value. All tasks done.")
    pid = factory.orchestrator.create_project(name="P", created_by="a")
    fake_server.replies = lambda body: act("record_decision", title="t", decision="d", reason="r") \
        if "step 1" in str(body["messages"][-1]) else act("finish", summary=said)
    tid = factory.orchestrator.create_task(project_id=pid, title="create user stories", instructions="Say it. step 1", agent_id="business_requirements",
                                      created_by="a", max_attempts=1, requires_approval=False)
    factory.orchestrator.run_until_idle()
    t = factory.orchestrator.task(tid)
    assert t["status"] == "failed" and "cannot be completed" in t["error"], t


def test_check_names_every_problem_and_changes_nothing(factory):
    pid = factory.orchestrator.create_project(name="P", created_by="a")
    ws = factory.orchestrator.workspace(pid)
    check = factory.requirements.check
    ok = check(pid, package({**OVERVIEW, **epic(1, 1)}))
    assert ok["ok"] and ok["counts"] == {"stories": 2, "criteria": 2, "test_cases": 2, "business_rules": 0, "documents": 3}, ok
    assert "BR-DPT-0101" in ok["warnings"][0]

    def why(**files):
        base = {**OVERVIEW, **epic(1, 1)}
        base.update({f"EPIC-DPT-001/{k}": v for k, v in files.items()})
        r = check(pid, package(base))
        assert not r["ok"]
        return " | ".join(r["problems"])
    assert "US-DPT-0001" in why(**{"user_stories.json": [story(1), story(1)]})
    assert "template" in why(**{"user_stories.json": [story(1), story(2, title="[Title of User Story 2]")]})
    assert "US-9, which is not a story" in why(**{"user_stories.json": [story(1), story(2, depends_on=["US-9"])]})
    assert "US-DPT-0002/AC 01 has no test case" in why(**{"test_cases.json": [case(1)]})
    assert "unknown story" in why(**{"test_cases.json": [case(1), case(2), case(3)]})
    assert "too short" in why(**{"user_stories.json": [story(1), story(2, acceptance_criteria=[{"title": "x", "description": "y"}])]})
    assert "JSON array" in why(**{"user_stories.json": "{}"})
    assert "business rule" in why(**{"business_rules.json": [{"rule_key": "BR 1"}]})
    assert "requirements.md" in check(pid, package({"a/user_stories.json": [story(1)]}))["problems"][0]
    with pytest.raises(PipelineError, match="ZIP"):
        check(pid, b"not a zip")
    assert not (ws / "docs/aai").exists()


def test_paths_in_the_zip_cannot_leave_the_folder(factory):
    pid = factory.orchestrator.create_project(name="P", created_by="a")
    ws = factory.orchestrator.workspace(pid)
    user = factory.users.create("ba", "Bus1ness!Analyst", roles=["business_analyst"])
    factory.requirements.load(pid, package({**OVERVIEW, **epic(1, 1), "../../../evil.md": "x", "C:\\temp\\bad.csv": "x"}), user=user)
    outside = [p for p in ws.parent.rglob("*") if p.name in ("evil.md", "bad.csv")]
    assert len(outside) == 2 and all((ws / "docs/aai/requirements") in p.parents for p in outside)


def test_loading_replaces_the_templates_in_a_running_delivery(factory, fake_server, env):  # noqa: F811
    users, fake, pid = env
    model = Model()
    fake_server.replies = model
    ws = factory.orchestrator.workspace(pid)
    p = factory.pipelines.start(project_id=pid, request="A complete public transport management system", created_by="admin")
    drive(factory)
    # what 1.2.0 left behind
    write(ws, "docs/aai/REQUIREMENTS.md", TEMPLATE_DOC)
    write(ws, "docs/aai/user_stories.json", [TEMPLATE])
    write(ws, "docs/aai/test_cases.json", [case(1, "US-001")])
    write(ws, "docs/aai/dev_plan.json", [{"id": "old", "title": "Old", "status": "blocked", "stories": ["US-001"]}])
    data = package({**{f"dpt/{k}": v for k, v in {**OVERVIEW, **epic(1, 1), "x/business_rules.json": [RULE]}.items()}})
    with pytest.raises(PipelineError, match="Only"):
        factory.requirements.load(pid, data, user=users["developer"])
    seen = len(model.seen)
    out = factory.requirements.load(pid, data, user=users["product_owner"], name="dpt.zip")
    assert out["templates"] == ["US-001"] and out["pipeline"]["id"] == p
    drive(factory)
    st = stage(factory, p, "requirements")
    assert st["status"] == "succeeded" and "Loaded by po from dpt.zip" in st["message"] and st["task_id"] is None
    doc = (ws / "docs/aai/REQUIREMENTS.md").read_text(encoding="utf-8")
    assert doc.startswith("# Dubai Public Transport") and "EPIC-DPT-001" in doc and "[Description" not in doc
    assert (ws / "docs/aai/requirements/00-overview/dropdowns.csv").is_file()
    assert not (ws / "docs/aai/dev_plan.json").exists()
    old = list((ws / "docs/aai/history").glob("*before-load*"))
    assert {x.name.split(".")[0] for x in old} == {"REQUIREMENTS", "user_stories", "test_cases", "dev_plan"}
    rule = next(r for r in factory.knowledge.rules(pid) if r["rule_key"] == "BR-DPT-0101")
    assert rule["status"] == "draft"
    # people still approve; the loaded stories and test cases are used as they are
    assert stage(factory, p, "approve_requirements")["status"] == "waiting"
    approve(factory, p, "approve_requirements", users["business_analyst"])
    drive(factory)
    assert stage(factory, p, "user_stories")["status"] == "succeeded"
    approve(factory, p, "approve_stories", users["business_analyst"])
    drive(factory)
    assert "dpt.zip" in stage(factory, p, "test_design")["message"]
    saved = read(ws, "docs/aai/user_stories.json")
    assert [s["id"] for s in saved] == ["US-DPT-0001", "US-DPT-0002"] and saved[0]["acceptance_criteria"][0]["ref"] == "AC-DPT-0001"
    assert not any("requirements specification" in x or "Break down" in x for x in model.seen[seen:])
    # a second epic later: added to the first, the rule is not proposed twice
    more = factory.requirements.load(pid, package({**epic(2, 3), "x/business_rules.json": [RULE]}), user=users["product_owner"], name="e2.zip")
    assert more["counts"]["business_rules"] == 0 and not more["removed"]
    assert len(read(ws, "docs/aai/user_stories.json")) == 4 and len(read(ws, "docs/aai/test_cases.json")) == 4
    doc = (ws / "docs/aai/REQUIREMENTS.md").read_text(encoding="utf-8")
    assert "EPIC-DPT-001" in doc and "EPIC-DPT-002" in doc
    # only the file: the others go
    alone = {**OVERVIEW, **epic(3, 5)}
    assert len(factory.requirements.check(pid, package(alone))["others"]) == 4
    factory.requirements.load(pid, package(alone), user=users["product_owner"], remove_others=True)
    assert len(read(ws, "docs/aai/user_stories.json")) == 2
    assert "EPIC-DPT-001" not in (ws / "docs/aai/REQUIREMENTS.md").read_text(encoding="utf-8")


def test_a_delivery_started_later_uses_the_loaded_requirements_once(factory, fake_server, env):  # noqa: F811
    users, fake, pid = env
    model = Model()
    fake_server.replies = model
    factory.requirements.load(pid, package({**OVERVIEW, **epic(1, 1)}), user=users["business_analyst"], name="dpt.zip")
    p = factory.pipelines.start(project_id=pid, request="Build it", created_by="admin")
    drive(factory)
    assert "dpt.zip" in stage(factory, p, "requirements")["message"] and not model.seen
    factory.pipelines.cancel(p, user=users["administrator"])
    p2 = factory.pipelines.start(project_id=pid, request="Another system", created_by="admin")
    assert stage(factory, p2, "requirements")["task_id"]
