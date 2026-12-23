"""fix v28: the generated screens follow AAI's enterprise design (the draft the user saw on the UI/UX Design page),
and the verification reports a built screen that lacks parts of its approved design."""
from aai.harness import java_app, java_ui

from tests.test_java_app import _project

DRAFT = ("<html><body><div class='aai-shell'><aside class='aai-rail'><nav></nav></aside><h2>Selected record</h2>"
         "<input type='search' placeholder='Search preview'><label>Filter by status</label><select></select>"
         "<table><tr><th>Trip ID</th></tr></table></div></body></html>")


def test_the_screens_carry_the_design_parts(tmp_path):
    ws = _project(tmp_path)
    java_app.foundation(ws)
    js = (ws / "src/main/resources/static/aai/app.js").read_text(encoding="utf-8")
    css = (ws / "src/main/resources/static/aai/app.css").read_text(encoding="utf-8")
    for testid in ("navigation", "breadcrumbs", "selected", "search", "status-filter", "records", "form", "not-built", "lang"):
        assert f'"data-testid": "{testid}"' in js, testid
    assert ".aai-shell" in css and "#10263d" in css and "#176b78" in css


def test_a_built_screen_missing_parts_of_its_design_is_named(tmp_path):
    ws = _project(tmp_path)
    (ws / "docs/aai/mockups/driver-list.html").write_text(DRAFT, encoding="utf-8")
    full = ["navigation", "breadcrumbs", "selected", "search", "status-filter", "records", "form"]
    assert java_ui.design_gaps(ws, "driver-list", full) == []
    assert java_ui.design_gaps(ws, "driver-list", ["navigation", "form"]) == [
        "a table of records", "a search box", "a status filter", "a selected-record panel"]
    assert java_ui.design_gaps(ws, "../x", []) == [] and java_ui.design_gaps(ws, "missing", []) == []
