"""Share with Claude: what leaves the computer, what never does, and the way to GitHub, against a stand-in that keeps real git objects."""

import base64
import hashlib
import io
import json
import re
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from aai.integrations import share as share_mod
from aai.integrations.share import ShareError, repository_name
from aai.security.redaction import redact_text
from aai.storage.db import dumps, now_iso
from aai.web.server import create_app
from test_api import login

KEY = "github_pat_" + "A1b2C3d4" * 6
CONNECTION_SECRET = "Quay-7-lantern"


class FakeGitHub:
    """The calls of api.github.com that AAI uses, with git's own checksums, trees and rules."""

    def __init__(self):
        self.private, self.objects, self.main, self.calls, self.key = True, {}, None, [], KEY
        self.fail = None  # (method, part of the path, status, message)

    def put(self, kind, value):
        raw = value if kind == "blob" else json.dumps(value, sort_keys=True).encode()
        sha = hashlib.sha1(kind.encode() + b" %d\0" % len(raw) + raw).hexdigest()
        self.objects[sha] = (kind, value)
        return sha

    def flat(self, tree, at=""):
        out = {}
        for name, (kind, sha) in self.objects[tree][1].items():
            out.update(self.flat(sha, f"{at}{name}/") if kind == "tree" else {at + name: sha})
        return out

    def build(self, files):
        top = {}
        for path, sha in files.items():
            head, _, rest = path.partition("/")
            if rest:
                top.setdefault(head, {})[rest] = sha
            else:
                top[head] = sha
        return self.put("tree", {n: ("blob", v) if isinstance(v, str) else ("tree", self.build(v)) for n, v in top.items()})

    def files(self):
        return {p: self.objects[s][1] for p, s in self.flat(self.objects[self.main][1]["tree"]).items()} if self.main else {}

    def __call__(self, request):
        path, body = request.url.path.removeprefix("/repos/mig/history"), json.loads(request.content or b"{}")
        self.calls.append((request.method, path))
        assert request.url.host == "api.github.com" and request.url.scheme == "https"
        if request.headers["authorization"] != f"Bearer {self.key}":
            return httpx.Response(401, json={"message": "Bad credentials"})
        if self.fail and self.fail[0] == request.method and self.fail[1] in path:
            return httpx.Response(self.fail[2], json={"message": self.fail[3]})
        if not path.startswith("/") and path:
            return httpx.Response(404, json={"message": "Not Found"})
        if path == "":
            return httpx.Response(200, json={"private": self.private, "visibility": "private" if self.private else "public", "default_branch": "main"})
        if path == "/git/ref/heads/main":
            return httpx.Response(200, json={"object": {"sha": self.main}}) if self.main else httpx.Response(409, json={"message": "Git Repository is empty."})
        if request.method == "PUT" and path.startswith("/contents/"):
            tree = self.build({path.removeprefix("/contents/"): self.put("blob", base64.b64decode(body["content"]))})
            self.main = self.put("commit", {"tree": tree, "parents": []})
            return httpx.Response(201, json={"commit": {"sha": self.main}})
        if request.method == "GET" and path.startswith("/git/commits/"):
            return httpx.Response(200, json={"tree": {"sha": self.objects[path.split("/")[-1]][1]["tree"]}})
        if request.method == "GET" and path.startswith("/git/trees/"):
            sha = path.split("/")[-1]
            if request.url.params.get("recursive"):
                return httpx.Response(200, json={"truncated": False, "tree": [{"path": p, "type": "blob", "sha": s} for p, s in self.flat(sha).items()]})
            return httpx.Response(200, json={"tree": [{"path": n, "type": k, "sha": s} for n, (k, s) in self.objects[sha][1].items()]})
        if path == "/git/blobs":
            return httpx.Response(201, json={"sha": self.put("blob", base64.b64decode(body["content"]))})
        if path == "/git/trees":
            files = self.flat(body["base_tree"])
            for e in body["tree"]:
                if "content" in e:
                    assert e["content"]
                    files[e["path"]] = self.put("blob", e["content"].encode())
                elif e["sha"] is None:
                    del files[e["path"]]  # GitHub refuses the removal of a file that is not there
                else:
                    assert e["sha"] in self.objects
                    files[e["path"]] = e["sha"]
            return httpx.Response(201, json={"sha": self.build(files)})
        if path == "/git/commits":
            return httpx.Response(201, json={"sha": self.put("commit", {"tree": body["tree"], "parents": body["parents"]})})
        if request.method == "PATCH" and path == "/git/refs/heads/main":
            if self.objects[body["sha"]][1]["parents"] != [self.main]:
                return httpx.Response(422, json={"message": "Update is not a fast forward"})
            self.main = body["sha"]
            return httpx.Response(200, json={})
        raise AssertionError(f"unexpected call {request.method} {path}")


