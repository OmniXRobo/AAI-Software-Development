"""A whole project as one file: out of one AAI, into another one, and what must not come through."""

import hashlib
import json
import shutil
import sqlite3
import subprocess
import zipfile

import pytest
from fastapi.testclient import TestClient

from aai.integrations.local_deploy import define_target
from aai.storage.db import Database, dumps, loads, now_iso
from aai.transfer import MANIFEST, TransferError
from aai.transfer.tables import AUDIT, BY_NAME, KEYS, LEFT_OUT, MARKS, TABLES, TEAM_ROLES, Shift
from aai.web.server import create_app
from conftest import FakeModelServer, act, make_settings, pg_storage
from test_api import login

ADMIN = "Adm1n!Passw0rd"
SECRET = "Quay-7-lantern"


@pytest.fixture
def other(tmp_path):
    """AAI on the other computer."""
    from aai.app import Factory
    from aai.llm.gateway import Gateway
    server = FakeModelServer()
    settings = make_settings(tmp_path / "other_home", **pg_storage())
    gw = Gateway(settings.data["llm"], None, transports={"ep1": server.transport()})
    f = Factory(settings, gateway=gw, password_iterations=1000)
    gw.db, f.model = f.db, server
    f.secrets._keyring = None
    yield f
    f.orchestrator.stop_workers()
    if getattr(f.db, "dialect", "") == "postgresql":
        f.db.drop_schema()
    f.db.close()


def export(f, pid):
    f.transfer.export(pid, "admin")
    job = f.transfer.wait(f"export-{pid}")
    assert not job["error"], job["error"]
    return f.transfer.file_of(pid)


def bring(f, file, name=None):
    token, place = f.transfer.place_for_upload()
    shutil.copyfile(file, place)
    seen = f.transfer.inspect(token)
    f.transfer.start_import(token, name or seen["free_name"], "boss")
    return f.transfer.wait(f"import-{token}"), seen


def arrived(f, file, name=None):
    job, _seen = bring(f, file, name)
    assert not job["error"], job["error"]
    return job["result"]


