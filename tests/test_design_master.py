"""One screen first, a person approves it, then all the others are made like it in few answers of the model. Found on the person's computer: the design agent
worked 1000 minutes on 33 screens, and only then could anybody see them."""
import json
import os
import re
import socket
import threading
import time
from pathlib import Path

import pytest

from aai.harness import design_master, screen_bulk
from aai.pipeline import design_approval
from aai.pipeline.artifacts import design_problems
from aai.pipeline.engine import PipelineError
from test_design_pages import LocalModel, module  # noqa: F401
from test_design_request import draft, wish
from test_ui_browser import BY, browser, sign_in, ui  # noqa: F401 - fixtures
from tests.test_pipeline import drive, env, server, stage  # noqa: F401
from tests.test_screen_batches import delivery, stories  # noqa: F401

NAMES = tuple(f"driver-page-{c}" for c in "iabcdefgh")  # story 1 belongs to the second name
WISHES = [{"quote": "green buttons", "op": "colour", "part": "buttons", "value": "green"}, {"quote": "Depot is Garage", "op": "label", "screen": "driver-page-a", "old": "Depot", "value": "Garage", "translation": "المرآب"}]


def few(sid):
    """The short form, as a small model writes it."""
    return {"id": sid, "layout": "approval", "purpose": "Decide about a driver.", "fields": ["Hire date*|date|2026-01-02", "Depot|select|Al Quoz, Jebel Ali", {"label": "Reason", "type": "textarea"}],
            "columns": ["Driver", "Status"], "rows": [["Sample One", "Active"], ["Sample Two", "Draft"]], "actions": ["Approve", "Reject"], "error": "The date is missing."}


@pytest.fixture
def studio(delivery, fake_server):  # noqa: F811
    start, designer, users, f = delivery
    f.orchestrator.harness_cfg["design_master_first"] = True
    local, asked = LocalModel(WISHES), {"bulk": [], "one": 0}

    def answer(body):
        system, text = body["messages"][0]["content"], body["messages"][-1]["content"]
        if "Split the request" in system or system.startswith("Translate short"):
            return local(body)
        if text.startswith(screen_bulk.BULK):
            ids = [s["id"] for s in json.loads(re.search(r"\[\{.*\}\]", text.split("\nSCREENS\n")[1], re.S)[0])]
            asked["bulk"].append(ids)
            assert "APPROVED SCREEN" in text or not f.orchestrator.harness_cfg["design_master_first"]
            return json.dumps({"screens": [few(i) for i in ids if i not in asked.get("silent", ())]})
        asked["one"] += text.startswith("Describe ONE screen")
        return designer(body)

    def go(count=18, screens=NAMES):
        fake_server.replies = answer
        p, ws = start(stories(count, screens))
        return p, ws, stage(f, p, "ui_ux")["task_id"]
    return go, asked, users, f


