"""Code review driven by AAI (fix v17): found on the intranet PC, #59 never produced a review."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import aai.harness.loop  # noqa: F401,E402 - binds run_argv before any test patches it
from aai.harness import driven_review as dr  # noqa: E402
from test_java_rules import Ctx, Hooks, _project  # noqa: E402


class Saved:
    def __init__(self, ok=True):
        self.ok, self.output = ok, "saved"


class Runner:
    def __init__(self, ws):
        self.ws, self.saved = ws, None
        outer = self

        class Reg:
            def execute(self, ctx, tool, args):
                outer.saved = args
                (ws / "docs/aai/CODE_REVIEW.md").write_text(args["content"])
                return Saved()
        self.registry = Reg()

    def _fail(self, hooks, state, error, model_used):
        from aai.harness.loop import RunResult
        return RunResult("failed", "", 0, error=error, state=state)


class H(Hooks):
    def control(self):
        return None

    def checkpoint(self, step, state):
        pass


def _ws(tmp_path):
    ws = _project(tmp_path)
    (ws / "src/main/resources").mkdir(parents=True, exist_ok=True)
    (ws / "src/main/resources/application.properties").write_text(
        "spring.datasource.password=your_password\nspring.datasource.username=${DB_USER}\n")
    q = ws / "docs/aai/quarantine/task-42/TripDetailsService.java"
    q.parent.mkdir(parents=True)
    q.write_text("class Old {}")
    return ws


def test_files_exclude_tests_drafts_and_quarantine(tmp_path):
    files = dr.source_files(_ws(tmp_path))
    assert files and all(f.startswith("src/main/java/") for f in files)
    assert not any("Test" in f for f in files)


def test_the_review_is_assembled_by_aai_with_fixed_checks(tmp_path, monkeypatch):
    ws = _ws(tmp_path)
    monkeypatch.setattr(dr, "_ask", lambda runner, agent, state, hooks, rel, text: {"issues": [
        {"severity": "high", "line": 3, "problem": "no null check", "fix": "check it"}]} if rel.endswith("TripCreateController.java")
        else {"issues": []})
    r = dr.run(Runner(ws), None, {}, Ctx(ws), H(), {"step": 0})
    md = (ws / "docs/aai/CODE_REVIEW.md").read_text()
    assert r.status == "succeeded" and md.startswith("VERDICT: FAIL")  # stated rules with no check are high
    assert "Story US-003" in md and "spring.datasource.password" in md and "DB_USER" not in md
    assert "AAI template code, so a person should confirm" in md  # the model's high on a template is medium
    assert "Every source file was reviewed." in md


def test_a_model_that_cannot_review_does_not_pass_by_default(tmp_path, monkeypatch):
    ws = _ws(tmp_path)
    monkeypatch.setattr(dr, "_ask", lambda *a: {"response": "I'm sorry, but I can't assist with that request."})
    r = dr.run(Runner(ws), None, {}, Ctx(ws), H(), {"step": 0})
    assert r.status == "failed" and "could not review" in r.error
    assert "the model gave no valid answer twice" in (ws / "docs/aai/CODE_REVIEW.md").read_text()


def test_a_clean_review_passes_and_names_what_was_reviewed(tmp_path, monkeypatch):
    ws = _ws(tmp_path)
    (ws / "src/main/resources/application.properties").write_text("server.port=8080\n")
    from aai.harness import java_rules
    monkeypatch.setattr(java_rules, "gaps", lambda ws: {})
    monkeypatch.setattr(dr, "_ask", lambda *a: {"issues": []})
    r = dr.run(Runner(ws), None, {}, Ctx(ws), H(), {"step": 0})
    md = (ws / "docs/aai/CODE_REVIEW.md").read_text()
    assert r.status == "succeeded" and md.startswith("VERDICT: PASS") and "None found." in md
    assert "TripCreateService.java" in md.split("## Reviewed files")[1]


def test_read_file_names_a_file_with_the_same_name_elsewhere(tmp_path):
    from aai.harness.policy import Policy
    from aai.harness.tools import ToolContext, builtin_registry
    ws = _ws(tmp_path)
    ctx = ToolContext(Policy(ws, {"read_file", "list_files"}), task_id=1, services={})
    reg = builtin_registry()
    r = reg.execute(ctx, "read_file", {"path": "src/main/java/com/example/bustripwebapp/TripCreateService.java"})
    assert not r.ok and "service/TripCreateService.java" in r.output and "quarantine" not in r.output
    listing = reg.execute(ctx, "list_files", {"path": ".", "pattern": "*.java"}).output
    assert "quarantine" not in listing and "TripCreateService.java" in listing
