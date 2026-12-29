"""A redesign asks what should change, and the draft really has those changes."""
import json
import re
import socket
import threading
import time

import pytest

from aai.harness import design_request as d
from aai.harness.design_batches import eligible
from aai.harness.light_design import compose
from test_ui_browser import BY, browser, sign_in, ui  # noqa: F401 - fixtures

LOGIN = ('<html lang="ar" dir="rtl"><head><title>x</title><style>.a{color:red}</style></head><body><h1>Screen 1</h1><form>'
         '<label for="n">رقم السائق</label><input id="n" data-testid="driver-number"><label>Password <input type="password" data-testid="pw"></label>'
         '<div><label>City:</label><select data-testid="city"><option>Dubai</option></select></div><button data-testid="go">Save</button></form></body></html>')
TRIPS = '<html><body><h1>Trips</h1><form><label>Trip ID</label><input data-testid="trip"><label>Date</label><input data-testid="date"></form></body></html>'
STORIES = [{"id": "US-1", "epic": "Drivers", "feature": "Access", "title": "Driver signs in", "as_a": "driver", "i_want": "to sign in", "so_that": "I see my trips",
            "acceptance_criteria": ["Given a driver, when the password is right, then the home page opens"]}]
ASK = "Green buttons, menu at the top. Call screen-1 Driver home. Add a mobile number after the driver number. Remove the password."


def wish(text=ASK, screens="all"):
    return f"Changes requested by the person (screens: {screens}):\n{text}\n[end of changes]\n\nCompose complete requirement-specific application screens."


CHANGES = [
    {"quote": "Green buttons", "op": "colour", "part": "buttons", "value": "green"}, {"quote": "menu at the top", "op": "menu", "value": "top"},
    {"quote": "Call screen-1 Driver home", "op": "title", "screen": "screen-1", "value": "Driver home", "translation": "الصفحة الرئيسية للسائق"},
    {"quote": "Add a mobile number after the driver number", "op": "add", "screen": "all", "value": "Mobile number", "type": "tel", "after": "Driver number", "translation": "رقم الجوال"},
    {"quote": "Remove the password", "op": "impossible"}, {"quote": "A chart would be useful", "op": "kind", "screen": "trips", "value": "analytics"}]


def model(body):
    """A local model that answers both questions of a redesign."""
    if "Split the request into single changes" in body["messages"][0]["content"]:
        return json.dumps({"changes": CHANGES})
    return json.dumps({"layout": "form", "story_ids": ["US-1"], "translations": {"Password": "كلمة المرور"}, "prototype": {}})


@pytest.fixture
def studio(factory, fake_server):
    """A project with two approved screens and a model that understands the request."""
    fake_server.replies = model
    pid = factory.orchestrator.create_project(name="Dubai Public Transport", description="", created_by="admin")
    docs = factory.orchestrator.workspace(pid) / "docs/aai"
    (docs / "mockups").mkdir(parents=True)
    (docs / "mockups/screen-1.html").write_text(LOGIN, "utf-8")
    (docs / "mockups/trips.html").write_text(TRIPS, "utf-8")
    (docs / "REQUIREMENTS.md").write_text("# Requirements\n\n" + "Drivers sign in and see their trips. " * 20, "utf-8")
    (docs / "user_stories.json").write_text(json.dumps(STORIES), "utf-8")
    (docs / "test_cases.json").write_text(json.dumps([{"id": "TC-1", "story_id": "US-1", "title": "Sign in"}]), "utf-8")
    return factory, pid, docs


def draft(studio, instructions):
    f, pid, docs = studio
    tid = f.orchestrator.create_task(project_id=pid, title="Enterprise UI/UX redesign", agent_id="ui_ux_design", instructions=instructions, created_by="admin", max_attempts=1)
    f.orchestrator.run_until_idle()
    row = f.db.one("SELECT data FROM task_events WHERE task_id=? AND kind='design_request' ORDER BY id DESC LIMIT 1", (tid,))
    return f.orchestrator.task(tid), docs / f"design_drafts/{tid}", json.loads(row["data"]) if row else None


def test_the_request_is_found_in_the_task():
    assert d.split(wish("Blue\nlarge text", "screen-1")) == ("Blue\nlarge text", "Compose complete requirement-specific application screens.", ["screen-1"])
    assert d.split(wish())[2] is None
    assert d.split("Compose complete requirement-specific application screens using ...")[0] == ""
    assert d.split("Redesign with a green header")[0] == "Redesign with a green header"  # typed on the form "Start a task"


