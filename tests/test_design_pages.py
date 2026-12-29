"""A redesign of screens that AAI described: the English pages are English, the Arabic pages are Arabic, and there is one menu.

Found with the 33 screens of a driver module: every page of the draft had two menus with both languages mixed, and each screen was in the list twice."""
import json
import re
import socket
import threading
import time
from html import unescape

import pytest

from aai.harness import design_pages as pages
from aai.harness import design_request as d
from aai.harness import screen_html
from test_design_request import STORIES, draft, wish
from test_ui_browser import BY, browser, sign_in, ui  # noqa: F401 - fixtures

ASK = "make proper english menu with english pages of pages now it shows engish menu with arabic pages and for arabic menu show the arabic pages"
ARABIC = re.compile(r"[\u0600-\u06ff]")
IDS = r'data-testid="([^"]+)"'


def screen(n):
    """Every third screen lacks Arabic words and every fifth has an Arabic title in the English place, as small models write them."""
    arabic, swapped = bool(n % 3), n % 5 == 0
    made = {"id": f"screen-{n}", "stories": ["US-1"], "covers": {"US-1": "Here."}, "purpose": "Keep records.", "roles": ["Officer"], "layout": ("list", "form", "details")[n % 3],
            "title": f"وثيقة {n}" if swapped else f"Document Expiry {n}", "title_ar": f"انتهاء الوثيقة {n}" if arabic and not swapped else "",
            "fields": [{"label": "Driver number", "label_ar": "رقم السائق" if arabic else "", "type": "text", "required": True, "options": [], "validation": "", "sample": "D-1001", "editable": True},
                       {"label": "Depot", "label_ar": "", "type": "select", "required": False, "options": ["Al Barsha", "Jebel Ali"], "validation": "", "sample": "", "editable": True}],
            "columns": [{"label": "Driver", "label_ar": "السائق"}, {"label": "Status", "label_ar": "الحالة" if arabic else ""}], "rows": [["Sample One", "Active"], ["Sample Two", "Expired"]],
            "actions": [{"label": "Save", "label_ar": "حفظ" if arabic else "", "kind": "primary", "story": "US-1"}], "messages": [{"kind": "success", "text": "Saved.", "text_ar": ""}]}
    screen_html.give_test_ids(made)
    return made


def translate(text):
    return f"Text {re.sub(r'[^0-9]', '', text) or len(text)}" if ARABIC.search(text) else "ترجمة " + "".join(chr(0x0627 + ord(c) % 20) for c in text)


class LocalModel:
    def __init__(self, changes=(), silent=()):
        self.changes, self.silent, self.asked = list(changes), silent, []

    def __call__(self, body):
        system, user = body["messages"][0]["content"], body["messages"][1]["content"]
        self.asked.append(system[:30])
        if "Split the request into single changes" in system:
            return json.dumps({"changes": self.changes})
        assert system.startswith("Translate short texts"), system[:200]  # no call for a single screen
        return json.dumps({"translations": {n: translate(t) for n, t in json.loads(re.search(r"\{.*\}", user, re.S)[0]).items() if t not in self.silent}}, ensure_ascii=False)


@pytest.fixture
def module(factory, fake_server):
    def start(model, count=33, more=()):
        fake_server.replies = model
        pid = factory.orchestrator.create_project(name="Dubai Public Transport", description="", created_by="admin")
        docs = factory.orchestrator.workspace(pid) / "docs/aai"
        (docs / "mockups").mkdir(parents=True)
        specs = [screen(n) for n in range(1, count + 1)]
        for s in specs:
            for arabic in (False, True):
                html = screen_html.page(s, specs, {}, {"en": "Dubai Public Transport", "ar": "Dubai Public Transport"}, arabic)
                (docs / f"mockups/{s['id']}{'-ar' if arabic else ''}.html").write_text(html, "utf-8")
        for name, html in dict(more).items():
            (docs / f"mockups/{name}.html").write_text(html, "utf-8")
        (docs / "design_screens.json").write_text(json.dumps({"screens": specs, "look": {}, "direction": None}, ensure_ascii=False), "utf-8")
        (docs / "REQUIREMENTS.md").write_text("# Dubai Public Transport\n\n" + "Drivers sign in and see their trips. " * 20, "utf-8")
        (docs / "user_stories.json").write_text(json.dumps(STORIES), "utf-8")
        (docs / "test_cases.json").write_text(json.dumps([{"id": "TC-1", "story_id": "US-1", "title": "Sign in"}]), "utf-8")
        return factory, pid, docs
    return start


def shown(html):
    """What a person reads, without the link to the other language."""
    html = re.sub(r"<style>.*?</style>|<a class=\"btn plain\".*?</a>", "", html, flags=re.S)
    return [unescape(t).strip() for t in re.findall(r">([^<>]+)<", html) if t.strip()]


