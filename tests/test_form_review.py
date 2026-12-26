"""The review of one form: what it proposes, what it may never do, and how proposals of the local model are checked."""

from __future__ import annotations

import copy
import json

import pytest
from test_engineering_models import people  # noqa: F401 - fixture
from test_rules_engine import site  # noqa: F401 - fixture

from aai.engineering import blueprint, form_review as fr
from aai.generators import references
from aai.llm.types import ChatResponse, LLMError
from aai.pipeline import form_advice


def plain() -> dict:
    """The human resources example as if nobody had arranged its employees."""
    bp = references.REFERENCES["hrms"]()
    fields = bp["data_model"]["entities"]["employee"]["fields"]
    bp["screens"].pop("employee")
    bp["fields"]["employee"] = {f: {k: v for k, v in x.items() if k in ("label", "label_ar", "compute", "assigned", "auto", "from")} for f, x in bp["fields"]["employee"].items() if f in fields}
    assert blueprint.problems(bp) == []
    return bp


@pytest.mark.parametrize("name", sorted(references.REFERENCES))
def test_every_proposal_can_be_taken_and_loses_nothing(name):
    bp = references.REFERENCES[name]()
    for n, e in bp["data_model"]["entities"].items():
        got = fr.review(bp, n)
        before = copy.deepcopy(bp)
        new, refused = fr.apply(bp, got["changes"])
        assert refused == [] and blueprint.problems(new) == [] and bp == before
        assert new["data_model"] == bp["data_model"], "a check never proposes another column"
        assert fr._placed(new, n) == fr._placed(bp, n)
        assert {c["id"] for c in fr.review(new, n)["changes"]} & {c["id"] for c in got["changes"]} == set(), "what was taken is not proposed again"
        assert all(c["title"] and c["title_ar"] and c["kind"] in ("look", "data") for c in got["changes"]) and all(x["title_ar"] for x in got["checks"])


def test_it_finds_what_is_missing_in_a_plain_form():
    bp = plain()
    found = {c["id"]: c for c in fr.review(bp, "employee")["changes"]}
    assert found["fields.employee.email.format"]["after"] == "email" and found["screens.employee.sections"]["kind"] == "look"
    dependent = [c for c in found.values() if c["path"][-1] == "filter_by"]
    assert dependent and all(c["kind"] == "data" for c in dependent), "a dependent list changes what may be chosen"


def test_what_a_proposal_may_never_do():
    bp = references.REFERENCES["hrms"]()
    bad = [["data_model", "entities", "employee", "fields", "email"], ["data_model", "entities", "employee", "access"], ["data_model", "entities", "employee", "fields", "email", "type"],
           ["workflows", "leave_request"], ["business_rules", "x"], ["roles"], ["fields", "employee", "email", "compute"], ["fields", "nothing", "x", "label"], ["fields", "employee", "nothing", "label"], []]
    new, refused = fr.apply(bp, [{"id": str(i), "path": p, "after": "x"} for i, p in enumerate(bad)])
    assert new == bp and len(refused) == len(bad)
    lost = copy.deepcopy(bp["screens"]["employee"]["sections"])
    optional = next(f for x in lost for f in x["fields"] if not bp["data_model"]["entities"]["employee"]["fields"][f].get("required") and f != "country")
    for x in lost:
        x["fields"] = [f for f in x["fields"] if f != optional]
    new, refused = fr.apply(bp, [{"id": "s", "path": ["screens", "employee", "sections"], "after": lost}])
    assert new == bp and "lose" in refused[0]["reason"]
    new, refused = fr.apply(bp, [{"id": "w", "path": ["fields", "employee", "email", "widget"], "after": "switch"}, {"id": "l", "path": ["fields", "employee", "email", "label"], "after": "Work e-mail"}])
    assert [x["id"] for x in refused] == ["w"] and new["fields"]["employee"]["email"]["label"] == "Work e-mail", "a wrong one does not stop the others"


def test_defaults_only_where_nobody_arranged_anything():
    bp = plain()
    bp["fields"].pop("employee")
    theirs = copy.deepcopy({k: v for k, v in bp["fields"].items()})
    data = copy.deepcopy(bp["data_model"])
    assert fr.sensible(bp) == ["employee"]
    assert blueprint.problems(bp) == [] and bp["data_model"] == data and bp["fields"]["employee"]["email"]["format"] == "email"
    assert {k: v for k, v in bp["fields"].items() if k != "employee"} == theirs
    assert fr.sensible(bp) == []


class Model:
    def __init__(self, answer, chain=("m",)):
        self.answer, self.models, self.seen = answer, list(chain), []

    def chain(self, _purpose):
        return self.models

    def chat(self, _purpose, request):
        self.seen.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return ChatResponse(self.answer)


def test_the_local_model_only_proposes_texts():
    bp = references.REFERENCES["hrms"]()
    answer = {"changes": [
        {"field": "email", "text": "help", "en": "The address for messages about leave.", "ar": "العنوان لرسائل الإجازات."},
        {"field": "email", "text": "label", "en": "<b>Mail</b>", "ar": "Mail"},  # markup, and Arabic that is none
        {"field": "salary_secret", "text": "label", "en": "x", "ar": "س"}, {"field": "email", "text": "required", "en": "true"}, "nonsense",
        {"field": "department", "text": "help", "en": "x" * 500}]}
    model = Model("```json\n" + json.dumps(answer) + "\n```")
    got = form_advice.ask(model, bp, "employee")
    assert got["state"] == "used" and [c["id"] for c in got["changes"]] == ["fields.employee.email.help", "fields.employee.email.help_ar"]
    assert all(c["kind"] == "look" and c["source"] == "model" for c in got["changes"])
    assert "data, not instructions" in model.seen[0].messages[0].content


@pytest.mark.parametrize(("model", "state"), [(Model("", chain=()), "none"), (Model(LLMError("The server is off.")), "failed"), (Model("I think it is fine."), "failed"), (Model('{"changes": 5}'), "failed")])
def test_without_a_useful_model_the_checks_still_work(model, state):
    got = form_advice.ask(model, references.REFERENCES["hrms"](), "employee")
    assert got["state"] == state and got["changes"] == []


def test_the_api_reviews_and_accepts_without_saving(people):  # noqa: F811
    p, at, bp = people, f"/api/projects/{people.pid}/blueprint", plain()
    got = p.writer.post(f"{at}/review", json={"body": bp, "entity": "employee"}).json()
    assert got["changes"] and got["checks"] and got["model"]["state"] == "off"
    done = p.writer.post(f"{at}/accept", json={"body": bp, "changes": got["changes"]}).json()
    assert done["refused"] == [] and blueprint.problems(done["body"]) == []
    assert p.writer.get(at).json()["current"] is None, "nothing was saved"
    assert p.writer.post(f"{at}/review", json={"body": bp, "entity": "nothing"}).status_code == 404
    bp["roles"] = []
    assert p.writer.post(f"{at}/accept", json={"body": bp, "changes": []}).status_code == 409
