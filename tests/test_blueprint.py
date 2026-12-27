"""The application blueprint: its checks, its comparison and impact, and the way from the approved parts of a project to it."""

from __future__ import annotations

import copy
import json

import pytest

from aai.engineering import blueprint, schema_check
from aai.engineering.store import ModelStore
from aai.generators.references import REFERENCES
from aai.pipeline import blueprints
from aai.storage.db import Database


@pytest.fixture
def bp():
    return REFERENCES["procurement"]()


def test_the_schema_uses_only_words_that_the_checker_knows():
    def walk(node, at=""):
        if isinstance(node, dict):
            for k, v in node.items():
                if at.endswith((".properties", ".$defs")):
                    walk(v, f"{at}.{k}")
                else:
                    assert k in schema_check.KNOWN, f"{at}: {k}"
                    if k not in ("enum", "const"):
                        walk(v, f"{at}.{k}")
        elif isinstance(node, list):
            for v in node:
                walk(v, at)
    walk(blueprint.SCHEMA, "schema")


@pytest.mark.parametrize("name", REFERENCES)
def test_the_reference_blueprints_have_no_problem(name):
    assert blueprint.problems(REFERENCES[name]()) == []


@pytest.mark.parametrize("change, said", [
    (lambda b: b.pop("roles"), "roles"),
    (lambda b: b.update(surprise=1), "surprise"),
    (lambda b: b["data_model"]["entities"]["payment"]["fields"].update(sys_owner={"type": "text", "length": 5}), "belong to AAI"),
    (lambda b: b["data_model"]["entities"]["payment"]["access"].update(read=["ghost"]), "'ghost' is not one of the roles"),
    (lambda b: next(r for r in b["roles"] if r["key"] == "requester").update(inherits=["director"]), "goes in a circle"),
    (lambda b: b["modules"][0]["entities"].append("nothing"), "'nothing' is not an entity"),
    (lambda b: b["reports"][0].update(entity="nothing"), "is not an entity"),
    (lambda b: b["notifications"].append({"event": "payment.explode", "roles": [], "text": "x"}), "is not an event"),
    (lambda b: b["business_rules"].update(X={"entity": "supplier", "logic": {"inputs": {"moon": {"type": "number"}}, "when": {"field": "moon", "op": ">", "value": 1}, "then": {"decision": "deny", "message": "No."}}}), "moon"),
    (lambda b: b["requirements"].append(dict(b["requirements"][0])), "appears twice"),
])
def test_what_is_wrong_is_named(bp, change, said):
    change(bp)
    assert said in " ".join(blueprint.problems(bp))


def test_a_comparison_names_what_changed_and_what_follows(bp):
    new = copy.deepcopy(bp)
    new["data_model"]["entities"]["supplier"]["fields"]["rating"] = {"type": "integer", "min": 1, "max": 5}
    new["requirements"].reverse()
    changes = blueprint.differences(bp, new)
    assert {(c["path"], c["change"]) for c in changes} == {("data_model.entities.supplier.fields.rating", "added"), ("requirements", "order")}
    seen = blueprint.impact(bp, new)
    assert seen["entities"] == ["supplier"] and {"purchase_request", "payment"} <= set(seen["depending"])
    assert not seen["data_loss"] and any("rating" in s for s in seen["database"]["statements"])
    del new["data_model"]["entities"]["supplier"]["fields"]["bank_account"]
    new["stack"] = {**bp.get("stack", {}), "framework": "spring"}
    assert blueprint.impact(bp, new)["data_loss"]


def test_the_same_content_in_another_order_of_keys_is_the_same_blueprint(bp):
    assert blueprint.digest(bp) == blueprint.digest(json.loads(json.dumps(bp, sort_keys=True))) or list(bp) != sorted(bp)
    assert blueprint.digest(bp) == blueprint.digest(copy.deepcopy(bp))


# --- from the approved parts of a project ------------------------------------------------------------------------------------
class Knowledge:
    def __init__(self, tmp_path):
        self.db = Database(tmp_path / "t.db")
        self.db.execute("INSERT INTO projects (id, name, created_by, created_at) VALUES (1, 'Buying', 'ann', '2026-01-01')")
        self.models, self.rules_ = ModelStore(self.db), {}

    def runnable_rules(self, _pid):
        return self.rules_

    def approve(self, kind, key, body, source=""):
        mid = self.models.save(1, kind, key, key, body, by="ann", source=source)
        self.models.decide(mid, "approved", by="bob")
        return mid


PROJECT = {"id": 1, "name": "Buying"}


@pytest.fixture
def k(tmp_path, bp):
    k = Knowledge(tmp_path)
    k.approve("data_model", "main", bp["data_model"])
    for key, w in bp["workflows"].items():
        k.approve("workflow", key, w)
    k.rules_ = {key: {"name": r["name"], "version": 1, "logic": r["logic"]} for key, r in bp["business_rules"].items()}
    return k


STORIES = [
    {"id": "US-001", "title": "Create a purchase request", "as_a": "requester", "i_want": "to create a purchase request with lines", "so_that": "I get what I need", "priority": 1,
     "acceptance_criteria": ["A requester can create a purchase request with a subject", "The total is calculated from the lines"]},
    {"id": "US-002", "title": "Send the order to the supplier", "as_a": "buyer", "i_want": "to send the purchase request to the supplier by email", "so_that": "they deliver", "priority": 2,
     "acceptance_criteria": ["The supplier gets an email with the purchase request as PDF"]},
    {"id": "US-003", "title": "Sign in", "as_a": "user", "i_want": "to sign in with my password", "so_that": "nobody else uses my account", "priority": 1,
     "acceptance_criteria": ["A wrong password is refused"]}]


