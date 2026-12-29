"""In a real browser: the page "Share with Claude", from switching on to switching off."""

import httpx

from test_share import KEY, FakeGitHub
from test_ui_browser import BY, app, browser, go, page, ui  # noqa: F401 - fixtures


def test_share_from_on_to_off(app, page):  # noqa: F811
    f, hub = app[0], FakeGitHub()
    f.share.transport = httpx.MockTransport(hub)
    go(page, "share")
    page.select_option(BY("project-picker"), "1")
    page.click(BY("share-look"))
    page.wait_for_selector(BY("share-preview") + " dl")
    page.fill(BY("share-repo"), "mig/history")
    page.fill(BY("share-key"), KEY)
    page.click(BY("share-start"))
    assert "Bus Trip Booking" in page.inner_text(BY("confirm-dialog"))
    page.click(BY("confirm-yes"))
    page.wait_for_selector(BY("share-stop"))
    f.share.wait(1)
    page.wait_for_selector(BY("share-state") + " time, " + BY("share-state") + " >> text=Last change sent")
    assert any(p.startswith("projects/project-1/history/") for p in hub.files())
    assert page.input_value(BY("share-key")) == "" and KEY not in page.content()
    hub.private = False
    page.click(BY("share-send"))
    page.wait_for_selector(BY("share-error"))
    with page.expect_download() as d:
        page.click(BY("share-file"))
    assert d.value.suggested_filename == "aai-project-1-for-claude.zip"
    page.click(BY("share-stop"))
    page.click(BY("confirm-yes"))
    page.wait_for_selector(BY("share-stop"), state="detached")
    assert f.secrets.get("share:1") is None
