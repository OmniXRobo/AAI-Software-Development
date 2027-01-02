"""Evidence gate: AAI starts the generated application and checks it instead of believing the agent."""

import json
import shutil
from pathlib import Path

import pytest

from aai import kits
from aai.quality import evidence

pytest.importorskip("uvicorn")

GOOD_APP = '''
import os
from fastapi import Depends, FastAPI
from fastapi.responses import HTMLResponse
from aai_security import Security, AccessDenied
from aai_security.fastapi_integration import access_denied_handler

sec = Security(os.environ.get("APP_DB", "app.db"), permissions={"admin": {"*"}, "requester": {"trip.create"},
                                                                 "approver": {"trip.approve"}})
for u, p, r in [("admin", "admin-pass-1", "admin"), ("req", "req-pass-12", "requester"), ("apr", "apr-pass-12", "approver")]:
    sec.users.create(u, p, role=r)
app = FastAPI()
app.add_exception_handler(AccessDenied, access_denied_handler)
app.include_router(sec.auth_router())
TRIPS = {}

@app.get("/", response_class=HTMLResponse)
def home():
    return '<html><body data-help-id="trip-list"><a href="/trips/new">New trip</a></body></html>'

@app.get("/trips/new", response_class=HTMLResponse)
def new():
    return '<html><body data-help-id="trip-create"><form><input data-testid="dest"></form></body></html>'

@app.post("/trips")
def create(body: dict, user=Depends(sec.require("trip.create"))):
    TRIPS[len(TRIPS) + 1] = {"by": user.username}
    return {"id": len(TRIPS)}

@app.post("/trips/{tid}/approve")
def approve(tid: int, user=Depends(sec.require("trip.approve"))):
    TRIPS[tid]["status"] = "approved"
    return {"ok": True}
'''

TEST_FILE = '''
def test_us001_create_trip():  # US-001, TC-001
    assert True
'''


def _workspace(root: Path, app: str, *, done_files: list[str]) -> Path:
    ws = root / "ws"
    (ws / "docs/aai/mockups").mkdir(parents=True)
    (ws / "tests").mkdir()
    kits.install(ws, "python")
    (ws / "main.py").write_text(app)
    (ws / "tests/test_trips.py").write_text(TEST_FILE)
    for s in ("trip-list", "trip-create"):
        (ws / f"docs/aai/mockups/{s}.html").write_text("<div data-testid='x'></div>")
    (ws / "docs/aai/user_stories.json").write_text(json.dumps([
        {"id": "US-001", "title": "Create trip", "epic": "Trips", "feature": "Create", "as_a": "requester",
         "i_want": "to create a trip", "so_that": "it is planned", "acceptance_criteria": ["saved"]}]))
    (ws / "docs/aai/test_cases.json").write_text(json.dumps([{"id": "TC-001", "story_id": "US-001", "title": "t",
                                                               "steps": [{"action": "a", "expected": "b"}]}]))
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps([
        {"id": "P1", "title": "Trips", "status": "done", "stories": ["US-001"], "files": done_files,
         "tests": ["tests/test_trips.py"]}]))
    (ws / "docs/aai/run.json").write_text(json.dumps({
        "start": ["python", "-m", "uvicorn", "main:app", "--port", "{port}"], "health": "/", "env": {"APP_DB": "t.db"},
        "login": {"path": "/auth/login"},
        "users": [{"role": "admin", "username": "admin", "password": "admin-pass-1"},
                  {"role": "requester", "username": "req", "password": "req-pass-12"},
                  {"role": "approver", "username": "apr", "password": "apr-pass-12"}]}))
    (ws / "docs/aai/access_matrix.json").write_text(json.dumps([
        {"id": "AM-1", "method": "POST", "path": "/trips", "roles": ["admin", "requester"], "story_id": "US-001",
         "body": {"to": "Al Ain"}},
        {"id": "AM-2", "method": "POST", "path": "/trips/{tid}/approve", "roles": ["admin", "approver"]},
        {"id": "AM-3", "method": "POST", "path": "/auth/login", "roles": ["*"]},
        {"id": "AM-4", "method": "POST", "path": "/auth/logout", "roles": ["*"]}]))
    return ws


def test_good_application_passes_with_real_evidence(tmp_path):
    ws = _workspace(tmp_path, GOOD_APP, done_files=["main.py"])
    ev = evidence.run_gate(ws, browser=False)
    assert ev["verdict"] == "PASS", [f["message"] for f in ev["findings"]]
    assert ev["coverage"]["implemented"] == 1 and ev["coverage"]["percent"] == 100.0
    assert all(lg.get("accepted", True) and not lg.get("wrong_password_accepted") for lg in ev["logins"])
    approve = next(a for a in ev["access"] if a["id"] == "AM-2")
    assert {c["who"]: c["status"] for c in approve["checks"]} == {"(anonymous)": 401, "admin": 200, "requester": 403,
                                                                   "approver": 200}
    assert ev["screens"] == {"trip-create": True, "trip-list": True}
    assert (ws / evidence.REPORT_MD).read_text().startswith("# Verification report")
    assert not (ws / "t.db").exists()  # the app ran in a copy


