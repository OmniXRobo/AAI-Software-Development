"""AAI Commander and the Help and Learning Centre in a real browser, on the running server: speaking, checking the text, sending,
the project instructions, the agents at work, changes, answers aloud, Arabic, and the keys F1 and F2."""

import json
import os
import re
import time

import pytest

from aai.commander import library
from aai.voice.online import SECRET
from commander_app import PASSED, PW, Live
from conftest import act
from test_ui_browser import BY, browser, browser_or_skip, sync_api, ui  # noqa: F401 - the fixture

expect = sync_api.expect
SHOP = "Create an online shop for electronics. Use a black and gold design. Delivery costs AED 25.50. Call +971 4 123 4567. Test it and deploy it."


@pytest.fixture
def live(tmp_path):
    made = []

    def start(**kw):
        made.append(Live(tmp_path / f"home{len(made)}", **kw))
        return made[-1]
    yield start
    for x in made:
        x.stop()


@pytest.fixture
def speaking(tmp_path):
    """A browser with a microphone that hears a signal."""
    with browser_or_skip():
        pass
    wav = tmp_path / "mic.wav"
    from test_voice_orchestrator import speechlike
    wav.write_bytes(speechlike(3))
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("AAI_TEST_BROWSER") or next((x for x in ("/opt/pw-browsers/chromium",) if os.path.isfile(x)), None),
                              args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", f"--use-file-for-fake-audio-capture={wav}", "--autoplay-policy=no-user-gesture-required"])
        yield b
        b.close()


def enter(b, x, *, lang="en", user="boss", **kw):
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, **kw)
    ctx.add_init_script(f"try {{ if (window === top && !localStorage.getItem('aai.lang')) localStorage.setItem('aai.lang','{lang}') }} catch {{}}")
    ctx.set_default_timeout(15_000)
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on("console", lambda m: pg.errors.append(m.text) if "Content Security Policy" in m.text else None)
    pg.goto(x.base)
    pg.fill(BY("login-username"), user)
    pg.fill(BY("login-password"), PW)
    pg.click(BY("login-submit"))
    pg.wait_for_selector(BY("dashboard-stats"))
    pg.click(BY("commander-button"))
    pg.wait_for_selector(BY("cm-text"))
    return pg


def send(pg, text):
    pg.fill(BY("cm-text"), text)
    pg.click(BY("cm-send"))
    expect(pg.locator("[data-author=user]").last).to_contain_text(text[:40])


def test_speak_check_send_start_and_watch_the_agents(live, speaking):  # noqa: F811
    x = live(said=[SHOP.replace("electronics", "electrics")], pause=0.3)
    pg = enter(speaking, x)
    # record: the falcon listens; the words arrive in the field and nothing is sent
    pg.click(BY("voice-button"))
    expect(pg.locator(BY("cm-state"))).to_have_attribute("data-state", "listening")
    expect(pg.locator(BY("vd-recording-indicator"))).to_be_visible()
    pg.wait_for_timeout(1500)
    pg.click(BY("vd-stop"))
    expect(pg.locator(BY("cm-text"))).to_have_value(re.compile("electrics"))
    expect(pg.locator(BY("cm-review-hint"))).to_be_visible()
    assert not x.f.db.one("SELECT id FROM commander_messages")
    # correct the text and send it
    pg.fill(BY("cm-text"), pg.input_value(BY("cm-text")).replace("electrics", "electronics"))
    pg.click(BY("cm-send"))
    answer = pg.locator("[data-author=commander]").first
    expect(answer).to_contain_text("Yes, I understand. I will analyse your requirements")
    expect(answer).to_contain_text("AED 25.50")
    assert x.f.db.one("SELECT via, text FROM commander_messages ORDER BY id")["via"] == "voice"
    assert "MASTER INSTRUCTION" not in pg.inner_text(BY("cm-log"))
    # the answer is heard, and can be stopped and played again
    expect(pg.locator(BY("cm-state"))).to_have_attribute("data-state", "speaking")
    pg.click(BY("cm-stop-speaking"))
    expect(pg.locator(BY("cm-state"))).not_to_have_attribute("data-state", "speaking")
    said = len(x.voices.said)
    answer.get_by_role("button", name="Read aloud").click()
    expect(pg.locator(BY("cm-state"))).to_have_attribute("data-state", "speaking")
    assert len(x.voices.said) > said
    pg.click(BY("cm-stop-speaking"))
    # the instructions are in their own panel
    pg.click(BY("cm-tab-brief"))
    expect(pg.locator(BY("cm-section-branding"))).to_contain_text("black and gold")
    assert not x.f.db.one("SELECT id FROM projects")
    pg.get_by_role("button", name="Start Project").click()
    pg.click(BY("cm-tab-agents"))
    agent = pg.locator(BY("cm-agent-business_requirements"))
    expect(agent).to_be_visible()
    agent.locator("summary").click()
    expect(agent).to_contain_text("requirements specification")
    pid = x.f.db.one("SELECT id FROM projects")["id"]
    expect(pg.locator(BY("cm-project"))).to_have_value(str(pid))
    # closing the page does not end the work, and the conversation is still there
    seen = x.f.db.one("SELECT COUNT(*) AS n FROM task_events")["n"]
    pg.goto("about:blank")
    end = time.time() + 10
    while x.f.db.one("SELECT COUNT(*) AS n FROM task_events")["n"] <= seen and time.time() < end:
        time.sleep(0.2)
    assert x.f.db.one("SELECT COUNT(*) AS n FROM task_events")["n"] > seen
    pg.goto(f"{x.base}/#/commander")
    expect(pg.locator("[data-author=user]").first).to_contain_text("electronics")
    pg.click(BY("cm-tab-phases"))
    expect(pg.locator(BY("cm-phases") + " > li")).to_have_count(10)
    assert not pg.errors


