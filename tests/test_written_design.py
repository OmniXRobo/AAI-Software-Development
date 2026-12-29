"""The design that detailed requirements already hold: read by fixed rules, assembled without a model, and large enough to break a limit."""

import json
from types import SimpleNamespace

import pytest

from aai import generators
from aai.engineering import blueprint
from aai.harness import blueprint_batches
from aai.harness.development_progress import read_plan
from aai.pipeline import blueprints, written_design
from aai.storage.db import Database

HEAD = "| Entity | Database column | Field name | Data type | Length | Mandatory | Unique | Foreign key | Validation | User role |\n|---|---|---|---|---|---|---|---|---|---|\n"
MOVES = "| Current status | Action | Next status | User role | Preconditions |\n|---|---|---|---|---|\n"


def line(table, column, kind="VARCHAR", *, length="100", need="Yes", unique="No", to="-", rule="-", role="Planner"):
    label = column.replace("_", " ").capitalize()
    return f"| {table} | {column} | {label} | {kind} | {length} | {need} | {unique} | {to} | {rule} | {role} |\n"


DOCUMENT = "".join([
    "# Home care\n\n## Roles\n\n| Role | Purpose |\n|---|---|\n| Administrator | Keeps the lists |\n| Planner | Plans visits |\n| Manager | Decides |\n| Nurse | Visits patients |\n",
    "\n### EPIC-01 Nurses\n\n", HEAD,
    line("nurse", "id", "BIGINT"), line("nurse", "nurse_no", unique="Yes"), line("nurse", "full_name_en"), line("nurse", "status", "ENUM", rule="ACTIVE or BLOCKED"), line("nurse", "created_at", "DATETIME"),
    line("nurse_licence", "nurse_id", "BIGINT", to="nurse.id"), line("nurse_licence", "licence_no"), line("nurse_licence", "expiry_date", "DATE"),
    "\n", MOVES, "| Nurse ACTIVE | Block | BLOCKED | Manager | - |\n| Nurse BLOCKED | Release | ACTIVE | Manager | - |\n",
    "\n### EPIC-02 Absence\n\n", HEAD,
    line("nurse_leave", "nurse_id", "BIGINT", to="nurse.id"), line("nurse_leave", "start_date", "DATE"), line("nurse_leave", "end_date", "DATE"), line("nurse_leave", "status", "ENUM", rule="REQUESTED, APPROVED or REFUSED"),
    "\n", MOVES, "| Leave REQUESTED | Approve | APPROVED | Manager | another person than the maker |\n| Leave REQUESTED | Refuse | REFUSED | Manager | - |\n",
    "\n### EPIC-03 Patients\n\n", HEAD,
    line("area", "code", unique="Yes", role="Administrator"), line("area", "name_en", role="Administrator"),
    line("patient", "full_name_en"), line("patient", "area_id", "BIGINT", to="area.id"), line("patient", "birth_date", "DATE", need="No"),
    "\n### EPIC-04 Visits\n\n", HEAD,
    line("visit", "visit_no", unique="Yes"), line("visit", "patient_id", "BIGINT", to="patient.id"), line("visit", "planned_start_at", "DATETIME"), line("visit", "planned_end_at", "DATETIME"),
    line("visit", "remark", length="500", need="No"), line("visit", "status", "ENUM", rule="DRAFT, PLANNED, DONE or CANCELLED"),
    line("visit_nurse", "visit_id", "BIGINT", to="visit.id"), line("visit_nurse", "nurse_id", "BIGINT", to="nurse.id"),
    line("user_session", "token"), line("audit_entry", "text"),
    "\n", MOVES, "| DRAFT | Plan | PLANNED | Planner | - |\n| PLANNED | Finish | DONE | Nurse | - |\n| DRAFT, PLANNED | Cancel | CANCELLED | Planner | - |\n"])
PROJECT = {"id": 1, "name": "Home care"}


def test_tables_workflows_and_roles_come_from_the_document():
    got = written_design.read(DOCUMENT)
    assert set(got["tables"]) == {"nurse", "nurse_licence", "nurse_leave", "area", "patient", "visit", "visit_nurse"}
    assert any("User session" in g or "user session" in g.lower() for g in got["guesses"]), "what is left out is named"
    assert {r["key"] for r in got["roles"]} == {"administrator", "planner", "manager", "nurse"}
    assert "id" not in got["fields"]["nurse"] and "created_at" not in got["fields"]["nurse"]
    assert got["fields"]["patient"]["area"]["spec"]["to"] == "area"
    visit = got["flows"]["visit"]["flow"]
    assert visit["initial"] == "draft" and {t["to"] for t in visit["transitions"].values()} == {"planned", "done", "cancelled"}
    assert got["flows"]["nurse_leave"]["flow"]["transitions"]


@pytest.mark.parametrize("text", ["", "A small shop with customers and orders.", HEAD + line("nurse", "name")])
def test_a_document_without_a_data_matrix_is_left_to_the_model(text):
    assert written_design.read(text) is None


@pytest.fixture(scope="module")
def design():
    known = written_design.read(DOCUMENT)
    work = {**known, "written": list(known["fields"]), "rules": {n: {} for n in known["fields"]}, "states": [], "left_out": [], "said": []}
    return blueprint_batches.assemble(work, PROJECT, DOCUMENT)[0]


