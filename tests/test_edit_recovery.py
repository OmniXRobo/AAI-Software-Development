"""edit_file misses are recoverable (V1.0.26 patch, found on the intranet PC: task #38 died on four old_text misses
from the local coder model without writing a file)."""
import json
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



POM = ("<project>\n  <modelVersion>4.0.0</modelVersion>\n  <groupId>com.example</groupId>\n"
       "  <artifactId>bus-trip-webapp</artifactId>\n  <version>2.7.5</version>\n</project>\n")


def test_edits_and_writes_that_break_build_files_are_refused(tmp_path):
    ctx, reg, ws = _ctx(tmp_path)
    (ws / "pom.xml").write_text(POM)
    # the edit that produced "<version>2.7.5</version>2.7.5</version>" on the intranet PC
    r = reg.execute(ctx, "edit_file", {"path": "pom.xml", "old_text": "<version>2.7.5</version>",
                                       "new_text": "<version>2.7.5</version>2.7.5</version>"})
    assert not r.ok and "would not be valid" in r.output and r.data.get("soft")
    assert (ws / "pom.xml").read_text() == POM
    r = reg.execute(ctx, "write_file", {"path": "pom.xml", "content": "<project><version>1</project>",
                                        "replace_whole_file": True})
    assert not r.ok and "XML error" in r.output
    assert not reg.execute(ctx, "write_file", {"path": "package.json", "content": "{name: x}"}).ok
    assert reg.execute(ctx, "write_file", {"path": "tsconfig.json", "content": "{ // comments allowed\n}"}).ok
    assert reg.execute(ctx, "write_file", {"path": "pom.xml", "content": POM.replace("2.7.5", "2.7.6"),
                                           "replace_whole_file": True}).ok


def _run(factory, fake_server, script, files=None, agent="autonomous_coding"):
    o = factory.orchestrator
    pid = o.create_project(name="Bus", created_by="admin", automation_mode="fully_automatic")
    for name, text in (files or {}).items():
        (o.workspace(pid) / name).write_text(text)
    seen = []

    def model(body):
        msgs = body.get("messages", [])
        seen.extend(m["content"] for m in msgs if m["role"] == "user")
        step = sum(1 for m in msgs if m["role"] == "assistant")
        return script[min(step, len(script) - 1)]
    fake_server.replies = model
    tid = o.create_task(project_id=pid, title="Trip details", agent_id=agent,
                        verify_commands=[[PY, "-c", "import trip; assert trip.details() == 'new'"]], created_by="admin")
    return o, tid, o.run_once(), seen


def test_alternating_edits_on_one_file_switch_it_to_write_file(factory, fake_server):
    """#39: misses alternated with edits that went through, so 'three failures in a row' never happened."""
    good = act("edit_file", path="trip.py", old_text="return 'old'", new_text="return 'older'")
    back = act("edit_file", path="trip.py", old_text="return 'older'", new_text="return 'old'")
    miss = act("edit_file", path="trip.py", old_text="nothing", new_text="x")
    script = [good, miss, back, miss, good, act("write_file", path="trip.py", replace_whole_file=True,
                                                content="def details():\n    return 'new'\n"),
              act("finish", summary="done")]
    o, tid, status, seen = _run(factory, fake_server, script, {"trip.py": "def details():\n    return 'old'\n"})
    assert status == "succeeded", o.task(tid)["error"]
    assert any("trip.py has been edited 4 times" in s for s in seen)
    outs = [e["data"]["output"] for e in o.events(tid) if e["kind"] == "observation"]
    assert "edit_file is switched off for trip.py" in outs[4]


def test_ten_steps_without_a_write_switch_to_write_file(factory, fake_server):
    script = [act("list_files", path=".")] * 1 + [act("read_file", path=f"f{i}.py") for i in range(10)] + [
        act("write_file", path="trip.py", content="def details():\n    return 'new'\n", replace_whole_file=True),
        act("finish", summary="done")]
    o, tid, status, seen = _run(factory, fake_server, script, {f"f{i}.py": f"x = {i}\n" for i in range(10)})
    assert status == "succeeded", o.task(tid)["error"]
    assert any("ten steps passed without a file written" in s for s in seen)