def test_33_screens_are_english_or_arabic_with_one_menu(module):
    model = LocalModel([{"quote": ASK, "op": "impossible"}])  # what the model on the person's computer answered
    studio = module(model)
    task, folder, told = draft(studio, wish(ASK))
    assert task["status"] == "succeeded", task["error"]
    assert len(list((folder / "mockups").glob("*.html"))) == 66
    for n in range(1, 34):
        en, ar = ((folder / f"mockups/screen-{n}{x}.html").read_text("utf-8") for x in ("", "-ar"))
        assert not [t for t in shown(en) if ARABIC.search(t)]
        assert not [t for t in shown(ar) if re.search(r"[A-Za-z]{2}", t)]
        assert en.count("<nav") == ar.count("<nav") == 1
        assert set(re.findall(r'<li><a href="([^"]+)"', en)) == {f"screen-{i}" for i in range(1, 34)}
        assert set(re.findall(r'<li><a href="([^"]+)"', ar)) == {f"screen-{i}-ar" for i in range(1, 34)}
        before = (studio[2] / f"mockups/screen-{n}.html").read_text("utf-8")
        assert set(re.findall(IDS, before)) == set(re.findall(IDS, en)) == set(re.findall(IDS, ar))
    assert [x["what"] for x in told["done"]] == ["languages"] and told["refused"] == []
    assert len(model.asked) < 12  # and not one or two for every page
    last = studio[0].db.one("SELECT data FROM task_events WHERE task_id=? AND kind='design_progress' ORDER BY id DESC LIMIT 1", (task["id"],))
    assert json.loads(last["data"])["completed"] == json.loads(last["data"])["total"] == 33


def test_other_wishes_change_both_languages(module):
    model = LocalModel([
        {"quote": "green buttons", "op": "colour", "part": "buttons", "value": "green"}, {"quote": "black menu", "op": "colour", "part": "menu", "value": "black"},
        {"quote": "Call screen-1 Driver home", "op": "title", "screen": "screen-1-ar", "value": "Driver home", "translation": "صفحة السائق"},
        {"quote": "Depot is Garage", "op": "label", "screen": "screen-2", "old": "Depot", "value": "Garage", "translation": "المرآب"},
        {"quote": "Add a mobile number after the driver number", "op": "add", "screen": "screen-2", "value": "Mobile number", "type": "tel", "after": "Driver number", "translation": "رقم الجوال"},
        {"quote": "rename Status to Progress on screen-3", "op": "label", "screen": "screen-3", "old": "Status", "value": "Progress"}])
    task, folder, told = draft(module(model, 4), wish("green buttons, black menu. Call screen-1 Driver home. Depot is Garage. Add a mobile number after the driver number. rename Status to Progress on screen-3"))
    assert task["status"] == "succeeded", task["error"]
    read = lambda n: (folder / f"mockups/{n}.html").read_text("utf-8")  # noqa: E731
    assert "Driver home" in shown(read("screen-4")) and "صفحة السائق" in shown(read("screen-4-ar")) and "صفحة السائق" in shown(read("screen-1-ar"))
    assert re.search(r'Driver number.*Mobile number.*type="tel".*Garage</label><select id="f-screen-2-depot"', read("screen-2"), re.S)
    assert "رقم الجوال" in read("screen-2-ar") and "المرآب" in read("screen-2-ar") and "Garage" not in read("screen-3")
    assert ".rail{--rail:#111111;--rail-ink:#ffffff" in read("screen-1-ar")
    done = {(x["what"], x.get("screen")) for x in told["done"]}
    assert done == {("accent", None), ("menu", None), ("title_new", "screen-1"), ("label", "screen-2"), ("field", "screen-2")}
    # The filter of the list is found by the word Status, and a test uses it.
    assert told["refused"] == [{"text": "Status → Progress", "why": "breaks_screen", "screen": "screen-3"}]


def test_only_the_chosen_screen_gets_the_wishes(module):
    model = LocalModel([{"quote": "green buttons", "op": "colour", "part": "buttons", "value": "green"}, {"quote": "black menu", "op": "colour", "part": "menu", "value": "black"}])
    task, folder, _ = draft(module(model, 3), wish("green buttons, black menu", "screen-2-ar"))
    assert task["status"] == "succeeded", task["error"]
    have = {p.stem for p in (folder / "mockups").glob("*.html") if "--rail:#111111;--rail-ink" in p.read_text("utf-8")}
    assert have == {"screen-2", "screen-2-ar"}


def test_a_word_without_translation_is_named(module):
    task, folder, told = draft(module(LocalModel(silent=("Al Barsha",)), 2), wish(ASK))
    assert task["status"] == "succeeded", task["error"]
    assert told["refused"] == [{"text": "Al Barsha", "why": "no_translation"}]


def test_a_person_can_correct_an_arabic_word():
    one = screen(3)
    done, refused = pages.change(one, {"labels": {"Depot": "الكراج"}}, {})
    assert (one["fields"][1]["label"], one["fields"][1]["label_ar"]) == ("Depot", "الكراج") and done and not refused


def test_nothing_understood_stops_at_once(module):
    model = LocalModel([{"quote": "Make it better", "op": "impossible"}])
    task, folder, told = draft(module(model, 3), wish("Make it better"))
    assert task["status"] == "failed" and "None of the requested changes was understood" in task["error"]
    assert not (folder / "mockups").exists() and told["refused"] == [{"text": "Make it better", "why": "not_possible"}]


