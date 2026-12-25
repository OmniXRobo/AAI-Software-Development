"""Data models and workflows from the draft to the scripts and the program code, through the API."""

from __future__ import annotations

import copy
import io
import json
import sqlite3
import zipfile
from types import SimpleNamespace

import pytest

from test_datamodel import V1, V2
from test_rules_engine import CAPACITY, save, site  # noqa: F401 - fixture
from test_workflow_engine import FLOW


def files(r):
    assert r.status_code == 200, r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        return {n: z.read(n).decode("utf-8") for n in z.namelist()}


def put(c, pid, kind, body, key="main"):
    r = c.post(f"/api/projects/{pid}/models", json={"kind": kind, "key": key, "name": "Bus trips", "body": body})
    assert r.status_code == 200, r.text
    return r.json()["id"]


@pytest.fixture
def people(site):  # noqa: F811
    from fastapi.testclient import TestClient
    from aai.web.server import create_app
    from tests.test_enterprise_core import PW, user
    f, pid, writer, owner = site
    user(f, "lead", "technical_lead")
    lead = TestClient(create_app(f))
    lead.headers["X-CSRF-Token"] = lead.post("/api/auth/login", json={"username": "lead", "password": PW}).json()["csrf"]
    return SimpleNamespace(f=f, pid=pid, writer=writer, owner=owner, lead=lead)


def approve(c, mid, status="approved", **more):
    return c.post(f"/api/models/{mid}/status", json={"status": status, **more})


def test_a_data_model_from_draft_to_migration(people):
    p = people
    broken = put(p.writer, p.pid, "data_model", {"entities": {}})
    assert p.lead.get(f"/api/models/{broken}").json()["documents"]["problems"]
    assert "cannot be approved yet" in approve(p.lead, broken).json()["detail"]
    first = put(p.writer, p.pid, "data_model", V1)
    assert first == broken  # still the same draft
    assert approve(p.owner, first).status_code == 403  # a product owner does not approve the database
    assert approve(p.lead, first, "rejected").status_code in (403, 409)
    assert approve(p.lead, first).status_code == 200
    documents = p.lead.get(f"/api/models/{first}").json()["documents"]
    assert documents["proof"]["ok"] and len(documents["dictionary"]) == 18
    second = put(p.writer, p.pid, "data_model", V2)
    assert second != first and [v["status"] for v in p.lead.get(f"/api/projects/{p.pid}/models/data_model").json()["versions"]] == ["draft", "approved"]
    assert [m["version"] for m in p.f.models.in_effect(p.pid, "data_model")] == [1]
    made, change = files(p.lead.get(f"/api/models/{first}/script?dialect=sqlite")), files(
        p.lead.get(f"/api/models/{second}/script?dialect=sqlite&before={first}"))
    db = sqlite3.connect(":memory:")
    db.executescript(made["create.sql"])
    db.executescript("INSERT INTO department (code, title) VALUES ('IT', 'x');"
                     "INSERT INTO booking (department, starts_at, people, note) VALUES (1, '2026-06-15 09:00:00', 3, 'n')")
    db.executescript(change["2_change.sql"])
    assert db.execute("SELECT passengers FROM trip").fetchall() == [(3,)]
    assert "Field booking.note" in change["README.txt"] and "no script back" in change["README.txt"]
    assert "never run this" in files(p.lead.get(f"/api/models/{first}/script?dialect=oracle"))["create.sql"]
    assert approve(p.lead, second).status_code == 200
    assert [v["status"] for v in p.f.models.versions(p.pid, "data_model")] == ["approved", "superseded"]


def test_who_wrote_it_cannot_approve_it(people):
    p = people
    mid = p.f.models.save(p.pid, "data_model", "main", "", V1, by="Lead")
    assert "segregation of duties" in approve(p.lead, mid).json()["detail"]
    assert "reason" in approve(p.writer, mid, "rejected").json()["detail"]
    assert approve(p.writer, mid, "rejected", comment="Too wide").status_code == 200


