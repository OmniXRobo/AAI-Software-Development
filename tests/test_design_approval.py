"""A person approves a redesign draft and the delivery goes on with it.

Found with draft #121 of the driver module: it could only be looked at, and the step that designs the screens had stopped on a field "Language",
whose data-testid was the one of the page's own link to the other language."""
import json
import os
import re
import socket
import threading
import time
from types import SimpleNamespace

import pytest

from aai.harness import design_pages as pages
from aai.harness import screen_batches as sb
from aai.harness import screen_html
from aai.pipeline import design_approval
from aai.pipeline.artifacts import design_problems, quality_checks, validate
from aai.pipeline.engine import PipelineError
from test_design_pages import ASK, LocalModel, screen, translate
from test_design_request import wish
from tests.test_pipeline import drive, env, server, stage  # noqa: F401
from test_ui_browser import BY, browser, sign_in, ui  # noqa: F401 - fixtures
from tests.test_screen_batches import SCREENS, delivery, spec, stories  # noqa: F401


@pytest.fixture
def module(delivery, fake_server):  # noqa: F811
    """A delivery whose design waits for approval; its model also answers a redesign."""
    start, designer, users, f = delivery
    local = LocalModel([{"quote": ASK, "op": "languages"}, {"quote": "green buttons", "op": "colour", "part": "buttons", "value": "green"}, {"quote": "black menu", "op": "colour", "part": "menu", "value": "black"}])
    calls = []

    def answer(body):
        system = body["messages"][0]["content"]
        mine = local if "Split the request" in system or system.startswith("Translate short") else designer
        calls.append("redesign" if mine is local else body["messages"][-1]["content"][:60])
        return mine(body)

    def go(items):
        p, ws = start(items)
        fake_server.replies = answer
        return p, ws

    def draft(ws, project):
        tid = f.orchestrator.create_task(project_id=project, title="Enterprise UI/UX redesign", agent_id="ui_ux_design", instructions=wish(ASK + ". green buttons, black menu"), created_by="admin", max_attempts=1)
        f.orchestrator.run_until_idle()
        task = f.orchestrator.task(tid)
        assert task["status"] == "succeeded", task["error"]
        return tid
    return go, draft, designer, users, f, calls


def test_a_field_named_language_does_not_stop_the_design():
    made = screen(1)
    for item in made["fields"]:
        del item["testid"]
    made["fields"][0]["label"], made["fields"][1]["label"] = "Language", "Theme dark"
    screen_html.give_test_ids(made)
    first = [i["testid"] for i in made["fields"]]
    assert first == ["screen-1-language-2", "screen-1-theme-dark-2"]
    for arabic in (False, True):
        html = screen_html.page(made, [made], {}, {"en": "App", "ar": "تطبيق"}, arabic)
        assert validate("mockup", html) + quality_checks(html) == []
    made["fields"][0]["label"] = "Tongue"  # a new name leaves the id that the tests use
    screen_html.give_test_ids(made)
    assert [i["testid"] for i in made["fields"]] == first
    made["fields"][0]["testid"] = "screen-1-language"  # as a task that stopped in 2.3.0 has saved it
    screen_html.give_test_ids(made)
    assert made["fields"][0]["testid"] == "screen-1-tongue"


