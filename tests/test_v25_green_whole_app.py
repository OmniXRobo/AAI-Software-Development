"""fix v25: #68 on the intranet PC started from a passing build with every plan item done. Its finish at step 1 was
refused (no tool used yet), an old code-review finding about SecurityConfig.java kept the task open, and the model
tried to edit that file (which AAI writes) until its steps ran out. Now a whole-app task with a passing build and no
work the model may do finishes by itself, and idle or refused steps end it sooner on the passing build."""
import sys
from pathlib import Path

from aai.harness import java_app, loop
from aai.harness.loop import AgentRunner, AgentSpec, NullHooks, _only_owned
from aai.harness.policy import Policy
from aai.harness.tools import ToolContext, builtin_registry
from aai.llm.gateway import Gateway
from conftest import act, llm_config

from tests.test_java_app import _project

PY = Path(sys.executable).name
TOOLS = {"list_files", "read_file", "write_file", "edit_file", "search_code", "run_command", "finish"}
SEC = "src/main/java/com/example/bustripwebapp/config/SecurityConfig.java"
REVIEW = ("Build the application (Independent code review sent it back)\n\nFAILURES TO FIX FROM LATER STAGES (most"
          " recent last):\n- [code_review] Task #66 failed: config/SecurityConfig.java: passwords should be encoded\n"
          "  with BCrypt in SecurityConfig.java\n\nTHIS TASK: every plan item is marked done.")


class Hooks(NullHooks):
    def __init__(self):
        self.events = []

    def emit(self, kind, data):
        self.events.append(kind)


def _run(ws, replies, text, server):
    server.replies = replies
    runner = AgentRunner(Gateway(llm_config(), transports={"ep1": server.transport()}), builtin_registry())
    agent = AgentSpec(id="autonomous_coding", name="Dev", instructions="Do it.", tools=set(TOOLS), max_steps=40)
    ctx = ToolContext(Policy(ws, set(TOOLS), {PY}, 60, 20000), task_id=68)
    hooks = Hooks()
    task = {"id": 68, "title": "Build the application", "instructions": text,
            "verify_commands": [[PY, "-c", "print('BUILD SUCCESS')"]]}
    return runner.run(agent, task, ctx, hooks), hooks


def _app(tmp_path):
    ws = _project(tmp_path)
    java_app.foundation(ws)
    assert (ws / SEC).is_file()
    return ws


def test_findings_only_about_aai_files_are_not_work_for_the_model(tmp_path):
    ws = _app(tmp_path)
    assert _only_owned(ws, REVIEW)
    svc = REVIEW.replace("THIS TASK", "- [code_review] DriverCreateService.java misses a check\n\nTHIS TASK")
    assert not _only_owned(ws, svc)
    assert not _only_owned(ws, "- [code_review] the code has no comments\n")
    assert not _only_owned(ws, "Build the application")


def test_a_green_whole_app_task_with_only_aai_file_findings_finishes_without_the_model(tmp_path, fake_server, monkeypatch):
    from aai.harness import java_scaffold
    monkeypatch.setattr(java_scaffold, "open_items", lambda w: [])
    ws = _app(tmp_path)
    r, hooks = _run(ws, lambda body: act("edit_file", path=SEC, old_text="x", new_text="y"), REVIEW, fake_server)
    assert r.status == "succeeded" and "only about files AAI writes itself" in r.summary
    assert "SecurityConfig.java" in r.summary and "scaffold_foundation" in hooks.events
    assert not [x for x in fake_server.requests if "chat" in x["path"]]


def test_a_correct_finish_at_step_1_is_accepted_when_the_build_passes(tmp_path, fake_server, monkeypatch):
    from aai.harness import java_scaffold
    monkeypatch.setattr(java_scaffold, "open_items", lambda w: [])
    ws = _app(tmp_path)
    text = REVIEW.replace("THIS TASK", "- [code_review] DriverCreateService.java misses a check\n\nTHIS TASK")
    r, hooks = _run(ws, lambda body: act("finish", summary="The build passes."), text, fake_server)
    assert r.status == "succeeded" and "early_finish_refused" not in hooks.events and r.steps == 1


def test_refused_edits_to_aai_files_end_the_task_on_the_passing_build(tmp_path, fake_server, monkeypatch):
    from aai.harness import java_scaffold
    monkeypatch.setattr(java_scaffold, "open_items", lambda w: [])
    ws = _app(tmp_path)
    before = (ws / SEC).read_text()
    text = REVIEW.replace("THIS TASK", "- [code_review] DriverCreateService.java misses a check\n\nTHIS TASK")
    n = iter(range(100))
    r, hooks = _run(ws, lambda body: act("edit_file", path=SEC, old_text="BCryptPasswordEncoder()",
                                         new_text=f"BCryptPasswordEncoder() // {next(n)}"), text, fake_server)
    assert r.status == "succeeded" and r.steps == loop.OWNED_REFUSALS and "Stopped" in r.summary
    assert "verification passes" in r.summary and (ws / SEC).read_text() == before


def test_idle_steps_end_a_green_whole_app_task_early(tmp_path, fake_server, monkeypatch):
    from aai.harness import java_scaffold
    monkeypatch.setattr(java_scaffold, "open_items", lambda w: [])
    ws = _app(tmp_path)
    text = REVIEW.replace("THIS TASK", "- [code_review] DriverCreateService.java misses a check\n\nTHIS TASK")
    files = [str(p.relative_to(ws).as_posix()) for p in sorted(ws.rglob("*.java"))] * 3
    it = iter(files)
    r, hooks = _run(ws, lambda body: act("read_file", path=next(it)), text, fake_server)
    assert r.status == "succeeded" and "No progress" in r.summary and r.steps == loop.IDLE_GREEN_STEPS


def test_a_testers_defect_still_goes_to_the_model_with_the_usual_limits(tmp_path, fake_server, monkeypatch):
    from aai.harness import java_scaffold
    monkeypatch.setattr(java_scaffold, "open_items", lambda w: [])
    ws = _app(tmp_path)
    text = REVIEW + "\n- [manual_testing] Manual testing by qa found: the driver list is empty after saving"
    r, hooks = _run(ws, lambda body: act("finish", summary="done"), text, fake_server)
    assert "early_finish_refused" in hooks.events  # it must look at the defect first
