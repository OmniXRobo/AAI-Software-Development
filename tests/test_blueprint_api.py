"""The blueprint through the API: versions, approval, comparison, technology, generation into the project and the way back."""

from __future__ import annotations

import copy
from pathlib import Path

from test_engineering_models import approve, people  # noqa: F401 - fixture
from test_rules_engine import site  # noqa: F401 - fixture


def start(p, name="procurement"):
    r = p.writer.post(f"/api/projects/{p.pid}/blueprint/example", json={"name": name})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def body_of(p, mid):
    return p.writer.get(f"/api/models/{mid}").json()["body"]


def save(p, body):
    r = p.writer.post(f"/api/projects/{p.pid}/models", json={"kind": "blueprint", "key": "application", "body": body})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_from_the_blueprint_to_the_application_and_back(people):  # noqa: F811
    p, at = people, f"/api/projects/{people.pid}/blueprint"
    assert p.writer.get(at).json()["current"] is None and p.writer.post(f"{at}/compose").status_code == 409
    first = start(p)
    documents = p.writer.get(f"/api/models/{first}").json()["documents"]
    assert documents["problems"] == [] and documents["derived"]["dependent_lists"] is not None and documents["technology"]["framework"].startswith("Laravel")
    assert p.writer.post(f"{at}/generate", json={}).status_code == 409, "nothing is generated from a draft"
    assert approve(p.owner, first).status_code == 403 and approve(p.lead, first).status_code == 200
    plan = p.writer.get(f"{at}/preview").json()
    assert plan["stack"] == "laravel" and len(plan["files"]["new"]) > 60 and not plan["loses"]
    made = p.writer.post(f"{at}/generate", json={}).json()
    ws = Path(p.f.orchestrator.workspace(p.pid))
    assert (ws / "backend/composer.json").is_file() and (ws / "docs/openapi.json").is_file() and made["checkpoint"]
    assert "GEN-CORE" in (ws / "docs/aai/dev_plan.json").read_text(encoding="utf-8"), "the evidence needs the plan to trace the stories"
    assert p.writer.get(at).json()["generated"]["up_to_date"]
    # A person changes a file; a new version of the blueprint keeps it and writes the new one beside it.
    mine = ws / "backend/definition.json"
    mine.write_text(mine.read_text(encoding="utf-8").replace("Supplier", "Vendor"), encoding="utf-8")
    body = body_of(p, first)
    body["data_model"]["entities"]["supplier"]["fields"]["rating"] = {"type": "integer", "min": 1, "max": 5}
    second = save(p, body)
    assert second != first
    seen = p.writer.get(f"{at}/{second}/compare?before={first}").json()
    assert seen["entities"] == ["supplier"] and "purchase_request" in seen["depending"] and not seen["data_loss"]
    assert approve(p.lead, second).status_code == 200 and not p.writer.get(at).json()["generated"]["up_to_date"]
    got = p.writer.post(f"{at}/generate", json={}).json()["files"]
    assert "backend/definition.json" in got["kept"] and "Vendor" in mine.read_text(encoding="utf-8") and (ws / "backend/definition.json.aai-new").is_file()
    assert any("0002" in f for f in got["new"]), "the database gets a second step"
    # Deleting data needs a separate yes.
    smaller = copy.deepcopy(body)
    del smaller["data_model"]["entities"]["supplier"]["fields"]["trade_licence"]
    for part in ("columns", "sections"):
        smaller.get("screens", {}).get("supplier", {}).pop(part, None)
    smaller["entities"]["supplier"].pop("title", None)
    smaller["fields"]["supplier"].pop("trade_licence")
    third = save(p, smaller)
    said = p.writer.get(f"/api/models/{third}").json()["documents"]["problems"]
    assert said == [], said
    assert approve(p.lead, third).status_code == 200
    r = p.writer.post(f"{at}/generate", json={})
    assert r.status_code == 409 and "deletes data" in r.json()["detail"]
    # An earlier version comes back as a new draft.
    again = p.writer.post(f"{at}/{first}/restore").json()["id"]
    assert again not in (first, second, third) and body_of(p, again) == body_of(p, first)


def test_the_technology_never_changes_silently(people):  # noqa: F811
    p, at = people, f"/api/projects/{people.pid}/blueprint"
    first = start(p, "visa")
    approve(p.lead, first)
    assert p.writer.post(f"{at}/generate", json={}).status_code == 200
    seen = p.writer.get(f"{at}/technology").json()
    assert {o["id"] for o in seen["recommendation"]["options"]} == {"laravel", "spring", "aspnet"} and all(o["for_and_against"] for o in seen["recommendation"]["options"])
    assert {c["id"]: c["ready"] for c in seen["choices"]["frontend"]} == {"react": True, "angular": False, "vue": False, "server": False}
    body = body_of(p, first)
    body["stack"] = {"framework": "spring", "frontend": "react", "database": "postgresql", "deployment": "linux"}
    second = save(p, body)
    assert p.writer.get(f"{at}/{second}/compare?before={first}").json()["stack_changed"]
    approve(p.lead, second)
    assert p.writer.get(f"{at}/preview").json()["stack_changed"]
    r = p.writer.post(f"{at}/generate", json={})
    assert r.status_code == 409 and "confirm" in r.json()["detail"]
    assert p.writer.post(f"{at}/generate", json={"change_stack": True}).status_code == 200
    ws = Path(p.f.orchestrator.workspace(p.pid))
    assert (ws / "backend/pom.xml").is_file() and not (ws / "backend/composer.json").exists()
    body["stack"]["frontend"] = "vue"
    approve(p.lead, save(p, body))
    r = p.writer.post(f"{at}/generate", json={"change_stack": True})
    assert r.status_code == 409 and "no generator" in r.json()["detail"]


def test_other_projects_and_other_kinds_are_refused(people):  # noqa: F811
    p = people
    first = start(p)
    assert p.writer.get(f"/api/projects/999/blueprint/{first}/compare?before={first}").status_code in (403, 404)
    assert p.writer.post(f"/api/projects/{p.pid}/models/blueprint/propose").status_code == 400
    assert p.writer.post(f"/api/projects/{p.pid}/blueprint/verify").status_code == 409
