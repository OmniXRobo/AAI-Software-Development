"""In a real browser: one project list for every page, what agents do now, the approval mode, editing, running and
debugging in the workspace, and the stand-up page."""

import re
import time

from test_ui_browser import BY, app, browser, go, page  # noqa: F401 - fixtures


def choose(pg, value):
    pg.select_option(BY("project-picker"), str(value))


def chosen(pg):
    pg.wait_for_selector(BY("project-picker"))
    return pg.eval_on_selector(BY("project-picker"), "e => e.value")


MARK, NOW = ".cm-lineNumbers .cm-gutterElement.mark", ".cm-lineNumbers .cm-gutterElement.now"


def line_number(pg, n):
    return pg.locator(".cm-lineNumbers .cm-gutterElement").get_by_text(str(n), exact=True)


def put(f, pid, rel, text):
    p = f.orchestrator.workspace(pid) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def test_the_chosen_project_is_used_on_every_page_and_after_a_reload(app, page):  # noqa: F811
    assert chosen(page) == "all"  # who never chose sees everything on the overview pages
    choose(page, 2)
    page.wait_for_selector(BY("live-project-2"))
    assert page.locator(BY("live-project-1")).count() == 0
    for key, seen in [("projects", "project-summary"), ("workflow", "live-now"), ("approvals", "approvals-table"),
                      ("pipeline", "approval-mode"), ("audit", "audit-table"), ("workspace", "ws-new-file-button")]:
        go(page, key)
        page.wait_for_selector(BY(seen))
        assert chosen(page) == "2", key
    page.reload()
    page.wait_for_selector(BY("ws-new-file-button"))
    assert chosen(page) == "2"
    go(page, "projects")
    page.wait_for_selector(BY("project-summary"))
    assert "Clinic Appointments" in page.inner_text(BY("project-summary"))
    # only this project's data
    titles = {x["title"] for x in app[0].db.query("SELECT title FROM approvals WHERE project_id=2 AND status='pending'")}
    go(page, "approvals")
    page.wait_for_selector(BY("approvals-table"))
    assert page.locator(BY("approvals-table") + " tbody tr").count() == len(titles)


def test_all_projects_shows_every_project_and_is_remembered(app, page):  # noqa: F811
    choose(page, 2)
    page.wait_for_selector(BY("live-project-2"))
    choose(page, "all")
    page.wait_for_selector(BY("live-project-1"))
    assert page.locator("[data-testid^=live-project-]").count() >= 3
    go(page, "projects")
    page.wait_for_selector(BY("projects-table"))
    go(page, "pipeline")
    for pid in (1, 2, 3):
        page.wait_for_selector(BY(f"project-section-{pid}"))
    # an item's address shows its own project and keeps "All projects" for the next page
    go(page, "pipeline/1")
    page.wait_for_selector(BY("pipeline-overview"))
    assert chosen(page) == "1"
    go(page, "workspace")
    page.wait_for_selector(BY("ws-project-2"))
    assert chosen(page) == "all"
    page.click(BY("ws-choose-2"))
    page.wait_for_selector(BY("ws-new-file-button"))
    assert chosen(page) == "2"


def test_changing_the_project_leaves_the_address_of_an_item(app, page):  # noqa: F811
    go(page, "pipeline/1")
    page.wait_for_selector(BY("pipeline-overview"))
    choose(page, 3)
    page.wait_for_function("() => location.hash === '#/pipeline'")
    page.wait_for_selector(BY("approval-mode"))
    assert chosen(page) == "3"


def test_a_running_task_shows_its_time_and_what_it_does(app, page):  # noqa: F811
    f = app[0]
    f.orchestrator.add_event(3, "action", {"step": 4, "tool": "write_file", "args": {"path": "src/Booking.java", "content": "secret text"}})
    choose(page, 3)
    doing = page.locator(BY("live-doing-3"))
    doing.get_by_text("is writing").wait_for()
    assert "src/Booking.java" in doing.inner_text() and "secret text" not in page.inner_text("#page")
    first = page.inner_text(BY("live-time-3"))
    assert re.fullmatch(r"(\d+:)?\d\d:\d\d", first)
    page.wait_for_function("([s, t]) => document.querySelector(s).textContent !== t", arg=[BY("live-time-3"), first], timeout=4000)
    f.orchestrator.add_event(3, "observation", {"step": 4, "tool": "write_file", "ok": True, "output": ""})
    doing.get_by_text("The AI model is writing the next step").wait_for()