def test_edit_the_instructions_before_the_start(live, browser):  # noqa: F811
    x = live()
    pg = enter(browser, x)
    send(pg, SHOP)
    pg.click(BY("cm-tab-brief"))
    pg.click(BY("cm-brief-edit"))
    pg.fill(BY("cm-edit-technology"), "PHP with Laravel and MySQL")
    pg.wait_for_timeout(4500)  # the page refreshes itself meanwhile: what is being written stays
    assert pg.input_value(BY("cm-edit-technology")) == "PHP with Laravel and MySQL"
    pg.click(BY("cm-brief-save"))
    expect(pg.locator(BY("cm-section-technology"))).to_contain_text("Laravel")
    expect(pg.locator(BY("cm-brief-version"))).to_contain_text("Version 2")
    pg.click(BY("cm-brief-history") + " > summary")
    expect(pg.locator(BY("cm-brief-history"))).to_contain_text("PHP with Laravel and MySQL")
    send(pg, "Use a blue and white theme instead.")
    expect(pg.locator(BY("cm-section-branding"))).to_contain_text("blue and white")
    expect(pg.locator(BY("cm-section-branding"))).not_to_contain_text("gold")
    assert not pg.errors


def test_a_test_result_is_shown_with_its_proof_and_a_failure_is_not_success(live, browser):  # noqa: F811
    x = live(voice=False)
    pid = x.project()
    x.agents.say["Regression Testing Agent"] = PASSED[:]
    pg = enter(browser, x)
    expect(pg.locator(BY("voice-button"))).to_be_disabled()  # no speech recognition: it says so, and typing works
    pg.uncheck(BY("cm-aloud"))  # Windows has its own voices: while one reads an answer, the falcon shows "speaking" and not the error
    pg.select_option(BY("cm-project"), str(pid))
    send(pg, "Run the functional tests")
    expect(pg.locator(BY("cm-log"))).to_contain_text("Tests: passed", timeout=30_000)
    expect(pg.locator(BY("cm-tests"))).to_contain_text("passed")
    expect(pg.locator(BY("cm-count-completed"))).to_contain_text("1")
    x.agents.say["Regression Testing Agent"] = [act("finish", summary="Everything works.\nRESULT: PASSED")]  # words without a test
    send(pg, "Run the functional tests again")
    expect(pg.locator(".cm-msg.problem").last).to_be_visible(timeout=30_000)
    expect(pg.locator(BY("cm-tests"))).to_contain_text("not proven")
    expect(pg.locator(BY("cm-state"))).to_have_attribute("data-state", "error")
    pg.click(BY("cm-tab-talk"))
    expect(pg.locator(BY("cm-notes"))).to_contain_text("Everything works.")
    assert not pg.errors


def test_work_is_confirmed_declined_and_switched_between_projects(live, browser):  # noqa: F811
    x = live()
    a, b = x.project("Gold Shop"), x.project("Clinic")
    pg = enter(browser, x)
    pg.select_option(BY("cm-project"), str(a))
    send(pg, "Improve the UI and make it more professional.")
    expect(pg.locator(BY("cm-confirm"))).to_be_visible()
    expect(pg.locator(BY("cm-state"))).to_have_attribute("data-state", "waiting")
    pg.click(BY("cm-decline"))
    expect(pg.locator(BY("cm-confirm"))).to_have_count(0)
    assert not x.f.db.one("SELECT id FROM tasks")
    send(pg, "Switch to the project Clinic")
    expect(pg.locator(BY("cm-project"))).to_have_value(str(b))
    send(pg, "Improve the UI and make it more professional.")
    pg.click(BY("cm-confirm"))
    expect(pg.locator(BY("cm-agent-ui_ux_design"))).to_be_visible()
    assert {r["project_id"] for r in x.f.db.query("SELECT project_id FROM tasks")} == {b}
    assert not pg.errors


