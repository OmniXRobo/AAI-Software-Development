"""fix v23: #64 on the intranet PC started from a passing build, rewrote a scaffolded controller so it no longer
compiled, and added four classes beside the scaffold. AAI puts the scaffold back, keeps a passing build, refuses
template edits and new classes, stops repeated refused edits, and Retry starts a fresh whole-app task."""
from pathlib import Path

import aai.harness.loop  # noqa: F401 - binds run_argv before any test patches it
from aai.harness import java_restore, java_scaffold as js
from aai.harness.loop import AgentRunner, RunResult
from aai.harness.policy import Policy
from aai.harness.tools import ToolContext, _edit_file, _write_file

from tests.test_java_app import _project

BASE = "src/main/java/com/example/bustripwebapp"


def _damage(ws: Path) -> None:
    ctl = ws / BASE / "controller/DriverCreateController.java"
    text = ctl.read_text()
    ctl.write_text(text.rstrip()[:-1] + "\n    @GetMapping(\"/{id}\")\n    public Driver get(@PathVariable Long id)"
                   " { return service.get(id); }\n}\n")
    (ws / BASE / "service/TripService.java").write_text("package com.example.bustripwebapp.service;\n"
                                                       "@org.springframework.stereotype.Service\n"
                                                       "public class TripService { boolean ok() { return true; } }\n")
    (ws / "src/test/java/com/example/bustripwebapp/service").mkdir(parents=True, exist_ok=True)
    (ws / "src/test/java/com/example/bustripwebapp/service/TripServiceTest.java").write_text("class TripServiceTest {}\n")


def test_restore_puts_templates_back_keeps_rules_and_moves_extra_classes(tmp_path):
    ws = _project(tmp_path)
    svc = ws / BASE / "service/DriverCreateService.java"
    text = svc.read_text()
    i = text.index(js.RULES_END)
    svc.write_text(text[:i] + "        // AAI rules for US-1\n        if (driver.getName() != null && driver.getName()"
                   ".isEmpty()) {\n            problems.add(\"Name is empty\");\n        }\n" + text[i:])
    test = ws / "src/test/java/com/example/bustripwebapp/service/DriverCreateServiceTest.java"
    tt = test.read_text()
    test.write_text(tt.rstrip()[:-1].rstrip() + "\n\n    // US-1\n    @Test\n    void aConflictingDriverIsRefused1() {\n"
                    "        assertTrue(true);\n    }\n}\n")
    rules_before, test_before = svc.read_text(), test.read_text()
    good = (ws / BASE / "controller/DriverCreateController.java").read_text()
    _damage(ws)
    r = java_restore.restore(ws, 64)
    assert r["restored"] == [f"{BASE}/controller/DriverCreateController.java"]
    assert (ws / BASE / "controller/DriverCreateController.java").read_text() == good
    assert svc.read_text() == rules_before and "Name is empty" in svc.read_text()
    assert test.read_text() == test_before
    assert sorted(r["moved"]) == [f"{BASE}/service/TripService.java",
                                  "src/test/java/com/example/bustripwebapp/service/TripServiceTest.java"]
    assert (ws / "docs/aai/quarantine/task-64-restore" / BASE / "service/TripService.java").is_file()
    # a done item's own file and someone's endpoint are kept
    (ws / BASE / "controller/HelloController.java").write_text("@RestController class HelloController {}\n")
    assert java_restore.restore(ws, 65) == {"restored": [], "moved": []}


class _Hooks:
    def __init__(self):
        self.events = []

    def emit(self, kind, data):
        self.events.append(kind)

    def checkpoint(self, step, state):
        pass


def test_a_task_that_breaks_a_passing_build_gets_it_back_as_not_fixed(tmp_path):
    ws = _project(tmp_path)
    ctx = ToolContext(policy=Policy(workspace=ws, allowed_tools={"write_file"}), task_id=64)

    class Me(AgentRunner):
        def __init__(self):
            pass

        def _verify(self, ctx, cmds):
            ok = "service.get(" not in (ws / BASE / "controller/DriverCreateController.java").read_text()
            return [{"argv": ["mvn"], "ok": ok, "output": "" if ok else "cannot find symbol"}]

    me, hooks = Me(), _Hooks()
    state = {"step": 0, "messages": []}
    me._green_start(hooks, state, ctx, [["mvn"]])
    assert state["green_snapshot"] and "green_snapshot" in hooks.events
    _damage(ws)

    class Agent:
        id = "autonomous_coding"
    failed = RunResult("failed", "", 70, [], error="Step budget of 40 exhausted. Verification fails", state=state)
    r = me._keep_green(Agent(), ctx, hooks, failed)
    assert r.status == "succeeded" and r.summary.startswith("NOT FIXED") and "restored_green" in hooks.events
    assert "service.get(" not in (ws / BASE / "controller/DriverCreateController.java").read_text()
    assert not (ws / BASE / "service/TripService.java").exists()
    assert (ws / "docs/aai/quarantine/task-64/attempt" / BASE / "service/TripService.java").is_file()


def test_a_task_that_starts_broken_is_restored_first(tmp_path):
    ws = _project(tmp_path)
    _damage(ws)
    ctx = ToolContext(policy=Policy(workspace=ws, allowed_tools={"write_file"}), task_id=66)

    class Me(AgentRunner):
        def __init__(self):
            pass

        def _verify(self, ctx, cmds):
            ok = "service.get(" not in (ws / BASE / "controller/DriverCreateController.java").read_text()
            return [{"argv": ["mvn"], "ok": ok, "output": ""}]

    hooks, state = _Hooks(), {"step": 0, "messages": []}
    Me()._green_start(hooks, state, ctx, [["mvn"]])
    assert "scaffold_restored" in hooks.events and state["green_snapshot"]
    assert "The build and tests pass now" in state["restore_note"] and "TripService.java" in state["restore_note"]


def test_the_model_changes_services_and_tests_not_templates_or_new_classes(tmp_path):
    ws = _project(tmp_path)
    ctx = ToolContext(policy=Policy(workspace=ws, allowed_tools={"write_file", "edit_file"}))
    r = _edit_file(ctx, {"path": f"{BASE}/controller/DriverCreateController.java", "old_text": "@RestController",
                         "new_text": "@RestController // x"})
    assert not r.ok and "fixed template" in r.output and r.data["blocked"] == "aai_owned"
    r = _write_file(ctx, {"path": f"{BASE}/service/TripService.java", "content": "package x;\nclass TripService {}\n"})
    assert not r.ok and "no new class" in r.output
    r = _edit_file(ctx, {"path": f"{BASE}/service/DriverCreateService.java", "old_text": js.RULES_END,
                         "new_text": "        // checked\n" + js.RULES_END})
    assert r.ok


def test_a_restored_build_does_not_count_as_code_changed():
    from aai.pipeline.engine import PipelineEngine

    class Orch:
        def events(self, tid):
            return [{"kind": "observation", "data": {"ok": True, "tool": "write_file", "data": {"changed": True}}},
                    {"kind": "restored_green", "data": {}}]

    class Me:
        orch = Orch()
    assert PipelineEngine._wrote_code(Me(), 64) is False
