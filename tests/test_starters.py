"""Every starter is copied, built, tested with its own tests, started, and then used over HTTP like any application."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time

import httpx
import pytest

from aai import kits, starters
from aai.config import DEFAULTS
from aai.harness.portable_runtime import environment
from aai.pipeline.artifacts import validate_run_config
from aai.quality import evidence

NEEDS = {"python": None, "php": "php", "node": "node", "dotnet": "dotnet"}


def tool(argv):
    return [sys.executable if argv[0] == "python" else shutil.which(argv[0]) or argv[0], *argv[1:]]


def usable(lang):
    if NEEDS[lang] and not shutil.which(NEEDS[lang]):
        return f"{NEEDS[lang]} is not installed"
    if lang == "php" and "pdo_sqlite" not in subprocess.run(["php", "-m"], capture_output=True, text=True).stdout:
        return "PHP without pdo_sqlite"
    if lang == "node":
        v = [int(x) for x in re.findall(r"\d+", subprocess.run(["node", "-v"], capture_output=True, text=True).stdout)[:2]]
        if v < [22, 13]:
            return "Node.js older than 22.13"
    if lang == "dotnet" and not re.search(r"^8\.", subprocess.run(["dotnet", "--list-sdks"], capture_output=True, text=True).stdout, re.M):
        return ".NET 8 SDK is not installed"
    return None


@pytest.mark.parametrize("lang", list(starters.STARTERS))
def test_starter_builds_passes_its_tests_and_works(lang, tmp_path):
    if why := usable(lang):
        pytest.skip(why)
    ws = tmp_path / "ws"
    ws.mkdir()
    assert "STARTER.md" in starters.install(ws, lang)
    env = {**environment(dict(os.environ))[0], "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
           "NO_PROXY": "127.0.0.1", "PYTHONPATH": ""}
    for cmd in starters.STARTERS[lang][0]:
        assert cmd[0] in DEFAULTS["harness"]["allowed_executables"]
        r = subprocess.run(tool(cmd), cwd=ws, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        assert r.returncode == 0, (r.stdout + r.stderr)[-4000:]
    assert not kits.changed_files(ws, lang)
    accepted_by_the_platform(ws, lang)

    text = (ws / "docs/aai/run.json").read_text()
    assert validate_run_config(text) == []
    cfg = json.loads(text)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = str(s.getsockname()[1])
    if cfg.get("build"):
        assert subprocess.run(tool(cfg["build"]), cwd=ws, env=env, capture_output=True, timeout=300).returncode == 0
    env.update({k: v.replace("{port}", port) for k, v in cfg["env"].items()}, APP_DATA=str(tmp_path / "data"))
    proc = subprocess.Popen(tool([a.replace("{port}", port) for a in cfg["start"]]), cwd=ws, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=os.name != "nt")
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as c:
            for _ in range(300):
                try:
                    if c.get(cfg["health"]).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.2)
            use(c, cfg)
    finally:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            os.killpg(proc.pid, 15)
        proc.wait(20)


def accepted_by_the_platform(ws, lang):
    """AAI's own verification (starts a copy, opens the pages in a browser, tries every role on every route) passes."""
    tests = {"python": "tests/test_items.py", "php": "tests/ItemsTest.php", "node": "tests/items.test.js", "dotnet": "tests/ItemsTests.cs"}[lang]
    story = {"id": "US-001", "title": "Keep items", "epic": "Items", "feature": "Items", "as_a": "editor", "i_want": "to keep items",
             "so_that": "they are found", "acceptance_criteria": ["saved"]}
    files = {"python": "app/items.py", "php": "src/Items.php", "node": "src/items.js", "dotnet": "src/Items.cs"}[lang]
    (ws / "docs/aai/user_stories.json").write_text(json.dumps([story]))
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps([{"id": "P1", "title": "Items", "status": "done", "stories": ["US-001"],
                                                             "files": [files], "tests": [tests]}]))
    tested = (ws / tests).read_text(encoding="utf-8")
    (ws / tests).write_text(tested.replace("<?php\n", "<?php\n// US-001\n", 1) if lang == "php" else
                            ("# US-001\n" if lang == "python" else "// US-001\n") + tested, encoding="utf-8")
    ev = evidence.run_gate(ws, language=evidence.language_of(ws), commands=starters.STARTERS[lang][0])
    assert ev["verdict"] == "PASS", [f["message"] for f in ev["findings"]]
    roles = next(a for a in ev["access"] if a["id"] == "AM-2")["checks"]
    assert {c["who"]: c["status"] for c in roles} == {"(anonymous)": 401, "editor": 201, "viewer": 403}