def test_arabic(live, browser):  # noqa: F811
    x = live(lang="ar")
    pg = enter(browser, x, lang="ar")
    assert pg.evaluate("document.documentElement.dir") == "rtl"
    send(pg, "أنشئ متجراً إلكترونياً لبيع الأجهزة. استخدم اللونين الأسود والذهبي. سعر التوصيل 25 درهم.")
    expect(pg.locator("[data-author=commander]").first).to_contain_text("نعم، فهمت")
    expect(pg.locator("[data-author=commander]").first).to_contain_text("25 درهم")
    expect(pg.get_by_role("button", name="بدء المشروع")).to_be_visible()
    pg.click(BY("cm-tab-brief"))
    expect(pg.locator(BY("cm-section-branding"))).to_contain_text("الأسود والذهبي")
    assert x.voices.said and {lang for _, lang in x.voices.said} == {"ar"}
    assert not pg.errors


def test_f1_opens_the_manual_and_f2_the_videos(live, browser, monkeypatch, tmp_path):  # noqa: F811
    from test_commander_services import MP4, PDF
    shipped = tmp_path / "library"
    shipped.mkdir()
    (shipped / "m.en.pdf").write_bytes(PDF)
    (shipped / "m.ar.pdf").write_bytes(PDF)
    (shipped / "v.en.mp4").write_bytes(MP4)
    (shipped / "catalog.json").write_text(json.dumps([
        {"file": "m.en.pdf", "title": "User manual", "language": "en", "pages": {"commander": 3, "library": 9}},
        {"file": "m.ar.pdf", "title": "دليل المستخدم", "language": "ar", "pages": {"commander": 4}},
        {"file": "v.en.mp4", "title": "Build a project by voice", "language": "en", "duration": 95, "description": "Speak, check, send."}]), encoding="utf-8")
    monkeypatch.setattr(library, "SHIPPED", shipped)
    monkeypatch.setattr(library, "DOCS", shipped)
    x = live()
    pg = enter(browser, x)
    x.f.commander.library.scan()
    with pg.context.expect_page() as tab:
        pg.keyboard.press("F1")
    en = next(i for i in x.f.commander.library.items(projects=None) if i["language"] == "en" and i["kind"] == "manual")
    tab.value.wait_for_url(re.compile(rf"/api/library/{en['id']}/file#page=3"))
    pg.keyboard.press("F2")
    expect(pg.locator(BY("lb-videos-dialog"))).to_contain_text("Build a project by voice")
    expect(pg.locator(BY("lb-videos-dialog"))).to_contain_text("1:35")
    pg.get_by_role("button", name="Play").click()
    expect(pg.locator(BY("lb-player"))).to_be_visible()
    pg.keyboard.press("Escape")
    pg.keyboard.press("Escape")
    pg.evaluate("location.hash = '#/library'")
    expect(pg.locator(BY("lb-list") + " article")).to_have_count(3)
    pg.click(BY("lb-kind-manual"))
    expect(pg.locator(BY("lb-list") + " article")).to_have_count(2)
    pg.fill(BY("lb-search"), "دليل")
    expect(pg.locator(BY("lb-list") + " article")).to_have_count(1)
    expect(pg.locator(BY("lb-folder"))).to_contain_text("library")
    assert not pg.errors


def test_the_services_page_tests_and_saves(live, browser):  # noqa: F811
    x = live()
    x.f.secrets.delete(SECRET)  # the store of Windows belongs to the computer: another test may have left a key there
    pg = enter(browser, x)
    pg.evaluate("location.hash = '#/commander-services'")
    expect(pg.locator(BY("cs-key-state"))).to_contain_text("No key is stored")
    pg.click(BY("cs-test-llm"))
    expect(pg.locator(BY("cs-llm-result"))).to_contain_text("m1")
    pg.check(BY("cs-online"))
    pg.fill(BY("cs-url"), "https://speech.example.com")
    pg.fill(BY("cs-key"), "sk-test-777")
    pg.check(BY("cs-approve"))
    pg.click(BY("cs-save-online"))
    expect(pg.locator(BY("cs-key-state"))).to_contain_text("A key is stored")
    assert pg.input_value(BY("cs-key")) == "" and "sk-test" not in pg.content()
    assert not pg.errors


def test_without_speech_everything_works_by_typing(live, browser):  # noqa: F811
    """No speech model and no voice: the page says so, nothing pretends to listen, and a typed request starts the agents."""
    x = live(voice=False)
    pg = enter(browser, x)
    expect(pg.locator(BY("voice-button"))).to_be_disabled()
    expect(pg.get_by_text("Voice input not available")).to_be_visible()
    send(pg, SHOP)
    expect(pg.locator("[data-author=commander]").first).to_contain_text("Yes, I understand")
    pg.get_by_role("button", name="Start Project").click()
    expect(pg.locator(BY("cm-agent-business_requirements"))).to_be_visible()
