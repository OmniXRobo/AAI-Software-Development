"""save_artifact: documents written in several calls (small local models), found in the Bus Trip acceptance test."""
import json

from aai.harness.policy import Policy
from aai.harness.tools import ToolContext
from aai.pipeline.artifacts import _save


def _ctx(tmp_path):
    return ToolContext(Policy(tmp_path, {"save_artifact"}, set(), 60, 10000), task_id=1, project_id=1, services={})


def test_markdown_append_keeps_earlier_sections(tmp_path):
    ctx = _ctx(tmp_path)
    r1 = _save(ctx, {"kind": "requirements", "content": "# Purpose\n\nManage bus trips from creation to closure."})
    r2 = _save(ctx, {"kind": "requirements", "content": "## Roles\n\nTrip Creator, Trip Approver, Trip Authorizer.",
                     "mode": "append"})
    assert r1.ok and r2.ok and "appended" in r2.output
    text = (tmp_path / "docs/aai/REQUIREMENTS.md").read_text()
    assert "# Purpose" in text and "## Roles" in text


def test_replace_says_it_replaced(tmp_path):
    ctx = _ctx(tmp_path)
    _save(ctx, {"kind": "requirements", "content": "# Purpose\n\nManage bus trips from creation to closure."})
    r = _save(ctx, {"kind": "requirements", "content": "# Workflow\n\nDraft, submitted, approved, authorized."})
    assert r.ok and "REPLACED" in r.output


def test_json_append_merges_items_by_id(tmp_path):
    ctx = _ctx(tmp_path)
    plan = [{"id": "P1", "title": "Trip screen", "status": "todo"}]
    assert _save(ctx, {"kind": "dev_plan", "content": json.dumps(plan)}).ok
    (tmp_path / "app.py").write_text("def trips(db):\n    rows = db.query('select * from trips')\n    return [dict(r) for r in rows]\n")
    more = [{"id": "P1", "title": "Trip screen", "status": "done", "files": ["app.py"]}, {"id": "P2", "title": "Approval", "status": "todo"}]
    assert _save(ctx, {"kind": "dev_plan", "content": json.dumps(more), "mode": "append"}).ok
    data = json.loads((tmp_path / "docs/aai/dev_plan.json").read_text())
    assert [(i["id"], i["status"]) for i in data] == [("P1", "done"), ("P2", "todo")]


def test_restart_note_reaches_a_non_development_stage():
    from aai.pipeline.engine import TEMPLATES, PipelineEngine
    d = next(s for s in TEMPLATES["enterprise_application"] if s["key"] == "requirements")
    p = {"template": "enterprise_application",
         "context": {"request": "Bus trips", "fix_notes": [{"stage": "requirements", "detail": "po: only one section"}]}}
    eng = PipelineEngine.__new__(PipelineEngine)
    eng._design_brief = lambda p: ""
    text = eng._fmt(p, d)
    assert "REVIEWER FEEDBACK" in text and "only one section" in text


def test_development_gets_only_notes_from_itself_and_later_stages():
    # Found in the Bus Trip acceptance test: development was handed the notes meant for test design and UI/UX.
    from aai.pipeline.engine import TEMPLATES, PipelineEngine
    d = next(s for s in TEMPLATES["enterprise_application"] if s["key"] == "development")
    p = {"template": "enterprise_application", "context": {"request": "Bus trips", "fix_notes": [
        {"stage": "ui_ux", "detail": "po: save one mock-up per action"},
        {"stage": "security_scan", "detail": "hard-coded secret in settings.py"}]}}
    eng = PipelineEngine.__new__(PipelineEngine)
    eng._design_brief = lambda p: ""
    text = eng._fmt(p, d)
    assert "hard-coded secret" in text and "mock-up per action" not in text


def test_append_refuses_reused_story_ids(tmp_path):
    ctx = _ctx(tmp_path)
    story = {"id": "US-001", "epic": "Trips", "feature": "Create", "title": "Create trip", "as_a": "creator",
             "i_want": "to create a trip", "so_that": "it can be approved", "acceptance_criteria": ["saved"]}
    assert _save(ctx, {"kind": "user_stories", "content": json.dumps([story])}).ok
    r = _save(ctx, {"kind": "user_stories", "content": json.dumps([{**story, "title": "Other"}]), "mode": "append"})
    assert not r.ok and "US-001" in r.output
    assert json.loads((tmp_path / "docs/aai/user_stories.json").read_text())[0]["title"] == "Create trip"