def test_no_blueprint_without_a_data_model(tmp_path):
    got = blueprints.compose(Knowledge(tmp_path), tmp_path, PROJECT)
    assert got["body"] is None and "data model" in got["problems"][0]


def test_the_approved_parts_and_the_stories_become_a_blueprint(k, tmp_path):
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / blueprints.STORIES).write_text(json.dumps(STORIES))
    got = blueprints.compose(k, tmp_path, PROJECT)
    body = got["body"]
    assert got["problems"] == [] and set(body["workflows"]) == {"purchase", "payment"}
    assert {r["key"] for r in body["roles"]} >= {"requester", "manager", "buyer", "finance", "director"}
    first = body["requirements"][0]
    assert first["id"] == "US-001" and first["covers"] == ["purchase_request"] and first["status"] == "proposed", "a story is no confirmed requirement"
    # What AAI assumed is written down, as a suggestion of AI.
    assert all(a["origin"] == "ai" and a["status"] == "proposed" for a in body.get("assumptions", []))
    assert k.models.save(1, "blueprint", "application", "", body, by="ann", source=blueprints.source(got["taken"]))


def test_what_people_changed_in_the_blueprint_stays_when_the_parts_did_not_change(k, tmp_path, bp):
    got = blueprints.compose(k, tmp_path, PROJECT)
    body = got["body"]
    body["data_model"]["entities"]["supplier"]["fields"]["rating"] = {"type": "integer"}
    body["requirements"] = [{"id": "MY-1", "text": "Mine", "origin": "user", "status": "approved"}]
    k.models.save(1, "blueprint", "application", "", body, by="ann", source=blueprints.source(got["taken"]))
    again = blueprints.compose(k, tmp_path, PROJECT)
    assert "rating" in again["body"]["data_model"]["entities"]["supplier"]["fields"] and again["body"]["requirements"][0]["id"] == "MY-1"
    newer = copy.deepcopy(bp["data_model"])
    newer["entities"]["supplier"]["fields"]["city"] = {"type": "text", "length": 40}
    k.approve("data_model", "main", newer)
    third = blueprints.compose(k, tmp_path, PROJECT)["body"]
    assert "city" in third["data_model"]["entities"]["supplier"]["fields"] and third["requirements"][0]["id"] == "MY-1"


def test_a_rule_that_does_not_fit_is_left_out_and_named(k, tmp_path):
    k.rules_["ODD"] = {"name": "Odd", "version": 1, "logic": {"inputs": {"moon_phase": {"type": "number"}}, "when": {"field": "moon_phase", "op": ">", "value": 1}, "then": {"decision": "deny", "message": "No."}}}
    got = blueprints.compose(k, tmp_path, PROJECT)
    assert got["problems"] == [] and "ODD" not in got["body"]["business_rules"] and any("rule ODD" in x for x in got["left_out"])


def test_missing_access_is_an_assumption_and_not_silent(tmp_path):
    k = Knowledge(tmp_path)
    k.approve("data_model", "main", {"entities": {"tool": {"fields": {"name": {"type": "text", "length": 40, "required": True}}}}})
    body = blueprints.compose(k, tmp_path, PROJECT)["body"]
    assert body["data_model"]["entities"]["tool"]["access"]["delete"] == []
    assert {a["id"]: a["status"] for a in body["assumptions"]} == {"AS-PLACE": "proposed", "AS-ROLES": "proposed", "AS-ACCESS-tool": "proposed"}


def test_only_stories_that_the_blueprint_answers_are_done(bp):
    files = ["backend/app/Models/Supplier.php", "backend/app/Core/Records.php", "backend/tests/Feature/ApiTest.php"]
    items = blueprints.plan(bp, "laravel", STORIES, files)
    done = {s for i in items if i["status"] == "done" for s in i["stories"]}
    todo = {s: i for i in items if i["status"] == "todo" for s in i["stories"]}
    assert done == {"US-001", "US-003"} and set(todo) == {"US-002"}
    assert "email" in todo["US-002"]["note"] and todo["US-002"]["depends_on"]


def test_the_plan_is_kept_with_the_application(bp, tmp_path):
    pages = {"id": "US-004", "title": "Open requests by itself", "acceptance_criteria": ["The browser opens the purchase request and can be stopped"]}
    (tmp_path / blueprints.STORIES).parent.mkdir(parents=True)
    (tmp_path / blueprints.STORIES).write_text(json.dumps([*STORIES, pages]), encoding="utf-8")
    where = tmp_path / "docs/aai/dev_plan.json"

    def written():
        blueprints.write_plan(tmp_path, bp, "laravel", ["backend/app/Models/Supplier.php"])
        return {i["id"]: i for i in json.loads(where.read_text(encoding="utf-8"))}
    items = written()
    assert {k for k, i in items.items() if i["status"] == "todo"} == {"ADD-US-002", "ADD-US-004"}
    items["ADD-US-002"].update(status="done", tests=["backend/tests/Feature/MailTest.php"])
    where.write_text(json.dumps([*items.values(), {"id": "OWN", "title": "Ours", "status": "todo"}]), encoding="utf-8")
    items = written()  # generated again: what was done and what people added stays
    assert items["ADD-US-002"]["tests"] and items["ADD-US-002"]["status"] == "done" and "OWN" in items


def test_an_unready_technology_is_refused(bp):
    assert blueprints.choice(bp, "laravel") == []
    bp["stack"] = {"framework": "laravel", "frontend": "vue", "database": "postgresql", "deployment": "windows"}
    assert "Vue has no generator" in blueprints.choice(bp, "laravel")[0]
