"""What an experienced designer adds to tables and workflows: fixed rules, each addition checked."""

from __future__ import annotations

import copy

import pytest

from aai import generators
from aai.engineering import blueprint
from aai.pipeline import blueprints, expert_design

TEXT = """Equipment rental.
- Maintain machines: code, name, inspection expiry
- Block every machine that is not Usable, or whose inspection has expired, from a rental
- A machine cannot be used twice at the same time
- The supervisor approves a rental; separation of duties
- Warn before an inspection expires
- Rental dashboard
- Attach documents to a machine
- Lists as PDF
"""
ACCESS = {"create": ["clerk"], "read": ["*"], "update": ["clerk"], "delete": []}


def text(**more):
    return {"type": "text", "length": 60, **more}


RENTAL = {
    "format": 1, "project": {"name": "Rental"}, "roles": [{"key": "clerk", "label": "Clerk"}, {"key": "supervisor", "label": "Supervisor"}, {"key": "admin", "label": "Administrator"}],
    "data_model": {"entities": {
        "machine": {"description": "What is rented", "access": ACCESS, "fields": {"code": text(required=True, unique=True), "name": text(required=True), "inspection_expiry": {"type": "date", "required": True},
                                                                                  "usability": text(length=30, required=True, values=["USABLE", "BROKEN"])}},
        "rental": {"description": "Who has which machine", "access": ACCESS, "fields": {"machine": {"type": "reference", "to": "machine", "required": True}, "customer": text(required=True),
                                                                                       "start_at": {"type": "datetime", "required": True}, "end_at": {"type": "datetime", "required": True}}}}},
    "entities": {"machine": {"label": "Machine", "plural": "Machines"}, "rental": {"label": "Rental", "plural": "Rentals"}},
    "fields": {"machine": {"usability": {"label": "Usability", "values": {"USABLE": {"label": "Usable"}, "BROKEN": {"label": "Broken"}}}}},
    "workflows": {"rental_status": {"entity": "rental", "initial": "draft", "states": {"draft": {}, "waiting": {}, "approved": {"final": True}, "rejected": {"final": True}}, "transitions": {
        "hand_in": {"from": ["draft"], "to": "waiting", "roles": ["clerk"]}, "approve_rental": {"from": ["waiting"], "to": "approved", "roles": ["supervisor"], "not_by": ["start"]},
        "reject_rental": {"from": ["waiting"], "to": "rejected", "roles": ["supervisor"], "comment": True}}}}}


@pytest.fixture(scope="module")
def done():
    before = copy.deepcopy(RENTAL)
    body, notes, left = expert_design.complete(RENTAL, TEXT)
    assert RENTAL == before, "the given blueprint stays as it is"
    assert blueprint.problems(body) == [] and notes and not left
    return body


def test_a_machine_is_never_used_twice(done):
    booking = done["entities"]["rental"]["bookings"][0]
    assert (booking["resource"], booking["from"], booking["to"]) == ("machine", "start_at", "end_at")
    assert booking["free_states"] == ["rejected"] and booking["gap_setting"] in done["settings"]


def test_the_end_comes_after_the_start(done):
    assert done["business_rules"]["TIME-rental-end_at"]["logic"]["when"] == {"field": "end_at", "op": "<=", "other": "start_at"}


def test_a_broken_machine_and_an_old_inspection_stop_the_rental(done):
    told = str(done["entities"]["rental"].get("checks")) + str(done["business_rules"])
    assert "USABLE" in told and "inspection_expiry" in told


def test_warnings_messages_dashboard_pdf_and_files(done):
    assert any(a["entity"] == "machine" for a in done["alerts"])
    assert {n["event"] for n in done["notifications"]} >= {"rental.hand_in", "rental.reject_rental"}
    assert [x["key"] for x in done["dashboards"]] == ["board_rental"] and done["exports"] == ["pdf"] and done["entities"]["machine"]["attachments"] is True


def test_nothing_is_added_that_the_request_does_not_ask_for():
    body, _, _ = expert_design.complete(RENTAL, "Equipment rental with machines.")
    assert not any(k in body for k in ("alerts", "dashboards", "exports", "assistant", "defects")) and "bookings" not in body["entities"]["rental"]


def test_a_broken_blueprint_stays_as_it_is():
    wrong = copy.deepcopy(RENTAL)
    wrong["workflows"]["rental_status"]["initial"] = "nowhere"
    assert expert_design.complete(wrong, TEXT) == (wrong, [], [])