def test_false_claims_500_pages_and_open_endpoints_fail(tmp_path):
    bad = GOOD_APP.replace('def approve(tid: int, user=Depends(sec.require("trip.approve"))):',
                           "def approve(tid: int):")  # the Bus Trip defect: approval without any check
    bad = bad.replace("return '<html><body data-help-id=\"trip-create\">", "return {1: {}}[2] + '<html><body data-help-id=\"trip-create\">")
    ws = _workspace(tmp_path, bad, done_files=["main.py", "trips/service.py"])
    ev = evidence.run_gate(ws, browser=False)
    assert ev["verdict"] == "FAIL"
    keys = {f["key"] for f in ev["findings"]}
    assert "claim:P1:trips/service.py" in keys                      # claimed file does not exist
    assert "page:/trips/new" in keys                               # HTTP 500
    assert "screen:trip-create" in keys                            # approved screen not reachable
    assert "access:POST /trips/{tid}/approve:(anonymous)" in keys   # anonymous may approve
    assert "access:POST /trips/{tid}/approve:requester" in keys
    assert ev["coverage"]["implemented"] == 0
    # The defect is fixed: the same checks run again and show what was reproduced and is now gone.
    (ws / "main.py").write_text(GOOD_APP)
    plan = json.loads((ws / "docs/aai/dev_plan.json").read_text())
    plan[0]["files"] = ["main.py"]
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps(plan))
    ev2 = evidence.run_gate(ws, previous=ev, browser=False)
    assert ev2["verdict"] == "PASS"
    assert "access:POST /trips/{tid}/approve:(anonymous)" in ev2["comparison"]["resolved"]


def test_missing_run_config_and_kit_are_blocking(tmp_path):
    ws = _workspace(tmp_path, GOOD_APP.replace("aai_security", "my_own_auth"), done_files=["main.py"])
    (ws / "docs/aai/run.json").unlink()
    ev = evidence.run_gate(ws, browser=False)
    checks = {f["check"] for f in ev["findings"] if f["severity"] == "blocker"}
    assert {"run", "kit"} <= checks


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_browser_opens_pages_when_playwright_is_available(tmp_path):
    ws = _workspace(tmp_path, GOOD_APP.replace("<a href=", "<script>undefinedFn()</script><a href="), done_files=["main.py"])
    ev = evidence.run_gate(ws)
    if ev.get("browser", {}).get("pages") is None:
        pytest.skip("No Playwright browser here: " + str(ev.get("browser")))
    root = next(r for r in ev["browser"]["pages"] if r["path"] == "/")
    assert root["errors"] and ev["verdict"] == "FAIL"  # the JavaScript error is caught in the real browser
    assert Path(root["screenshot"]).exists()


def test_stub_write_handlers_are_found_and_make_a_claim_fail(tmp_path):
    from aai.quality.evidence import check_claims, stub_endpoints
    (tmp_path / "app").mkdir()
    (tmp_path / "app/trips.py").write_text(
        "from fastapi import APIRouter, Depends, HTTPException\nfrom app.db import get_db\nrouter = APIRouter()\n\n"
        "@router.post('/trip')\nasync def create_trip(p: dict):\n    if p.get('a') == p.get('b'):\n"
        "        raise HTTPException(status_code=400, detail='same')\n    return {'id': 1, 'status': 'draft'}\n\n"
        "@router.post('/real')\ndef create_real(p: dict, db=Depends(get_db)):\n    row = db.insert(p)\n    return {'id': row.id}\n\n"
        "@router.get('/trip')\ndef list_trips():\n    return []\n")
    stubs = stub_endpoints(tmp_path)
    assert [(s["function"], s["method"]) for s in stubs] == [("create_trip", "POST")]
    findings, rows = check_claims(tmp_path, [{"id": "5", "status": "done", "files": ["app/trips.py"]}])
    assert not rows[0]["ok"] and any("stub" in f["message"] for f in findings)


def test_sign_in_waits_for_a_slow_computer_like_every_other_request():
    import threading
    import time
    from http.server import BaseHTTPRequestHandler, HTTPServer

    import httpx

    class Slow(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            time.sleep(0.6)
            body = b'{"access_token": "t"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        for form in (False, True):
            with httpx.Client(timeout=0.2, trust_env=False) as c:  # the client's own limit must not decide (httpx: 5 s)
                ok, _, headers = evidence._login(c, f"http://127.0.0.1:{srv.server_port}", {"login": {"form": form}},
                                                 {"username": "a", "password": "b"})
            assert ok and headers == {"Authorization": "Bearer t"}
    finally:
        srv.shutdown()
        srv.server_close()
