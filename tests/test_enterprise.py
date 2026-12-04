"""Git source control, TeamCity, the application catalogue and the knowledge graph."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import httpx
import pytest

from conftest import act

PY = Path(sys.executable).name
needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


@needs_git
def test_git_branch_review_merge_conflict_and_rollback(factory):
    f = factory
    o = f.orchestrator
    pid = o.create_project(name="Fleet", created_by="admin")
    ws = o.workspace(pid)
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "app.py").write_text("RATE = 1\n")
    assert not f.git.overview(pid)["repo"]
    f.git.init(pid, "dev1")
    f.git.create_branch(pid, "feature/rate", None, "dev1")
    (ws / "app.py").write_text("RATE = 2\n")
    c = f.git.commit(pid, "Raise the rate", "dev1")
    assert f.git.log(pid, 1)[0]["author"] == "dev1"
    with pytest.raises(ValueError, match="valid branch"):
        f.git.create_branch(pid, "--upload-pack=x", None, "dev1")
    # protected target: needs an approved review of this exact commit
    with pytest.raises(Exception, match="requires a human approval"):
        f.git.merge(pid, "feature/rate", "main", "dev1")
    mr = f.git.request_merge(pid, "feature/rate", "main", "dev1")
    assert mr["sha"] == c["sha"] and "app.py" in mr["diffstat"]
    tl = f.users.create("lead", "Arch!Tect2026x", roles=["technical_lead"], projects=["*"])
    f.approvals.decide(mr["approval_id"], tl, "approve", artifact_sha=mr["sha"])
    res = f.git.merge(pid, "feature/rate", "main", "dev1", mr["approval_id"])
    assert res["merged"] and (ws / "app.py").read_text() == "RATE = 2\n"
    # a later commit on the branch is not covered by the old approval
    f.git.switch(pid, "feature/rate", "dev1")
    (ws / "app.py").write_text("RATE = 5\n")
    f.git.commit(pid, "Rate five", "dev1")
    with pytest.raises(Exception, match="No valid approval"):
        f.git.merge(pid, "feature/rate", "main", "dev1", mr["approval_id"])
    # conflicts: merge is aborted and reported, the workspace is unchanged
    f.git.switch(pid, "main", "dev1")
    f.git.create_branch(pid, "feature/other", None, "dev1")
    (ws / "app.py").write_text("RATE = 9\n")
    f.git.commit(pid, "Rate nine", "dev1")
    out = f.git.merge(pid, "feature/rate", "feature/other", "dev1")
    assert not out["merged"] and out["conflicts"] == ["app.py"]
    assert (ws / "app.py").read_text() == "RATE = 9\n" and f.git.current(pid) == "feature/other"
    assert not f.git.overview(pid)["changes"]
    # rollback with a revert commit
    f.git.switch(pid, "main", "dev1")
    merge_sha = f.git.log(pid, 1)[0]["sha"]
    r = f.git.revert(pid, merge_sha, "lead")
    assert (ws / "app.py").read_text() == "RATE = 1\n" and r["sha"] != merge_sha
    # busy workspace: refused
    f.db.execute("INSERT INTO tasks (project_id, title, agent_id, status, created_by, created_at) VALUES"
                 " (?,?,?,?,?,?)", (pid, "x", "autonomous_coding", "running", "admin", "2026-12-04T00:00:00"))
    with pytest.raises(ValueError, match="agent is working"):
        f.git.commit(pid, "During a task", "dev1")


def test_teamcity_client():
    from aai.integrations import ci

    def app(req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer tok"
        if req.url.path == "/app/rest/server":
            return httpx.Response(200, json={"version": "2024.12"})
        if req.url.path == "/app/rest/builds":
            return httpx.Response(200, json={"build": [{"id": 7, "number": "41", "status": "SUCCESS",
                                                        "state": "finished"}]})
        if req.url.path == "/app/rest/buildQueue":
            assert json.loads(req.content)["buildType"]["id"] == "Fleet_Build"
            return httpx.Response(200, json={"id": 8, "state": "queued"})
        if req.url.path == "/app/rest/builds/id:8":
            return httpx.Response(200, json={"id": 8, "buildTypeId": "Fleet_Build", "status": "FAILURE",
                                             "state": "finished", "number": "42"})
        if req.url.path == "/downloadBuildLog.html":
            return httpx.Response(200, text="compile error password=abc123")
        return httpx.Response(404)
    cfg = ci.validate_ci({"type": "teamcity", "url": "https://tc.company.local", "build_types": ["Fleet_Build"],
                          "allow_trigger": True})
    c = ci.CIClient(cfg, "tok", transport=httpx.MockTransport(app))
    assert "2024.12" in c.test()
    assert c.jobs()[0]["result"] == "SUCCESS"
    assert c.trigger("Fleet_Build", {"env": "test"})["build"] == 8
    with pytest.raises(PermissionError):
        c.trigger("Other", {})
    st = c.status("Fleet_Build", 8)
    assert st["result"] == "FAILURE" and not st["building"]
    assert "abc123" not in c.log("Fleet_Build", 8)


def test_catalogue_and_dependencies(factory):
    f = factory
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin", technology={"label": "Java 17"})
    apps = f.app_catalog.list(None)
    fleet = next(a for a in apps if a["project_id"] == pid)
    assert fleet["data"]["technology"] == "Java 17" and fleet["measured"]["business_rules"] == 0
    hr = f.app_catalog.upsert(name="HR Payroll", data={"business_owner": "HR", "technology": "CA Plex"}, actor="tl")
    assert "not recorded" in hr["measured"]["note"]
    with pytest.raises(ValueError, match="evidence"):
        f.app_catalog.add_dependency(fleet["id"], hr["id"], kind="api", description="driver salary", evidence="",
                                     actor="tl", verified=True)
    f.app_catalog.add_dependency(fleet["id"], hr["id"], kind="api", description="driver salary", evidence="",
                                 actor="tl")
    view = f.app_catalog.enterprise_view(None)
    assert view["edges"][0]["verified"] is False
    assert f.app_catalog.enterprise_view([pid])["edges"] == []  # HR is outside this user's projects
    with pytest.raises(ValueError, match="credentials"):
        f.app_catalog.upsert(name="X1", data={"repository": "https://u:p@tfs/x"}, actor="tl")


def test_knowledge_graph_verified_and_inferred(factory, fake_server):
    f = factory
    o = f.orchestrator
    pid = o.create_project(name="Fleet", created_by="admin", automation_mode="fully_automatic")
    ws = o.workspace(pid)
    (ws / "trips").mkdir(parents=True)
    (ws / "trips" / "eligibility.py").write_text("class Eligibility:\n    def medical_ok(self):\n        return True\n")
    (ws / "trips" / "create_trip.py").write_text("from trips.eligibility import Eligibility\n\ndef create():\n    pass\n")
    f.knowledge.index(pid, ws)
    f.db.execute("INSERT INTO business_rules (project_id, rule_key, name, description, source, status, created_by,"
                 " created_at) VALUES (?,?,?,?,?,?,?,?)", (pid, "BR-7", "Medical eligibility", "Driver needs a valid"
                                                           " medical", "trips/eligibility.py line 2", "approved", "ba",
                                                           "2026-12-01"))
    fake_server.replies = [act("write_file", path="trips/report.py", content="x = 1\n"), act("finish", summary="ok")]
    tid = o.create_task(project_id=pid, title="Report", agent_id="backend_development", created_by="admin")
    o.run_once()
    g = f.graph.build(pid)
    edges = {(e["from"], e["rel"], e["to"]): e for e in g["edges"]}
    assert edges[("file:trips/create_trip.py", "imports", "file:trips/eligibility.py")]["verified"] is False
    assert edges[(f"task:{tid}", "changed", "file:trips/report.py")]["verified"] is True
    assert edges[("rule:BR-7", "implemented_in", "file:trips/eligibility.py")]["verified"] is False
    imp = f.graph.impact(pid, "trips/eligibility.py")
    labels = {a["label"] for a in imp["affected"]}
    assert {"trips/create_trip.py", "BR-7 Medical eligibility", "Eligibility"} <= labels
    assert any(not a["verified"] for a in imp["affected"])
    from aai.harness.policy import Policy
    from aai.harness.tools import ToolContext
    spec = f.catalog.spec("change_impact")
    ctx = ToolContext(Policy(ws, spec.tools, read_only=spec.read_only), task_id=1, project_id=pid, services=o.services)
    r = f.registry.execute(ctx, "graph_impact", {"item": "BR-7"})
    assert r.ok and "eligibility.py" in r.output


@needs_git
def test_enterprise_api(factory):
    from fastapi.testclient import TestClient

    from aai.web.server import create_app
    from test_api import login
    f = factory
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin")
    other = f.orchestrator.create_project(name="Other", created_by="admin")
    ws = f.orchestrator.workspace(pid)
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "docs" / "aai").mkdir(parents=True)
    (ws / "docs" / "aai" / "REQUIREMENTS.md").write_text("# Requirements\nDrivers need a valid medical.\n")
    f.users.create("dev1", "Dev3loper!2026", roles=["developer"], projects=[pid])
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "dev1", "Dev3loper!2026")
        assert c.post(f"/api/projects/{pid}/git/init").json()["repo"]
        assert c.post(f"/api/projects/{other}/git/init").status_code == 403
        assert c.post(f"/api/projects/{pid}/git/push", json={"branch": "main"}).status_code == 403
        assert c.get(f"/api/projects/{pid}/git").json()["branch"] == "main"
        docs = c.get(f"/api/projects/{pid}/stage/requirements").json()
        assert docs["documents"][0]["path"] == "docs/aai/REQUIREMENTS.md"
        assert c.get(f"/api/projects/{pid}/stage/nope").status_code == 400
        apps = c.get("/api/applications").json()["apps"]
        assert [a["name"] for a in apps] == ["Fleet"]
        assert c.post("/api/applications", json={"name": "Outside"}).status_code == 403
        assert c.get(f"/api/projects/{pid}/graph").status_code == 200
        assert c.get("/api/cicd").json()["servers"] == []