def test_an_approved_draft_is_the_design_and_nobody_is_asked_twice(module):
    go, draft, _, users, f, calls = module
    p, ws = go(stories())
    project = f.pipelines.get(p)["project_id"]
    assert stage(f, p, "approve_design")["status"] == "waiting"
    old = (ws / "docs/aai/mockups/driver-list.html").read_text("utf-8")
    tid = draft(ws, project)
    assert (ws / "docs/aai/mockups/driver-list.html").read_text("utf-8") == old and design_approval.current(ws) is None
    with pytest.raises(PipelineError, match="Only UI/UX designers"):
        design_approval.approve(f.pipelines, project, tid, SimpleNamespace(username="x", roles=["tester"]))
    calls.clear()
    out = design_approval.approve(f.pipelines, project, tid, users["ui_ux_designer"])
    assert out["signed"] and out["missing"] == [] and out["pipeline"] == p, out
    drive(f)
    assert stage(f, p, "ui_ux")["message"].startswith(f"Design draft #{tid}, approved by") and not [c for c in calls if c.startswith((sb.GROUP, sb.SCREEN, sb.CHANGE))]
    st = stage(f, p, "approve_design")
    decisions = f.approvals.get(st["approval_id"])["decisions"]
    assert st["status"] == "succeeded" and [d["username"] for d in decisions] == [users["ui_ux_designer"].username]
    for page in (ws / f"docs/aai/design_drafts/{tid}/mockups").glob("*.html"):
        assert (ws / "docs/aai/mockups" / page.name).read_text("utf-8") == page.read_text("utf-8")
    assert design_problems(ws / "docs/aai") == [] and design_approval.current(ws)["draft"] == tid
    assert old in [x.read_text("utf-8") for x in (ws / "docs/aai/design_history/current/mockup/driver-list").glob("*.txt")]


def test_a_stopped_design_goes_on_with_the_draft_and_only_missing_screens_are_made(module):
    go, draft, designer, users, f, calls = module
    p, ws = go(stories())
    project = f.pipelines.get(p)["project_id"]
    tid = draft(ws, project)
    # New stories came, and the design of all of them stopped: the state of the person's computer.
    items = json.loads((ws / "docs/aai/user_stories.json").read_text("utf-8"))
    more = [{**items[0], "id": f"US-DPT-9{n}", "title": "Create the file", "screen": "create-file"} for n in range(2)]
    (ws / "docs/aai/user_stories.json").write_text(json.dumps(items + more), "utf-8")
    ui = stage(f, p, "ui_ux")
    f.pipelines._set_stage(ui["id"], "failed", message="Task #120 failed: create-file: Duplicate data-testid: create-file-language")
    p0 = f.pipelines.get(p)
    p0["context"]["fix_notes"] = [{"stage": "ui_ux", "detail": "Duplicate data-testid", "at": "2026-12-28"}]
    p0["context"]["set_aside"] = {"ui_ux": {"at": "2026-12-28", "reason": "x", "tried": []}}
    f.pipelines._save_ctx(p, p0["context"], "needs_attention")
    designer.bad = {f"{sb.SCREEN}: 'create-file'": spec([], title="Create a file", title_ar="إنشاء ملف", layout="form", fields=[{"label": "Language", "label_ar": "اللغة", "type": "text"}, {"label": "Hire date", "label_ar": "تاريخ التعيين", "type": "DATE"}], covers={x["id"]: "Here." for x in more})}
    approved = json.loads((ws / f"docs/aai/design_drafts/{tid}/design_screens.json").read_text("utf-8"))["screens"]
    calls.clear()
    out = design_approval.approve(f.pipelines, project, tid, users["product_owner"])
    assert out["missing"] == ["US-DPT-90", "US-DPT-91"] and not out["signed"]
    drive(f)
    st = stage(f, p, "ui_ux")
    assert st["status"] == "succeeded", st
    asked = [c for c in calls if c.startswith((sb.GROUP, sb.SCREEN, sb.CHANGE))]
    assert asked and all("create-file" in c for c in asked)
    now = {s["id"]: s for s in json.loads((ws / sb.SPECS).read_text("utf-8"))["screens"]}
    assert set(now) == {*SCREENS, "create-file"} and all(now[s["id"]] == s for s in approved)
    page = (ws / "docs/aai/mockups/driver-list-ar.html").read_text("utf-8")
    assert 'href="create-file-ar"' in page and "إنشاء ملف" in page
    for name in ("driver-list", "create-file"):  # the new screen has the approved look too
        assert "--rail:#111111" in (ws / f"docs/aai/mockups/{name}.html").read_text("utf-8")
    assert stage(f, p, "approve_design")["status"] == "waiting"  # these screens were not seen by a person yet


