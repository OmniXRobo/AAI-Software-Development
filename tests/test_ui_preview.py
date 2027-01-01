"""The live preview: the built page belongs to the present user interface, it is closed off, and it behaves like the application."""

from __future__ import annotations

import pytest
from test_engineering_models import people  # noqa: F401 - fixture
from test_rules_engine import site  # noqa: F401 - fixture
from test_ui_browser import BY, app, browser, page  # noqa: F401 - fixtures
from test_ui_designer import show, start

from aai.generators import preview, references


def test_the_page_was_built_from_the_present_sources():
    head = (preview.HERE / "app.js").read_text(encoding="utf-8")[:400]
    assert preview.fingerprint() in head, "Run: python tools/ui_preview.py"


def test_the_page_is_public_but_closed(people):  # noqa: F811
    p, at = people, f"/api/projects/{people.pid}/blueprint"
    r = p.writer.get("/designer-preview/index.html")
    rules = r.headers["content-security-policy"]
    assert r.status_code == 200 and "connect-src 'none'" in rules and "sandbox allow-scripts allow-forms" in rules and "allow-same-origin" not in rules
    for name in ("app.js", "start.js", "app.css"):
        assert p.writer.get(f"/designer-preview/{name}").status_code == 200, name
    for name in ("server.ts", "__init__.py", "../__init__.py", "%2e%2e/__init__.py", "fonts/../../__init__.py"):
        assert p.writer.get(f"/designer-preview/{name}").status_code == 404, name
    for name, make in references.REFERENCES.items():
        got = p.writer.post(f"{at}/draft", json={"body": make()}).json()
        assert got["problems"] == [] and {"app", "screens", "look", "css"} <= set(got), name
        assert not {"rules", "workflows"} & set(got["app"])
    broken = references.REFERENCES["hrms"]()
    broken["fields"]["employee"]["email"]["widget"] = "switch"
    assert p.writer.post(f"{at}/draft", json={"body": broken}).json()["problems"]


def inside(pg, frame="ds-frame"):
    pg.wait_for_selector(f"{BY(frame)}[data-ready]")
    pg.wait_for_timeout(800)  # Chrome drops clicks into a frame of another origin that appeared or moved about half a second ago
    return pg.frame_locator(BY(frame))


def test_a_record_is_filled_in_and_saved_in_the_preview(app, page):  # noqa: F811
    f, sent = app[0], []
    start(f, "visa")
    show(page, "screens", "applicant")
    page.click(BY("ds-view-preview"))
    ui = inside(page)
    page.on("request", lambda r: sent.append(r.url))
    assert ui.locator("form").count() >= 1
    # A list that depends on another one offers only what belongs to it, and an earlier choice does not stay.
    country, emirate = ui.get_by_label("Country", exact=True), ui.get_by_label("Emirate", exact=True)

    def offered(x):
        x.click()
        x.locator("xpath=..").locator("[role=option]:not([aria-disabled])").first.wait_for()
        return x.locator("xpath=..").locator("[role=option]:not([aria-disabled])")
    assert offered(country).count() > 1
    offered(country).first.click()
    some = offered(emirate).all_inner_texts()
    offered(emirate).first.click()
    assert emirate.input_value()
    country.fill("")
    offered(country).nth(1).click()
    page.wait_for_timeout(300)
    assert emirate.input_value() == "", "the old choice is gone"
    assert not set(some) & set(offered(emirate).all_inner_texts())
    assert not [u for u in sent if "/api/" in u and "blueprint/draft" not in u and "commander/state" not in u], "the preview talks to nobody"
    page.click(BY("ds-open-open_list"))
    inside(page).locator("table tbody tr").first.wait_for()
    page.select_option(BY("ds-table"), "country")
    page.click(BY("ds-view-preview"))
    ui = inside(page)
    ui.get_by_label("Name", exact=False).first.fill("Atlantis")
    ui.get_by_role("button", name="Save").click()
    ui.get_by_role("heading", name="Atlantis").first.wait_for()
    page.click(BY("ds-view-form"))
    assert page.inner_text(BY("bp-dirty")) == "", "the preview changes nothing in the draft"


@pytest.mark.parametrize("device", ["phone", "tablet"])
def test_arabic_and_dark_fit_on_small_screens(app, page, device):  # noqa: F811
    start(app[0], "procurement")
    show(page, "screens", "supplier")
    page.click(BY("ds-view-preview"))
    page.select_option(BY("ds-try-device"), device)
    page.select_option(BY("ds-try-language"), "ar")
    page.select_option(BY("ds-try-theme"), "dark")
    root = inside(page).locator("html")
    assert root.get_attribute("dir") == "rtl" and root.get_attribute("data-theme") == "dark"
    assert root.evaluate("(e) => e.scrollWidth - e.clientWidth") <= 1, "nothing sticks out"
    assert page.locator(BY("ds-frame")).bounding_box()["width"] <= {"phone": 392, "tablet": 822}[device]
