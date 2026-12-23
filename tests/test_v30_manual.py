"""fix v30: AAI writes the user manual and the support runbook from the application; searches leave out AAI's saved
copies; a write cannot replace a file through a name that differs only in capital letters."""
import json
import re

import pytest

from aai.harness.policy import Policy, PolicyError
from aai.harness.tools import ToolContext, builtin_registry
from aai.harness import java_app
from aai.pipeline import manual_writer
from aai.pipeline.artifacts import validate
from aai.pipeline.manual import section_ids

from tests.test_v29_language_approval import _pc_like


def test_the_manual_describes_only_what_the_application_has_in_both_languages(tmp_path):
    ws = _pc_like(tmp_path)
    svc = next((ws / "src/main/java").rglob("TripRecordingCreateService.java"))
    svc.write_text(svc.read_text().replace("        // AAI:RULES-END", '        if (tripRecording.getApproved() == null'
                                           ' || !tripRecording.getApproved()) {\n            problems.add("Trip must be'
                                           ' approved");\n        }\n        // AAI:RULES-END'))
    java_app.foundation(ws)
    (ws / "docs/aai/mockups/trip-maintenance.html").write_text("<h1>صيانة الرحلات</h1>", encoding="utf-8")
    docs = manual_writer.build(ws)
    en, ar = docs["en"], docs["ar"]
    assert validate("user_manual", en) == [] and validate("user_manual_ar", ar) == []
    assert section_ids(en) == section_ids(ar)
    ids = section_ids(en)
    assert ids[0] == "home" and {"trip-approval", "trip-recording", "trip-maintenance", "faq", "roles"} <= set(ids)
    approval = en.split("{#trip-approval}")[1].split("\n## ")[0]
    assert "**Approve**" in approval and "Approve: Admin and Fleet Manager." in approval
    assert "- **Trip Id**: text (required)" in approval and "Number of Seats" not in en
    archiving = en.split("{#trip-maintenance}")[1].split("\n## ")[0]
    assert "not available in this version" in archiving and "### Fields" not in archiving
    recording = en.split("{#trip-recording}")[1].split("\n## ")[0]
    assert '"Trip must be approved"' in recording and "approve it on the Trip Approval screen first" in recording
    assert "filled in by the application" in recording
    # the Arabic manual uses the Arabic names of screens, fields and buttons
    assert "## موافقة الرحلة {#trip-approval}" in ar and "**رقم الرحلة**" in ar and "**اعتماد**" in ar
    assert not re.search(r"\b(Trip Id|Budget|Approve)\b", ar)


def test_writing_the_manual_replaces_a_same_name_file_in_other_letters(tmp_path):
    ws = _pc_like(tmp_path)
    java_app.foundation(ws)
    (ws / "docs/aai/user_manual.md").write_text("# 40 lines about one screen\n")
    shot = ws / "docs/aai/evidence/screenshots/_screens_trip_approval_html.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"\x89PNG")
    assert manual_writer.write(ws) == []
    names = sorted(p.name for p in (ws / "docs/aai").glob("*.md"))
    assert "USER_MANUAL.md" in names and "USER_MANUAL.ar.md" in names and "user_manual.md" not in names
    assert (ws / "docs/aai/screenshots/trip-approval.png").is_file()
    assert "![Trip Approval](screenshots/trip-approval.png)" in (ws / "docs/aai/USER_MANUAL.md").read_text("utf-8")


def test_the_runbook_comes_from_the_workspace_without_secrets(tmp_path):
    ws = _pc_like(tmp_path)
    java_app.foundation(ws)
    props = ws / "src/main/resources/application.properties"
    props.write_text(props.read_text() + "spring.datasource.password=hunter2\n")
    text = manual_writer.runbook(ws, "http://prod.example:8080")
    assert validate("support_runbook", text) == []
    assert "http://prod.example:8080" in text and "hunter2" not in text and "Spring Boot" in text
    assert "POST /api/tripapprovals/{id}/approve" in text and "AAI_TEST_USERS" in text


def _ctx(ws):
    return ToolContext(Policy(ws, {"write_file", "search_code", "list_files"}, set(), 60, 10000), task_id=1,
                       project_id=1, services={})


def test_searches_and_listings_leave_out_aai_saved_copies(tmp_path):
    (tmp_path / ".aai_green/task-68/src").mkdir(parents=True)
    (tmp_path / ".aai_green/task-68/src/index.html").write_text('<body data-help-id="home">')
    (tmp_path / "src").mkdir()
    (tmp_path / "src/page.html").write_text('<body data-help-id="trip">')
    reg = builtin_registry()
    out = reg.get("search_code").handler(_ctx(tmp_path), {"query": "data-help-id"}).output
    assert "src/page.html" in out and ".aai_green" not in out
    listing = reg.get("list_files").handler(_ctx(tmp_path), {"path": "."}).output
    assert ".aai_green" not in listing


def test_a_write_through_a_name_in_other_capital_letters_is_refused(tmp_path):
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "docs/aai/USER_MANUAL.md").write_text("# the real manual\n" * 100)
    with pytest.raises(PolicyError, match="USER_MANUAL.md"):
        Policy(tmp_path, {"write_file"}).resolve("docs/aai/user_manual.md", for_write=True)
    with pytest.raises(PolicyError):
        Policy(tmp_path, {"write_file"}).resolve("DOCS/aai/new.md", for_write=True)
    r = builtin_registry().execute(_ctx(tmp_path), "write_file", {"path": "docs/aai/user_manual.md", "content": "x"})
    assert not r.ok and "capital letters" in r.output and (tmp_path / "docs/aai/USER_MANUAL.md").read_text().count("real manual") == 100
    assert Policy(tmp_path, {"write_file"}).resolve("docs/aai/USER_MANUAL.md", for_write=True)
    json.dumps({})  # keeps the import used


def test_the_manual_and_runbook_stages_are_written_by_aai_for_such_an_application(tmp_path):
    from aai.pipeline.engine import PipelineEngine
    ws = _pc_like(tmp_path)
    java_app.foundation(ws)
    done = {}

    class Stub:
        _workspace = staticmethod(lambda p: ws)

        def _set_stage(self, sid, status, **kw):
            done[sid] = (status, kw)

    p = {"context": {"deployments": {"production": {"url": "http://prod:9"}}}}
    assert PipelineEngine._write_document(Stub(), p, {"id": 23, "key": "user_manual"}) is True
    assert done[23][0] == "succeeded" and "Written by AAI" in done[23][1]["message"]
    assert (ws / "docs/aai/USER_MANUAL.ar.md").is_file()
    assert PipelineEngine._write_document(Stub(), p, {"id": 27, "key": "support_handover"}) is True
    assert "http://prod:9" in (ws / "docs/aai/SUPPORT_RUNBOOK.md").read_text(encoding="utf-8")
    # not a scaffolded Spring Boot application: the documentation agent writes them, as before
    other = tmp_path / "py"
    other.mkdir()
    Stub._workspace = staticmethod(lambda p: other)
    assert PipelineEngine._write_document(Stub(), p, {"id": 23, "key": "user_manual"}) is False