def test_what_cannot_be_approved_is_said(module):
    go, draft, _, users, f, _ = module
    p, ws = go(stories(10))
    project, boss = f.pipelines.get(p)["project_id"], users["product_owner"]
    tid = draft(ws, project)
    with pytest.raises(PipelineError, match="not finished"):
        design_approval.approve(f.pipelines, project, 99999, boss)
    f.db.execute("UPDATE pipeline_stages SET status='running' WHERE pipeline_id=? AND key='development'", (p,))
    before = (ws / "docs/aai/UI_UX_DESIGN.md").read_bytes()
    with pytest.raises(PipelineError, match="change request"):
        design_approval.approve(f.pipelines, project, tid, boss)
    (ws / f"docs/aai/design_drafts/{tid}/design_screens.json").unlink()
    with pytest.raises(PipelineError, match="Create a new draft"):
        design_approval.approve(f.pipelines, project, tid, boss)
    assert (ws / "docs/aai/UI_UX_DESIGN.md").read_bytes() == before


def test_the_next_redesign_starts_from_the_approved_one(module):
    go, draft, _, users, f, _ = module
    p, ws = go(stories(10))
    project = f.pipelines.get(p)["project_id"]
    first = draft(ws, project)
    design_approval.approve(f.pipelines, project, first, users["product_owner"])
    second = draft(ws, project)
    page = (ws / f"docs/aai/design_drafts/{second}/mockups/driver-list.html").read_text("utf-8")
    assert "--rail:#111111" in page and json.loads((ws / f"docs/aai/design_drafts/{second}/design_screens.json").read_text("utf-8"))["approved"] is None


def test_the_button_in_the_studio(module, browser):  # noqa: F811
    import uvicorn
    from aai.web.server import create_app
    go, draft, _, users, f, _ = module
    p, ws = go(stories(10))
    project = f.pipelines.get(p)["project_id"]
    f.approvals.autopilot.set(project, "autopilot", user=users["product_owner"])
    f.pipelines._set_stage(stage(f, p, "ui_ux")["id"], "failed", message="Task #120 failed: create-file: Duplicate data-testid: create-file-language")
    f.pipelines._set_stage(stage(f, p, "approve_design")["id"], "pending", approval_id=None)
    held = f.pipelines.get(p)["context"]
    held["set_aside"] = {"ui_ux": {"reason": "Duplicate data-testid", "tried": ["retry"], "at": "2026-12-29T00:00:00+00:00", "checked": "2026-12-29T00:00:00+00:00", "blocked_on": None}}
    f.pipelines._save_ctx(p, held, "needs_attention")  # as on the person's computer
    old = draft(ws, project)
    (ws / f"docs/aai/design_drafts/{old}/design_screens.json").unlink()  # made by 2.3.0
    tid = draft(ws, project)
    f.users.create("boss", ui.PW, roles=["administrator", "product_owner"], projects=["*"])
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
        sign_in(pg, f"http://127.0.0.1:{port}", "boss")
        pg.evaluate("location.hash = '#/uiux'")
        pg.wait_for_selector(BY("studio-approve"))
        if os.environ.get("AAI_SHOTS"):
            pg.wait_for_load_state("networkidle")
            pg.screenshot(path=os.environ["AAI_SHOTS"] + "/approve1.png")
        pg.select_option(BY("studio-version"), str(old))
        assert "create a new draft" in pg.inner_text(BY("studio-too-old")) and not pg.is_visible(BY("studio-approve"))
        pg.select_option(BY("studio-version"), str(tid))
        pg.click(BY("studio-approve"))
        assert f"#{tid}" in pg.inner_text(BY("confirm-dialog"))
        pg.click(BY("confirm-no"))
        assert design_approval.current(ws) is None
        pg.click(BY("studio-approve"))
        if os.environ.get("AAI_SHOTS"):
            pg.wait_for_timeout(400)
            pg.screenshot(path=os.environ["AAI_SHOTS"] + "/approve2.png")
        pg.click(BY("confirm-yes"))
        pg.wait_for_url(f"**/#/pipeline/{p}")
        pg.get_by_text(f"Design draft #{tid} approved by boss").first.wait_for()  # the delivery page says who decided
        assert design_approval.current(ws)["by"] == "boss"
        st = stage(f, p, "approve_design")
        assert stage(f, p, "ui_ux")["status"] == st["status"] == "succeeded" and st["message"] == f"Design draft #{tid} approved by boss in the design studio."
        if os.environ.get("AAI_SHOTS"):
            pg.wait_for_load_state("networkidle")
            pg.screenshot(path=os.environ["AAI_SHOTS"] + "/approve3.png", full_page=True)
        pg.evaluate("location.hash = '#/uiux'")
        assert "approved design" in pg.inner_text(BY("studio-approved"))
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(10)


