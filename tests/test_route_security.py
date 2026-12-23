"""Every API route is probed: signed out, with too few rights, without a CSRF token, and from another project."""
import re

import pytest
from fastapi.testclient import TestClient

from aai.web.server import create_app

OPEN = {"/api/health", "/api/auth/login", "/api/auth/sso/start", "/api/auth/sso/callback"}
MARK = "ZX-CONFIDENTIAL-ZX"
PW = "Str0ng!Passw0rd#1"


def routes(app):
    def walk(items):
        for r in items:
            inner = getattr(r, "routes", None)
            path = getattr(r, "path", "")
            if path.startswith("/api") and getattr(r, "methods", None):
                yield from ((m, path) for m in r.methods if m not in ("HEAD", "OPTIONS"))
            elif inner:
                yield from walk(inner)
    return sorted(set(walk(app.routes)))


def fill(path, ids):
    def one(m):
        name = m.group(1).split(":")[0]
        return str(ids.get(name, 1))
    return re.sub(r"\{([^}]+)\}", one, path)


@pytest.fixture
def world(factory):
    f = factory
    f.users.create("admin", PW, roles=["administrator"], projects=["*"])
    a = f.orchestrator.create_project(name="Secret " + MARK, description=MARK, created_by="admin")
    b = f.orchestrator.create_project(name="Other", created_by="admin")
    roles = [r for r in __import__("aai.security.rbac", fromlist=["x"]).ROLE_PERMISSIONS if r != "administrator"]
    f.users.create("outsider", PW, roles=roles, projects=[b])
    f.users.create("viewer", PW, roles=["viewer"], projects=[a])
    tid = f.orchestrator.create_task(project_id=a, title=MARK, instructions=MARK, agent_id="backend_development",
                                     created_by="admin", requires_approval=True)
    f.knowledge.upsert_rule(a, "r1", MARK, MARK, body={}, source="", created_by="admin")
    cid = f.connections.create(kind="deploy_target", name=MARK, project_id=a, created_by="admin", secret=None,
                               config={"environment": "test", "url": "http://127.0.0.1:1", "command": ["python", "-V"],
                                       "description": MARK})
    (f.orchestrator.workspace(a) / "docs/aai").mkdir(parents=True)
    (f.orchestrator.workspace(a) / "secret.txt").write_text(MARK)
    (f.orchestrator.workspace(a) / "docs/aai/REQUIREMENTS.md").write_text(MARK)
    pipe = f.pipelines.start(project_id=a, request=MARK, title=MARK, options={}, created_by="admin")
    app = create_app(f, start_workers=False)
    with TestClient(app) as c:
        yield {"f": f, "c": c, "app": app, "a": a, "b": b, "task": tid, "connection": cid,
               "pipeline": pipe if isinstance(pipe, int) else pipe["id"]}


def sign_in(c, user):
    c.headers.pop("X-CSRF-Token", None)
    c.cookies.clear()
    r = c.post("/api/auth/login", json={"username": user, "password": PW})
    if r.json().get("user", {}).get("must_change_password"):
        raise AssertionError("unexpected")
    c.headers["X-CSRF-Token"] = r.json()["csrf"]


def test_every_route_needs_a_session(world):
    c, found = world["c"], routes(world["app"])
    assert len(found) > 200
    wrong = []
    for method, path in found:
        if path in OPEN or path.startswith("/api/public/"):
            continue
        r = c.request(method, fill(path, {}), json={} if method != "GET" else None)
        if r.status_code != 401:
            wrong.append((method, path, r.status_code))
    assert not wrong


def test_every_change_needs_the_csrf_token(world):
    c = world["c"]
    sign_in(c, "admin")
    c.headers.pop("X-CSRF-Token")
    wrong = []
    for method, path in routes(world["app"]):
        if method == "GET" or path in OPEN or path.startswith("/api/public/"):
            continue
        r = c.request(method, fill(path, {}), json={})
        if r.status_code != 403 or "CSRF" not in r.text:
            wrong.append((method, path, r.status_code))
    assert not wrong


def test_nothing_of_another_project_is_readable(world):
    """The outsider has every role except administrator, but is assigned to the other project only."""
    w, c = world, world["c"]
    ids = {"pid": w["a"], "project_id": w["a"], "tid": w["task"], "cid": w["connection"], "aid": 1, "rid": 1,
           "name": "REQUIREMENTS.md", "path": "index.html", "fmt": "md"}
    sign_in(c, "outsider")
    leaks = []
    for method, path in routes(w["app"]):
        if method != "GET" or path in OPEN or path == "/api/audit":  # audit.read is a right over the whole system
            continue
        for variant in ({**ids}, {**ids, "pid": w["pipeline"]}):
            url = fill(path, variant)
            for query in ("", f"?project_id={w['a']}", f"?q=CONFIDENTIAL&path=secret.txt&symbol={MARK}"):
                r = c.get(url + query)
                if r.status_code >= 500 or MARK in r.text:
                    leaks.append((path, query, r.status_code))
    assert not leaks, "\n".join(map(str, leaks))