def test_a_workflow_from_draft_to_code(people):
    p = people
    mid = put(p.writer, p.pid, "workflow", FLOW, "booking")
    assert p.lead.get(f"/api/models/{mid}/code?language=java").status_code == 409
    assert approve(p.lead, mid).status_code == 403
    assert approve(p.owner, mid).status_code == 200
    rid = save(p.writer, p.pid, "CAPACITY", CAPACITY)
    assert p.owner.post(f"/api/rules/{rid}/status", json={"status": "approved"}).status_code == 200
    code = files(p.owner.get(f"/api/models/{mid}/code?language=java"))
    assert set(code) == {"BusinessRules.java", "BusinessRulesTest.java", "Workflow.java", "WorkflowEngine.java", "WorkflowTest.java"} and "CAPACITY" in code["BusinessRules.java"]

    def step(record, action, actor, *roles, **more):
        return p.owner.post(f"/api/models/{mid}/step", json={"record": record, "action": action, "actor": actor, "roles": roles,
                                                             "data": {"seats": 5}, **more}).json()
    r = step(None, "", "ali")
    r = step(r["record"], "submit", "ali", "employee")
    no = step(r["record"], "confirm", "ali", "clerk")
    assert r["record"]["state"] == no["record"]["state"] == "submitted" and no["refused"] == "same_person" and no["reason"]
    assert step(r["record"], "", "ali", hours=72)["record"]["state"] == "cancelled"
    assert p.owner.post(f"/api/models/{mid}/step", json={"record": {"state": "x"}, "action": "submit"}).status_code == 400


def test_agents_propose_and_get_what_is_approved(people):
    from aai.harness.tools import ToolContext, builtin_registry
    p = people
    reg = builtin_registry()
    ctx = ToolContext(policy=None, task_id=7, project_id=p.pid, services={"knowledge": p.f.knowledge})
    call = lambda tool, **a: reg._tools[tool].handler(ctx, a)  # noqa: E731
    bad = copy.deepcopy(V1)
    bad["entities"]["bus"]["fields"]["seats"]["type"] = "int"
    r = call("propose_data_model", name="Trips", model=bad)
    assert not r.ok and "bus.seats: the type must be" in r.output
    assert call("propose_data_model", name="Trips", model=V1).ok and call("propose_workflow", name="Booking", model=FLOW).ok
    assert not call("read_engineering_model", kind="data_model").ok and "ENGINEERING MODELS" not in p.f.knowledge.build_context(p.pid, "bus")
    for kind, who in (("data_model", p.lead), ("workflow", p.owner)):
        assert approve(who, p.f.models.versions(p.pid, kind)[0]["id"]).status_code == 200
    text = p.f.knowledge.build_context(p.pid, "bus", budget_chars=12000)
    assert "- bus: id, plate text(12) [required; unique]" in text and "submitted --confirm--> approved by clerk" in text
    assert "read_engineering_model" in p.f.models.context(p.pid, 300)
    assert json.loads(call("read_engineering_model", kind="workflow", key="booking").output.split(": ", 1)[1]) == FLOW


def test_the_examples_the_model_sees_are_valid():
    from aai.engineering.rules import problems
    from aai.engineering.store import KINDS
    from aai.harness.tools import MODEL_EXAMPLES, RULE_EXAMPLE
    assert not problems(json.loads(RULE_EXAMPLE)) and not any(KINDS[k](json.loads(e)) for k, e in MODEL_EXAMPLES.items())


def test_other_projects_stay_closed(people):
    from tests.test_enterprise_core import project, user
    p = people
    other = project(p.f, "Other")
    mid = p.f.models.save(other, "workflow", "booking", "", FLOW, by="x")
    p.f.db.execute("UPDATE users SET projects=? WHERE username='writer'", (json.dumps([p.pid]),))
    for path in (f"/api/models/{mid}", f"/api/projects/{other}/models/workflow", f"/api/projects/{other}/rules/contradictions"):
        assert p.writer.get(path).status_code == 403, path
    assert user


