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


def test_a_criterion_that_a_person_answered_is_no_open_point(done):
    story = {"id": "US-9", "title": "Work fast", "acceptance_criteria": [{"id": "AC 01", "title": "Fifty people at once", "description": "95 of 100 answers within a second"}]}
    answer = {"id": "US-9-AC-01", "text": "Fifty people at once", "origin": "document", "status": "approved", "answer": "Indexes of every list; the load test checks it."}
    assert blueprints.open_points(story, done, []) == ["Fifty people at once"]
    assert blueprints.open_points(story, {**done, "acceptance_criteria": [answer]}, []) == []
    for not_decided in ({"status": "proposed"}, {"origin": "ai"}, {"answer": ""}):
        assert blueprints.open_points(story, {**done, "acceptance_criteria": [{**answer, **not_decided}]}, []) != []


def test_a_condition_on_a_record_behind_a_reference_stays():
    bp = {"roles": [], "data_model": {"entities": {"state": {"fields": {"can_work": {"type": "boolean"}}}, "car": {"fields": {"state": {"type": "reference", "to": "state"}}}, "trip": {"fields": {"car": {"type": "reference", "to": "car"}}}}},
          "fields": {"trip": {"car": {"choices": {"where": [{"field": "state.can_work", "op": "=", "value": True}, {"field": "sold.at", "op": "empty"}]}}}}}
    got = blueprint.merged(bp | {"project": {"name": "Cars"}}, project={"name": "Cars"}, data_model=None, workflows={}, facts={})
    assert got["fields"]["trip"]["car"]["choices"]["where"] == [{"field": "state.can_work", "op": "=", "value": True}]


def test_a_map_and_a_library_of_videos_answer_their_words(done):
    for word, part in (("map", {"map": {}}), ("video", {"library": True})):
        story = {"id": "US-2", "title": f"See the rental on a {word}", "acceptance_criteria": [f"The rental is shown with a {word}"]}
        assert blueprints.open_points(story, done, ["rental"]) != []
        assert blueprints.open_points(story, {**done, **part}, ["rental"]) == []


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


def test_the_licence_must_fit_to_the_kind_of_the_work():
    who = {"create": ["clerk"], "read": ["*"], "update": ["clerk"], "delete": ["clerk"]}

    def link(to, **more):
        return {"type": "reference", "to": to, **more}
    bp = copy.deepcopy(RENTAL)
    bp["data_model"]["entities"] |= {
        "kind": {"description": "Kind", "fields": {"name": text(required=True)}, "access": who},
        "operator": {"description": "Operator", "fields": {"name": text(required=True), "employee_number": text(required=True)}, "access": who},
        "licence": {"description": "Licence", "fields": {"operator": link("operator", required=True), "expiry_date": {"type": "date", "required": True}}, "access": who},
        "licence_kind": {"description": "Kinds of a licence", "fields": {"licence": link("licence", required=True, on_delete="cascade"), "kind": link("kind", required=True)}, "access": who}}
    bp["data_model"]["entities"]["rental"]["fields"] |= {"operator": link("operator", required=True), "kind": link("kind")}
    bp["entities"] |= {n: {"label": n.replace("_", " ").capitalize(), "plural": n + "s"} for n in ("kind", "operator", "licence", "licence_kind")}
    body, _, left = expert_design.complete(bp, TEXT + "- An operator cannot be used twice at the same time\n- Block an operator without a valid licence from a rental\n", {"kind"})
    check = next(c for c in body["entities"]["rental"]["checks"] if c["key"] == "licence_valid")
    assert not left and check["where"] == [{"via": "licence_kind.licence", "all": [{"field": "kind", "op": "=", "path": "kind"}]}]
    assert body["data_model"]["entities"]["rental"]["fields"]["kind"]["required"]
    papers = body["data_model"]["entities"]["licence"]["access"]
    assert papers["create"] == papers["update"] == ["admin"], "the clerk who plans the rental does not write the licence that it needs"
    assert body["data_model"]["entities"]["operator"]["access"]["create"] == ["clerk"]


