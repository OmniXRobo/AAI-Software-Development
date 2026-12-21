"""edit_file misses are recoverable (V1.0.26 patch, found on the intranet PC: task #38 died on four old_text misses
from the local coder model without writing a file)."""
import sys
from pathlib import Path

from aai.harness.policy import Policy
from aai.harness.tools import ToolContext, builtin_registry
from conftest import act

PY = Path(sys.executable).name
JAVA = ("package bus;\n\npublic class Trip {\n    public String details() {\n        return \"old\";\n    }\n}\n")


def _ctx(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "Trip.java").write_text(JAVA)
    return ToolContext(Policy(ws, {"write_file", "edit_file", "read_file"}), task_id=1, services={}), builtin_registry(), ws


def test_same_lines_with_other_whitespace_or_indentation_are_accepted(tmp_path):
    ctx, reg, ws = _ctx(tmp_path)
    # trailing spaces and CRLF from the model
    r = reg.execute(ctx, "edit_file", {"path": "Trip.java", "old_text": "        return \"old\";   \r\n    }",
                                       "new_text": "        return \"new\";\n    }"})
    assert r.ok, r.output
    assert 'return "new";' in (ws / "Trip.java").read_text()
    # the model dropped the indentation: the file's indentation is kept for the new code
    r = reg.execute(ctx, "edit_file", {"path": "Trip.java", "old_text": "public String details() {\nreturn \"new\";",
                                       "new_text": "public String details() {\n    return \"newer\";"})
    assert r.ok, r.output
    assert "    public String details() {\n        return \"newer\";\n" in (ws / "Trip.java").read_text()


def test_a_miss_shows_the_real_text_and_is_soft(tmp_path):
    ctx, reg, ws = _ctx(tmp_path)
    r = reg.execute(ctx, "edit_file", {"path": "Trip.java", "old_text": "return \"other\";", "new_text": "x"})
    assert not r.ok and r.data.get("soft")
    assert "The whole file is:" in r.output and "public class Trip" in r.output
    big = "\n".join(f"line {i} = {i};" for i in range(200)) + "\nint target = compute(42);\n"
    (ws / "Big.java").write_text(big)
    r = reg.execute(ctx, "edit_file", {"path": "Big.java", "old_text": "int target = compute(41);", "new_text": "x"})
    assert "closest text is at lines" in r.output and "compute(42)" in r.output
    r = reg.execute(ctx, "edit_file", {"path": "Big.java", "old_text": "nothing like it", "new_text": "x"})
    assert "stop using edit_file on it" in r.output  # second miss on the same file
    r = reg.execute(ctx, "edit_file", {"path": "New.java", "old_text": "a", "new_text": "b"})
    assert not r.ok and r.data.get("soft") and "write_file" in r.output


def test_ambiguous_flexible_match_is_refused(tmp_path):
    ctx, reg, ws = _ctx(tmp_path)
    (ws / "a.py").write_text("if a:\n    x = 1\nif b:\n    x = 1\n")
    r = reg.execute(ctx, "edit_file", {"path": "a.py", "old_text": "x = 1", "new_text": "y"})
    assert not r.ok and "2 times" in r.output


def test_edit_misses_do_not_end_the_task(factory, fake_server):
    """Four misses, then a write_file: the task goes on and succeeds (before: failed at the fourth miss)."""
    o = factory.orchestrator
    pid = o.create_project(name="Bus", created_by="admin", automation_mode="fully_automatic")
    (o.workspace(pid) / "trip.py").write_text("def details():\n    return 'old'\n")
    miss = act("edit_file", path="trip.py", old_text="def detail():\n    return None", new_text="x")
    fake_server.replies = [miss, miss, miss, miss,
                           act("write_file", path="trip.py", content="def details():\n    return 'new'\n",
                               replace_whole_file=True),
                           act("finish", summary="details screen")]
    tid = o.create_task(project_id=pid, title="Trip details", agent_id="backend_development",
                        verify_commands=[[PY, "-c", "import trip; assert trip.details() == 'new'"]], created_by="admin")
    assert o.run_once() == "succeeded", o.task(tid)["error"]
    out = [e["data"]["output"] for e in o.events(tid) if e["kind"] == "observation"]
    assert "The whole file is:" in out[0] and "stop using edit_file" in out[1]


def test_stuck_edits_switch_the_task_to_write_file(factory, fake_server):
    """Task #39 on the intranet PC: edit after edit with identical old and new text, never a file written. After three
    failed edits edit_file is switched off, the agent is told to write whole files, and the task still succeeds."""
    o = factory.orchestrator
    pid = o.create_project(name="Bus", created_by="admin", automation_mode="fully_automatic")
    (o.workspace(pid) / "trip.py").write_text("def details():\n    return 'old'\n")
    same = act("edit_file", path="trip.py", old_text="return 'old'", new_text="return 'old'")
    seen = []

    def model(body):
        msgs = body.get("messages", [])
        seen.append(msgs[-1]["content"])
        step = sum(1 for m in msgs if m["role"] == "assistant")
        script = [same, same, act("edit_file", path="nothere.py", old_text="a", new_text="b"), same, same,
                  act("write_file", path="trip.py", content="def details():\n    return 'new'\n",
                      replace_whole_file=True),
                  act("finish", summary="details screen")]
        return script[min(step, len(script) - 1)]
    fake_server.replies = model
    tid = o.create_task(project_id=pid, title="Trip details", agent_id="autonomous_coding",
                        verify_commands=[[PY, "-c", "import trip; assert trip.details() == 'new'"]], created_by="admin")
    assert o.run_once() == "succeeded", o.task(tid)["error"]
    kinds = [e["kind"] for e in o.events(tid)]
    assert "strategy_switch" in kinds
    assert any("STRATEGY CHANGE" in s for s in seen)
    outs = [e["data"]["output"] for e in o.events(tid) if e["kind"] == "observation"]
    assert any("edit_file is switched off" in x and "return 'old'" in x for x in outs)  # it shows the file