def test_a_request_after_the_approval_changes_the_approved_design(module):
    go, draft, designer, users, f, calls = module
    p, ws = go(stories(10))
    project = f.pipelines.get(p)["project_id"]
    design_approval.approve(f.pipelines, project, draft(ws, project), users["ui_ux_designer"])
    calls.clear()
    designer.change = {"screens": ["driver-list"]}
    f.pipelines.design_feedback(p, user=users["ui_ux_designer"], text="Put the depot first.")
    drive(f)
    assert stage(f, p, "ui_ux")["status"] == "succeeded" and any(c.startswith(sb.CHANGE) for c in calls)
    assert "Loaded" not in stage(f, p, "ui_ux")["message"] and design_approval.current(ws)


class Hooks:
    def control(self): return None
    def emit(self, *a): pass


def test_french_and_arabic_words_leave_the_english_pages():
    made = screen(3)
    made.update(id="eligible-drivers", title="Liste des Conducteurs Eligibles", title_ar="", purpose="عرض السائقين المؤهلين")
    made["fields"][0].update(label="السائق", label_ar="", validation="اكتب رقم السائق")
    made["fields"][1].update(label="驾驶员", label_ar="")
    app, known, asked = {"en": "App", "ar": "تطبيق"}, {}, []
    answers = {"Liste des Conducteurs Eligibles": "Eligible drivers", "驾驶员": "Driver", "اكتب رقم السائق": "Enter the driver number", "Eligible drivers": "السائقون المؤهلون"}

    class Gateway:
        def chat(self, purpose, request, required=None):
            texts = json.loads(request.messages[1].content)
            asked.append(len(texts))
            if len(texts) > 1:  # a small model whose long answer was cut
                raise ValueError("cut")
            return type("Answer", (), {"content": json.dumps({"translations": {n: answers.get(t) or (translate(t) if t != "عرض السائقين المؤهلين" else "قائمة") for n, t in texts.items()}})})
    agent = type("Agent", (), {"model_purpose": "design", "required_capabilities": []})
    first = pages.not_english([made], app)
    assert set(first) == {"Liste des Conducteurs Eligibles", "السائق", "驾驶员", "عرض السائقين المؤهلين", "اكتب رقم السائق"}
    assert pages.translate(Gateway(), agent, str, first, known, Hooks()) == ""
    pages.english([made], app, known)
    pages.translate(Gateway(), agent, str, pages.lacking([made], app), known, Hooks())
    pages.complete([made], app, known)
    html = [re.sub(r"<style>.*?</style>|<a class=\"btn plain\".*?</a>", "", screen_html.page(made, [made], {}, app, ar, known), flags=re.S) for ar in (False, True)]
    assert (made["title"], made["title_ar"], made["fields"][0]["label"], made["fields"][1]["label"]) == ("Eligible drivers", "السائقون المؤهلون", "Driver", "Driver")
    assert not re.search(r"[\u0600-\u06ff\u4e00-\u9fff]|Conducteurs", html[0]) and "Enter the driver number" in html[0]
    assert "Eligible drivers" not in html[1] and 1 in asked


def test_a_title_without_a_translation_comes_from_the_name_of_the_screen():
    made = {**screen(3), "id": "eligibility-history", "title": "تاريخ الأهلية", "title_ar": ""}
    pages.english([made], {"en": "App", "ar": "تطبيق"}, {})
    assert (made["title"], made["title_ar"]) == ("Eligibility history", "تاريخ الأهلية")


def test_english_is_not_taken_for_another_language():
    for text in ("List of Drivers", "Delete the record", "Dubai Public Transport", "Change Driver Status", "Total distance per depot", "Al Quoz"):
        assert not pages.foreign(text), text