def test_a_broken_pom_is_named_first(factory, fake_server):
    broken = POM.replace("<version>2.7.5</version>", "<version>2.7.5</version>2.7.5</version>")
    script = [act("write_file", path="pom.xml", content=POM, replace_whole_file=True),
              act("write_file", path="trip.py", content="def details():\n    return 'new'\n"),
              act("finish", summary="done")]
    o, tid, status, seen = _run(factory, fake_server, script, {"pom.xml": broken})
    assert any("FIRST FIX THESE FILES" in s and "pom.xml: XML error" in s for s in seen)
    assert "broken_build_files" in [e["kind"] for e in o.events(tid)]


def test_plan_saves_do_not_count_as_progress(factory, fake_server):
    # Task #39 kept saving dev_plan while no source file was written; that must not reset the no-progress count.
    plan = json.dumps([{"id": "trip-details", "title": "Trip Details", "status": "doing"}])
    script = ([act("save_artifact", kind="dev_plan", content=plan, mode="append")]
              + [act("read_file", path=f"f{i}.py") for i in range(9)]
              + [act("write_file", path="trip.py", content="def details():\n    return 'new'\n", replace_whole_file=True),
                 act("finish", summary="done")])
    o, tid, status, seen = _run(factory, fake_server, script, {f"f{i}.py": f"x = {i}\n" for i in range(9)})
    assert any("ten steps passed without a file written" in s for s in seen)


def test_recovery_starts_from_the_real_verification_output(factory, fake_server):
    # #41: with Java installed, the recovery agent rewrote "install Java 17" notes; it starts from the build output now.
    script = [act("write_file", path="trip.py", content="def details():\n    return 'new'\n", replace_whole_file=True),
              act("finish", summary="fixed")]
    o, tid, status, seen = _run(factory, fake_server, script, {"trip.py": "def details():\n    return 'old'\n"},
                                agent="technical_recovery")
    assert status == "succeeded", o.task(tid)["error"]
    first = next(s for s in seen if "CURRENT VERIFICATION OUTPUT" in s)
    assert "BUILD TOOLS ARE INSTALLED" in first and "AssertionError" in first
    base = next(e for e in o.events(tid) if e["kind"] == "recovery_baseline")
    assert base["data"]["passed"] is False


def test_recovery_notes_are_written_once_and_no_progress_ends_the_task(factory, fake_server):
    note = act("write_file", path="docs/aai/recovery/NOTES.md", content="Root cause: install Java 17.")
    script = [note, note] + [act("read_file", path=f"f{i}.py") for i in range(20)]
    files = {"trip.py": "def details():\n    return 'old'\n", **{f"f{i}.py": f"x = {i}\n" for i in range(20)}}
    o, tid, status, seen = _run(factory, fake_server, script, files, agent="technical_recovery")
    outs = [e["data"]["output"] for e in o.events(tid) if e["kind"] == "observation"]
    assert outs[0].startswith("Wrote") and "notes are written at most once" in outs[1]
    failed = [e["data"]["error"] for e in o.events(tid) if e["kind"] == "failed"]
    assert failed and "No progress: 15 steps" in failed[0], (status, failed, o.task(tid)["error"])


def test_tool_errors_of_earlier_attempts_are_not_in_the_recovery_brief():
    from aai.pipeline.recovery import context_pack, recovery_brief
    a = {"task": 36, "agent": "autonomous_coding", "status": "failed", "summary": "", "verification": "",
         "tool_errors": {"run_command": 2}, "files_changed": [], "finish_refused": 0,
         "error_samples": ["run_command: Missing or incompatible build prerequisites: Java 17 (found 1.8)",
                           "edit_file: old_text not found in pom.xml"]}
    text = recovery_brief([a], "trip-details is still not done")
    assert "old_text not found" in text and "Java 17 (found 1.8)" not in text
    assert "NOTES.md at most once" in text and "Do not write notes" in text
    pack = context_pack(Path("."), {"id": "x"}, history=["task #36 errors: Approved executable not found: javac",
                                                        "task #39 errors: cannot find symbol TripRepository"])
    assert "javac" not in pack and "TripRepository" in pack


