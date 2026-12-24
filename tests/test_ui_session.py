"""In a real browser: the session that ends does not take the page with it, and a trusted device stays signed in."""

import re

from test_ui_browser import BY, app, browser, go, page, ui  # noqa: F401 - fixtures

PW = "Str0ng!Passw0rd#1"


def test_the_password_is_asked_on_top_of_the_page_and_typed_text_stays(app, browser):  # noqa: F811
    f, base = app[0], app[1]
    u = f.users.create("stays", PW, roles=["administrator"], projects=["*"])
    ctx = browser.new_context()
    ctx.set_default_timeout(10_000)
    pg = ctx.new_page()
    pg.goto(base)
    pg.fill(BY("login-username"), "stays")
    pg.fill(BY("login-password"), PW)
    pg.check(BY("login-remember"))
    pg.click(BY("login-submit"))
    pg.wait_for_selector(BY("account-button"))
    cookie = next(c for c in ctx.cookies() if c["name"] == "aai_session")
    assert cookie["httpOnly"] and cookie["expires"] > 0
    pg.reload()
    pg.wait_for_selector(BY("account-button"))

    # the browser is closed and opened again: the cookie is still there
    kept = ctx.storage_state()
    again = browser.new_context(storage_state=kept)
    p2 = again.new_page()
    p2.goto(base)
    p2.wait_for_selector(BY("account-button"))
    p2.click(BY("account-button"))
    p2.wait_for_selector(BY("session-row"))
    again.close()

    pg.evaluate("location.hash = '#/settings'")
    pg.wait_for_selector(BY("settings-form"))
    pg.locator(BY("settings-reports") + " > summary").click()
    pg.fill(BY("setting-reports-organization"), "Roads Authority")
    f.db.execute("DELETE FROM sessions WHERE user_id=?", (u.id,))
    pg.click(BY("settings-save"))
    pg.wait_for_selector(BY("session-dialog"))
    pg.fill(BY("session-password"), "wrong")
    pg.click(BY("session-continue"))
    pg.locator(BY("session-error")).filter(has_text=re.compile(r"\S")).wait_for()
    pg.fill(BY("session-password"), PW)
    pg.click(BY("session-continue"))
    pg.wait_for_selector(BY("session-dialog"), state="detached")
    assert pg.input_value(BY("setting-reports-organization")) == "Roads Authority"
    with pg.expect_response(lambda r: r.request.method != "GET" and r.url.endswith("/api/settings")) as saved:
        pg.click(BY("settings-save"))  # the message "signed in again" may still be there: wait for the answer itself
    assert saved.value.ok
    assert f.settings.get("reports.organization") == "Roads Authority"

    # an idle rule of the organization: a warning first, and one click keeps the person signed in
    f.settings.update({"security": {"sessions": {"idle_minutes": 4}}})
    try:
        pg.reload()
        pg.wait_for_selector(BY("session-warning"))
        pg.click(BY("session-stay"))
        f.settings.update({"security": {"sessions": {"idle_minutes": 0}}})
        pg.reload()
        pg.wait_for_selector(BY("account-button"))
        assert pg.locator(BY("session-warning")).count() == 0
    finally:
        f.settings.update({"security": {"sessions": {"idle_minutes": 0}}, "reports": {"organization": ""}})
    pg.click(BY("logout-button"))
    pg.wait_for_selector(BY("login-submit"))
    pg.reload()
    pg.wait_for_selector(BY("login-submit"))
    assert f.users.sessions.of_user(u.id) == []
    ctx.close()
