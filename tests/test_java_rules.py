"""Business rules of scaffolded Spring Boot apps (fix v17): found on the intranet PC, every AAI:RULES block was
empty while story coverage said 100 %."""
import json
from pathlib import Path

import aai.harness.loop  # noqa: F401 - imported before run_argv is patched (it binds run_argv at import)
from aai.harness import java_rules, java_scaffold as js, maven_pom
from aai.harness.tools import ToolResult

BASE = "com.example.bustripwebapp"
FIELDS = [{"name": "busNumber", "type": "String", "required": True, "max_length": 20},
          {"name": "departure", "type": "LocalDateTime", "required": True, "max_length": None},
          {"name": "arrival", "type": "LocalDateTime", "required": True, "max_length": None},
          {"name": "isDuplicate", "type": "Boolean", "required": False, "max_length": None}]


def _project(tmp_path: Path) -> Path:
    ws = tmp_path
    (ws / "pom.xml").write_text(maven_pom.template("com.example", "bus-trip-webapp", "3.5.16"))
    (ws / "docs/aai").mkdir(parents=True)
    (ws / "docs/aai/user_stories.json").write_text(json.dumps([
        {"id": "US-001", "title": "Book a trip", "acceptance_criteria": ["The trip is saved"]},
        {"id": "US-003", "title": "Prevent duplicate bookings", "acceptance_criteria": ["No two equal trips"]},
        {"id": "US-004", "title": "No scheduling conflicts", "acceptance_criteria": ["Trips of a bus do not overlap"]}]))
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps([
        {"id": "trip-create", "status": "done", "stories": ["US-001"]},
        {"id": "trip-validation", "status": "done", "stories": ["US-003", "US-004"]}]))
    for item in ("trip-create", "trip-validation"):
        sh = {**js.shape(item, "Trip"), "item": item}
        for rel, text in js.files_for(BASE, sh, FIELDS, "jakarta").items():
            (ws / rel).parent.mkdir(parents=True, exist_ok=True)
            (ws / rel).write_text(text)
    return ws


class Ctx:
    def __init__(self, ws):
        from aai.harness.policy import Policy
        self.policy = Policy(ws, set())


class Hooks:
    def __init__(self):
        self.events = []

    def emit(self, kind, data):
        self.events.append((kind, data))


def test_stated_rules_without_a_check_are_gaps(tmp_path):
    ws = _project(tmp_path)
    assert sorted(java_rules.gaps(ws)) == ["US-003", "US-004"]
    assert "Prevent" in java_rules.gaps(ws)["US-003"]


def test_fill_writes_unique_and_overlap_checks_with_tests_into_the_create_service(tmp_path, monkeypatch):
    ws = _project(tmp_path)
    answers = iter([{"code": "", "unique": [["busNumber", "departure"]],
                     "no_overlap": [{"start": "departure", "end": "arrival", "same": ["busNumber"]}]}])
    monkeypatch.setattr(java_rules, "_chat", lambda *a, **k: next(answers))
    runs = []

    def fake_run(policy, argv, timeout=None, cwd="."):
        runs.append(argv)
        return ToolResult(True, "exit code 0", {"exit_code": 0})
    monkeypatch.setattr("aai.harness.tools.run_argv", fake_run)
    notes = java_rules.fill(None, None, Ctx(ws), Hooks(), {"step": 0})
    assert notes and "US-003, US-004" in notes[0]
    svc = (ws / f"src/main/java/com/example/bustripwebapp/service/TripCreateService.java").read_text()
    assert "// AAI rules for US-003, US-004" in svc and "already exists" in svc and "overlaps another one" in svc
    assert "isBefore" in svc and "repository.findAll()" in svc
    test = (ws / "src/test/java/com/example/bustripwebapp/service/TripCreateServiceTest.java").read_text()
    assert test.count("aConflictingTripIsRefused") == 2 and "// US-003, US-004" in test
    assert java_rules.gaps(ws) == {}


def test_the_sample_is_tried_with_false_flags_before_the_checks_are_dropped(tmp_path, monkeypatch):
    ws = _project(tmp_path)
    monkeypatch.setattr(java_rules, "_chat", lambda *a, **k: {
        "code": 'if (trip.getIsDuplicate() != null && trip.getIsDuplicate()) {\n  problems.add("duplicate");\n}'})
    test_rel = "src/test/java/com/example/bustripwebapp/service/TripCreateServiceTest.java"

    def fake_run(policy, argv, timeout=None, cwd="."):
        ok = "Boolean.FALSE" in (ws / test_rel).read_text()  # the valid sample passes only with the flag false
        return ToolResult(ok, "exit code 0" if ok else "aCompleteSampleIsValid FAILED", {"exit_code": 0 if ok else 1})
    monkeypatch.setattr("aai.harness.tools.run_argv", fake_run)
    hooks = Hooks()
    note = java_rules.fill(None, None, Ctx(ws), hooks, {"step": 0})[0]
    assert "added" in note
    assert ("scaffold_rules", {"stories": ["US-003", "US-004"], "kept": True, "checks": [], "sample_flags": "false"}) in hooks.events


def test_checks_that_still_fail_are_removed_and_the_gap_stays(tmp_path, monkeypatch):
    ws = _project(tmp_path)
    svc_rel = "src/main/java/com/example/bustripwebapp/service/TripCreateService.java"
    before = (ws / svc_rel).read_text()
    monkeypatch.setattr(java_rules, "_chat", lambda *a, **k: {"unique": [["busNumber"]]})
    monkeypatch.setattr("aai.harness.tools.run_argv",
                        lambda policy, argv, timeout=None, cwd=".": ToolResult(False, "FAILED", {"exit_code": 1}))
    note = java_rules.fill(None, None, Ctx(ws), Hooks(), {"step": 0})[0]
    assert "removed" in note and (ws / svc_rel).read_text() == before
    assert sorted(java_rules.gaps(ws)) == ["US-003", "US-004"]


def test_unknown_fields_and_bad_ranges_are_ignored():
    code, made = java_rules.cross_code("trip", "Trip", FIELDS, [["nope"], ["busNumber"]],
                                       [{"start": "busNumber", "end": "arrival"}, {"start": "departure", "end": "arrival"}])
    assert made == [{"unique": ["busNumber"]}, {"no_overlap": {"start": "departure", "end": "arrival", "same": []}}]
