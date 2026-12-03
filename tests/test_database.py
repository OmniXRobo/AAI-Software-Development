"""Database connections for agents: SQL checks, read-only sessions, masking, limits, schema-only production
connections, audited writes, and an agent run. SQLite is tested everywhere; PostgreSQL runs when a local test
server is available (AAI_TEST_PG=host:port:db:user:password), otherwise those tests are skipped and say so."""

import json
import os
import sqlite3

import pytest

from aai.integrations.database import (DatabaseError, DbSession, check_read_query, check_write_statement,
                                       format_rows, validate_database)
from aai.integrations.database import tester as db_tester
from conftest import act


@pytest.mark.parametrize("sql", [
    "SELECT * FROM buses", "select plate, seats from buses where plate = 'DROP TABLE x; --'",
    "WITH t AS (SELECT 1 AS n) SELECT n FROM t", "SELECT REPLACE(plate, '-', '') AS p FROM buses;",
    "SELECT \"update\" FROM t", "SELECT 1 -- trailing comment; DELETE FROM x"])
def test_read_queries_allowed(sql):
    check_read_query(sql)


@pytest.mark.parametrize("sql,msg", [
    ("DELETE FROM buses", "Only SELECT"), ("SELECT 1; DROP TABLE buses", "one statement"),
    ("WITH d AS (DELETE FROM buses RETURNING *) SELECT * FROM d", "DELETE"),
    ("SELECT * INTO backup_buses FROM buses", "INTO"), ("SELECT * FROM buses FOR UPDATE", "UPDATE"),
    ("SELECT pg_sleep(100)", "PG_SLEEP"), ("SELECT * FROM OPENROWSET('SQLNCLI', 'x', 'y')", "OPENROWSET"),
    ("SELECT 1 /* x */; /* y */ UPDATE t SET a=1", "one statement"), ("SELECT 'unterminated", "Unterminated"),
    ("SELECT pg_read_file('/etc/passwd')", "PG_READ_FILE"), ("", "Empty")])
def test_read_queries_blocked(sql, msg):
    with pytest.raises(DatabaseError, match=msg):
        check_read_query(sql)


def test_write_statement_checks():
    assert check_write_statement("UPDATE buses SET seats = 40 WHERE id = 2") == "update"
    for bad in ("GRANT ALL ON buses TO public", "EXEC xp_cmdshell 'dir'", "UPDATE a SET b=1; DELETE FROM a",
                "SELECT * INTO OUTFILE '/tmp/x' FROM t"):
        with pytest.raises(DatabaseError):
            check_write_statement(bad)


def test_config_validation():
    c = validate_database({"engine": "sqlserver", "host": "db01", "database": "Fleet", "username": "ro"})
    assert c["port"] == 1433 and c["allow_data_read"] and not c["allow_write"]
    p = validate_database({"engine": "oracle", "host": "ora", "service_name": "FLEET", "username": "ro",
                           "environment": "production"})
    assert p["allow_data_read"] is False  # production: schema only by default
    with pytest.raises(DatabaseError, match="never allowed on a production"):
        validate_database({**p, "allow_write": True})
    for bad in ({"engine": "db2"}, {"engine": "mysql", "host": "x"}, {"engine": "sqlite"},
                {"engine": "postgresql", "host": "a b", "database": "d", "username": "u"}):
        with pytest.raises(DatabaseError):
            validate_database(bad)


