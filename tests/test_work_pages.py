"""Pages for daily work: a record with all its lines on one page, work desks, the map, and journals that steps write.

The real application is built with AAI_REAL_APPS=1, on SQL Server with AAI_REAL_DB=sqlsrv."""
import json

import pytest

from aai import generators as g
from aai.engineering import blueprint
from aai.generators import conformance
from tests.test_generators import REAL, _aspnet


def routes() -> dict:
    """Trips with legs, stops on the legs, and a crew. Officers record each departure; decisions go into a journal."""
    roles = ["planner", "officer", "tower"]

    def table(may=("planner",), **fields):
        return {"access": {"read": roles, **{op: list(may) for op in ("create", "update", "delete")}}, "fields": fields}

    def to(entity, required=True, **more):
        return {"type": "reference", "to": entity, "required": required, **more}
    text, time, count = {"type": "text", "length": 60}, {"type": "datetime"}, {"type": "integer", "required": True, "min": 1}
    place = {"type": "decimal", "precision": 9, "scale": 6}
    busy = {"from": "planned_start", "to": "planned_end", "free_states": ["rejected"], "draft_states": ["draft"]}
    return {
        "format": 1, "project": {"name": "Routes"}, "roles": [{"key": r, "label": r.title()} for r in roles], "localization": {"languages": ["en", "ar"], "timezone": "Asia/Dubai"},
        "data_model": {"entities": {
            "station": table(name={**text, "required": True}, latitude=place, longitude=place), "vehicle": table(code={**text, "required": True}, seats={"type": "integer"}),
            "driver": table(name={**text, "required": True}, grade=text),
            "trip": table(call_sign={**text, "required": True}, grade={**text, "default": "heavy"}, vehicle=to("vehicle"), planned_start=time, planned_end=time, planned_day={"type": "date"}, legs={"type": "integer"}, minutes={"type": "integer"}, reason=text, departed=time),
            "trip_leg": table(trip=to("trip", on_delete="cascade"), sequence=count, origin=to("station"), destination=to("station"), planned_departure={**time, "required": True}, planned_arrival={**time, "required": True},
                              departed=time, arrived=time, stops={"type": "integer"}) | {"unique": [["trip", "sequence"]]},
            "leg_stop": table(leg=to("trip_leg", on_delete="cascade"), sequence=count, station=to("station"), kind={**text, "values": ["meal", "fuel"]}),
            "crew": table(trip=to("trip", on_delete="cascade"), driver=to("driver"), duty={**text, "values": ["first", "second"], "required": True}),
            "decision": table(may=(), trip=to("trip", on_delete="cascade"), step={**text, "required": True}, state={**text, "required": True}, person={**text, "required": True}, at={**time, "required": True}, note=text, call_sign=text),
            "request": table(origin=to("station"), destination=to("station"), planned_start={**time, "required": True}, planned_end={**time, "required": True}, vehicle=to("vehicle", False)),
            "departure": table(may=("tower",), leg=to("trip_leg"), at={**time, "required": True}),
            "logbook": table(trip=to("trip"), note=text), "logbook_leg": table(logbook=to("logbook", on_delete="cascade"), leg=to("trip_leg"), left_at=time)}},
        "entities": {
            "station": {"title": ["name"]}, "vehicle": {"title": ["code"]}, "driver": {"title": ["name"]},
            "request": {"title": ["planned_start"], "bookings": [{"resource": "vehicle", "from": "planned_start", "to": "planned_end", "free_states": ["kept"]}]},
            "trip": {"number": "TRP", "reach": {"driver": ["crew.driver"], "station": ["trip_leg.origin", "trip_leg.destination"]}, "title": ["call_sign"], "bookings": [{"resource": "vehicle", **busy}], "locked_states": ["submitted", "approved", "rejected", "moving"],
                     "checks": [{"key": "call_sign", "table": "trip", "match": {"call_sign": "call_sign"}, "others": True, "at_most": 0, "message": "The call sign {call_sign} is taken.", "message_ar": "رمز النداء {call_sign} مستخدم."},
                                {"key": "crewed", "table": "crew", "match": {"trip": "id"}, "where": [{"field": "duty", "op": "=", "value": "first"}], "steps": ["submit"], "only_steps": True, "message": "The trip needs a first driver."}],
                     "steps": {s: {"records": [{"entity": "decision", "link": "trip", "values": {"step": "$action", "state": "$to", "person": "$person", "at": "$now", "note": "$comment", "call_sign": "$field.call_sign"}}]} for s in ("accept", "refuse")}},
            "trip_leg": {"title": ["sequence"], "checks": [
                {"key": "order", "table": "trip_leg", "match": {"id": "id"}, "where": [{"field": "planned_arrival", "op": ">", "path": "planned_departure"}], "message": "Leg {sequence} arrives before it departs.", "message_ar": "المرحلة {sequence} تصل قبل أن تغادر."},
                {"key": "connected", "table": "trip_leg", "match": {"trip": "trip"}, "others": True, "at_most": 0, "where": [{"field": "sequence", "op": "<", "path": "sequence"}, {"field": "planned_arrival", "op": ">", "path": "planned_departure"}],
                 "message": "Leg {sequence} departs before the leg before it arrives."},
                {"key": "same_route", "table": "trip_leg", "match": {"origin": "origin", "destination": "destination", "planned_departure": "planned_departure"}, "others": True, "at_most": 0, "override": "trip.reason", "message": "The same journey exists already."}],
                "moves": [{"on": "depart", "link": "trip", "action": "set_out", "unless_states": ["moving"], "set": {"departed": "departed"}}]},
            "leg_stop": {"title": ["sequence"]}, "crew": {"title": ["duty"], "bookings": [{"resource": "driver", "period_of": "trip", **busy}]},
            "departure": {"moves": [{"link": "leg", "action": "depart", "set": {"departed": "at"}}]}, "logbook": {"title": ["note"]}, "logbook_leg": {"title": ["left_at"]}},
        "fields": {
            "trip": {"planned_start": {"rollup": {"entity": "trip_leg", "link": "trip", "field": "planned_departure", "fn": "min"}}, "planned_end": {"rollup": {"entity": "trip_leg", "link": "trip", "field": "planned_arrival", "fn": "max"}},
                     "legs": {"rollup": {"entity": "trip_leg", "link": "trip", "fn": "count"}}, "minutes": {"compute": {"op": "minutes", "fields": ["planned_start", "planned_end"]}}, "planned_day": {"compute": {"op": "day", "fields": ["planned_start"]}}, "departed": {"read_only": True}, "call_sign": {"series": {"prefix": "DXB-", "digits": 3}}},
            "trip_leg": {"stops": {"rollup": {"entity": "leg_stop", "link": "leg", "fn": "count"}}, "departed": {"read_only": True}, "arrived": {"read_only": True}},
            "crew": {"driver": {"choices": {"where": [{"field": "grade", "op": "=", "path": "trip.grade"}]}}}},
        "screens": {n: {"hidden": True} for n in ("request", "trip_leg", "leg_stop", "crew", "decision", "departure")},
        "workflows": {
            "trip_flow": {"entity": "trip", "initial": "draft", "states": {"draft": {}, "submitted": {}, "approved": {}, "rejected": {"final": True}, "moving": {"final": True}}, "transitions": {
                "submit": {"from": ["draft"], "to": "submitted", "roles": ["planner"]}, "accept": {"from": ["submitted"], "to": "approved", "roles": ["officer"]},
                "refuse": {"from": ["submitted"], "to": "rejected", "roles": ["officer"], "comment": True}, "set_out": {"from": ["approved"], "to": "moving", "roles": ["tower"]}}},
            "request_flow": {"entity": "request", "initial": "kept", "states": {"kept": {"final": True}}, "transitions": {}},
            "leg_flow": {"entity": "trip_leg", "initial": "planned", "states": {"planned": {}, "departed": {"final": True}}, "transitions": {"depart": {"from": ["planned"], "to": "departed", "roles": ["tower"]}}}},
        "compose": {"logbook": {"title": "Logbook", "parts": [{"key": "facts", "title": "Trip", "fields": ["trip", "note"]}, {"key": "legs", "title": "Legs", "lines": {
            "entity": "logbook_leg", "fields": ["leg", "left_at"], "each": {"of": "trip", "entity": "trip_leg", "values": {"leg": "id", "left_at": "departed"}}}}]}, "trip": {"title": "Create trip", "title_ar": "إنشاء رحلة", "step": "submit", "parts": [
            {"key": "facts", "title": "Trip", "fields": ["call_sign", "grade", "reason"]},
            {"key": "legs", "title": "Legs", "lines": {"entity": "trip_leg", "order": "sequence", "minimum": 1, "follow": {"origin": "destination"}, "fields": ["origin", "destination", "planned_departure", "planned_arrival"],
                                                       "lines": [{"entity": "leg_stop", "order": "sequence", "fields": ["station", "kind"]}]}},
            {"key": "vehicle", "title": "Vehicle", "fields": ["vehicle"], "facts": {"vehicle": ["seats"]}},
            {"key": "crew", "title": "Drivers", "lines": {"entity": "crew", "fields": ["driver", "duty"]}}]}},
        "desks": [
            {"key": "approvals", "label": "Approvals", "roles": ["officer"], "entity": "trip", "where": [{"field": "sys_state", "op": "=", "value": "submitted"}], "columns": ["call_sign", "vehicle"], "actions": ["accept", "refuse"],
             "show": [{"entity": "trip_leg", "columns": ["origin", "destination"]}], "map": True},
            {"key": "departures", "label": "Departures", "roles": ["tower"], "entity": "trip_leg", "where": [{"field": "sys_state", "op": "=", "value": "planned"}, {"field": "trip.sys_state", "op": "in", "value": ["approved", "moving"]}],
             "columns": ["trip", "origin"], "record": {"entity": "departure", "link": "leg", "label": "Record departure"}, "compare": True}],
        "library": True, "report_filters": ["driver", "station", "vehicle", "trip.sys_state", "trip.call_sign"],
        "dashboards": [{"key": "driver_file", "label": "Driver portfolio", "about": "driver", "facts": ["name", "grade"], "show": [{"entity": "crew", "link": "driver", "columns": ["trip", "duty"]}]}],
        "reports": [{"key": "driver_trips", "label": "Trips", "entity": "trip", "measure": "count", "chart": "figure", "dashboard": True, "on": "driver_file", "period": "planned_start"}],
        "assistant": {"name": "Falcon", "name_ar": "فالكون", "avatar": "falcon", "voice": True, "roles": ["planner", "officer"], "see": ["officer"], "examples": [{"text": "Trip from Dubai to Hatta tomorrow at 9 AM until 11 AM, return at 4 PM"}],
                      "prepare": {"entity": "request", "ready": "submit", "fields": [{"field": "origin", "after": ["from", "من"]}, {"field": "destination", "after": ["to", "إلى", "الى"]}, {"field": "planned_start"}, {"field": "planned_end"}, {"field": "vehicle", "offer": True}],
                                  "as": {"entity": "trip", "values": {"vehicle": "vehicle"}, "legs": {"entity": "trip_leg", "from": "origin", "to": "destination", "start": "planned_departure", "end": "planned_arrival", "origin": "origin", "destination": "destination"},
                                         "back": ["return", "back", "العودة"], "onward": ["then to", "ثم إلى", "ثم الى"]},
                                  "lines": [{"entity": "crew", "field": "driver", "offer": True, "set": {"duty": "first"}}]}},
        "map": {"entity": "trip", "active": ["approved", "moving"], "station": "station", "latitude": "latitude", "longitude": "longitude",
                "legs": {"entity": "trip_leg", "from": "origin", "to": "destination", "order": "sequence", "departed": "departed", "arrived": "arrived", "planned": "planned_departure"},
                "stops": {"entity": "leg_stop", "station": "station", "order": "sequence", "kind": "kind"}},
        "compare": [{"entity": "trip", "lines": "trip_leg", "order": "sequence", "title": ["origin", "destination"], "columns": [
            {"key": "planned", "label": "Planned", "from": "planned_departure", "to": "planned_arrival"}, {"key": "tower", "label": "Station", "from": "departed", "to": "arrived"}]}]}


