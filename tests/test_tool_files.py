"""write_file and delete_file edge cases found in the Bus Trip acceptance test."""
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
