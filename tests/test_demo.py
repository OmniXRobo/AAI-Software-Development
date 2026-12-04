"""Synthetic transport demonstration seed (spec 40)."""

from __future__ import annotations

import csv

import pytest

from aai.demo.transport import NAME, seed_transport_demo
from aai.orchestrator.engine import OrchestratorError


def test_transport_demo_seed(factory):
    f = factory
    out = seed_transport_demo(f, actor="admin")
    pid = out["project_id"]
    ws = f.orchestrator.workspace(pid)
    req = (ws / "docs/aai/REQUIREMENTS.md").read_text(encoding="utf-8")
    for word in ("Driver medical eligibility", "Duplicate trip prevention", "Record-level", "Procurement"):
        assert word in req
    drivers = list(csv.DictReader((ws / "docs/aai/demo_data/drivers.csv").open(encoding="utf-8")))
    assert len(drivers) == 30 and any(d["medical_expiry"] < "2026-12-01" for d in drivers)
    rules = f.knowledge.rules(pid)
    assert len(rules) == 12 and {r["status"] for r in rules} == {"draft"}  # a person approves them
    assert f.knowledge.dependency_order(pid, "trip_create")[:2] == ["depot", "route"]
    layer = f.maps.layers([pid])[0]
    assert layer["meta"]["features"] == 9 and "Synthetic" in layer["meta"]["attribution"]
    assert out["pipeline"] is None and not f.db.query("SELECT id FROM tasks WHERE project_id=?", (pid,))
    with pytest.raises(OrchestratorError, match="already exists"):
        seed_transport_demo(f, actor="admin")
    assert f.orchestrator.project(pid)["name"] == NAME


def test_transport_demo_cli_starts_pipeline(factory):
    f = factory
    out = seed_transport_demo(f, actor="admin", technology="Microsoft .NET 8", start_pipeline=True)
    row = f.db.one("SELECT status, request FROM pipelines WHERE id=?", (out["pipeline"],))
    assert row and "REQUIREMENTS.md" in row["request"]
