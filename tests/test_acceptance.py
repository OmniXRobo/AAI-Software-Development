"""The acceptance utility itself (spec 43), exercised against the scripted test model.

These tests check that the utility executes and reports honestly; they are not the acceptance run, which only
counts when performed on the Windows 11 PC with the real local model.
"""

from __future__ import annotations


from aai import acceptance
from conftest import act


def test_acceptance_runs_checks_and_reports(factory, fake_server):
    f = factory

    calls = {"n": 0}

    def scripted(body):
        calls["n"] += 1
        msgs = body.get("messages", [])
        last = msgs[-1]["content"] if msgs else ""
        first = msgs[1]["content"] if len(msgs) > 1 else ""
        if "READY" in last:
            return "READY"
        if "جاهز" in last:
            return "جاهز"
        if "write a short README" in first and len(msgs) <= 3:
            return act("write_file", path="README.md", content="# Acceptance\nChecks the AAI installation.\n")
        if "review the README" in first and len(msgs) <= 3:
            return act("read_file", path="README.md")
        return act("finish", summary="done")
    fake_server.replies = scripted
    answers = iter(["y"])
    rep = acceptance.run(f.settings.home, only=["model_startup", "inference", "agent_execution",
                                                "agent_communication", "standup", "backup_restore", "background"],
                         manual=True, ask=lambda q: next(answers, "s"), say=lambda s: None, factory=f)
    by = {r["id"]: r for r in rep["results"]}
    assert by["model_startup"]["status"] == "passed"
    assert by["inference"]["status"] == "passed" and by["inference"]["evidence"]["results"][1]["language"] == "ar"
    assert by["agent_execution"]["status"] == "passed", by["agent_execution"]
    assert by["agent_communication"]["status"] == "passed", by["agent_communication"]
    assert by["standup"]["status"] == "passed", by["standup"]
    assert by["backup_restore"]["status"] == "passed", by["backup_restore"]
    assert by["background"]["status"] == "confirmed"  # tester answer, never reported as passed
    assert by["windows11"]["status"] == "skipped" and rep["counts"]["skipped"] == 11
    md = (f.settings.home / "acceptance").glob("acceptance-*.md")
    assert "| Agent execution | passed |" in next(md).read_text(encoding="utf-8")


def test_acceptance_without_tester_or_prerequisites(factory):
    rep = acceptance.run(factory.settings.home, only=["windows11", "tts", "stt", "background", "normal_user"],
                         manual=False, say=lambda s: None, factory=factory)
    by = {r["id"]: r["status"] for r in rep["results"]}
    assert by["background"] == "skipped"  # no tester answer: not passed
    assert by["windows11"] in ("not_available", "passed", "failed") and by["tts"] in ("not_available", "failed")
    assert by["stt"] in ("not_available", "failed", "skipped")
    assert "passed" not in (by["tts"], by["background"])