def test_a_paused_draft_goes_on_and_reports_once(module, fake_server):
    model = LocalModel([{"quote": ASK, "op": "languages"}])
    f, pid, docs = module(model, 12)

    def answer(body):
        if body["messages"][0]["content"].startswith("Translate") and not f.db.one("SELECT 1 FROM task_events WHERE kind='resume'"):
            f.orchestrator.control(f.orchestrator.tasks(pid)[0]["id"], "pause", "admin")
        return model(body)
    fake_server.replies = answer
    task, folder, told = draft((f, pid, docs), wish(ASK))
    assert task["status"] == "paused" and not (folder / "mockups").exists()
    assert f.orchestrator.resume_paused(task["id"], "admin")
    f.orchestrator.run_until_idle()
    assert f.orchestrator.task(task["id"])["status"] == "succeeded" and len(list((folder / "mockups").glob("*.html"))) == 24
    row = f.db.one("SELECT data FROM task_events WHERE task_id=? AND kind='design_request' ORDER BY id DESC LIMIT 1", (task["id"],))
    assert [x["what"] for x in json.loads(row["data"])["done"]] == ["languages"]


def test_a_page_without_a_description_is_kept(module):
    page = '<!DOCTYPE html><html lang="en"><head><meta name="viewport" content="width=device-width"><title>Old</title></head><body><main><h1>Old help</h1><p>Text of the page.</p><button data-testid="ok">OK</button></main></body></html>'
    task, folder, _ = draft(module(LocalModel(), 2, {"help": page}), wish(ASK))
    assert task["status"] == "succeeded", task["error"]
    assert (folder / "mockups/help.html").read_text("utf-8").strip() == page
    assert "has no description of this page" in (folder / "UI_UX_DESIGN.md").read_text("utf-8")


def test_the_older_way_takes_each_screen_once_and_without_its_menu():
    specs = [screen(1), screen(2)]
    made = {s["id"] + x: screen_html.page(s, specs, {}, {"en": "App", "ar": "تطبيق"}, bool(x)) for s in specs for x in ("", "-ar")}
    names, titles = pages.single({**made, "other-ar": "<h1>x</h1>"})
    assert list(names) == ["screen-1", "screen-2", "other-ar"] and titles["انتهاء الوثيقة 1"] == "Document Expiry 1"
    assert "<nav" not in names["screen-1"] and "screen-1-driver-number" in names["screen-1"] and "<h1>" in names["screen-1"]


def test_the_wish_for_separate_languages_is_recognised():
    for text in (ASK, "English pages in English and Arabic pages in Arabic", "أريد القائمة والصفحات الإنجليزية بالإنجليزية والعربية بالعربية"):
        assert d.separate(text), text
    for text in ("Rename the Arabic title", "green buttons on every page", "Add an English name and an Arabic name"):
        assert not d.separate(text), text


def test_the_studio_shows_a_screen_once_and_switches_the_language(module, browser):  # noqa: F811
    import uvicorn
    from aai.web.server import create_app
    f, pid, docs = module(LocalModel(), 4)
    f.users.create("admin", ui.PW, roles=["administrator"], projects=["*"])
    draft((f, pid, docs), wish(ASK))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(f, start_workers=False), port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(.05)
    ctx = browser.new_context(viewport={"width": 1400, "height": 1000})
    try:
        ctx.set_default_timeout(10_000)
        pg = ctx.new_page()
        sign_in(pg, f"http://127.0.0.1:{port}", "admin")
        pg.evaluate("location.hash = '#/uiux'")
        inside = pg.frame_locator(BY("studio-preview"))
        assert inside.locator("html").get_attribute("lang") == "en"
        assert pg.locator(".gallery button").count() == 4 and pg.inner_text(BY("studio-count")).startswith("4 ")
        assert "only in English" in pg.inner_text(BY("studio-done")) and "dr_" not in pg.inner_text(BY("studio-request"))
        pg.click(BY("studio-language") + " button[lang=ar]")
        inside.locator("html[lang=ar][dir=rtl]").wait_for()
        pg.wait_for_load_state("networkidle")  # the preview listens from then on
        inside.locator(BY("nav-screen-2")).click()  # the Arabic menu leads to Arabic pages
        inside.locator("html[lang=ar] " + BY("screen-2-depot")).wait_for()
        assert pg.get_attribute('.gallery button[data-screen="screen-2"]', "aria-pressed") == "true"
        inside.locator(BY("screen-2-language")).click()
        inside.locator("html[lang=en][dir=ltr] " + BY("screen-2-depot")).wait_for()
        assert pg.get_attribute(BY("studio-language") + " button[lang=en]", "aria-pressed") == "true"
        pg.wait_for_load_state("networkidle")
        inside.locator(BY("nav-screen-3")).click()
        inside.locator("html[lang=en] " + BY("screen-3-language")).wait_for()
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(10)
