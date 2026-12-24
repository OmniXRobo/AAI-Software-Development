"""In a real browser: second factor, own roles and stand-ins."""

import time

from aai.security.second_factor import STEP, code_at
from test_ui_browser import BY, app, browser, go, page, ui  # noqa: F401 - fixtures

PW = "Str0ng!Passw0rd#1"


def test_second_factor_from_the_account_to_the_next_sign_in(app, browser):  # noqa: F811
    f, base = app[0], app[1]
    u = f.users.create("factor", PW, roles=["viewer"], projects=["*"])
    ctx = browser.new_context()
    ctx.set_default_timeout(10_000)
    pg = ctx.new_page()

    def sign_in():
        pg.goto(base)
        pg.fill(BY("login-username"), "factor")
        pg.fill(BY("login-password"), PW)
        pg.click(BY("login-submit"))
    sign_in()
    pg.click(BY("account-button"))
    pg.click(BY("factor-start"))
    pg.fill(BY("factor-password"), PW)
    pg.click(BY("factor-begin"))
    key = pg.inner_text(BY("factor-key")).replace(" ", "")
    pg.fill(BY("factor-code"), code_at(key, int(time.time() // STEP)))
    pg.click(BY("factor-confirm"))
    recovery = pg.inner_text(BY("factor-recovery")).split()
    assert len(recovery) == 8
    pg.click(BY("factor-done"))
    pg.wait_for_selector(BY("account-dialog") + " .all-good")
    pg.click(BY("dialog-close"))
    pg.click(BY("logout-button"))
    assert not pg.is_visible(BY("login-code"))
    sign_in()
    pg.fill(BY("login-code"), recovery[0])
    pg.click(BY("login-submit"))
    pg.wait_for_selector(BY("account-button"))
    # A role that requires it: nothing else opens before it is set up.
    f.second_factor.remove(u.id)
    f.settings.update({"security": {"second_factor_roles": ["viewer"]}})
    try:
        pg.reload()
        pg.wait_for_selector(BY("factor-required"))
    finally:
        f.settings.update({"security": {"second_factor_roles": []}})
    ctx.close()


def test_an_own_role_is_made_and_deleted(app, page):  # noqa: F811
    go(page, "roles")
    page.click(BY("role-new"))
    page.fill(BY("role-name"), "night_shift")
    page.locator(BY("role-stages") + " input[value=test_cases]").check()
    assert page.locator(BY("role-permissions") + " input[value='users.manage']").count() == 0
    page.click(BY("role-save"))
    page.wait_for_selector(BY("own-role-night_shift"))
    page.click(BY("role-delete-night_shift"))
    page.click(BY("confirm-yes"))
    page.wait_for_selector(BY("own-role-night_shift"), state="detached")


def test_a_stand_in_is_named_and_ended(app, browser):  # noqa: F811
    f, base = app[0], app[1]
    f.users.create("chief1", PW, roles=["technical_lead"], projects=["*"])
    f.users.create("chief2", PW, roles=["qa_lead"], projects=["*"])
    ctx = browser.new_context()
    ctx.set_default_timeout(10_000)
    pg = ctx.new_page()
    pg.goto(base)
    pg.fill(BY("login-username"), "chief1")
    pg.fill(BY("login-password"), PW)
    pg.click(BY("login-submit"))
    pg.wait_for_selector(BY("account-button"))
    pg.goto(f"{base}/#/approvals")
    pg.click(BY("stand-ins") + " > summary")
    pg.click(BY("stand-in-new"))
    pg.select_option(BY("stand-in-person"), "chief2")
    pg.click(BY("stand-in-save"))
    pg.wait_for_selector(BY("stand-in-table"))
    assert "chief2" in pg.inner_text(BY("stand-in-table"))
    pg.locator("[data-testid^=stand-in-end-]").click()
    pg.wait_for_selector(BY("stand-in-table"), state="detached")
    ctx.close()
