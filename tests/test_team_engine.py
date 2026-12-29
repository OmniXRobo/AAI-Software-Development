"""The AI team from the request to the main branch, with real Git, builds, reviews and merges."""

from __future__ import annotations

import pytest

from tests.team_crew import Crew


@pytest.fixture
def crew(factory):
    return Crew(factory)


def test_a_team_delivers_a_project_to_the_main_branch(crew):
    crew.start("BA-01", "ARCH-01", "DEV-01", "DEV-02", "TEST-01", "QA-01", "OPS-01", "DOC-01")
    team = crew.go()
    assert team["status"] == "completed", team["message"]
    root = crew.f.orchestrator.workspace(crew.pid)
    for f in ("docs/aai/REQUIREMENTS.md", "docs/architecture/API_CONTRACTS.md", "shop/products.py", "shop/orders.py", "tests/test_accept_products.py", "docs/deployment/DEPLOYMENT_GUIDE.md",
              "docs/aai/USER_MANUAL.md"):
        assert (root / f).is_file(), f
    tasks = crew.e.tasks(crew.tid)
    assert {t["status"] for t in tasks} == {"completed"}
    assert max(crew.at_once) >= 2  # the two modules were worked on side by side
    owners = {t["data"]["ref"]: t["member_id"] for t in tasks}
    assert owners["dev:products"] != owners["dev:orders"]
    for m in crew.f.db.query("SELECT * FROM team_merges"):  # nobody accepted work of their own
        assert m["status"] in ("merged", "closed")
        assert m["reviewed_by"] and m["reviewed_by"] != crew.e.code(m["member_id"])
    authors = crew.repo().git(root, "log", "--format=%an").stdout.split("\n")
    assert {"BA-01", "DEV-01", "DEV-02", "TEST-01"} <= set(authors)
