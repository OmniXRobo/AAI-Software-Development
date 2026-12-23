"""The application foundation AAI writes for a scaffolded Spring Boot project (aai/harness/java_app.py)."""
import json
import subprocess
from pathlib import Path

from aai.harness import java_app, java_scaffold as js, maven_pom
from aai.quality import evidence


def _project(tmp_path: Path) -> Path:
    ws = tmp_path
    (ws / "pom.xml").write_text(maven_pom.template("com.example", "bus-trip-webapp", "3.5.16"))
    (ws / "docs/aai/mockups").mkdir(parents=True)
    (ws / "docs/aai/mockups/driver-list.html").write_text(
        '<html><head><script src="help/f1-help.js"></script></head><body><h1>Drivers</h1></body></html>')
    (ws / "docs/aai/mockups/driver-list-ar.html").write_text("<html><body>ar</body></html>")
    (ws / "docs/aai/user_stories.json").write_text(json.dumps([
        {"id": "US-1", "as_a": "dispatcher", "title": "Register drivers"},
        {"id": "US-2", "as_a": "Fleet Manager", "title": "See drivers"},
        {"id": "US-3", "as_a": "system", "title": "Archive"}]))
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps([
        {"id": "driver-create", "status": "done", "stories": ["US-1"]},
        {"id": "driver-list", "status": "done", "stories": ["US-2"]},
        {"id": "trip-archive", "status": "done", "stories": ["US-3"]}]))
    base = "com.example.bustripwebapp"
    fields = [{"name": "name", "type": "String", "required": True, "max_length": 40},
              {"name": "hired", "type": "LocalDate", "required": False, "max_length": None}]
    for item in ("driver-create", "driver-list", "trip-archive"):
        sh = {**js.shape(item), "item": item}
        for rel, text in js.files_for(base, sh, fields, "jakarta").items():
            (ws / rel).parent.mkdir(parents=True, exist_ok=True)
            (ws / rel).write_text(text)
    return ws


def test_roles_come_from_the_stories_and_admin_is_always_one(tmp_path):
    ws = _project(tmp_path)
    assert java_app.roles(ws) == ["dispatcher", "fleet_manager", "admin"]


def test_each_endpoint_gets_the_roles_of_its_items_stories(tmp_path):
    ws = _project(tmp_path)
    eps = {e["item"]: e for e in java_app.endpoints(ws)}
    assert (eps["driver-create"]["method"], eps["driver-create"]["path"]) == ("POST", "/api/drivers")
    assert eps["driver-create"]["roles"] == ["admin", "dispatcher"]
    assert eps["driver-create"]["body"] == {"name": "Sample", "hired": "2030-01-15"}
    assert eps["driver-list"]["roles"] == ["admin", "fleet_manager"]
    assert eps["trip-archive"]["roles"] == ["admin", "dispatcher", "fleet_manager"]  # a system story: every role


def test_the_foundation_writes_security_pages_rules_and_run_config(tmp_path):
    ws = _project(tmp_path)
    made = java_app.foundation(ws)
    assert made["screens"] == ["driver-list"] and made["endpoints"] == 3
    pom = (ws / "pom.xml").read_text()
    assert "spring-boot-starter-security" in pom and "<finalName>app</finalName>" in pom
    cfg = (ws / "src/main/java/com/example/bustripwebapp/config/SecurityConfig.java").read_text()
    assert '.requestMatchers(HttpMethod.POST, "/api/drivers").hasAnyRole("ADMIN", "DISPATCHER")' in cfg
    assert "AAI_TEST_USERS:false" in cfg and 'withUsername("fleet_manager.test")' in cfg
    page = (ws / "src/main/resources/static/screens/driver-list.html").read_text(encoding="utf-8")
    assert 'data-help-id="driver-list"' in page and "f1-help.js" not in page
    assert not (ws / "src/main/resources/static/screens/driver-list-ar.html").exists()
    run = json.loads((ws / "docs/aai/run.json").read_text())
    from aai.pipeline.artifacts import validate_run_config
    assert validate_run_config(json.dumps(run)) == []
    assert run["env"]["AAI_TEST_USERS"] == "true" and run["build"][0] == "mvn"
    assert run["env"]["SPRING_DATASOURCE_URL"].startswith("jdbc:h2:mem:")
    assert {u["role"] for u in run["users"]} == {"dispatcher", "fleet_manager", "admin"}
    matrix = json.loads((ws / "docs/aai/access_matrix.json").read_text())
    assert [r["path"] for r in matrix] == ["/api/drivers", "/api/drivers", "/api/trips/{id}/archive"]
    java_app.foundation(ws)  # again: same files, nothing doubled
    assert (ws / "pom.xml").read_text().count("spring-boot-starter-security") == 1


