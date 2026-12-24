"""v32: detailed acceptance criteria (AC 01, AC 02 ...) under each user story, each test case linked to one, in AAI and
in TFS / Azure DevOps. Asked for on the intranet PC: stories had four generic bullets and every test case hung on the
story itself."""

import json
from types import SimpleNamespace

import httpx
import pytest

from aai.harness import criteria_batches, java_approval, java_rules
from aai.harness.criteria_batches import PROMPT
from aai.harness.loop import NullHooks
from aai.harness.policy import Policy
from aai.harness.tools import ToolContext, ToolRegistry
from aai.integrations.tfs import TfsClient, TfsError
from aai.llm.types import ChatResponse
from aai.pipeline import criteria
from aai.pipeline.artifacts import cross_check, register, validate
from tests.test_integrations import TFS_CFG, FakeTfs
from tests.test_pipeline import STORIES, Model, act, approve, criteria_reply, drive, env, server, stage, status  # noqa: F401

LONG = ("Given a signed-in user on the booking screen, when they choose the same city as origin and destination and press"
        " Save, the trip is not saved and the destination field shows the reason.")
STORY = {"id": "US-001", "epic": "Trips", "feature": "Booking", "title": "Book a trip", "as_a": "user",
         "i_want": "to book a trip", "so_that": "I can travel"}
OLD = {**STORY, "acceptance_criteria": ["Select the cities", "Show the total cost"]}
NEW = {**STORY, "acceptance_criteria": [{"id": "AC 01", "title": "Select the cities", "description": LONG},
                                        {"id": "AC 02", "title": "Show the total cost", "description": "Before saving. " + LONG}]}


def case(n, crit=None, **kw):
    return {"id": f"TC-{n:03d}", "story_id": "US-001", "title": f"Case {n}", "steps": [{"action": "a", "expected": "b"}],
            **({"criterion_id": crit} if crit else {}), **kw}


def context(ws):
    (ws / "docs/aai").mkdir(parents=True, exist_ok=True)
    reg = ToolRegistry()
    register(reg)
    return reg, ToolContext(Policy(ws, {"save_artifact"}))


def test_every_criterion_needs_its_own_linked_test_case():
    assert validate("user_stories", json.dumps([OLD])) == [] == validate("user_stories", json.dumps([NEW]))
    assert "description" in validate("user_stories", json.dumps([{**STORY, "acceptance_criteria": [{"title": "x"}]}]))[0]
    assert cross_check([case(1, "AC 01"), case(2, "AC 02")], [NEW]) == []
    assert cross_check([case(1, "AC 01")], [NEW]) == ["acceptance criterion US-001/AC 02 has no test case"]
    assert "unknown acceptance criterion AC 09" in cross_check([case(1, "AC 01"), case(2, "AC 02"), case(3, "AC 09")], [NEW])[0]
    assert "does not name" in cross_check([case(1, "AC 01"), case(2, "AC 02"), case(3)], [NEW])[0]
    assert cross_check([case(1)], [OLD]) == []  # projects made before v32 stay valid


def test_generic_or_repeated_descriptions_are_reported():
    def why(*items):
        return " ".join(criteria.detail_problems({"acceptance_criteria": [dict(zip(("title", "description"), i)) for i in items]}))
    assert "too short" in why(("Select cities", "The system should allow users to select cities."))
    assert "same description" in why(("One", LONG), ("Two", LONG))
    assert "same title" in why(("One", LONG), ("one.", LONG + " More."))
    assert why(("One", LONG)) == "" and "no title and description" in " ".join(criteria.detail_problems(OLD))


