"""The design of a delivery with many stories: the model describes one screen at a time and AAI writes the pages. Found with the
33 driver stories: one task for all of them did not finish."""

import json
import re

import pytest

from aai.harness import screen_batches as sb
from aai.harness import screen_html
from aai.harness.app_words import Words
from aai.pipeline.artifacts import design_problems, quality_checks, validate
from tests.test_pipeline import Model, approve, drive, env, server, stage, status  # noqa: F401
from tests.test_requirements_package import RULE, package
from tests.test_requirements_package import story as driver_story

SCREENS = ("driver-registration", "driver-list", "driver-approval", "licence-entry", "driver-history")
WISH = "Make the list easier to scan.\n\nPut the depot first."


def stories(count=33, screens=SCREENS):
    return [driver_story(n, **({"screen": screens[n % len(screens)]} if screens else {}), main_flow=["Open the screen", "Fill in the fields", "Save"],
                         data_requirements=[f"DM-DPT-{n:04d} Hire date (driver.hire_date, DATE, mandatory: Yes)", "Depot: text, mandatory"],
                         exception_flows=["Record in use: nothing is saved " + "x" * 300] * 5) for n in range(1, count + 1)]


def spec(ids, **kw):
    return {"title": "Driver records", "title_ar": "سجلات السائقين", "purpose": "Keep the records of drivers.", "layout": "approval", "roles": ["Officer"],
            "fields": [{"label": "Hire date", "label_ar": "تاريخ التعيين", "type": "DATE", "required": True, "validation": "Not in the future"},
                       {"label": "Depot", "label_ar": "المستودع", "type": "dropdown", "options": ["Al Quoz <A>", "Jebel Ali"], "required": "yes"}],
            "columns": [{"label": "Driver", "label_ar": "السائق"}, {"label": "Status", "label_ar": "الحالة"}],
            "rows": [["Sample One", "ACTIVE"], {"Driver": "Sample Two", "Status": "DRAFT"}],
            "actions": [{"label": "Save", "label_ar": "حفظ", "kind": "primary", "story": ids[0] if ids else ""}],
            "messages": [{"kind": "error", "text": "The driver number is in use.", "text_ar": "رقم السائق مستخدم."}],
            "covers": {i: f"The user completes {i} here." for i in ids}, **kw}


class Designer(Model):
    """Answers the prompts of this stage; ``bad`` maps a word in the prompt to a wrong answer."""

    def __init__(self):
        super().__init__()
        self.prompts, self.bad, self.change = [], {}, {"screens": ["driver-list"]}

    def __call__(self, body):
        text = next((m["content"] for m in body["messages"] if m["role"] == "user"), "")
        if not text.startswith((sb.GROUP, sb.SCREEN, sb.CHANGE)):
            return super().__call__(body)
        self.prompts.append(text)
        for word, answer in self.bad.items():
            if word in text:
                return answer if isinstance(answer, str) else json.dumps(answer)
        if text.startswith(sb.CHANGE):
            return json.dumps(self.change)
        ids = re.findall(r'^    "id": "([^"]+)"', text.split("\nSTORIES\n")[-1], re.M)
        if text.startswith(sb.GROUP):
            return json.dumps({"screens": [{"id": "Driver List", "stories": ids[:-1]}], "no_screen": ids[-1:]})
        return json.dumps(spec(ids), ensure_ascii=False)


@pytest.fixture
def delivery(factory, fake_server, env):  # noqa: F811
    """A delivery up to the design, with documents a person loaded."""
    users, fake, pid = env
    f, P = factory, factory.pipelines
    model = fake_server.replies = Designer()

    def start(items, before=lambda ws: None):
        p = P.start(project_id=pid, request="Dubai Public Transport", created_by="admin")
        ws = f.orchestrator.workspace(pid)
        before(ws)
        cases = [{"id": f"TC-{s['id']}", "story_id": s["id"], "criterion_id": "AC 01", "title": "Works", "type": "functional",
                  "steps": [{"action": "Open", "expected": "Shown"}]} for s in items]
        f.requirements.load(pid, package({"requirements.md": "# Dubai Public Transport\n\nEvery driver has a profile with a licence and a depot.\n",
                                          "user_stories.json": items, "test_cases.json": cases,
                                          "business_rules.json": [RULE]}), user=users["product_owner"], name="drivers.zip")
        drive(f)
        approve(f, p, "approve_requirements", users["business_analyst"])
        drive(f)
        approve(f, p, "approve_stories", users["business_analyst"])
        drive(f)
        return p, ws
    return start, model, users, f