def test_the_completed_design_becomes_an_application(done, tmp_path):
    made = generators.into(tmp_path, done | {"stack": {"framework": "aspnet"}} if "stack" in done else done, "aspnet")
    assert len(made["files"]["written"] if "written" in made["files"] else made["files"]) > 0
    assert (tmp_path / "docs/openapi.json").is_file()


def test_the_longest_name_wins():
    bp = {"data_model": {"entities": {"vehicle": {}, "vehicle_group": {}}}}
    assert expert_design.named("Maintain vehicle groups", bp) == ["vehicle_group"]
    assert expert_design.named("A vehicle belongs to a vehicle group", bp) == ["vehicle", "vehicle_group"]


def test_a_part_that_the_blueprint_has_is_no_open_point(done):
    story = {"id": "US-1", "title": "Rental list as PDF", "acceptance_criteria": ["The rental list is exported as PDF"]}
    assert blueprints.open_points(story, done, ["rental"]) == []
    assert blueprints.open_points(story, RENTAL, ["rental"]) != []


def test_decisions_belong_to_other_people_and_ask_for_a_code():
    told = TEXT + "- Refuse approval by the creator of the rental\n- Ask the supervisor for the authentication code before approving\n- A cancelled rental keeps its number\n"
    plain = copy.deepcopy(RENTAL)
    del plain["workflows"]["rental_status"]["transitions"]["approve_rental"]["not_by"]
    body, _, left = expert_design.complete(plain, told)
    flow = body["workflows"]["rental_status"]
    assert not left and flow["transitions"]["approve_rental"]["not_by"] == ["start"] and body["entities"]["rental"]["steps"]["approve_rental"]["code"] is True
    assert flow["transitions"]["cancel_rental"] == {"from": ["draft", "waiting"], "to": "cancelled", "roles": ["clerk"], "comment": True}
    assert "cancelled" in body["entities"]["rental"]["bookings"][0]["free_states"]  # a cancelled rental gives the machine back


def test_a_report_that_is_refused_goes_back_one_step():
    plain = copy.deepcopy(RENTAL)
    plain["data_model"]["entities"]["rental_report"] = {"description": "Report", "fields": {"rental": {"type": "reference", "to": "rental", "required": True}, "notes": {"type": "text", "length": 200}},
                                                        "access": copy.deepcopy(plain["data_model"]["entities"]["rental"]["access"])}
    flow = plain["workflows"]["rental_status"]
    who = next(iter(flow["transitions"].values()))["roles"]
    last = next(s for s, x in flow["states"].items() if x.get("final"))
    before = next(t for t in flow["transitions"].values() if t["to"] == last)["from"][0]
    flow["states"] |= {last: {}, "reported": {}, "closed": {"final": True}, "refused": {"final": True}}
    flow["transitions"] |= {"send_report": {"from": [last], "to": "reported", "roles": who}, "approve_report": {"from": ["reported"], "to": "closed", "roles": who, "not_by": ["start"]},
                            "refuse_report": {"from": ["reported"], "to": "refused", "roles": who, "comment": True}}
    body, _, left = expert_design.complete(plain, TEXT)
    moves = body["workflows"]["rental_status"]["transitions"]
    assert not left and before and moves["refuse_report"]["to"] == last and moves["approve_report"]["not_by"] == ["send_report"]


def test_the_stops_of_a_journey_lie_inside_it():
    who = {"create": ["clerk"], "read": ["*"], "update": ["clerk"], "delete": ["clerk"]}
    time = {"type": "datetime", "required": True}
    bp = copy.deepcopy(RENTAL)
    bp["data_model"]["entities"] |= {"visit": {"description": "Visit", "fields": {"name": {"type": "text", "length": 50, "required": True}, "planned_departure": time, "planned_arrival": time}, "access": who},
                                     "visit_stop": {"description": "Stop", "fields": {"visit": {"type": "reference", "to": "visit", "required": True, "on_delete": "cascade"}, "start_at": time, "end_at": time}, "access": who}}
    bp["entities"] |= {"visit": {"label": "Visit", "plural": "Visits"}, "visit_stop": {"label": "Visit stop", "plural": "Visit stops"}}
    body, _, left = expert_design.complete(copy.deepcopy(bp), TEXT + "- Check that stops follow each other in time and lie inside the visit\n")
    checks = {c["key"]: c for c in body["entities"]["visit_stop"]["checks"]}
    assert not left and set(checks) == {"inside", "apart"} and checks["inside"]["where"][0] == {"field": "planned_departure", "op": "<=", "path": "start_at"}
    assert "checks" not in expert_design.complete(bp, TEXT)[0]["entities"]["visit_stop"]
