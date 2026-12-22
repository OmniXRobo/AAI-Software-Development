"""Scaffold-then-fill for Spring Boot plan items (found on the intranet PC: the local model saved one real source file
in 110 steps of task #39). The templates themselves are built with real Maven by the check in the PR; here the
pieces and the flow are tested without Maven."""
import json
import sys
from pathlib import Path

from aai.harness import java_scaffold as js
from aai.harness import maven_pom
from aai.harness.tools import ToolResult
from conftest import act

PY = Path(sys.executable).name


def test_item_ids_give_entity_feature_and_kind():
    assert js.shape("trip-details") | {} == {"entity": "Trip", "feature": "TripDetails", "kind": "details",
                                            "status": "", "verb": "details", "plural": "trips"}
    assert js.shape("trip-list-screen")["feature"] == "TripList"
    r = js.shape("bus-booking-reject")
    assert (r["entity"], r["kind"], r["status"], r["verb"]) == ("BusBooking", "transition", "REJECTED", "reject")
    assert js.shape("trip-request-create")["entity"] == "TripRequest"
    assert js.item_from_task("x\n\nTHIS TASK: build only plan item trip-details (Trip Details Screen). The plan") == \
        ("trip-details", "Trip Details Screen")


def test_fields_from_the_model_are_checked():
    fields = js.clean_fields([{"name": "title", "type": "string", "required": True, "max_length": 120},
                              {"name": "class", "type": "String"}, {"name": "Seats", "type": "int"},
                              {"name": "x y", "type": "String"}, {"name": "when", "type": "Instant"},
                              {"name": "title", "type": "String"}, {"name": "id", "type": "Long"}])
    assert fields == [{"name": "title", "type": "String", "required": True, "max_length": 120},
                      {"name": "seats", "type": "Integer", "required": False, "max_length": None}]


def test_rules_from_the_model_are_only_checks_on_getters():
    fields = [{"name": "seats", "type": "Integer", "required": False, "max_length": None}]
    ok = 'if (trip.getSeats() != null && trip.getSeats() < 1) {\n    problems.add("at least 1 seat for a trip");\n}'
    assert "problems.add" in js.clean_rules(ok, "trip", fields)
    for bad in ('Runtime.getRuntime().exec("x");', 'if (trip.getPrice() == null) { problems.add("x"); }',
                'for (int i = 0; i < 3; i++) { problems.add("x"); }', 'trip.setSeats(1);',
                'if (true) { return problems; }', 'import java.io.File;'):
        assert js.clean_rules(bad, "trip", fields) == "", bad


def test_maven_output_names_the_files_to_move_aside(tmp_path):
    for rel in ("src/test/java/com/example/bus/TripDetailsTest.java", "src/main/java/com/example/bus/X.java"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("class X {}")
    out = ("[ERROR] C:\\Users\\u\\AAI\\home\\workspaces\\project-2\\src\\test\\java\\com\\example\\bus\\TripDetailsTest.java:[12,5]"
           " cannot find symbol\n[ERROR] /w/src/main/java/com/example/bus/X.java:[3,1] class, interface expected\n"
           "[ERROR] Tests run: 2, Failures: 1, Errors: 0, Skipped: 0, Time elapsed: 0.1 s <<< FAILURE! -- in"
           " com.example.bus.TripDetailsTest\n")
    assert js.compile_errors(out, tmp_path) == ["src/test/java/com/example/bus/TripDetailsTest.java",
                                                "src/main/java/com/example/bus/X.java"]
    assert js.failing_tests(out, tmp_path) == ["src/test/java/com/example/bus/TripDetailsTest.java"]
    moved = js.quarantine(tmp_path, ["src/main/java/com/example/bus/X.java"], 39)
    assert moved and (tmp_path / "docs/aai/quarantine/task-39/src/main/java/com/example/bus/X.java").is_file()


def test_package_and_dependencies_come_from_the_pom(tmp_path):
    (tmp_path / "pom.xml").write_text(maven_pom.template("com.example", "bus-trip-webapp", "3.5.16")
                                      .replace("<artifactId>h2</artifactId>", "<artifactId>hsqldb</artifactId>"))
    assert js.base_package(tmp_path) == "com.example.bustripwebapp"
    assert js.ensure_dependencies(tmp_path) == ["h2"]
    assert js.ensure_dependencies(tmp_path) == []
    assert js.persistence(tmp_path) == "jakarta"


def test_every_kind_renders_with_its_tests():
    fields = js.clean_fields([{"name": "title", "type": "String", "required": True, "max_length": 80},
                              {"name": "departureDate", "type": "LocalDate", "required": True}])
    for item in ("trip-create", "trip-list", "trip-details", "trip-edit", "trip-delete", "trip-approve"):
        sh = {**js.shape(item), "item": item}
        files = js.files_for("com.example.bus", sh, fields, "jakarta")
        assert len(files) == 6 and all(js.MARK in t for t in files.values())
        svc = next(t for r, t in files.items() if r.endswith("Service.java") and "/main/" in r)
        assert js.RULES_BEGIN in svc and "title is required" in svc
        assert js.scaffolded_fields(next(t for r, t in files.items() if r.endswith("/model/Trip.java"))) == fields


def _ws(o, pid):
    ws = o.workspace(pid)
    (ws / "pom.xml").write_text(maven_pom.template("com.example", "bus-trip-webapp", "3.5.16"))
    (ws / "docs/aai").mkdir(parents=True, exist_ok=True)
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps([
        {"id": "trip-details", "title": "Trip Details Screen", "status": "todo", "stories": ["US-1"]}]))
    (ws / "docs/aai/user_stories.json").write_text(json.dumps([
        {"id": "US-1", "title": "See a trip", "acceptance_criteria": ["A trip has at least one seat"]}]))
    old = ws / "src/main/java/com/example/bustripwebapp/TripDetailsService.java"
    old.parent.mkdir(parents=True)
    old.write_text("package com.example.bustripwebapp;\npublic class TripDetailsService {}\n")
    return ws


