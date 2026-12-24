"""In a real browser: check a file with requirements, see what changes, load it, and see it in the delivery."""

import json

from test_ui_browser import BY, app, browser, go, page  # noqa: F401 - fixtures

from tests.test_requirements_package import OVERVIEW, TEMPLATE, epic, package


def test_load_requirements_from_a_file(app, page):  # noqa: F811
    f = app[0]
    pid = f.orchestrator.create_project(name="City Transport", created_by="admin")
    ws = f.orchestrator.workspace(pid)
    (ws / "docs/aai").mkdir(parents=True)
    (ws / "docs/aai/user_stories.json").write_text(json.dumps([TEMPLATE]), encoding="utf-8")
    page.reload()
    go(page, "pipeline")
    page.select_option(BY("project-picker"), str(pid))
    page.click(BY("requirements-package") + " summary")
    pick = page.locator(BY("rp-file"))
    pick.set_input_files({"name": "bad.zip", "mimeType": "application/zip", "buffer": package({"a/user_stories.json": [TEMPLATE]})})
    page.click(BY("rp-check"))
    page.wait_for_selector(BY("rp-result") + " [role=alert]")
    assert "is a template" in page.inner_text(BY("rp-result")) and page.locator(BY("rp-load")).count() == 0
    pick.set_input_files({"name": "dpt.zip", "mimeType": "application/zip", "buffer": package({**OVERVIEW, **epic(1, 1)})})
    page.click(BY("rp-check"))
    page.wait_for_selector(BY("rp-load"))
    assert "2 user stories" in page.inner_text(BY("rp-counts")) and "US-001" in page.inner_text(BY("rp-removed"))
    page.click(BY("rp-load"))
    page.click("dialog[open] .btn.primary, dialog[open] .btn.danger")
    page.wait_for_function("() => document.body.innerText.includes('Requirements loaded')")
    assert [s["id"] for s in json.loads((ws / "docs/aai/user_stories.json").read_text(encoding="utf-8"))] == ["US-DPT-0001", "US-DPT-0002"]