def test_saving_gives_ids_and_links(tmp_path):
    reg, ctx = context(tmp_path)
    raw = {**NEW, "acceptance_criteria": [{"title": "Select the cities", "description": LONG}, {"id": "ac-1", "title": "Cost", "description": LONG}]}
    assert reg.execute(ctx, "save_artifact", {"kind": "user_stories", "content": json.dumps([raw])}).ok
    saved = json.loads((tmp_path / "docs/aai/user_stories.json").read_text(encoding="utf-8"))
    assert [c["id"] for c in saved[0]["acceptance_criteria"]] == ["AC 02", "AC 01"]  # an id in use is kept
    r = reg.execute(ctx, "save_artifact", {"kind": "test_cases", "content": json.dumps([case(1, criterion=1)])})
    assert r.ok and "US-001/AC 01" in r.output  # still without a test case
    assert json.loads((tmp_path / "docs/aai/test_cases.json").read_text(encoding="utf-8"))[0]["criterion_id"] == "AC 02"
    r = reg.execute(ctx, "save_artifact", {"kind": "test_cases", "mode": "append", "content": json.dumps([case(2)])})
    assert not r.ok and "criterion_id" in r.output


class Gateway:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def model_for(self, purpose):
        return {"context_window": 8192}

    def chat(self, purpose, req, **kw):
        self.prompts.append(req.messages[-1].content)
        r = self.replies.pop(0) if self.replies else criteria_reply
        return ChatResponse(content=r(self.prompts[-1]) if callable(r) else r, model_id="m")


def test_a_story_the_model_cannot_detail_does_not_lose_the_others(tmp_path):
    reg, ctx = context(tmp_path)
    second = {**OLD, "id": "US-002"}
    f = tmp_path / "docs/aai/user_stories.json"
    f.write_text(json.dumps([OLD, second]), encoding="utf-8")
    weak = json.dumps({"criteria": [{"covers": [1, 2], "title": "Cities", "description": "Select cities."}]})
    missing = json.dumps({"criteria": [{"covers": [1], "title": "Cities", "description": LONG}]})
    gw = Gateway(weak, missing, "not json")
    agent = SimpleNamespace(id="business_requirements", model_purpose="default", required_capabilities=None)
    runner = SimpleNamespace(gateway=gw, registry=reg)
    res = criteria_batches.run(runner, agent, {}, ctx, NullHooks(), {"step": 2})
    assert res.status == "failed" and "1 of 2 stories" in res.error and "US-001" in res.error
    assert "too short" in gw.prompts[1] and "[2]" in gw.prompts[2]  # the model is told what to correct
    saved = json.loads(f.read_text(encoding="utf-8"))
    assert not criteria.detailed(saved[0]) and criteria.detail_problems(saved[1]) == []
    gw = runner.gateway = Gateway()
    res = criteria_batches.run(runner, agent, {}, ctx, NullHooks(), res.state)
    assert res.status == "succeeded" and "4 detailed" in res.summary and len(gw.prompts) == 1  # only the open story


def test_retry_of_the_row_continues_with_the_open_stories(factory, fake_server, env):  # noqa: F811
    users, fake, pid = env
    model, bad = Model(), [True]

    def reply(body):
        text = next((m["content"] for m in body["messages"] if m["role"] == "user"), "")
        return "{}" if text.startswith(PROMPT) and '"US-002"' in text and bad[0] else model(body)
    fake_server.replies = reply
    P = factory.pipelines
    p = P.start(project_id=pid, request="Trips", created_by="admin")
    drive(factory)
    approve(factory, p, "approve_requirements", users["business_analyst"])
    st = stage(factory, p, "user_stories")
    assert st["status"] == "failed" and "US-002" in st["message"], st
    bad[0] = False
    P.retry(p, "user_stories", user=users["administrator"])
    drive(factory)
    again = stage(factory, p, "user_stories")
    assert again["status"] == "succeeded" and again["task_id"] == st["task_id"]
    assert model.seen.count("Break down into epics") == 1  # the stories were not written again


@pytest.mark.parametrize("types,cfg,said", [(["User Story"], {}, "no 'Acceptance Criteria' work item type"),
                                           (["User Story", "Acceptance Criteria"], {"criteria_type": "none"}, "keeps acceptance criteria")])
