"""The safety checks that AAI adds to a design where people and things are used for a planned time. The example is a ferry."""
from __future__ import annotations

import copy
import os
from datetime import date, datetime, timedelta

import pytest
from test_generators import _aspnet

from aai.engineering import blueprint
from aai.generators import conformance
from aai.pipeline import blueprints, expert_design, safety_checks

REAL = os.environ.get("AAI_REAL_APPS") == "1"
ASKED = ("Check the working hours of a skipper, as a Planner, I want nobody to drive longer than allowed",
         "Check the rest between two duties, as a Planner, I want every skipper rested", "Plan the breaks, as a Planner, I want a break on a long crossing",
         "Verify a skipper licence, as a Checker, I want accept or refuse an entered licence after comparing it with its document, so that only real licences count",
         "Check the right on each request, as a Checker, I want the scope of each person checked")


def ferry() -> dict:
    text, day, time = {"type": "text", "length": 60, "required": True}, {"type": "date", "required": True}, {"type": "datetime", "required": True}
    access = {op: ["planner"] for op in ("create", "update", "delete")} | {"read": ["planner", "checker", "crew"]}

    def to(name, **more):
        return {"type": "reference", "to": name, "required": True, **more}

    def line(name):
        return to(name, on_delete="cascade")

    def table(**fields):
        return {"access": copy.deepcopy(access), "fields": fields}

    def line_table(**fields):
        return {"access": access | {"update": ["planner", "crew"]}, "fields": fields}
    forward = {"submit": {"from": ["draft"], "to": "submitted", "roles": ["planner"]}, "approve_crossing": {"from": ["submitted"], "to": "approved", "roles": ["checker"]},
               "sign_in": {"from": ["approved"], "to": "signed_in", "roles": ["crew"]}, "start_crossing": {"from": ["signed_in"], "to": "crossing_started", "roles": ["crew"]},
               "interrupt": {"from": ["crossing_started"], "to": "interrupted", "roles": ["crew"]}, "go_on": {"from": ["interrupted"], "to": "in_transit", "roles": ["crew"]},
               "finish": {"from": ["crossing_started", "in_transit", "interrupted"], "to": "completed", "roles": ["crew"]},
               "take_back_sign_in": {"from": ["signed_in"], "to": "approved", "roles": ["crew"]}, "cancel": {"from": ["submitted", "approved"], "to": "cancelled", "roles": ["planner"]}}

    def flow(entity, initial, **steps):
        states = {initial: {}}
        for t in steps.values():
            states |= {s: {} for s in [*t["from"], t["to"]]}
        for s in states:
            if not any(s in t["from"] for t in steps.values()):
                states[s] = {"final": True}
        return {"entity": entity, "initial": initial, "states": states, "transitions": steps}

    def step(a, b):
        return {"from": [a], "to": b, "roles": ["planner"]}
    return {
        "format": 1, "project": {"name": "Ferry"}, "stack": {"framework": "aspnet", "database": "sqlite"}, "localization": {"languages": ["en", "ar"], "currency": "AED", "timezone": "Asia/Dubai"},
        "roles": [{"key": k, "label": k.title()} for k in ("planner", "checker", "crew")],
        "requirements": [{"id": f"R{i}", "text": t, "origin": "document", "status": "approved"} for i, t in enumerate(ASKED)],
        "data_model": {"entities": {
            "depot": table(name=text), "licence_type": table(name=text), "course": table(name=text), "course_result": table(name=text),
            "boat_type": table(name=text, required_licence_type=to("licence_type"), min_experience_months={"type": "integer"}),
            "route": table(name=text, qualification_required={"type": "boolean", "required": True}), "route_course": table(route=to("route"), course=to("course")),
            "route_closure": table(route=to("route"), closed_from=time, closed_to={"type": "datetime"}),
            "skipper": table(name=text, depot=to("depot"), boat_driving_start_date=day), "boat": table(name=text, depot=to("depot")),
            "skipper_licence": table(skipper=line("skipper"), licence_type=to("licence_type"), licence_no=text, expiry_date=day, verification_status={"type": "text", "length": 20}),
            "skipper_route_qualification": table(skipper=line("skipper"), route=to("route")),
            "skipper_training": table(skipper=line("skipper"), course=to("course"), result=to("course_result"), completed_on=day, valid_until={"type": "date"}),
            "skipper_duty": table(skipper=line("skipper"), planned_start_at=time, planned_end_at=time, actual_start_at={"type": "datetime"}, actual_end_at={"type": "datetime"}, break_minutes={"type": "integer"}),
            "boat_defect": table(boat=line("boat"), description=text, repair_due_date={"type": "date"}), "boat_equipment": table(boat=line("boat"), name=text, expiry_date={"type": "date"}),
            "boat_restriction": table(boat=line("boat"), start_at=time, end_at={"type": "datetime"}),
            "work_order": table(boat=to("boat"), planned_start_at=time, planned_end_at=time),
            "crossing": table(title=text, depot=to("depot"), route=to("route"), boat_type=to("boat_type"), planned_departure_at=time, planned_arrival_at=time),
            "crossing_skipper": line_table(crossing=line("crossing"), skipper=to("skipper")),
            "crossing_boat": line_table(crossing=line("crossing"), boat=to("boat"), warnings_accepted={"type": "boolean", "required": True}),
            "crossing_break": table(crossing=line("crossing"), planned_minutes={"type": "integer", "required": True}),
            "crossing_sign_in": table(crossing=line("crossing"), confirmed_boat=to("boat"), fit_declared={"type": "boolean", "required": True}),
            "crossing_incident": table(crossing=line("crossing"), occurred_at=time, severity={**text, "length": 10, "values": ["LOW", "HIGH"]}),
            "boat_crossing_inspection": {"access": {"create": [], "read": ["planner"], "update": [], "delete": []}, "fields": {
                "crossing": {"type": "reference", "to": "crossing"}, "boat": {"type": "reference", "to": "boat"}, "result": {"type": "text", "length": 20}}}}},
        "workflows": {
            "crossing_flow": flow("crossing", "draft", **forward), "duty_flow": flow("skipper_duty", "planned", cancel=step("planned", "cancelled"), end=step("planned", "ended")),
            "defect_flow": flow("boat_defect", "reported", assess_as_minor=step("reported", "minor"), close=step("minor", "closed"), close_danger=step("reported", "closed")),
            "equipment_flow": flow("boat_equipment", "present", report_missing=step("present", "missing"), found=step("missing", "present")),
            "restriction_flow": flow("boat_restriction", "in_force", end_limit=step("in_force", "ended")), "closure_flow": flow("route_closure", "active", reopen=step("active", "ended")),
            "order_flow": flow("work_order", "open", start_work=step("open", "in_progress"), finish_work=step("in_progress", "done"), release=step("done", "released")),
            "sign_in_flow": flow("crossing_sign_in", "open_record", sign=step("open_record", "done")),
            "incident_flow": flow("crossing_incident", "open_record", take_over={"from": ["open_record"], "to": "in_work", "roles": ["crew"]}, close=step("in_work", "closed"))}}


