"""The assistant that changes code: from a developer's words to files, with a scripted model."""

import time

import pytest

from aai.workspace.assistant import Unfit, read_answer, replace_once
from aai.workspace.checkpoints import CheckpointError

CALC = "def add(a, b):\n    return a - b\n\n\ndef twice(a):\n    return add(a, a)\n"


def block(path, old, new):
    return f"FILE: {path}\n<<<<<<< SEARCH\n{old}=======\n{new}>>>>>>> REPLACE\n"


def project(f):
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin", automation_mode="fully_automatic")
    ws = f.orchestrator.workspace(pid)
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "calc.py").write_text(CALC)
    return pid, ws, f.chat.create(pid, title="Code", participants=["autonomous_coding"], actor="dev")


def answer(f, cid):
    end = time.time() + 30
    while time.time() < end:
        m = f.chat.get(cid)["messages"][-1]
        if m["status"] != "working":
            return m
        time.sleep(0.05)
    raise AssertionError(m)


def sent(server):
    return "\n".join(str(r) for r in server.requests)


def test_a_request_becomes_a_checked_proposal_and_only_yes_writes(factory, fake_server):
    pid, ws, cid = project(factory)
    fake_server.replies = ["The sum was subtracted.\n\n" + block("calc.py", "    return a - b\n", "    return a + b\n")]
    factory.assistant.ask(cid, actor="dev", text="add gives a wrong result, fix it", path="calc.py", selection={"text": "return a - b", "from": 2, "to": 2})
    m = answer(factory, cid)
    assert m["status"] == "proposed" and m["text"] == "The sum was subtracted.", m
    assert m["plan"]["check"]["state"] == "passed" and "+    return a + b" in m["plan"]["files"][0]["diff"]
    assert (ws / "calc.py").read_text() == CALC  # nothing is written yet
    with pytest.raises(Exception, match="No pending plan"):
        factory.chat.confirm(m["id"], actor="dev", roles=["administrator"], accept=True)
    factory.assistant.decide(m["id"], actor="dev", accept=True)
    assert (ws / "calc.py").read_text() == CALC.replace("a - b", "a + b")
    assert answer(factory, cid)["status"] == "applied"
    factory.assistant.undo(m["id"], actor="dev")
    assert (ws / "calc.py").read_text() == CALC and answer(factory, cid)["status"] == "undone"


def test_a_change_that_does_not_fit_or_compile_goes_back_to_the_model(factory, fake_server):
    pid, ws, cid = project(factory)
    fake_server.replies = [block("calc.py", "    return a * b\n", "    return a + b\n"), block("calc.py", "    return a - b\n", "    return (a + b\n"), block("calc.py", "    return a - b\n", "    return a + b\n")]
    factory.assistant.ask(cid, actor="dev", text="fix add", path="calc.py")
    m = answer(factory, cid)
    assert m["status"] == "proposed" and m["plan"]["corrected"] == 2 and m["plan"]["check"]["state"] == "passed", m


def test_somebody_changed_the_file_meanwhile(factory, fake_server):
    pid, ws, cid = project(factory)
    fake_server.replies = [block("calc.py", "    return a - b\n", "    return a + b\n") + block("new/util.py", "", "X = 1\n")]
    factory.assistant.ask(cid, actor="dev", text="fix add", path="calc.py")
    m = answer(factory, cid)
    assert [f["is_new"] for f in m["plan"]["files"]] == [False, True]
    (ws / "calc.py").write_text(CALC + "# mine\n")
    with pytest.raises(CheckpointError, match="was changed after"):
        factory.assistant.decide(m["id"], actor="dev", accept=True)
    assert not (ws / "new").exists() and "# mine" in (ws / "calc.py").read_text()
    factory.assistant.decide(m["id"], actor="dev", accept=False)
    assert answer(factory, cid)["status"] == "declined"


def test_a_question_changes_nothing_and_paths_stay_inside(factory, fake_server):
    pid, ws, cid = project(factory)
    fake_server.replies = ["twice calls add with the same number."]
    factory.assistant.ask(cid, actor="dev", text="what does twice do?", path="calc.py")
    m = answer(factory, cid)
    assert m["status"] == "posted" and m["plan"]["files"] == []
    fake_server.replies = [block("../out.py", "", "X = 1\n")] * 3
    factory.assistant.ask(cid, actor="dev", text="write a file", path="calc.py")
    m = answer(factory, cid)
    assert m["status"] == "failed" and not (ws.parent / "out.py").exists(), m


def test_blocks_are_placed_exactly_once():
    assert replace_once("a\n  b\nc\n", "b\n", "x\n") == "a\n  x\nc\n"
    assert replace_once("if x:\n        go()\n        stop()\n", "go()\nstop()\n", "go()\nif y:\n    stop()\n") == "if x:\n        go()\n        if y:\n            stop()\n"
    with pytest.raises(Unfit, match="more than once"):
        replace_once("a\na\n", "a\n", "b\n")
    with pytest.raises(Unfit, match="not in the file"):
        replace_once("a\n", "z\n", "b\n")
    words, files = read_answer("Two things.\n```python\n" + block("a.py", "1\n", "2\n") + "```\n" + block("a.py", "3\n", "4\n"), {"a.py": "1\n3\n"}.get)
    assert files == {"a.py": "2\n4\n"} and words == "Two things."
    with pytest.raises(Unfit, match="not complete"):
        read_answer("FILE: a.py\n<<<<<<< SEARCH\n1\n", {"a.py": "1\n"}.get)
