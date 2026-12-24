"""Root causes fixed in the V1.1 upgrade: processes, database, backup, reuse of results, solution memory, tiers."""
import json
import os
import sqlite3
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest

from aai import backup as backup_mod
from aai import proc
from aai.config import type_errors
from aai.harness.build_recovery import fingerprint
from aai.harness.development_performance import window
from aai.harness.filehash import FileHashes
from aai.harness.policy import Policy
from aai.harness.result_cache import ResultCache, reusable, source_hash
from aai.harness.solution_memory import SolutionMemory, Tracker, signature
from aai.harness.tools import run_argv
from aai.llm.tiers import assess
from aai.llm.types import ChatMessage
from aai.storage import db as db_mod
from aai.storage.db import Database
from conftest import act

PY = Path(sys.executable).name
# starts a child that starts a grandchild; the grandchild writes a file after a while if it is still alive
TREE = ("import subprocess, sys; subprocess.run([sys.executable, '-c', \"import time, pathlib; print('up', flush=True);"
        " time.sleep(3); pathlib.Path('survived').write_text('x')\"])")


# --- processes --------------------------------------------------------------------------------------------------------
def test_timeout_ends_the_whole_process_tree(tmp_path):
    t0 = time.monotonic()
    with pytest.raises(proc.subprocess.TimeoutExpired) as e:
        proc.run([sys.executable, "-c", TREE], cwd=tmp_path, timeout=1.2)
    assert time.monotonic() - t0 < 3 and "up" in e.value.stdout
    time.sleep(3)
    assert not (tmp_path / "survived").exists(), "the grandchild went on after the timeout"


def test_cancel_stops_a_running_command(tmp_path):
    p = Policy(tmp_path, {"run_command"}, {PY}, command_timeout=60)
    t0 = time.monotonic()
    p.interrupted = lambda: time.monotonic() - t0 > 1
    r = run_argv(p, [PY, "-c", "import time; print('working', flush=True); time.sleep(50)"])
    assert not r.ok and r.data["interrupted"] and "working" in r.output and time.monotonic() - t0 < 10


def test_background_program_does_not_hold_the_caller(tmp_path):
    code = ("import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(6)']);"
            " print('done')")
    t0 = time.monotonic()
    r = proc.run([sys.executable, "-c", code], cwd=tmp_path, timeout=30)
    assert r.returncode == 0 and r.stdout.strip() == "done" and time.monotonic() - t0 < 5
    assert proc.run([sys.executable, "-c", "print(input())"], input="héllo\n").stdout.strip() is not None


def test_cancelling_a_task_stops_its_build(factory, fake_server):
    f = factory
    pid = f.orchestrator.create_project(name="C", automation_mode="fully_automatic", created_by="t")
    fake_server.replies = [act("run_command", argv=[PY, "-c", "import time; time.sleep(60)"])]
    tid = f.orchestrator.create_task(project_id=pid, title="Long", agent_id="autonomous_coding", created_by="t")
    th = threading.Thread(target=f.orchestrator.run_once)
    t0 = time.monotonic()
    th.start()
    while time.monotonic() - t0 < 20 and not any(e["kind"] == "action" for e in f.orchestrator.events(tid)):
        time.sleep(0.05)
    f.orchestrator.control(tid, "cancel", "t")
    th.join(15)
    assert not th.is_alive() and f.orchestrator.task(tid)["status"] == "cancelled"


# --- database -----------------------------------------------------------------------------------------------------------
def test_failed_begin_releases_the_database(tmp_path):
    d = Database(tmp_path / "a.db")
    with d.transaction():
        with pytest.raises(sqlite3.OperationalError):
            with d.transaction():
                pass
    done = []
    th = threading.Thread(target=lambda: done.append(d.one("SELECT 1 AS n")["n"]))
    th.start()
    th.join(5)
    assert done == [1], "another thread waits for ever on the lock of the failed transaction"