def use(c, cfg):
    page = c.get("/")
    assert 'data-testid="item-form"' in page.text and "default-src 'self'" in page.headers["content-security-policy"]
    assert c.get("/app.js").status_code == 200 and c.get("/../docs/aai/run.json").status_code == 404
    assert c.get("/api/items").status_code == 401 and c.get("/api/me").status_code == 401
    people = {u["role"]: u for u in cfg["users"]}
    signed = c.post(cfg["login"]["path"], json={k: people["editor"][k] for k in ("username", "password")})
    cookie = signed.headers["set-cookie"].lower()
    assert signed.status_code == 200 and "httponly" in cookie and "samesite=strict" in cookie
    assert c.get("/api/me").json()["can_edit"] is True
    evil = "<img src=x onerror=alert(1)>'); DROP TABLE items; --"
    made = c.post("/api/items", json={"code": "X1", "name": evil})
    assert made.status_code == 201 and made.json()["name"] == evil and made.headers["content-type"].startswith("application/json")
    assert c.post("/api/items", json={"code": "X1", "name": "again"}).status_code == 409
    assert c.post("/api/items", content="not json", headers={"Content-Type": "application/json"}).status_code in (400, 422)
    assert [i["code"] for i in c.get("/api/items", params={"q": "drop"}).json()] == ["X1"]
    assert c.put("/api/items/99999", json={"code": "Z", "name": "z"}).status_code == 404 and c.get("/nothing").status_code == 404
    arabic = c.put(f"/api/items/{made.json()['id']}", json={"code": "X1", "name": "رحلة"})
    assert arabic.json()["name"] == "رحلة"
    c.post("/auth/logout", json={})
    assert c.get("/api/items").status_code == 401
    c.post(cfg["login"]["path"], json={k: people["viewer"][k] for k in ("username", "password")})
    assert c.get("/api/items").status_code == 200 and c.delete(f"/api/items/{made.json()['id']}").status_code == 403


def test_a_failing_or_empty_suite_is_never_accepted(tmp_path):
    ws = tmp_path / "ws"
    (ws / "tests").mkdir(parents=True)
    (ws / "bin").mkdir()
    (ws / "bin/console").write_text("source of a Symfony application")
    (ws / "node_modules/lib").mkdir(parents=True)
    (ws / "tests/a.test.js").write_text("test('a', () => {})")
    (ws / "tests/b.test.js").write_text("test('b', () => {})")
    (ws / "tests/empty.test.js").write_text("// nothing here yet")
    work = tmp_path / "copy"
    evidence._copy_application(ws, work)
    assert (work / "bin/console").is_file() and (work / "node_modules/lib").is_dir()

    def result(text, code=0):
        return evidence.run_other_tests(work, [["npm", "install"], [sys.executable, "-c", f"print({text!r}); raise SystemExit({code})"]])
    good = result("# pass 2")
    assert good["files"]["tests/a.test.js"]["passed"] == 1 and "tests/empty.test.js" not in good["files"]
    assert result("nothing ran")["files"] == {} and result("# pass 0")["files"] == {}
    bad = result("b.test.js: not ok", 1)["files"]
    assert bad["tests/b.test.js"]["failed"] == 1 and bad["tests/a.test.js"] == {"passed": 0, "failed": 0, "skipped": 0}
    assert evidence.run_other_tests(work, [])["ran"] is False


@pytest.mark.parametrize("lang", ["python", "node"])
def test_deployment_on_this_pc_keeps_data_and_replaces_only_its_own_server(lang, tmp_path, monkeypatch):
    if why := usable(lang):
        pytest.skip(why)
    from aai.integrations import local_deploy
    from aai.quality import system_test
    ws = tmp_path / "ws"
    starters.install(ws, lang)
    monkeypatch.setenv("AAI_WORKSPACE", str(ws))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = str(s.getsockname()[1])
    url, state = f"http://127.0.0.1:{port}", ws / ".aai_deploy/test/server.json"
    try:
        assert local_deploy.deployable(ws) and local_deploy.main(["--port", port, "--wait", "60"]) == 0
        first = json.loads(state.read_text())["pid"]
        with httpx.Client(base_url=url, trust_env=False) as c:
            c.post("/auth/login", json={"username": "erin", "password": "erin-test-1"})
            assert c.post("/api/items", json={"code": "KEEP", "name": "kept"}).status_code == 201
        assert local_deploy.main(["--port", port, "--wait", "60"]) == 0
        assert json.loads(state.read_text())["pid"] != first
        with httpx.Client(base_url=url, trust_env=False) as c:
            c.post("/auth/login", json={"username": "erin", "password": "erin-test-1"})
            assert [i["code"] for i in c.get("/api/items").json()] == ["KEEP"]
        assert system_test.applies(ws)
        verdict, _, ev = system_test.run(ws, url, commands=starters.STARTERS[lang][0])
        assert verdict == "PASS", ev["findings"]
        # A process that AAI did not start is never stopped, also when the state file names it.
        mine = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        other = tmp_path / "server.json"
        other.write_text(json.dumps({"pid": mine.pid, "program": "something-else"}))
        assert "no longer running" in local_deploy.stop(other) and mine.poll() is None
        mine.kill()
        mine.wait()
    finally:
        assert "stopped" in local_deploy.stop(state)