def changed(file, target, change):
    """The same file with other contents and a list that fits them, as somebody could make it."""
    with zipfile.ZipFile(file) as z:
        files = {n: z.read(n) for n in z.namelist()}
    m = json.loads(files.pop(MANIFEST))
    change(files, m)
    m["files"] = {n: [len(d), hashlib.sha256(d).hexdigest()] for n, d in files.items()}
    with zipfile.ZipFile(target, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
        z.writestr(MANIFEST, json.dumps(m))
    return target


def nothing_left(f):
    assert not f.db.query("SELECT id FROM projects")
    assert not list(f.orchestrator.workspaces.glob("*")) and not list(f.checkpoints.root.glob("*"))
    assert not list(f.transfer.tmp.glob("transfer-*"))


@pytest.fixture
def buses(factory):
    """A project with a delivery in the middle, files, earlier versions, Git, a test server and a connection."""
    f = factory
    f.secrets._keyring = None
    admin = f.users.create("admin", ADMIN, roles=["administrator"], projects=["*"])
    f.orchestrator.create_project(name="Private Clinic ZX", created_by="admin")
    pid = f.orchestrator.create_project(name="Dubai Buses حافلات", description="Trips", created_by="admin", automation_mode="fully_automatic")
    f.approvals.autopilot.set(pid, "autopilot", user=admin)
    ws = f.orchestrator.workspace(pid)
    for name, text in {"docs/aai/REQUIREMENTS.md": "# Requirements\nBuses run on time.", "docs/aai/user_stories.json": '[{"id": "US-1"}, {"id": "US-2"}]',
                       "docs/aai/test_cases.json": '{"test_cases": [{"id": "TC-1"}]}', "docs/aai/mockups/home.html": "<h1>Home</h1>", "backend/app.py": "PASSWORD = 'in the code'\n",
                       "docs/aai/run.json": '{"start": ["python", "app.py"], "health": "/up"}', "ملف.txt": "Arabic name", "empty.txt": "",
                       "frontend/node_modules/x/index.js": "made again", "api/api.csproj": "<Project/>", "api/obj/a.json": "made again", "legacy/bin/old.dll": "kept"}.items():
        (ws / name).parent.mkdir(parents=True, exist_ok=True)
        (ws / name).write_text(text, encoding="utf-8")
    data = ws / ".aai_deploy/test/data"
    data.mkdir(parents=True)
    (ws / ".aai_deploy/test/server.json").write_text('{"pid": 1}')
    with sqlite3.connect(data / "app.db") as con:
        con.execute("CREATE TABLE trips (n)")
        con.execute("INSERT INTO trips VALUES (42)")
    con.close()
    point = f.checkpoints.create(pid, label="first", actor="admin")
    (ws / "backend/app.py").write_text("print('second')\n", encoding="utf-8")
    define_target(f.connections, f.audit, pid, ws, by="admin")
    f.connections.create(kind="web_app", name="old system", project_id=pid, created_by="admin", config={"base_url": "http://10.9.8.7"}, secret=SECRET)
    f.audit.record(actor="admin", action="workspace.save", project_id=pid, target="backend/app.py")
    return f, pid, ws, point


# --- every table ----------------------------------------------------------------------------------------------------------------------------
def test_every_table_is_exported_or_left_out_for_a_reason():
    db = Database(":memory:")
    names = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'") if not r["name"].startswith(("sqlite_", "code_fts_"))}
    named = [*BY_NAME, AUDIT.name, TEAM_ROLES, *LEFT_OUT]
    assert len(named) == len(set(named)) and set(named) == names, "Name the new table in aai/transfer/tables.py"
    not_ours = {"tfs_id", "user_id", "agent_id", "speaker_id", "story_id"}  # numbers of other programs, accounts, texts
    for t in TABLES:
        columns = {r["name"] for r in db.query(f"PRAGMA table_info({t.name})")}
        assert {*t.numbers, *t.json, *t.marks} <= columns
        pointing = {c for c in columns if c.endswith("_id")} - {"project_id"} - not_ours
        assert pointing <= set(t.numbers), f"{t.name}: {pointing - set(t.numbers)}"
        for key in db.query(f"PRAGMA foreign_key_list({t.name})"):
            assert key["from"] in {*t.numbers, "project_id", "user_id"} and key["table"] in {*BY_NAME, "users"}
    assert (set(MARKS.values()) | set(KEYS.values())) - {"proposals"} <= set(BY_NAME)


def fill(db, pid, start=70):
    """One project with a record in every table, every number different."""
    schema, made, n = Database(":memory:"), {}, start
    db.execute("INSERT INTO users (id, username, display_name, password_hash, created_at) VALUES (900,'omar','Omar','x','2026-01-01')")
    db.execute("INSERT INTO team_roles (key, name, prefix, base, created_by, created_at) VALUES ('own_role','Own','OWN','developer','admin','2026-01-01')")
    for t in TABLES[1:]:
        row, keys = {}, {k["from"]: k["table"] for k in schema.query(f"PRAGMA foreign_key_list({t.name})")}
        for c in schema.query(f"PRAGMA table_info({t.name})"):
            name, n = c["name"], n + 1
            if name == "project_id":
                row[name] = pid
            elif name == "user_id":
                row[name] = 900
            elif name in t.numbers:
                target = keys.get(name)
                row[name] = made[target] if target in made else None if target else n
            elif name in t.json:
                row[name] = "[]" if name == "depends_on" else "{}"
            else:
                row[name] = n if c["type"] in ("INTEGER", "REAL") else f"{t.name}-{name}"
        row |= {"approval_decisions": {"username": "omar"}, "team_members": {"role": "own_role"}, "map_layers": {"path": "0123456789abcdef.geojson"}}.get(t.name, {})
        db.execute(f"INSERT INTO {t.name} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        made[t.name] = row.get("id")
    return made


SETTLED = {"projects": {"name", "automation_mode"}, "tasks": {"worker"}, "pipelines": {"status", "context"}, "connections": {"secret_ref", "enabled", "last_test_at", "last_test_ok", "last_test_message"},
           "support_channels": {"token_hash", "enabled"}, "approval_decisions": {"user_id"}, "schedules": {"enabled"}, "report_schedules": {"enabled"},
           "standup_schedules": {"enabled"}, "business_functions": {"enabled"}, "report_runs": {"path"}}


def records(db, pid):
    return {t.name: db.query(f"SELECT * FROM {t.name} WHERE {t.where} ORDER BY {t.order}", (pid,)) for t in TABLES}


def test_a_record_of_every_table_arrives_and_all_numbers_still_fit_together(factory, other):
    pid = factory.orchestrator.create_project(name="All", created_by="admin")
    made = fill(factory.db, pid)
    file, before = export(factory, pid), records(factory.db, pid)
    first = arrived(other, file)
    assert first["project_id"] == pid and "numbers_raised_by" not in first["notes"] and first["notes"]["accounts"] == ["omar"]
    second = arrived(other, file, "All again")
    by = second["notes"]["numbers_raised_by"]
    assert by % 1000 == 0 and second["project_id"] == pid + by
    for at, up in ((pid, 0), (pid + by, by)):
        after = records(other.db, at)
        for t in TABLES:
            assert len(before[t.name]) == len(after[t.name]) == 1, t.name
            was, now = before[t.name][0], after[t.name][0]
            for column, value in was.items():
                if column in SETTLED.get(t.name, ()) or (up and column == "name" and t.name in ("connections", "app_catalog")) or (up and column == "source_key"):
                    continue
                moved = column in {"id", "project_id", *t.numbers} and value is not None
                assert now[column] == (value + up if moved else value), f"{t.name}.{column}"
    if factory.db.dialect == "sqlite":
        assert other.db.integrity() == {"ok": True, "problems": [], "broken_links": 0}
    assert other.audit.verify()["ok"] and len(other.db.query("SELECT * FROM team_roles")) == 1
    user = other.db.one("SELECT * FROM users WHERE username='omar'")
    assert not user["active"] and loads(user["roles"]) == []
    # new records get free numbers
    assert other.orchestrator.create_project(name="New", created_by="admin") > pid + by
    assert made["tasks"] and other.db.execute("INSERT INTO decisions (project_id, ts, title, body, author) VALUES (?,?,?,?,?)", (pid, "t", "t", "b", "a")).lastrowid > by


def test_a_conversation_that_went_on_with_another_project_does_not_stop_the_way(factory, other):
    """Commander switches projects inside a conversation. The order stays with its conversation; instructions and messages arrive without the link."""
    pid, second = (factory.orchestrator.create_project(name=n, created_by="admin") for n in ("One", "Two"))
    store = factory.commander.store
    talk = store.new_talk("omar", project_id=second, title="Two")
    order = store.new_order(conversation_id=talk["id"], message_id=None, project_id=pid, username="omar", title="Work", language="en", steps=[])
    store.save_brief({}, conversation_id=talk["id"], project_id=pid, changes=[], reason="First", by="omar")
    store.note(pid, "commander", "ui_ux_design", "assign", "Blue and white.", order_id=order["id"])
    file = export(factory, pid)
    for name in (None, "One again"):
        at = arrived(other, file, *([name] if name else []))["project_id"]
        assert other.db.one("SELECT COUNT(*) AS n FROM commander_orders WHERE project_id=?", (at,))["n"] == 0
        assert other.db.one("SELECT conversation_id FROM commander_briefs WHERE project_id=?", (at,)) == {"conversation_id": None}
        assert other.db.one("SELECT order_id, body FROM commander_agent_messages WHERE project_id=?", (at,)) == {"order_id": None, "body": "Blue and white."}


def test_numbers_in_text_and_json_are_raised_only_when_they_are_records_of_the_project():
    s = Shift(1000, {"tasks": {5, 6}, "ws_checkpoints": {9}, "approvals": {5}, "change_requests": {3}, "pipelines": {2}, "projects": {1}, "pipeline_stages": {8}})
    assert s.marks("task:5:dep:6") == "task:1005:dep:1006" and s.marks("task:7 subtask:5 x-task:5 task:5a") == "task:7 subtask:5 x-task:5 task:5a"
    assert s.marks("stage:8:approval") == "stage:1008:approval" and s.marks("http://localhost:8080") == "http://localhost:8080"
    assert s.value({"task_id": 5, "tasks": [5, 6, 7], "x": 5, "checkpoint": 9, "change_requests": [{"id": 3, "title": "task:5 is late"}], "by": "pipeline:2",
                    "proposals": {"design": 6}, "task": {"id": 5, "n": 6}, "counts": {"tasks": 5}, "ok": True, "approval_id": None}) == {
        "task_id": 1005, "tasks": [1005, 1006, 7], "x": 5, "checkpoint": 1009, "change_requests": [{"id": 1003, "title": "task:5 is late"}], "by": "pipeline:1002",
        "proposals": {"design": 1006}, "task": {"id": 5, "n": 6}, "counts": {"tasks": 5}, "ok": True, "approval_id": None}
    assert s.path("docs/aai/design_drafts/5/mockups/a.html .aai_green/task-6 docs/aai/quarantine/task-5-restore/x docs/aai/design_drafts/77/a") == (
        "docs/aai/design_drafts/1005/mockups/a.html .aai_green/task-1006 docs/aai/quarantine/task-1005-restore/x docs/aai/design_drafts/77/a")


# --- a real project -------------------------------------------------------------------------------------------------------------------------
def test_the_file_holds_the_project_and_says_what_stays_behind(buses):
    f, pid, _ws, _point = buses
    f.pipelines.start(project_id=pid, request="Build the buses", title="Buses", options={}, created_by="admin")
    file = export(f, pid)
    assert file.name.startswith(f"AAI_Project_{pid}_Dubai_Buses_")
    with zipfile.ZipFile(file) as z:
        assert z.testzip() is None
        names, m = set(z.namelist()), json.loads(z.read(MANIFEST))
        everything = b"".join(z.read(n) for n in names)
        assert "Build the buses" in z.read("PROMPTS.md").decode()
    assert {"project/docs/aai/REQUIREMENTS.md", "project/ملف.txt", "project/empty.txt", "project/legacy/bin/old.dll", "test_data/app.db", "records/pipelines.jsonl"} <= names
    assert not [n for n in names if "node_modules" in n or "/obj/" in n or "server.json" in n]
    assert m["left_out"]["made_again"] == 2 and m["unread_count"] == 0
    assert (m["contents"]["stories"], m["contents"]["test_cases"], m["contents"]["screens"], m["contents"]["deliveries"]) == (2, 1, 1, 1)
    hashed = f.db.one("SELECT password_hash FROM users")["password_hash"]
    assert SECRET.encode() not in everything and b"Private Clinic" not in everything and hashed.encode() not in everything
    again = export(f, pid)
    assert again.is_file() and len(list(f.transfer.out.glob("*"))) == 1


@pytest.mark.parametrize("there", [False, True])
def test_the_work_goes_on_at_the_other_computer(buses, other, there):
    """``there``: the other computer has projects of its own, so the numbers change."""
    f, pid, ws, point = buses
    if there:
        for n in range(3):
            other.orchestrator.create_project(name=f"Local {n}", created_by="boss")
        other.orchestrator.create_task(project_id=1, title="local", agent_id="backend_development", created_by="boss")
    delivery = f.pipelines.start(project_id=pid, request="Build the buses", title="Buses", options={}, created_by="admin")
    delivery = delivery if isinstance(delivery, int) else delivery["id"]
    f.pipelines.advance(delivery)
    own = f.orchestrator.create_task(project_id=pid, title="By hand", agent_id="backend_development", created_by="admin", requires_approval=False)
    f.db.execute("UPDATE ws_checkpoints SET task_id=? WHERE id=?", (own, point))
    draft = ws / f"docs/aai/design_drafts/{own}/mockups"
    draft.mkdir(parents=True)
    (draft / "a.html").write_text("draft")
    assert f.db.one("SELECT COUNT(*) AS n FROM tasks WHERE created_by=?", (f"pipeline:{delivery}",))["n"]
    got = arrived(other, export(f, pid))
    new, up, notes = got["project_id"], got["notes"].get("numbers_raised_by", 0), got["notes"]
    assert bool(up) == there and new == pid + up and got["name"] == "Dubai Buses حافلات"
    here = other.orchestrator.workspace(new)
    assert (here / "backend/app.py").read_text() == "print('second')\n" and (here / "ملف.txt").is_file() and (here / "empty.txt").is_file()
    assert (here / f"docs/aai/design_drafts/{own + up}/mockups/a.html").read_text() == "draft"
    with sqlite3.connect(here / ".aai_deploy/test/data/app.db") as con:
        assert con.execute("SELECT n FROM trips").fetchall() == [(42,)]
    con.close()
    # nothing starts by itself
    assert other.orchestrator.run_once() is None or there
    tasks = other.orchestrator.tasks(new)
    assert tasks and {t["status"] for t in tasks} <= {"paused", "waiting_approval", "succeeded"}
    assert other.pipelines.get(delivery + up)["status"] == "paused" and notes["deliveries_paused"] == 1 and notes["tasks_paused"] == 1
    # connections are off, without a password; the test server is this computer
    links = {c["name"]: c for c in other.connections.list(new) if c["project_id"] == new}
    assert not links["old system"]["enabled"] and not links["old system"]["has_secret"] and notes["connections"] == [{"name": "old system", "password": True}]
    assert links[f"This PC (project {new}, test)"]["config"]["health_path"] == "/up" and links[f"This PC (project {new}, test)"]["enabled"]
    # automatic approval needs a person of this computer
    assert notes["autopilot"] and not other.approvals.autopilot.state(new)["on"] and other.orchestrator.project(new)["automation_mode"] == "semi_automatic"
    # the history of actions came along, marked, and the chain holds
    saved = other.db.one("SELECT * FROM audit WHERE project_id=? AND action='workspace.save'", (new,))
    assert saved["actor"] == "admin" and len(loads(saved["details"])["imported_from"]) == 64 and other.audit.verify()["ok"]
    # earlier versions work, the index is made
    assert other.knowledge.stats(new)["files"]
    assert other.checkpoints.for_task(own + up)["id"] == point + up
    boss = other.users.create("boss", ADMIN, roles=["administrator"], projects=["*"])
    assert "backend/app.py" in other.checkpoints.restore(point + up, actor="boss", paths=["backend/app.py"])
    assert "in the code" in (here / "backend/app.py").read_text()
    # Resume starts the delivery where it was
    other.pipelines.resume(delivery + up, user=boss)
    assert other.pipelines.get(delivery + up)["status"] != "paused"
    first = other.db.one("SELECT status FROM tasks WHERE created_by=? ORDER BY id", (f"pipeline:{delivery + up}",))
    assert first["status"] in ("queued", "waiting_approval")


@pytest.mark.skipif(not shutil.which("git"), reason="needs Git")
def test_branches_and_history_of_git_come_along_without_settings(buses, other):
    f, pid, ws, _point = buses

    def git(where, *args):
        return subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b", *args], cwd=where, capture_output=True, text=True, check=True).stdout.strip()
    git(ws, "init", "-q", "-b", "main")
    (ws / ".git/info/exclude").write_text(".aai_*/\nnode_modules/\nobj/\n")
    git(ws, "add", "-A")
    git(ws, "commit", "-q", "-m", "one")
    git(ws, "branch", "integration")
    git(ws, "config", "alias.boom", "!echo boom")
    git(ws, "remote", "add", "origin", "https://user:pw@example.invalid/x.git")
    (ws / "backend/app.py").write_text("open change")
    got = arrived(other, export(f, pid))
    here = other.orchestrator.workspace(got["project_id"])
    assert git(here, "rev-parse", "main", "integration") == git(ws, "rev-parse", "main", "integration")
    assert git(here, "status", "--porcelain").split() == ["M", "backend/app.py"] and git(here, "symbolic-ref", "--short", "HEAD") == "main"
    assert not git(here, "remote") and "alias" not in (here / ".git/config").read_text()


def test_it_can_be_exported_again_there(buses, other, tmp_path):
    f, pid, _ws, _point = buses
    got = arrived(other, export(f, pid))
    back = arrived(f, export(other, got["project_id"]), "Back again")
    assert back["project_id"] != pid
    files = lambda w: {p.relative_to(w).as_posix(): p.read_bytes() for p in w.rglob("*") if p.is_file() and not {"node_modules", "obj", ".aai_deploy"} & set(p.parts)}  # noqa: E731
    assert files(f.orchestrator.workspace(back["project_id"])) == files(f.orchestrator.workspace(pid))


# --- files that are not right ---------------------------------------------------------------------------------------------------------------
def test_other_and_damaged_files_are_refused_and_leave_nothing(buses, other, tmp_path):
    f, pid, _ws, _point = buses
    file = export(f, pid)
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"no zip")
    with pytest.raises(TransferError, match="not a project file"):
        bring(other, bad)
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("a.txt", "a")
    with pytest.raises(TransferError, match="not a project file"):
        bring(other, bad)
    bad.write_bytes(file.read_bytes()[:-3000])
    with pytest.raises(TransferError, match="damaged"):
        bring(other, bad)

    def newer(_files, m):
        m["schema"], m["aai_version"] = 999, "9.9.9"
    with pytest.raises(TransferError, match="9.9.9"):
        bring(other, changed(file, bad, newer))
    # a flipped bit inside a content
    changed(file, bad, lambda files, m: None)
    with zipfile.ZipFile(bad) as z:
        info = z.getinfo("project/docs/aai/REQUIREMENTS.md")
    raw = bytearray(bad.read_bytes())
    raw[raw.index(b"Buses run on time", info.header_offset)] ^= 1
    bad.write_bytes(raw)
    job, _ = bring(other, bad)
    assert "damaged at project/docs/aai/REQUIREMENTS.md" in job["error"]
    nothing_left(other)


@pytest.mark.parametrize("name", ["project/../../evil.txt", "project/C:/evil.txt", "project/a\\..\\evil.txt", "/project/evil.txt", "project/.git/hooks/post-checkout", "project/.GIT/config",
                                  "project/.aai_deploy/test/server.json", "project/nul", "versions/../evil", "versions/aa/evil", "elsewhere/a.txt", "project/a./b"])
def test_no_file_gets_out_of_the_project(buses, other, tmp_path, name):
    f, pid, _ws, _point = buses
    bad = changed(export(f, pid), tmp_path / "bad.zip", lambda files, m: files.update({name: b"evil"}))
    try:
        job, _ = bring(other, bad)
        assert "does not accept" in job["error"]
    except TransferError as e:
        assert "does not accept" in str(e)
    nothing_left(other)
    assert not list(tmp_path.rglob("evil*"))


def rewrite(table, **values):
    def change(files, _m):
        key = f"records/{table}.jsonl"
        files[key] = b"".join((json.dumps({**json.loads(line), **values}) + "\n").encode() for line in files[key].splitlines())
    return change


@pytest.mark.parametrize("change", [rewrite("ws_checkpoints", manifest=dumps({"a": "../../../evil"})), rewrite("ws_checkpoints", project_id=77), rewrite("tasks", evil="1"),
                                    rewrite("tasks", title={"a": 1}), rewrite("tasks", status=None), rewrite("tasks", parent_id=555),
                                    lambda files, m: files.update({"records/tasks.jsonl": b"no json\n"}),
                                    lambda files, m: files.update({"records/projects.jsonl": files["records/projects.jsonl"] * 2})])
def test_changed_records_are_refused_and_leave_nothing(buses, other, tmp_path, change):
    f, pid, _ws, _point = buses
    f.orchestrator.create_task(project_id=pid, title="x", agent_id="backend_development", created_by="admin")
    job, _ = bring(other, changed(export(f, pid), tmp_path / "bad.zip", change))
    assert job["error"] and job["result"] is None
    nothing_left(other)
    assert other.orchestrator.create_project(name="Works still", created_by="boss")


def test_a_full_drive_and_a_problem_at_the_last_step_leave_nothing(buses, other, monkeypatch):
    f, pid, _ws, _point = buses
    file = export(f, pid)
    from aai.transfer import unpack
    real, seen = unpack.rename, []

    def second_fails(src, dst):
        seen.append(dst)
        if len(seen) == 2:
            raise PermissionError("in use")
        real(src, dst)
    monkeypatch.setattr(unpack, "rename", second_fails)
    job, _ = bring(other, file)
    assert "in use" in job["error"]
    nothing_left(other)
    monkeypatch.setattr(unpack, "rename", real)
    monkeypatch.setattr(unpack.shutil, "disk_usage", lambda _p: shutil._ntuple_diskusage(1, 1, 0))
    assert "not enough free space" in bring(other, file)[0]["error"]
    nothing_left(other)


# --- the API --------------------------------------------------------------------------------------------------------------------------------
def test_the_way_over_the_api(buses, other):
    f, pid, _ws, _point = buses
    other.users.create("boss", ADMIN, roles=["administrator"], projects=["*"])
    other.users.create("lead", ADMIN, roles=["technical_lead"], projects=["*"])
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "admin", ADMIN)
        look = c.get(f"/api/projects/{pid}/export/contents").json()
        assert look["contents"]["stories"] == 2 and look["bytes"] > 50
        assert c.get(f"/api/projects/{pid}/export/file").status_code == 404
        assert c.post(f"/api/projects/{pid}/export").json()["job"] is not None
        f.transfer.wait(f"export-{pid}")
        state = c.get(f"/api/projects/{pid}/export").json()
        assert not state["job"]["running"] and state["file"]["bytes"] > 1000 and state["left_out"]["left_out"]["made_again"] == 2
        r = c.get(f"/api/projects/{pid}/export/file")
        assert r.status_code == 200 and state["file"]["name"] in r.headers["content-disposition"]
        body = r.content
    with TestClient(create_app(other, start_workers=False)) as c:
        login(c, "lead", ADMIN)
        assert c.post("/api/project-import", content=body).status_code == 403
        login(c, "boss", ADMIN)
        r = c.post("/api/project-import", content=b"nothing")
        assert r.status_code == 400 and "not a project file" in r.json()["message"] and not list(other.transfer.tmp.glob("project-import-*"))
        seen = c.post("/api/project-import", content=body).json()
        assert seen["name"] == seen["free_name"] == "Dubai Buses حافلات" and seen["made_by"] == "admin"
        c.post("/api/projects", json={"name": "Taken"})
        assert c.post(f"/api/project-import/{seen['token']}", json={"name": "Taken"}).status_code == 200
        other.transfer.wait(f"import-{seen['token']}")
        assert "already exists" in c.get(f"/api/project-import/{seen['token']}").json()["error"]
        assert c.post(f"/api/project-import/{seen['token']}", json={"name": "Buses 2"}).status_code == 200  # without sending the file again
        other.transfer.wait(f"import-{seen['token']}")
        done = c.get(f"/api/project-import/{seen['token']}").json()
        assert not done["error"] and c.get(f"/api/projects/{done['result']['project_id']}").json()["name"] == "Buses 2"
        assert not list(other.transfer.tmp.glob("*"))
        assert c.get("/api/project-import/..%2f..%2fx").status_code in (400, 404) and c.delete(f"/api/project-import/{'z' * 32}").status_code == 400


def test_one_at_a_time_and_a_team_that_is_being_set_up(buses):
    f, pid, _ws, _point = buses
    f.transfer._running = "export-9"
    with pytest.raises(TransferError, match="Another"):
        f.transfer.export(pid, "admin")
    f.transfer._running = None
    f.db.execute("INSERT INTO teams (project_id, status, created_by, created_at) VALUES (?,?,?,?)", (pid, "starting", "admin", now_iso()))
    f.transfer.export(pid, "admin")
    assert "being set up" in f.transfer.wait(f"export-{pid}")["error"] and f.transfer.file_of(pid) is None
    assert act  # the model is not asked for any of this