def test_upgrade_keeps_a_copy_and_every_record(tmp_path, monkeypatch):
    path = tmp_path / "aai.db"
    everything = list(db_mod.MIGRATIONS)
    monkeypatch.setattr(db_mod, "MIGRATIONS", everything[:18])  # V1.0.26
    old = Database(path)
    old.execute("INSERT INTO projects (name, description, scenario, technology, automation_mode, created_by, created_at)"
                " VALUES ('Bus Trip','', 'new_application','{}','semi_automatic','t','2026-01-01')")
    old.close()
    monkeypatch.setattr(db_mod, "MIGRATIONS", everything)
    new = Database(path)
    assert new.one("SELECT name FROM projects")["name"] == "Bus Trip"
    assert new.schema_status() == {"version": len(everything), "expected": len(everything), "newer_than_program": False}
    copy = sqlite3.connect(tmp_path / f"aai.db.before-v{len(everything)}")
    assert copy.execute("PRAGMA user_version").fetchone()[0] == 18
    assert copy.execute("SELECT name FROM projects").fetchone()[0] == "Bus Trip"
    copy.close()
    new.close()
    # A rolled-back program opens the upgraded data and works.
    monkeypatch.setattr(db_mod, "MIGRATIONS", everything[:18])
    back = Database(path)
    back.execute("UPDATE projects SET description='after rollback'")
    assert back.schema_status()["newer_than_program"] and back.integrity()["ok"]
    back.close()


def test_restore_is_all_or_nothing_and_keeps_wal_data(factory, tmp_path, monkeypatch):
    f = factory
    if f.db.dialect != "sqlite":
        pytest.skip("SQLite files")
    f.orchestrator.create_project(name="Before", created_by="t")
    made = backup_mod.create_backup(f)
    f.orchestrator.create_project(name="After", created_by="t")  # still in the -wal file
    home = f.settings.home
    data = home / "data" / "aai.db"
    real = Path.replace
    calls = []

    def fail_on_second(self, target):
        if str(self).endswith(".restoring"):
            calls.append(self)
            if len(calls) == 2:
                raise PermissionError("in use")
        return real(self, target)
    names = json.loads(zipfile.ZipFile(made).read("MANIFEST.json"))["files"]
    assert len(names) >= 2
    f.db.close()
    monkeypatch.setattr(Path, "replace", fail_on_second)
    with pytest.raises(PermissionError):
        backup_mod.restore_backup(made, home)
    monkeypatch.setattr(Path, "replace", real)

    def projects(p):
        c = sqlite3.connect(p)
        try:
            return {r[0] for r in c.execute("SELECT name FROM projects")}
        finally:
            c.close()
    assert projects(data) == {"Before", "After"}, "a failed restore changed the data"
    assert not list(home.rglob("*.restoring*"))
    backup_mod.restore_backup(made, home)
    assert projects(data) == {"Before"}
    assert projects(data.with_name("aai.db.before-restore")) == {"Before", "After"}
    f.db.reopen()


def test_restore_refuses_a_damaged_database(tmp_path):
    import hashlib
    bad = b"SQLite format 3\x00" + b"garbage" * 500
    z = tmp_path / "b.zip"
    with zipfile.ZipFile(z, "w") as out:
        out.writestr("data/aai.db", bad)
        out.writestr("MANIFEST.json", json.dumps({"files": {"data/aai.db": hashlib.sha256(bad).hexdigest()}}))
    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    (home / "data/aai.db").write_bytes(b"current")
    with pytest.raises(ValueError, match="damaged"):
        backup_mod.restore_backup(z, home)
    assert (home / "data/aai.db").read_bytes() == b"current"