def test_a_security_config_written_by_someone_else_is_kept(tmp_path):
    ws = _project(tmp_path)
    own = ws / "src/main/java/com/example/bustripwebapp/config/SecurityConfig.java"
    own.parent.mkdir(parents=True, exist_ok=True)
    own.write_text("package com.example.bustripwebapp.config;\npublic class SecurityConfig {}\n")
    java_app.foundation(ws)
    assert own.read_text().startswith("package com.example.bustripwebapp.config;\npublic class SecurityConfig {}")


def test_maven_test_results_are_read_per_test_file(tmp_path, monkeypatch):
    reports = tmp_path / "target/surefire-reports"
    reports.mkdir(parents=True)
    (reports / "TEST-com.example.app.service.ACreateServiceTest.xml").write_text(
        '<testsuite><testcase classname="com.example.app.service.ACreateServiceTest" name="a"/>'
        '<testcase classname="com.example.app.service.ACreateServiceTest" name="b"><failure/></testcase></testsuite>')
    monkeypatch.setattr(evidence.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "BUILD FAILURE"))
    r = evidence.run_java_tests(tmp_path)
    assert r["ran"] and r["exit_code"] == 1
    assert r["files"] == {"src/test/java/com/example/app/service/ACreateServiceTest.java":
                          {"passed": 1, "failed": 1, "skipped": 0}}


def test_run_json_form_must_be_a_boolean_with_field_names():
    from aai.pipeline.artifacts import validate_run_config
    base = {"start": ["java", "-jar", "target/app.jar", "--server.port={port}"],
            "users": [{"role": "admin", "username": "a", "password": "p"}]}
    # #57: "form": "username, password" was accepted.
    bad = validate_run_config(json.dumps({**base, "login": {"path": "/login", "form": "username, password"}}))
    assert any("login.form" in p for p in bad)
    bad = validate_run_config(json.dumps({**base, "login": {"path": "/login", "form": True}}))
    assert any("username_field" in p for p in bad)
    ok = {"path": "/login", "form": True, "username_field": "username", "password_field": "password"}
    assert validate_run_config(json.dumps({**base, "login": ok})) == []


def test_the_model_cannot_overwrite_the_run_json_aai_wrote(tmp_path):
    from aai.harness.policy import Policy
    from aai.harness.tools import ToolContext
    from aai.pipeline.artifacts import _save
    ws = _project(tmp_path)
    java_app.foundation(ws)
    before = (ws / "docs/aai/run.json").read_text()
    ctx = ToolContext(Policy(ws, {"save_artifact"}), task_id=1, services={})
    r = _save(ctx, {"kind": "run_config", "content": json.dumps({"start": ["java", "-jar", "x.jar", "{port}"]})})
    assert not r.ok and "written by AAI" in r.output
    assert (ws / "docs/aai/run.json").read_text() == before


