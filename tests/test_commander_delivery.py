"""One spoken request becomes a released application: AAI Commander starts the real delivery and follows it through requirements,
design, development, tests, a defect, the test server, the manual, the approval of another person and production.
The language model and the checks inside the deployed application are scripted; every step between them is the real one."""

from aai.commander import brief as briefs
from test_commander import Agents, Talk
from test_pipeline import Model, env, server, stage, status  # noqa: F401 - the fixtures

REQUEST = ("Create transport software in Python for trips, drivers and buses. Use a blue design. A seat costs AED 25.50. Test it and deploy it.")


def work(t, rounds=200):
    quiet = 0
    for _ in range(rounds):
        t.f.pipelines.advance_all()
        ran = t.f.orchestrator.run_once()
        t.c.tick()
        quiet = 0 if ran is not None else quiet + 1
        if quiet > 3:
            return


def test_a_request_is_built_corrected_tested_and_released(factory, fake_server, env, monkeypatch):  # noqa: F811
    users, _tfs, _pid = env
    f, agents, model = factory, Agents(fake_server), Model()
    f.db.execute("DELETE FROM connections WHERE kind='tfs'")
    results = ["FAIL", "PASS"]  # the first system test finds a defect
    monkeypatch.setattr("aai.quality.system_test.run", lambda ws, url, commands=None: (lambda v: (v, f"VERDICT: {v}\n\nA seat can be booked twice. The checks are replaced in this test." if v == "FAIL" else "VERDICT: PASS\n\nThe checks on the test server are replaced in this test.\n", {}))(
        results.pop(0) if len(results) > 1 else results[0]))

    def answer(body):
        system = body["messages"][0]["content"]
        return agents.answer(body) if system.startswith(("You are AAI Commander", briefs.PROMPT[:80])) else model(body)
    fake_server.replies = answer
    f.users.create("boss", "Pr0duct!Owner26", roles=["product_owner", "project_manager", "technical_lead", "qa_lead", "qa_engineer", "release_manager"])
    t = Talk(f, agents, mode="full_auto")
    assert "Yes, I understand" in t.say(REQUEST, via="voice")
    pid, p = t.order()["project_id"], t.order()["data"]["pipeline"]
    f.users.update(users["release_manager"].id, projects=[pid])
    work(t)

    # the defect went back to development, was corrected and everything after it ran again, without a question
    done = status(f, p)
    heard = t.heard()
    assert results == ["PASS"] and done["system_test"] == "succeeded"
    assert "A later check found something to correct. Done again: Development" in heard
    assert heard.count("Development is finished") == 1  # told once, not after each correction
    assert "TFS" not in heard  # the delivery settled that by itself
    now = t.c.status.project(pid)
    assert {x["key"]: x["state"] for x in now["phases"]}["testing"] in ("done", "waiting") and now["percent"] < 100

    for key in ("manual_testing", "po_acceptance"):  # people may still have to look at it
        if status(f, p)[key] == "waiting":
            f.pipelines.confirm(p, key, user=t.user, ok=True, note="Looked at it")
            work(t)
    # production waits for a person, and never for the one who asked
    s = stage(f, p, "approve_production")
    assert s["status"] == "waiting" and "waits for" in t.heard() and f.pipelines.get(p)["status"] != "completed"
    assert "is complete" not in t.heard()
    a = f.approvals.get(s["approval_id"])
    f.approvals.decide(a["id"], users["release_manager"], "approve", artifact_sha=a["artifact_hash"])
    work(t)
    assert f.pipelines.get(p)["status"] == "completed", status(f, p)
    now = t.c.status.project(pid)
    assert now["percent"] == 100 and {x["key"]: x["state"] for x in now["phases"] if x["state"] != "done"} == {}
    assert t.order()["status"] == "done"
    assert (f.orchestrator.workspace(pid) / "help/en/USER_MANUAL.pdf").is_file()
    t.c.library.scan()
    assert {"manual", "video"} <= {x["kind"] for x in t.c.library.items(projects={pid}) if x["project_id"] == pid}
    notes = t.c.store.notes(pid, limit=500)
    assert {n["sender"] for n in notes} >= {"business_requirements"} and any(n["kind"] == "result" for n in notes)