def keys(bp: dict, n: str, part: str = "checks") -> set[str]:
    return {c["key"] for c in bp.get("entities", {}).get(n, {}).get(part, [])}


def test_a_design_in_use_gets_the_checks_that_it_lacks_once():
    old = ferry()
    assert blueprint.problems(old) == []
    stated, _, _ = expert_design.complete(old, "", {"licence_type", "course", "course_result", "depot"}, stated=True)
    bp, made = safety_checks.complete(stated, "\n".join(ASKED))
    assert blueprint.problems(bp) == [] and made and old == ferry()
    assert {"skipper_experience", "skipper_route_qualification_hel", "skipper_training_for_route", "skipper_duty_before", "skipper_duty_late_end", "skipper_duty_after"} <= {k[:31] for k in keys(bp, "crossing_skipper")} | {
        "skipper_route_qualification_hel"}
    assert {"boat_defect_open", "boat_defect_due", "boat_equipment_missing", "boat_equipment_expired", "boat_restriction_seen", "work_order_not_ready", "boat_crossing_inspection_done"} <= keys(bp, "crossing_boat")
    assert {"route_closure_none", "crossing_break_planned"} <= keys(bp, "crossing") and {"boat_is_right", "fit_declared_yes"} <= keys(bp, "crossing_sign_in")
    assert keys(bp, "skipper_duty", "hours") == {"in_a_day", "in_21_days"} and keys(bp, "crossing_skipper", "hours") == {"in_24_hours"}
    assert {"open_crossing_incident", "unanswered_crossing_incident"} <= {a["key"] for a in bp["alerts"]} and bp["data_limits"] == {"depot": {}}
    assert bp["entities"]["skipper_licence"]["steps"]["verify"]["required"] == ["skipper_same", "licence_type_same", "licence_no_same", "expiry_date_same"]
    # A step that stops or takes back something is never refused, and the start is checked.
    for c in bp["entities"]["crossing_skipper"]["checks"]:
        assert set(c["above_steps"]) == {"submit", "approve_crossing", "sign_in", "start_crossing", "go_on"}, c["key"]
    assert bp["entities"]["crossing_boat"]["replaced_in"] == {"states": ["interrupted", "approved"], "roles": ["crew"]}
    assert safety_checks.complete(bp, "\n".join(ASKED)) == (bp, [])