def test_one_screen_waits_and_the_others_follow_in_bulk(studio):
    go, asked, users, f = studio
    p, ws, tid = go()
    f.approvals.autopilot.set(f.pipelines.get(p)["project_id"], "autopilot", user=users["product_owner"])  # also here a person looks at the first screen
    drive(f)
    drive(f)
    pid, boss = f.pipelines.get(p)["project_id"], users["product_owner"]
    task, st = f.orchestrator.task(tid), stage(f, p, "ui_ux")
    assert task["status"] == "paused" and task["attempts"] == 0 and st["status"] == "running" and "Look at it and approve it" in st["message"]
    assert st["evidence"]["master_screen"] == "driver-page-a"
    assert asked == {"bulk": [], "one": 1} and design_approval.waiting(f.pipelines, pid) == [{"task": tid, "screen": "driver-page-a"}]
    folder = ws / f"docs/aai/design_drafts/{tid}/mockups"
    assert {x.name for x in folder.iterdir()} == {"driver-page-a.html", "driver-page-a-ar.html"} and not list((ws / "docs/aai/mockups").glob("*.html"))
    first = (folder / "driver-page-a.html").read_text("utf-8")
    assert all(f'data-testid="nav-{n}"' in first for n in NAMES)
    # A person who resumes the task without deciding gets the same page, and nothing is made.
    f.orchestrator.control(tid, "resume", "admin")
    drive(f)
    assert f.orchestrator.task(tid)["status"] == "paused" and asked["one"] == 1
    # The person wants something else first.
    with pytest.raises(PipelineError):
        design_approval.decide_master(f.pipelines, pid, tid, users["developer"])
    design_approval.decide_master(f.pipelines, pid, tid, boss, "green buttons. Depot is Garage")
    drive(f)
    now = (folder / "driver-page-a.html").read_text("utf-8")
    assert f.orchestrator.task(tid)["status"] == "paused" and now != first and "Garage" in now and ">Depot<" not in now
    assert "المرآب" in (folder / "driver-page-a-ar.html").read_text("utf-8")
    assert asked["one"] == 1 and not asked["bulk"]
    design_approval.decide_master(f.pipelines, pid, tid, boss)
    drive(f)
    assert f.orchestrator.task(tid)["status"] == "succeeded", f.orchestrator.task(tid)["error"]
    assert asked["one"] == 1 and [len(x) for x in asked["bulk"]] == [4, 4]
    assert design_problems(ws / "docs/aai") == [] and not list(folder.glob("*.html"))
    pages = {x.stem: x.read_text("utf-8") for x in (ws / "docs/aai/mockups").glob("*.html")}
    assert set(pages) == {n + e for n in NAMES for e in ("", "-ar")} and pages["driver-page-a"] == now
    assert all("#113525" in x for x in pages.values()) and "#113525" not in first  # the green
    assert "Garage" in pages["driver-page-c"] and "المرآب" in pages["driver-page-c-ar"] and ">Depot<" not in pages["driver-page-c"]
    assert not re.search(r"<label[^>]*>[A-Za-z]", pages["driver-page-c-ar"].split("<main")[1])
    with pytest.raises(PipelineError):
        design_approval.decide_master(f.pipelines, pid, tid, boss)


def test_a_screen_that_is_missing_in_the_bulk_is_made_alone(studio):
    go, asked, users, f = studio
    asked["silent"] = ("driver-page-d",)
    p, ws, tid = go()
    design_approval.decide_master(f.pipelines, f.pipelines.get(p)["project_id"], tid, users["product_owner"])
    drive(f)
    assert f.orchestrator.task(tid)["status"] == "succeeded", f.orchestrator.task(tid)["error"]
    assert ["driver-page-d"] in asked["bulk"] and asked["one"] == 2 and (ws / "docs/aai/mockups/driver-page-d-ar.html").is_file()


def test_a_redesign_shows_one_screen_first(module):  # noqa: F811
    model = LocalModel([{"quote": "green buttons", "op": "colour", "part": "buttons", "value": "green"}])
    f, project, docs = made = module(model, 12)
    f.orchestrator.harness_cfg["design_master_first"] = True
    boss = f.users.create("boss", ui.PW, roles=["product_owner"], projects=["*"])
    task, folder, _ = draft(made, wish("green buttons"))
    assert task["status"] == "paused" and len(list((folder / "mockups").glob("*.html"))) == 2 and len(model.asked) <= 5
    model.changes = [{"quote": "black menu", "op": "colour", "part": "menu", "value": "black"}]
    design_approval.decide_master(f.pipelines, project, task["id"], boss, "black menu")
    f.orchestrator.run_until_idle()
    assert f.orchestrator.task(task["id"])["status"] == "paused"
    design_approval.decide_master(f.pipelines, project, task["id"], boss)
    f.orchestrator.run_until_idle()
    assert f.orchestrator.task(task["id"])["status"] == "succeeded", f.orchestrator.task(task["id"])["error"]
    pages = [x.read_text("utf-8") for x in (folder / "mockups").glob("*.html")]
    assert len(pages) == 24 and all("--rail:#111111" in x for x in pages)
    told = json.loads(f.db.one("SELECT data FROM task_events WHERE task_id=? AND kind='design_request' ORDER BY id DESC LIMIT 1", (task["id"],))["data"])
    assert {x["what"] for x in told["done"]} == {"accent", "menu"} and told["text"] == "green buttons\nblack menu"