def test_replace_that_drops_items_needs_confirmation(tmp_path):
    ctx = _ctx(tmp_path)
    s1 = {"id": "US-001", "epic": "Trips", "feature": "Create", "title": "Create trip", "as_a": "creator",
          "i_want": "to create a trip", "so_that": "it can be approved", "acceptance_criteria": ["saved"]}
    s2 = {**s1, "id": "US-002", "title": "Approve trip"}
    assert _save(ctx, {"kind": "user_stories", "content": json.dumps([s1])}).ok
    r = _save(ctx, {"kind": "user_stories", "content": json.dumps([s2])})
    assert not r.ok and "US-001" in r.output
    assert _save(ctx, {"kind": "user_stories", "content": json.dumps([s2]), "remove_ids": ["US-001"]}).ok


def test_list_files_understands_path_globs(tmp_path):
    from aai.harness.tools import _list_files
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "docs/aai/user_stories.json").write_text("[]")
    ctx = ToolContext(Policy(tmp_path, {"list_files"}, set(), 60, 10000), task_id=1, project_id=1, services={})
    for pat in ("**/*", "**/*.json", "docs/aai/*.json", "*.json"):
        assert "docs/aai/user_stories.json" in _list_files(ctx, {"path": ".", "pattern": pat}).output, pat


def test_business_rule_tool_refuses_documents(tmp_path):
    from aai.harness.tools import _propose_business_rule
    ctx = ToolContext(Policy(tmp_path, set(), set(), 60, 10000), task_id=1, project_id=1,
                      services={"knowledge": object()})
    r = _propose_business_rule(ctx, {"rule_key": "user_stories", "name": "Stories", "description": "all stories"})
    assert not r.ok and "save_artifact" in r.output
    r = _propose_business_rule(ctx, {"rule_key": "BR-1", "name": "x", "description": "y", "details": {"a": "z" * 4000}})
    assert not r.ok


def test_json_with_one_closing_bracket_too_many_is_accepted(tmp_path):
    ctx = _ctx(tmp_path)
    plan = json.dumps([{"id": "P1", "title": "Trip screen", "status": "todo"}]) + "}"
    assert _save(ctx, {"kind": "dev_plan", "content": plan}).ok
    assert not _save(ctx, {"kind": "dev_plan", "content": plan[:-1] + " trailing words", "mode": "replace"}).ok


def test_a_flag_alone_does_not_delete_items(tmp_path):
    ctx = _ctx(tmp_path)
    s1 = {"id": "US-001", "epic": "Trips", "feature": "Create", "title": "Create trip", "as_a": "creator",
          "i_want": "to create a trip", "so_that": "it can be approved", "acceptance_criteria": ["saved"]}
    assert _save(ctx, {"kind": "user_stories", "content": json.dumps([s1])}).ok
    r = _save(ctx, {"kind": "user_stories", "content": json.dumps([{**s1, "id": "US-002"}]), "remove_existing": True})
    assert not r.ok


def test_list_files_with_empty_path_lists_the_workspace(tmp_path):
    from aai.harness.tools import _list_files
    (tmp_path / "a.txt").write_text("x")
    ctx = ToolContext(Policy(tmp_path, {"list_files"}, set(), 60, 10000), task_id=1, project_id=1, services={})
    assert "a.txt" in _list_files(ctx, {"path": "", "pattern": "*"}).output


def test_test_cases_can_be_saved_in_parts(tmp_path):
    ctx = _ctx(tmp_path)
    base = {"epic": "Trips", "feature": "Create", "title": "t", "as_a": "a", "i_want": "b", "so_that": "c",
            "acceptance_criteria": ["x"]}
    _save(ctx, {"kind": "user_stories", "content": json.dumps([{**base, "id": "US-1"}, {**base, "id": "US-2"}])})
    tc = {"id": "TC-1", "story_id": "US-1", "title": "create", "steps": [{"action": "a", "expected": "b"}]}
    r = _save(ctx, {"kind": "test_cases", "content": json.dumps([tc]), "mode": "append"})
    assert r.ok and "US-2" in r.output
    bad = {**tc, "id": "TC-2", "story_id": "US-9"}
    assert not _save(ctx, {"kind": "test_cases", "content": json.dumps([bad]), "mode": "append"}).ok


def test_run_command_with_empty_cwd_runs_in_the_workspace(tmp_path):
    import sys
    from pathlib import Path
    from aai.harness.tools import _run_command
    ctx = ToolContext(Policy(tmp_path, {"run_command"}, {Path(sys.executable).name}, 60, 10000), task_id=1,
                      project_id=1, services={})
    r = _run_command(ctx, {"argv": [Path(sys.executable).name, "-c", "print('hi')"], "cwd": ""})
    assert r.ok and "hi" in r.output