def test_pages_for_daily_work_name_known_things():
    assert not blueprint.problems(routes())
    bp = routes()
    bp["compose"]["trip"]["step"] = "fly"
    bp["compose"]["trip"]["parts"][1]["lines"]["fields"].remove("planned_arrival")
    bp["desks"][0] |= {"actions": ["land"], "roles": ["pilot"], "columns": ["colour"]}
    bp["map"]["latitude"] = "name"
    bp["compose"]["logbook"]["parts"][1]["lines"]["each"]["values"]["left_at"] = "gone"
    bp["fields"]["trip"]["planned_day"]["compute"]["fields"] = ["vehicle"]
    bp["compare"][0]["columns"][0]["from"] = "sequence"
    bp["dashboards"][0]["show"][0]["link"] = "trip"
    bp["entities"]["trip"]["steps"]["accept"]["records"][0]["values"] = {"step": "$now", "person": "$who"}
    bp["entities"]["trip_leg"]["checks"][2]["override"] = "trip.legs"
    bp["fields"]["trip"]["planned_start"]["rollup"]["field"] = "sequence"
    said = " ".join(blueprint.problems(bp))
    for part in ("'fly' is not a transition", "required field planned_arrival of trip_leg is missing", "'land' is not a transition", "'pilot' is not one of the roles", "'colour' is not a field", "station.name must be a decimal",
                 "sequence is not a time", "'$who' is not known", "'$now' and step do not fit", "required field state of decision", "text with the reason", "first or last date", "gone not one of trip_leg", "day makes a date", "crew.trip must be a reference to driver"):
        assert part in said, f"{part}: {said}"


