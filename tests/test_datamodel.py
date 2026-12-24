"""The data model: checks, documents, and scripts that are run on real databases (SQLite always; PostgreSQL and MySQL when a test
server is named). A migrated database must be the same as a new one."""

from __future__ import annotations

import copy
import os
import random
import re
import sqlite3

import pytest

from aai.engineering import datamodel as dm

V1 = {"entities": {
    "department": {"description": "Who pays", "fields": {"code": {"type": "text", "length": 10, "required": True, "unique": True},
                                                          "title": {"type": "text", "length": 100, "required": True}},
                   "access": {"create": ["administrator"], "read": ["*"], "update": ["administrator"], "delete": []}},
    "bus": {"description": "A vehicle", "fields": {"plate": {"type": "text", "length": 12, "required": True, "unique": True},
                                                    "seats": {"type": "integer", "min": 1, "max": 80, "required": True},
                                                    "active": {"type": "boolean", "required": True, "default": True}},
            "access": {"create": ["operations"], "read": ["*"], "update": ["operations"]}},
    "booking": {"description": "A trip", "fields": {
        "department": {"type": "reference", "to": "department", "required": True},
        "bus": {"type": "reference", "to": "bus", "on_delete": "set_null"},
        "parent": {"type": "reference", "to": "booking", "on_delete": "restrict"},
        "starts_at": {"type": "datetime", "required": True, "min": "2020-01-01T00:00"},
        "trip_day": {"type": "date"}, "people": {"type": "integer", "min": 1},
        "price": {"type": "decimal", "precision": 10, "scale": 2, "min": 0, "default": "0.5"},
        "state": {"type": "text", "length": 20, "values": ["draft", "it's ok", "موافق"], "default": "draft", "required": True},
        "note": {"type": "text"}, "phone": {"type": "text", "length": 20, "personal": True}},
        "unique": [["bus", "starts_at"]], "indexes": [["starts_at", "state"]],
        "access": {"create": ["employee"], "read": ["employee", "operations"], "update": ["operations"], "delete": []}}}}

V2 = copy.deepcopy(V1)
V2["entities"]["trip"] = {**V2["entities"].pop("booking"), "was": "booking"}
_trip = V2["entities"]["trip"]["fields"]
_trip["parent"]["to"] = "trip"
_trip["passengers"] = {**_trip.pop("people"), "was": "people", "max": 80, "required": True}
_trip["phone"]["length"] = 15
_trip["trip_day"]["type"] = "datetime"
_trip["price"].update(precision=12, default="1", max=5000)
_trip["urgent"] = {"type": "boolean", "default": False, "required": True}
del _trip["note"]
V2["entities"]["bus"]["fields"]["seats"]["type"] = "decimal"
V2["entities"]["driver"] = {"fields": {"name": {"type": "text", "length": 50}, "bus": {"type": "reference", "to": "bus", "unique": True}}}
V2["entities"]["trip"]["indexes"] = [["state"], ["passengers", "starts_at"]]


class Server:
    """One empty database, with the same few calls for each engine."""

    def run(self, statements):
        for s in statements:
            try:
                self.do(s)
            except Exception as e:
                raise AssertionError(f"{e}\n{s}") from e

    def clean(self): ...


