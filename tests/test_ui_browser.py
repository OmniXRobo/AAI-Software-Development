"""The interface in a real browser: signing in, finding things, tables, dialogs, access and Arabic.

Set AAI_TEST_BROWSER to the full path of a browser to use that one; without it Playwright's own Chromium is used."""
import importlib.util
import os
from contextlib import contextmanager
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
spec = importlib.util.spec_from_file_location("ui_check", Path(__file__).parents[1] / "tools" / "ui_check.py")
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)
BY = "[data-testid='{}']".format


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    f, server, base, ids = ui.start(tmp_path_factory.mktemp("ui") / "home")
    yield f, base, ids
    server.should_exit = True
    f.db.execute("DELETE FROM own_roles")  # roles count in the whole process: the next test file starts without them
    f.own_roles.apply()


@contextmanager
def browser_or_skip():
    with sync_api.sync_playwright() as p:
        path = os.environ.get("AAI_TEST_BROWSER") or next((x for x in ("/opt/pw-browsers/chromium",) if Path(x).is_file()), None)
        try:
            b = p.chromium.launch(executable_path=path)
        except sync_api.Error as e:
            pytest.skip(f"no browser to test with: {str(e).splitlines()[0]}")
        yield b
        b.close()


@pytest.fixture(scope="module")
def browser():
    with browser_or_skip() as b:
        yield b


@pytest.fixture
def page(app, browser):
    """A signed-in administrator. A script error on any screen fails the test."""
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.set_default_timeout(10_000)
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None)
    sign_in(pg, app[1], "admin")
    yield pg
    ctx.close()
    assert not errors


def sign_in(pg, base, user):
    pg.goto(base)
    pg.fill(BY("login-username"), user)
    pg.fill(BY("login-password"), ui.PW)
    pg.click(BY("login-submit"))
    pg.wait_for_selector(BY("dashboard-stats"))


def go(pg, key):
    pg.evaluate("k => { location.hash = '#/' + k; }", key)


def test_dashboard_shows_what_waits_for_the_person(page):
    needs = page.locator(BY("needs-you"))
    assert needs.locator("a").count() >= 3
    needs.locator("a").first.click()
    page.wait_for_selector(BY("approve-button"))


def test_menu_groups_open_and_the_choice_is_kept(page):
    assert page.locator(BY("nav-users")).is_hidden()
    page.click(BY("nav-group-g_admin"))
    page.click(BY("nav-users"))
    page.wait_for_selector(BY("users-table"))
    assert page.locator(BY("nav-users")).get_attribute("aria-current") == "page"
    page.reload()
    page.wait_for_selector(BY("users-table"))
    assert page.locator(BY("nav-users")).is_visible()


def test_go_to_finds_pages_and_tasks_with_the_keyboard(page):
    page.keyboard.press("Control+k")
    page.fill(BY("go-input"), "backup")
    page.keyboard.press("Enter")
    page.wait_for_selector(BY("backup-button"))
    page.keyboard.press("Control+k")
    page.fill(BY("go-input"), "#3 build")
    page.locator(BY("go-item-0")).get_by_text("Build the trip module").wait_for()
    page.keyboard.press("Enter")
    page.wait_for_selector(BY("task-pause-button"))


def test_create_a_project_for_one_agent(app, page):
    go(page, "projects")
    page.click(BY("project-new-button"))
    page.fill(BY("project-name"), "Parking permits")
    page.fill(BY("project-description"), "Staff ask for a permit.")
    page.select_option(BY("project-language"), "python")
    page.click(BY("wizard-next"))
    page.click(BY("project-create-button"))
    page.wait_for_selector(BY("project-summary"))
    assert "Parking permits" in page.inner_text(BY("project-summary"))
    assert page.locator("dialog").count() == 0
    assert app[0].db.one("SELECT name FROM projects ORDER BY id DESC")["name"] == "Parking permits"


def test_table_search_sort_and_pages(page):
    go(page, "audit")
    table = page.locator(BY("audit-table"))
    table.wait_for()
    assert table.locator("tbody tr").count() == 25
    page.get_by_role("button", name="Next").click()
    assert page.get_by_text("26–50 of").is_visible()
    page.fill(BY("audit-table-search"), "project.create")
    assert table.locator("tbody tr").count() in (3, 4)
    head = table.get_by_role("button", name="No.")
    head.click()
    first = int(table.locator("tbody td").first.inner_text())
    head.click()
    assert int(table.locator("tbody td").first.inner_text()) > first
    assert table.locator("th").first.get_attribute("aria-sort") == "descending"
    assert "{" not in table.inner_text()