def test_a_maven_error_that_mentions_java_home_is_not_a_missing_tool():
    from aai.harness.build_recovery import failure_hint
    out = "[ERROR] COMPILATION ERROR : cannot find symbol\n[INFO] JAVA_HOME=C:\\tools\\jdk-17"
    assert "missing" not in failure_hint(out)
    assert "spring-boot-starter-parent" in failure_hint(
        "'dependencies.dependency.version' for org.springframework.boot:spring-boot-starter-web:jar is missing.")
    assert "missing on this PC" in failure_hint("Approved executable not found: mvn")


def test_write_file_on_the_plan_is_checked_like_save_artifact(tmp_path):
    # #39 on v6: refused by save_artifact, the agent wrote docs/aai/dev_plan.json with write_file instead.
    import json as _json
    ctx, reg, ws = _ctx(tmp_path)
    plan = ws / "docs/aai/dev_plan.json"
    plan.parent.mkdir(parents=True)
    plan.write_text(_json.dumps([{"id": "trip-details", "title": "Trip Details", "status": "todo"}]))
    done = _json.dumps([{"id": "trip-details", "title": "Trip Details", "status": "done",
                         "files": ["src/main/java/TripDetailsController.java"]}])
    r = reg.execute(ctx, "write_file", {"path": "docs/aai/dev_plan.json", "content": done})
    assert not r.ok and "does not exist" in r.output and "checked like save_artifact" in r.output
    assert '"todo"' in plan.read_text()
    r = reg.execute(ctx, "edit_file", {"path": "docs/aai/dev_plan.json", "old_text": '"todo"', "new_text": '"done"'})
    assert not r.ok and '"todo"' in plan.read_text()
    r = reg.execute(ctx, "edit_file", {"path": "docs/aai/dev_plan.json", "old_text": '"todo"', "new_text": '"doing"'})
    assert r.ok and '"doing"' in plan.read_text()


def test_coding_task_without_source_changes_ends_as_no_progress(factory, fake_server):
    plan = json.dumps([{"id": "trip-details", "title": "Trip Details", "status": "doing"}])
    script = [act("save_artifact", kind="dev_plan", content=plan, mode="append")] + [
        act("read_file", path=f"f{i}.py") for i in range(30)]
    o, tid, status, seen = _run(factory, fake_server, script, {f"f{i}.py": f"x = {i}\n" for i in range(30)})
    failed = [e["data"]["error"] for e in o.events(tid) if e["kind"] == "failed"]
    assert failed and "No progress: 25 steps" in failed[0]


def test_a_second_java_class_of_the_same_name_is_refused(tmp_path):
    # #39 on v7: TripDetailsService written in the root package and again in service/.
    ctx, reg, ws = _ctx(tmp_path)
    svc = "src/main/java/com/example/bus/service/TripDetailsService.java"
    body = ("package com.example.bus.service;\n\nimport com.example.bus.model.Trip;\n\n"
            "public class TripDetailsService {\n}\n")
    r = reg.execute(ctx, "write_file", {"path": svc, "content": body})
    assert r.ok and "com.example.bus.model.Trip" in r.output and "do not exist" in r.output
    r = reg.execute(ctx, "write_file", {"path": "src/main/java/com/example/bus/TripDetailsService.java",
                                        "content": "package com.example.bus;\n\npublic class TripDetailsService {}\n"})
    assert not r.ok and svc in r.output
    assert reg.execute(ctx, "write_file", {"path": svc, "content": body, "replace_whole_file": True}).ok
    model = "src/main/java/com/example/bus/model/Trip.java"
    assert reg.execute(ctx, "write_file", {"path": model, "content": "package com.example.bus.model;\n\npublic class Trip {}\n"}).ok
    r = reg.execute(ctx, "write_file", {"path": svc, "content": body, "replace_whole_file": True})
    assert r.ok and "do not exist" not in r.output


def test_history_keeps_writes_in_the_action_shape():
    from aai.harness.loop import _history_record, _upgrade_history
    rec = json.loads(_history_record("write_file", {"path": "A.java", "content": "x" * 50}))
    assert rec == {"tool": "write_file", "args": {"path": "A.java", "content": "x" * 50}}
    # Large content is left out: a note in its place was copied by a real 3B model as the content of the file.
    rec = json.loads(_history_record("write_file", {"path": "A.java", "content": "x" * 5000}))
    assert rec == {"tool": "write_file", "args": {"path": "A.java"}}
    msgs = [{"role": "assistant", "content": json.dumps({"completed_action_candidate": "write_file", "path": "A.java",
                                                         "kind": None, "name": None, "note": "omitted"})}]
    _upgrade_history(msgs)
    assert json.loads(msgs[0]["content"]) == {"tool": "write_file", "args": {"path": "A.java"}}


