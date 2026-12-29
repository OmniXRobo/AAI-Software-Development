"""The wizard and the pages of the AI team in a real browser, with a team that really worked (scripted agents, real Git, real builds)."""

from __future__ import annotations

import pytest

from tests.team_crew import REQUEST, Crew
from tests.test_pipeline import MOCKUP
from tests.test_ui_browser import BY, browser, go, page, sign_in, ui  # noqa: F401

PAGES = ["team", "team-manager", "team-board", "team-code", "team-defects", "team-messages", "team-activity"]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    f, server, base, ids = ui.start(tmp_path_factory.mktemp("team") / "home")
    crew = Crew(f)
    def design(c):
        assert c.use("save_artifact", kind="mockup", name="orders", content=MOCKUP).ok
        assert c.use("save_artifact", kind="ui_ux_design", content="# Design\n\n## orders (US-1, US-2)\n\n" + "The page lists the orders with their state and opens one. " * 8).ok
    crew.on["work", "ux"] = design
    crew.start("BA-01", "ARCH-01", "UX-01", "DEV-01", "DEV-02", "TEST-01")

    def broken_test(c):
        """The tester finds that a price below zero is accepted, and reports it with a test that fails."""
        c.write("tests/test_accept_price.py", "from shop.products import save\n\n\ndef test_price():\n    assert save(-1) is None\n")
        r = c.use("defect_log", title="A price below zero is accepted", severity="critical", description="Save a product with the price -1. It is saved; the rule says it is refused.")
        assert r.ok, r.output
        return "Tested; one defect."
    crew.on["work", "test:products"] = broken_test
    crew.on["work", "fix"] = lambda c: c.use("team_message", kind="blocker", to="OWNER", text="May a price be zero?") and None
    crew.go(lambda: crew.e.tasks(crew.tid, "AND kind='fix' AND status='blocked'"), steps=40)
    ids["team"] = crew.pid
    yield f, base, ids, crew
    server.should_exit = True


def choose(pg, app):
    pg.evaluate("id => window.AAI.useProject(id)", app[2]["team"])


def test_a_team_is_set_up_in_the_wizard(app, page):  # noqa: F811
    f = app[0]
    go(page, "projects/new")
    page.click(BY("wizard-next"))
    page.get_by_text("Give the project a name.").wait_for()
    page.fill(BY("project-name"), "Library")
    page.fill(BY("project-description"), REQUEST)
    page.select_option(BY("project-language"), "python")
    page.click(f"{BY('project-more')} summary")
    page.select_option(BY("project-database"), "PostgreSQL")
    page.fill(BY("project-domain"), "Education")
    page.click(BY("wizard-next"))
    page.locator(BY("mode-single-choice")).wait_for(state="attached")
    assert page.is_checked(BY("mode-single-choice"))
    page.click(BY("mode-team"))
    page.click(BY("wizard-next"))
    page.click(BY("count-developer-more"))
    page.fill(BY("count-ui_ux_designer"), "0")
    assert page.inner_text(BY("team-total")) == "6 members"
    page.click(BY("wizard-next"))
    page.click(f"{BY('member-0')} summary")
    page.fill(BY("member-0-name"), "Anna")
    page.click(BY("wizard-next"))
    page.fill(BY("team-modules"), "Loans\nBooks")
    page.click(BY("plan-refresh"))
    page.locator(BY("plan-table")).get_by_text("Build Loans").first.wait_for()
    assert "No UI/UX Designer" in page.inner_text(BY("plan-notes"))
    assert f.db.one("SELECT COUNT(*) AS n FROM projects WHERE name='Library'")["n"] == 0  # nothing is stored before the last button
    page.click(BY("wizard-back"))
    page.wait_for_selector(BY("member-list"))
    assert "Anna" in page.inner_text(BY("member-0"))
    page.click(BY("wizard-next"))
    page.click(BY("team-create-button"))
    page.wait_for_selector(BY("team-stats"))
    p = f.db.one("SELECT * FROM projects WHERE name='Library'")
    team = f.teams.of_project(p["id"])
    assert p["execution_mode"] == "team" and [m["code"] for m in f.teams.members(team["id"])] == ["BA-01", "ARCH-01", "DEV-01", "DEV-02", "DEV-03", "TEST-01"]
    assert f.teams.members(team["id"])[0]["name"] == "Anna" and "Database: PostgreSQL" in team["request"]


def test_an_existing_project_changes_over_after_a_question(app, page):  # noqa: F811
    f, pid = app[0], app[2]["project"]
    go(page, f"projects/{pid}")
    page.click(BY("project-to-team"))
    page.wait_for_selector(BY("change-note"))
    page.click(BY("wizard-next"))
    page.wait_for_selector(BY("member-list"))
    page.click(BY("wizard-next"))
    page.click(BY("team-create-button"))
    page.wait_for_selector(BY("confirm-dialog"))
    page.click(BY("confirm-no"))
    assert not f.teams.of_project(pid)


def test_the_dashboard_shows_the_records(app, page):  # noqa: F811
    _f, _base, _ids, crew = app
    choose(page, app)
    go(page, "team")
    page.wait_for_selector(BY("team-member-table"))
    rows = crew.e.tasks(crew.tid)
    done, count = sum(t["status"] == "completed" for t in rows), sum(t["status"] != "cancelled" for t in rows)
    assert f"{done} / {count}" in page.inner_text(BY("team-stat-done"))
    assert "1 critical" in page.inner_text(BY("team-stat-defects"))
    page.click(BY("member-row-DEV-01"))
    page.wait_for_selector(BY("member-commits"))
    page.click(BY("member-pause"))
    page.wait_for_selector(BY("member-resume"))
    page.click(BY("member-resume"))
    page.wait_for_selector(BY("member-pause"))
    assert crew.e.member(next(m["id"] for m in crew.e.members(crew.tid) if m["code"] == "DEV-01"))["status"] == "active"


