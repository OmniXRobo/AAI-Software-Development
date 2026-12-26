"""The application designer in a real browser: drag and drop, the keyboard, names that follow, undo, saving, approval and the comparison."""

import pytest
from test_ui_browser import BY, app, browser, browser_or_skip, go, page, sign_in  # noqa: F401 - fixtures
from test_ui_projects import choose

from aai.engineering import blueprint
from aai.generators import references

TABS = ("overview", "tables", "screens", "menu", "dashboard", "flows", "rules", "roles", "connections", "technology", "versions", "build", "document")


def start(f, name="hrms"):
    """Each test has its own newest draft in project 2."""
    for v in f.models.versions(2, "blueprint"):
        if v["status"] == "draft":
            f.models.decide(v["id"], "rejected", by="somebody", comment="For the next test")
    return f.models.save(2, "blueprint", "application", name, references.REFERENCES[name](), by="omar")


def show(pg, tab, table=None):
    if pg.locator(BY("bp-bar")).count() == 0:
        go(pg, "blueprint")
        choose(pg, 2)
        pg.wait_for_selector(BY("bp-bar"))
    pg.click(BY(f"bp-tab-{tab}"))
    if table and tab == "tables":
        pg.click(BY(f"ds-table-{table}"))
    elif table:
        pg.select_option(BY("ds-table"), table)


def saved(f, pg):
    pg.click(BY("bp-save"))
    pg.wait_for_function("() => document.querySelector(\"[data-testid='bp-dirty']\").textContent === ''")
    return f.models.get(f.models.versions(2, "blueprint")[0]["id"])["body"]


def names(pg, box, start_of):
    return [x.removeprefix(start_of) for x in pg.locator(f"{BY(box)} > [data-item]").evaluate_all("a => a.map((x) => x.dataset.testid)")]


def drag(pg, what, where, x=0.5, y=0.5):
    box = pg.locator(BY(where)).bounding_box()
    pg.locator(BY(what)).drag_to(pg.locator(BY(where)), source_position={"x": 12, "y": 12}, target_position={"x": box["width"] * x, "y": box["height"] * y})


@pytest.mark.parametrize("name", sorted(references.REFERENCES))
def test_looking_changes_nothing(app, page, name):  # noqa: F811
    """Open every part and every item of a complete blueprint: nothing is unsaved afterwards, so no editor writes by itself."""
    start(app[0], name)
    show(page, "overview")
    for tab in TABS:
        page.click(BY(f"bp-tab-{tab}"))
        page.wait_for_function("() => document.querySelector('.bp-body').children.length > 0")
        tiles, i = page.locator(".bp-body [role=button][data-testid^=ds-]"), 0
        while i < tiles.count():  # their number changes with the chosen table
            tiles.nth(i).click(position={"x": 6, "y": 6})
            i += 1
        assert page.inner_text(BY("bp-dirty")) == "", tab
        assert "not defined" not in page.inner_text(".bp-body"), tab
    assert page.locator(BY("toast-error")).count() == 0


def test_a_field_is_dragged_to_another_section_and_into_the_list(app, page):  # noqa: F811
    start(app[0])
    show(page, "screens", "employee")
    drag(page, "ds-cell-email", "ds-zone-1", 0.98, 0.98)
    assert names(page, "ds-zone-1", "ds-cell-")[-1] == "email" and "email" not in names(page, "ds-zone-0", "ds-cell-")
    drag(page, "ds-cell-email", "ds-palette")  # off the form
    assert names(page, "ds-palette", "ds-rest-") == ["email"]
    drag(page, "ds-rest-email", "ds-zone-0", 0.02, 0.02)
    assert names(page, "ds-zone-0", "ds-cell-")[0] == "email"
    page.click(BY("ds-view-list"))
    before = names(page, "ds-columns", "ds-column-")
    drag(page, "ds-rest-email", "ds-columns", 0.01)
    assert names(page, "ds-columns", "ds-column-") == ["email", *before]
    body = saved(app[0], page)
    assert body["screens"]["employee"]["sections"][0]["fields"][0] == "email" and body["screens"]["employee"]["columns"][0] == "email"
    assert blueprint.problems(body) == []