def test_33_stories_become_screens_one_at_a_time(delivery):
    start, model, users, f = delivery
    p, ws = start(stories())
    st = stage(f, p, "ui_ux")
    assert st["status"] == "succeeded" and "5 screens for 33 stories" in st["message"], st
    assert stage(f, p, "approve_design")["status"] == "waiting"
    docs = ws / "docs/aai"
    assert {m.stem for m in (docs / "mockups").glob("*.html")} == {f"{s}{x}" for s in SCREENS for x in ("", "-ar")}
    assert design_problems(docs) == []
    text = (docs / "UI_UX_DESIGN.md").read_text(encoding="utf-8")
    assert "| US-DPT-0033 | Register driver, part 33 | licence-entry |" in text
    longest = max(len(x) for x in model.prompts)
    assert longest < 16_000, longest  # fits a window of 8192 tokens together with the answer
    assert not any(x.startswith(sb.GROUP) for x in model.prompts)  # the stories name their screens
    page = (docs / "mockups/driver-list.html").read_text(encoding="utf-8")
    ar = (docs / "mockups/driver-list-ar.html").read_text(encoding="utf-8")
    assert 'dir="rtl"' in ar and "سجلات السائقين" in ar and "<h1>Driver records</h1>" in page
    ids = r'data-testid="([^"]+)"'
    assert set(re.findall(ids, page)) == set(re.findall(ids, ar)) >= {"driver-list-hire-date", "driver-list-save", "driver-list-status-filter"}
    assert "Al Quoz &lt;A&gt;" in page and 'type="date"' in page


def test_a_screen_that_fails_is_named_and_retry_continues_with_it(delivery):
    start, model, users, f = delivery
    model.bad = {"'driver-approval'": spec([], layout="picture")}
    p, ws = start(stories())
    st = stage(f, p, "ui_ux")
    assert st["status"] == "failed" and "driver-approval" in st["message"] and "layout" in st["message"], st
    assert not list((ws / "docs/aai/mockups").glob("*.html"))
    assert sum("'driver-approval'" in x for x in model.prompts) == sb.ATTEMPTS
    model.bad, done = {}, len(model.prompts)
    f.pipelines.retry(p, "ui_ux", user=users["administrator"])
    drive(f)
    again = stage(f, p, "ui_ux")
    assert again["status"] == "succeeded" and again["task_id"] == st["task_id"], again
    assert all("'driver-approval'" in x for x in model.prompts[done:])


def test_a_requested_change_touches_only_the_screens_it_concerns(delivery):
    start, model, users, f = delivery
    p, ws = start(stories())
    docs = ws / "docs/aai"
    before, done = (docs / "mockups/licence-entry.html").read_text(encoding="utf-8"), len(model.prompts)
    model.change = {"screens": ["driver-list", "unknown"], "new": [{"id": "Driver Dashboard", "purpose": "Numbers of the day"}]}
    model.bad = {f"{sb.SCREEN}: 'driver-list'": spec([s["id"] for s in stories() if s["screen"] == "driver-list"], title="Drivers by depot")}
    f.pipelines.design_feedback(p, user=users["ui_ux_designer"], text=WISH)
    drive(f)
    st = stage(f, p, "ui_ux")
    assert st["status"] == "succeeded" and "6 screens" in st["message"] and "2 of them" in st["message"], st
    asked = model.prompts[done:]
    assert asked[0].startswith(sb.CHANGE) and "Put the depot first." in asked[0]
    assert all("'driver-list'" in x or "'driver-dashboard'" in x for x in asked[1:]) and "THE SCREEN NOW" in asked[1]
    assert "<h1>Drivers by depot</h1>" in (docs / "mockups/driver-list.html").read_text(encoding="utf-8")
    after = (docs / "mockups/licence-entry.html").read_text(encoding="utf-8")
    main = re.compile(r"<main>.*</main>", re.S)
    assert main.search(after)[0] == main.search(before)[0] and 'href="driver-dashboard"' in after
    assert "Put the depot first." in (docs / "UI_UX_DESIGN.md").read_text(encoding="utf-8")


