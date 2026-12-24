"""What AAI finds in the user stories by itself, and the way from a story to its result."""

import json

from aai.pipeline import requirements_check as rc
from aai.pipeline.artifacts import validate
from test_engineering_models import people, site  # noqa: F401 - fixtures

LONG = "The system stores the trip with its driver and shows the saved number to the dispatcher on the same page"


def story(sid, title, want, *texts, **more):
    return {"id": sid, "epic": "E", "feature": "F", "title": title, "as_a": "dispatcher", "i_want": want, "so_that": "trips run",
            "business_objective": "Fewer empty buses", "preconditions": ["Signed in"], "main_flow": ["Open the page"],
            "exception_flows": ["The bus is taken: a message appears"], "data_requirements": ["bus number"], "priority": 1,
            "acceptance_criteria": [{"title": f"Rule {i}", "description": x} for i, x in enumerate(texts or [LONG], 1)], **more}


def kinds(found):
    return {(f["kind"], f["story"]) for f in found}


def test_a_complete_story_has_no_findings():
    assert rc.check([story("US-1", "Plan a trip", "plan a trip for one bus")]) == []


def test_missing_unclear_double_and_contradictory():
    a = story("US-1", "Plan a trip", "plan a trip for one bus",
              "A driver may drive at most 9 hours on one day, and the page shows the sum of the hours next to the name of the driver.",
              "The dispatcher can cancel a trip after the departure and the page then shows the reason together with the name.")
    b = story("US-2", "Plan a trip", "plan a trip for one bus",
              "A driver may drive at most 10 hours on one day, and the page shows the sum of the hours next to the name of the driver.",
              "The dispatcher cannot cancel a trip after the departure and the page then shows the reason together with the name.")
    b["acceptance_criteria"][1]["description"] = b["acceptance_criteria"][1]["description"].replace("cannot", "can not")
    c = story("US-3", "Search", "find trips quickly", rules=["BR-1", "BR-9"], preconditions=[], priority=None)
    found = rc.check([a, b, c], rules={"BR-1": "draft"})
    assert {("duplicate", "US-2"), ("contradictory", "US-2"), ("ambiguous", "US-3"), ("missing", "US-3")} == kinds(found)
    contradictions = [f["message"] for f in found if f["kind"] == "contradictory"]
    assert len(contradictions) == 2 and "10 against 9" in contradictions[0] and "excludes" in contradictions[1]
    missing = " ".join(f["message"] for f in found if f["kind"] == "missing")
    assert "preconditions" in missing and "priority" in missing and "BR-1 is not approved" in missing and "BR-9 does not exist" in missing


def test_unclear_words_are_whole_words_and_also_arabic():
    ok = story("US-1", "Breakfast", "book breakfast for some_id")
    ar = story("US-2", "بحث", "أريد البحث بسرعة عن الرحلات")
    assert kinds(rc.check([ok, ar])) == {("ambiguous", "US-2")}


def test_a_circle_or_an_unknown_story_is_refused_when_saving():
    a, b = story("US-1", "One", "one thing here", depends_on=["US-2"]), story("US-2", "Two", "two other things", depends_on=["US-1"])
    assert "circle: US-1 -> US-2 -> US-1" in validate("user_stories", json.dumps([a, b]))[0]
    b["depends_on"] = ["US-7"]
    assert "US-7, which is not a story" in validate("user_stories", json.dumps([a, b]))[0]
    b["depends_on"] = "US-1"
    assert "must be a list" in validate("user_stories", json.dumps([a, b]))[0]
    del b["depends_on"]
    assert validate("user_stories", json.dumps([a, b])) == []


def test_criteria_without_a_test_case_are_named():
    s = [story("US-1", "Plan a trip", "plan a trip for one bus")]
    assert kinds(rc.check(s, cases=[])) == {("untested", "")}


def test_the_way_to_the_result_does_not_call_a_plan_a_result(people):  # noqa: F811
    p, docs = people, people.f.orchestrator.workspace(people.pid) / "docs/aai"
    (docs / "mockups").mkdir(parents=True)
    (docs / "mockups/trip.html").write_text("<html></html>")
    (docs / "user_stories.json").write_text(json.dumps([story("US-1", "Plan", "plan a trip", screen="trip"), story("US-2", "Pay", "pay the driver", screen="pay")]))
    (docs / "dev_plan.json").write_text(json.dumps([{"id": "D1", "title": "x", "status": "done", "stories": ["US-1"], "files": ["Trip.java"]}]))
    (docs / "test_cases.json").write_text(json.dumps([{"id": "TC-1", "story_id": "US-1", "title": "t", "criterion_id": "AC 01"}]))
    d = p.owner.get(f"/api/projects/{p.pid}/requirements").json()
    one, two = d["trace"]
    assert (one["design"], one["code"], one["test_cases"], one["result"], one["status"]) == ("trip", ["Trip.java"], ["TC-1"], "not executed", "not checked")
    assert two["design_missing"] and two["status"] == "not started"
    (docs / "evidence").mkdir(exist_ok=True)
    from aai.quality.evidence import EVIDENCE_JSON
    (docs.parent.parent / EVIDENCE_JSON).write_text(json.dumps({"started": "2026-12-24T10:00:00", "traceability": [
        {"story": "US-1", "code": ["Trip.java"], "tests": ["TripTest.java"], "result": "passed", "status": "implemented"}]}))
    one = p.owner.get(f"/api/projects/{p.pid}/requirements").json()["trace"][0]
    assert one["result"] == "passed" and one["executed"] == "2026-12-24T10:00:00" and one["tests"] == ["TripTest.java"]