@pytest.fixture
def world(factory):
    f, hub = factory, FakeGitHub()
    f.secrets._keyring = None  # on Windows the credential store belongs to the account: keys of an earlier test would still be there
    f.share.transport = httpx.MockTransport(hub)
    a = f.orchestrator.create_project(name="City Buses", created_by="admin")
    b = f.orchestrator.create_project(name="Private Clinic ZX", created_by="admin")
    cid = f.connections.create(kind="web_app", name="old system", project_id=b, created_by="admin", config={"base_url": "http://10.9.8.7"}, secret=CONNECTION_SECRET)
    ws = f.orchestrator.workspace(a)
    for name, text in {
        "docs/aai/REQUIREMENTS.md": "# النقل العام\nDrivers and buses.\n", "docs/aai/mockups/trips.html": "<h1>Trips</h1>",
        "src/login.py": f'password = "hunter2-hunter2"\nLEGACY = call("{CONNECTION_SECRET}")\nHOME = r"{f.settings.home}"\n',
        ".env": "DB=1", "config/server.key": "zz", "data/people.csv": "name,phone\nAmina,050\n", "src/__init__.py": "", "node_modules/x/index.js": "1",
    }.items():
        (ws / name).parent.mkdir(parents=True, exist_ok=True)
        (ws / name).write_text(text, encoding="utf-8")
    (ws / "docs/aai/screenshots").mkdir()
    (ws / "docs/aai/screenshots/one.png").write_bytes(b"\x89PNG\r\n\x1a\n\0\0")
    for pid, title in ((a, "Design the screens"), (b, "Clinic ZX task")):
        t = f.orchestrator.create_task(project_id=pid, title=title, agent_id="backend_development", created_by="admin", instructions=f"use {CONNECTION_SECRET}")
        f.db.execute("UPDATE tasks SET status='failed', error='Duplicate data-testid', started_at=?, finished_at=? WHERE id=?",
                     ("2026-12-28T01:00:00+00:00", "2026-12-28T03:00:00+00:00", t))
        f.db.execute("INSERT INTO task_events (task_id, ts, kind, data) VALUES (?,?,?,?)", (t, now_iso(), "action", dumps({"password": "letmein99", "note": title})))
    assert cid
    yield f, hub, a, b, ws
    for pid in (a, b):
        f.share.wait(pid)


def start(f, pid, **kw):
    return f.share.start(pid, **{"repository": "mig/history", "key": KEY, "minutes": 10, "user": "admin", **kw})


def test_only_this_project_leaves_and_no_secret(world):
    f, _hub, a, _b, _ws = world
    copy = f.share.collect(a)
    everything = b"\n".join([*copy.files.values(), *(p.encode() for p in copy.files)]).decode("utf-8", "replace")
    for never in ("Clinic", "ZX", "10.9.8.7", CONNECTION_SECRET, "hunter2", "letmein99", "Amina", str(f.settings.home)):
        assert never not in everything, never
    assert {"application/docs/aai/mockups/trips.html", "application/src/login.py", "application/docs/aai/screenshots/one.png", "status.json", "README.md"} <= set(copy.files)
    assert not any("node_modules" in p for p in copy.files)
    assert "النقل العام" in copy.files["application/docs/aai/REQUIREMENTS.md"].decode()
    left = {x["file"]: x["why"] for x in json.loads(copy.files["status.json"])["left_out"]}
    assert set(left) == {".env", "config/server.key", "data/people.csv", "src/__init__.py"}
    problems = json.loads(copy.files["history/problems.json"])
    assert [p["message"] for p in problems] == ["Duplicate data-testid"]
    assert json.loads(copy.files["history/model_times.json"])[0]["minutes_total"] == 120


def test_a_link_out_of_the_project_is_not_followed(world, tmp_path):
    f, _hub, a, _b, ws = world
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside/plan.txt").write_text("OUTSIDE")
    try:
        (ws / "plan.txt").symlink_to(tmp_path / "outside/plan.txt")
        (ws / "more").symlink_to(tmp_path / "outside", target_is_directory=True)
    except OSError:
        pytest.skip("this account may not make links")
    assert not any(b"OUTSIDE" in d for d in f.share.collect(a).files.values())


