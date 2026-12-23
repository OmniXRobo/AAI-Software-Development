"""PostgreSQL storage for enterprise server mode.

``PostgresDatabase`` has the same interface as the SQLite ``Database`` (``execute``/``executemany``/
``query``/``one``/``transaction``/``migrate``/``backup_to``), so every module works unchanged. The shared
SQL is written in a portable subset; this module translates the few SQLite spellings that remain:

* ``?`` placeholders become ``%s`` (and literal ``%`` is escaped);
* ``INSERT`` statements get ``RETURNING *`` so ``cursor.lastrowid`` works as it does with SQLite;
* migrations: ``INTEGER PRIMARY KEY AUTOINCREMENT`` -> ``BIGSERIAL PRIMARY KEY``, ``INTEGER`` -> ``BIGINT``,
  ``REAL`` -> ``DOUBLE PRECISION``, ``BLOB`` -> ``BYTEA``; the FTS5 code index becomes a table with a stored
  ``tsvector`` column and a GIN index;
* ``COLLATE NOCASE`` keeps working through a case-insensitive ICU collation called ``nocase``.

Connection settings come from ``storage.postgresql`` in the configuration. The password is never stored in the
configuration file: it is read from the environment variable named by ``password_env``
(default ``AAI_DATABASE_PASSWORD``), or from the Windows Credential Manager by the caller.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Iterable

from .db import MIGRATIONS

FTS_DDL = ("CREATE TABLE code_fts (rowid BIGSERIAL PRIMARY KEY, project_id BIGINT, path TEXT, content TEXT,"
           " tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', coalesce(path, '') || ' ' ||"
           " coalesce(content, ''))) STORED);"
           " CREATE INDEX code_fts_tsv ON code_fts USING GIN (tsv);"
           " CREATE INDEX code_fts_project ON code_fts(project_id)")
SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def translate_ddl(script: str) -> str:
    s = re.sub(r"CREATE VIRTUAL TABLE code_fts USING fts5\([^)]*\)", FTS_DDL, script)
    s = re.sub(r"\bINTEGER PRIMARY KEY AUTOINCREMENT\b", "BIGSERIAL PRIMARY KEY", s)
    s = re.sub(r"\bINTEGER\b", "BIGINT", s)
    s = re.sub(r"\bREAL\b", "DOUBLE PRECISION", s)
    s = re.sub(r"\bBLOB\b", "BYTEA", s)
    return s


def translate(sql: str) -> str:
    """SQLite-flavoured statement -> PostgreSQL statement for psycopg (placeholders outside string literals)."""
    out, in_str = [], False
    for ch in sql:
        if ch == "'":
            in_str = not in_str
            out.append(ch)
        elif ch == "%":
            out.append("%%")
        elif ch == "?" and not in_str:
            out.append("%s")
        else:
            out.append(ch)
    s = "".join(out)
    # SQLite's MIN and MAX of two values; without this no task could be started on PostgreSQL
    s = re.sub(r"\b(MIN|MAX)\((?=[^()]*,)", lambda f: "LEAST(" if f[1] == "MIN" else "GREATEST(", s)
    m = re.match(r"\s*INSERT\s+OR\s+IGNORE\s+", s, re.I)
    if m:
        s = "INSERT " + s[m.end():] + " ON CONFLICT DO NOTHING"
    return s


class _Cursor:
    """The parts of ``sqlite3.Cursor`` the application uses."""

    def __init__(self, cur: Any, returned: dict[str, Any] | None) -> None:
        self._cur = cur
        self.rowcount = cur.rowcount
        self.lastrowid = None
        if returned:
            self.lastrowid = returned.get("id", returned.get("rowid"))

    def fetchone(self) -> Any:
        return self._cur.fetchone()

    def fetchall(self) -> list[Any]:
        return self._cur.fetchall()


class PostgresDatabase:
    dialect = "postgresql"
    backup_name = "aai.pgdump"

    def __init__(self, *, host: str = "localhost", port: int = 5432, dbname: str = "aai", user: str = "aai",
                 password: str | None = None, schema: str | None = None, sslmode: str = "prefer",
                 connect_timeout: int = 10) -> None:
        import psycopg
        from psycopg.rows import dict_row

        if schema is not None and not SCHEMA_NAME.match(schema):
            raise ValueError("schema must be a lower-case SQL identifier")
        self.params = {"host": host, "port": int(port), "dbname": dbname, "user": user, "sslmode": sslmode,
                       "connect_timeout": int(connect_timeout)}
        self._password = password
        self.schema = schema
        self.path = f"postgresql://{user}@{host}:{port}/{dbname}" + (f"?schema={schema}" if schema else "")
        self._lock = threading.RLock()
        self._conn = psycopg.connect(**self.params, password=password, autocommit=True, row_factory=dict_row)
        from psycopg.types.numeric import FloatLoader
        self._conn.adapters.register_loader("numeric", FloatLoader)  # AVG()/SUM() return floats, as in SQLite
        if schema:
            self._conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
            self._conn.execute(f'SET search_path TO "{schema}"')
        self._in_tx = False
        self.migrate()

    @classmethod
    def from_settings(cls, cfg: dict[str, Any]) -> "PostgresDatabase":
        env = cfg.get("password_env") or "AAI_DATABASE_PASSWORD"
        return cls(host=cfg.get("host", "localhost"), port=cfg.get("port", 5432), dbname=cfg.get("dbname", "aai"),
                   user=cfg.get("user", "aai"), password=os.environ.get(env) or None, schema=cfg.get("schema"),
                   sslmode=cfg.get("sslmode", "prefer"))

    # --- schema -------------------------------------------------------------
    def migrate(self) -> int:
        with self._lock:
            c = self._conn
            c.execute("CREATE TABLE IF NOT EXISTS aai_schema_version (version BIGINT NOT NULL)")
            row = c.execute("SELECT version FROM aai_schema_version").fetchone()
            if row is None:
                c.execute("INSERT INTO aai_schema_version (version) VALUES (0)")
                version = 0
            else:
                version = row["version"]
            if version < len(MIGRATIONS):
                try:  # case-insensitive comparisons (user names, e-mail addresses), PostgreSQL 12+
                    c.execute("CREATE COLLATION IF NOT EXISTS nocase (provider = icu,"
                              " locale = 'und-u-ks-level2', deterministic = false)")
                except Exception as e:  # pragma: no cover - server built without ICU
                    raise RuntimeError("PostgreSQL needs ICU support (12 or later) for case-insensitive names") from e
            for i, script in enumerate(MIGRATIONS[version:], start=version + 1):
                with c.transaction():
                    for statement in [s.strip() for s in translate_ddl(script).split(";") if s.strip()]:
                        c.execute(statement)
                    c.execute("UPDATE aai_schema_version SET version=%s", (i,))
            return len(MIGRATIONS)

    # --- statements -----------------------------------------------------------
    def execute(self, sql: str, params: Iterable[Any] = ()) -> _Cursor:
        q = translate(sql)
        insert = re.match(r"\s*INSERT\b", q, re.I) and not re.search(r"\bRETURNING\b", q, re.I)
        if insert:
            q += " RETURNING *"
        with self._lock:
            cur = self._conn.execute(q, tuple(params))
            returned = cur.fetchone() if insert and cur.description else None
            return _Cursor(cur, returned)

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        rows = [tuple(r) for r in rows]
        if not rows:
            return
        with self._lock:
            with self._conn.cursor() as cur:
                cur.executemany(translate(sql), rows)

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(translate(sql), tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(translate(sql), tuple(params)).fetchone()
            return dict(row) if row else None

    def transaction(self) -> "_PgTx":
        return _PgTx(self)

    # --- operations -----------------------------------------------------------
    def backup_to(self, target: Path) -> None:
        """A consistent dump with ``pg_dump`` (custom format; restore with ``pg_restore``)."""
        exe = shutil.which("pg_dump")
        if not exe:
            raise RuntimeError("pg_dump was not found on PATH. Install the PostgreSQL client tools on the AAI server,"
                               " or back up the database with the organisation's PostgreSQL backup tooling.")
        p = self.params
        cmd = [exe, "-h", p["host"], "-p", str(p["port"]), "-U", p["user"], "-d", p["dbname"], "-Fc", "-f", str(target)]
        if self.schema:
            cmd += ["-n", self.schema]
        env = dict(os.environ)
        if self._password:
            env["PGPASSWORD"] = self._password
        res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600)
        if res.returncode != 0:
            raise RuntimeError(f"pg_dump failed: {res.stderr.strip()[:500]}")

    def drop_schema(self) -> None:
        """Tests only: remove the schema this instance created."""
        if self.schema:
            with self._lock:
                self._conn.execute(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE')

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class _PgTx:
    def __init__(self, db: PostgresDatabase) -> None:
        self.db = db
        self._tx: Any = None

    def __enter__(self) -> PostgresDatabase:
        self.db._lock.acquire()
        try:
            self._tx = self.db._conn.transaction()
            self._tx.__enter__()
        except BaseException:
            self.db._lock.release()
            raise
        return self.db

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            self._tx.__exit__(exc_type, exc, tb)
        finally:
            self.db._lock.release()


def open_database(settings: Any) -> Any:
    """SQLite for a local PC, PostgreSQL when ``storage.backend`` is ``postgresql`` (enterprise server mode)."""
    from .db import Database

    storage = settings.data.get("storage", {})
    if storage.get("backend", "sqlite") == "postgresql":
        return PostgresDatabase.from_settings(storage.get("postgresql", {}) or {})
    return Database(settings.path("database"))
