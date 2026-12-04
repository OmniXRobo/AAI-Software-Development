"""Enterprise transport demonstration (spec 40), seeded from synthetic data only.

``seed_transport_demo`` prepares everything the AAI agents need to build the demonstration application:

* a project with a requirements document covering drivers, buses, maintenance, spare parts, inventory,
  warehouses, procurement, trips, approvals, reports and maps, and the access, approval and integration rules;
* business rules (as drafts, for the business analyst to approve) and a data matrix with cascading dropdowns;
* synthetic CSV data (drivers, buses, spare parts, warehouses) in the project workspace;
* an offline map layer with depots, warehouses, workshops and a trip route, attributed as synthetic data;
* optionally, the enterprise delivery pipeline, which the agents then execute with the local model.

Nothing here pretends agents have done work: the application itself is produced only by a real pipeline run, and
the stand-up meeting for the project uses that run's recorded history. No organisational records are used.
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any

NAME = "Transport Demo"

REQUIREMENTS = """# Transport management demonstration (synthetic)

All data in this project is synthetic and generated for demonstration. It contains no organisational records.

## Modules

1. Transport management dashboard: trips today, buses in service, drivers on duty, open maintenance.
2. Driver profiles: employee number, name (English and Arabic), depot, licence class, licence expiry.
3. Driver qualifications: bus classes the driver may drive (standard, articulated, double deck, coach).
4. Driver examinations: theory and practical exams, score, examiner, date; a pass mark of 75.
5. Driver medical eligibility: medical certificate with expiry; drivers with an expired certificate are ineligible.
6. Driver working hours: daily and weekly driving hours from recorded trips.
7. Driver rankings: score from punctuality, incidents and passenger feedback, per depot and month.
8. Bus profiles: fleet number, plate, class, depot, capacity, status (in service, maintenance, retired).
9. Bus configuration: seats, wheelchair spaces, CCTV, fare equipment.
10. Bus maintenance: scheduled (by kilometres or days) and corrective work orders, workshop, parts used.
11. Spare parts: part number, description, compatible bus classes, unit cost.
12. Inventory: stock per warehouse, minimum level, reservations for work orders.
13. Warehouses: code, name, depot, location.
14. Procurement: purchase requests when stock falls below the minimum, quotations, purchase orders.
15. Trip creation: route, bus, driver, planned departure and arrival.
16. Trip approvals: depot supervisor, then operations manager for trips over 200 km or with a coach.
17. Trip recording: actual departure, arrival, kilometres, incidents.
18. Reports: trips by status, driver hours, maintenance due, stock below minimum; PDF, Excel, Arabic and English.
19. Offline maps: depots, warehouses, workshops and trip routes from the imported layer "Transport demo network".

## Business rules (see the Business Rules page; each is a draft until the business analyst approves it)

- BR-DRV-01 A driver may be assigned only if their medical certificate is valid on the trip date.
- BR-DRV-02 A driver may be assigned only to a bus class listed in their qualifications.
- BR-DRV-03 A driver must have passed the practical exam (score 75 or above) for the bus class.
- BR-DRV-04 Driving time may not exceed 9 hours a day or 56 hours a week including the planned trip.
- BR-BUS-01 A bus in maintenance or retired cannot be assigned to a trip.
- BR-BUS-02 A bus whose scheduled maintenance is overdue by kilometres or days cannot be assigned.
- BR-TRP-01 Duplicate trip prevention: the same route, bus and departure time cannot be planned twice.
- BR-TRP-02 Concurrent assignment prevention: a bus or driver cannot be on two trips whose times overlap.
- BR-TRP-03 Trips over 200 km or using a coach need a second approval by the operations manager.
- BR-TRP-04 Approving a trip over 200 km requires additional authentication (re-entering the password).
- BR-INV-01 Issuing a part reduces stock; stock below the minimum creates a purchase request.
- BR-PRC-01 Purchase orders above AED 50,000 need finance approval.

## Access

