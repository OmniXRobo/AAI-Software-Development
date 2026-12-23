"""Run with: python -m pytest -q"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.update(APP_ENV="test", APP_DATA=tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from app import items  # noqa: E402
from app.database import connect, migrate  # noqa: E402
from app.main import app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(autouse=True)
def clean():
    with connect() as db:
        db.execute("DELETE FROM items")


def client(user=None):
    c = TestClient(app)
    if user:
        assert c.post("/auth/login", json={"username": user, "password": f"{user}-test-1"}).status_code == 200
    return c


def test_add_change_find_and_delete():
    c = client("erin")
    item = c.post("/api/items", json={"code": "A1", "name": "First"}).json()
    assert c.put(f"/api/items/{item['id']}", json={"code": "A1", "name": "Changed", "status": "inactive"}).status_code == 200
    assert [i["name"] for i in c.get("/api/items?q=chan").json()] == ["Changed"]
    assert c.delete(f"/api/items/{item['id']}").status_code == 204 and c.get("/api/items").json() == []


@pytest.mark.parametrize("data", [None, {}, {"code": "A" * 21, "name": "x"}, {"code": "A", "name": ""},
                                  {"code": "A", "name": "x", "status": "lost"}])
def test_wrong_values_are_refused(data):
    assert client("erin").post("/api/items", json=data).status_code == 400


def test_a_code_is_used_once_and_missing_items_are_reported():
    c = client("erin")
    assert c.post("/api/items", json={"code": "A1", "name": "x"}).status_code == 201
    assert c.post("/api/items", json={"code": "A1", "name": "y"}).status_code == 409
    assert c.put("/api/items/999", json={"code": "B", "name": "x"}).status_code == 404


def test_roles():
    assert client().get("/api/items").status_code == 401
    v = client("victor")
    assert v.get("/api/items").status_code == 200 and v.post("/api/items", json={"code": "A", "name": "x"}).status_code == 403


def test_search_treats_special_characters_as_text():
    items.save({"code": "P1", "name": "100% cotton"})
    items.save({"code": "P2", "name": "wool"})
    assert [i["code"] for i in items.search("%")] == ["P1"] and items.search("' OR 1=1 --") == []


def test_the_database_changes_run_once():
    migrate()
    migrate()