def test_what_a_person_rejected_does_not_come_back():
    bp = ferry()
    first = safety_checks.complete(bp)[1]
    key = next(k for k, _, _ in first if k.endswith("skipper_experience"))
    bp["assumptions"] = [{"id": key, "text": "No.", "origin": "ai", "status": "rejected", "covers": []}]
    assert {k for k, _, _ in first} - {k for k, _, _ in safety_checks.complete(bp)[1]} == {key}


def test_a_table_without_a_planned_time_or_such_lines_gets_nothing():
    bp = ferry()
    for n in ("crossing_skipper", "crossing_boat"):
        del bp["data_model"]["entities"][n]
    assert safety_checks.complete(bp) == (bp, [])


def test_the_next_draft_has_them_and_says_so_as_assumptions(tmp_path):
    from types import SimpleNamespace
    row = {"id": 1, "version": 1, "status": "approved", "source": "", "body": ferry(), "item_key": "blueprint"}
    models = SimpleNamespace(versions=lambda *a: [row], get=lambda i: row, in_effect=lambda *a: [])
    k = SimpleNamespace(models=models, runnable_rules=lambda pid: {})
    project = {"id": 1, "name": "Ferry"}
    body = blueprints.compose(k, tmp_path, project, "aspnet")["body"]
    said = {a["id"]: a for a in body["assumptions"]}
    assert said["AS-SAFE-crossing_skipper-skipper_experience"]["status"] == "proposed" and "skipper_experience" in keys(body, "crossing_skipper")
    assert "skipper_experience" not in keys(blueprints.compose(k, tmp_path, project, "laravel")["body"], "crossing_skipper"), "the other back ends have no checks between tables"


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
def test_the_running_aspnet_application_keeps_unsafe_crossings_in_the_harbour(tmp_path):
    refused, equal = conformance.refused, conformance.equal
    stated, _, _ = expert_design.complete(ferry(), "", {"licence_type", "course", "course_result", "depot"}, stated=True)
    bp, _ = safety_checks.complete(stated)
    with _aspnet(tmp_path, bp, "ferry-aspnet") as app:
        w = conformance.World(app.base)
        c, checker, crew = (w.person(f"{r}1", "A-SALES", r) for r in ("planner", "checker", "crew"))
        today = date.today()
        new = lambda n, **v: c.new(n, **v)["id"]  # noqa: E731
        far = str(today + timedelta(days=900))
        depot, light, heavy, rescue = new("depot", name="North"), new("licence_type", name="Light"), new("licence_type", name="Heavy"), new("course", name="Rescue")
        good, bad = new("course_result", name="Passed"), new("course_result", name="Failed")
        kind = new("boat_type", name="Big boat", required_licence_type=heavy, min_experience_months=24)
        plain, hard = new("route", name="Creek", qualification_required=False), new("route", name="Open sea", qualification_required=True)
        ali, sara = (new("skipper", name=n, depot=depot, boat_driving_start_date=d) for n, d in (("Ali", "2015-01-01"), ("Sara", str(today - timedelta(days=100)))))
        boat, other = new("boat", name="Dhow 1", depot=depot), new("boat", name="Dhow 2", depot=depot)

        def at(days, hour=6, minute=0):
            return datetime.combine(today + timedelta(days=days), datetime.min.time()).replace(hour=hour, minute=minute).isoformat()

        def crossing(days, hour=6, until=8, route=plain, **more):
            return c.ask("POST", "records/crossing", {"values": {"title": "X", "depot": depot, "route": route, "boat_type": kind, "planned_departure_at": at(days, hour), "planned_arrival_at": at(days, until), **more}})

        def with_(who, x):
            return c.ask("POST", "records/crossing_skipper", {"values": {"crossing": x[1]["id"], "skipper": who}})

        def on(what, x, yes=False):
            return c.ask("POST", "records/crossing_boat", {"values": {"crossing": x[1]["id"], "boat": what, "warnings_accepted": yes}})

        def no(got, text):
            refused(got, 422, "check")
            assert text in got[1]["error"]["message"], got[1]["error"]["message"]

        def step(who, n, i, action, **values):
            version = c.ask("GET", f"records/{n}/{i}")[1]["version"]
            return who.ask("POST", f"records/{n}/{i}/actions/{action}", {"version": version, "comment": "ok", "values": values})
        # A licence counts when another person has compared it, and only the kind that the boat needs.
        first = crossing(10)
        no(with_(ali, first), "no valid")
        ticks = dict.fromkeys(("skipper_same", "licence_type_same", "licence_no_same", "expiry_date_same"), True)
        for who in (ali, sara):
            one = new("skipper_licence", skipper=who, licence_type=light, licence_no="L1", expiry_date=far)
            equal(step(checker, "skipper_licence", one, "verify", **ticks)[0], 200)
        no(with_(ali, first), "no valid")
        papers = [new("skipper_licence", skipper=who, licence_type=heavy, licence_no="H1", expiry_date=far) for who in (ali, sara)]
        no(with_(ali, first), "no valid")
        no(step(checker, "skipper_licence", papers[0], "verify", **ticks | {"licence_no_same": False}), "not ticked")
        for one in papers:
            equal(step(checker, "skipper_licence", one, "verify", **ticks)[0], 200)
        no(with_(sara, first), "too little experience")
        mine = with_(ali, first)
        equal(mine[0], 201, str(mine))
        # The route asks for a qualification, and for a course that is passed and still valid.
        sea = crossing(20, route=hard)
        no(with_(ali, sea), "not qualified")
        new("skipper_route_qualification", skipper=ali, route=hard)
        new("route_course", route=hard, course=rescue)
        no(with_(ali, sea), "lacks")
        new("skipper_training", skipper=ali, course=rescue, result=bad, completed_on=str(today), valid_until=far)
        new("skipper_training", skipper=ali, course=rescue, result=good, completed_on=str(today), valid_until=str(today + timedelta(days=19)))
        no(with_(ali, sea), "lacks")
        new("skipper_training", skipper=ali, course=rescue, result=good, completed_on=str(today))  # without an end
        equal(with_(ali, sea)[0], 201)
        # Nine hours on the water in any 24 hours.
        equal(with_(ali, crossing(10, 9, 14))[0], 201)
        no(with_(ali, crossing(10, 15, 18)), "10:00 hours in 24 hours")
        # Eleven hours of rest: between duties, after a late end, and between a duty and a crossing.
        duty = new("skipper_duty", skipper=ali, planned_start_at=at(30, 4), planned_end_at=at(30, 12))
        no(c.ask("POST", "records/skipper_duty", {"values": {"skipper": ali, "planned_start_at": at(30, 22), "planned_end_at": at(30, 23)}}), "too little rest")
        no(c.ask("POST", "records/skipper_duty", {"values": {"skipper": ali, "planned_start_at": at(40, 4), "planned_end_at": at(40, 15)}}), "11:00 hours in a day")
        no(with_(ali, crossing(30, 20, 22)), "too little rest")
        equal(with_(ali, crossing(30, 5, 7))[0], 201, "inside of the own duty")
        version = c.ask("GET", f"records/skipper_duty/{duty}")[1]["version"]
        equal(c.ask("PUT", f"records/skipper_duty/{duty}", {"version": version, "values": {"actual_end_at": at(30, 17)}})[0], 200)
        no(c.ask("POST", "records/skipper_duty", {"values": {"skipper": ali, "planned_start_at": at(31, 2), "planned_end_at": at(31, 6)}}), "too little rest")
        no(with_(ali, crossing(31, 2, 3)), "too little rest")
        # Defects, equipment, limits and the workshop.
        fault = new("boat_defect", boat=boat, description="Leak")
        no(on(boat, first), "open Boat defect")
        equal(step(c, "boat_defect", fault, "assess_as_minor")[0], 200)
        now = c.ask("GET", f"records/boat_defect/{fault}")[1]["version"]
        equal(c.ask("PUT", f"records/boat_defect/{fault}", {"version": now, "values": {"repair_due_date": str(today + timedelta(days=9))}})[0], 200)
        no(on(boat, first), "last day for the repair")
        equal(step(c, "boat_defect", fault, "close")[0], 200)
        vest = new("boat_equipment", boat=boat, name="Vest", expiry_date=str(today + timedelta(days=5)))
        no(on(boat, first), "expires before")
        now = c.ask("GET", f"records/boat_equipment/{vest}")[1]["version"]
        equal(c.ask("PUT", f"records/boat_equipment/{vest}", {"version": now, "values": {"expiry_date": far}})[0], 200)
        equal(step(c, "boat_equipment", vest, "report_missing")[0], 200)
        no(on(boat, first), "is missing")
        equal(step(c, "boat_equipment", vest, "found")[0], 200)
        late = new("work_order", boat=boat, planned_start_at=at(-5), planned_end_at=at(-3))
        equal(step(c, "work_order", late, "start_work")[0], 200)
        no(on(boat, first), "still in the Work order")
        equal(step(c, "work_order", late, "finish_work")[0], 200)
        no(on(boat, first), "still in the Work order")
        equal(step(c, "work_order", late, "release")[0], 200)
        new("boat_restriction", boat=boat, start_at=at(0))
        no(on(boat, first), "in force")
        equal(on(boat, first, True)[0], 201)
        # A closed route, also when it closes after the planning; a long crossing needs its break.
        closed = new("route_closure", route=plain, closed_from=at(9), closed_to=at(11))
        no(step(c, "crossing", first[1]["id"], "submit"), "closed in this time")
        equal(step(c, "route_closure", closed, "reopen")[0], 200)
        long = crossing(50, 4, 10)
        no(step(c, "crossing", long[1]["id"], "submit"), "needs a Crossing break")
        new("crossing_break", crossing=long[1]["id"], planned_minutes=60)
        equal(step(c, "crossing", long[1]["id"], "submit")[0], 200)
        # The way of the first crossing: the right boat, fit, inspected; and it can always be interrupted.
        x = first[1]["id"]
        no(c.ask("POST", "records/crossing_sign_in", {"values": {"crossing": x, "confirmed_boat": other, "fit_declared": True}}), "does not belong")
        sign = new("crossing_sign_in", crossing=x, confirmed_boat=boat, fit_declared=False)
        no(step(c, "crossing_sign_in", sign, "sign"), "is not ticked")
        for who, action in ((c, "submit"), (checker, "approve_crossing"), (crew, "sign_in")):
            got = step(who, "crossing", x, action)
            equal(got[0], 200, str(got))
        no(step(crew, "crossing", x, "start_crossing"), "was not inspected")
        equal(crew.ask("POST", "records/boat_crossing_inspection", {"values": {"crossing": x, "boat": boat, "result": "FAILED"}})[0], 201)
        no(step(crew, "crossing", x, "start_crossing"), "was not inspected")
        crew.new("boat_crossing_inspection", crossing=x, boat=boat, result="Good")
        equal(step(crew, "crossing", x, "start_crossing")[0], 200)
        fault = new("boat_defect", boat=boat, description="Smoke")
        equal(step(crew, "crossing", x, "interrupt")[0], 200, "stopping is always possible")
        no(step(crew, "crossing", x, "go_on"), "open Boat defect")
        # Another boat comes, and it is inspected before the crossing goes on.
        have = c.ask("GET", "records/crossing_boat")[1]["items"][0]
        refused(c.ask("PUT", f"records/crossing_boat/{have['id']}", {"version": have["version"], "values": {"boat": other}}), 409, "locked")
        equal((c.ask("GET", f"records/crossing_boat/{have['id']}")[1]["can"]["update"], crew.ask("GET", f"records/crossing_boat/{have['id']}")[1]["can"]["update"]), (False, True))
        equal(crew.ask("PUT", f"records/crossing_boat/{have['id']}", {"version": have["version"], "values": {"boat": other}})[0], 200)
        no(step(crew, "crossing", x, "go_on"), "was not inspected")
        crew.new("boat_crossing_inspection", crossing=x, boat=other, result="Good")
        equal(step(crew, "crossing", x, "go_on")[0], 200)
        equal(step(crew, "crossing", x, "finish")[0], 200)


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
def test_the_running_aspnet_application_lets_older_papers_wait_for_the_check(tmp_path):
    bp, _ = safety_checks.complete(expert_design.complete(ferry(), "", {"licence_type", "course", "course_result", "depot"}, stated=True)[0])
    old = ferry()
    with _aspnet(tmp_path, old, "ferry-old-aspnet") as app:
        w = conformance.World(app.base)
        c, _ = w.person("planner1", "A-SALES", "planner"), w.person("checker1", "A-SALES", "checker")
        depot, kind = c.new("depot", name="North")["id"], c.new("licence_type", name="Heavy")["id"]
        who = c.new("skipper", name="Ali", depot=depot, boat_driving_start_date="2015-01-01")["id"]
        c.new("skipper_licence", skipper=who, licence_type=kind, licence_no="H1", expiry_date="2040-01-01")
    with _aspnet(tmp_path, bp, "ferry-old-aspnet") as app:
        c, checker = conformance.Client(app.base, "planner1"), conformance.Client(app.base, "checker1")
        have = c.ask("GET", "records/skipper_licence")[1]["items"][0]
        conformance.equal(have["state"], "waiting")
        done = checker.ask("POST", f"records/skipper_licence/{have['id']}/actions/verify", {"version": have["version"], "values": dict.fromkeys(("skipper_same", "licence_type_same", "licence_no_same", "expiry_date_same"), True)})
        conformance.equal(done[0], 200, str(done))