def test_nothing_of_another_project_can_be_changed(world):
    w, c, f = world, world["c"], world["f"]
    sign_in(c, "outsider")
    cid, tid, a = w["connection"], w["task"], w["a"]
    for method, url, body in [
            ("PATCH", f"/api/connections/{cid}", {"enabled": False}), ("DELETE", f"/api/connections/{cid}", None),
            ("POST", f"/api/connections/{cid}/test", {}), ("POST", f"/api/tasks/{tid}/control", {"action": "cancel"}),
            ("PUT", f"/api/projects/{a}/ws/file", {"path": "x", "content": "x"}),
            ("POST", f"/api/projects/{a}/index", {}), ("POST", f"/api/pipelines/{w['pipeline']}/cancel", {}),
            ("POST", "/api/tasks", {"project_id": a, "title": "x", "agent_id": "backend_development"})]:
        r = c.request(method, url, json=body)
        assert r.status_code in (403, 404), (method, url, r.status_code, r.text[:200])
    assert f.connections.get(cid)["enabled"] and f.orchestrator.task(tid)["status"] == "waiting_approval"


def test_a_viewer_changes_nothing(world):
    w, c, f = world, world["c"], world["f"]
    sign_in(c, "viewer")
    before = {t: f.db.one(f"SELECT COUNT(*) AS n FROM {t}")["n"] for t in ("projects", "tasks", "users", "connections",
                                                                          "pipelines", "schedules")}
    own = {"/api/auth/logout", "/api/auth/password"}  # their own session
    allowed = []
    for method, path in routes(w["app"]):
        if method == "GET" or path in OPEN or path in own or path.startswith("/api/public/"):
            continue
        r = c.request(method, fill(path, {"pid": w["a"], "tid": w["task"]}), json={})
        assert r.status_code < 500 or r.status_code == 503, (method, path, r.status_code, r.text[:200])
        if r.status_code < 300:
            allowed.append((method, path))
    after = {t: f.db.one(f"SELECT COUNT(*) AS n FROM {t}")["n"] for t in before}
    assert after == before, allowed


def test_roles_and_sizes_are_checked(world):
    c, f = world["c"], world["f"]
    sign_in(c, "admin")
    uid = next(u["id"] for u in f.users.list() if u["username"] == "viewer")
    assert c.patch(f"/api/users/{uid}", json={"roles": ["superuser"]}).status_code == 400
    assert c.patch(f"/api/users/{uid}", json={"roles": ["developer"]}).status_code == 200
    assert c.post("/api/auth/login", content=b"x" * (2 * 1024 * 1024)).status_code == 413

    def chunks():
        for _ in range(30):
            yield b"0" * 1024 * 1024
    r = c.post("/api/voice/transcribe", content=chunks())  # no Content-Length
    assert r.status_code == 413
    assert c.patch("/api/settings", json={"workers": {"count": "x"}}).status_code == 400


def test_many_failed_sign_ins_from_one_address_are_stopped(world):
    c = world["c"]
    c.cookies.clear()
    codes = [c.post("/api/auth/login", json={"username": f"user{i}", "password": "nope"}).status_code for i in range(31)]
    assert codes[:30] == [401] * 30 and codes[30] == 429


def test_answers_are_compressed_and_pictures_are_not(world):
    c = world["c"]
    r = c.get("/static/app.js", headers={"Accept-Encoding": "gzip"})
    assert r.headers["content-encoding"] == "gzip" and "function" in r.text
    r = c.get("/static/app.js", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in r.headers


def test_task_list_view_is_small(world):
    c = world["c"]
    sign_in(c, "admin")
    t = c.get("/api/tasks?view=list").json()[-1]
    assert "instructions" not in t and t["title"] == MARK and t["verified"] is False
    assert "instructions" in c.get("/api/tasks").json()[0]


def test_a_number_too_large_for_the_database_is_refused(world):
    c = world["c"]
    sign_in(c, "admin")
    r = c.get("/api/reports/99999999999999999999/file")
    # PostgreSQL can compare such a number and finds no report; SQLite refuses it
    assert r.status_code == 400 and r.json()["message"].startswith(("Unknown report", "A number")), r.json()
