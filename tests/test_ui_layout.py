"""How the pages look in a real browser: everything on one line and with room between, and pasted prompts shown as formatted text."""
import re
from pathlib import Path

import pytest

from test_ui_browser import BY, app, browser, go, page, sign_in, ui  # noqa: F401 - fixtures

STATIC = Path(__file__).parents[1] / "aai" / "web" / "static"


def show(pg, key):
    pg.evaluate("location.hash = '#/x-none'")
    go(pg, key)
    pg.wait_for_timeout(250)
    pg.wait_for_selector("#page " + BY("loading"), state="detached")
    pg.wait_for_load_state("networkidle")


def test_a_pasted_prompt_is_formatted_folded_and_can_be_copied(app, page):  # noqa: F811
    show(page, "projects/1")
    about = page.locator(BY("project-about"))
    assert about.locator("h3, h4, h5, h6").count() > 10 and about.locator("ol > li").count() == 3
    assert about.locator("table tbody tr").count() == 2 and about.locator("pre").count() == 1
    assert "**" not in about.inner_text() and "```" not in about.inner_text()
    folded = about.bounding_box()["height"]
    more = page.locator(BY("project-about-more"))
    assert more.get_attribute("aria-expanded") == "false"
    more.click()
    assert more.get_attribute("aria-expanded") == "true" and about.bounding_box()["height"] > folded * 2
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=app[1])
    page.click(BY("project-about-copy"))
    page.wait_for_selector(".toasts >> text=copied")
    assert page.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n") == ui.PROMPT  # the clipboard of Windows has its own line ends


def test_html_and_bad_links_in_a_prompt_stay_text(page):  # noqa: F811
    text = "# <img src=x onerror=alert(1)>\n\n<script>window.bad = 1</script>\n\n[go](javascript:alert(1)) and [site](https://example.com)\n\n| a |\n|---|\n| <b>x</b> |\n\n```\nnever closed"
    got = page.evaluate("""text => { const e = window.AAI.markdown(text); document.querySelector('#page').append(e);
        return { tags: [...e.querySelectorAll('*')].map((x) => x.tagName), links: [...e.querySelectorAll('a')].map((a) => a.getAttribute('href')), text: e.textContent, bad: window.bad || 0 }; }""", text)
    assert not {"IMG", "SCRIPT", "B"} & set(got["tags"]) and got["bad"] == 0
    assert not [x for x in got["links"] if not x.startswith("https://")]
    assert "<img src=x" in got["text"] and "never closed" in got["text"]


def test_a_short_or_empty_description_has_no_buttons(page):  # noqa: F811
    assert page.evaluate("['', null, 'One line.'].map((x) => window.AAI.longText(x, 'x').querySelectorAll('button').length)") == [0, 0, 0]


def test_an_english_prompt_reads_from_the_left_in_arabic(app, browser):  # noqa: F811
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_init_script("localStorage.setItem('aai.lang', 'ar')")
    pg = ctx.new_page()
    sign_in(pg, app[1], "admin")
    show(pg, "projects/1")
    assert pg.evaluate("[...document.querySelectorAll('[data-testid=project-about] p')].every((p) => ['left', 'start'].includes(getComputedStyle(p).textAlign) && getComputedStyle(p).direction === 'ltr')")
    ctx.close()


@pytest.mark.parametrize("width,lang", [(1366, "en"), (1366, "ar"), (390, "en")])
def test_the_main_pages_are_aligned(app, browser, width, lang):  # noqa: F811
    ctx = browser.new_context(viewport={"width": width, "height": 900})
    ctx.add_init_script(f"localStorage.setItem('aai.lang', '{lang}')")
    pg = ctx.new_page()
    sign_in(pg, app[1], "admin")
    found = []
    for key in ("dashboard", "projects/1", "projects/new", "team", "team-setup/1", "pipeline", "approvals", "requirements", "blueprint", "flows", "agents", "standup", "reports", "settings", "users"):
        show(pg, key)
        found += [f"{key}: {x}" for x in pg.evaluate(ui.ALIGNMENT)]
        if pg.evaluate("document.documentElement.scrollWidth > innerWidth + 1"):
            found.append(f"{key}: the page scrolls sideways")
    ctx.close()
    assert not found


def test_the_reports_page_keeps_its_own_words(page):  # noqa: F811
    """The release report once used the same names and replaced the texts of this page."""
    words = (STATIC / "i18n.js").read_text(encoding="utf-8")
    mine = set(re.findall(r"\b(rp_\w+)\s*:", words))
    others = {k for f in STATIC.glob("*.js") if f.name not in ("i18n.js", "reports.js") for k in re.findall(r"\b(rp_\w+)\s*:", f.read_text(encoding="utf-8"))}
    assert not mine & others


@pytest.mark.parametrize("width", [1663, 390])
def test_long_facts_about_the_technology_have_the_width_of_the_card(app, browser, width):  # noqa: F811
    """They once stood in one of six columns, two letters on a line, down the whole page."""
    ctx = browser.new_context(viewport={"width": width, "height": 900})
    pg = ctx.new_page()
    sign_in(pg, app[1], "admin")
    show(pg, "projects/1")
    facts = pg.locator(BY("project-summary") + " dl.facts-grid")
    long = facts.locator(".wide dd").all()
    assert {ui.TECHNOLOGY["stack"], ui.TECHNOLOGY["details"]["framework"]} <= {x.inner_text() for x in long}
    assert all(x.bounding_box()["height"] < (60 if width > 1000 else 160) for x in long)
    assert not pg.evaluate(ui.ALIGNMENT)
    ctx.close()


@pytest.mark.parametrize("width", [150, 240, 420, 900])
def test_a_record_in_a_narrow_place_keeps_its_words_whole(page, width):  # noqa: F811
    page.evaluate("""([record, width]) => { const place = document.createElement('div'); place.style.width = width + 'px';
        place.append(window.AAI.readable(record)); document.querySelector('#page').replaceChildren(place); }""", [ui.TECHNOLOGY, width])
    assert not [x for x in page.evaluate(ui.ALIGNMENT) if x.startswith("words broken")]


def test_the_check_finds_broken_words(page):  # noqa: F811
    page.evaluate("""() => { const e = document.createElement('p'); e.style.width = '20px'; e.style.overflowWrap = 'anywhere'; e.textContent = 'Made by the approved blueprint';
        document.querySelector('#page').replaceChildren(e); }""")
    assert [x for x in page.evaluate(ui.ALIGNMENT) if x.startswith("words broken")]
