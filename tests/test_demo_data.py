"""The Demo Data Agent: what it writes fits together, what people entered stays, and it works only on the test server of this PC.

The runs against real applications need the build programs. They run with AAI_REAL_APPS=1; AAI_REAL_ONLY=hrms-aspnet chooses some."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest

from aai import generators as g
from aai.generators import definition, demo_data, demo_words, serve, stacks
from aai.generators.conformance import Client
from aai.generators.references import REFERENCES
from aai.harness import demo_data as agent
from aai.harness.loop import NullHooks
from aai.llm.types import LLMError

REAL = os.environ.get("AAI_REAL_APPS") == "1"
ONLY = {x for x in os.environ.get("AAI_REAL_ONLY", "").split(",") if x}
NOW = datetime(2026, 12, 30, 10, 0)
ARABIC = re.compile(r"[\u0600-\u06ff]")


def tables(**made):
    return {n: {"label": n.title(), "label_ar": n, "before": b, "made": m, "states": {}, "why": "" if m or b else "Nothing to choose from."} for n, (b, m) in made.items()}


def result(stopped=False, **made):
    t = tables(**made)
    return {"stopped": stopped, "at": NOW.isoformat(), "blueprint": "x", "made": sum(x["made"] for x in t.values()), "steps": 2, "filled": sum(bool(x["made"]) for x in t.values()),
            "kept": sum(bool(x["before"]) for x in t.values()), "empty": [n for n, x in t.items() if not x["made"] and not x["before"]], "tables": t, "refused_steps": {}}


@pytest.fixture
def workspace(tmp_path):
    """A project whose generated application runs on this PC, without the application."""
    bp, ws = REFERENCES["visa"](), tmp_path / "ws"
    for name, content in ((".aai/blueprint.json", bp), (".aai_deploy/test/server.json", {"pid": 1, "port": 18080}),
                          ("docs/aai/run.json", {"start": ["x"], "users": [{"role": "administrator", "username": "admin", "password": "Trial"}]})):
        (ws / name).parent.mkdir(parents=True, exist_ok=True)
        (ws / name).write_text(json.dumps(content), encoding="utf-8")
    return ws


class Hooks(NullHooks):
    def __init__(self, wanted=None):
        self.events, self.wanted, self.saved = [], wanted, None

    def emit(self, kind, data):
        self.events.append((kind, data))

    def control(self):
        return self.wanted

    def checkpoint(self, step, state):
        self.saved = state


def run(ws, monkeypatch, got, hooks=None, state=None):
    class Filler:
        def __init__(self, base, bp, admin, **kw):
            assert base == "http://127.0.0.1:18080" and admin == ("admin", "Trial")
            self.kw = kw

        def run(self):
            if isinstance(got, Exception):
                raise got
            self.kw["say"](1, 2, "Visa types: 4")
            return got
    monkeypatch.setattr(demo_data, "Filler", Filler)
    return agent.run(None, None, {}, SimpleNamespace(policy=SimpleNamespace(workspace=ws)), hooks or Hooks(), state)


def test_the_words_have_both_languages():
    for table in ("nationality", "leave_type", "country", "unheard_of_type", "unheard_of"):
        pairs = demo_words.choices(table) or demo_words.unknown(table, "Thing")
        assert len({en for en, _ in pairs}) == len(pairs) >= 3
    assert all(ARABIC.search(ar) and not ARABIC.search(en) for en, ar in demo_words.choices("leave_type"))
    people = [demo_words.person(k) for k in range(60)]
    assert len({p[0] if isinstance(p, tuple) else str(p) for p in people}) == 60


@pytest.mark.parametrize("ref", sorted(REFERENCES))
def test_every_table_is_filled_after_the_tables_it_points_to(ref):
    bp = REFERENCES[ref]()
    f = demo_data.Filler("http://127.0.0.1:1", bp, ("a", "b"), now=NOW)
    order = [n for what, n in f.order() if what == "make"]
    assert set(order) == set(f.entities)
    for n, e in f.entities.items():
        for s in e["fields"].values():
            if s["type"] == "reference" and s["required"] and s["to"] != n:
                assert order.index(s["to"]) < order.index(n), f"{n} needs {s['to']}"


def test_only_a_generated_application_that_runs_on_this_pc(workspace):
    assert agent.target(workspace)[0] == "http://127.0.0.1:18080"
    (workspace / ".aai_deploy/test/server.json").unlink()
    with pytest.raises(ValueError, match="Deploy it to the test server first"):
        agent.target(workspace)
    (workspace / ".aai/blueprint.json").unlink()
    with pytest.raises(ValueError, match="generated from a blueprint"):
        agent.target(workspace)


def test_the_task_tells_what_was_made_and_what_stays_empty(workspace, monkeypatch):
    hooks = Hooks()
    r = run(workspace, monkeypatch, result(visa_type=(0, 4), country=(9, 0), fee=(0, 0)), hooks)
    assert r.status == "succeeded" and "4 records in 1 of 3 tables" in r.summary and "1 tables had records already" in r.summary and "Fee (Nothing to choose from.)" in r.summary
    assert hooks.events == [("demo_data", {"table": "Visa types: 4", "batch": 1, "total": 2})]
    assert agent.report(workspace)["made"] == 4


@pytest.mark.parametrize("got,text", [(demo_data.CannotFill("The first password does not work."), "first password"), (httpx.ReadTimeout("x"), "stopped answering"), (result(fee=(0, 0)), "No record could be made")])
def test_what_goes_wrong_is_a_sentence(workspace, monkeypatch, got, text):
    r = run(workspace, monkeypatch, got)
    assert r.status == "failed" and text in r.error + r.summary and r.error + r.summary


def test_a_pause_goes_on_and_counts_everything_once(workspace, monkeypatch):
    hooks = Hooks("pause")
    r = run(workspace, monkeypatch, result(True, country=(2, 0), visa_type=(0, 4), fee=(0, 0)), hooks)
    assert r.status == "paused" and hooks.saved["report"]["made"] == 4
    r = run(workspace, monkeypatch, result(country=(2, 0), visa_type=(4, 0), fee=(0, 5)), state=hooks.saved)
    got = agent.report(workspace)
    assert r.status == "succeeded" and (got["made"], got["filled"], got["kept"], got["steps"]) == (9, 2, 1, 4)
    assert run(workspace, monkeypatch, result(True, fee=(0, 1)), Hooks("cancel")).status == "cancelled"


def test_the_model_is_asked_only_for_lists_nobody_knows_and_may_fail():
    asked = {"seal_type": "Seal type", "wax": "Wax"}
    good = {"seal_type": [{"en": "Lead", "ar": "رصاص"}, {"en": "Plastic", "ar": "بلاستيك"}, {"en": "plastic", "ar": "x"}, {"en": "Steel", "ar": "فولاذ"}, {"en": "<b>", "ar": "ب"}, "no"],
            "wax": [{"en": "Red", "ar": "أحمر"}], "users": [{"en": "a", "ar": "b"}] * 5}
    assert agent._entries(good, asked) == {"seal_type": [("Lead", "رصاص"), ("Plastic", "بلاستيك"), ("Steel", "فولاذ")]}
    assert agent._entries([1], asked) == {}

    class Gateway:
        def __init__(self, answer):
            self.answer = answer

        def model_for(self, purpose):
            return {"id": "m"} if self.answer else None

        def chat(self, purpose, req):
            if isinstance(self.answer, Exception):
                raise self.answer
            return SimpleNamespace(content=self.answer, model_id="m")

    def ask(answer):
        return agent._model_lists(SimpleNamespace(gateway=Gateway(answer)), SimpleNamespace(model_purpose="demo_data"), "Customs seals", Hooks(), [])(asked)
    assert list(ask(json.dumps(good))) == ["seal_type"]
    assert ask(LLMError("down")) == ask("not json") == ask(None) == {}


def test_the_button_starts_one_task_for_an_administrator(factory, workspace):
    from fastapi.testclient import TestClient

    from aai.web.server import create_app
    factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"], projects=["*"])
    factory.users.create("dev", "Dev3loper!Pass", roles=["developer"], projects=["*"])
    pid = factory.orchestrator.create_project(name="Visas", created_by="admin", automation_mode="semi_automatic")
    pl = factory.pipelines.start(project_id=pid, request="Visas", created_by="admin")
    url = f"/api/pipelines/{pl}/demo_data"
    with TestClient(create_app(factory, start_workers=False)) as c:
        def login(u, pw):
            c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": u, "password": pw}).json()["csrf"]
        login("dev", "Dev3loper!Pass")
        assert c.post(url).status_code == 403
        login("admin", "Adm1n!Passw0rd")
        assert c.post(url).status_code == 400 and not c.get(url).json()["ready"]
        shutil.copytree(workspace, factory.orchestrator.workspace(pid), dirs_exist_ok=True)
        got = c.post(url).json()
        assert got["ready"] and got["task"]["status"] == "queued", "the click is the approval"
        assert c.post(url).status_code == 409, "one at a time"
        factory.db.execute("UPDATE tasks SET status='succeeded' WHERE id=?", (got["task"]["id"],))
        factory.db.execute("UPDATE pipeline_stages SET status='running' WHERE pipeline_id=? AND key='deploy_test'", (pl,))
        assert "being deployed" in c.post(url).text


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
@pytest.mark.parametrize("ref,stack", [(r, s) for r in sorted(REFERENCES) for s in g.BACKENDS])
def test_the_running_application_is_filled_once_with_records_that_fit(tmp_path, ref, stack):
    if ONLY and f"{ref}-{stack}" not in ONLY:
        pytest.skip("not chosen")
    s, bp = stacks.STACKS[stack], REFERENCES[ref]()
    if missing := [t for t in s.tools if not shutil.which(t)]:
        pytest.skip(f"missing on this computer: {', '.join(missing)}")
    g.into(tmp_path, bp, stack)
    for argv in [*s.install, *s.build]:
        if argv[0] == "npm":
            continue  # the pages are not needed here
        done = subprocess.run([shutil.which(argv[0]) or argv[0], *argv[1:]], cwd=tmp_path, capture_output=True, text=True, timeout=900)
        assert done.returncode == 0, (done.stdout + done.stderr)[-3000:]
    (tmp_path / "check.sqlite").touch()
    with serve.running(tmp_path, stack, {"DB_CONNECTION": "sqlite", "DB_DATABASE": str(tmp_path / "check.sqlite")}, tmp_path / "server.log") as app:
        other = {**bp, "project": {**bp["project"], "name": "Another"}}
        with pytest.raises(demo_data.CannotFill, match="another version"):
            demo_data.Filler(app.base, other, serve.ADMIN).run()
        with pytest.raises(demo_data.CannotFill, match="password"):
            demo_data.Filler(app.base, bp, (serve.ADMIN[0], "Wrong-Password-1")).run()
        asked = iter(range(10 ** 6))
        part = demo_data.Filler(app.base, bp, serve.ADMIN, stopped=lambda: next(asked) > 45).run()
        assert part["stopped"] and 0 < part["made"] < 47
        first = demo_data.Filler(app.base, bp, serve.ADMIN, resume=True)
        got = first.run()
        assert not got["empty"] and not got["refused_steps"], got
        assert {n for n, t in got["tables"].items() if t["before"]} == {n for n, t in part["tables"].items() if t["made"]}, "what is there stays"
        assert not [r for rows in first.rows.values() for r in rows if r.goal and r.goal != r.state], "also what the stopped run left half done is brought to its state"
        again = demo_data.Filler(app.base, bp, serve.ADMIN).run()
        assert again["made"] == 0 and again["kept"] == len(first.entities)
        look = Client(app.base, "demo.officer", serve.ADMIN[1])
        for n, e in definition.define(bp)["entities"].items():
            if e["workflow"] and got["tables"][n]["made"] > 5:
                assert len(got["tables"][n]["states"]) > 1, f"{n} is in one state only"
            for i in look.ids(n)[:20]:
                v = look.get(n, i)["values"]
                for a, b in demo_data._date_orders(bp, n):
                    if v.get(a) and v.get(b):
                        assert v[a] <= v[b], f"{n} {i}: {a} after {b}"