def test_the_first_copy_then_only_changes_then_removals(world):
    f, hub, a, _b, ws = world
    start(f, a)
    s = f.share.send(a)
    assert s["last_error"] is None and s["last_changed"] > 10
    there, here = hub.files(), f.share.collect(a).files
    folder = f"projects/project-{a}/"
    assert {p.removeprefix(folder) for p in there if p != "README.md"} == set(here)
    assert there[folder + "application/docs/aai/screenshots/one.png"].startswith(b"\x89PNG")
    commit = hub.main
    assert f.share.send(a)["last_error"] is None and hub.main == commit  # nothing new: no commit
    (ws / "src/login.py").unlink()
    (ws / "src/trip.py").write_text("x = 1\n")
    assert f.share.send(a)["last_changed"] == 3  # one new, one gone, status.json
    assert folder + "application/src/login.py" not in hub.files() and folder + "application/src/trip.py" in hub.files()


def test_two_projects_and_many_files_share_one_repository(world, monkeypatch):
    f, hub, a, b, ws = world
    monkeypatch.setattr(share_mod, "CHUNK_FILES", 5)
    monkeypatch.setattr(share_mod, "IMAGES_PER_SEND", 2)
    for n in range(4):
        (ws / f"docs/aai/screenshots/s{n}.png").write_bytes(b"\x89PNG\0" + bytes([n]))
    start(f, a)
    start(f, b)
    assert f.share.send(a)["waiting"] == 3
    assert f.share.send(a)["waiting"] == 1
    assert f.share.send(a)["waiting"] == 0
    f.share.send(b)
    assert {p.split("/")[1] for p in hub.files() if "/" in p} == {f"project-{a}", f"project-{b}"}
    assert sum(p.endswith(".png") for p in hub.files()) == 5


def test_a_public_repository_gets_nothing(world):
    f, hub, a, _b, _ws = world
    hub.private = False
    with pytest.raises(ShareError, match="not a private repository"):
        start(f, a)
    assert not f.share.status(a)["enabled"] and f.secrets.get(f"share:{a}") is None
    hub.private = True
    start(f, a)
    hub.private = False  # made public later
    hub.calls.clear()
    assert "not a private repository" in f.share.send(a)["last_error"]
    assert hub.calls == [("GET", "")] and hub.main is None


@pytest.mark.parametrize("fail,words", [((401, "Bad credentials"), "does not accept the key"), ((403, "Resource not accessible by personal access token"), "Contents: Read and write"),
                                        ((403, "You have exceeded a secondary rate limit"), "slow down"), ((404, "Not Found"), "was not found")])
def test_problems_are_told_in_plain_words(world, fail, words):
    f, hub, a, _b, _ws = world
    start(f, a)
    f.share.send(a)
    (world[4] / "new.txt").write_text("new")
    hub.fail = ("POST", "/git/trees", *fail)
    s = f.share.send(a)
    assert words in s["last_error"] and KEY not in json.dumps(s) and s["enabled"]
    hub.fail = None
    assert f.share.send(a)["last_error"] is None


def test_no_internet(world):
    f, _hub, a, _b, _ws = world

    def down(_request):
        raise httpx.ConnectError("no route")
    f.share.transport = httpx.MockTransport(down)
    with pytest.raises(ShareError, match="cannot be reached"):
        start(f, a)


def test_the_timer_sends_when_it_is_time_and_never_after_the_stop(world):
    f, hub, a, _b, _ws = world
    f.share.tick()
    assert hub.calls == []  # off: not one call
    start(f, a)
    f.share.tick()
    f.share.wait(a)
    for _ in range(200):
        if f.share.status(a)["last_ok_at"]:
            break
        __import__("time").sleep(0.02)
    first = f.share.status(a)["last_ok_at"]
    assert first
    hub.calls.clear()
    f.share.tick()
    assert hub.calls == []  # ten minutes have not passed
    state = f.share._load(a)
    f.share._save(a, {**state, "last_try_at": "2026-01-01T00:00:00+00:00"})
    f.share.stop(a, "admin")
    f.share.tick()
    assert hub.calls == [] and f.secrets.get(f"share:{a}") is None
    with pytest.raises(ShareError):
        f.share.send(a)


