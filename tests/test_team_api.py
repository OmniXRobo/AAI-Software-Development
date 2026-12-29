"""The pages and addresses of the AI team: every number comes from the records, and rights are checked."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aai.web.server import create_app
from tests.team_crew import REQUEST, Crew, members
from tests.test_route_security import PW, sign_in


@pytest.fixture
def crew(factory):
    c = Crew(factory)
    factory.users.create("lead", PW, roles=["technical_lead", "product_owner", "qa_lead", "project_manager"], projects=["*"])
    factory.users.create("reader", PW, roles=["viewer"], projects=["*"])
    with TestClient(create_app(factory, start_workers=False)) as client:
        c.http = client
        sign_in(client, "lead")
        yield c


def test_wizard_calls_and_dashboard_numbers(crew):
    c = crew.http
    got = c.get("/api/team/roles").json()
    assert got["available"] and {r["key"] for r in got["roles"]} >= {"business_analyst", "developer", "performance_tester"}
    draft = c.post("/api/team/draft", json={"counts": {"business_analyst": 1, "developer": 2, "tester": 1}}).json()
    assert [m["code"] for m in draft] == ["BA-01", "DEV-01", "DEV-02", "TEST-01"]
    p = c.post("/api/team/preview", json={"members": draft, "modules": ["Products", "Orders"], "language": "python"}).json()
    assert p["side_by_side"] >= 2 and p["ownership"]["DEV-01"] and not p["problems"] and any(n["role"] == "solution_architect" for n in p["notes"])
    assert c.post("/api/team/preview", json={"members": draft[:1]}).json()["problems"]
    assert crew.f.db.one("SELECT COUNT(*) AS n FROM teams")["n"] == 0

    pid = c.post("/api/projects", json={"name": "Wizard", "description": REQUEST, "technology": {"language": "python", "verify": [["python", "-m", "pytest", "-q"]], "details": {"framework": "x"}},
                                        "profile": {"type": "web", "domain": "Retail"}}).json()["id"]
    assert crew.f.orchestrator.project(pid)["profile"]["domain"] == "Retail"
    assert c.get(f"/api/projects/{pid}/team").json()["mode"] == "single"
    assert c.post(f"/api/projects/{pid}/team", json={"members": draft}).status_code == 200
    crew.pid, crew.tid = pid, crew.e.of_project(pid)["id"]
    crew.go(lambda: crew.done("dev:products"))
    d = c.get(f"/api/projects/{pid}/team").json()
    rows = crew.e.tasks(crew.tid)
    assert d["progress"] == int(100 * sum(t["weight"] for t in rows if t["status"] == "completed") / sum(t["weight"] for t in rows))
    assert d["counts"]["by_status"]["completed"] == sum(t["status"] == "completed" for t in rows)
    assert len(d["trend"]) > 2 and d["trend"][-1]["progress"] == d["progress"] and len(d["members"]) == 4
    m = c.get(f"/api/projects/{pid}/team/manager").json()
    assert {a["area"] for a in m["areas"]} >= {"requirements", "development", "testing"} and m["timeline"]
    dev = next(x for x in d["members"] if x["code"] == "DEV-01")
    one = c.get(f"/api/team/members/{dev['id']}").json()
    assert one["commits"] and one["deliverables"] and one["history"]
    t = crew.by_ref("dev:products")
    task = c.get(f"/api/team/tasks/{t['id']}").json()
    assert task["runs"] and task["checks"][0]["status"] == "passed" and task["history"][0]["details"]["after"] == "completed"
    mid = task["merges"][0]["id"]
    assert "shop/products.py" in c.get(f"/api/team/merges/{mid}").json()["diff"]
    assert "passed" in c.get(f"/api/team/checks/{task['checks'][1]['id']}").json()["output"]
    code = c.get(f"/api/projects/{pid}/team/code").json()
    assert code["commits"] and not code["error"]
    assert "## Members" in c.get(f"/api/projects/{pid}/team/report").text
    for page in ("board", "activity", "defects", "messages"):
        assert c.get(f"/api/projects/{pid}/team/{page}").status_code == 200
    crew.go()
    assert c.get(f"/api/projects/{pid}/team").json()["progress"] == 100


def test_an_approval_shows_the_document_on_the_branch(crew):
    crew.start()
    crew.go(lambda: crew.f.approvals.list(status="pending", project_id=crew.pid), approve=False)
    a = crew.http.get(f"/api/approvals/{crew.f.approvals.list(status='pending', project_id=crew.pid)[0]['id']}").json()
    assert a["documents"][0]["path"] == "docs/aai/REQUIREMENTS.md" and "Sellers keep products" in a["documents"][0]["content"]


def test_a_reader_changes_nothing(crew):
    crew.start()
    crew.go(lambda: crew.done("foundation"))
    c, pid = crew.http, crew.pid
    sign_in(c, "reader")
    assert c.get(f"/api/projects/{pid}/team").status_code == 200
    m, t = crew.e.members(crew.tid)[0]["id"], crew.e.tasks(crew.tid)[0]["id"]
    for method, url, body in (("POST", f"/api/projects/{pid}/team/control", {"action": "cancel"}), ("POST", f"/api/team/members/{m}/control", {"action": "remove"}),
                              ("PATCH", f"/api/team/tasks/{t}", {"priority": 1}), ("POST", f"/api/projects/{pid}/team/tasks", {"title": "Something"}),
                              ("POST", "/api/team/roles", {"key": "boss", "name": "Boss", "prefix": "BB", "base": "developer"})):
        assert c.request(method, url, json=body).status_code == 403, url
    crew.f.users.create("other", PW, roles=["technical_lead"], projects=[])
    sign_in(c, "other")
    for url in (f"/api/projects/{pid}/team", f"/api/team/tasks/{t}", f"/api/team/members/{m}", "/api/team/merges/1", "/api/team/checks/1"):
        assert c.get(url).status_code == 403, url


def test_an_existing_project_changes_over_only_when_confirmed(crew):
    pid = crew.project()
    crew.f.orchestrator.workspace(pid).joinpath("docs/aai").mkdir(parents=True)
    crew.f.orchestrator.workspace(pid).joinpath("docs/aai/REQUIREMENTS.md").write_text("# Shop\n\nThe single agent wrote this before the team came.\n" * 3)
    pipe = crew.f.pipelines.start(project_id=pid, request=REQUEST, title="Shop", options={}, created_by="boss")
    c, team = crew.http, members("BA-01", "DEV-01", "TEST-01")
    r = c.post(f"/api/projects/{pid}/team", json={"members": team})
    assert r.status_code == 400 and "Confirm" in r.json()["message"]
    assert crew.f.pipelines.get(pipe)["status"] != "cancelled" and crew.f.orchestrator.project(pid)["execution_mode"] == "single"
    assert c.post(f"/api/projects/{pid}/team", json={"members": team, "confirmed": True}).status_code == 200
    crew.pid, crew.tid = pid, crew.e.of_project(pid)["id"]
    crew.step()
    assert crew.f.pipelines.get(pipe)["status"] == "cancelled"  # its history stays
    assert crew.by_ref("requirements")["review_status"] == "taken over"
    assert c.post("/api/pipelines", json={"project_id": pid, "request": "again", "title": "x"}).status_code == 400
    assert crew.go()["status"] == "completed"
    assert "single agent wrote this" in crew.repo().text("main", "docs/aai/REQUIREMENTS.md")


def test_an_own_role_works_like_the_role_behind_it(crew):
    c = crew.http
    r = c.post("/api/team/roles", json={"key": "data_analyst", "name": "Data analyst", "prefix": "DATA", "base": "business_analyst", "specialization": "Reports"})
    assert r.status_code == 200, r.text
    draft = c.post("/api/team/draft", json={"counts": {"data_analyst": 1, "developer": 1, "tester": 1}}).json()
    assert draft[0]["code"] == "DATA-01"
    pid = crew.project()
    assert c.post(f"/api/projects/{pid}/team", json={"members": draft}).status_code == 200
    crew.pid, crew.tid = pid, crew.e.of_project(pid)["id"]
    assert crew.go()["status"] == "completed" and ("DATA-01", "work", "stories") in crew.seen
