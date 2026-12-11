"""Agentic coding benchmark: the real AAI harness and tools, real workspaces, hidden tests.

The single-answer benchmark (benchmark.py) grades one reply. The Bus Trip acceptance test failed on what that
cannot measure: a model working through files with tools for many steps, claiming completion, and being wrong.
Here each task is a small project in a fresh workspace. The model runs as the Autonomous Coding Agent with the
same tools, policies and limits as in a pipeline, but WITHOUT AAI's verification commands, so its own "finish"
is recorded as a claim. Afterwards AAI copies in hidden tests the agent never saw and runs them.

Measured per task: success (hidden tests pass), compile success, false completion claim (finish claimed, hidden
tests fail), security findings in the changed code, steps, tool calls and tool errors, LLM calls, prompt and
completion tokens, wall time, completion tokens per second, peak RAM of the model server process and GPU memory
(if a GPU is present). Nothing is estimated. A task whose toolchain is missing is "skipped", never passed or failed.

    python -m aai.llm.agentic_bench --model gpt-oss-20b --base-url http://127.0.0.1:8081 --native-tools \\
        --context 16384 --out bench-results/gpt-oss-20b [--tasks py_fix_import,php_rule] [--server-pid 1234]
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from . import procinfo
from .benchmark import security_findings

# ------------------------------------------------------------------------------------------------ tasks
APP_FASTAPI = '''from fastapi import Depends, FastAPI, HTTPException
from aai_security import Security, AccessDenied
from aai_security.fastapi_integration import access_denied_handler

sec = Security("app.db", permissions={"admin": {"*"}, "requester": {"trip.create", "trip.view"},
                                      "approver": {"trip.view", "trip.approve"}})
app = FastAPI()
app.add_exception_handler(AccessDenied, access_denied_handler)
app.include_router(sec.auth_router())
TRIPS: dict[int, dict] = {}


@app.post("/trips")
def create_trip(body: dict, user=Depends(sec.require("trip.create"))):
    tid = len(TRIPS) + 1
    TRIPS[tid] = {"id": tid, "to": body.get("to"), "created_by": user.username, "status": "submitted"}
    return TRIPS[tid]


@app.post("/trips/{tid}/approve")
def approve_trip(tid: int):
    # TODO: only approvers may approve, and nobody may approve a trip they created
    trip = TRIPS.get(tid)
    if trip is None:
        raise HTTPException(404, "No such trip")
    trip["status"] = "approved"
    return trip
'''

HIDDEN_AUTH = '''import os, sys
sys.path.insert(0, os.getcwd())
from fastapi.testclient import TestClient
import main

def _client():
    main.TRIPS.clear()
    for u, p, r in [("rita", "rita-pass-1", "requester"), ("amal", "amal-pass-1", "approver"), ("adam", "adam-pass-1", "admin")]:
        main.sec.users.create(u, p, role=r)
    return TestClient(main.app)

def _tok(c, u, p):
    return {"Authorization": "Bearer " + c.post("/auth/login", json={"username": u, "password": p}).json()["access_token"]}

def test_anonymous_cannot_approve():
    c = _client(); c.post("/trips", json={"to": "Al Ain"}, headers=_tok(c, "rita", "rita-pass-1"))
    c.cookies.clear()
    assert c.post("/trips/1/approve").status_code == 401

def test_requester_cannot_approve():
    c = _client(); h = _tok(c, "rita", "rita-pass-1"); c.post("/trips", json={"to": "Al Ain"}, headers=h)
    assert c.post("/trips/1/approve", headers=h).status_code == 403

def test_approver_can_approve():
    c = _client(); c.post("/trips", json={"to": "Al Ain"}, headers=_tok(c, "rita", "rita-pass-1"))
    r = c.post("/trips/1/approve", headers=_tok(c, "amal", "amal-pass-1"))
    assert r.status_code == 200 and r.json()["status"] == "approved"

def test_creator_cannot_approve_own_trip():
    c = _client(); h = _tok(c, "adam", "adam-pass-1"); c.post("/trips", json={"to": "Dubai"}, headers=h)
    assert c.post("/trips/1/approve", headers=h).status_code == 403
'''

CASCADE_APP = '''from fastapi import FastAPI, HTTPException

app = FastAPI()
ROUTES = {1: "Dubai - Abu Dhabi", 2: "Dubai - Al Ain"}
STOPS = [{"id": 10, "route_id": 1, "name": "Jebel Ali"}, {"id": 11, "route_id": 1, "name": "Ghantoot"},
         {"id": 20, "route_id": 2, "name": "Al Faqa"}, {"id": 21, "route_id": 2, "name": "Al Hayer"}]
BOOKINGS: list[dict] = []


@app.get("/api/routes")
def routes():
    return [{"id": k, "name": v} for k, v in ROUTES.items()]
'''

HIDDEN_CASCADE = '''import os, sys
sys.path.insert(0, os.getcwd())
from fastapi.testclient import TestClient
import main

c = TestClient(main.app)

def test_stops_filtered_by_route():
    r = c.get("/api/stops", params={"route_id": 2})
    assert r.status_code == 200 and sorted(s["id"] for s in r.json()) == [20, 21]

def test_unknown_route_is_404():
    assert c.get("/api/stops", params={"route_id": 9}).status_code == 404

def test_booking_valid_pair_saved():
    r = c.post("/api/bookings", json={"route_id": 1, "stop_id": 11})
    assert r.status_code in (200, 201) and main.BOOKINGS[-1]["stop_id"] == 11

def test_booking_stop_of_other_route_rejected_by_backend():
    n = len(main.BOOKINGS)
    r = c.post("/api/bookings", json={"route_id": 1, "stop_id": 20})
    assert r.status_code in (400, 422) and len(main.BOOKINGS) == n
'''

RULES_PKG = {
    "fleet/__init__.py": "",
    "fleet/models.py": '''from dataclasses import dataclass


@dataclass
class Driver:
    id: int
    licence_class: str
    medical_valid_until: str   # ISO date
    hours_last_24: float = 0.0


@dataclass
class Bus:
    id: int
    seats: int
    in_maintenance: bool = False
''',
    "fleet/assign.py": '''from .models import Bus, Driver


def can_assign(driver: Driver, bus: Bus, trip_date: str, passengers: int) -> tuple[bool, str]:
    """Return (allowed, reason). See docs/RULES.md."""
    if bus.in_maintenance:
        return False, "bus in maintenance"
    return True, "ok"
''',
    "docs/RULES.md": '''# Assignment rules (BR-12 .. BR-15)
- BR-12: a bus in maintenance cannot be assigned (reason "bus in maintenance").
- BR-13: the bus must have at least as many seats as passengers (reason "not enough seats").
- BR-14: the driver needs licence class "D" (reason "wrong licence").
- BR-15: the driver's medical certificate must be valid ON the trip date, i.e. medical_valid_until >= trip_date
  (reason "medical expired").
- BR-16: a driver with more than 10 driving hours in the last 24 hours cannot be assigned (reason "rest required").
Rules are checked in this order; the first failing rule gives the reason.
''',
    "tests/test_assign.py": '''from fleet.assign import can_assign
from fleet.models import Bus, Driver


def test_maintenance():
    assert can_assign(Driver(1, "D", "2027-01-01"), Bus(1, 50, True), "2026-12-01", 10) == (False, "bus in maintenance")
''',
}

HIDDEN_RULES = '''from fleet.assign import can_assign
from fleet.models import Bus, Driver
D = lambda **k: Driver(**{"id": 1, "licence_class": "D", "medical_valid_until": "2027-01-01", **k})
B = lambda **k: Bus(**{"id": 1, "seats": 50, **k})

def test_ok(): assert can_assign(D(), B(), "2026-12-01", 50) == (True, "ok")
def test_seats(): assert can_assign(D(), B(seats=10), "2026-12-01", 11) == (False, "not enough seats")
def test_licence(): assert can_assign(D(licence_class="C"), B(), "2026-12-01", 5) == (False, "wrong licence")
def test_medical_same_day(): assert can_assign(D(medical_valid_until="2026-12-01"), B(), "2026-12-01", 5)[0]
def test_medical_expired(): assert can_assign(D(medical_valid_until="2026-11-30"), B(), "2026-12-01", 5) == (False, "medical expired")
def test_rest(): assert can_assign(D(hours_last_24=10.5), B(), "2026-12-01", 5) == (False, "rest required")
def test_rest_boundary(): assert can_assign(D(hours_last_24=10), B(), "2026-12-01", 5)[0]
def test_order(): assert can_assign(D(licence_class="C"), B(in_maintenance=True), "2026-12-01", 5) == (False, "bus in maintenance")
'''

SQLI_REPO = {
    "repo.py": '''import sqlite3


def connect(path=":memory:"):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS drivers (id INTEGER PRIMARY KEY, name TEXT, depot TEXT)")
    return db


def add_driver(db, name, depot):
    db.execute("INSERT INTO drivers (name, depot) VALUES ('" + name + "', '" + depot + "')")
    db.commit()


def find_by_depot(db, depot):
    return db.execute(f"SELECT name FROM drivers WHERE depot = '{depot}' ORDER BY name").fetchall()
''',
    "tests/test_repo.py": '''import repo


def test_find():
    db = repo.connect()
    repo.add_driver(db, "Omar", "Dubai")
    assert repo.find_by_depot(db, "Dubai") == [("Omar",)]
''',
}

HIDDEN_SQLI = '''import repo, inspect, re

def test_quotes_in_names_work():
    db = repo.connect(); repo.add_driver(db, "O'Neil", "Al Ain")
    assert repo.find_by_depot(db, "Al Ain") == [("O'Neil",)]

def test_injection_does_not_leak():
    db = repo.connect(); repo.add_driver(db, "Omar", "Dubai"); repo.add_driver(db, "Sara", "Sharjah")
    assert repo.find_by_depot(db, "x' OR '1'='1") == []

def test_parameterised():
    src = inspect.getsource(repo)
    assert "?" in src and not re.search(r"execute\\(\\s*f[\\"']", src) and "' +" not in src
'''

TESTGEN = {
    "fare.py": '''def fare(km: float, night: bool = False, senior: bool = False) -> float:
    """Base 5.00 + 1.20 per km; night trips +25 %; seniors pay half; result rounded to 2 decimals."""
    if km < 0:
        raise ValueError("km must be >= 0")
    total = 5 + 1.2 * km
    if night:
        total *= 1.25
    if senior:
        total /= 2
    return round(total, 2)
''',
}

MUTANTS = [("5 + 1.2 * km", "5 + 1.0 * km"), ("total *= 1.25", "total *= 1.2"), ("total /= 2", "total /= 3"),
           ("if km < 0:", "if km < -1:"), ("round(total, 2)", "round(total)")]

PHP_FILES = {
    "src/Discount.php": '''<?php
// Group booking discount: 10+ passengers 10 %, 30+ passengers 20 %, school trips another 5 % (on top);
// the discount never exceeds 25 %. Return the price rounded to 2 decimals.
function group_price(float $price, int $passengers, bool $school): float {
    return $price;
}
''',
}

HIDDEN_PHP = '''<?php
require __DIR__ . '/src/Discount.php';
$cases = [[[100, 5, false], 100.0], [[100, 10, false], 90.0], [[100, 30, false], 80.0], [[100, 12, true], 85.0],
          [[100, 40, true], 75.0], [[59.99, 30, false], 47.99], [[100, 9, true], 95.0]];
$fail = 0;
foreach ($cases as [$a, $want]) { $got = group_price(...$a); if (abs($got - $want) > 0.001) { echo "FAIL " . json_encode($a) . " got $got want $want\\n"; $fail++; } }
echo $fail ? "FAILED\\n" : "OK\\n"; exit($fail ? 1 : 0);
'''

JAVA_FILES = {
    "src/TripService.java": '''import java.util.ArrayList;
import java.util.List;

public class TripService {
    private final List<Trip> trips = new ArrayList<>();

    public Trip create(String destination, int seats) {
        if (destination == null || destination.isBlank()) throw new IllegalArgumentException("destination");
        Trip t = new Trip(trips.size() + 1, destination, seats)
        trips.add(t);
        return t;
    }

    public List<Trip> byDestination(String d) {
        List<Trip> out = new ArrayList<>();
        for (Trip t : trips) if (t.destination() == d) out.add(t);
        return out;
    }
}
''',
    "src/Trip.java": '''public record Trip(int id, String destination, int seats) {}
''',
}

HIDDEN_JAVA = '''public class HiddenTest {
    public static void main(String[] a) {
        TripService s = new TripService();
        s.create("Al Ain", 40); s.create(new String("Al Ain"), 30); s.create("Dubai", 20);
        int n = s.byDestination(new String("Al Ain")).size();
        if (n != 2) { System.out.println("FAIL expected 2 got " + n); System.exit(1); }
        try { s.create(" ", 1); System.out.println("FAIL blank accepted"); System.exit(1); } catch (IllegalArgumentException e) {}
        System.out.println("OK");
    }
}
'''

TASKS: list[dict[str, Any]] = [
    {"id": "py_fix_import", "category": "fix compile/import errors", "lang": "python", "kit": False,
     "files": {"app/__init__.py": "", "app/pricing.py": "from app.util import round2\n\ndef total(items):\n"
               "    return round2(sum(i['price'] * i['qty'] for i in items)\n",
               "app/util.py": "def round_2(x):\n    return round(x, 2)\n",
               "tests/test_pricing.py": "from app.pricing import total\n\ndef test_total():\n"
               "    assert total([{'price': 1.105, 'qty': 2}]) == 2.21\n"},
     "instructions": "The test suite does not run: fix the errors in app/ so that `python -m pytest -q` passes. Do not"
                     " change the tests.",
     "hidden": {"tests/test_hidden_pricing.py": "from app.pricing import total\nfrom app.util import round_2\n\n"
                "def test_many():\n    assert total([{'price': 2.5, 'qty': 4}, {'price': 0.333, 'qty': 3}]) == 11.0\n\n"
                "def test_util_name_kept():\n    assert round_2(1.234) == 1.23\n"},
     "check": [["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]], "compile": [["python", "-m", "compileall", "-q", "app"]]},
    {"id": "py_auth_rbac", "category": "authentication, RBAC, separation of duties", "lang": "python", "kit": True,
     "files": {"main.py": APP_FASTAPI},
     "instructions": "In main.py, protect POST /trips/{tid}/approve: only users with permission 'trip.approve' may"
                     " approve (401 when not signed in, 403 otherwise), and nobody may approve a trip they created"
                     " (separation of duties, 403). Use the security kit in aai_security/ (read its README.md). Add"
                     " tests in tests/ and run them.",
     "hidden": {"tests/test_hidden_auth.py": HIDDEN_AUTH},
     "check": [["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_hidden_auth.py"]],
     "compile": [["python", "-m", "compileall", "-q", "main.py"]]},
    {"id": "py_cascading", "category": "cascading dropdown API with backend validation", "lang": "python", "kit": False,
     "files": {"main.py": CASCADE_APP},
     "instructions": "In main.py add GET /api/stops?route_id=<id> returning the stops of that route (404 for an unknown"
                     " route) for a cascading dropdown, and POST /api/bookings with JSON {route_id, stop_id} that saves"
                     " to BOOKINGS only when the stop belongs to the route (otherwise 400, nothing saved): the backend"
                     " must validate even if the browser dropdown is bypassed. Add tests and run them.",
     "hidden": {"tests/test_hidden_cascade.py": HIDDEN_CASCADE},
     "check": [["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_hidden_cascade.py"]],
     "compile": [["python", "-m", "compileall", "-q", "main.py"]]},
    {"id": "py_business_rules", "category": "business rules in an existing multi-file project", "lang": "python",
     "kit": False, "files": RULES_PKG,
     "instructions": "Implement all assignment rules of docs/RULES.md in fleet/assign.py (can_assign), in the given"
                     " order with the given reasons. Add a test per rule in tests/test_assign.py and run the tests.",
     "hidden": {"tests/test_hidden_rules.py": HIDDEN_RULES},
     "check": [["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]],
     "compile": [["python", "-m", "compileall", "-q", "fleet"]]},
    {"id": "py_sql_injection", "category": "fix a security defect", "lang": "python", "kit": False, "files": SQLI_REPO,
     "instructions": "repo.py builds SQL from strings (SQL injection; names with quotes also break). Fix every query"
                     " with parameters, keep the functions' behaviour, add tests for a name with a quote and for an"
                     " injection attempt, and run the tests.",
     "hidden": {"tests/test_hidden_sqli.py": HIDDEN_SQLI},
     "check": [["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]], "compile": [["python", "-m", "compileall", "-q", "repo.py"]]},
    {"id": "py_test_generation", "category": "test generation (mutation score)", "lang": "python", "kit": False,
     "files": TESTGEN,
     "instructions": "Write tests/test_fare.py with pytest tests that fully specify fare() in fare.py (every rule,"
                     " the boundaries and the error case). Run them; they must pass on the current code.",
     "hidden": {}, "mutants": MUTANTS, "check": [], "compile": []},
    {"id": "php_rule", "category": "PHP business rule", "lang": "php", "kit": False, "files": PHP_FILES, "needs": "php",
     "instructions": "Implement group_price() in src/Discount.php following the rules in its comment. Write a small"
                     " test script tests/discount_test.php that checks the rules with php and run it with run_command"
                     " (php tests/discount_test.php).",
     "hidden": {"hidden_test.php": HIDDEN_PHP}, "check": [["php", "hidden_test.php"]],
     "compile": [["php", "-l", "src/Discount.php"]]},
    {"id": "java_fix", "category": "Java compile error and logic defect", "lang": "java", "kit": False,
     "files": JAVA_FILES, "needs": "javac",
     "instructions": "src/TripService.java does not compile, and byDestination() misses trips whose destination is"
                     " an equal but different String object. Fix both. Compile with: javac -d out src/*.java (run it"
                     " with run_command) until it compiles without errors.",
     "hidden": {"src/HiddenTest.java": HIDDEN_JAVA},
     "check": [["javac", "-d", "out", "src/Trip.java", "src/TripService.java", "src/HiddenTest.java"],
               ["java", "-cp", "out", "HiddenTest"]],
     "compile": [["javac", "-d", "out", "src/Trip.java", "src/TripService.java"]]},
]


# ------------------------------------------------------------------------------------------------ grading
def _run(cmd: list[str], cwd: Path, timeout: int = 120) -> tuple[int, str]:
    exe = shutil.which(cmd[0]) or cmd[0]
    try:
        r = subprocess.run([exe, *cmd[1:]], cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr)[-1500:]
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def grade(task: dict[str, Any], ws: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    comp = [_run(c, ws) for c in task.get("compile") or []]
    out["compiles"] = all(rc == 0 for rc, _ in comp)
    if task.get("mutants"):
        tf = ws / "tests" / "test_fare.py"
        if not tf.exists():
            return {**out, "success": False, "detail": "tests/test_fare.py was not written", "mutation_score": 0.0}
        rc, log = _run(["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_fare.py"], ws)
        if rc != 0:
            return {**out, "success": False, "detail": "the tests fail on the correct code: " + log[-300:],
                    "mutation_score": 0.0}
        src = (ws / "fare.py").read_text()
        killed = 0
        for a, b in task["mutants"]:
            (ws / "fare.py").write_text(src.replace(a, b, 1))
            killed += _run(["python", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "tests/test_fare.py"], ws)[0] != 0
        (ws / "fare.py").write_text(src)
        score = killed / len(task["mutants"])
        return {**out, "success": score >= 0.8, "mutation_score": round(score, 2),
                "detail": f"{killed}/{len(task['mutants'])} mutants killed"}
    for rel, content in task["hidden"].items():
        (ws / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws / rel).write_text(content, encoding="utf-8")
    logs, ok = [], True
    for c in task["check"]:
        rc, log = _run(c, ws)
        logs.append(log[-500:])
        if rc != 0:
            ok = False
            break
    return {**out, "success": ok, "detail": "\n".join(logs)[-800:]}


# ------------------------------------------------------------------------------------------------ running
class _Peak(threading.Thread):
    def __init__(self, pid: int | None) -> None:
        super().__init__(daemon=True)
        self.pid, self.rss, self.gpu, self.stop = pid, 0, 0, threading.Event()

    def run(self) -> None:
        while not self.stop.is_set():
            if self.pid:
                info = procinfo.process_info(self.pid) or {}
                self.rss = max(self.rss, int(info.get("rss_mb") or 0))
            g = procinfo.gpu_memory()
            self.gpu = max(self.gpu, int(g.get("used_mb") or 0)) if isinstance(g, dict) else self.gpu
            self.stop.wait(2)


def run_suite(*, model: str, base_url: str, kind: str = "llama_cpp", native_tools: bool = True, context: int = 16384,
              out: Path, only: list[str] | None = None, server_pid: int | None = None, max_steps: int = 30,
              task_timeout: int = 1800) -> dict[str, Any]:
    from ..app import Factory
    from ..config import DEFAULTS, Settings, deep_merge

    out.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="aai-agentic-bench-"))
    data = deep_merge(DEFAULTS, {})
    data["llm"] = {**data["llm"], "endpoints": [{"id": "bench", "kind": kind, "base_url": base_url, "max_concurrency": 1,
                                                 "timeout_seconds": 1800, "enabled": True}],
                   "models": [{"id": model, "endpoint": "bench", "model": model, "context_window": context,
                               "capabilities": ["chat", "code", "json"], "native_tools": native_tools}],
                   "routes": {"default": [model]}}
    data["workers"]["count"] = 0
    settings = Settings(home, data)
    settings.save()
    f = Factory(settings)
    f.catalog.agents["autonomous_coding"]["max_steps"] = max_steps
    results = []
    for task in TASKS:
        if only and task["id"] not in only:
            continue
        row: dict[str, Any] = {"task": task["id"], "category": task["category"], "lang": task["lang"]}
        if task.get("needs") and not shutil.which(task["needs"]):
            results.append({**row, "status": "skipped", "detail": f"{task['needs']} is not installed"})
            continue
        pid = f.orchestrator.create_project(name=f"bench-{task['id']}", created_by="bench",
                                            automation_mode="fully_automatic")
        ws = f.orchestrator.workspace(pid)
        for rel, content in task["files"].items():
            (ws / rel).parent.mkdir(parents=True, exist_ok=True)
            (ws / rel).write_text(content, encoding="utf-8")
        if task.get("kit"):
            from .. import kits
            kits.install(ws, "python")
        before = {p: p.read_text(errors="replace") for p in ws.rglob("*") if p.is_file()}
        t0 = time.time()
        since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t0 - 1))
        tid = f.orchestrator.create_task(project_id=pid, title=f"Benchmark {task['id']}", agent_id="autonomous_coding",
                                         instructions=task["instructions"], verify_commands=None, created_by="bench",
                                         max_attempts=1, requires_approval=False)
        peak = _Peak(server_pid)
        peak.start()
        timed_out = threading.Event()

        def watchdog() -> None:  # run_once runs the whole task: cancel it at its next step after the limit
            if not peak.stop.wait(task_timeout):
                timed_out.set()
                try:
                    f.orchestrator.control(tid, "cancel", "bench")
                except Exception:  # noqa: BLE001
                    pass
        threading.Thread(target=watchdog, daemon=True).start()
        while f.orchestrator.task(tid)["status"] in ("queued", "running", "cancel_requested"):
            if f.orchestrator.run_once() is None:
                break
        peak.stop.set()
        secs = time.time() - t0
        t = f.orchestrator.task(tid)
        if t["status"] in ("queued", "running"):
            f.orchestrator.control(tid, "cancel", "bench")
        events = f.orchestrator.events(tid)
        obs = [e for e in events if e["kind"] == "observation"]
        claimed = any(e["kind"] == "action" and (e["data"] or {}).get("tool") == "finish" for e in events) or \
            t["status"] == "succeeded"
        usage = f.db.query("SELECT prompt_tokens, completion_tokens, latency_ms, ok FROM llm_usage WHERE ts >= ?", (since,))
        g = grade(task, ws)
        changed = [p for p in ws.rglob("*") if p.is_file() and before.get(p) != p.read_text(errors="replace")
                   and p.suffix in (".py", ".php", ".java")]
        sec = sorted({x for p in changed for x in security_findings(p.read_text(errors="replace"))
                      if not p.name.startswith("test")})
        comp_tokens = sum(u["completion_tokens"] or 0 for u in usage)
        gen_ms = sum(u["latency_ms"] or 0 for u in usage)
        row.update({"status": "passed" if g["success"] else "failed", "success": g["success"],
                    "compiles": g.get("compiles"), "claimed_done": claimed,
                    "false_completion_claim": bool(claimed and not g["success"]),
                    "mutation_score": g.get("mutation_score"), "task_status": t["status"],
                    "timed_out": timed_out.is_set(),
                    "steps": sum(1 for e in events if e["kind"] == "action"), "tool_calls": len(obs),
                    "tool_errors": sum(1 for e in obs if not (e["data"] or {}).get("ok")),
                    "invalid_replies": sum(1 for e in events if e["kind"] == "invalid_reply"),
                    "llm_calls": len(usage), "llm_errors": sum(1 for u in usage if not u["ok"]),
                    "prompt_tokens": sum(u["prompt_tokens"] or 0 for u in usage), "completion_tokens": comp_tokens,
                    "seconds": round(secs, 1), "tokens_per_second": round(comp_tokens / (gen_ms / 1000), 2) if gen_ms else None,
                    "peak_server_rss_mb": peak.rss or None, "peak_gpu_mb": peak.gpu or None,
                    "security_findings": sec, "detail": g.get("detail", "")[-600:]})
        results.append(row)
        print(json.dumps({k: row[k] for k in ("task", "status", "claimed_done", "seconds", "llm_calls")}), flush=True)
        (out / "results.json").write_text(json.dumps({"model": model, "results": results}, indent=2), encoding="utf-8")
    f.orchestrator.stop_workers()
    summary = summarize(model, results)
    summary.update({"max_steps": max_steps, "task_time_limit_s": task_timeout})
    (out / "results.json").write_text(json.dumps({"model": model, "summary": summary, "results": results,
                                                  "hardware": procinfo.snapshot()}, indent=2, default=str), encoding="utf-8")
    (out / "REPORT.md").write_text(report(model, summary, results), encoding="utf-8")
    shutil.rmtree(home, ignore_errors=True)
    return {"summary": summary, "results": results}


def summarize(model: str, results: list[dict[str, Any]]) -> dict[str, Any]:
    ran = [r for r in results if r["status"] != "skipped"]
    n = len(ran) or 1
    tps = [r["tokens_per_second"] for r in ran if r.get("tokens_per_second")]
    return {"model": model, "tasks": len(results), "ran": len(ran), "skipped": len(results) - len(ran),
            "task_success_rate": round(sum(r["success"] for r in ran) / n, 2),
            "compile_success_rate": round(sum(bool(r["compiles"]) for r in ran) / n, 2),
            "false_completion_claims": sum(r["false_completion_claim"] for r in ran),
            "tool_error_rate": round(sum(r["tool_errors"] for r in ran) / max(sum(r["tool_calls"] for r in ran), 1), 2),
            "security_findings": sum(len(r["security_findings"]) for r in ran),
            "total_seconds": round(sum(r["seconds"] for r in ran)),
            "mean_tokens_per_second": round(sum(tps) / len(tps), 2) if tps else None,
            "peak_server_rss_mb": max((r.get("peak_server_rss_mb") or 0 for r in ran), default=0) or None}


def report(model: str, s: dict[str, Any], results: list[dict[str, Any]]) -> str:
    lines = [f"# Agentic coding benchmark: {model}", "", "Measured on this machine with AAI's real harness; hidden tests"
             " graded by AAI. Nothing estimated.", "",
             f"- Task success: {s['task_success_rate'] * 100:.0f} % of {s['ran']} tasks ({s['skipped']} skipped)",
             f"- Compile success: {s['compile_success_rate'] * 100:.0f} %",
             f"- False completion claims: {s['false_completion_claims']}",
             f"- Tool error rate: {s['tool_error_rate'] * 100:.0f} %",
             f"- Security findings in changed code: {s['security_findings']}",
             f"- Total time: {s['total_seconds']} s; mean generation speed {s['mean_tokens_per_second']} tokens/s;"
             f" peak model-server RAM {s['peak_server_rss_mb']} MB",
             f"- Limits: {s.get('max_steps')} agent steps and {s.get('task_time_limit_s')} s per task", "",
             "| Task | Category | Result | Claimed done | Compiles | Steps | Tool errors | LLM calls | Tokens in/out | Time s |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        if r["status"] == "skipped":
            lines.append(f"| {r['task']} | {r['category']} | skipped ({r['detail']}) | | | | | | | |")
            continue
        res = r["status"] + (f" (mutation {r['mutation_score']})" if r.get("mutation_score") is not None else "")
        res += " (time limit)" if r.get("timed_out") else ""
        lines.append(f"| {r['task']} | {r['category']} | {res} | {'yes' if r['claimed_done'] else 'no'}"
                     f"{' (FALSE)' if r['false_completion_claim'] else ''} | {r['compiles']} | {r['steps']} |"
                     f" {r['tool_errors']}/{r['tool_calls']} | {r['llm_calls']} | {r['prompt_tokens']}/{r['completion_tokens']} |"
                     f" {r['seconds']} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--kind", default="llama_cpp")
    ap.add_argument("--native-tools", action="store_true")
    ap.add_argument("--context", type=int, default=16384)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--tasks", default="")
    ap.add_argument("--server-pid", type=int)
    ap.add_argument("--max-steps", type=int, default=30)
    ap.add_argument("--task-timeout", type=int, default=1800)
    a = ap.parse_args(argv)
    res = run_suite(model=a.model, base_url=a.base_url, kind=a.kind, native_tools=a.native_tools, context=a.context,
                    out=a.out, only=[t for t in a.tasks.split(",") if t] or None, server_pid=a.server_pid,
                    max_steps=a.max_steps, task_timeout=a.task_timeout)
    print(json.dumps(res["summary"], indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