def test_fully_automated_mode_is_switched_on_and_production_is_the_release_managers(app, page):  # noqa: F811
    f = app[0]
    choose(page, 2)
    go(page, "projects")
    page.click(BY("approval-mode-change"))
    page.check(BY("mode-autopilot"))
    assert "always approves the production release" in page.locator(BY("mode-production")).inner_text()
    waiting = f.db.one("SELECT COUNT(*) AS n FROM approvals WHERE project_id=2 AND status='pending'")["n"]
    assert waiting
    page.click(BY("mode-save"))
    page.wait_for_function("s => document.querySelector(s)?.textContent === 'Fully automated (no approvals)'", arg=BY("approval-mode-now"))
    assert "admin" in page.inner_text(BY("approval-mode")) and "asks a person" in page.inner_text(BY("approval-mode"))
    assert f.db.one("SELECT COUNT(*) AS n FROM approvals WHERE project_id=2 AND status='pending'")["n"] == 0
    go(page, "approvals")
    page.get_by_text("Approved automatically").first.wait_for()
    page.locator(BY("approvals-decided") + " tbody tr").first.click()
    page.wait_for_selector(BY("approval-automatic"))
    go(page, "projects")
    page.click(BY("approval-mode-change"))
    page.check(BY("mode-semi_automatic"))
    page.click(BY("mode-save"))
    page.wait_for_function("s => document.querySelector(s)?.textContent === 'Ask at every step'", arg=BY("approval-mode-now"))


def test_edit_code_conflict_new_file_and_delete(app, page):  # noqa: F811
    f = app[0]
    put(f, 2, "app/fees.py", "FEE = 10\n")
    choose(page, 2)
    go(page, "workspace")
    page.click(BY("ws-file-app/fees.py"))
    page.wait_for_selector(BY("ws-editor"))
    page.fill(BY("ws-editor"), "FEE = 12\n")
    page.click(BY("ws-save"))
    page.wait_for_selector(BY("ws-by-hand"))
    ws = f.orchestrator.workspace(2)
    assert (ws / "app/fees.py").read_text() == "FEE = 12\n"
    # somebody else changes it: nothing is lost, the person decides
    put(f, 2, "app/fees.py", "FEE = 99\n")
    page.fill(BY("ws-editor"), "FEE = 13\n")
    page.click(BY("ws-save"))
    page.wait_for_selector(BY("ws-conflict"))
    assert (ws / "app/fees.py").read_text() == "FEE = 99\n"
    page.click(BY("ws-mine"))
    page.wait_for_function("() => !document.querySelector('dialog')")
    deadline = time.monotonic() + 10  # the "Saved" note of the first save may still be on the screen: ask the file
    while (ws / "app/fees.py").read_text() != "FEE = 13\n" and time.monotonic() < deadline:
        page.wait_for_timeout(50)
    assert (ws / "app/fees.py").read_text() == "FEE = 13\n"
    page.click(BY("ws-hand-back"))
    page.wait_for_selector(BY("ws-by-hand"), state="detached")
    page.click(BY("ws-new-file-button"))
    page.fill(BY("ws-new-path"), "app/tax.py")
    page.click(BY("ws-new-create"))
    page.wait_for_function("s => document.querySelector(s)?.textContent === 'app/tax.py'", arg=BY("ws-path"))
    assert (ws / "app/tax.py").is_file()
    page.click(BY("ws-delete"))
    page.click(BY("confirm-yes"))
    page.wait_for_selector(BY("ws-file-app/tax.py"), state="detached")
    assert not (ws / "app/tax.py").exists()


def test_pause_the_agents_and_resume_them(app, page):  # noqa: F811
    f = app[0]
    choose(page, 2)
    go(page, "workspace")
    page.click(BY("ws-side-agents"))
    page.click(BY("ws-pause"))
    page.wait_for_selector(BY("live-hold-2"))
    assert f.orchestrator.holds()[2]["by"] == "admin"
    page.click(BY("ws-resume"))
    page.wait_for_selector(BY("live-hold-2"), state="detached")
    assert f.orchestrator.holds() == {}