def test_a_spring_boot_item_is_scaffolded_and_done(factory, fake_server, monkeypatch):
    calls = []

    def model(body):
        system = body["messages"][0]["content"]
        calls.append(system[:30])
        if "database entity" in system:
            return json.dumps({"fields": [{"name": "title", "type": "String", "required": True, "max_length": 80},
                                          {"name": "seats", "type": "Integer"}]})
        if "validation checks" in system:
            return json.dumps({"code": 'if (trip.getSeats() != null && trip.getSeats() < 1) {\n'
                                       '  problems.add("a trip needs at least one seat");\n}'})
        return act("finish", summary="should not be reached")
    fake_server.replies = model
    monkeypatch.setattr("aai.harness.tools.run_argv", lambda policy, argv, timeout=None, cwd=".": ToolResult(True, "exit code 0", {"exit_code": 0}))
    o = factory.orchestrator
    pid = o.create_project(name="Bus", created_by="admin", automation_mode="fully_automatic")
    ws = _ws(o, pid)
    svc = "src/main/java/com/example/bustripwebapp/service/TripDetailsService.java"
    tid = o.create_task(project_id=pid, title="Trip details", agent_id="autonomous_coding",
                        instructions="Build it.\n\nTHIS TASK: build only plan item trip-details (Trip Details Screen). Then finish.",
                        verify_commands=[[PY, "-c", f"import pathlib; assert pathlib.Path('{svc}').is_file()"]],
                        created_by="admin")
    status = o.run_once()
    assert status == "succeeded", o.task(tid)["error"]
    assert len(calls) == 1  # fields only: the model wrote no file itself
    # A details service never calls its own check, so its rules go to the create service (java_rules, fix v17).
    assert "AAI rules for" not in (ws / svc).read_text()
    assert (ws / "docs/aai/quarantine").is_dir()  # the model's old root-package TripDetailsService was moved aside
    plan = json.loads((ws / "docs/aai/dev_plan.json").read_text())
    assert plan[0]["status"] == "done" and svc in plan[0]["files"] and plan[0]["tests"]
    kinds = [e["kind"] for e in o.events(tid)]
    assert "scaffold_files" in kinds and "scaffold_quarantine" in kinds


def test_when_verification_fails_the_agent_continues_from_its_output(factory, fake_server, monkeypatch):
    seen = []

    def model(body):
        system = body["messages"][0]["content"]
        if "database entity" in system:
            return json.dumps({"fields": [{"name": "title", "type": "String", "required": True}]})
        if "validation checks" in system:
            return json.dumps({"code": ""})
        seen.extend(m["content"] for m in body["messages"] if m["role"] == "user")
        return act("finish", summary="done")
    fake_server.replies = model
    monkeypatch.setattr("aai.harness.tools.run_argv", lambda policy, argv, timeout=None, cwd=".": ToolResult(True, "exit code 0", {"exit_code": 0}))
    o = factory.orchestrator
    pid = o.create_project(name="Bus", created_by="admin", automation_mode="fully_automatic")
    _ws(o, pid)
    o.create_task(project_id=pid, title="Trip details", agent_id="autonomous_coding",
                  instructions="THIS TASK: build only plan item trip-details (Trip Details Screen). Go.",
                  verify_commands=[[PY, "-c", "raise SystemExit('BUILD FAILURE: cannot find symbol')"]],
                  created_by="admin")
    o.run_once()
    assert any("AAI scaffolded plan item trip-details" in s and "BUILD FAILURE" in s for s in seen)