def test_a_starter_never_touches_existing_source(tmp_path):
    (tmp_path / "docs").mkdir()
    assert starters.install(tmp_path, "php")
    assert starters.install(tmp_path, "php") == []
    other = tmp_path / "other"
    other.mkdir()
    (other / "legacy.php").write_text("<?php")
    assert starters.install(other, "php") == [] and [p.name for p in other.iterdir()] == ["legacy.php"]


def test_only_a_matching_choice_gets_the_starter():
    from aai.pipeline.engine import check_details
    details, verify = check_details("php", {"framework": starters.STARTERS["php"][1]})
    assert verify == [["php", "tests/run.php"]] and starters.fits({"id": "php", "details": details})
    assert starters.fits({"id": "python", "details": {}})
    assert not starters.fits({"id": "php", "details": {}}) and not starters.fits({"id": "java", "details": {}})
    assert not starters.fits({"id": "python", "details": {"framework": "Django"}})
    assert not starters.fits({"id": "python", "details": {"database": "Oracle"}})


def test_development_starts_from_the_starter_and_the_agent_is_told(factory, monkeypatch):
    from aai.pipeline.engine import TEMPLATES
    engine = factory.pipelines
    pid = factory.orchestrator.create_project(name="Shop", created_by="admin")
    pipe = engine.start(project_id=pid, request="A shop with items to sell and stock to count", created_by="admin")
    p = engine.get(pipe)
    p["context"]["technology"] = {"id": "node", "label": "Node.js", "details": {"framework": starters.STARTERS["node"][1]},
                                  "verify": starters.STARTERS["node"][0]}
    d = next(x for x in TEMPLATES["enterprise_application"] if x["key"] == "development")
    stage = {"key": "development", "status": "pending", "id": 0}
    monkeypatch.setattr(engine, "_queue_agent", lambda *a, **k: None)
    engine._run_agent(p, stage, d)
    assert (engine._workspace(p) / "src/server.js").is_file()
    assert "STARTER:" in engine._fmt(p, d)


def test_the_page_works_in_a_browser(tmp_path, monkeypatch):
    """The page that every starter shares: sign in, add, search, change and delete; other people's text stays text."""
    import threading

    import uvicorn
    from test_ui_browser import browser_or_skip
    ws = tmp_path / "ws"
    starters.install(ws, "python")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("APP_DATA", str(tmp_path / "data"))
    monkeypatch.syspath_prepend(str(ws))
    for name in [m for m in sys.modules if m.split(".")[0] in ("app", "aai_security")]:
        monkeypatch.delitem(sys.modules, name)
    import importlib
    app = importlib.import_module("app.main").app
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    by = "[data-testid='{}']".format
    try:
        with browser_or_skip() as browser:
            pg = browser.new_page()
            pg.set_default_timeout(10_000)
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.on("dialog", lambda dlg: dlg.accept())
            pg.goto(f"http://127.0.0.1:{port}")
            pg.fill(by("username"), "erin")
            pg.fill(by("password"), "erin-test-1")
            pg.click(by("sign-in"))
            pg.fill(by("item-code"), "X1")
            pg.fill(by("item-name"), "<b id=evil>bold</b>")
            pg.click(by("item-save"))
            pg.wait_for_selector(by("change-X1"))
            assert pg.locator("#evil").count() == 0 and "<b id=evil>" in pg.inner_text(by("items"))
            pg.click(by("change-X1"))
            pg.fill(by("item-name"), "Changed")
            pg.click(by("item-save"))
            pg.wait_for_selector("td:text-is('Changed')")
            pg.fill(by("item-search"), "nothing like it")
            pg.wait_for_selector("text=No items found.")
            pg.fill(by("item-search"), "")
            pg.click(by("delete-X1"))
            pg.wait_for_selector("text=No items found.")
            pg.click(by("sign-out"))
            pg.fill(by("username"), "victor")
            pg.fill(by("password"), "victor-test-1")
            pg.click(by("sign-in"))
            pg.wait_for_selector(by("items"))
            assert not pg.is_visible(by("item-form")) and errors == []
    finally:
        server.should_exit = True