def test_a_key_is_only_used_for_its_repository(world):
    f, _hub, a, _b, _ws = world
    start(f, a)
    assert start(f, a, key=None, minutes=30)["minutes"] == 30
    with pytest.raises(ShareError, match="Paste the key"):
        start(f, a, key=None, repository="somebody/else")
    for bad in ("", "x", "a/b/c", "https://evil.example/a/b", "a/..", "a/b?x=1"):
        with pytest.raises(ShareError):
            repository_name(bad)
    assert repository_name("https://github.com/mig/history.git") == repository_name(" mig/history ") == "mig/history"


def test_long_tasks_keep_their_beginning_and_end(world, monkeypatch):
    f, _hub, a, _b, _ws = world
    monkeypatch.setattr(share_mod, "MAX_EVENTS", 8)
    t = f.db.one("SELECT id FROM tasks WHERE project_id=?", (a,))["id"]
    f.db.executemany("INSERT INTO task_events (task_id, ts, kind, data) VALUES (?,?,?,?)", [(t, now_iso(), "step", dumps({"n": n, "text": "y" * 9000})) for n in range(30)])
    d = json.loads(f.share.collect(a).files[f"history/tasks/{t:05d}.json"])
    assert [e["data"].get("n") for e in d["events"]][-6:] == [*range(24, 30)] and len(d["events"]) == 8 and d["events_left_out_in_the_middle"] >= 22
    assert "more characters" in d["events"][-1]["data"]["text"]


def test_a_short_password_does_not_take_words_apart(factory):
    c = share_mod.ProjectCopy(factory.db, {"id": 1}, factory.settings.home, secrets=["test"], home=factory.settings.home)
    assert c.clean("testing the latest test") == "testing the latest ***REDACTED***"


@pytest.mark.parametrize("secret", ["ghs_" + "a1" * 12, "sk-proj-" + "Ab3" * 10, "eyJhbGciOiJI.eyJzdWIiOiIx.c2lnbmF0dXJl", KEY])
def test_more_kinds_of_keys_are_recognised(secret):
    assert secret not in redact_text(f"the key is {secret} here")


def test_the_page_of_the_api(world):
    f, _hub, a, b, _ws = world
    f.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"], projects=["*"])
    f.users.create("dev", "Dev3loper!Pass", roles=["developer"], projects=[a])
    f.users.create("lead", "L3ader!Passw0rd", roles=["technical_lead"], projects=[a])
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "admin", "Adm1n!Passw0rd")
        assert c.post(f"/api/projects/{a}/share", json={"repository": "mig/history", "key": "nonsense"}).status_code == 400
        r = c.post(f"/api/projects/{a}/share", json={"repository": "mig/history", "key": KEY})
        assert r.status_code == 200 and r.json()["enabled"] and KEY not in r.text
        f.share.wait(a)
        assert c.get(f"/api/projects/{a}/share/preview").json()["tasks"] == 1
        z = c.get(f"/api/projects/{a}/share/file")
        names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
        assert f"project-{a}/history/problems.json" in names and "for-claude.zip" in z.headers["content-disposition"]
        assert c.get("/api/projects/999/share").status_code == 404
        assert c.post(f"/api/projects/{a}/share/stop").json()["enabled"] is False
        assert c.post(f"/api/projects/{a}/share/send").status_code == 400
        c.cookies.clear()
        login(c, "dev", "Dev3loper!Pass")
        assert c.get(f"/api/projects/{a}/share/file").status_code == 403
        c.cookies.clear()
        login(c, "lead", "L3ader!Passw0rd")
        assert c.get(f"/api/projects/{a}/share").status_code == 200 and c.get(f"/api/projects/{b}/share").status_code == 403
    assert {"share.start", "share.stop", "share.file", "share.send"} <= {r["action"] for r in f.audit.list(limit=100)}
    assert not re.search(KEY, json.dumps(f.audit.list(limit=100)))


def test_large_documents_are_shared_and_the_folder_of_a_person_is_not_named(factory, tmp_path):
    copy = share_mod.ProjectCopy(factory.db, {"id": 1, "name": "X"}, tmp_path, secrets=[], home=tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/stories.json").write_text('"a story",\n' * 400_000, encoding="utf-8")
    assert copy._file("docs/stories.json", tmp_path / "docs/stories.json", tmp_path.resolve())[0] == ""
    for text in (r"C:\Users\mary.k\AppData\x.cs", r"C:\\Users\\mary.k\\AppData\\x.cs", "D:/Users/mary.k/x.cs"):
        assert "mary" not in copy.clean(text) and "<HOME>" in copy.clean(text), text
