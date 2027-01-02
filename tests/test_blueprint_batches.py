"""The detailed design in pieces: one small question at a time, each answer checked and saved."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace as NS

import pytest
from test_autopilot import start  # noqa: F401
from test_generated_delivery import Agents
from test_pipeline import drive, env, server, stage  # noqa: F401
from test_requirements_batches import Writer

from aai.engineering import blueprint
from aai.harness import blueprint_batches as bb
from aai.llm.types import ChatResponse, LLMError

REQUEST = """# Library

## Epics
- Books
- Members
- Loans
- Fines

## Books
- Maintain books: title, code, number of copies

## Members
- Register members: name, membership expiry date

## Loans
- Create a loan of a book for a member with a start and an end; status: Requested, Approved, Rejected, Returned
- The librarian approves or rejects a loan, never the one who made it
- A book cannot be lent twice in the same period

## Fines
- Record a fine for a loan

Roles: Librarian, Library Clerk
"""
TABLES = {
    "Books": [{"name": "Books", "label": "Book", "label_ar": "كتاب", "plural": "Books", "plural_ar": "كتب", "kind": "record", "stores": "the books"}, {"name": "user", "label": "User"}],
    "Members": [{"name": "member", "label": "Member", "plural": "Members", "kind": "record", "stores": "who may borrow"}],
    "Loans": [{"name": "loan", "label": "Loan", "plural": "Loans", "kind": "record", "stores": "who has which book"}],
    "Fines": [{"name": "loan_fine", "label": "Fine", "plural": "Fines", "kind": "line", "line_of": "loans", "stores": "what a member pays"}],
}
FIELDS = {
    "book": [{"name": "title", "label": "Title", "type": "string", "required": True}, {"name": "code", "label": "Code", "type": "text", "length": 20, "required": True, "unique": True}, {"name": "copies", "label": "Copies", "type": "int", "min": 0}],
    "member": [{"name": "name", "label": "Name", "type": "text", "required": True}, {"name": "expiry_date", "label": "Membership expiry", "type": "date"}],
    "loan": [{"name": "id", "type": "integer"}, {"name": "status", "type": "choice"}, {"name": "book_id", "label": "Book", "type": "integer", "required": True}, {"name": "member", "label": "Member", "type": "reference", "to": "members", "required": True},
             {"name": "start_at", "label": "Start", "type": "datetime", "required": True}, {"name": "end_at", "label": "End", "type": "datetime", "required": True}],
    "loan_fine": [{"name": "amount", "label": "Amount", "type": "money", "required": True, "min": 0}, {"name": "reason", "label": "Reason", "type": "choice", "values": ["Late", "Lost"]}],
}
STEPS = [{"state": "Requested", "steps": [
    {"name": "approve", "label": "Approve", "label_ar": "موافقة", "to": "Approved", "roles": ["librarian"], "not_same_person_as": ["create"]},
    {"name": "reject", "label": "Reject", "to": "Rejected", "roles": ["librarian"], "reason": True}]},
    {"state": "Approved", "steps": [{"name": "bring_back", "label": "Return", "to": "Returned", "roles": ["library_clerk"]}]}, {"state": "Returned", "steps": []},
    {"state": "Rejected", "steps": []}]


def answer(prompt: str) -> dict:
    last = "correct" if "could not be used" in prompt else ""
    if prompt.startswith(bb.TABLES):
        return {"tables": [*TABLES[re.search(r"EPIC: (\w+)", prompt)[1]]]}  # a copy: a test may add to it
    if prompt.startswith(bb.MERGE):
        return {"same": []}
    if prompt.startswith(bb.NAMES):
        return {"names": [{"name": n, "name_ar": f"اسم {i}"} for i, n in enumerate(re.findall(r"^\s*(?!<)(\S.*)$", prompt.split("NAMES\n")[1], re.M), 1)]}
    if prompt.startswith(bb.ROLES):
        return {"roles": [{"key": "librarian", "label": "Librarian"}] + ([{"key": "library_clerk", "label": "Library Clerk"}] if last else [])}
    if prompt.startswith(bb.STATES):
        return {"workflows": [{"table": "loans", "states": ["Requested", "Approved", "Rejected", "Returned"]}]}
    if prompt.startswith(bb.STEPS):
        return {"states": [x for x in STEPS if x["state"].lower() in re.search(r"Now answer .*", prompt)[0]]}
    if prompt.startswith(bb.FIELDS):
        return {"fields": FIELDS[re.search(r"\nTABLE\n(\w+)", prompt)[1]]}
    if prompt.startswith(bb.ACCESS):
        return {"access": {n: {"create": ["library_clerk"], "change": ["library_clerk"], "read": ["all"]} for n in FIELDS}}
    return {"checks": [{"field": "copies", "op": ">", "value": 500, "message": "At most 500 copies."}] if "\nTABLE\nbook" in prompt else []}


class Models:
    def __init__(self) -> None:
        self.saved: list[dict] = []

    def save(self, pid, kind, key, name, body, *, by, source=""):
        self.saved.append(body)
        return len(self.saved)


class Gateway:
    def __init__(self, reply=answer) -> None:
        self.reply, self.asked = reply, []

    def model_for(self, purpose):
        return {"context_window": 8192}

    def chat(self, purpose, req, required=None):
        self.asked.append(req.messages[1].content)
        return ChatResponse(json.dumps(self.reply(self.asked[-1])), model_id="small")


class Hooks:
    def __init__(self) -> None:
        self.state, self.events, self.stop = None, [], None

    def emit(self, kind, facts):
        self.events.append(kind)

    def control(self):
        return self.stop

    def checkpoint(self, step, state):
        self.state = json.loads(json.dumps(state))


def go(tmp_path, gateway, hooks, resume=None):
    models = Models()
    ctx = NS(policy=NS(workspace=tmp_path), services={"knowledge": NS(models=models), "project": {"name": "Library"}}, project_id=1, task_id=7)
    agent = NS(id="data_matrix", model_purpose="coding", required_capabilities=[])
    return bb.run(NS(gateway=gateway), agent, {"instructions": f"{bb.MARK}.\n\nUSER REQUEST:\n{REQUEST}"}, ctx, hooks, resume), models


def test_a_whole_design_from_small_answers(tmp_path):
    gateway = Gateway()
    result, models = go(tmp_path, gateway, Hooks())
    assert result.status == "succeeded", result.error
    bp = models.saved[0]
    assert blueprint.problems(bp) == []
    tables = bp["data_model"]["entities"]
    assert set(tables) == {"book", "member", "loan", "loan_fine"}  # accounts are there already
    loan = tables["loan"]["fields"]
    assert loan["book"]["to"] == "book" and "id" not in loan and "status" not in loan
    assert tables["loan_fine"]["fields"]["loan"] == {"type": "reference", "to": "loan", "required": True, "on_delete": "cascade"}
    assert tables["loan_fine"]["fields"]["reason"]["values"] == ["LATE", "LOST"]
    flow = bp["workflows"]["loan_status"]
    assert flow["transitions"]["approve_loan"]["not_by"] == ["start"] and flow["transitions"]["reject_loan"]["comment"] is True
    assert flow["states"]["returned"].get("final") and flow["initial"] == "requested"
    assert {r["label"] for r in bp["roles"]} == {"Librarian", "Library Clerk"}
    assert any("At most 500" in json.dumps(r) for r in bp["business_rules"].values())
    assert bp["entities"]["loan"]["bookings"], "the fixed rules find that a book cannot be lent twice"


def test_a_stopped_design_goes_on_where_it_was(tmp_path):
    calls = {"n": 0}

    def breaks(prompt):
        calls["n"] += 1
        if calls["n"] == 9:
            raise LLMError("Cannot reach http://127.0.0.1:11434/api/chat: connection refused")
        return answer(prompt)
    hooks = Hooks()
    first, models = go(tmp_path, Gateway(breaks), hooks)
    assert first.status == "paused" and first.error.startswith("model_unavailable") and not models.saved
    second = Gateway()
    result, models = go(tmp_path, second, Hooks(), hooks.state)
    assert result.status == "succeeded" and models.saved
    assert not any(p.startswith(bb.TABLES) for p in second.asked), "the tables were saved"


def test_a_table_without_fields_keeps_the_rest(tmp_path):
    hooks = Hooks()
    result, models = go(tmp_path, Gateway(lambda p: {"fields": []} if "\nTABLE\nmember" in p else answer(p)), hooks)
    assert result.status == "failed" and "member" in result.error and not models.saved
    assert set(hooks.state["blueprint_work"]["fields"]) == {"book", "loan", "loan_fine"}
    again = Gateway()
    result, models = go(tmp_path, again, Hooks(), hooks.state)
    assert result.status == "succeeded" and sum(p.startswith(bb.FIELDS) for p in again.asked) == 1


def test_one_table_that_never_works_is_named_and_the_rest_is_kept(tmp_path):
    more = {**FIELDS, "shelf": []}

    def reply(prompt):
        got = answer(prompt) if "\nTABLE\nshelf" not in prompt else {"fields": more["shelf"]}
        if prompt.startswith(bb.TABLES) and "EPIC: Books" in prompt:
            got["tables"].append({"name": "shelf", "label": "Shelf", "kind": "record", "stores": "where books stand"})
        return got
    hooks = Hooks()
    first, _ = go(tmp_path, Gateway(reply), hooks)
    assert first.status == "failed"
    result, models = go(tmp_path, Gateway(reply), Hooks(), hooks.state)
    assert result.status == "succeeded" and "shelf" not in models.saved[0]["data_model"]["entities"]
    assert any(a["impact"] == "high" and "Shelf" in a["text"] for a in models.saved[0]["assumptions"])


def test_pause_is_respected(tmp_path):
    hooks = Hooks()
    hooks.stop = "pause"
    result, _ = go(tmp_path, Gateway(), hooks)
    assert result.status == "paused"


@pytest.mark.parametrize("given,name", [("VehicleGroups", "vehicle_groups"), ("tbl_order", "order_value"), ("2nd stop", "n_2nd_stop")])
def test_names(given, name):
    assert bb._name(given) == name


def test_a_reference_to_an_unknown_table_is_asked_again():
    tables = {"loan": {"label": "Loan", "plural": "Loans", "kind": "record", "line_of": ""}}
    with pytest.raises(ValueError, match="book"):
        bb.parse_fields('{"fields": [{"name": "book_id", "type": "reference", "to": "book"}]}', "loan", tables, False)

    asked: set[str] = set()
    reply = '{"fields": [{"name": "book_id", "type": "reference", "to": "books"}, {"name": "note", "type": "text"}]}'
    with pytest.raises(ValueError, match="book"):
        bb.parse_fields(reply, "loan", tables | {"loan": {**tables["loan"], "epic": "Loans"}}, False, asked)
    known = {"loan": {**tables["loan"], "epic": "Loans"}}
    assert bb.parse_fields(reply, "loan", known, False, asked)["book"]["spec"]["to"] == "book"  # it stays with it: a list of its own
    assert known["book"]["kind"] == "list"


def test_small_requests_stay_one_task(tmp_path):
    assert not bb.fits(tmp_path, "A small application to lend books.")
    assert bb.fits(tmp_path, REQUEST)


def test_a_large_idea_becomes_an_application_with_a_design_in_pieces(factory, fake_server, env, monkeypatch):  # noqa: F811
    """From the idea to generated code in the Fully automated mode: one design task instead of three free ones."""
    users, _, pid = env
    P = factory.pipelines
    P._tools = lambda p, commands: {"missing": [], "tools": [], "auto_install": []}
    writer, plain = Writer(), Agents([])

    def reply(body):
        text = next((m["content"] for m in body["messages"] if m["role"] == "user"), "")
        if "senior software architect" in str(body["messages"][0]["content"]):
            asked.append(text)
            return json.dumps(answer(text))
        return writer(body) if "senior business analyst" in str(body["messages"][0]["content"]) else plain(body)
    asked: list[str] = []
    fake_server.replies = reply
    factory.approvals.autopilot.set(pid, "autopilot", user=users["product_owner"])
    p = P.start(project_id=pid, request=REQUEST + "\nTechnology: C#, React with TypeScript, Microsoft SQL Server\n", created_by="admin")
    monkeypatch.setattr("aai.harness.loop.AgentRunner._verify", lambda self, ctx, commands: [{"argv": c, "ok": True, "exit_code": 0, "output": "ok"} for c in commands])
    drive(factory)
    tech = P.get(p)["context"]["technology"]
    assert tech["generator"] == "aspnet", "React and TypeScript are the screens, C# is the back end"
    model = stage(factory, p, "engineering_model")
    assert model["status"] == "succeeded" and "blueprint version" in model["message"], model["message"]
    assert asked and "Propose the data model" not in plain.seen
    body = factory.models.in_effect(pid, "blueprint")[0]["body"]
    assert set(body["data_model"]["entities"]) == {"book", "member", "loan", "loan_fine"} and body["entities"]["loan"]["bookings"]
    assert body["project"]["name_ar"].startswith("اسم") and all(m["label_ar"].startswith("اسم") for m in body["modules"])
    assert body["stack"]["database"] == "sqlserver" and {r["id"] for r in body["requirements"]}
    assert (factory.orchestrator.workspace(pid) / "docs/openapi.json").is_file()


def test_steps_are_asked_for_a_few_states_and_joined():
    states = [{"name": n, "label": n, "label_ar": ""} for n in ("draft", "waiting", "approved")]
    names = [x["name"] for x in states]
    step = {"name": "submit_loan", "to": "waiting", "roles": ["clerk"]}
    with pytest.raises(ValueError, match="missing: waiting"):
        bb.parse_steps(json.dumps({"states": [{"state": "draft", "steps": [step]}]}), "visit", names, ["clerk"], ["draft", "waiting"])
    cancel = {"name": "cancel_visit", "to": "cancelled", "roles": ["clerk"]}
    steps = bb.parse_steps(json.dumps({"states": [{"state": "draft", "steps": [step, cancel]}, {"state": "waiting", "steps": [cancel]}]}), "visit", names, ["clerk"], ["draft", "waiting"])
    done = bb.make_flow("visit", states, steps)
    moves = done["flow"]["transitions"]
    assert set(moves) == {"submit_visit", "cancel_visit"} and moves["cancel_visit"]["from"] == ["draft", "waiting"]  # the word of the example is gone
    assert moves["cancel_visit"]["comment"] is True and done["flow"]["states"]["cancelled"] == {"final": True}
    assert done["lost"] == ["approved"]


def test_links_that_the_text_does_not_name_stay_out():
    """A small model likes to link everything with everything."""
    base = {"plural": "", "kind": "record", "line_of": "", "epic": "Places"}
    tables = {"city": base | {"label": "City", "under": ""}, "street": base | {"label": "Street", "under": "city"}, "car": base | {"label": "Car", "under": ""}}
    links = [{"name": t, "type": "reference", "to": t, "required": True} for t in ("city", "street", "car")]
    got = bb.parse_fields(json.dumps({"fields": [{"name": "name", "type": "text"}, *links]}), "city", tables, False, None, {"city", "street"})
    assert set(got) == {"name", "city"} and "required" not in got["city"]["spec"]  # the street names its city, not the other way round
    with pytest.raises(ValueError, match="recognise"):
        bb.parse_fields(json.dumps({"fields": links}), "car", tables, False, None, {"city", "street", "car"})


def test_no_step_passes_an_approval_by():
    line = ["draft", "waiting", "approved", "closed"]
    step = {"roles": ["clerk"], "comment": False, "not_by": ["create"]}
    steps = [step | {"from": "draft", "name": "submit", "to": "waiting"}, step | {"from": "draft", "name": "finish", "to": "approved"}, step | {"from": "waiting", "name": "reject_it", "to": "approved"},
             step | {"from": "approved", "name": "reopen", "to": "waiting"}, step | {"from": "waiting", "name": "reject", "to": "rejected"}]
    got = {x["name"]: x for x in bb.in_order(line, steps)}
    assert set(got) == {"submit", "reopen", "reject"} and got["reopen"]["comment"] is True and got["submit"]["not_by"] == [] and got["reject"]["not_by"] == ["create"]


def test_what_the_model_mixes_up_between_tables_is_put_right():
    def table(label, epic, **more):
        return {"label": label, "label_ar": "", "plural": f"{label}s", "plural_ar": "", "kind": "record", "line_of": "", "under": "", "stores": label, "epic": epic} | more

    def field(kind="text", **spec):
        return {"spec": {"type": kind, "length": 50, **spec}, "shown": {"label": "X"}}
    design = {"flows": {}, "tables": {"city": table("City", "Places"), "car_group": table("Car group", "Groups"), "car": table("Car", "Cars"), "worker": table("Worker", "People"),
                                      "worker_licence": table("Licence", "People", under="worker")},
              "fields": {"city": {"city_name": field(), "active_flag": field("boolean")}, "car_group": {"name": field(), "allowed_cities": field("reference", to="city")},
                         "car": {"code": field(), "group_value": field(values=["BUS", "VAN"], required=True)}, "worker": {"name": field(), "licence_number": field(), "phone": field()},
                         "worker_licence": {"name": field(), "phone": field(), "licence_number": field(), "expiry_date": field("date")}}}
    before = json.dumps(design)
    tables, fields = bb.polish(design)
    assert json.dumps(design) == before
    assert set(fields["city"]) == {"name", "is_active"}
    assert fields["car"]["car_group"]["spec"] == {"type": "reference", "to": "car_group", "required": True}  # a list written as text; the group is no part of the car
    assert set(fields["car_group"]) == {"name"} and [x["spec"]["to"] for x in fields["car_group_city"].values()] == ["car_group", "city"] and tables["car_group_city"]["kind"] == "line"
    assert list(fields["worker_licence"]) == ["worker", "licence_number", "expiry_date"] and set(fields["worker"]) == {"name", "phone"}
    tables["trip"], tables["trip_worker"], tables["trip_car"] = table("Trip", "Trips"), table("Crew", "Trips", kind="line", line_of="trip", under="trip"), table("Trip car", "Trips", kind="line", line_of="trip", under="trip")
    trip = {"start_at": field("datetime"), "worker": field("reference", to="worker"), "car": field("reference", to="car", required=True)}
    lines = {"trip_worker": {"trip": field("reference", to="trip"), "worker": field("reference", to="worker"), "duty": field()}, "trip_car": {"trip": field("reference", to="trip"), "car": field("reference", to="car")}}
    _, fields = bb.polish({"flows": {}, "tables": tables, "fields": fields | {"trip": trip} | lines})
    assert set(fields["trip"]) == {"start_at", "car"} and "trip_worker" in fields and "trip_car" not in fields  # said once


def test_data_that_the_request_lists_cannot_get_lost():
    tables = {"trip": {"label": "Trip", "epic": "Trips", "kind": "record"}, "trip_report": {"label": "Trip report", "epic": "Trip Reports", "kind": "record"}}
    epic = {"title": "Trip Reports", "functions": ["Record the distance, breaks, fuel, mood and damages with coded values and remarks", "Attach files"], "data": [], "statuses": [], "rules": []}
    listed = bb.stated_data("trip_report", tables, epic)
    assert listed == ["distance", "breaks", "fuel", "mood", "damages", "remarks"]
    got = {"trip": {"spec": {"type": "reference", "to": "trip"}, "shown": {"label": "Trip"}}, "fuel_litres": {"spec": {"type": "decimal"}, "shown": {"label": "Fuel"}}}
    assert bb.without_field(listed, got, {n: t | {"plural": t["label"]} for n, t in tables.items()}, {}) == ["distance", "breaks", "mood", "damages", "remarks"]
    assert bb.in_its_words("distance")["spec"]["type"] == "decimal" and "required" not in bb.in_its_words("mood")["spec"]
    assert bb.stated_data("trip", tables, epic | {"title": "Trips", "functions": ["Store a file, a note and a link for a report"]}) != []


def test_a_line_keeps_its_own_data_and_the_record_keeps_what_all_lines_repeat():
    def table(label, kind="record", owner=""):
        return {"label": label, "label_ar": "", "plural": f"{label}s", "plural_ar": "", "kind": kind, "line_of": owner, "under": owner, "stores": label, "epic": "Trips"}

    def field(kind="text", **more):
        return {"spec": {"type": kind, **more}, "shown": {"label": "x"}}
    tables = {"trip": table("Trip"), "car": table("Car"), "car_group": table("Car group"), "trip_car": table("Trip car", "line", "trip"), "trip_car_group": table("Trip car group", "line", "trip_car"), "trip_stop": table("Trip stop", "line", "trip")}
    plan = {"start_at": field("datetime"), "end_at": field("datetime"), "place_from": field(), "place_to": field(), "purpose": field()}
    fields = {"trip": plan, "car": {"plate": field()}, "car_group": {"name": field()},
              "trip_car": {"trip": field("reference", to="trip"), "car": field("reference", to="car"), "stop_place": field(), "instructions": field(required=True), "availability_status": field()},
              "trip_car_group": {"trip_car": field("reference", to="trip_car"), **plan, "car_group": field("reference", to="car_group"), "instructions": field(), "trip_reference": field()},
              "trip_stop": {"trip": field("reference", to="trip"), "sequence": field("integer"), "start_at": field("datetime"), "end_at": field("datetime")}}
    tables, fields = bb.polish({"flows": {}, "tables": tables, "fields": fields})
    assert set(fields["trip_car"]) == {"trip", "car"}  # the stops have their own table, and the application finds out what is available
    assert tables["trip_car_group"]["under"] == "trip" and {"trip", "car_group"} <= set(fields["trip_car_group"]) and not set(plan) & set(fields["trip_car_group"])
    assert set(fields["trip_stop"]) == {"trip", "sequence", "start_at", "end_at"} and "required" not in fields["trip"]["instructions"]["spec"]


@pytest.mark.parametrize("text,status", [("Cannot reach http://127.0.0.1:1/api/chat: refused", "paused"), ("x returned HTTP 503: Loading model", "paused"), ("x returned HTTP 400: no such model", "failed"),
                                         ("x: the answer took too long", "failed")])
def test_a_task_waits_for_an_engine_that_is_gone_but_not_for_an_answer_that_never_comes(text, status):
    from aai.harness.loop import model_down
    got, error = model_down(LLMError(f"All models failed for 'x': small attempt 1: {text}"))
    assert got == status and error.startswith("model_unavailable") == (status == "paused")


def test_an_approval_is_a_step_and_no_table():
    reply = json.dumps({"functions": [{"function": "Approve", "kept_in": "order_approval"}], "tables": [{"name": "order_approval", "label": "Order approval"}, {"name": "order_authorization_attempt", "label": "Attempt"}, {"name": "building_approval", "label": "Building approval"}]})
    known = {"order": {"label": "Order", "plural": "Orders"}, "order_note": {"label": "Order note", "plural": "Order notes"}}
    assert set(bb.parse_tables(reply, known, "Orders", ["Approve"])) == {"building_approval"}
    twin = json.dumps({"functions": [{"function": "Note", "kept_in": "note"}], "tables": [{"name": "note", "label": "Note"}, {"name": "letter", "label": "Letter"}]})
    assert set(bb.parse_tables(twin, known, "Notes", ["Note"])) == {"letter"}  # the note is the order note


def test_each_table_gets_its_own_part_of_a_list_of_data():
    """Detailed requirements list the data of a whole part of the request; a small model then writes all of it into every table."""
    tables = {n: {"label": n.title(), "plural": f"{n.title()}s", "epic": "Places", "kind": "record", "under": "", "line_of": ""} for n in ("city", "street")}
    epic = {"title": "Places", "functions": ["Maintain cities"], "rules": [], "statuses": [],
            "data": ["city_id: integer, 10, mandatory", "city_name: string, 100, mandatory", "street_name: string, 100", "street_city_id: integer, lookup city_id", "opened_on: date, optional"]}
    assert bb.only("city", tables, epic)["data"] == ["city_id: integer, 10, mandatory", "city_name: string, 100, mandatory", "opened_on: date, optional"]
    assert bb.stated_data("street", tables, epic) == ["name"]
    fields = [{"name": x, "type": "text"} for x in ("city_id", "city_name", "street_name", "street_city_id", "opened_on")]
    assert set(bb.parse_fields(json.dumps({"fields": fields}), "city", tables, False)) == {"name", "opened_on"}
    got = bb.parse_fields(json.dumps({"fields": fields}), "street", tables, False)
    assert set(got) == {"name", "city", "opened_on"} and got["city"]["spec"]["to"] == "city"


def test_a_text_that_lists_records_becomes_links_and_what_is_chosen_has_a_name():
    def table(label):
        return {"label": label, "label_ar": "", "plural": f"{label}s", "plural_ar": "", "kind": "record", "line_of": "", "under": "", "stores": label, "epic": label}

    def field(kind="text", **more):
        return {"spec": {"type": kind, **more}, "shown": {"label": "X"}}
    tables = {"city": table("City"), "car_kind": table("Car kind"), "team": table("Team")}
    fields = {"city": {"name": field()}, "car_kind": {"seats": field("integer"), "team": field("reference", to="team")},
              "team": {"code": field(), "authorized_cities": field(), "allowed_kinds": field(), "own_rules": field(), "state_history": field()}}
    tables, fields = bb.polish({"flows": {}, "tables": tables, "fields": fields})
    assert set(fields["team"]) == {"code", "own_rules"} and {"team_city", "team_car_kind"} <= set(fields)
    assert next(iter(fields["car_kind"])) == "name"


def test_places_papers_and_absences_of_a_worker():
    def table(label, **more):
        return {"label": label, "label_ar": "", "plural": f"{label}s", "plural_ar": "", "kind": "record", "line_of": "", "under": "", "stores": label, "epic": "People"} | more

    def field(kind="text", **more):
        return {"spec": {"type": kind, **more}, "shown": {"label": "X"}}
    tables = {"city": table("City", epic="Places"), "worker": table("Worker"), "worker_permit": table("Permit"), "visit": table("Visit", epic="Visits")}
    paper = {"permit_number": field(), "issue_date": field("date"), "expiry_date": field("date")}
    fields = {"city": {"name": field()}, "worker": {"name": field(), "phone": field(), "leave": field(), "duty_schedule": field("datetime"), **paper}, "worker_permit": {"worker": field("reference", to="worker"), "leave": field(), **paper},
              "visit": {"start_at": field("datetime"), "origin_city": field(required=True), "contact_name": field()}}
    tables, fields = bb.polish({"flows": {}, "tables": tables, "fields": fields})
    assert set(fields["worker"]) == {"name", "phone"} and {"issue_date", "expiry_date", "permit_number"} <= set(fields["worker_permit"])
    assert "worker_permit_absence" not in fields and "leave" not in fields["worker_permit"]
    assert fields["worker_absence"]["kind"]["spec"]["values"] == ["LEAVE", "DUTY_SCHEDULE"] and tables["worker_absence"]["under"] == "worker"
    assert fields["visit"]["origin_city"]["spec"] == {"type": "reference", "to": "city", "required": True}


def test_what_the_request_chooses_is_linked_and_twins_are_seen():
    tables = {n: {"label": n.replace("_", " ").title(), "plural": f"{n.title()}s", "epic": e, "kind": "record", "under": u} for n, e, u in (("visit", "Visits", ""), ("purpose", "Settings", ""), ("visit_stop", "Visits", "visit"))}
    about = {"project": {}, "entities": {n: {"label": t["label"], "plural": t["plural"]} for n, t in tables.items()}, "data_model": {"entities": tables}}
    epic = {"title": "Visits", "functions": ["Select visit purpose", "Manage stops"], "data": [], "statuses": [], "rules": []}
    assert bb.chosen_there("visit", tables, epic, about) == ["purpose"] and bb.chosen_there("visit_stop", tables, epic, about) == []
    a, b = ({f: {"spec": {"type": "date"}} for f in x} for x in (("valid_from", "valid_to", "result"), ("valid_from", "valid_to", "result", "worker")))
    assert bb._alike(a, b) and not bb._alike(a, {"valid_from": a["valid_from"]})


def test_a_short_name_means_the_only_table_that_ends_with_it():
    tables = {n: {"label": n, "plural": f"{n}s", "epic": "Cars", "kind": "record", "under": "", "line_of": ""} for n in ("car_category", "skill_category")}
    got = bb.parse_fields(json.dumps({"fields": [{"name": "code", "type": "text"}, {"name": "category_id", "type": "reference", "to": "category"}]}), "skill_category", tables, False)
    assert got["category"]["spec"]["to"] == "car_category" and set(tables) == {"car_category", "skill_category"}


def test_a_page_of_statistics_is_no_table():
    def number(kind="integer"):
        return {"spec": {"type": kind, "required": True}, "shown": {"label": "x"}}
    tables = {n: {} for n in ("worker", "worker_group", "visit", "visit_report", "vehicle")}
    page = {f: number() for f in ("total_workers", "available_workers", "workers_by_group")} | {"approved_reports_hours": number("decimal")}
    assert list(bb._uncounted("worker_group", page, tables)) == ["name"]
    assert list(bb._uncounted("worker_group", {"code": number("text"), **page}, tables)) == ["code"]
    own = {f: number() for f in ("total_seats", "available_from", "free_text", "odometer")} | {"expired_vehicles": {"spec": {"type": "reference", "to": "vehicle"}, "shown": {}}}
    assert bb._uncounted("vehicle", own, tables) == own


def test_a_check_that_needs_other_records_is_no_check_of_one_record():
    """Found with a real Qwen model: "refuse when the type is Annual: days cannot exceed the balance" would refuse every annual leave."""
    fields = {"kind": {"spec": {"type": "text", "values": ["ANNUAL", "SICK"]}, "shown": {"label": "Kind", "values": {"ANNUAL": {"label": "Annual"}, "SICK": {"label": "Sick"}}}},
              "note": {"spec": {"type": "text", "length": 50}, "shown": {"label": "Note"}}}

    def read(**check):
        return list(bb.parse_rules(json.dumps({"checks": [{"field": "kind", "op": "=", "value": "Annual", **check}]}), "leave", fields, []).values())
    assert read(message="Annual days cannot exceed the remaining balance.")[0]["beyond"]
    assert read(message="Annual leave is closed.")[0]["logic"]["when"]["value"] == "ANNUAL"  # the value as it is stored
    with pytest.raises(ValueError, match="ANNUAL, SICK"):
        read(value="Paid", message="Paid leave is closed.")