def test_automatic_backup_is_daily_checked_and_bounded(factory):
    f = factory
    if f.db.dialect != "sqlite":
        pytest.skip("SQLite files")
    f.settings.data["backups"] = {"automatic": True, "every_hours": 24, "keep": 2}
    mine = backup_mod.create_backup(f)
    now = time.time()
    made = []
    for day in range(4):
        p = backup_mod.automatic_backup(f, now=now + day * 90000)
        os.utime(p, (now + day * 90000,) * 2)
        assert p and backup_mod.automatic_backup(f, now=now + day * 90000 + 60) is None
        made.append(p)
    assert made[-1].exists() and mine.exists()
    rows = backup_mod.list_backups(f.settings)
    assert len(rows) == 3 and sum(r["automatic"] for r in rows) == 2


def test_failed_patch_puts_every_file_back(factory, tmp_path, monkeypatch):
    from aai.patches.manager import PatchError, PatchManager, build_patch
    root = tmp_path / "install"
    (root / "aai").mkdir(parents=True)
    (root / "aai/a.py").write_text("A = 1\n")
    src = tmp_path / "src"
    (src / "aai").mkdir(parents=True)
    (src / "aai/a.py").write_text("A = 2\n")
    (src / "aai/b.py").write_text("B = 1\n")
    pm = PatchManager(factory.db, home=factory.settings.home, audit=factory.audit, root=root, current_version="1.0.0")
    zp, sha = build_patch(1, src, ["aai/a.py", "aai/b.py"], tmp_path / "out", title="t", requires={},
                          components=[{"type": "bugfix", "description": "x"}])
    rid = pm.upload(zp, sha, "t")["id"]
    real = Path.replace
    monkeypatch.setattr(Path, "replace", lambda self, target: (_ for _ in ()).throw(PermissionError("in use"))
                        if str(target).endswith("b.py") else real(self, target))
    with pytest.raises(PatchError, match="put back"):
        pm.apply(rid, "t", backup=lambda: "x")
    monkeypatch.setattr(Path, "replace", real)
    assert (root / "aai/a.py").read_text() == "A = 1\n" and not (root / "aai/b.py").exists()
    assert not list(root.rglob("*.aai-new"))
    assert pm.apply(rid, "t", backup=lambda: "x")["applied"] == 1


def test_audit_status_finds_new_and_old_tampering(factory):
    a = factory.audit
    for i in range(5):
        a.record(actor="t", action=f"a{i}")
    n = a.verify()["checked"]
    a.record(actor="t", action="more")
    assert a.status() == {"ok": True, "checked": n + 1}
    last = factory.db.one("SELECT MAX(id) AS n FROM audit")["n"]
    a.record(actor="t", action="again")
    factory.db.execute("UPDATE audit SET actor='x' WHERE id=?", (last + 1,))
    assert a.status()["broken_at"] == last + 1
    factory.db.execute("UPDATE audit SET actor='t' WHERE id=?", (last + 1,))
    assert a.status()["ok"]
    factory.db.execute("DELETE FROM audit WHERE id=?", (2,))
    assert not a.status()["ok"]


# --- hashes, index, reuse ------------------------------------------------------------------------------------------------
def test_file_hashes_never_trust_a_fresh_file(tmp_path):
    h, p = FileHashes(), tmp_path / "a.txt"
    p.write_text("one")
    first = h.get(p)
    p.write_text("two")  # same size, possibly the same clock tick
    assert h.get(p) != first
    old = time.time() - 60
    os.utime(p, (old, old))
    time.sleep(2.1)  # the change time (on Windows: the creation time) must settle too
    h.get(p)
    reads = h.reads
    h.get(p)
    assert h.reads == reads
    p.write_text("three")
    assert h.get(p) and h.reads == reads + 1


@pytest.mark.parametrize("argv,ok", [
    (["pytest", "-q"], True), (["python", "-m", "pytest"], True), (["mvn", "-o", "-q", "test"], True),
    (["mvn", "-o", "package"], False), (["mvn", "clean", "test"], False), (["python", "tool.py"], False),
    (["python", "-c", "print(1)"], False), (["npm", "run", "build"], False), (["npm", "test"], True),
    (["ruff", "check", "--fix"], False), (["dotnet", "test"], True), (["git", "status"], False)])