def test_a_whole_app_recovery_with_a_passing_build_writes_the_foundation_and_stops(tmp_path, monkeypatch):
    from aai.harness import java_scaffold
    from aai.harness.loop import AgentRunner
    ws = _project(tmp_path)
    # #57 had written its own run.json with a jar and accounts the app does not have: AAI replaces it.
    (ws / "docs/aai").mkdir(parents=True, exist_ok=True)
    (ws / "docs/aai/run.json").write_text(json.dumps({"start": ["java", "-jar", "target/bustripwebapp.jar"]}))
    monkeypatch.setattr(java_scaffold, "open_items", lambda w: [])
    events = []

    class H:
        def emit(self, kind, data): events.append(kind)
        def checkpoint(self, step, state): pass

    class Ctx:
        class policy: workspace = ws

    class Me:
        def _verify(self, ctx, cmds): return [{"argv": ["mvn"], "ok": True, "output": ""}]
    state = {"step": 3, "messages": []}
    r = AgentRunner._foundation_only(Me(), H(), state, Ctx(), {"instructions": "Build the application"}, [["mvn"]])
    assert r is not None and r.status == "succeeded" and "foundation" in r.summary
    run = json.loads((ws / "docs/aai/run.json").read_text())
    assert run["start"][2] == "target/app.jar" and run["written_by"] == java_app.SECURITY_MARK
    assert "scaffold_foundation" in events
    # an item task, or a build that still fails, goes on to the model as before
    item = {"instructions": "THIS TASK: build only plan item trip-list (Trip list)."}
    assert AgentRunner._foundation_only(Me(), H(), state, Ctx(), item, [["mvn"]]) is None

    class Failing(Me):
        def _verify(self, ctx, cmds): return [{"argv": ["mvn"], "ok": False, "output": "error"}]
    assert AgentRunner._foundation_only(Failing(), H(), state, Ctx(), {"instructions": "x"}, [["mvn"]]) is None
    # fix v20: a tester's defect sent the work back: the foundation is written, then the model fixes the defect
    state = {"step": 3, "messages": []}
    task = {"instructions": "Build the application\n\nFAILURES TO FIX FROM LATER STAGES (most recent last):\n"
                            "- [manual_testing] Manual testing by qa found: the trip list is empty after saving"}
    assert AgentRunner._foundation_only(Me(), H(), state, Ctx(), task, [["mvn"]]) is None
    assert "the trip list is empty after saving" in state["messages"][-1]["content"]


def test_the_browser_check_falls_back_to_edge_when_playwrights_chromium_is_missing(monkeypatch):
    # Found on the intranet PC: Playwright for Python without its Chromium download; Windows has Edge.
    tried = []

    class Chromium:
        def launch(self, **kw):
            tried.append(kw)
            if kw.get("channel") != "msedge":
                raise RuntimeError("BrowserType.launch: Executable doesn't exist at C:\\\\...\\\\chrome-headless-shell.exe")
            return "edge"
    monkeypatch.delenv("AAI_BROWSER", raising=False)
    assert evidence._launch(Chromium()) == ("edge", "Microsoft Edge")
    assert tried[0] == {"headless": True} and tried[1] == {"headless": True, "channel": "msedge"}

    class Nothing:
        def launch(self, **kw):
            raise RuntimeError("missing")
    try:
        evidence._launch(Nothing())
        raise AssertionError("expected a failure")
    except RuntimeError as e:
        assert "Microsoft Edge: missing" in str(e)


def test_a_favicon_is_served_and_its_404_is_not_an_application_error(tmp_path):
    # Found on the intranet PC with fix v15: Edge asked for /favicon.ico, and its 404 failed the verification.
    ws = _project(tmp_path)
    java_app.foundation(ws)
    assert (ws / "src/main/resources/static/favicon.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"
    assert evidence._favicon("404 http://127.0.0.1:5000/favicon.ico")
    assert not evidence._favicon("404 http://127.0.0.1:5000/api/trips")
    assert evidence._console("Failed to load resource: the server responded with a status of 404 ()",
                             "http://127.0.0.1:5000/favicon.ico").endswith("(http://127.0.0.1:5000/favicon.ico)")
    assert evidence._favicon(evidence._console("Failed to load resource: 404", "http://h/favicon.ico").rstrip(")"))