def test_cancelling_a_task_asks_first(app, page):
    f = app[0]
    go(page, "workflow/4")
    page.click(BY("task-cancel-button"))
    page.click(BY("confirm-no"))
    assert f.orchestrator.task(4)["status"] != "cancelled"
    page.click(BY("task-cancel-button"))
    page.click(BY("confirm-yes"))
    page.wait_for_selector(BY("task-retry-button"))
    assert f.orchestrator.task(4)["status"] == "cancelled"


def test_pipeline_shows_where_it_stopped_and_opens_on_its_own_project(app, page):
    go(page, f"pipeline/{app[2]['pipeline']}")
    page.wait_for_selector(BY("pipeline-overview"))
    assert page.eval_on_selector(BY("project-picker"), "e => e.value") == str(app[2]["project"])
    assert "7 / " in page.inner_text(BY("pipeline-overview"))
    assert "8." in page.inner_text(BY("next-step"))
    assert page.locator(BY("pipeline-stages")).locator("li.current button", has_text="Retry").is_visible()


def test_a_failed_page_says_so_and_can_be_tried_again(page):
    page.route("**/api/users", lambda r: r.fulfill(status=500, json={"detail": "The disk is full"}))
    go(page, "users")
    page.wait_for_selector(BY("page-error"))
    assert "The disk is full" in page.inner_text(BY("page-error"))
    page.unroute("**/api/users")
    page.click(BY("page-retry"))
    page.wait_for_selector(BY("users-table"))


def test_a_slow_page_does_not_write_into_the_next_one(page):
    page.route("**/api/audit", lambda r: (page.wait_for_timeout(600), r.continue_()))
    go(page, "audit")
    page.wait_for_selector(BY("loading"))
    go(page, "help")
    page.wait_for_timeout(1200)
    assert page.locator(BY("audit-table")).count() == 0


def test_files_stay_open_in_tabs_and_text_is_not_lost(page):
    go(page, "projects/1")  # the project opened last is the one the next screens use
    page.locator(BY("project-summary")).get_by_role("link", name="Development Workspace").click()
    page.click(BY("ws-file-src/trip.py"))
    box = page.locator(BY("ws-editor"))
    box.wait_for()
    box.press("End")
    box.type("# seats")
    page.click(BY("ws-file-README.md"))
    page.locator(BY("ws-path"), has_text="README.md").wait_for()
    assert "seats" not in box.inner_text() and page.locator(".ed-tab.dirty").count() == 1
    # another page and back: the open files and the text that was not saved are still there
    go(page, "help")
    page.wait_for_selector(BY("ws-open-files"), state="detached")
    go(page, "workspace")
    page.click(BY("ws-open-src/trip.py"))
    page.locator(BY("ws-path"), has_text="src/trip.py").wait_for()
    assert "seats" in box.inner_text()
    page.click(BY("ws-close-src/trip.py"))  # closing it would lose the text: AAI asks
    page.click(BY("confirm-no"))
    assert "seats" in box.inner_text()
    box.press("Control+s")
    page.wait_for_selector(BY("toast"))
    page.locator(".ed-tab.dirty").wait_for(state="detached")
    page.click(BY("ws-close-src/trip.py"))
    page.wait_for_selector(BY("ws-open-src/trip.py"), state="detached")
    assert page.inner_text(BY("ws-path")) == "README.md"


def test_workspace_folders_problems_git_and_trace(app, page):
    f = app[0]
    ws = f.orchestrator.workspace(1)
    f.git.init(1, "admin")
    (ws / "src/broken.py").write_text("def seats(:\n    pass\n", encoding="utf-8")
    go(page, "projects/1")
    page.locator(BY("project-summary")).get_by_role("link", name="Development Workspace").click()
    page.click(BY("ws-dir-src"))
    assert page.locator(BY("ws-file-src/trip.py")).is_hidden()
    page.click(BY("ws-dir-src"))
    page.click(BY("ws-tab-problems"))
    page.locator(BY("ws-problems")).get_by_role("button", name="src/broken.py:1").click()
    page.locator(BY("ws-path"), has_text="src/broken.py").wait_for()
    page.click(BY("ws-tab-git"))
    page.fill(BY("ws-git-message"), "Add the seat module")
    page.click(BY("ws-git-commit"))
    page.locator(BY("ws-git-log"), has_text="Add the seat module").wait_for()
    page.click(BY("ws-tab-trace"))
    page.wait_for_selector(BY("ws-trace"))
    assert "no result was measured" in page.inner_text(BY("ws-trace-note"))
    page.click(BY("ws-side-agents"))
    assert page.locator(BY("ws-chat")).is_hidden() and page.locator(BY("live-now")).is_visible()