def test_only_checks_are_reused(argv, ok):
    assert reusable(argv) is ok


def test_passed_tests_are_reused_until_a_file_changes(factory, tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "test_a.py").write_text("import pathlib\ndef test_a():\n    assert True\n")
    events = []
    pid = factory.orchestrator.create_project(name="R", created_by="t")
    p = Policy(ws, {"run_command"}, {PY, "python"}, results=None)
    p.results = ResultCache(factory.db, p.workspace, pid, None, emit=lambda k, d: events.append(d))
    cmd = [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    first = run_argv(p, cmd)
    assert first.ok and not first.data.get("reused"), first.output
    again = run_argv(p, cmd)
    assert again.ok and again.data["reused"] and "no source file has changed" in again.output and len(events) == 1
    assert not run_argv(p, [*cmd, "-x"]).data.get("reused"), "other arguments are another command"
    (ws / "test_a.py").write_text("def test_a():\n    assert False\n")
    assert not run_argv(p, cmd).ok
    assert not run_argv(p, cmd).data.get("reused"), "a failure is never reused"


def test_generated_folders_do_not_change_the_source_hash(tmp_path):
    (tmp_path / "a.py").write_text("x")
    before = source_hash(tmp_path)
    (tmp_path / "target").mkdir()
    (tmp_path / "target/x.class").write_text("x")
    assert source_hash(tmp_path) == before and fingerprint(tmp_path)
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist/a.js").write_text("x")
    assert source_hash(tmp_path) != before


def test_agent_verification_reuses_its_own_passed_tests(factory, fake_server):
    f = factory
    pid = f.orchestrator.create_project(name="V", automation_mode="fully_automatic", created_by="t")
    cmd = [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    fake_server.replies = [act("write_file", path="test_x.py", content="def test_x():\n    assert 1 + 1 == 2\n"),
                           act("run_command", argv=cmd), act("finish", summary="done")]
    tid = f.orchestrator.create_task(project_id=pid, title="T", agent_id="backend_development", created_by="t",
                                     verify_commands=[cmd])
    f.orchestrator.run_once()
    t = f.orchestrator.task(tid)
    assert t["status"] == "succeeded" and t["result"]["verified"]
    kinds = [e["kind"] for e in f.orchestrator.events(tid)]
    assert kinds.count("result_reused") == 1
    assert "this command passed at" in t["result"]["verification"][0]["output"]


# --- memory, conversation, tiers ----------------------------------------------------------------------------------------
def test_error_signature_ignores_place_and_values():
    a = "[ERROR] /home/x/p/src/main/java/Trip.java:[12,8] cannot find symbol"
    b = "[INFO] noise\n[ERROR] C:\\Users\\Me\\ws\\src\\main\\java\\Trip.java:[97,1] cannot find symbol"
    assert signature(a) == signature(b)
    assert signature(a) != signature(a.replace("Trip", "Bus"))


def test_solution_memory_tells_what_failed_and_what_fixed(factory):
    pid = factory.orchestrator.create_project(name="M", created_by="t")
    mem = SolutionMemory(factory.db)
    err = "E   AssertionError: total is 3"
    t = Tracker(mem, pid, 1, {})
    assert t.result(False, err, "s1", 1) == ""
    t.changed("a.py", "-x\n+y\n")
    advice = t.result(False, err, "s2", 3)
    assert "did NOT fix" in advice and "a.py" in advice
    assert "step 1" in t.seen_failing("s1") and not t.seen_failing("s9")
    t.changed("b.py", "-p\n+q\n")
    assert t.result(True, "", "s3", 5) == ""
    other = Tracker(mem, pid, 2, {})
    advice = other.result(False, err.replace("3", "8"), "s1", 1)
    assert "fixed before in this project (task #1)" in advice and "+q" in advice


def test_conversation_cut_stays_for_several_steps():
    est, st = (lambda s: len(s) // 3), {}
    msgs = [ChatMessage("user", "task")]
    cuts = []
    for i in range(60):
        msgs += [ChatMessage("assistant", f"a{i}"), ChatMessage("user", f"r{i} " + "x" * 900)]
        sent, full = window(msgs, 3000, est, ChatMessage, st, shorten=False)
        assert sum(est(m.content) for m in sent) <= 3000 and sent[0] is msgs[0] and sent[-1] is msgs[-1]
        cuts.append(full)
    assert len(set(cuts)) < 25, "the beginning of the prompt changes on almost every step"
    st = {}
    sent, full = window(msgs, 3000, est, ChatMessage, st, shorten=True)
    assert any("[older content compressed]" in m.content for m in sent) and full > 1


def test_unchanged_file_is_not_sent_twice(factory, fake_server):
    f = factory
    pid = f.orchestrator.create_project(name="U", automation_mode="fully_automatic", created_by="t")
    ws = f.orchestrator.workspace(pid)
    (ws / "a.txt").write_text("MARKER " + "y" * 300)
    fake_server.replies = [act("read_file", path="a.txt")] * 3 + [act("finish", summary="ok")]
    tid = f.orchestrator.create_task(project_id=pid, title="Read", agent_id="backend_development", created_by="t")
    f.orchestrator.run_once()
    obs = [e["data"]["output"] for e in f.orchestrator.events(tid) if e["kind"] == "observation"]
    assert "MARKER" in obs[0] and "has not changed since you read it" in obs[1] and "MARKER" in obs[2]


def test_tiers_choose_by_size_and_fall_back():
    from aai.llm.gateway import Gateway
    from conftest import FakeModelServer, llm_config
    small, big = {"title": "Fix a label", "instructions": "in a.html"}, {"title": "x", "instructions": "y" * 7000}
    assert assess(small, "frontend_development")[0] == "light"
    assert assess(big, "frontend_development")[0] == "strong"
    assert assess({**small, "attempts": 2}, "frontend_development")[0] == "strong"
    cfg = llm_config(models=[{"id": m, "endpoint": "ep1", "model": m, "capabilities": ["chat"]} for m in ("m1", "s", "b")],
                     tiers={"light": ["s"], "strong": ["b"]}, routes={"default": ["m1"], "reviewer": ["m1"]})
    g = Gateway(cfg, transports={"ep1": FakeModelServer().transport()})
    assert g.tier_chain("coding", "light") == ["s", "m1"] and g.tier_chain("coding", "strong") == ["b", "m1"]
    assert g.tier_chain("coding", "standard") is None and g.tier_chain("reviewer", "light") is None


def test_setting_types_are_checked(factory):
    assert type_errors({"workers": {"count": "many"}}) == ["workers.count must be a number"]
    assert type_errors({"workers": {"count": -1}}) == ["workers.count must not be negative"]
    with pytest.raises(ValueError, match="true or false"):
        factory.settings.update({"backups": {"automatic": "yes"}})
    with pytest.raises(ValueError, match="unknown model"):
        factory.settings.update({"llm": {"tiers": {"light": ["nope"]}}})
    factory.settings.update({"workers": {"count": 3}})
    assert factory.settings.get("workers.count") == 3


def test_the_installer_does_not_put_an_older_version_over_a_newer_one(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")  # the same file is written several times within a second
    spec = importlib.util.spec_from_file_location("patch_tool", Path(__file__).parents[1] / "installer/upgrade/patch_tool.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    package = tmp_path / "aai"
    package.mkdir()
    for have, target, refused in [("1.10.0", "1.9.9", True), ("1.4.0", "1.3.1", True), ("1.3.1", "1.3.1", False),
                                  ("1.2.0", "1.3.1", False), ("unknown", "1.3.1", False)]:
        (package / "__init__.py").write_text(f'__version__ = "{have}"\n')
        tool.TARGET = target
        if refused:
            with pytest.raises(tool.Stop, match="Nothing was changed"):
                tool.refuse_older(tmp_path)
        else:
            tool.refuse_older(tmp_path)