def test_everything_moves_with_the_keyboard_too(app, page):  # noqa: F811
    start(app[0])
    show(page, "screens", "employee")
    first = names(page, "ds-zone-0", "ds-cell-")
    page.focus(BY(f"ds-cell-{first[0]}"))
    page.keyboard.press("Alt+ArrowRight")
    assert names(page, "ds-zone-0", "ds-cell-")[:2] == [first[1], first[0]]
    page.keyboard.press("Alt+ArrowLeft")  # the focus stays on the moved field
    assert names(page, "ds-zone-0", "ds-cell-") == first
    page.focus(BY(f"ds-cell-{first[0]}"))
    page.keyboard.press("Enter")
    page.select_option(BY("ds-place"), "1")
    assert first[0] in names(page, "ds-zone-1", "ds-cell-")
    page.click(BY("bp-undo"))
    assert first[0] in names(page, "ds-zone-0", "ds-cell-")
    page.click(BY("bp-redo"))
    assert first[0] in names(page, "ds-zone-1", "ds-cell-")
    page.click(BY("ds-up"))
    assert names(page, "ds-zone-1", "ds-cell-")[-2] == first[0]


def test_a_new_name_is_followed_everywhere_and_a_removal_says_what_else_went(app, page):  # noqa: F811
    f = app[0]
    start(f, "procurement")
    show(page, "tables", "request_line")
    page.click(BY("ds-field-quantity"))
    page.click(BY("ds-field-rename"))
    page.fill(BY("ds-new-name"), "pieces")
    page.click(BY("ds-new-ok"))
    page.wait_for_selector(BY("ds-field-pieces"))
    page.fill(BY("ds-label"), "Pieces")
    assert "Pieces" in page.inner_text(BY("ds-field-pieces"))
    body = saved(f, page)
    assert body["fields"]["request_line"]["amount"]["compute"]["fields"] == ["pieces", "unit_price"] and blueprint.problems(body) == []
    page.click(BY("ds-field-remove"))
    page.click(BY("confirm-yes"))
    page.wait_for_selector(BY("ds-also"))
    assert "amount" in page.inner_text(BY("ds-also"))
    page.click(BY("dialog-close"))
    page.click(BY("bp-undo"))
    page.wait_for_selector(BY("ds-field-pieces"))


def test_a_new_table_with_a_dependent_list_a_total_and_its_rights(app, page):  # noqa: F811
    f = app[0]
    start(f)
    show(page, "tables")
    page.click(BY("ds-add-table"))
    page.fill(BY("ds-new-name"), "office")
    page.click(BY("ds-new-ok"))
    for name, kind, to in (("country", "reference", "country"), ("emirate", "reference", "emirate"), ("seats", "integer", None)):
        page.click(BY("ds-add-field"))
        page.fill(BY("ds-new-name"), name)
        page.select_option(BY("ds-new-type"), kind)
        page.click(BY("ds-new-ok"))
        page.wait_for_selector(BY(f"ds-field-{name}"))
        if to:
            page.select_option(BY("ds-to"), to)
    page.click(BY("ds-field-emirate"))
    page.select_option(BY("ds-depends"), "country")
    page.click(BY("bp-tab-roles"))
    page.click(BY("ds-right-office-hr_officer-create"))
    page.select_option(BY("ds-scope-office-manager"), "department")
    page.click(BY("bp-tab-dashboard"))
    page.click(BY("ds-add-report"))
    page.fill(BY("ds-new-name"), "seats_total")
    page.click(BY("ds-new-ok"))
    page.select_option(BY("ds-report-table"), "office")
    page.select_option(BY("ds-report-measure"), "sum")
    drag(page, "ds-report-seats_total", "ds-reports")
    assert names(page, "ds-reports", "ds-report-") == ["seats_total"]
    body = saved(f, page)
    assert blueprint.problems(body) == []
    assert body["fields"]["office"]["emirate"]["filter_by"] == {"country": "country"} and body["entities"]["office"]["scopes"] == {"manager": "department"}
    assert body["data_model"]["entities"]["office"]["access"]["create"] == ["hr_officer"] and "dashboard" not in body["reports"][-1]
    assert body["modules"][-1]["entities"][-1] == "office"