def test_development_is_not_done_with_an_empty_or_unfinished_plan(tmp_path):
    # Found in the Bus Trip acceptance test: an empty plan and a /ping skeleton passed the development stage.
    from aai.pipeline.engine import PipelineEngine
    eng = PipelineEngine.__new__(PipelineEngine)
    eng._workspace = lambda p: tmp_path
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "docs/aai/user_stories.json").write_text(json.dumps(
        [{"id": "US-1", "epic": "Trips"}, {"id": "US-2", "epic": "Master data"}]))
    plan = tmp_path / "docs/aai/dev_plan.json"
    plan.write_text("[]")
    assert "2 epics" in eng._plan_problem({})
    plan.write_text(json.dumps([{"id": "D1", "title": "Trips", "status": "done"},
                                {"id": "D2", "title": "Master data", "status": "todo"}]))
    assert "D2 Master data" in eng._plan_problem({})
    plan.write_text(json.dumps([{"id": "D1", "title": "Trips", "status": "done"},
                                {"id": "D2", "title": "Master data", "status": "done"}]))
    assert eng._plan_problem({}) is None


def test_plan_replace_cannot_drop_items_silently(tmp_path):
    # Found in the Bus Trip acceptance test: a replace cut the 12-item plan to one item marked done.
    ctx = _ctx(tmp_path)
    plan = [{"id": "D1", "title": "Trips", "status": "todo"}, {"id": "D2", "title": "Reports", "status": "todo"}]
    assert _save(ctx, {"kind": "dev_plan", "content": json.dumps(plan)}).ok
    r = _save(ctx, {"kind": "dev_plan", "content": json.dumps([{**plan[0], "status": "done", "files": ["a.py"]}]), "mode": "replace"})
    assert not r.ok
    (tmp_path / "a.py").write_text("def trips(db):\n    rows = db.query('select * from trips')\n    return [dict(r) for r in rows]\n")
    r = _save(ctx, {"kind": "dev_plan", "content": json.dumps([{**plan[0], "status": "done", "files": ["a.py"]}]), "mode": "append"})
    assert r.ok and [i["status"] for i in json.loads((tmp_path / "docs/aai/dev_plan.json").read_text())] == ["todo", "done"]


def test_edit_with_copied_line_numbers_still_applies(tmp_path):
    from aai.harness.tools import _edit_file
    (tmp_path / "m.py").write_text("import os\nx = 1\n")
    ctx = ToolContext(Policy(tmp_path, {"edit_file"}, set(), 60, 10000), task_id=1, project_id=1, services={})
    r = _edit_file(ctx, {"path": "m.py", "old_text": "    2| x = 1", "new_text": "    2| x = 2"})
    assert r.ok and (tmp_path / "m.py").read_text() == "import os\nx = 2\n"


def test_list_files_accepts_regex_and_suffix_patterns(tmp_path):
    # Found in the Bus Trip acceptance test: "\\.py" listed no files and the reviewer failed the build.
    from aai.harness.tools import _list_files
    (tmp_path / "app").mkdir()
    (tmp_path / "app/main.py").write_text("x")
    (tmp_path / "Makefile").write_text("x")
    ctx = ToolContext(Policy(tmp_path, {"list_files"}, set(), 60, 10000), task_id=1, project_id=1, services={})
    for pat in ["\\.py", ".*\\.py$", ".py", "py", "*.py", "**/*.py"]:
        assert "app/main.py" in _list_files(ctx, {"path": "", "pattern": pat}).output, pat
    assert "Makefile" in _list_files(ctx, {"path": "", "pattern": "Makefile"}).output
    assert "2 files" in _list_files(ctx, {"path": "", "pattern": "*.java"}).output