def test_without_the_type_test_cases_link_to_the_story(factory, fake_server, env, types, cfg, said):  # noqa: F811
    users, fake, pid = env
    fake.types = ["Epic", "Feature", "Test Case", *types]
    c = factory.connections
    for old in c.list(None, "tfs"):
        c.delete(old["id"], actor="admin")
    c.create(kind="tfs", name="tfs", created_by="admin", secret="pat-123", config={**TFS_CFG, "allow_write": True, **cfg})
    fake_server.replies = Model()
    p = factory.pipelines.start(project_id=pid, request="Trips", created_by="admin")
    drive(factory)
    approve(factory, p, "approve_requirements", users["business_analyst"])
    approve(factory, p, "approve_stories", users["business_analyst"])
    approve(factory, p, "approve_tests", users["qa_lead"])
    assert status(factory, p)["tfs_tests"] == "succeeded" and said in stage(factory, p, "tfs_stories")["message"]
    tfs = factory.pipelines.get(p)["context"]["tfs"]
    story = next(i for i in fake.items.values() if str(i["System.Title"]).startswith("US-001"))
    assert "<b>AC 01 Driver" in story["Microsoft.VSTS.Common.AcceptanceCriteria"] and not tfs.get("acceptance_criteria")
    ops = next(o for o in fake.ops if any(x["path"].endswith("TCM.Steps") for x in o))
    assert next(x for x in ops if x["path"] == "/relations/-")["value"]["url"].endswith(f"/{tfs['user_stories']['US-001']}")
    assert "US-001 AC 01 Driver" in next(x for x in ops if x["path"].endswith("System.Description"))["value"]


def test_criteria_type_detection_and_old_stories():
    def client(names, **cfg):
        fake = FakeTfs()
        fake.types = names
        return TfsClient({**TFS_CFG, "api_version": "5.0", **cfg}, "pat-123", transport=httpx.MockTransport(fake.handler))
    assert client(["Bug", "acceptance criteria"]).criteria_type() == "acceptance criteria"
    assert client(["Bug"]).criteria_type() is None
    assert client(["Task"], criteria_type="task").criteria_type() == "Task"
    with pytest.raises(TfsError, match="no work item type 'Rule'"):
        client(["Bug"], criteria_type="Rule").criteria_type()
    from aai.pipeline.engine import PipelineEngine
    # a story from before v32 gets no new items, and TFS is not asked
    assert PipelineEngine._tfs_criteria(None, {"id": 1}, {"tfs": {}}, None, {}, [OLD]) == (0, "")


def test_long_descriptions_do_not_widen_rules_or_approval_rights(tmp_path):
    (tmp_path / "docs/aai").mkdir(parents=True)
    f = tmp_path / "docs/aai/user_stories.json"
    s = json.loads(json.dumps(NEW))
    s["acceptance_criteria"][0]["description"] += " It cannot be approved by the user."
    f.write_text(json.dumps([s]), encoding="utf-8")
    assert java_rules.rule_stories(tmp_path) == {}
    assert java_approval.approver_roles(tmp_path) == ["admin"]
    s["acceptance_criteria"][0]["description"] += " Two trips of one bus must not overlap."
    f.write_text(json.dumps([s]), encoding="utf-8")
    assert list(java_rules.rule_stories(tmp_path)) == ["US-001"]


def test_tree_for_the_screens():
    t = criteria.tree([NEW], [case(1, "AC 01"), case(2)], {"acceptance_criteria": {"US-001/AC 01": 77}})
    s = t["stories"][0]
    assert s["criteria"][0]["tests"][0]["id"] == "TC-001" and s["criteria"][0]["tfs_id"] == 77
    assert t["criteria_without_tests"] == ["US-001/AC 02"] and [x["id"] for x in s["unlinked_tests"]] == ["TC-002"]
    old = criteria.tree([OLD], [case(1, criterion=2)])
    assert old["stories"][0]["criteria"][1]["tests"] and old["stories_without_detail"] == ["US-001"]
    assert criteria.tree({}, None)["stories"] == []