def test_dashboard_is_the_command_centre(page):
    rows = page.locator(BY("deliveries-table") + " tbody tr")
    assert rows.count() >= 3 and "%" in page.inner_text(BY("live-project-1"))
    for part in ("quality", "system-health", "trend", "live-now"):
        page.wait_for_selector(BY(part))
    page.locator(BY("system-health"), has_text="not reachable").wait_for(timeout=15000)  # no model server in this test
    page.locator(".chart-col").last.hover()
    assert "Succeeded" in page.inner_text(".chart-tip")


def test_a_delivery_is_paused_resumed_and_reported(app, page):
    f = app[0]
    pid = f.db.one("SELECT id FROM pipelines WHERE project_id=1 ORDER BY id DESC LIMIT 1")["id"]
    go(page, f"pipeline/{pid}")
    before = f.pipelines.get(pid)["status"]
    page.click(BY("pipeline-pause"))
    page.wait_for_selector(BY("pipeline-resume"))
    assert f.pipelines.get(pid)["status"] == "paused" and "Paused by" in page.inner_text(BY("next-step"))
    page.click(BY("pipeline-resume"))
    page.wait_for_selector(BY("pipeline-pause"))
    assert f.pipelines.get(pid)["status"] == before
    page.click(BY("completion-report") + " summary")
    assert page.inner_text(BY("completion-verdict")) == "Partly completed"
    assert "Done" not in page.inner_text(BY("check-tests"))
    with page.expect_download() as got:
        page.click(BY("report-download"))
    assert got.value.suggested_filename == f"completion-report-{pid}.md"


def test_settings_save_only_what_changed(app, page):
    go(page, "settings")
    page.click(BY("settings-workers") + " summary")
    page.fill(BY("setting-workers-count"), "3")
    with page.expect_request(lambda r: r.method == "PATCH") as sent:
        page.click(BY("settings-save"))
    assert sent.value.post_data_json == {"workers": {"count": 3}}
    page.wait_for_selector(BY("toast"))
    assert app[0].settings.get("workers.count") == 3


def test_arabic_is_right_to_left_and_translated(page):
    page.click(BY("lang-toggle"))
    assert page.evaluate("[document.documentElement.lang, document.documentElement.dir]") == ["ar", "rtl"]
    go(page, "workflow")
    page.wait_for_selector(BY("lane-waiting_approval"))
    assert "بانتظار الموافقة" in page.inner_text(BY("lane-waiting_approval"))
    sidebar, main = page.locator("#sidebar").bounding_box(), page.locator("#page").bounding_box()
    assert sidebar["x"] > main["x"]


def test_a_developer_sees_only_what_the_role_allows(app, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.set_default_timeout(10_000)
    pg = ctx.new_page()
    sign_in(pg, app[1], "omar")
    assert pg.locator(BY("nav-users")).count() == 0 and pg.locator(BY("nav-settings")).count() == 0
    go(pg, "users")
    pg.wait_for_selector(BY("page-error"))
    go(pg, "projects")
    pg.wait_for_selector(BY("projects-table"))
    assert "Clinic" not in pg.inner_text("#page")
    ctx.close()


def test_the_menu_is_a_drawer_on_a_small_screen(app, browser):
    ctx = browser.new_context(viewport={"width": 768, "height": 1000})
    ctx.set_default_timeout(10_000)
    pg = ctx.new_page()
    sign_in(pg, app[1], "admin")
    assert pg.locator("#sidebar").is_hidden()
    pg.click(BY("sidebar-toggle"))
    pg.click(BY("nav-projects"))
    pg.wait_for_selector(BY("projects-table"))
    assert pg.locator("#sidebar").is_hidden()
    ctx.close()