def test_a_workflow_and_a_rule_are_changed_in_rows(app, page):  # noqa: F811
    f = app[0]
    start(f)
    show(page, "flows")
    page.locator(BY("flow-states") + " [data-k=name]").nth(3).fill("withdrawn")
    page.locator(BY("flow-transitions") + " [data-k=name]").nth(3).fill("run_out")
    page.click(BY("bp-tab-rules"))
    page.locator(BY("rule-conditions") + " [data-k=right]").fill("25")
    body = saved(f, page)
    assert blueprint.problems(body) == []
    assert body["workflows"]["leave"]["states"]["withdrawn"] == {"final": True} and body["workflows"]["leave"]["transitions"]["confirm"]["approvals"]["escalate_after"] == 48
    assert body["workflows"]["leave"]["states"]["submitted"]["timeout"]["transition"] == "run_out" and "withdrawn" in body["entities"]["leave_request"]["locked_states"]
    assert body["business_rules"]["LEAVE-MAX"]["logic"]["when"]["value"] == 25


def test_problems_are_named_and_only_a_person_approves(app, browser):  # noqa: F811
    f, base = app[0], app[1]
    start(f)
    user = f.db.one("SELECT username FROM users WHERE roles LIKE '%architect%' OR roles LIKE '%engineering_manager%'")
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    pg = ctx.new_page()
    try:
        sign_in(pg, base, "admin")
        show(pg, "screens", "employee")
        drag(pg, "ds-cell-code", "ds-palette")
        pg.click(BY("bp-check"))
        pg.wait_for_selector(BY("bp-problems"))
        assert "code" in pg.inner_text(BY("bp-problems"))
        pg.click(BY("bp-undo"))
        pg.click(BY("bp-tab-overview"))
        pg.click(BY("bp-yes-A-1"))
        assert saved(f, pg)["assumptions"][0]["status"] == "approved"
        # Somebody else saves in the meantime: nothing is overwritten.
        pg.fill(BY("bp-name"), "Mine")
        body = references.REFERENCES["hrms"]()
        body["project"]["name"] = "Theirs"
        mid = f.models.versions(2, "blueprint")[0]["id"]
        f.models.save(2, "blueprint", "application", "x", body, by="khalid")
        f.db.execute("UPDATE eng_models SET updated_at='2030-01-01T00:00:00+00:00' WHERE id=?", (mid,))
        pg.click(BY("bp-save"))
        assert "khalid" in pg.inner_text(BY("toast-error"))
        assert f.models.get(mid)["body"]["project"]["name"] == "Theirs"
        assert pg.locator(BY("bp-approve")).count() == 0
    finally:
        ctx.close()
    assert user is None or user["username"]


def test_versions_are_compared_and_the_preview_shows_every_file(app, page):  # noqa: F811
    f = app[0]
    first = start(f)
    f.models.decide(first, "approved", by="somebody")
    show(page, "tables", "employee")
    page.click(BY("ds-field-email"))
    page.click(BY("ds-field-remove"))
    page.click(BY("confirm-yes"))
    page.wait_for_function("() => !document.querySelector(\"[data-testid='ds-field-email']\")")
    saved(f, page)
    page.click(BY("bp-tab-versions"))
    page.locator("[data-testid^='bp-compare-']").first.click()
    page.wait_for_selector(BY("bp-loses"))
    assert "email" in page.inner_text(BY("bp-loses")) and "employee" in page.inner_text(BY("bp-impact"))
    page.click(BY("bp-tab-build"))
    page.click(BY("bp-preview"))
    page.wait_for_selector(BY("bp-files-new"), state="attached")
    page.click(BY("bp-generate"))
    page.wait_for_selector(BY("bp-files-new"), state="attached")
    page.wait_for_function("() => document.querySelector(\"[data-testid='bp-state']\").textContent.includes('matches')")
    assert (f.orchestrator.workspace(2) / "backend/composer.json").is_file()
    page.click(BY("bp-tab-technology"))
    page.click(BY("bp-choose-spring"))
    page.wait_for_selector(BY("bp-stack-spring") + ".on")
    assert saved(f, page)["stack"]["framework"] == "spring"


def test_the_menu_is_arranged(app, page):  # noqa: F811
    f = app[0]
    start(f)
    show(page, "menu")
    drag(page, "ds-entry-country", "ds-module-zone-people", 0.5, 0.05)
    page.focus(BY("ds-module-setup"))
    page.keyboard.press("Alt+ArrowLeft")
    body = saved(f, page)
    assert [m["key"] for m in body["modules"]] == ["setup", "people"] and body["modules"][1]["entities"][0] == "country"