def test_a_whole_app_task_scaffolds_every_open_item(factory, fake_server, monkeypatch):
    """Found on the intranet PC after fix v10: Retry ran the whole-app task (#27), which names no item, with
    trip-create and trip-list blocked and trip-details 'done' without its files. Each one is scaffolded."""
    def model(body):
        system = body["messages"][0]["content"]
        if "database entity" in system:
            return json.dumps({"fields": [{"name": "title", "type": "String", "required": True}]})
        if "validation checks" in system:
            return json.dumps({"code": ""})
        return act("finish", summary="should not be reached")
    fake_server.replies = model
    monkeypatch.setattr("aai.harness.tools.run_argv", lambda policy, argv, timeout=None, cwd=".": ToolResult(True, "exit code 0", {"exit_code": 0}))
    o = factory.orchestrator
    pid = o.create_project(name="Bus", created_by="admin", automation_mode="fully_automatic")
    ws = _ws(o, pid)
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps([
        {"id": "trip-details", "title": "Trip Details Screen", "status": "done",
         "files": ["src/main/java/com/example/bustripwebapp/controller/TripDetailsController.java"]},
        {"id": "trip-list", "title": "Trip List Screen", "status": "blocked", "blocker": "4 tool errors",
         "depends_on": ["trip-create"]},
        {"id": "trip-create", "title": "Create Trip Screen", "status": "blocked", "blocker": "4 tool errors"},
        {"id": "task-27", "title": "Build the application (plan, compile, test, fix until green)", "status": "doing"}]))
    tid = o.create_task(project_id=pid, title="[Pipeline #1] Build the application", agent_id="autonomous_coding",
                        instructions="Build the application with: Java.", verify_commands=[[PY, "-c", "print(1)"]],
                        created_by="admin")
    assert o.run_once() == "succeeded", o.task(tid)["error"]
    plan = {i["id"]: i for i in json.loads((ws / "docs/aai/dev_plan.json").read_text())}
    assert all(i["status"] == "done" and i["files"] and i["tests"] and not i.get("blocker")
               for k, i in plan.items() if k != "task-27")
    order = [e["data"]["item"] for e in o.events(tid) if e["kind"] == "scaffold_files"]
    assert order == ["trip-details", "trip-create", "trip-list"]  # the stale claim, then dependencies first
    assert (ws / "src/main/java/com/example/bustripwebapp/controller/TripListController.java").is_file()


def test_a_whole_app_task_with_every_item_done_is_left_to_the_agent(tmp_path):
    (tmp_path / "pom.xml").write_text(maven_pom.template("com.example", "app", "3.5.16"))
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "docs/aai/dev_plan.json").write_text("[]")
    assert not js.applies(tmp_path, {"instructions": "Build the application."})


def test_a_dependency_maven_cannot_use_offline_is_removed_from_the_pom(tmp_path):
    """Found on the intranet PC (#46): the model changed com.h2database:h2 into com.microsoft.sqlserver:h2."""
    pom = maven_pom.template("com.example", "bustripwebapp", "3.5.16").replace(
        "<dependencies>", "<dependencies>\n    <dependency>\n      <groupId>com.microsoft.sqlserver</groupId>\n"
        "      <artifactId>h2</artifactId>\n      <scope>runtime</scope>\n    </dependency>\n    <dependency>\n"
        "      <groupId>com.microsoft.sqlserver</groupId>\n      <artifactId>mssql-jdbc</artifactId>\n    </dependency>", 1)
    (tmp_path / "pom.xml").write_text(pom)
    out = ("[ERROR] 'dependencies.dependency.version' for com.microsoft.sqlserver:h2:jar is missing. @ line 19, column 17"
           "\n[ERROR] The build could not read 1 project")
    assert js.drop_broken_dependencies(tmp_path, out) == ["com.microsoft.sqlserver:h2"]
    text = (tmp_path / "pom.xml").read_text()
    assert "<artifactId>mssql-jdbc</artifactId>" in text  # the others stay
    assert "<groupId>com.h2database</groupId>\n      <artifactId>h2</artifactId>" in text  # H2 for the tests again
    assert js.drop_broken_dependencies(tmp_path, "[ERROR] COMPILATION ERROR") == []
    out2 = ("[ERROR] Failed to execute goal on project x: Could not resolve dependencies for project x: The following"
            " artifacts could not be resolved: org.foo:bar:jar:1.2 (absent): Cannot access central in offline mode")
    (tmp_path / "pom.xml").write_text(text.replace("<dependencies>", "<dependencies>\n    <dependency>\n      <groupId>"
                                                   "org.foo</groupId>\n      <artifactId>bar</artifactId>\n"
                                                   "      <version>1.2</version>\n    </dependency>", 1))
    assert js.drop_broken_dependencies(tmp_path, out2) == ["org.foo:bar"]
    assert "org.foo" not in (tmp_path / "pom.xml").read_text()
