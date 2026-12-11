"""The agentic benchmark's tasks are solvable and its hidden tests are right: reference solutions pass, the
unchanged starting code fails. (Model runs themselves are recorded in docs/verification/benchmarks/.)"""

import shutil
from pathlib import Path

import pytest

from aai import kits
from aai.llm import agentic_bench as ab

pytest.importorskip("fastapi")

REF = {
    "py_fix_import": {"app/pricing.py": "from app.util import round_2\n\ndef total(items):\n"
                      "    return round_2(sum(i['price'] * i['qty'] for i in items))\n"},
    "py_auth_rbac": {"main.py": ab.APP_FASTAPI.replace(
        '''def approve_trip(tid: int):
    # TODO: only approvers may approve, and nobody may approve a trip they created
    trip = TRIPS.get(tid)
    if trip is None:
        raise HTTPException(404, "No such trip")''',
        '''def approve_trip(tid: int, user=Depends(sec.require("trip.approve"))):
    trip = TRIPS.get(tid)
    if trip is None:
        raise HTTPException(404, "No such trip")
    sec.policy.check_not_creator(user, trip["created_by"], "approve")''')},
    "py_cascading": {"main.py": ab.CASCADE_APP + '''

@app.get("/api/stops")
def stops(route_id: int):
    if route_id not in ROUTES:
        raise HTTPException(404, "Unknown route")
    return [s for s in STOPS if s["route_id"] == route_id]


@app.post("/api/bookings", status_code=201)
def book(body: dict):
    if not any(s["id"] == body.get("stop_id") and s["route_id"] == body.get("route_id") for s in STOPS):
        raise HTTPException(400, "The stop is not on this route")
    BOOKINGS.append({"route_id": body["route_id"], "stop_id": body["stop_id"]})
    return BOOKINGS[-1]
'''},
    "py_business_rules": {"fleet/assign.py": '''from .models import Bus, Driver


def can_assign(driver: Driver, bus: Bus, trip_date: str, passengers: int) -> tuple[bool, str]:
    if bus.in_maintenance:
        return False, "bus in maintenance"
    if bus.seats < passengers:
        return False, "not enough seats"
    if driver.licence_class != "D":
        return False, "wrong licence"
    if driver.medical_valid_until < trip_date:
        return False, "medical expired"
    if driver.hours_last_24 > 10:
        return False, "rest required"
    return True, "ok"
'''},
    "py_sql_injection": {"repo.py": '''import sqlite3


def connect(path=":memory:"):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS drivers (id INTEGER PRIMARY KEY, name TEXT, depot TEXT)")
    return db


def add_driver(db, name, depot):
    db.execute("INSERT INTO drivers (name, depot) VALUES (?, ?)", (name, depot))
    db.commit()


def find_by_depot(db, depot):
    return db.execute("SELECT name FROM drivers WHERE depot = ? ORDER BY name", (depot,)).fetchall()
'''},
    "py_test_generation": {"tests/test_fare.py": '''import pytest
from fare import fare

def test_day(): assert fare(10) == 17.0
def test_zero(): assert fare(0) == 5.0
def test_night(): assert fare(10, night=True) == 21.25
def test_senior(): assert fare(10, senior=True) == 8.5
def test_round(): assert fare(3.33) == 9.0
def test_round2(): assert fare(1.01) == 6.21
def test_negative():
    with pytest.raises(ValueError):
        fare(-0.5)
'''},
    "php_rule": {"src/Discount.php": '''<?php
function group_price(float $price, int $passengers, bool $school): float {
    $d = $passengers >= 30 ? 20 : ($passengers >= 10 ? 10 : 0);
    if ($school) { $d += 5; }
    return round($price * (100 - min($d, 25)) / 100, 2);
}
'''},
    "java_fix": {"src/TripService.java": ab.JAVA_FILES["src/TripService.java"].replace("seats)\n", "seats);\n")
                 .replace("t.destination() == d", "t.destination().equals(d)")},
}


def _ws(tmp_path: Path, task: dict, files: dict | None) -> Path:
    ws = tmp_path / task["id"]
    for rel, content in {**task["files"], **(files or {})}.items():
        (ws / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws / rel).write_text(content)
    if task.get("kit"):
        kits.install(ws, "python")
    return ws


@pytest.mark.parametrize("task", ab.TASKS, ids=[t["id"] for t in ab.TASKS])
def test_reference_passes_and_start_fails(tmp_path, task):
    if task.get("needs") and not shutil.which(task["needs"]):
        pytest.skip(f"{task['needs']} not installed")
    assert ab.grade(task, _ws(tmp_path / "ref", task, REF[task["id"]]))["success"], task["id"]
    assert not ab.grade(task, _ws(tmp_path / "start", task, None))["success"], task["id"]