def test_words_that_nobody_understands_keep_the_first_screen(module):  # noqa: F811
    model = LocalModel([])
    f, project, docs = made = module(model, 5)
    f.orchestrator.harness_cfg["design_master_first"] = True
    boss = f.users.create("boss", ui.PW, roles=["product_owner"], projects=["*"])
    task, folder, _ = draft(made, "Compose complete requirement-specific application screens, a redesign")
    assert task["status"] == "paused", task["error"]
    design_approval.decide_master(f.pipelines, project, task["id"], boss, "make it nice")
    f.orchestrator.run_until_idle()
    assert design_master.waits(json.loads(f.db.one("SELECT state FROM checkpoints WHERE task_id=?", (task["id"],))["state"]))


def test_the_person_decides_in_the_studio_and_downloads_a_pdf(studio, browser):  # noqa: F811
    import uvicorn
    from aai.web.server import create_app
    go, asked, users, f = studio
    p, ws, tid = go()
    drive(f)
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
        ctx.set_default_timeout(20_000)
        pg = ctx.new_page()
        sign_in(pg, f"http://127.0.0.1:{port}", "boss")
        pg.evaluate(f"location.hash = '#/pipeline/{p}'")
        pg.click(BY("open-first-screen"))
        pg.wait_for_selector(BY("first-screen"))
        shots = os.environ.get("AAI_SHOTS")
        if shots:
            pg.wait_for_load_state("networkidle")
            pg.screenshot(path=shots + "/first.png")
        pg.click(BY("first-other") + " summary")
        pg.fill(BY("first-changes"), "green buttons")
        with pg.expect_response(lambda r: r.url.endswith("/first-screen") and r.ok):
            pg.click(BY("first-send"))
        drive(f)
        pg.reload()
        with pg.expect_response(lambda r: r.url.endswith("/first-screen") and r.ok):
            pg.click(BY("first-approve"))
        drive(f)
        assert f.orchestrator.task(tid)["status"] == "succeeded"
        pg.reload()
        with pg.expect_response(lambda r: r.url.endswith("/current.pdf")) as answer, pg.expect_download() as got:
            pg.click(BY("studio-pdf"))
        assert answer.value.ok, answer.value.text()
        data = got.value.path().read_bytes()
        if shots:
            Path(shots, "design.pdf").write_bytes(data)
        assert got.value.suggested_filename == "design-current.pdf" and data.startswith(b"%PDF")
        assert len(re.findall(rb"/Type\s*/Page\b", data)) == 2 * len(NAMES)
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(10)


def test_retry_finishes_the_design_that_stopped_on_a_field_language(studio, monkeypatch):
    """Task #120 on the person's computer: every screen was described, and the page of one had the same data-testid twice."""
    go, asked, users, f = studio
    from aai.harness import screen_batches, screen_html
    f.orchestrator.harness_cfg["design_master_first"] = False
    right = screen_html.give_test_ids

    def of_2_3_0(made):
        right(made)
        made["fields"][0]["testid"] = f"{made['id']}-language"
    monkeypatch.setattr(screen_batches.screen_html, "give_test_ids", of_2_3_0)
    p, ws, tid = go()
    assert "Duplicate data-testid" in f.orchestrator.task(tid)["error"]
    monkeypatch.setattr(screen_batches.screen_html, "give_test_ids", right)
    f.orchestrator.harness_cfg["design_master_first"] = True
    before = (asked["one"], len(asked["bulk"]))
    f.pipelines.retry(p, "ui_ux", user=users["product_owner"])
    drive(f)
    assert f.orchestrator.task(tid)["status"] == "succeeded", f.orchestrator.task(tid)["error"]
    assert (asked["one"], len(asked["bulk"])) == before and len(list((ws / "docs/aai/mockups").glob("*.html"))) == 2 * len(NAMES)
