"""The stand-up in everyday words: yesterday, today, problems, and the help needed from people. Asked for on the
intranet PC, where agents read out raw errors, a Java path and the same failure four times."""

import re

import pytest

from aai.standup import render

TODAY = "2026-12-24T00:00:00.000+00:00"
Y, T = "2026-12-23T10:00:00.000+00:00", "2026-12-24T05:00:00.000+00:00"
BUILD = "[Pipeline #2] Build the application (plan, compile, test, fix until green) — P0{n} {x}"
RAW = re.compile(r"#\d|[\w/]+\.(?:java|py|md)\b|data-testid|read_file|search_code|P0\d|task_|Pipeline #|consecutive")


def facts(**kw):
    return {"period": {"since": Y, "until": T, "today": TODAY}, "completed": [], "current": [], "problems": [], "fixed": [],
            "waiting": [], "next": [], "tests": [], "tests_passed": 0, "tests_failed": 0, "files_changed": [], **kw}


def done(tid, title, ts):
    return {"task_id": tid, "title": title, "finished_at": ts, "verified": True}


def problem(tid, title, detail, ts=Y, kind="failed", state="open"):
    return {"task_id": tid, "title": title, "kind": kind, "detail": detail, "ts": ts, "state": state}


def blocker(kind, description, roles="technical_lead", type_="role", **kw):
    return {"id": 1, "kind": kind, "description": description, "waiting_on_type": type_, "waiting_on": roles,
            "required_action": "", "task_id": None, **kw}


def said(f, lang="en"):
    return {k: v for k, v, _ in render.agent_sections(f, lang)}


def test_what_was_on_the_screen_becomes_plain():
    loop = "Agent repeated the same action (search_code) without progress."
    ids = "; ".join(["trip-approval: a missing data-testid"] * 20)
    java = "4 consecutive tool errors; last: File not found: src/main/java/com/example/bustripwebapp/TripController.java"
    f = facts(
        completed=[done(1, BUILD.format(n=1, x="Book a trip"), Y), done(2, BUILD.format(n=2, x="Approve a trip"), Y),
                   done(3, "[Pipeline #2] Write the user manual", T)],
        current=[{"task_id": 9, "title": BUILD.format(n=3, x="Print the ticket"), "status": "running"}],
        problems=[problem(88, "[Pipeline #2] Write the user manual", loop.replace("search_code", "list_files"), state="solved"),
                  problem(88, "[Pipeline #2] Write the user manual", loop, state="solved"),
                  problem(88, "[Pipeline #2] Write the user manual", loop, state="solved"),
                  problem(88, "[Pipeline #2] Write the user manual", loop, kind="task_failed", state="solved"),
                  problem(59, "[Pipeline #2] Independent code review", java, ts=T),
                  problem(19, "[Pipeline #2] Design the screens: mock-ups for approval", ids, ts=T)])
    s = said(f)
    assert s["completed"] == ("Yesterday I finished building the application (“Book a trip” and “Approve a trip”)."
                              " Today I have already finished the user manual.")
    assert s["current"] == "Today I am working on building the application (“Print the ticket”)."
    assert s["problems"].count("went round in circles") == 1
    assert "Yesterday: I went round in circles on the user manual and stopped. This is solved." in s["problems"]
    assert ("Today: I looked for a part of the application that is not there while I worked on the quality check of the"
            " application. This is not solved yet.") in s["problems"]
    assert "did not pass our own quality check" in s["problems"]
    for lang in ("en", "ar"):
        for topic, text in said(f, lang).items():
            assert not RAW.search(text), (topic, text)
    ar = said(f, "ar")
    assert "بالأمس" in ar["completed"] and "اليوم" in ar["current"] and "دليل المستخدم" in ar["completed"]


@pytest.mark.parametrize("kind,description,expect", [
    ("approval", "Pipeline #2 stage 'Approve the UI/UX design (or ask for changes)' is waiting for approval #7.", "screen designs"),
    ("decision", "Pipeline #2 is waiting for an answer: Choose the technology, framework, coding style and integrations.", "choose the technology"),
    ("sign_off", "Pipeline #2 is waiting for sign-off: Manual testing sign-off by testers.", "try the application yourself"),
    ("needs_attention", "Pipeline #2 stage 'Create epics, features, user stories and acceptance criteria in TFS (linked)': HTTP 404:"
     " VS402323: Work item type User Story does not exist", "TFS / Azure DevOps did not accept"),
    ("approval", "Task #5 'Import the vehicles' is waiting for approval #9 (database_execution).", "“Import the vehicles”"),
])
def test_help_says_what_a_person_has_to_do(kind, description, expect):
    f = facts(waiting=[blocker(kind, description, "product_owner,project_manager")])
    s = said(f)["help"]
    assert s.startswith("I need your help. ") and expect in s and "product owner or project manager" in s
    assert not RAW.search(s) and "VS402323" not in s and "404" not in s
    ar = said(f, "ar")["help"]
    assert "أحتاج إلى مساعدتكم" in ar and "مالك المنتج" in ar and not RAW.search(ar)
    assert render.card(f, "en") == "Needs your help"


def test_nothing_is_invented_and_waiting_for_a_colleague_is_no_call_for_help():
    s = said(facts())
    assert s == {"completed": "I did not finish any work yesterday or today.", "current": "I have nothing to work on at the moment.",
                 "problems": "I had no problems yesterday or today.", "help": "I do not need any help from you."}
    f = facts(next=[{"task_id": 5, "title": "Vehicle list"}],
              waiting=[blocker("agent_dependency", "", "database_development", "agent", task_id=5, waiting_on_name="Ahmed")])
    assert said(f)["current"] == "I can start on “Vehicle list” when Ahmed has finished."
    assert said(f)["help"] == "I do not need any help from you." and render.card(f, "en") == "Waiting for Ahmed"
    lost = facts(problems=[problem(3, "Vehicle list", "strange", ts=T, kind="task_failed")])
    assert "whether I should try “Vehicle list” again" in said(lost)["help"]


def test_older_meetings_without_days_can_still_be_read():
    f = facts(completed=[done(1, "Trips table", Y)])
    f["period"] = {"since": None, "until": T}
    assert said(f)["completed"] == "I finished “Trips table”."


def test_meeting_sums_up_what_people_must_do(factory):
    o, me = factory.orchestrator, factory.meetings
    pid = o.create_project(name="Bus", created_by="admin")
    old = o.create_task(project_id=pid, title="Old work", agent_id="backend_development", created_by="admin")
    factory.db.execute("UPDATE tasks SET status='succeeded', finished_at='2026-01-04T10:00:00.000+00:00' WHERE id=?", (old,))
    bad = o.create_task(project_id=pid, title="Vehicle list", agent_id="backend_development", created_by="admin")
    factory.db.execute("UPDATE tasks SET status='blocked', error='dependency #1 failed' WHERE id=?", (bad,))
    v = me.start(me.prepare(pid, organizer="pm"), actor="pm")
    assert "Before that, the team finished 1 other piece of work." in v["turns"][0]["text"]
    while v["status"] == "live":
        v = me.advance(v["id"], actor="pm")
    end = v["turns"][-1]["text"]
    assert "We need your help with this:" in end and "“Vehicle list”" in end and end.count("Vehicle list") == 1
    assert [t["topic_label"] for t in v["turns"]][1:5] == ["Done yesterday and today", "Today", "Problems", "Help needed from you"]
    for lang in ("en", "ar"):
        assert "Vehicle list" in me.minutes_html(v["id"], lang)