def test_the_draft_has_the_changes_and_says_what_was_not_done(studio):
    task, folder, told = draft(studio, wish())
    assert task["status"] == "succeeded", task["error"]
    page = (folder / "mockups/screen-1.html").read_text("utf-8")
    assert "Driver home" in re.search(r"<h1>.*?</h1>", page, re.S)[0] and "Screen 1<" not in page
    assert re.search(r'driver-number.*Mobile number.*رقم الجوال.*type="tel".*data-testid="pw"', page, re.S)
    assert "#1b7f4b" in page and "flex-direction:row" in page
    assert '<span class="aai-en" lang="en">Password' in page  # the model gave this pair the wrong way round
    other = (folder / "mockups/trips.html").read_text("utf-8")
    assert "Driver home" in other and "#1b7f4b" in other and "Mobile number" not in other
    assert {"what": "accent", "value": "#1b7f4b"} in told["done"] and {"what": "field", "value": "Mobile number", "screen": "screen-1"} in told["done"]
    assert told["refused"] == [{"text": "Remove the password", "why": "not_possible"}]
    document = (folder / "UI_UX_DESIGN.md").read_text("utf-8")
    assert "> " + ASK in document and "Remove the password (not possible)" in document
    assert (studio[2] / "mockups/screen-1.html").read_text("utf-8") == LOGIN  # the approved screen is untouched


def test_only_the_chosen_screen_changes(studio):
    _, folder, _ = draft(studio, wish(screens="screen-1"))
    assert "#1b7f4b" in (folder / "mockups/screen-1.html").read_text("utf-8")
    assert "#1b7f4b" not in (folder / "mockups/trips.html").read_text("utf-8")


def test_a_draft_without_changes_works_as_before(studio, fake_server):
    task, folder, told = draft(studio, "Compose complete requirement-specific application screens. redesign")
    assert task["status"] == "succeeded" and told is None and len(fake_server.requests) == 2
    assert "aai-asked" not in (folder / "mockups/trips.html").read_text("utf-8")


def test_an_unreadable_answer_is_not_hidden(studio, fake_server):
    fake_server.replies = lambda body: "I am only a small model"
    task, folder, told = draft(studio, wish())
    assert task["status"] == "failed" and "could not read the requested changes" in task["error"]
    assert not (folder / "mockups").exists() and told["text"] == ASK


def test_a_change_that_breaks_a_screen_is_left_out(studio, fake_server, monkeypatch):
    monkeypatch.setattr(d, "change_screen", lambda source, data: (source.replace('data-testid="pw"', ""), None, [{"what": "label", "value": "a → b"}], []))
    task, folder, told = draft(studio, wish(screens="screen-1"))
    assert task["status"] == "succeeded", task["error"]
    assert 'data-testid="pw"' in (folder / "mockups/screen-1.html").read_text("utf-8")
    assert {"text": "a → b", "why": "breaks_screen", "screen": "screen-1"} in told["refused"]


def test_a_part_that_the_model_skips_is_asked_again_and_then_named():
    asked = []

    class Gateway:
        def chat(self, purpose, request, required=None):
            asked.append(request.messages[1].content)
            return type("Answer", (), {"content": json.dumps({"changes": CHANGES[:1] if len(asked) == 1 else CHANGES[1:2]})})
    agent = type("Agent", (), {"model_purpose": "design", "required_capabilities": []})
    got = d.understand(Gateway(), agent, str, "Green buttons, menu at the top. Bigger logo please", {"screen-1": LOGIN})
    assert got["look"] == {"accent": "#1b7f4b", "menu_position": "top"} and got["refused"] == [{"text": "Bigger logo please", "why": "not_understood"}]
    assert "Green" not in asked[1] and "menu at the top" in asked[1]


def test_labels_fields_and_order_of_one_screen():
    page, layout, done, refused = d.change_screen(LOGIN, {
        "labels": {"Driver number": "Employee number", "City": "Emirate", "Nothing": "X"}, "layout": "details", "order": ["Emirate", "Password"],
        "add": [{"label": "Shift", "type": "select", "options": ["Day", "Night"]}, {"label": "Password"}, {"label": "Print", "type": "button"}, {"label": "<b>", "type": "text"}]})
    assert [f["label"] for f in d.fields(page)] == ["Emirate", "Password", "Employee number", "Shift"]
    assert layout == "details" and "<option>Night</option>" in page and page.index(">Print<") > page.index(">Save<")
    assert set(re.findall(r'data-testid="([^"]+)"', LOGIN)) <= set(re.findall(r'data-testid="([^"]+)"', page))
    assert [(r["text"], r["why"]) for r in refused] == [("Nothing → X", "not_on_screen"), ("Password", "already_there")]
    assert {x["what"] for x in done} == {"label", "field", "button", "order", "layout"}


def test_the_kind_that_a_person_asks_for_counts_more_than_the_name():
    assert "aai-layout-list" in compose(TRIPS, "trip-approval", ["trip-approval"], d.Asked("list"))
    assert "aai-layout-approval" in compose(TRIPS, "trip-approval", ["trip-approval"], "list")