def test_the_main_dashboard_and_the_delivery_page_know_the_team(app, page):  # noqa: F811
    row = page.locator(BY(f"live-project-{app[2]['team']}"))
    row.get_by_text("tasks finished").wait_for()
    row.locator("td").nth(1).click()
    page.wait_for_selector(BY("team-stats"))
    go(page, "pipeline")
    page.wait_for_selector(BY("pipeline-team"))


def test_a_task_is_changed_and_a_merge_is_read(app, page):  # noqa: F811
    crew = app[3]
    choose(page, app)
    go(page, "team-board")
    page.wait_for_selector(BY("team-board"))
    t = crew.by_ref("dev:products")
    page.click(BY(f"card-{t['code']}"))
    page.wait_for_selector(BY("task-merges"))
    page.locator(BY("task-merges")).locator("tbody tr a").first.click()
    page.wait_for_selector(BY("merge-diff"))
    assert "+NAME = 'products'" in page.inner_text(BY("merge-diff"))
    page.locator(BY("merge-checks")).locator("tbody button").first.click()
    page.wait_for_selector(BY("check-dialog"))
    page.click(BY("dialog-close"))
    waiting = next(x for x in crew.e.tasks(crew.tid) if x["status"] not in ("completed", "cancelled"))
    go(page, f"team-task/{waiting['id']}")
    page.select_option(BY("task-priority"), "1")
    page.fill(BY("task-due"), "2030-01-31")
    page.click(BY("task-save"))
    page.get_by_text("Saved.").wait_for()
    assert crew.e.task(waiting["id"])["priority"] == 1 and crew.e.task(waiting["id"])["due_at"] == "2030-01-31"


def test_an_approval_shows_the_screens_of_the_design(app, page):  # noqa: F811
    crew = app[3]
    a = next(a for a in crew.f.approvals.list(project_id=crew.pid) if a["title"].endswith("mock-ups"))
    go(page, f"approvals/{a['id']}")
    page.wait_for_selector(BY("team-mockup-frame"))
    assert page.frame_locator(BY("team-mockup-frame")).locator("body [data-testid]").count() > 0
    assert "The page lists the orders" in page.inner_text(BY("approval-document"))


def test_questions_and_defects_are_decided(app, page):  # noqa: F811
    crew = app[3]
    choose(page, app)
    go(page, "team-messages")
    page.locator(BY("messages-waiting")).get_by_text("May a price be zero?").wait_for()
    page.locator(BY("messages-waiting")).get_by_role("button", name="Answer").click()
    page.fill(BY("ask-text"), "Yes, a gift costs nothing.")
    page.click(BY("ask-ok"))
    page.wait_for_selector(BY("messages-waiting"), state="detached")
    d = crew.f.db.one("SELECT * FROM defects WHERE team_task_id IS NOT NULL")
    go(page, "team-defects")
    page.click(BY(f"defect-accept-{d['id']}"))
    page.fill(BY("ask-text"), "Prices are typed by two trained people.")
    page.click(BY("ask-ok"))
    page.get_by_text("Accepted as a risk by admin").wait_for()
    assert crew.f.db.one("SELECT accepted_by FROM defects WHERE id=?", (d["id"],))["accepted_by"] == "admin"


@pytest.mark.parametrize(("width", "lang", "theme"), [(1280, "en", "light"), (390, "ar", "dark"), (1280, "ar", "light")])
def test_the_pages_are_aligned(app, browser, width, lang, theme):  # noqa: F811
    f, base, _ids, crew = app
    ctx = browser.new_context(viewport={"width": width, "height": 900})
    ctx.set_default_timeout(10_000)
    ctx.add_init_script(f"localStorage.setItem('aai.lang','{lang}');localStorage.setItem('aai.theme','{theme}')")
    pg, errors = ctx.new_page(), []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    sign_in(pg, base, "admin")
    choose(pg, app)
    t, m = crew.by_ref("dev:products"), crew.e.members(crew.tid)[3]
    merge = f.db.one("SELECT id FROM team_merges WHERE team_task_id=?", (t["id"],))
    faults = []
    for key in [*PAGES, f"team-task/{t['id']}", f"team-member/{m['id']}", f"team-merge/{merge['id']}", "projects/new"]:
        go(pg, key)
        pg.wait_for_selector(".page .tm > *, .page .tw > *")
        pg.wait_for_timeout(150)
        faults += [f"{key}: {x}" for x in pg.evaluate(ui.ALIGNMENT)]
        seen = pg.evaluate(ui.INSPECT)
        faults += [f"{key}: sideways {seen['sideways']}"] if seen["sideways"] > 0 else []
        faults += [f"{key}: heading {x}" for x in seen["raw"]]
    pg.fill(BY("project-name"), "Aligned")
    pg.fill(BY("project-description"), REQUEST)
    pg.select_option(BY("project-language"), "python")
    for step in ("mode", "roles", "members", "review"):
        pg.click(BY("wizard-next"))
        pg.wait_for_selector(BY(f"wizard-{step}"))
        if step == "mode":
            pg.click(BY("mode-team"))
        if step == "members":
            pg.click(f"{BY('member-0')} summary")
        pg.wait_for_timeout(200)
        faults += [f"{step}: {x}" for x in pg.evaluate(ui.ALIGNMENT)]
        faults += [f"{step}: sideways"] if pg.evaluate("document.documentElement.scrollWidth > innerWidth + 1") else []
    ctx.close()
    assert not errors and not faults, "\n".join([*errors, *faults][:40])