def leave(**driver):
    """The design of a local model for driver leave, with the list of drivers and the balances that it made as well."""
    day, number = {"type": "date", "required": True}, {"type": "integer", "required": True}
    readers = ["driver", "supervisor", "hr"]
    hr = {"create": ["hr"], "read": readers, "update": ["hr"], "delete": []}
    return {"format": 1, "project": {"name": "Leave"}, "roles": [{"key": r, "label": r.title()} for r in readers], "data_model": {"entities": {
        "leave_request": {"access": {"create": ["driver"], "read": readers, "update": ["supervisor"], "delete": []},
                          "fields": {"leave_type": text(required=True, values=["ANNUAL", "SICK"]), "start_date": day, "end_date": day, "reason": text(required=True), **driver}},
        "leave_balance": {"access": hr, "fields": {"driver": {"type": "reference", "to": "driver", "required": True}, "used": number}},
        "driver": {"access": hr, "fields": {"name": text(required=True), "is_active": {"type": "boolean", "required": True}}}}},
        "entities": {"leave_request": {"label": "Leave request", "plural": "Leave requests"}, "leave_balance": {"label": "Leave balance", "plural": "Leave balances"}, "driver": {"label": "Driver", "plural": "Drivers"}},
        "fields": {"leave_request": {"leave_type": {"label": "Leave type", "values": {"ANNUAL": {"label": "Annual"}, "SICK": {"label": "Sick"}}}}},
        "modules": [{"key": "leave", "label": "Leave", "entities": ["leave_request", "leave_balance", "driver"]}],
        "workflows": {"leave_request_status": {"entity": "leave_request", "initial": "pending", "states": {"pending": {}, "approved": {"final": True}, "rejected": {"final": True}}, "transitions": {
            "approve_leave": {"from": ["pending"], "to": "approved", "roles": ["supervisor"], "not_by": ["start"]}, "reject_leave": {"from": ["pending"], "to": "rejected", "roles": ["supervisor"], "comment": True}}}}}


@pytest.mark.parametrize("driver", [{}, {"driver": {"type": "reference", "to": "driver", "required": True}}])
def test_people_ask_for_days_once_and_within_the_days_of_a_year(driver):
    body, notes, left = expert_design.complete(leave(**driver), "A driver cannot have two leave requests for the same days. A driver has 30 annual leave days a year.\n- Send a reminder 3 days before the start.")
    assert blueprint.problems(body) == [] and not left
    assert list(body["data_model"]["entities"]) == ["leave_request"] and "driver" not in body["data_model"]["entities"]["leave_request"]["fields"]  # counted, and the person who is signed in
    x = body["entities"]["leave_request"]
    assert x["person_days"] == {"from": "start_date", "to": "end_date", "apart": True, "free_states": ["rejected"], "kind": "leave_type", "limits": [{"setting": "annual_days_a_year", "value": "ANNUAL"}]}
    assert body["settings"]["annual_days_a_year"]["default"] == 30 and x["scopes"] == {"driver": "own"}
    assert {r["key"]: r["roles"] for r in body["reports"] if r["measure"] == "person_days"} == {"days_leave_request": ["driver", "supervisor", "hr"], "my_days_leave_request": ["driver"]}
    assert body["modules"][0]["entities"] == ["leave_request"] and any("counts the days itself" in n for n in notes)


def test_the_application_answers_what_its_own_reports_show():
    """Found with a real Qwen model: seven stories went to the coding agent although the application had them: the days left, "calendar year", "LeaveRequest" and the export."""
    said = "A driver cannot have two leave requests for the same days. A driver has 30 annual leave days a year. As a Supervisor, I want to see the requests of drivers under my supervision. Lists as PDF."
    body, _, _ = expert_design.complete(leave(), said)
    assert body["entities"]["leave_request"]["scopes"] == {"driver": "own", "supervisor": "department"}

    def left(title, description):
        return blueprints.open_points({"id": "US-1", "title": "Balance", "acceptance_criteria": [{"id": "AC 01", "title": title, "description": description}]}, body, [])
    assert not left("Show used days", "The system displays the used days of the current calendar year and the remaining days.")
    assert not left("Record the approver", "The system saves the supervisor of the LeaveRequest entity.")
    assert not left("Export the report", "The report opens as a PDF or Excel file through the browser download.")
    assert left("Calendar", "The leave request is shown in a calendar.") and left("Remind by SMS", "The system sends an SMS with the remaining leave days.")


def test_days_without_such_words_stay_as_they_are():
    body, _, _ = expert_design.complete(leave(), "Drivers ask for leave. The supervisor approves it within 3 days.")
    assert "person_days" not in body["entities"]["leave_request"] and len(body["data_model"]["entities"]) == 3