def test_step_budget_ends_with_the_build_and_counts_source_files(factory, fake_server, monkeypatch):
    from aai.harness import loop as loop_mod
    monkeypatch.setattr(loop_mod, "NO_PROGRESS_STEPS", {})
    script = [act("write_file", path="trip.py", content="def details():\n    return 'older'\n", replace_whole_file=True)] + [
        act("read_file", path=f"f{i}.py") for i in range(300)]
    o, tid, status, seen = _run(factory, fake_server, script, {"trip.py": "def details():\n    return 'old'\n",
                                                                **{f"f{i}.py": f"x = {i}\n" for i in range(300)}})
    kinds = [e["kind"] for e in o.events(tid)]
    writes = [e["data"] for e in o.events(tid) if e["kind"] == "development_source_write"]
    assert writes and writes[0]["count"] == 1 and writes[0]["last_paths"] == ["trip.py"]
    failed = [e["data"]["error"] for e in o.events(tid) if e["kind"] == "failed"]
    assert failed and "Step budget" in failed[0] and "Verification fails" in failed[0] and "AssertionError" in failed[0]
    assert "verification" in kinds


def test_editing_a_missing_file_with_a_whole_class_creates_it(tmp_path):
    # #39 on v8: edit_file on a test file never created, four misses in a row, task over.
    ctx, reg, ws = _ctx(tmp_path)
    test = "src/test/java/com/example/bus/TripDetailsTest.java"
    body = "package com.example.bus;\n\nimport org.junit.jupiter.api.Test;\n\nclass TripDetailsTest {\n  @Test void x() {}\n}\n"
    r = reg.execute(ctx, "edit_file", {"path": test, "old_text": "// TODO", "new_text": body})
    assert r.ok and "did not exist, so AAI created it" in r.output and (ws / test).read_text() == body
    r = reg.execute(ctx, "edit_file", {"path": "src/Other.java", "old_text": "return 1;", "new_text": "return 2;"})
    assert not r.ok and r.data.get("soft")


def test_tool_error_stop_ends_with_the_build(factory, fake_server):
    miss = [act("edit_file", path=f"m{i}.py", old_text="a = 1", new_text="a = 2") for i in range(20)]
    o, tid, status, seen = _run(factory, fake_server, miss, {"trip.py": "def details():\n    return 'old'\n"})
    failed = [e["data"]["error"] for e in o.events(tid) if e["kind"] == "failed"]
    assert failed and "consecutive tool errors" in failed[0] and "Verification fails" in failed[0]
    assert "verification" in [e["kind"] for e in o.events(tid)]


def test_line_numbers_of_read_file_never_reach_a_file(tmp_path):
    ctx, reg, ws = _ctx(tmp_path)
    before = (ws / "Trip.java").read_text()
    r = reg.execute(ctx, "write_file", {"path": "Trip.java", "content": "    4|     public String details() {\n", "replace_whole_file": True})
    assert not r.ok and "from line 4" in r.output and "public class Trip" in r.output
    assert (ws / "Trip.java").read_text() == before
    r = reg.execute(ctx, "write_file", {"path": "a.py", "content": "    1| def f():\n    2|     return 1\n"})
    assert r.ok and (ws / "a.py").read_text() == "def f():\n    return 1\n"


def test_an_edit_without_old_text(tmp_path):
    ctx, reg, ws = _ctx(tmp_path)
    code = "def total(items):\n    return round2(sum(items))\n"
    line = "from app.util import round2"
    for new_text in (line, f"{line}\n\n{code}"):
        (ws / "a.py").write_text(code)
        r = reg.execute(ctx, "edit_file", {"path": "a.py", "old_text": "", "new_text": new_text})
        assert r.ok and (ws / "a.py").read_text().startswith(line) and (ws / "a.py").read_text().endswith(code), r.output
    r = reg.execute(ctx, "edit_file", {"path": "Trip.java", "old_text": " ", "new_text": "int x;"})
    assert not r.ok and "old_text is empty" in r.output and (ws / "Trip.java").read_text() == JAVA