class Sqlite(Server):
    dialect = "sqlite"

    def __init__(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.db.execute("PRAGMA foreign_keys=ON")

    def do(self, sql):
        rows = self.db.execute(sql).fetchall()
        assert "foreign_key_check" not in sql or not rows, rows
        return rows

    def shape(self):
        return sorted((n, re.sub(r"\s+", " ", (s or "").replace('"', ""))) for n, s in self.do("SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))


class Postgres(Server):
    dialect = "postgresql"

    def __init__(self):
        import psycopg
        host, port, base, user, password = os.environ["AAI_TEST_PG"].split(":")
        self.db = psycopg.connect(host=host, port=port, dbname=base, user=user, password=password, autocommit=True)
        self.do("DROP SCHEMA IF EXISTS aai_model CASCADE")
        self.do("CREATE SCHEMA aai_model")
        self.do("SET search_path TO aai_model")

    def do(self, sql):
        cur = self.db.execute(sql)
        return cur.fetchall() if cur.description else []

    def shape(self):
        # PostgreSQL 18 also lists NOT NULL (type n) with a name of its own that a renamed table keeps; is_nullable compares it.
        return [sorted(self.do("SELECT table_name, column_name, data_type, is_nullable, column_default, character_maximum_length, numeric_precision,"
                               " numeric_scale FROM information_schema.columns WHERE table_schema='aai_model'")),
                sorted(self.do("SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE contype NOT IN ('p', 'n') AND"
                               " connamespace='aai_model'::regnamespace")),
                sorted(self.do("SELECT tablename, indexdef FROM pg_indexes WHERE schemaname='aai_model' AND indexname NOT LIKE '%_pkey'"))]

    def clean(self):
        self.do("DROP SCHEMA aai_model CASCADE")
        self.db.close()


class Mysql(Server):
    dialect = "mysql"

    def __init__(self):
        import pymysql
        host, port, user, password = os.environ["AAI_TEST_MYSQL"].split(":")
        self.db = pymysql.connect(host=host, port=int(port), user=user, password=password, autocommit=True, charset="utf8mb4")
        self.do("DROP DATABASE IF EXISTS aai_model")
        self.do("CREATE DATABASE aai_model")
        self.do("USE aai_model")

    def do(self, sql):
        with self.db.cursor() as c:
            c.execute(sql)
            return list(c.fetchall())

    def shape(self):
        where = "WHERE table_schema='aai_model'"
        return [sorted(self.do(f"SELECT table_name, column_name, column_type, is_nullable, column_default FROM information_schema.columns {where}"), key=str),
                sorted(self.do("SELECT constraint_name, check_clause FROM information_schema.check_constraints WHERE constraint_schema='aai_model'")),
                sorted(self.do(f"SELECT table_name, index_name, seq_in_index, column_name, non_unique FROM information_schema.statistics {where}")),
                sorted(self.do("SELECT constraint_name, table_name, referenced_table_name, delete_rule FROM information_schema.referential_constraints"
                               " WHERE constraint_schema='aai_model'"))]

    def clean(self):
        self.do("DROP DATABASE aai_model")
        self.db.close()


@pytest.fixture(params=[Sqlite, pytest.param(Postgres, marks=pytest.mark.skipif(not os.environ.get("AAI_TEST_PG"), reason="no PostgreSQL named")),
                        pytest.param(Mysql, marks=pytest.mark.skipif(not os.environ.get("AAI_TEST_MYSQL"), reason="no MySQL named"))])
def server(request):
    s = request.param()
    yield s
    s.clean()


def fill(s):
    s.run(["INSERT INTO department (code, title) VALUES ('IT', 'Computers')", "INSERT INTO bus (plate, seats) VALUES ('A 1', 50)",
           "INSERT INTO booking (department, bus, starts_at, trip_day, people, phone, note) VALUES (1, 1, '2026-06-15 09:00:00', '2026-06-15', 30, '050 1', 'gone')",
           "INSERT INTO booking (department, parent, starts_at, people, state) VALUES (1, 1, '2026-06-16 09:00:00', 1, 'it''s ok')"])


def test_the_example_is_valid_and_proven():
    assert dm.problems(V1) == dm.problems(V2) == []
    proof = dm.prove(V1)
    assert proof["ok"] and proof["attempts"] > 20, proof


def test_the_proof_finds_a_schema_that_accepts_too_much(monkeypatch):
    monkeypatch.setattr(dm, "_check", lambda *a: "")
    assert any("accepts" in p for p in dm.prove(V1)["problems"])


@pytest.mark.parametrize("change, words", [
    (lambda e: e.update(order=e.pop("bus")), "reserved word"),
    (lambda e: e["bus"]["fields"].update(id={"type": "integer"}), "gets id by itself"),
    (lambda e: e["bus"]["fields"].update(Seats={"type": "integer"}), "small letters"),
    (lambda e: e["bus"]["fields"]["seats"].update(min=90), "larger than max"),
    (lambda e: e["booking"]["fields"]["bus"].update(to="car"), "not an entity"),
    (lambda e: e["booking"]["fields"]["bus"].update(required=True), "cannot be emptied"),
    (lambda e: e["booking"]["fields"]["state"].update(default="lost"), "not one of the values"),
    (lambda e: e["booking"]["fields"]["note"].update(unique=True), "long text"),
    (lambda e: e["booking"]["unique"].append(["speed"]), "not a field"),
    (lambda e: e["bus"]["fields"]["plate"].update(default="x'); DROP TABLE bus;--\n"), "not a valid text"),
    (lambda e: e["bus"].update(access={"drive": ["x"]}), "give lists of roles"),
])
def test_a_wrong_model_is_explained(change, words):
    model = copy.deepcopy(V1)
    change(model["entities"])
    assert any(words in p for p in dm.problems(model)), dm.problems(model)


def test_documents():
    rows = {(r["entity"], r["field"]): r for r in dm.dictionary(V1)}
    assert rows["booking", "bus"]["type"] == "-> bus" and "unique together: bus, starts_at" in rows["booking", "bus"]["rules"]
    assert dm.access_matrix(V1)["rows"]["operations"] == {"department": "R", "bus": "CRU", "booking": "RU"}
    checks = [(r["field"], r["check"], r["refuse"]) for r in dm.validation_matrix(V1) if r["entity"] == "bus"]
    assert ("seats", "at least 1", "0") in checks and ("seats", "at most 80", "81") in checks
    assert "department ||--o{ booking : department" in dm.diagram(V1) and "bus |o--o{ booking : bus" in dm.diagram(V1)


def test_advice():
    model = copy.deepcopy(V1)
    model["entities"]["booking"]["fields"] |= {"bus_plate": {"type": "text"}, "stop1": {"type": "text"}, "stop2": {"type": "text"}}
    model["entities"]["booking"]["access"]["read"] = ["*"]
    said = {a["where"]: a["advice"] for a in dm.advice(model)}
    assert "Repeats bus.plate" in said["booking.bus_plate"] and "numbered" in said["booking.stop"] and "Personal data" in said["booking.phone"]


def test_scripts_make_and_remove_the_database(server):
    s = server
    s.run(dm.create(V1, s.dialect))
    fill(s)
    for bad in ("INSERT INTO bus (plate, seats) VALUES ('B', 81)", "INSERT INTO bus (plate, seats) VALUES ('A 1', 3)",
                "INSERT INTO booking (department, starts_at) VALUES (99, '2026-01-01 00:00:00')",
                "INSERT INTO booking (department, starts_at, state) VALUES (1, '2026-01-01 00:00:00', 'lost')",
                "INSERT INTO booking (department, bus, starts_at) VALUES (1, 1, '2026-06-15 09:00:00')", "DELETE FROM department"):
        with pytest.raises(Exception, match="(?i)constraint|duplicate"):
            s.do(bad)
    s.do("DELETE FROM bus")
    assert s.do("SELECT bus FROM booking WHERE id=1")[0][0] is None
    empty = type(s).shape(s)
    s.run(dm.drop(V1, s.dialect))
    assert empty and not any(x for x in (s.shape() if s.dialect != "sqlite" else [s.shape()]))


def new_shape(s, model):
    s.run(dm.create(model, s.dialect))
    shape = s.shape()
    s.run(dm.drop(model, s.dialect))
    return shape


def same(got, expected, dialect):
    """SQLite keeps the text of the statement, so the order of the fields differs after ADD COLUMN; the others are compared as they are."""
    assert got == expected


def test_a_migration_keeps_the_records_and_gives_the_same_database(server):
    s = server
    wanted, first = new_shape(s, V2), new_shape(s, V1)
    s.run(dm.create(V1, s.dialect))
    fill(s)
    plan = dm.migration(V1, V2, s.dialect)
    assert not plan["blocked"] and plan["loses"] == ["Field booking.note"]
    assert [s.do(c["sql"])[0][0] for c in plan["checks"]] == [0] * len(plan["checks"]) and len(plan["checks"]) >= 3
    s.run(plan["statements"])
    same(s.shape(), wanted, s.dialect)
    rows = s.do("SELECT department, bus, parent, passengers, phone, state FROM trip ORDER BY id")
    assert [tuple(r) for r in rows] == [(1, 1, None, 30, "050 1", "draft"), (1, None, 1, 1, None, "it's ok")]
    assert str(s.do("SELECT trip_day FROM trip WHERE id=1")[0][0]) == "2026-06-15 00:00:00"
    # Back again: everything but the removed field. day was a date and is now a time, which AAI does not turn back by itself.
    assert any("trip" in b or "booking" in b for b in dm.undo(V1, V2, s.dialect)["blocked"])
    v3 = copy.deepcopy(V2)
    v3["entities"]["trip"]["fields"]["colour"] = {"type": "text", "length": 9, "default": "red", "required": True}
    v3["entities"]["trip"]["fields"]["people"] = {**v3["entities"]["trip"]["fields"].pop("passengers"), "was": "passengers"}
    v3["entities"]["trip"]["indexes"] = [["people"]]
    v3["entities"]["trip"].pop("was")
    s.run(dm.migration(V2, v3, s.dialect)["statements"])
    assert s.do("SELECT colour, people FROM trip WHERE id=1")[0] == ("red", 30)
    s.run(dm.undo(V2, v3, s.dialect)["statements"])
    same(s.shape(), wanted, s.dialect)
    assert s.do("SELECT passengers FROM trip WHERE id=1")[0][0] == 30
    s.run(dm.drop(V2, s.dialect))
    assert first


def test_the_checks_find_records_that_do_not_fit(server):
    s = server
    s.run(dm.create(V1, s.dialect))
    fill(s)
    s.run(["INSERT INTO booking (department, starts_at, people, phone, price) VALUES (1, '2026-06-17 09:00:00', 99, '0123456789 0123456', 6000)",
           "INSERT INTO booking (department, starts_at) VALUES (1, '2026-06-18 09:00:00')"])
    found = {c["why"]: s.do(c["sql"])[0][0] for c in dm.migration(V1, V2, s.dialect)["checks"]}
    assert sorted(found.values()) == [1, 1, 1, 1], found
    s.run(dm.drop(V1, s.dialect))


def test_risky_changes_are_not_made():
    model = copy.deepcopy(V1)
    f = model["entities"]["booking"]["fields"]
    f["people"]["type"], f["owner"] = "date", {"type": "text", "length": 9, "required": True}
    f["people"].pop("min")
    f["bus"]["to"] = "department"
    plan = dm.migration(V1, model, "postgresql")
    assert len(plan["blocked"]) == 3 and not plan["statements"]


def _random_model(pick):
    names = pick.sample(["alpha", "beta", "gamma", "delta"], pick.randint(1, 4))
    out = {}
    for n in names:
        fields = {}
        for f in pick.sample(["f_a", "f_b", "f_c", "f_d", "f_e", "f_f"], pick.randint(1, 6)):
            kind = {"f_a": "integer", "f_b": "text", "f_c": "date", "f_d": "reference", "f_e": "boolean", "f_f": "decimal"}[f]
            s = {"type": kind, "unique": pick.random() < .2, "required": pick.random() < .4}
            if kind == "reference":
                s |= {"to": pick.choice(names), "unique": False, "required": False, "on_delete": pick.choice(["restrict", "cascade", "set_null"])}
            else:
                s["default"] = {"integer": pick.choice([5, 6]), "text": pick.choice(["a", "b"]), "date": "2026-01-01", "boolean": True, "decimal": "1.5"}[kind]
            if kind == "text":
                s |= {"length": pick.choice([10, 20]), **({"values": ["a", "b"]} if pick.random() < .4 else {})}
            if kind in ("integer", "decimal") and pick.random() < .5:
                s["min"] = pick.choice([0, 1])
            fields[f] = s
        groups = [pick.sample(list(fields), min(2, len(fields)))] if pick.random() < .6 else []
        out[n] = {"fields": fields, pick.choice(["unique", "indexes"]): groups}
    return {"entities": out}


def test_any_change_gives_the_same_database_as_a_new_one(server):
    s, done = server, 0
    for seed in range(400 if s.dialect == "sqlite" else 60):
        pick = random.Random(seed)
        a, b = _random_model(pick), _random_model(pick)
        assert dm.problems(a) == dm.problems(b) == []
        plan = dm.migration(a, b, s.dialect)
        if plan["blocked"]:  # a reference that points to another table
            continue
        wanted = new_shape(s, b)
        s.run(dm.create(a, s.dialect))
        s.run(plan["statements"])
        same(s.shape(), wanted, s.dialect)
        s.run(dm.drop(b, s.dialect))
        done += 1
    assert done > 20


def test_every_dialect_gives_a_script():
    for d in dm.DIALECTS:
        text = dm.script(dm.create(V1, d), d, "New database")
        assert text.count("CREATE TABLE") == 3 and ("never run" in text) == (d not in dm.EXECUTED)
        assert dm.migration(V1, V2, d)["statements"]
        names = re.findall(r"\b(?:fk|uq|ck|ix|df)_\w+", text)
        assert max(map(len, names)) <= 30