def test_the_design_is_complete_without_a_model(design):
    assert blueprint.problems(design) == []
    used = design["entities"]["visit_nurse"]
    assert used["bookings"][0]["resource"] == "nurse" and used["bookings"][0]["period_of"] == "visit"
    checks = {c["key"]: c for c in used["checks"]}
    assert checks["nurse_usable"]["where"][0]["value"] == ["active"] and checks["nurse_licence_valid"]["valid_to"] == "expiry_date"
    assert checks["nurse_leave"]["at_most"] == 0 and checks["nurse_leave"]["where"][0]["value"] == ["approved"]
    assert not design["entities"]["nurse_leave"].get("checks"), "a nurse whose licence has ended can still ask for leave"
    assert design["entities"]["nurse"]["title"] == ["full_name_en"]


class Knowledge:
    def __init__(self, db):
        from aai.engineering.store import ModelStore
        self.models = ModelStore(db)

    def runnable_rules(self, pid):
        return {}


def many_stories(n=900, points=6):
    long = "The planner creates and changes a visit of a patient and sees it in the list with its number, area and status. " * 4
    return [{"id": f"US-{i:04}", "epic": f"Part {i % 30}", "feature": "Visits", "title": f"Plan visit {i}", "as_a": "planner", "i_want": long, "so_that": long,
             "acceptance_criteria": [{"id": f"AC-{k}", "title": "The visit is saved and shown in the list" if k else "The visit is sent by SMS", "description": long} for k in range(points)]} for i in range(n)]


def test_a_project_with_more_than_5000_acceptance_criteria_is_generated(design, tmp_path):
    db = Database(tmp_path / "aai.sqlite")
    db.migrate() if hasattr(db, "migrate") else None
    db.execute("PRAGMA foreign_keys=OFF")
    k, ws = Knowledge(db), tmp_path / "work"
    (ws / "docs/aai").mkdir(parents=True)
    (ws / blueprints.STORIES).write_text(json.dumps(many_stories()), encoding="utf-8")
    assert (ws / blueprints.STORIES).stat().st_size > 2_000_000
    k.models.save(1, "blueprint", blueprints.KEY, "Home care", design, by="test")
    got = blueprints.compose(k, ws, PROJECT)
    assert got["problems"] == [] and len(got["body"]["acceptance_criteria"]) == 5400
    assert len(json.dumps(got["body"])) > 1_000_000
    k.models.save(1, "blueprint", blueprints.KEY, "Home care", got["body"], by="test")  # the store takes it too
    body = {**got["body"], "stack": {**blueprints.STANDARD, "framework": "aspnet"}}
    made = generators.into(ws, body, "aspnet")
    blueprints.write_plan(ws, body, "aspnet", made["files"]["new"])
    items, state = read_plan(ws)
    assert state == "available" and {i["status"] for i in items} == {"done", "later"}, "hundreds of open stories do not hold up the application"


def test_the_empty_example_of_the_page_is_no_design(tmp_path):
    empty = {"project": {"name": "Application"}, "roles": [], "requirements": [], "data_model": {"entities": {"item": {"fields": {"name": {"type": "text", "length": 100}}}}}}
    models = SimpleNamespace(versions=lambda *a: [{"id": 1, "source": ""}], get=lambda i: {"body": empty}, in_effect=lambda *a: [])
    k = SimpleNamespace(models=models, runnable_rules=lambda pid: {})
    assert blueprints.versions(k, 1) == []
    assert blueprints.compose(k, tmp_path, PROJECT)["body"] is None
    empty["data_model"]["entities"]["item"]["fields"]["price"] = {"type": "decimal"}
    assert blueprints.versions(k, 1), "somebody has worked on it"


def test_a_part_of_a_very_large_file_can_be_read(tmp_path):
    from aai.harness.policy import Policy
    from aai.harness.tools import ToolContext, builtin_registry
    (tmp_path / "big.json").write_text("".join(f'"line {i}",\n' for i in range(1, 200_001)) + "x" * 600_000, encoding="utf-8")
    ctx, tools = ToolContext(Policy(tmp_path, {"read_file"}), task_id=1, services={}), builtin_registry()
    assert (tmp_path / "big.json").stat().st_size > 2_000_000
    whole = tools.execute(ctx, "read_file", {"path": "big.json"})
    assert not whole.ok and "start_line" in whole.output
    part = tools.execute(ctx, "read_file", {"path": "big.json", "start_line": 150_000, "end_line": 150_002})
    assert part.ok and "line 150002" in part.output and "line 150003" not in part.output and "49999 more lines" in part.output
    assert len(tools.execute(ctx, "read_file", {"path": "big.json", "start_line": 200_001, "end_line": 200_001}).output) < 210_000
    assert not tools.execute(ctx, "read_file", {"path": "big.json", "start_line": 900_000}).ok


def test_the_task_needs_no_answer_of_a_model(tmp_path):
    from test_blueprint_batches import Gateway, Hooks, Models

    class Silent(Gateway):
        def chat(self, purpose, req, required=None):
            raise AssertionError(f"the model was asked: {req.messages[-1].content[:300]}")
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "docs/aai/REQUIREMENTS.md").write_text(DOCUMENT, encoding="utf-8")
    models = Models()
    ctx = SimpleNamespace(policy=SimpleNamespace(workspace=tmp_path), services={"knowledge": SimpleNamespace(models=models), "project": PROJECT}, project_id=1, task_id=7)
    agent = SimpleNamespace(id="data_matrix", model_purpose="coding", required_capabilities=[])
    done = blueprint_batches.run(SimpleNamespace(gateway=Silent()), agent, {"instructions": f"{blueprint_batches.MARK}.\n\nUSER REQUEST:\nA system for home care."}, ctx, Hooks(), None)
    assert done.status == "succeeded", done.error
    assert set(models.saved[-1]["workflows"]) and blueprint.problems(models.saved[-1]) == []