- Groups: depot_supervisor, operations_manager, maintenance_planner, storekeeper, procurement_officer, viewer.
- Screen-level: each group sees only its screens (for example storekeepers do not see driver medical data).
- Record-level: depot supervisors see drivers, buses and trips of their own depot only.

## Integration

- API: a REST API for trips (create, approve, record) with OpenAPI documentation.
- Message-based: a TripApproved and a StockBelowMinimum event are published to a local queue (a database outbox
  table polled by a worker, so the demonstration needs no message broker).
- Separate schemas: fleet (drivers, buses), operations (trips), and stores (parts, inventory, procurement).

## Quality

- Unit tests for every business rule above, API tests, and UI tests with stable element identifiers.
- Security testing of the API (authorisation per group and depot, input validation).
- Bilingual UI (Arabic right-to-left and English), voice commands such as "show trips waiting for approval".
"""

RULES: list[tuple[str, str, str, dict[str, Any]]] = [
    ("BR-DRV-01", "Valid medical certificate", "Driver medical certificate must be valid on the trip date.",
     {"entity": "trip", "field": "driver", "condition": "driver.medical_expiry >= trip.departure_date"}),
    ("BR-DRV-02", "Qualified for bus class", "Driver qualifications must include the bus class.",
     {"entity": "trip", "field": "driver", "condition": "bus.class in driver.qualified_classes"}),
    ("BR-DRV-03", "Practical exam passed", "Practical exam score of 75 or above for the bus class.",
     {"entity": "trip", "field": "driver", "condition": "exam(driver, bus.class, 'practical').score >= 75"}),
    ("BR-DRV-04", "Working hours limit", "At most 9 driving hours a day and 56 a week including the trip.",
     {"entity": "trip", "field": "driver", "condition": "day_hours + trip_hours <= 9 and week_hours + trip_hours <= 56"}),
    ("BR-BUS-01", "Bus available", "Buses in maintenance or retired cannot be assigned.",
     {"entity": "trip", "field": "bus", "condition": "bus.status == 'in_service'"}),
    ("BR-BUS-02", "Maintenance not overdue", "Overdue scheduled maintenance blocks assignment.",
     {"entity": "trip", "field": "bus", "condition": "not maintenance_overdue(bus, trip.departure_date)"}),
    ("BR-TRP-01", "Duplicate trip prevention", "Same route, bus and departure cannot be planned twice.",
     {"entity": "trip", "unique": ["route", "bus", "departure"]}),
    ("BR-TRP-02", "Concurrent assignment prevention", "A bus or driver cannot be on overlapping trips.",
     {"entity": "trip", "condition": "no overlap of [departure, arrival] for the same bus or driver"}),
    ("BR-TRP-03", "Second approval for long or coach trips", "Over 200 km or coach: operations manager approves.",
     {"entity": "trip", "approvals": ["depot_supervisor", "operations_manager if km > 200 or bus.class == 'coach'"]}),
    ("BR-TRP-04", "Additional authentication", "Approving a trip over 200 km requires re-entering the password.",
     {"entity": "trip", "action": "approve", "step_up": "km > 200"}),
    ("BR-INV-01", "Reorder on minimum", "Stock below minimum creates a purchase request.",
     {"entity": "inventory", "trigger": "on_issue", "condition": "qty < min_qty", "then": "create purchase_request"}),
    ("BR-PRC-01", "Finance approval threshold", "Purchase orders above AED 50,000 need finance approval.",
     {"entity": "purchase_order", "approvals": ["procurement_officer", "finance if total > 50000"]}),
]

# screen, field, parent fields (cascading dropdowns), body
MATRIX: list[tuple[str, str, list[str], dict[str, Any]]] = [
    ("trip_create", "depot", [], {"type": "dropdown", "source": "fleet.depots", "required": True,
                                  "access": "depot supervisors see only their depot"}),
    ("trip_create", "route", ["depot"], {"type": "dropdown", "source": "operations.routes WHERE depot = :depot"}),
    ("trip_create", "departure", ["route"], {"type": "datetime", "required": True}),
    ("trip_create", "bus", ["depot", "departure"], {"type": "dropdown",
                                                    "source": "fleet.buses WHERE depot = :depot AND status = 'in_service'",
                                                    "rules": ["BR-BUS-01", "BR-BUS-02", "BR-TRP-02"]}),
    ("trip_create", "driver", ["depot", "bus", "departure"], {"type": "dropdown",
                                                              "source": "fleet.drivers WHERE depot = :depot",
                                                              "rules": ["BR-DRV-01", "BR-DRV-02", "BR-DRV-03",
                                                                        "BR-DRV-04", "BR-TRP-02"]}),
    ("work_order", "bus", [], {"type": "dropdown", "source": "fleet.buses"}),
    ("work_order", "part", ["bus"], {"type": "dropdown", "source": "stores.parts WHERE :bus.class IN compatible"}),
    ("work_order", "warehouse", ["part"], {"type": "dropdown", "source": "stores.inventory WHERE part = :part AND qty > 0"}),
]

DEPOTS = [("DXB-QZ", "Al Quoz depot", 55.2216, 25.1367), ("AUH-MS", "Mussafah depot", 54.4878, 24.3383),
          ("SHJ-IN", "Sharjah industrial depot", 55.4209, 25.3101)]
WAREHOUSES = [("WH-01", "Jebel Ali parts warehouse", 55.0272, 24.9857), ("WH-02", "Mussafah stores", 54.5050, 24.3500)]
WORKSHOPS = [("WS-01", "Al Quoz workshop", 55.2300, 25.1300), ("WS-02", "Mussafah workshop", 54.4950, 24.3420)]


def network_geojson() -> dict[str, Any]:
    """Synthetic network: approximate locations, for demonstration only."""
    feats: list[dict[str, Any]] = []
    for kind, rows in (("depot", DEPOTS), ("warehouse", WAREHOUSES), ("workshop", WORKSHOPS)):
        for code, name, lon, lat in rows:
            feats.append({"type": "Feature", "id": code, "geometry": {"type": "Point", "coordinates": [lon, lat]},
                          "properties": {"name": name, "kind": kind, "code": code}})
    feats.append({"type": "Feature", "id": "TRIP-0001", "geometry": {"type": "LineString", "coordinates": [
        [55.2216, 25.1367], [55.0272, 24.9857], [54.6500, 24.5600], [54.4878, 24.3383]]},
        "properties": {"name": "Al Quoz to Mussafah (synthetic trip)", "kind": "trip", "status": "planned",
                       "km": 140}})
    feats.append({"type": "Feature", "id": "TRIP-0002", "geometry": {"type": "LineString", "coordinates": [
        [55.4209, 25.3101], [55.2216, 25.1367]]},
        "properties": {"name": "Sharjah to Al Quoz (synthetic trip)", "kind": "trip", "status": "planned", "km": 30}})
    return {"type": "FeatureCollection", "features": feats}


def _csv(rows: list[list[Any]]) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    return buf.getvalue()


def synthetic_data() -> dict[str, str]:
    """Deterministic synthetic tables (no randomness, so a re-run gives the same data)."""
    classes = ["standard", "articulated", "double_deck", "coach"]
    first = ["Ahmed", "Fatima", "Rahul", "Maria", "Omar", "Aisha", "John", "Layla", "Yusuf", "Sara"]
    first_ar = ["أحمد", "فاطمة", "راهول", "ماريا", "عمر", "عائشة", "جون", "ليلى", "يوسف", "سارة"]
    drivers = [["employee_no", "name_en", "name_ar", "depot", "licence_class", "qualified_classes", "medical_expiry"]]
    for i in range(30):
        q = classes[: 1 + i % 4]
        drivers.append([f"D{1000 + i}", f"{first[i % 10]} Demo{i}", f"{first_ar[i % 10]} تجريبي{i}",
                        DEPOTS[i % 3][0], "heavy", "|".join(q),
                        f"2027-{1 + i % 12:02d}-15" if i % 7 else "2026-01-31"])  # every 7th: expired medical
    buses = [["fleet_no", "plate", "class", "depot", "capacity", "status", "km", "next_service_km"]]
    for i in range(24):
        c = classes[i % 4]
        buses.append([f"B{200 + i}", f"DEMO {5000 + i}", c, DEPOTS[i % 3][0], {"standard": 45, "articulated": 90,
                      "double_deck": 80, "coach": 50}[c], "maintenance" if i % 9 == 0 else "in_service",
                      100000 + i * 3500, 100000 + i * 3500 + (-500 if i % 11 == 0 else 8000)])
    parts = [["part_no", "description", "compatible_classes", "unit_cost_aed"],
             ["P-100", "Brake pad set", "standard|articulated|double_deck|coach", 420],
             ["P-101", "Air filter", "standard|articulated", 95], ["P-102", "Coach air conditioning compressor",
                                                                    "coach", 6800],
             ["P-103", "Tyre 295/80R22.5", "standard|articulated|double_deck|coach", 1450],
             ["P-104", "Fare validator", "standard|articulated|double_deck", 2300]]
    inventory = [["warehouse", "part_no", "qty", "min_qty"], ["WH-01", "P-100", 40, 20], ["WH-01", "P-101", 8, 10],
                 ["WH-01", "P-103", 60, 24], ["WH-02", "P-100", 12, 10], ["WH-02", "P-102", 1, 2],
                 ["WH-02", "P-104", 6, 4]]
    warehouses = [["code", "name", "lon", "lat"]] + [list(w) for w in WAREHOUSES]
    return {"drivers.csv": _csv(drivers), "buses.csv": _csv(buses), "spare_parts.csv": _csv(parts),
            "inventory.csv": _csv(inventory), "warehouses.csv": _csv(warehouses)}


PIPELINE_REQUEST = ("Build the transport management demonstration described in docs/aai/REQUIREMENTS.md, using the "
                    "synthetic data in docs/aai/demo_data and the business rules and data matrix of this project. "
                    "Implement every business rule with unit tests, the REST API, the outbox-based events, "
                    "group, screen and record-level access, bilingual screens, and PDF reports.")


def seed_transport_demo(f: Any, *, actor: str, technology: str = "Java 17", start_pipeline: bool = False) -> dict[str, Any]:
    """Create the demonstration project. Refuses if a project with the demo name already exists."""
    pid = f.orchestrator.create_project(name=NAME, description="Synthetic transport management demonstration",
                                        technology={"label": technology}, created_by=actor)
    ws = f.orchestrator.workspace(pid)
    docs = ws / "docs" / "aai"
    (docs / "demo_data").mkdir(parents=True, exist_ok=True)
    (docs / "REQUIREMENTS.md").write_text(REQUIREMENTS, encoding="utf-8")
    for name, text in synthetic_data().items():
        (docs / "demo_data" / name).write_text(text, encoding="utf-8")
    for key, name, desc, body in RULES:
        f.knowledge.upsert_rule(pid, key, name, desc, body=body, source="docs/aai/REQUIREMENTS.md",
                                created_by=actor)
    for screen, field, parents, body in MATRIX:
        f.knowledge.upsert_matrix_row(pid, screen, field, parents, body)
    layer = f.maps.import_geojson(name="Transport demo network", content=json.dumps(network_geojson()).encode(),
                                  attribution="Synthetic demonstration data (approximate locations), AAI",
                                  actor=actor, project_id=pid)
    f.knowledge.index(pid, ws)
    out: dict[str, Any] = {"project_id": pid, "workspace": str(ws), "rules": len(RULES), "matrix_fields": len(MATRIX),
                           "map_layer": layer["id"], "data_files": sorted(synthetic_data()), "pipeline": None}
    if start_pipeline:
        out["pipeline"] = f.pipelines.start(project_id=pid, request=PIPELINE_REQUEST, created_by=actor,
                                            title="Transport management demonstration")
    f.audit.record(actor=actor, action="demo.transport", project_id=pid, target=NAME,
                   details={"pipeline": out["pipeline"]})
    return out