def test_only_the_newest_back_end_takes_pages_for_daily_work():
    made = g.generate(routes(), "aspnet")["definition"]
    assert made["compose"]["trip"]["parts"][1]["lines"]["link"] == "trip" and made["map"]["stops"]["link"] == "leg" and made["desks"][0]["show"][0]["link"] == "trip"
    assert made["compose"]["logbook"]["parts"][1]["lines"]["each"]["link"] == "trip"
    with pytest.raises(g.GeneratorError, match="does not know assistant, compare, compose, dashboards, desks"):
        bp = routes()
        for x in bp["entities"].values():
            x.pop("bookings", None)
        g.generate(bp, "spring")


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
def test_the_running_application_saves_a_trip_with_its_legs_on_one_page(tmp_path):
    with _aspnet(tmp_path, routes(), "routes-aspnet") as app:
        w = conformance.World(app.base)
        c, officer, tower = (w.person(f"{r}1", "A-SALES", r) for r in ("planner", "officer", "tower"))
        dubai, abudhabi, alain = (c.new("station", name=n, latitude=a, longitude=o)["id"] for n, a, o in (("Dubai", "25.26", "55.30"), ("Abu Dhabi", "24.45", "54.38"), ("Al Ain", "24.21", "55.74")))
        bus, van = (c.new("vehicle", code=n, seats=s)["id"] for n, s in (("BUS-1", 50), ("VAN-1", 12)))
        ali, omar = (c.new("driver", name=n, grade="heavy")["id"] for n in ("Ali", "Omar"))
        light = c.new("driver", name="Sara", grade="light")["id"]

        def leg(a, b, start, end, *stops, **more):
            return {"values": {"origin": a, "destination": b, "planned_departure": f"2027-03-01T{start}:00", "planned_arrival": f"2027-03-01T{end}:00"},
                    "lines": {"leg_stop": [{"values": {"station": s, "kind": "meal"}} for s in stops]}, **more}

        def trip(sign, *legs, vehicle=bus, driver=ali, duty="first", **values):
            return {"values": {"call_sign": sign, "grade": "heavy", "vehicle": vehicle, **values}, "lines": {"trip_leg": list(legs), "crew": [{"values": {"driver": driver, "duty": duty}}] if driver else []}}

        def send(body, who=c, **more):
            return who.ask("POST", "compose/trip", {**body, **more})

        def places(answer):
            assert answer[0] == 200, answer
            return {(p["place"], p["code"]) for p in answer[1]["problems"]}
        # Free vehicles and fitting drivers for a trip that is not saved yet.
        unsaved = {"trip": {"grade": "heavy", "planned_start": "2027-03-01T08:00:00", "planned_end": "2027-03-01T12:00:00"}}
        offered = c.ask("GET", "options/crew/driver", params={"parents": json.dumps(unsaved)})[1]
        assert {x["id"] for x in offered} == {ali, omar}
        # A trial says everything at once, with its place, and keeps nothing.
        wrong = trip("FAL-1", leg(dubai, abudhabi, "10:00", "08:00"), leg(abudhabi, alain, "07:00", "09:00"), driver=None)
        got = send(wrong, step="submit", **{"try": True})
        assert {("trip_leg.0", "check"), ("trip_leg.1", "check"), ("", "check")} == places(got), got
        assert [p["message"] for p in got[1]["problems"] if p["place"] == ""] == ["The trip needs a first driver."], got  # what the step needs is told together with the faults of the legs
        assert got[1]["problems"][0]["message_ar"].startswith("المرحلة") and c.ask("GET", "records/trip")[1]["total"] == 0
        good = trip("FAL-1", leg(dubai, abudhabi, "08:00", "10:00", alain), leg(abudhabi, dubai, "11:00", "13:00"))
        got = send({**good, "lines": {**good["lines"], "crew": []}}, step="submit", **{"try": True})
        assert places(got) == {("", "check")} and "first driver" in got[1]["problems"][0]["message"], got
        got = send(good, **{"try": True})
        assert not got[1]["problems"] and got[1]["record"]["values"]["minutes"] == 300 and got[1]["lines"]["trip_leg"][0]["lines"]["leg_stop"][0]["labels"]["station"] == "Al Ain"
        assert send({**good, "values": {"grade": "heavy"}}, **{"try": True})[1]["problems"][0]["fields"] == {"vehicle": "required"}
        # Save a draft, then change the order of its legs, remove a stop and submit it.
        status, made = send(good)
        assert status == 201 and made["state"] == "draft" and made["values"]["legs"] == 2 and made["values"]["planned_start"] == "2027-03-01T08:00:00", made
        whole = c.ask("GET", f"compose/trip/{made['id']}")[1]
        first, second = ({"id": x["id"], "version": x["version"]} for x in whole["lines"]["trip_leg"])
        body = {"id": made["id"], "version": made["version"], "values": {}, "lines": {"trip_leg": [leg(abudhabi, dubai, "06:00", "07:30", **second), leg(dubai, abudhabi, "08:00", "10:00", **first)]}}
        status, now = send(body, step="submit")
        assert status == 200 and now["state"] == "submitted" and now["values"]["planned_start"] == "2027-03-01T06:00:00" and now["values"]["minutes"] == 240 and now["values"]["planned_day"] == "2027-03-01", now
        whole = c.ask("GET", f"compose/trip/{made['id']}")[1]
        assert [(x["id"], x["values"]["sequence"], x["lines"]["leg_stop"]) for x in whole["lines"]["trip_leg"]] == [(second["id"], 1, []), (first["id"], 2, [])] and len(whole["lines"]["crew"]) == 1
        # The same call sign, the same journey, the vehicle and the driver: each says which trip it is.
        got = send(trip("FAL-1", leg(dubai, abudhabi, "08:00", "10:00")), **{"try": True})
        assert places(got) == {("", "check"), ("trip_leg.0", "check"), ("", "booked"), ("crew.0", "booked")}, got
        assert all(p["records"] == [{"entity": "trip", "id": made["id"], "title": f"{made['number']} FAL-1"}] for p in got[1]["problems"]), got
        conformance.refused(send(trip("FAL-1", leg(dubai, abudhabi, "08:00", "10:00"))), 422, "compose")
        assert c.ask("GET", "records/trip")[1]["total"] == 1
        # A reason sets aside only the check that permits it, and the history keeps it.
        status, other = send(trip("FAL-2", leg(dubai, abudhabi, "08:00", "10:00"), vehicle=van, driver=omar, reason="Second bus for a large group"))
        assert status == 201, other
        other_leg = c.ask("GET", f"compose/trip/{other['id']}")[1]["lines"]["trip_leg"][0]["id"]
        assert "overridden" in {a["action"] for a in c.ask("GET", f"records/trip_leg/{other_leg}/audit")[1]}
        # Editing one leg by itself moves the trip, and the booking of its vehicle is asked again.
        late = send(trip("FAL-3", leg(dubai, alain, "14:00", "15:00"), driver=omar), step="submit")[1]
        assert late["state"] == "submitted"
        # Decisions are a record of their own.
        conformance.refused(send({"id": made["id"], "version": now["version"], "values": {"call_sign": "X"}}), 409, "locked")
        conformance.refused(c.act("trip", made["id"], "accept"), 403, "not_permitted")
        desk = officer.ask("GET", "records/trip", params={"desk": "approvals"})[1]
        assert {x["id"] for x in desk["items"]} == {made["id"], late["id"]} and c.ask("GET", "records/trip", params={"desk": "approvals"})[0] == 404
        assert officer.act("trip", made["id"], "accept")[0] == 200 and officer.act("trip", late["id"], "refuse", comment="No demand")[0] == 200
        journal = {x["values"]["step"]: x["values"] for x in officer.ask("GET", "records/decision")[1]["items"]}
        assert journal["refuse"]["note"] == "No demand" and journal["accept"]["person"] == "officer1" and journal["accept"]["state"] == "approved" and journal["accept"]["call_sign"] == "FAL-1"
        conformance.refused(officer.ask("POST", "records/decision", {"values": {}}), 403, "forbidden")
        # The departure of a leg moves the leg and the trip, and the map knows the last recorded place.
        rows = tower.ask("GET", "records/trip_leg", params={"desk": "departures"})[1]["items"]
        assert {x["id"] for x in rows} == {first["id"], second["id"]}
        tower.new("departure", leg=second["id"], at="2027-03-01T06:05:00")
        assert tower.get("trip", made["id"])["state"] == "moving" and tower.get("trip_leg", second["id"])["values"]["planned_departure"] == "2027-03-01T06:00:00"
        seen = tower.ask("GET", "map")[1]
        assert [t["position"] for t in seen["trips"]] == [{"station": abudhabi, "leg": second["id"], "at": "2027-03-01T06:05:00", "moving": True}] and {s["title"] for s in seen["stations"]} == {"Dubai", "Abu Dhabi"}
        way = tower.ask("GET", "map/route", params={"from": dubai, "to": abudhabi})[1]
        assert way["source"] == "none" and 120 < way["straight"] < 135
        meta = tower.ask("GET", "meta")[1]
        assert [d["key"] for d in meta["desks"]] == ["departures"] and meta["desks"][0]["record"]["entity"] == "departure" and "trip" in meta["compose"] and meta["library"] is False


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
def test_a_library_inside_the_project_is_built_and_too_many_requests_are_refused(tmp_path, monkeypatch):
    """The manuals and videos are in the folder of the project, as after an import on another computer."""
    shelf = tmp_path / "backend/Application/help"
    shelf.mkdir(parents=True)
    (shelf / "book.pdf").write_bytes(b"%PDF-1.4 book")
    (shelf / "library.json").write_text(json.dumps({"manuals": {"en": {"file": "book.pdf", "pages": {}}}, "videos": []}), encoding="utf-8")
    monkeypatch.setenv("REQUESTS_PER_MINUTE", "60")
    monkeypatch.setenv("REFUSALS_PER_MINUTE", "8")
    with _aspnet(tmp_path, routes() | {"library": True}, "library-aspnet") as app:
        assert list(tmp_path.glob("backend/out/help/library.json")) and list(tmp_path.glob("backend/out/help/book.pdf"))
        w = conformance.World(app.base)
        c = w.person("planner1", "A-SALES", "planner")
        seen = [c.ask("GET", "meta")[0] for _ in range(70)]
        assert seen[0] == 200 and seen[-1] == 429 and set(seen) == {200, 429}
        guesses = [conformance.httpx.post(app.base + "/api/login", json={"username": "nobody", "password": str(n)}, trust_env=False) for n in range(12)]
        assert guesses[0].status_code == 401 and guesses[-1].status_code == 429 and guesses[-1].headers["retry-after"] == "60"


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
def test_the_assistant_prepares_a_trip_with_several_legs_and_submits_it_only_when_told(tmp_path):
    with _aspnet(tmp_path, routes(), "falcon-aspnet") as app:
        w = conformance.World(app.base)
        c, officer, tower = (w.person(f"{r}1", "A-SALES", r) for r in ("planner", "officer", "tower"))
        dubai, hatta, alain = (c.new("station", name=n, latitude=a, longitude=o)["id"] for n, a, o in (("Dubai", "25.26", "55.30"), ("Hatta", "24.80", "56.12"), ("Al Ain", "24.21", "55.74")))
        bus = c.new("vehicle", code="BUS-1", seats=50)["id"]
        ali, omar = (c.new("driver", name=n, grade="heavy")["id"] for n in ("Ali", "Omar"))

        def say(text, draft=None, who=c, **more):
            status, got = who.ask("POST", "assistant/messages", {"text": text, "draft": draft, **more})
            assert status == 200, got
            return got

        def legs(answer):
            return [(x["item"]["labels"]["origin"], x["item"]["labels"]["destination"], x["item"]["values"]["planned_departure"][11:16], x["item"]["values"]["planned_arrival"][11:16]) for x in answer["summary"] if x["entity"] == "trip_leg"]
        got = say("Create a trip from Dubai to Hatta on 2027-03-01 at 9 AM until 11 AM and return at 4 PM")
        assert got["result"] == "PROPOSED" and legs(got) == [("Dubai", "Hatta", "05:00", "07:00"), ("Hatta", "Dubai", "12:00", "14:00")], got
        assert got["step"] == "submit" and got["summary"][0]["item"]["labels"]["vehicle"] == "BUS-1" and got["summary"][-1]["item"]["labels"]["driver"] == "Ali"
        assert got["page"]["lines"]["trip_leg"][1]["labels"] == {"origin": "Hatta", "destination": "Dubai"}
        assert c.ask("GET", "records/trip")[1]["total"] == 0, "nothing is saved before the person says so"
        # Change one leg, then confirm and submit.
        got = say("return at 5 PM", got["draft"])
        assert legs(got)[1] == ("Hatta", "Dubai", "13:00", "15:00"), got
        status, done = c.ask("POST", "assistant/confirm", {"proposal": got["proposal"], "send": True})
        assert status == 201 and done["sent"] is True
        trip = c.get("trip", done["id"])
        assert trip["state"] == "submitted" and trip["values"]["call_sign"] == "DXB-001" and trip["values"]["legs"] == 2, trip
        assert c.ask("POST", "assistant/confirm", {"proposal": got["proposal"]})[1]["id"] == done["id"], "the same answer twice makes one trip"
        # Onward legs are asked for what is missing. The vehicle is taken on that day, and the other trip is named.
        got = say("trip from Dubai to Hatta on 2027-03-01 at 10 AM until 11 AM then to Al Ain at 1 PM")
        assert got["result"] == "ASKED" and "Trip leg 2" in got["say"], got
        got = say("3 PM", got["draft"])
        assert got["result"] == "ANSWERED" and not got["proposal"] and "1 Mar" not in got["say"], got
        got = say("trip from Dubai to Hatta on 2027-03-02 at 10 AM until 11 AM then to Al Ain at 1 PM arriving 3 PM")
        assert legs(got) == [("Dubai", "Hatta", "06:00", "07:00"), ("Hatta", "Al Ain", "09:00", "11:00")], got
        # Arabic.
        got = say("رحلة من Dubai إلى Hatta يوم 2027-03-04 الساعة 9 صباحا حتى 11 صباحا ثم إلى Al Ain الساعة 1 ظهرا وصول 3 عصرا", who=c)
        assert legs(got) == [("Dubai", "Hatta", "05:00", "07:00"), ("Hatta", "Al Ain", "09:00", "11:00")], got
        # It answers about the record on the page, a call sign and the problems that the page shows, and decides nothing.
        here = {"page": "desk:approvals", "entity": "trip", "id": done["id"]}
        assert "Submitted" in say("what is the status of this trip?", here=here)["say"] and "Officer" in say("status of DXB-001")["say"]
        got = say("why can I not submit?", here={"page": "compose:trip", "problems": [{"message": "Leg 2 departs too early.", "message_ar": ""}]})
        assert got["reasons"][0]["error"]["error"]["message"] == "Leg 2 departs too early."
        assert say("approve DXB-001", who=officer)["result"] == "REFUSED" and officer.get("trip", done["id"])["state"] == "submitted"
        conformance.refused(tower.ask("POST", "assistant/messages", {"text": "status of DXB-001"}), 403, "forbidden")
        assert {x["result"] for x in officer.ask("GET", "assistant/actions")[1]["items"]} >= {"SUBMITTED", "PROPOSED", "REFUSED"}
        # The portfolio of a driver counts trips over the crew, and words filter by the trip itself.
        def figure(**scope):
            status, got = officer.ask("GET", "reports/driver_trips", params={"scope": json.dumps({k.replace("__", "."): str(v) for k, v in scope.items()})})
            assert status == 200, got
            return int(got["rows"][0]["value"])
        assert [figure(driver=ali), figure(driver=omar), figure(station=alain), figure(station=hatta), figure(trip__sys_state="submitted"), figure(trip__call_sign="xb-00"), figure(trip__call_sign="nothing"), figure(**{"from": "2027-03-02"})] == [1, 0, 0, 1, 1, 1, 0, 0]
        conformance.refused(officer.ask("GET", "reports/driver_trips", params={"scope": json.dumps({"trip.reason": "x"})}), 400, "filter")