@pytest.fixture
def fleet_db(tmp_path):
    path = tmp_path / "fleet.db"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE buses (id INTEGER PRIMARY KEY, plate TEXT NOT NULL, seats INTEGER);
        CREATE TABLE drivers (id INTEGER PRIMARY KEY, name TEXT, email TEXT, password_hash TEXT,
                              bus_id INTEGER REFERENCES buses(id));
        INSERT INTO buses (plate, seats) VALUES ('DXB-1001', 50), ('DXB-1002', 30), ('DXB-1003', 12);
        INSERT INTO drivers (name, email, password_hash, bus_id) VALUES ('Omar', 'omar@fleet.local', 'x1', 1),
                                                                         ('Sara', 'sara@fleet.local', 'x2', 2);
    """)
    db.commit()
    db.close()
    return path


def test_sqlite_session_is_read_only_limited_and_masked(fleet_db):
    cfg = validate_database({"engine": "sqlite", "path": str(fleet_db), "max_rows": 2, "mask_columns": ["*email*"]})
    s = DbSession(cfg, None)
    try:
        assert [t for t, _ in s.tables()] == ["buses", "drivers"]
        cols = {c["column"]: c for c in s.describe("drivers")}
        assert cols["id"]["primary_key"] and cols["bus_id"]["references"] == "buses.id"
        c, rows, more = s.run("SELECT name, email, password_hash FROM drivers ORDER BY id")
        text = format_rows(cfg, c, rows, more)
        assert "Omar" in text and "omar@fleet.local" not in text and "x1" not in text
        c, rows, more = s.run("SELECT * FROM buses")
        assert len(rows) == 2 and more
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            s.run("UPDATE buses SET seats = 1")  # even if the text check were bypassed, the session is read-only
    finally:
        s.close()
    ok, msg = db_tester(cfg, None)
    assert ok and "2 tables/views" in msg


def test_sqlite_timeout(fleet_db):
    cfg = validate_database({"engine": "sqlite", "path": str(fleet_db), "timeout_seconds": 1})
    s = DbSession(cfg, None)
    try:
        with pytest.raises(DatabaseError, match="exceeded 1 s"):
            s.run("WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT count(*) FROM r")
    finally:
        s.close()


def test_agent_reads_database_and_writes_only_when_allowed(factory, fake_server, fleet_db):
    o = factory.orchestrator
    pid = o.create_project(name="Fleet", created_by="admin", automation_mode="fully_automatic")
    cid = factory.connections.create(kind="database", name="fleet-test", project_id=pid, created_by="admin",
                                     config={"engine": "sqlite", "path": str(fleet_db)})
    status = factory.adapter_status()["database_connections"]
    assert status[0] is True
    fake_server.replies = [act("db_list_tables"), act("db_describe_table", table="buses"),
                           act("db_query", sql="SELECT plate, seats FROM buses WHERE seats > 20 ORDER BY plate"),
                           act("db_query", sql="DELETE FROM buses"),
                           act("db_execute", sql="UPDATE buses SET seats = 45 WHERE id = 1"),
                           act("finish", summary="2 buses have more than 20 seats")]
    tid = o.create_task(project_id=pid, title="Reconcile", agent_id="data_reconciliation", created_by="admin")
    assert o.run_once() == "succeeded"
    text = json.dumps([e["data"] for e in o.events(tid)])
    assert "buses (table)" in text and "plate TEXT NOT NULL" in text and "DXB-1001 | 50" in text
    assert "Only SELECT" in text and "is read-only for agents" in text
    assert sqlite3.connect(fleet_db).execute("SELECT seats FROM buses WHERE id=1").fetchone()[0] == 50
    factory.connections.update(cid, actor="admin", config={"engine": "sqlite", "path": str(fleet_db),
                                                           "allow_write": True})
    fake_server.replies = [act("db_execute", sql="UPDATE buses SET seats = 45 WHERE id = 1"),
                           act("finish", summary="updated")]
    o.create_task(project_id=pid, title="Fix seats", agent_id="data_reconciliation", created_by="admin")
    assert o.run_once() == "succeeded"
    assert sqlite3.connect(fleet_db).execute("SELECT seats FROM buses WHERE id=1").fetchone()[0] == 45
    acts = [(e["action"], e["result"]) for e in factory.audit.list(limit=100)]
    assert ("db.execute", "denied") in acts and ("db.execute", "ok") in acts and ("db.query", "ok") in acts


def test_production_connection_is_schema_only(factory, fake_server, fleet_db):
    o = factory.orchestrator
    pid = o.create_project(name="Prod", created_by="admin", automation_mode="fully_automatic")
    factory.connections.create(kind="database", name="fleet-prod", project_id=pid, created_by="admin",
                               config={"engine": "sqlite", "path": str(fleet_db), "environment": "production"})
    fake_server.replies = [act("db_describe_table", table="drivers"), act("db_query", sql="SELECT * FROM drivers"),
                           act("finish", summary="schema only")]
    tid = o.create_task(project_id=pid, title="Look", agent_id="data_reconciliation", created_by="admin")
    assert o.run_once() == "succeeded"
    text = json.dumps([e["data"] for e in o.events(tid)])
    assert "password_hash" in text and "allows schema only" in text and "omar@" not in text


PG = os.environ.get("AAI_TEST_PG")


@pytest.mark.skipif(not PG, reason="no PostgreSQL test server (set AAI_TEST_PG=host:port:db:user:password)")
def test_postgresql_read_only_session():
    host, port, db, user, pw = PG.split(":", 4)
    cfg = validate_database({"engine": "postgresql", "host": host, "port": int(port), "database": db,
                             "username": user, "timeout_seconds": 2})
    s = DbSession(cfg, pw)
    try:
        assert "public.buses" in [t for t, _ in s.tables()]
        cols = {c["column"]: c for c in s.describe("public.buses")}
        assert cols["id"]["primary_key"] and not cols["plate"]["nullable"]
        _, rows, _ = s.run("SELECT plate FROM buses ORDER BY id")
        assert rows[0][0] == "DXB-1001"
        with pytest.raises(Exception, match="read-only transaction"):
            s.run("CREATE TABLE should_fail (x int)")  # session read-only even for a login that could write
        s.conn.rollback()
        with pytest.raises(Exception, match="statement timeout"):
            s.run("SELECT pg_sleep(5)")
    finally:
        s.close()
