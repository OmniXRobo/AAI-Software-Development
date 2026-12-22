"""fix v21: AAI's own files are refused to the model and kept out of its review, a write that changes nothing is
not progress, and findings of a stage that passed since are not sent back again (#64 on the intranet PC)."""
from pathlib import Path

from aai.harness import driven_review, java_app
from aai.harness.policy import Policy
from aai.harness.tools import ToolContext, _edit_file, _write_file, same_code
from aai.pipeline.engine import PipelineEngine

from tests.test_java_app import _project


def _ctx(ws: Path) -> ToolContext:
    return ToolContext(policy=Policy(workspace=ws, allowed_tools={"write_file", "edit_file"}))


def test_the_model_cannot_change_the_security_config_or_screens_aai_writes(tmp_path):
    ws = _project(tmp_path)
    java_app.foundation(ws)
    sec = next((ws / "src/main/java").rglob("SecurityConfig.java"))
    rel = sec.relative_to(ws).as_posix()
    before = sec.read_text()
    assert "BCryptPasswordEncoder" in before and "{noop}" not in before
    r = _edit_file(_ctx(ws), {"path": rel, "old_text": "BCryptPasswordEncoder()", "new_text": "X()"})
    assert not r.ok and "written by AAI" in r.output and r.data["blocked"] == "aai_owned"
    r = _write_file(_ctx(ws), {"path": "src/main/resources/static/screens/driver-list.html", "content": "<p>x</p>"})
    assert not r.ok and "written by AAI" in r.output
    assert sec.read_text() == before
    # and the review does not give them to the model
    files = driven_review.source_files(ws)
    assert rel not in files and not any("/static/aai/" in f for f in files)
    assert any(f.endswith("DriverCreateController.java") for f in files)


def test_a_write_that_changes_only_spaces_or_line_endings_is_not_a_change(tmp_path):
    ws = _project(tmp_path)
    ctl = next((ws / "src/main/java").rglob("DriverCreateService.java"))  # v23: controllers are templates
    rel = ctl.relative_to(ws).as_posix()
    text = ctl.read_text()
    r = _write_file(_ctx(ws), {"path": rel, "content": text.replace("\n", "\r\n") + "\n\n"})
    assert r.ok and r.data["changed"] is False and "Nothing changed" in r.output
    r = _edit_file(_ctx(ws), {"path": rel, "old_text": "public class", "new_text": "public  class"})
    assert r.ok and r.data["changed"] is False
    r = _edit_file(_ctx(ws), {"path": rel, "old_text": "public  class", "new_text": "public final class"})
    assert r.ok and r.data["changed"] is True
    assert same_code("a b\r\n", "a  b\n") and not same_code("a b", "a c")


def test_findings_of_a_stage_that_passed_since_are_not_sent_again():
    p = {"context": {"fix_notes": [
        {"stage": "code_review", "detail": "old review: {noop} passwords"},          # before v21: no time
        {"stage": "manual_testing", "detail": "Manual testing by qa found: save does nothing"}],
        "history": [{"at": "2026-12-22T07:00:00", "stages": [{"key": "code_review", "status": "succeeded"},
                                                              {"key": "manual_testing", "status": "failed"}]}]},
         "stages": [{"key": "code_review", "status": "pending"}, {"key": "manual_testing", "status": "pending"}]}
    open_ = PipelineEngine._open_notes(None, p)
    assert [n["stage"] for n in open_] == ["manual_testing"]
    # a note written after the stage passed stays open until it passes again
    p["context"]["fix_notes"].append({"stage": "code_review", "detail": "new finding", "at": "2026-12-22T08:00:00"})
    assert [n["detail"] for n in PipelineEngine._open_notes(None, p)][-1] == "new finding"
    p["context"]["history"].append({"at": "2026-12-22T09:00:00", "stages": [{"key": "code_review", "status": "succeeded"}]})
    assert "new finding" not in [n["detail"] for n in PipelineEngine._open_notes(None, p)]