def test_only_known_values_reach_the_page():
    look, refused = d.check_look({"accent": "red;}body{display:none", "menu": "#fff", "spacing": "compact", "corners": "soft", "font": "x", "brand": "<script>"})
    assert look == {"menu": "#ffffff", "spacing": "compact"} and [r["text"][:6] for r in refused] == ["accent", "font: ", "brand:"]
    for c in ("#ffffff", "#f2c230", "#777777", "#1b7f4b", "#000000"):
        a, b = sorted((d.luminance(c), d.luminance(d.ink(c))))
        assert (b + .05) / (a + .05) >= 4.5


def test_the_studio_asks_and_shows_the_answer(studio, browser):  # noqa: F811
    import uvicorn
    from aai.web.server import create_app
    f, pid, _ = studio
    f.users.create("admin", ui.PW, roles=["administrator"], projects=["*"])
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(f, start_workers=False), port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(.05)
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    try:
        ctx.set_default_timeout(10_000)
        pg = ctx.new_page()
        sign_in(pg, f"http://127.0.0.1:{port}", "admin")
        pg.evaluate("location.hash = '#/uiux'")
        pg.click(BY("studio-redesign"))
        pg.click(BY("redesign-create"))  # nothing written yet
        assert pg.is_visible(BY("redesign-missing")) and not f.orchestrator.tasks(pid)
        pg.click(BY("redesign-back"))
        assert not f.orchestrator.tasks(pid)
        pg.click(BY("studio-redesign"))
        pg.fill(BY("redesign-changes"), ASK)
        pg.click(BY("redesign-create"))
        pg.wait_for_selector(BY("redesign-dialog"), state="detached")
        pg.wait_for_selector(BY("toast"))
        task = f.orchestrator.tasks(pid)[0]
        assert d.split(task["instructions"])[0] == ASK and d.split(task["instructions"])[2] is None
        f.orchestrator.run_until_idle()
        pg.reload()
        pg.wait_for_selector(BY("studio-request"))
        assert "Mobile number" in pg.inner_text(BY("studio-done")) and "Remove the password" in pg.inner_text(BY("studio-not-done"))
        assert "dr_" not in pg.inner_text(BY("studio-request"))
        pg.click(BY("studio-redesign"))  # the next draft starts from what was asked before
        assert pg.input_value(BY("redesign-changes")) == ASK and str(task["id"]) in pg.inner_text(BY("redesign-earlier"))
        pg.click(BY("redesign-back"))
        pg.click(BY("studio-redesign"))
        pg.click(BY("redesign-plain"))
        pg.wait_for_selector(BY("redesign-dialog"), state="detached")
        pg.wait_for_function("n => document.querySelectorAll('[data-testid=toast]').length", arg=0)
        deadline = time.time() + 5
        while len(f.orchestrator.tasks(pid)) < 2 and time.time() < deadline:
            time.sleep(.05)
        assert d.split(f.orchestrator.tasks(pid)[0]["instructions"])[0] == ""
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(10)


def test_a_request_from_the_studio_is_a_redesign(studio):
    f, pid, _ = studio
    policy = type("P", (), {"workspace": f.orchestrator.workspace(pid).resolve(), "resolve": lambda self, p: self.workspace / p})()
    assert eligible({"title": "Enterprise UI/UX redesign", "instructions": wish(), "created_by": "admin"}, type("C", (), {"policy": policy})())


@pytest.mark.parametrize("changes", [
    [{"quote": "icons for every menu entry", "op": "impossible"}, {"quote": "a professional look for the pages", "op": "theme", "value": "enterprise"}],
    [{"quote": "icons for every menu entry", "op": "add", "screen": "all", "value": "Icons", "type": "button"}], []])
def test_icons_in_the_menu_and_a_premium_look_are_understood_whatever_the_model_makes_of_them(fake_server, factory, changes):
    fake_server.replies = lambda body: json.dumps({"changes": changes})
    agent = factory.orchestrator.catalog.spec("ui_ux_design", factory.orchestrator.harness_cfg)
    got = d.understand(factory.gateway, agent, lambda t: t, "icons for every menu entry and a professional look for the pages", {"trips": TRIPS})
    assert got["look"] == {"theme": "premium"} and got["icons"] and not got["refused"] and not got["pages"]


def test_other_words_are_no_wish_for_a_premium_look():
    assert not d.premium("Call it Premium customers") and not d.menu_icons("remove the icons from the menu") and not d.menu_icons("an icon on the Save button")
    assert d.premium("تصميم فاخر للصفحات") and d.menu_icons("أيقونات في القائمة")
    page = d.look_css({"theme": "premium"})
    assert "#10253b" in page and "color:#ffffff" in page