def test_done_claim_for_files_that_do_not_exist_is_refused(tmp_path):
    # Found on the intranet PC (task #39): trip-details appended as done with a controller and test never written.
    ctx = _ctx(tmp_path)
    plan = [{"id": "trip-list", "title": "Trip List", "status": "blocked"},
            {"id": "trip-details", "title": "Trip Details", "status": "doing"}]
    assert _save(ctx, {"kind": "dev_plan", "content": json.dumps(plan)}).ok
    claim = [{"id": "trip-details", "status": "done", "files": ["src/main/java/TripDetailsController.java"],
              "tests": ["src/test/java/TripDetailsControllerTest.java"]}]
    r = _save(ctx, {"kind": "dev_plan", "content": json.dumps(claim), "mode": "append"})
    assert not r.ok and "TripDetailsController.java" in r.output and "TripDetailsControllerTest.java" in r.output
    data = json.loads((tmp_path / "docs/aai/dev_plan.json").read_text())
    assert [(i["id"], i["status"]) for i in data] == [("trip-list", "blocked"), ("trip-details", "doing")]
    # Once the files exist the same claim is saved, and the item is updated in place (no second entry).
    (tmp_path / "src/main/java").mkdir(parents=True)
    (tmp_path / "src/test/java").mkdir(parents=True)
    (tmp_path / "src/main/java/TripDetailsController.java").write_text(
        "class TripDetailsController {\n  Trip get(long id) { return repo.findById(id).orElseThrow(); }\n}\n")
    (tmp_path / "src/test/java/TripDetailsControllerTest.java").write_text(
        "class TripDetailsControllerTest {\n  @Test void loads() { assertNotNull(controller.get(1)); }\n}\n")
    assert _save(ctx, {"kind": "dev_plan", "content": json.dumps(claim), "mode": "append"}).ok
    data = json.loads((tmp_path / "docs/aai/dev_plan.json").read_text())
    assert [(i["id"], i["status"]) for i in data] == [("trip-list", "blocked"), ("trip-details", "done")]
    assert data[1]["title"] == "Trip Details"


def test_dashboard_reads_a_plan_with_blocked_items(tmp_path):
    from aai.harness.development_progress import read_plan
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "docs/aai/dev_plan.json").write_text(json.dumps([
        {"id": "trip-create", "title": "Trip Create", "status": "blocked", "blocker": "Not finished"},
        {"id": "trip-details", "title": "Trip Details", "status": "doing"}]))
    items, status = read_plan(tmp_path)
    assert status == "available" and [i["status"] for i in items] == ["blocked", "doing"]


DOC = "# Requirements\n\n## Purpose\n\n" + "Drivers ask for leave and a supervisor decides. " * 20


def _analyst(tmp_path, answers, unmet=lambda: None):
    """An analyst that gives these answers one after the other; the last one again and again."""
    from aai.harness.loop import AgentRunner, AgentSpec, NullHooks
    from aai.harness.tools import builtin_registry
    from aai.llm.gateway import Gateway
    from aai.pipeline.artifacts import register
    from conftest import FakeModelServer, llm_config

    class Hooks(NullHooks):
        def finish_check(self):
            return unmet()
    given = iter(answers)
    server = FakeModelServer(lambda body: next(given, answers[-1]))
    tools = builtin_registry()
    register(tools)
    hooks, names = Hooks(), {"save_artifact", "read_file", "finish"}
    spec = AgentSpec(id="business_requirements", name="Analyst", instructions="Write it.", tools=names)
    ctx = ToolContext(Policy(tmp_path, names, set(), 60, 10000), task_id=1, project_id=1, services={})
    done = AgentRunner(Gateway(llm_config(), transports={"ep1": server.transport()}), tools).run(spec, {"id": 1, "title": "Requirements"}, ctx, hooks)
    return done, hooks


def _doc(text, **more):
    from conftest import act
    return act("save_artifact", kind="requirements", content=text, **more)


def test_a_document_that_is_written_again_is_finished(tmp_path):
    done, hooks = _analyst(tmp_path, [_doc(DOC), _doc(DOC + "One more line.")])
    assert done.status == "succeeded" and done.steps == 2
    said = [d["output"] for k, d in hooks.events if k == "observation"]
    assert "call finish now" in said[0]
    assert "One more line." in (tmp_path / "docs/aai/REQUIREMENTS.md").read_text()


def test_a_document_that_is_not_accepted_yet_goes_on(tmp_path):
    from conftest import act
    done, hooks = _analyst(tmp_path, [_doc(DOC), _doc(DOC + "2"), _doc(DOC + "3"), act("finish", summary="ok")], unmet=lambda: "the Arabic manual has not been saved.")
    assert done.steps > 3 and not [1 for k, _ in hooks.events if k == "finished_by_aai"]


def test_a_shorter_part_is_not_the_document_again(tmp_path):
    from conftest import act
    done, hooks = _analyst(tmp_path, [_doc(DOC), _doc("# Roles\n\nDriver, Supervisor and HR work with the application."), act("finish", summary="ok")])
    assert done.status == "succeeded" and not [1 for k, _ in hooks.events if k == "finished_by_aai"]


def test_a_save_without_content_after_the_document_says_finish(tmp_path):
    from conftest import act
    done, hooks = _analyst(tmp_path, [_doc(DOC), act("save_artifact", kind="requirements", mode="replace"), act("finish", summary="ok")])
    assert done.status == "succeeded"
    assert "already saved. Call finish now" in [d["output"] for k, d in hooks.events if k == "observation"][1]
