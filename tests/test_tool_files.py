"""write_file and delete_file edge cases found in the Bus Trip acceptance test."""
from pathlib import Path
from aai.harness.policy import Policy
from aai.harness.tools import ToolContext, builtin_registry


def _ctx(tmp_path):
    return ToolContext(Policy(tmp_path, {"write_file", "delete_file"}, set(), 60, 10000), task_id=1, project_id=1,
                       services={})


def test_file_blocking_a_folder_gets_a_clear_message_and_can_be_deleted(tmp_path):
    reg, ctx = builtin_registry(), _ctx(tmp_path)
    write, delete = reg.get("write_file").handler, reg.get("delete_file").handler
    assert write(ctx, {"path": "media", "content": "# placeholder"}).ok
    r = write(ctx, {"path": "media/__init__.py", "content": "x"})
    assert not r.ok and "'media' is a file" in r.output and "delete_file" in r.output
    assert delete(ctx, {"path": "media"}).ok
    assert write(ctx, {"path": "media/__init__.py", "content": "x"}).ok
    assert not delete(ctx, {"path": "media"}).ok  # a folder is not deleted
    r = write(ctx, {"path": "media", "content": "x"})
    assert not r.ok and "is a folder" in r.output


def test_delete_file_respects_the_read_only_kit(tmp_path):
    reg, ctx = builtin_registry(), _ctx(tmp_path)
    (tmp_path / "aai_security").mkdir()
    (tmp_path / "aai_security" / "users.py").write_text("x")
    try:
        r = reg.get("delete_file").handler(ctx, {"path": "aai_security/users.py"})
        assert not r.ok
    except Exception as exc:  # the policy refuses with an exception the registry turns into a tool error
        assert "read-only" in str(exc)
    assert (tmp_path / "aai_security" / "users.py").exists()


def test_rewrite_that_drops_most_of_a_file_needs_replace_whole_file(tmp_path):
    reg, ctx = builtin_registry(), _ctx(tmp_path)
    write = reg.get("write_file").handler
    big = "\n".join(f"line_{n} = {n}" for n in range(40)) + "\n"
    assert write(ctx, {"path": "app/db.py", "content": big}).ok
    r = write(ctx, {"path": "app/db.py", "content": "class CitySchema:\n    pass\n"})
    assert not r.ok and "most of the file would be lost" in r.output
    assert (tmp_path / "app/db.py").read_text() == big
    assert write(ctx, {"path": "app/db.py", "content": big + "x = 1\n"}).ok      # growing is fine
    assert write(ctx, {"path": "app/db.py", "content": "x = 1\n", "replace_whole_file": True}).ok


def test_run_command_args_given_as_a_list_are_taken_as_argv():
    from types import SimpleNamespace
    from aai.harness.loop import AgentRunner as AgentLoop
    resp = SimpleNamespace(tool_calls=None, content='{"tool": "run_command", "args": ["python", "-m", "pytest", "-q"],'
                                                    ' "cwd": "", "timeout_seconds": 600}')
    call, err = AgentLoop._parse(resp, False)
    assert err == "" and call.arguments == {"argv": ["python", "-m", "pytest", "-q"], "cwd": "", "timeout_seconds": 600}
    resp = SimpleNamespace(tool_calls=None, content='{"tool": "write_file", "args": ["x"]}')
    assert AgentLoop._parse(resp, False)[1] == "'args' must be an object"


def test_edit_with_identical_text_is_not_progress(tmp_path):
    reg, ctx = builtin_registry(), ToolContext(Policy(tmp_path, {"edit_file"}, set(), 60, 10000), task_id=1,
                                               project_id=1, services={})
    (tmp_path / "a.py").write_text("x = 1\n")
    r = reg.get("edit_file").handler(ctx, {"path": "a.py", "old_text": "x = 1", "new_text": "x = 1"})
    assert not r.ok and "identical" in r.output


def test_plan_tests_expand_to_the_item_and_done_items(tmp_path):
    import json
    from aai.harness.loop import expand_plan_tests
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    for n in ("t1", "t2", "t3"):
        (tmp_path / f"tests/test_{n}.py").write_text("def test_x():\n    assert True\n")
    plan = [{"id": "1", "status": "done", "tests": ["tests/test_t1.py"]},
            {"id": "2", "status": "doing", "tests": ["tests/test_t2.py", "tests/missing.py"]},
            {"id": "3", "status": "todo", "tests": ["tests/test_t3.py"]}]
    (tmp_path / "docs/aai/dev_plan.json").write_text(json.dumps(plan))
    argv, problem = expand_plan_tests(tmp_path, ["python", "-m", "pytest", "-q", "{plan_tests:2}"])
    assert problem == "" and argv == ["python", "-m", "pytest", "-q", "tests/test_t2.py", "tests/test_t1.py"]
    argv, problem = expand_plan_tests(tmp_path, ["python", "-m", "pytest", "{plan_tests:9}"])
    assert "lists no test files" in problem


def test_run_command_explains_that_there_is_no_shell(tmp_path):
    reg = builtin_registry()
    ctx = ToolContext(Policy(tmp_path, {"run_command"}, {"python"}, 60, 10000), task_id=1, project_id=1, services={})
    r = reg.get("run_command").handler(ctx, {"argv": '["python", "- <<\'PY\'\\nprint(1)\\nPY"]'})
    assert not r.ok and "without a shell" in r.output and '"-c"' in r.output


def test_item_check_does_not_accept_only_skipped_tests(tmp_path):
    import json
    import sys
    from aai.harness.loop import AgentRunner
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_a.py").write_text("import pytest\n\n@pytest.mark.skip\ndef test_x():\n    assert False\n")
    (tmp_path / "docs/aai/dev_plan.json").write_text(json.dumps([{"id": "1", "status": "doing",
                                                                   "tests": ["tests/test_a.py"]}]))
    py = Path(sys.executable).name
    ctx = ToolContext(Policy(tmp_path, set(), {py}, 60, 10000), task_id=1, project_id=1, services={})
    cmd = [[py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "{plan_tests:1}"]]
    res = AgentRunner._verify(None, ctx, cmd)
    assert not res[0]["ok"] and "skipped" in res[0]["output"] and "do not count" in res[0]["output"]
    (tmp_path / "tests/test_a.py").write_text("def test_x():\n    assert True\n")
    assert AgentRunner._verify(None, ctx, cmd)[0]["ok"]