def test_a_tab_chosen_while_the_workspace_still_loads_stays(app, page):  # noqa: F811
    page.route("**/ws/c*", lambda r: (page.wait_for_timeout(700), r.continue_()))  # conversations and checkpoints answer late
    choose(page, 2)
    go(page, "workspace")
    page.click(BY("ws-tab-run"))
    page.wait_for_timeout(2500)
    assert page.locator(BY("rn-compile")).is_visible()
    page.click(BY("ws-tab-changes"))
    page.click(BY("ws-tab-run"))
    page.wait_for_timeout(1200)
    assert page.locator(BY("rn-compile")).is_visible()


def test_run_and_debug_a_test_from_the_editor(app, page):  # noqa: F811
    f = app[0]
    put(f, 2, "shop/total.py", "def total(prices):\n    amount = 0\n    for p in prices:\n        amount += p\n    return amount\n")
    put(f, 2, "tests/test_total.py", "import sys\nsys.path.insert(0, '.')\nfrom shop.total import total\n\n\ndef test_total():\n    assert total([2, 3]) == 6\n")
    choose(page, 2)
    go(page, "workspace")
    page.click(BY("ws-tab-run"))
    page.wait_for_selector(BY("rn-compile"))
    page.select_option(BY("rn-which"), "tests/test_total.py")
    page.click(BY("rn-test"))
    page.locator(BY("rn-status")).get_by_text("Failed").wait_for(timeout=60_000)
    assert "assert 5 == 6" in page.inner_text(BY("rn-output"))
    assert page.locator(BY("rn-fix")).is_visible()
    # a place in the output opens the file there
    page.locator(BY("rn-output") + " button", has_text="test_total.py").first.click()
    page.wait_for_function("s => document.querySelector(s)?.textContent === 'tests/test_total.py'", arg=BY("ws-path"))
    # stop at a line and look at the values
    page.click(BY("ws-file-shop/total.py"))
    page.wait_for_function("s => document.querySelector(s)?.textContent === 'shop/total.py'", arg=BY("ws-path"))
    line_number(page, 4).click()
    assert "total.py:4" in page.inner_text(BY("rn-marks"))
    page.click(BY("rn-debug_test"))
    page.wait_for_selector(BY("rn-why"), timeout=60_000)
    assert "at your line" in page.inner_text(BY("rn-why"))
    assert "amount" in page.inner_text(BY("rn-values")) and page.locator(NOW).inner_text() == "4"
    page.fill(BY("rn-expr"), "p * 10")
    page.click(BY("rn-eval"))
    page.wait_for_selector(BY("rn-evals"))
    assert "20" in page.inner_text(BY("rn-evals"))
    page.click(BY("rn-do-next"))
    page.locator(NOW, has_text="3").wait_for()
    page.click(BY("rn-stop"))
    page.locator(BY("rn-status")).wait_for(timeout=30_000)
    assert page.locator(BY("rn-why")).count() == 0 and page.locator(NOW).count() == 0


def test_lines_to_stop_at_move_with_the_text(app, page):  # noqa: F811
    put(app[0], 2, "shop/lines.py", "a = 1\nb = 2\nc = 3\n")
    choose(page, 2)
    go(page, "workspace")
    page.click(BY("ws-file-shop/lines.py"))
    page.wait_for_function("s => document.querySelector(s)?.textContent === 'shop/lines.py'", arg=BY("ws-path"))
    line_number(page, 3).click()
    page.wait_for_selector(MARK)
    page.click(BY("ws-editor"))
    page.keyboard.press("Control+Home")
    page.keyboard.press("End")
    page.keyboard.press("Enter")
    assert page.locator(MARK).inner_text() == "4"
    page.keyboard.press("Backspace")
    assert page.locator(MARK).inner_text() == "3"
    page.keyboard.press("F9")
    assert page.locator(MARK).count() == 2


SQUEEZED = ("<html dir=\"rtl\"><head><style>body{color:red}.card{border:1px solid;padding:4px}h1{margin:0}table{width:100%}td{padding:2px}</style></head>"
            "<body><div class=\"card\"><h1>Trips</h1><form><p>One</p><p>Two</p></form></div></body></html>\n")