def test_stories_without_a_screen_are_grouped_and_old_pages_are_not_lost(delivery):
    start, model, users, f = delivery

    def before(ws):  # an attempt of an earlier version that never finished its design document
        (ws / "docs/aai/mockups").mkdir(parents=True, exist_ok=True)
        (ws / "docs/aai/mockups/half-done.html").write_text("<html><button>x</button></html>", encoding="utf-8")
    model.bad = {f'{sb.GROUP}': {"screens": []}}
    items = stories(9, screens=None)
    p, ws = start(items, before)
    st = stage(f, p, "ui_ux")
    docs = ws / "docs/aai"
    text = (docs / "UI_UX_DESIGN.md").read_text(encoding="utf-8")
    assert st["status"] == "succeeded" and "gave no usable grouping" in text and "register-driver-part-9" in text, st
    assert not (docs / "mockups/half-done.html").exists() and list((docs / "design_history/current/mockup/half-done").glob("*.txt"))
    model.bad = {}
    f.pipelines.retry(p, "ui_ux", user=users["administrator"])
    drive(f)
    text = (docs / "UI_UX_DESIGN.md").read_text(encoding="utf-8")
    assert "driver-list" in {m.stem for m in (docs / "mockups").glob("*.html")}
    assert "none: works without a screen" in text and design_problems(docs) == []


def test_few_stories_are_designed_the_way_they_were(factory, fake_server, env):  # noqa: F811
    assert not sb.applies(type("A", (), {"id": "ui_ux_design"}), {"created_by": "pipeline:1", "instructions": "save_artifact kind 'ui_ux_design'"},
                          factory.orchestrator.workspace(env[2]))


def test_the_reply_is_checked_and_missing_arabic_is_asked_for():
    words = Words()
    good = sb.parse_screen(json.dumps(spec(["US-1"])), "x-list", ["US-1"], words, True)
    assert good["rows"] == [["Sample One", "ACTIVE"], ["Sample Two", "DRAFT"]] and [x["type"] for x in good["fields"]] == ["date", "select"]
    for change, why in (({"covers": {}}, "US-1"), ({"layout": "list", "rows": []}, "example row"), ({"layout": "form", "fields": []}, "fields"),
                        ({"title_ar": "Zyx"}, "Arabic"), ({"title": "[Title of the screen]"}, "template")):
        with pytest.raises(ValueError, match=why):
            sb.parse_screen(json.dumps({**spec(["US-1"]), **change, **({"title": "Qwv zzz"} if "title_ar" in change else {})}), "x-list", ["US-1"], words, True)
    late = sb.parse_screen(json.dumps({**spec(["US-1"]), "title": "Qwv zzz", "title_ar": ""}), "x-list", ["US-1"], words, False)
    assert late["no_arabic"] == ["Qwv zzz"]
    second = sb._merge(good, sb.parse_screen(json.dumps(spec(["US-2"], fields=[{"label": "Email", "label_ar": "البريد", "type": "email"}])), "x-list", ["US-2"], words, True))
    assert [x["label"] for x in second["fields"]] == ["Hire date", "Depot", "Email"] and second["stories"] == ["US-1", "US-2"]


def test_every_layout_gives_a_valid_page_in_both_languages():
    for layout in sb.LAYOUTS:
        s = sb.parse_screen(json.dumps(spec(["US-1"], layout=layout)), "driver-x", ["US-1"], Words(), True)
        if layout == "details":
            s["fields"] = [{**x, "editable": False} for x in s["fields"]]
        s["fields"].append(dict(s["fields"][0]))  # the same label twice still gives two test ids
        screen_html.give_test_ids(s)
        for ar in (False, True):
            html = screen_html.page(s, [s], {"primary_color": "#ffee00", "font": "Dubai</style>", "organization": "A & B"}, {"en": "App", "ar": "تطبيق"}, ar)
            assert validate("mockup", html) + quality_checks(html) == [], (layout, ar)
            assert "A &amp; B" in html and html.count("</style>") == 1 and "color:#101828" in html  # dark text on a light brand colour
