"""PostgreSQL storage: SQL translation (always) and a live check when AAI_TEST_POSTGRES points at a server.

The whole suite also runs against PostgreSQL when AAI_TEST_POSTGRES is set (see conftest.pg_storage)."""

from __future__ import annotations

import os
import uuid

import pytest

from aai.storage.postgres import translate, translate_ddl


def test_translation():
    assert translate("SELECT * FROM t WHERE a=? AND b LIKE '%?%'") == "SELECT * FROM t WHERE a=%s AND b LIKE '%%?%%'"
    assert translate("INSERT OR IGNORE INTO t (a) VALUES (?)") == "INSERT INTO t (a) VALUES (%s) ON CONFLICT DO NOTHING"
    assert translate("UPDATE t SET n=MIN(n+1,m), k=MAX(k-1, 0) WHERE id=(SELECT MAX(id) FROM t)") == \
        "UPDATE t SET n=LEAST(n+1,m), k=GREATEST(k-1, 0) WHERE id=(SELECT MAX(id) FROM t)"
    ddl = translate_ddl("CREATE TABLE x (id INTEGER PRIMARY KEY AUTOINCREMENT, n INTEGER, r REAL, b BLOB);"
                        " CREATE VIRTUAL TABLE code_fts USING fts5(project_id UNINDEXED, path, content)")
    assert "BIGSERIAL PRIMARY KEY" in ddl and "n BIGINT" in ddl and "DOUBLE PRECISION" in ddl and "BYTEA" in ddl
    assert "tsvector" in ddl and "USING GIN" in ddl


@pytest.mark.skipif(not os.environ.get("AAI_TEST_POSTGRES"), reason="set AAI_TEST_POSTGRES to a test PostgreSQL")
def test_live_postgres_behaves_like_sqlite():
    from aai.storage.postgres import PostgresDatabase
    cfg = dict(kv.split("=", 1) for kv in os.environ["AAI_TEST_POSTGRES"].split())
    db = PostgresDatabase(host=cfg["host"], port=int(cfg.get("port", 5432)), user=cfg["user"], dbname=cfg["dbname"],
                          schema="t_" + uuid.uuid4().hex[:12], sslmode="disable")
    try:
        uid = db.execute("INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?,?,?,?)",
                         ("Omar", "Omar", "x", "2026-01-01")).lastrowid
        assert isinstance(uid, int)
        assert db.one("SELECT id FROM users WHERE username=?", ("OMAR",))["id"] == uid  # COLLATE NOCASE kept
        with pytest.raises(Exception):
            db.execute("INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?,?,?,?)",
                       ("omar", "dup", "x", "2026-01-01"))
        with pytest.raises(RuntimeError):
            with db.transaction() as tx:
                tx.execute("UPDATE users SET display_name='changed'")
                raise RuntimeError("roll back")
        assert db.one("SELECT display_name FROM users")["display_name"] == "Omar"
        assert db.migrate() == db.migrate()  # idempotent
    finally:
        db.drop_schema()
        db.close()