def test_squeezed_code_is_shown_in_order_and_the_format_button_orders_code(app, page):  # noqa: F811
    f = app[0]
    put(f, 2, "shop/page.html", SQUEEZED)
    put(f, 2, "shop/Order.cs", "class Order{public int Id{get;set;}int Two(int a){if(a>1){return 2;}return a;}}\n")
    choose(page, 2)
    go(page, "workspace")
    page.click(BY("ws-file-shop/page.html"))
    page.wait_for_selector(BY("ws-shown-formatted"))
    ws = f.orchestrator.workspace(2)
    lines = [x.strip() for x in page.locator(BY("ws-editor")).inner_text().splitlines()]
    assert "<h1>Trips</h1>" in lines and (ws / "shop/page.html").read_text() == SQUEEZED
    assert page.locator(".ed-tab.dirty").count() == 0
    page.click(BY("ws-as-stored"))
    page.wait_for_selector(BY("ws-shown-formatted"), state="detached")
    page.click(BY("ws-format"))
    page.wait_for_selector(".ed-tab.dirty")
    page.click(BY("ws-save"))
    page.wait_for_selector(".ed-tab.dirty", state="detached")
    assert "<h1>Trips</h1>\n" in (ws / "shop/page.html").read_text()
    page.click(BY("ws-file-shop/Order.cs"))
    page.wait_for_function("s => document.querySelector(s)?.textContent === 'shop/Order.cs'", arg=BY("ws-path"))
    page.click(BY("ws-format"))
    page.wait_for_selector(".ed-tab.dirty")
    page.click(BY("ws-save"))
    page.wait_for_selector(".ed-tab.dirty", state="detached")
    assert (ws / "shop/Order.cs").read_text().startswith("class Order\n{\n    public int Id{get;set;}\n    int Two(int a)\n    {\n        if(a>1)\n        {\n            return 2;")


def test_on_a_telephone_nothing_covers_the_choice_of_the_project(app, page):  # noqa: F811
    choose(page, 2)
    page.set_viewport_size({"width": 390, "height": 800})
    go(page, "workspace")
    page.locator(BY("ws-pause")).wait_for()
    button, picker = page.locator(BY("ws-pause")).bounding_box(), page.locator(".page-workspace > .picker select").bounding_box()
    assert button["y"] >= picker["y"] + picker["height"]


def test_the_assistant_changes_code_after_a_yes(app, page, monkeypatch):  # noqa: F811
    from aai.llm.types import ChatResponse
    f = app[0]
    put(f, 2, "shop/tax.py", "def tax(price):\n    return price - 5\n")
    said = "The tax was subtracted.\n\nFILE: shop/tax.py\n<<<<<<< SEARCH\n    return price - 5\n=======\n    return price + 5\n>>>>>>> REPLACE\n"
    asked = []
    monkeypatch.setattr(f.gateway, "chat", lambda purpose, req, **kw: (asked.append(req.messages[-1].content), ChatResponse(said, model_id="m1"))[1])
    choose(page, 2)
    go(page, "workspace")
    page.click(BY("ws-file-shop/tax.py"))
    page.wait_for_function("s => document.querySelector(s)?.textContent === 'shop/tax.py'", arg=BY("ws-path"))
    page.locator(BY("ws-sees"), has_text="tax.py").wait_for()
    page.fill(BY("ws-msg"), "The tax is subtracted, fix it")
    page.click(BY("ws-send"))
    page.locator("[data-testid^=ws-code-yes-]").wait_for(timeout=30_000)
    assert "Compiled in a copy" in page.inner_text(BY("ws-check"))
    ws = f.orchestrator.workspace(2)
    assert "price - 5" in (ws / "shop/tax.py").read_text() and "The tax is subtracted, fix it" in asked[0] and "return price - 5" in asked[0]
    page.locator("[data-testid^=ws-code-yes-]").click()
    page.locator(BY("ws-code-state"), has_text="Accepted").wait_for()
    assert "price + 5" in (ws / "shop/tax.py").read_text()
    page.locator(BY("ws-editor"), has_text="price + 5").wait_for()
    page.locator("[data-testid^=ws-code-undo-]").click()
    page.locator(BY("ws-code-state"), has_text="Taken back").wait_for()
    assert "price - 5" in (ws / "shop/tax.py").read_text()


def test_stand_up_page_in_everyday_words(app, page):  # noqa: F811
    choose(page, 1)
    go(page, "standup")
    page.click(BY("su-prepare"))
    page.click(BY("su-start"))
    page.locator(".su-turn").first.wait_for()
    room = page.inner_text(BY("su-room"))
    assert "Agents report only" not in page.inner_text(BY("su-transcript"))
    assert "task_id" not in room and "recipient_type" not in room
    page.select_option(BY("su-action"), "retry")
    options = page.locator(BY("su-arg-task_id") + " option")
    assert options.count() and options.first.inner_text().startswith("#")
