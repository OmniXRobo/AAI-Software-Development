"""The problems panel of the workspace (syntax, last runs, security findings) and the trace from story to code and test."""

import json
from pathlib import Path

from aai.pipeline.delivery_report import trace
from aai.storage.db import now_iso


def project(f):
    pid = f.orchestrator.create_project(name="Shop", created_by="admin")
    ws = f.orchestrator.workspace(pid)
    for rel, text in {"shop/good.py": "A = 1\n", "shop/bad.py": "def total(:\n    return 1\n", "conf.json": '{"a": 1,\n}', "app.xml": "<a>\n<b></a>",
                      "tests/test_total.py": "# US-1\nfrom shop import good\n"}.items():
        (ws / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws / rel).write_text(text, encoding="utf-8")
    return pid, ws


class Ran:
    """The runs of a project, as aai/workspace/jobs.py gives them."""

    def __init__(self, *runs):
        self.runs = [{"id": i, "kind": k, "status": s, "output": o} for i, (k, s, o) in enumerate(runs)]

    def list(self, pid):
        return self.runs

    def get(self, jid):
        return type("Job", (), {"view": lambda _self: self.runs[jid]})()


def found(f, pid):
    return {(r["source"], r["file"], r["line"]) for r in f.diagnostics.list(pid)["problems"]}


def test_syntax_mistakes_are_found_and_disappear_when_corrected(factory):
    pid, ws = project(factory)
    assert found(factory, pid) == {("syntax", "shop/bad.py", 1), ("syntax", "conf.json", 2), ("syntax", "app.xml", 2)}
    (ws / "shop/bad.py").write_text("def total():\n    return 1\n", encoding="utf-8")
    (ws / "conf.json").write_text('{"a": 1}', encoding="utf-8")
    (ws / "app.xml").write_text("<a/>", encoding="utf-8")
    assert found(factory, pid) == set()


def test_errors_of_the_last_run_name_the_file_and_line(factory):
    pid, _ws = project(factory)
    factory.diagnostics.jobs = Ran(
        ("test", "failed", 'Traceback (most recent call last):\n  File "/tmp/run/shop/good.py", line 7, in total\n    x\n  File "/usr/lib/python3/json.py", line 9\nValueError: no price\n'
                           "tests/test_total.py:5: AssertionError\nshop/good.py:3: a note, not a mistake\n"),
        ("test", "failed", "tests/test_total.py:99: AssertionError: an older run\n"),
        ("compile", "succeeded", "shop/good.py:4: error\n"))
    runs = {(r["file"], r["line"], r["message"]) for r in factory.diagnostics.list(pid)["problems"] if r["source"] != "syntax"}
    assert runs == {("shop/good.py", 7, "ValueError: no price"), ("tests/test_total.py", 5, "tests/test_total.py:5: AssertionError")}


def test_only_open_findings_of_the_latest_scan_are_shown(factory):
    pid, _ws = project(factory)
    for line in (3, 8):
        sid = factory.db.execute("INSERT INTO security_scans (project_id, status, created_by, started_at) VALUES (?,?,?,?)", (pid, "completed", "admin", now_iso())).lastrowid
        for status, at in (("open", line), ("fixed", line + 1)):
            factory.db.execute("INSERT INTO security_findings (scan_id, project_id, tool, rule, severity, file, line, message, fingerprint, status) VALUES (?,?,?,?,?,?,?,?,?,?)",
                               (sid, pid, "aai", "sql-injection", "high", "shop/good.py", at, "Text is put into SQL", f"f{sid}{at}", status))
    assert {x for x in found(factory, pid) if x[0] == "security"} == {("security", "shop/good.py", 8)}


def test_trace_shows_files_and_tests_and_never_a_result_that_was_not_measured(factory):
    _pid, ws = project(factory)
    docs = Path(ws) / "docs/aai"
    docs.mkdir(parents=True)
    (docs / "user_stories.json").write_text(json.dumps([{"id": "US-1", "title": "Total"}, {"id": "US-2", "title": "Discount"}]), encoding="utf-8")
    (docs / "dev_plan.json").write_text(json.dumps([{"id": "D1", "title": "Total", "status": "done", "stories": ["US-1"], "files": ["shop/good.py"]}]), encoding="utf-8")
    got = trace(ws)
    one, two = got["stories"]
    assert got["verified_at"] is None
    assert (one["code"], one["tests"], one["result"], one["status"]) == (["shop/good.py"], ["tests/test_total.py"], "not run", "partial")
    assert two["status"] == "not implemented"
    (docs / "evidence").mkdir()
    (docs / "evidence/EVIDENCE.json").write_text(json.dumps({"started": "2026-12-24T08:00:00", "traceability": [{"story": "US-1", "result": "passed", "status": "implemented"}]}), encoding="utf-8")
    got = trace(ws)
    assert got["verified_at"] and got["stories"][0]["result"] == "passed" and got["stories"][1]["result"] == "not run"