def test_the_pipeline_waits_for_the_drafts_and_gives_the_approved_model_to_the_development(people, monkeypatch):
    p, P = people, people.f.pipelines
    plid = P.start(project_id=p.pid, request="Bus trips", created_by="writer")
    ctx = P.get(plid)["context"]
    ctx["technology"] = {"id": "java", "label": "Java", "verify": []}
    P._save_ctx(plid, ctx, "running")

    def stage(key="engineering_model"):
        return next(s for s in P.get(plid)["stages"] if s["key"] == key)
    p.f.db.execute("UPDATE pipeline_stages SET status='succeeded' WHERE pipeline_id=? AND seq<?", (plid, stage()["seq"]))
    data, flow = put(p.writer, p.pid, "data_model", V1), put(p.writer, p.pid, "workflow", FLOW, "booking")
    save(p.writer, p.pid, "CAPACITY", CAPACITY)
    asked = {}
    monkeypatch.setattr(P, "_run_agent", lambda pl, s, d: asked.update(text=P._fmt(pl, d)) or False)
    P.advance(plid)
    assert stage()["status"] == "waiting" and all(x in stage()["message"] for x in ("CAPACITY", "Data Model page", "Workflows page"))
    approve(p.lead, data)
    approve(p.owner, flow)
    rid = p.f.knowledge.rules(p.pid)[0]["id"]
    p.owner.post(f"/api/rules/{rid}/status", json={"status": "approved"})
    P.advance(plid)
    ws = p.f.orchestrator.workspace(p.pid) / "docs/aai/model"
    assert stage()["status"] == "succeeded" and stage()["evidence"]["versions"] == {"rule CAPACITY": 1, "data_model main": 1, "workflow booking": 1}
    code = (ws / "code/workflow_booking/Workflow.java").read_text("utf-8")
    assert "package com.example.workflow.w_booking;" in code and (ws / "schema/oracle.sql").is_file()
    assert "APPROVED ENGINEERING MODEL" in asked["text"] and "DATA_MODEL.md" in asked["text"]
    # A change before the development starts brings the step back, and files of retired models disappear.
    assert approve(p.owner, flow, "retired").status_code == 200
    P.advance(plid)
    assert not (ws / "code/workflow_booking/Workflow.java").exists() and (ws / "code/BusinessRules.java").is_file()
    assert "workflow booking" not in stage()["evidence"]["versions"]


def test_a_pipeline_without_models_goes_on(people, monkeypatch):
    P = people.f.pipelines
    plid = P.start(project_id=people.pid, request="Bus trips", created_by="writer")
    seq = next(s["seq"] for s in P.get(plid)["stages"] if s["key"] == "engineering_model")
    people.f.db.execute("UPDATE pipeline_stages SET status='succeeded' WHERE pipeline_id=? AND seq<?", (plid, seq))
    monkeypatch.setattr(P, "_run_agent", lambda *a: False)
    people.f.knowledge.upsert_rule(people.pid, "BR-1", "n", "Only words", body={}, source="", created_by="x")
    P.advance(plid)
    s = next(s for s in P.get(plid)["stages"] if s["key"] == "engineering_model")
    assert s["status"] == "succeeded" and "There are no approved" in s["message"]
    assert not (people.f.orchestrator.workspace(people.pid) / "docs/aai/model").exists()


def test_an_agent_is_asked_for_a_draft(people):
    r = people.owner.post(f"/api/projects/{people.pid}/models/data_model/propose")
    task = people.f.orchestrator.task(r.json()["task_id"])
    assert task["agent_id"] == "data_matrix" and "propose_data_model" in task["instructions"]
    assert people.owner.post(f"/api/projects/{people.pid}/models/other/propose").status_code == 404
