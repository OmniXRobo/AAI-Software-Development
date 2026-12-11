"""Database connections for agents (M9): SQL Server, Oracle, PostgreSQL, MySQL/MariaDB, IBM DB2 and SQLite.

Safety model, in layers (none of them alone is enough, together they are reasonable):

1. **Use a read-only database login.** This is the real protection and the installation guide asks for it.
2. Read queries are checked before they run: exactly one statement, starting with SELECT or WITH, and no
   data-changing keyword anywhere outside string literals (INSERT, UPDATE, DELETE, MERGE, DROP, ALTER, CREATE,
   TRUNCATE, GRANT, EXEC, CALL, INTO, ...).
3. Where the database supports it the session is put in read-only mode (PostgreSQL, MySQL, Oracle; SQLite is
   opened read-only). SQL Server and DB2 have no session read-only switch, so layer 1 matters most there.
4. A statement timeout and a row limit apply to every query; secret-looking columns and configured columns are
   masked; values are redacted before they reach a model.
5. Production connections show the schema only, unless an administrator enables data reads explicitly; writes
   are never allowed on production and are off by default elsewhere (``allow_write``). Every write is audited.

Drivers are pure Python or self-contained wheels bundled in the installer (python-tds, oracledb thin mode, pg8000,
PyMySQL, and ibm_db, whose Windows wheel carries the IBM CLI driver); no database client software needs to be
installed.
"""

from __future__ import annotations

import fnmatch
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult
from ..security.redaction import REDACTED, redact_text

ENGINES = {"sqlserver": 1433, "oracle": 1521, "postgresql": 5432, "mysql": 3306, "db2": 50000, "sqlite": None}
ENVIRONMENTS = ("development", "test", "uat", "production")
MAX_ROWS_LIMIT = 1000
# Words that must not appear in a read query. Statements already have to start with SELECT/WITH, so this list
# targets what can still change data or reach outside the database from there: data-modifying CTEs, SELECT INTO,
# FOR UPDATE locks, and server functions that sleep, read files, run commands or open other connections.
_FORBIDDEN = {"insert", "update", "delete", "merge", "upsert", "drop", "alter", "create", "truncate", "grant",
              "revoke", "exec", "execute", "call", "into", "copy", "lock", "attach", "pragma", "openrowset",
              "opendatasource", "openquery", "openxml", "xp_cmdshell", "sp_executesql", "pg_sleep", "sleep",
              "waitfor", "benchmark", "dbms_lock", "dbms_pipe", "utl_http", "utl_file", "utl_tcp", "lo_import",
              "lo_export", "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_terminate_backend",
              "pg_cancel_backend", "load_file", "outfile", "dumpfile", "dblink", "dblink_exec", "nextval",
              "setval", "set_config", "sys_eval", "sys_exec"}
_SECRET_COL = re.compile(r"(pass(word)?|pwd|secret|token|api_?key|private_?key|salt|hash|pin|otp|cvv|card_?number)",
                         re.I)


class DatabaseError(ValueError):
    pass


# --- configuration -------------------------------------------------------------------------------
def validate_database(cfg: dict[str, Any]) -> dict[str, Any]:
    engine = str(cfg.get("engine", "")).lower()
    if engine not in ENGINES:
        raise DatabaseError(f"engine must be one of {sorted(ENGINES)}")
    env = cfg.get("environment", "test")
    if env not in ENVIRONMENTS:
        raise DatabaseError(f"environment must be one of {ENVIRONMENTS}")
    out: dict[str, Any] = {"engine": engine, "environment": env}
    if engine == "sqlite":
        path = str(cfg.get("path", "")).strip()
        if not path:
            raise DatabaseError("'path' to the SQLite file is required")
        out["path"] = path
    else:
        host = str(cfg.get("host", "")).strip()
        if not host or any(c in host for c in "/ ;"):
            raise DatabaseError("'host' is required (a host name or IP address)")
        out.update({"host": host, "port": int(cfg.get("port") or ENGINES[engine]),
                    "database": str(cfg.get("database", "")).strip(), "username": str(cfg.get("username", "")).strip(),
                    "tls": bool(cfg.get("tls", False))})
        if engine == "oracle":
            out["service_name"] = str(cfg.get("service_name") or out["database"]).strip()
        if not out["database"] and engine != "oracle":
            raise DatabaseError("'database' is required")
        if not out["username"]:
            raise DatabaseError("'username' is required (use a read-only login)")
    out["allow_data_read"] = bool(cfg.get("allow_data_read", env != "production"))
    out["allow_write"] = bool(cfg.get("allow_write", False))
    if out["allow_write"] and env == "production":
        raise DatabaseError("Writes are never allowed on a production database connection")
    out["max_rows"] = max(1, min(MAX_ROWS_LIMIT, int(cfg.get("max_rows", 200))))
    out["timeout_seconds"] = max(1, min(600, int(cfg.get("timeout_seconds", 30))))
    out["mask_columns"] = [str(p).lower() for p in cfg.get("mask_columns", []) if str(p).strip()]
    out["schema"] = str(cfg.get("schema", "")).strip() or None
    return out


# --- SQL checking ---------------------------------------------------------------------------------
def _strip_sql(sql: str) -> tuple[str, list[str]]:
    """Remove comments and string literals. Returns (code with literals blanked, list of statements)."""
    out, i, n = [], 0, len(sql)
    while i < n:
        c = sql[i]
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
            continue
        if sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            if j < 0:
                raise DatabaseError("Unterminated comment")
            i = j + 2
            out.append(" ")
            continue
        if c in ("'", '"', "`", "["):
            close = {"'": "'", '"': '"', "`": "`", "[": "]"}[c]
            j = i + 1
            while True:
                k = sql.find(close, j)
                if k < 0:
                    raise DatabaseError("Unterminated quoted text")
                if close in ("'", '"') and sql.startswith(close * 2, k):
                    j = k + 2
                    continue
                break
            # identifiers ("x", `x`, [x]) keep a placeholder name; string literals become ''
            out.append("''" if c == "'" else "ident")
            i = k + 1
            continue
        if c == "$" and re.match(r"\$[A-Za-z_]*\$", sql[i:]):  # PostgreSQL dollar quoting
            tag = re.match(r"\$[A-Za-z_]*\$", sql[i:]).group(0)
            j = sql.find(tag, i + len(tag))
            if j < 0:
                raise DatabaseError("Unterminated quoted text")
            out.append("''")
            i = j + len(tag)
            continue
        out.append(c)
        i += 1
    code = "".join(out)
    statements = [s.strip() for s in code.split(";") if s.strip()]
    return code, statements


def check_read_query(sql: str) -> None:
    if not sql or not sql.strip():
        raise DatabaseError("Empty query")
    if len(sql) > 20000:
        raise DatabaseError("Query too long")
    _code, statements = _strip_sql(sql)
    if len(statements) != 1:
        raise DatabaseError("Exactly one statement is allowed")
    stmt = statements[0]
    words = [w.lower() for w in re.findall(r"[A-Za-z_][A-Za-z0-9_$#]*", stmt)]
    if not words or words[0] not in ("select", "with"):
        raise DatabaseError("Only SELECT (or WITH ... SELECT) queries are allowed for reading")
    bad = sorted(set(words) & _FORBIDDEN)
    if bad:
        raise DatabaseError(f"Read queries may not contain: {', '.join(bad).upper()}")


def check_write_statement(sql: str) -> str:
    if not sql or not sql.strip():
        raise DatabaseError("Empty statement")
    _code, statements = _strip_sql(sql)
    if len(statements) != 1:
        raise DatabaseError("Exactly one statement is allowed")
    first = re.findall(r"[A-Za-z_]+", statements[0])[0].lower()
    if first in ("grant", "revoke", "deny", "shutdown", "kill", "backup", "restore", "attach", "detach", "exec",
                 "execute", "call", "copy", "load", "bulk"):
        raise DatabaseError(f"{first.upper()} is not allowed through agents")
    if re.search(r"\b(xp_cmdshell|openrowset|opendatasource|lo_import|lo_export|pg_read_file|into\s+outfile|"
                 r"into\s+dumpfile|load_file|utl_file|utl_http)\b", statements[0], re.I):
        raise DatabaseError("This statement uses a server file or command function and is not allowed")
    return first


# --- connecting -------------------------------------------------------------------------------------
class DbSession:
    def __init__(self, cfg: dict[str, Any], secret: str | None, *, write: bool = False) -> None:
        self.cfg, self.engine = cfg, cfg["engine"]
        t = int(cfg["timeout_seconds"])
        e = self.engine
        if e == "sqlite":
            path = Path(cfg["path"])
            if not path.is_file():
                raise DatabaseError(f"SQLite file not found: {path}")
            uri = f"file:{path.as_posix()}?mode={'rw' if write else 'ro'}"
            self.conn = sqlite3.connect(uri, uri=True, timeout=t, check_same_thread=False)
            deadline = [0.0]
            self._deadline = deadline
            self.conn.set_progress_handler(lambda: 1 if deadline[0] and time.monotonic() > deadline[0] else 0, 10000)
        elif e == "postgresql":
            import ssl
            import pg8000.dbapi
            self.conn = pg8000.dbapi.connect(user=cfg["username"], password=secret, host=cfg["host"], port=cfg["port"],
                                             database=cfg["database"], timeout=t + 5,
                                             ssl_context=ssl.create_default_context() if cfg.get("tls") else None,
                                             application_name="AAI Software Development")
            cur = self.conn.cursor()
            cur.execute(f"SET statement_timeout = {t * 1000}")
            if not write:
                cur.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
            if cfg.get("schema"):
                cur.execute("SET search_path TO " + _ident(cfg["schema"]))
            self.conn.commit()
        elif e == "mysql":
            import pymysql
            self.conn = pymysql.connect(host=cfg["host"], port=cfg["port"], user=cfg["username"], password=secret or "",
                                        database=cfg["database"], connect_timeout=min(t, 30), read_timeout=t + 5,
                                        write_timeout=t + 5, ssl={} if cfg.get("tls") else None, autocommit=False)
            cur = self.conn.cursor()
            cur.execute(f"SET SESSION MAX_EXECUTION_TIME = {t * 1000}")
            if not write:
                cur.execute("SET SESSION TRANSACTION READ ONLY")
        elif e == "sqlserver":
            import pytds
            self.conn = pytds.connect(server=cfg["host"], port=cfg["port"], database=cfg["database"],
                                      user=cfg["username"], password=secret or "", timeout=t, login_timeout=min(t, 30),
                                      autocommit=False, appname="AAI Software Development")
        elif e == "oracle":
            import oracledb
            dsn = oracledb.makedsn(cfg["host"], cfg["port"], service_name=cfg["service_name"])
            self.conn = oracledb.connect(user=cfg["username"], password=secret, dsn=dsn)
            self.conn.call_timeout = t * 1000
            if not write:
                self.conn.cursor().execute("SET TRANSACTION READ ONLY")
        elif e == "db2":
            self.conn = _db2_connect(cfg, secret, t)
        else:  # pragma: no cover
            raise DatabaseError(f"Unsupported engine {e}")

    def close(self) -> None:
        try:
            self.conn.rollback()
        except Exception:  # nosec B110 - best effort before closing
            pass
        self.conn.close()

    def _ph(self, i: int) -> str:
        return "?" if self.engine in ("sqlite", "db2") else (f":{i}" if self.engine == "oracle" else "%s")

    def run(self, sql: str, params: tuple[Any, ...] = (), max_rows: int | None = None) -> tuple[list[str], list[tuple], bool]:
        limit = max_rows or self.cfg["max_rows"]
        if self.engine == "sqlite":
            self._deadline[0] = time.monotonic() + self.cfg["timeout_seconds"]
        cur = self.conn.cursor()
        try:
            cur.execute(sql, params) if params else cur.execute(sql)
            if cur.description is None:
                return [], [], False
            cols = [d[0] for d in cur.description]
            rows = cur.fetchmany(limit + 1)
            return cols, [tuple(r) for r in rows[:limit]], len(rows) > limit
        except sqlite3.OperationalError as e:
            if "interrupted" in str(e):
                raise DatabaseError(f"Query exceeded {self.cfg['timeout_seconds']} s and was stopped") from None
            raise
        finally:
            if self.engine == "sqlite":
                self._deadline[0] = 0.0

    # --- schema -----------------------------------------------------------------------------------
    def tables(self) -> list[tuple[str, str]]:
        e, s = self.engine, self.cfg.get("schema")
        if e == "sqlite":
            _, rows, _ = self.run("SELECT name, type FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE"
                                  " 'sqlite_%' ORDER BY name", max_rows=5000)
        elif e == "oracle":
            _, rows, _ = self.run("SELECT table_name, 'table' FROM user_tables UNION ALL SELECT view_name, 'view' FROM"
                                  " user_views ORDER BY 1", max_rows=5000)
        elif e == "db2":
            where = "TABSCHEMA = ?" if s else "TABSCHEMA NOT LIKE 'SYS%' AND TABSCHEMA NOT IN ('NULLID', 'SQLJ')"
            _, rows, _ = self.run("SELECT RTRIM(TABSCHEMA) || '.' || TABNAME, CASE TYPE WHEN 'V' THEN 'view' ELSE"
                                  f" 'table' END FROM SYSCAT.TABLES WHERE TYPE IN ('T', 'V') AND {where} ORDER BY 1",
                                  (s.upper(),) if s else (), max_rows=5000)
        else:
            where = ("table_schema = %s" if s else
                     {"postgresql": "table_schema NOT IN ('pg_catalog','information_schema')",
                      "mysql": "table_schema = DATABASE()",
                      "sqlserver": "table_schema NOT IN ('sys','INFORMATION_SCHEMA')"}[e])
            name = "table_name" if e == "mysql" else "table_schema + '.' + table_name" if e == "sqlserver" \
                else "table_schema || '.' || table_name"
            _, rows, _ = self.run(f"SELECT {name}, LOWER(table_type) FROM information_schema.tables WHERE {where}"
                                  " ORDER BY 1", (s,) if s else (), max_rows=5000)
        return [(r[0], "view" if "view" in str(r[1]).lower() else "table") for r in rows]

    def describe(self, table: str) -> list[dict[str, Any]]:
        e = self.engine
        if not re.fullmatch(r"[A-Za-z0-9_$#.\[\]\" ]{1,256}", table):
            raise DatabaseError("Invalid table name")
        if e == "sqlite":
            _, rows, _ = self.run(f"PRAGMA table_info({_ident(table)})", max_rows=2000)
            _, fks, _ = self.run(f"PRAGMA foreign_key_list({_ident(table)})", max_rows=2000)
            fk = {f[3]: f"{f[2]}.{f[4]}" for f in fks}
            return [{"column": r[1], "type": r[2], "nullable": not r[3], "primary_key": bool(r[5]),
                     "references": fk.get(r[1])} for r in rows]
        schema, _, name = table.rpartition(".")
        schema, name = schema.strip('[]"') or self.cfg.get("schema"), name.strip('[]"')
        if e == "db2":
            sch = (schema or self.cfg.get("username") or "").upper()
            _, rows, _ = self.run("SELECT c.COLNAME, c.TYPENAME, c.NULLS, c.KEYSEQ, r.REFTABNAME FROM SYSCAT.COLUMNS c"
                                  " LEFT JOIN SYSCAT.KEYCOLUSE k ON k.TABSCHEMA = c.TABSCHEMA AND k.TABNAME = c.TABNAME"
                                  " AND k.COLNAME = c.COLNAME AND k.CONSTNAME IN (SELECT CONSTNAME FROM SYSCAT.REFERENCES"
                                  " WHERE TABSCHEMA = c.TABSCHEMA AND TABNAME = c.TABNAME) LEFT JOIN SYSCAT.REFERENCES r"
                                  " ON r.CONSTNAME = k.CONSTNAME AND r.TABSCHEMA = c.TABSCHEMA AND r.TABNAME = c.TABNAME"
                                  " WHERE c.TABSCHEMA = ? AND c.TABNAME = ? ORDER BY c.COLNO", (sch, name.upper()),
                                  max_rows=2000)
            return [{"column": r[0], "type": r[1], "nullable": r[2] == "Y", "primary_key": r[3] is not None,
                     "references": r[4]} for r in rows]
        if e == "oracle":
            _, rows, _ = self.run("SELECT column_name, data_type, nullable FROM user_tab_columns WHERE table_name = :1"
                                  " ORDER BY column_id", (name.upper(),), max_rows=2000)
            return [{"column": r[0], "type": r[1], "nullable": r[2] == "Y", "primary_key": None, "references": None}
                    for r in rows]
        ph = self._ph(1)
        sql = ("SELECT c.column_name, c.data_type, c.is_nullable FROM information_schema.columns c WHERE"
               f" c.table_name = {ph}" + (f" AND c.table_schema = {ph}" if schema else
                                         " AND c.table_schema = DATABASE()" if e == "mysql" else "")
               + " ORDER BY c.ordinal_position")
        _, rows, _ = self.run(sql, (name, schema) if schema else (name,), max_rows=2000)
        keys_sql = ("SELECT k.column_name, t.constraint_type FROM information_schema.table_constraints t JOIN"
                    " information_schema.key_column_usage k ON k.constraint_name = t.constraint_name AND"
                    f" k.table_name = t.table_name WHERE t.table_name = {ph}"
                    + (f" AND t.table_schema = {ph}" if schema else ""))
        if e == "postgresql":  # pg_catalog also works for SELECT-only logins (information_schema hides keys)
            keys_sql = ("SELECT a.attname, CASE c.contype WHEN 'p' THEN 'PRIMARY KEY' ELSE 'FOREIGN KEY' END,"
                        " c.confrelid::regclass::text FROM pg_constraint c JOIN pg_attribute a ON a.attrelid ="
                        " c.conrelid AND a.attnum = ANY(c.conkey) WHERE c.contype IN ('p','f') AND c.conrelid ="
                        " to_regclass(%s)")
        try:
            if e == "postgresql":
                _, keys, _ = self.run(keys_sql, (f"{schema}.{name}" if schema else name,), max_rows=2000)
            else:
                _, keys, _ = self.run(keys_sql, (name, schema) if schema else (name,), max_rows=2000)
        except Exception:  # some servers restrict constraint views; columns are still useful
            self.conn.rollback()
            keys = []
        pk = {k[0] for k in keys if k[1] == "PRIMARY KEY"}
        fk = {k[0]: (k[2] if len(k) > 2 and k[2] else "yes") for k in keys if k[1] == "FOREIGN KEY"}
        return [{"column": r[0], "type": r[1], "nullable": str(r[2]).upper() == "YES", "primary_key": r[0] in pk,
                 "references": fk.get(r[0])} for r in rows]


def db2_dsn(cfg: dict[str, Any], secret: str | None) -> str:
    """CLI connection string for IBM DB2 (LUW, or z/OS and IBM i through DB2 Connect)."""
    def val(v: Any) -> str:
        v = str(v)
        if any(c in v for c in ";{}"):  # values with separators are wrapped in braces, as the CLI driver expects
            if "}" in v:
                raise DatabaseError("DB2 connection values cannot contain '}'")
            return "{" + v + "}"
        return v
    parts = {"DATABASE": cfg["database"], "HOSTNAME": cfg["host"], "PORT": cfg["port"], "PROTOCOL": "TCPIP",
             "UID": cfg["username"], "PWD": secret or ""}
    if cfg.get("tls"):
        parts["SECURITY"] = "SSL"
    if cfg.get("schema"):
        parts["CURRENTSCHEMA"] = cfg["schema"].upper()
    return ";".join(f"{k}={val(v)}" for k, v in parts.items()) + ";"


def _db2_connect(cfg: dict[str, Any], secret: str | None, timeout: int) -> Any:
    try:
        import ibm_db
        import ibm_db_dbi
    except ImportError as e:
        raise DatabaseError("The IBM DB2 driver (ibm_db) is not installed in this AAI installation") from e
    opts = {}
    if hasattr(ibm_db, "SQL_ATTR_QUERY_TIMEOUT"):
        opts[ibm_db.SQL_ATTR_QUERY_TIMEOUT] = timeout
    conn = ibm_db_dbi.connect(db2_dsn(cfg, secret), "", "", conn_options=opts or None)
    conn.set_autocommit(False)
    return conn


def _ident(name: str) -> str:
    parts = [p.strip('[]"') for p in name.split(".")]
    if not all(re.fullmatch(r"[A-Za-z0-9_$#]{1,128}", p) for p in parts):
        raise DatabaseError("Invalid identifier")
    return ".".join(f'"{p}"' for p in parts)


def _masked(cfg: dict[str, Any], col: str) -> bool:
    c = col.lower()
    return bool(_SECRET_COL.search(c)) or any(fnmatch.fnmatch(c, p) for p in cfg.get("mask_columns", []))


def format_rows(cfg: dict[str, Any], cols: list[str], rows: list[tuple], truncated: bool) -> str:
    if not cols:
        return "Statement executed (no result set)."
    mask = [_masked(cfg, c) for c in cols]
    lines = [" | ".join(cols)]
    for r in rows:
        cells = []
        for v, m in zip(r, mask):
            if m and v is not None:
                cells.append(REDACTED)
            else:
                s = "NULL" if v is None else str(v)
                cells.append(redact_text(s if len(s) <= 300 else s[:300] + "..."))
        lines.append(" | ".join(cells))
    lines.append(f"({len(rows)} row(s){', more rows not shown (row limit)' if truncated else ''})")
    return "\n".join(lines)


def tester(config: dict[str, Any], secret: str | None) -> tuple[bool, str]:
    s = DbSession(config, secret)
    try:
        n = len(s.tables())
        mode = "read-only session" if s.engine != "sqlserver" else "use a read-only login for SQL Server"
        return True, f"Connected to {s.engine}; {n} tables/views visible; {mode}"
    finally:
        s.close()


# --- agent tools ----------------------------------------------------------------------------------
def _conn(ctx: ToolContext, args: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    store = ctx.services.get("connections")
    if store is None:
        raise RuntimeError("Connection store not available.")
    conn = store.for_project(ctx.project_id, "database", args.get("connection") or None)
    return conn, store.secret(conn["id"])


def _audit(ctx: ToolContext, conn: dict[str, Any], action: str, details: dict[str, Any], result: str = "ok") -> None:
    audit = ctx.services.get("audit")
    if audit:
        audit.record(actor=f"agent:task{ctx.task_id}", actor_type="agent", action=action, project_id=ctx.project_id,
                     target=f"connection:{conn['id']}", details=details, result=result)


def _list_tables(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    conn, secret = _conn(ctx, args)
    s = DbSession(conn["config"], secret)
    try:
        tables = s.tables()
    finally:
        s.close()
    text = "\n".join(f"{n} ({k})" for n, k in tables) or "No tables visible to this login."
    return ToolResult(True, f"Database '{conn['name']}' ({conn['config']['engine']}, {conn['config']['environment']}):\n"
                      + text, {"count": len(tables)})


def _describe(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    conn, secret = _conn(ctx, args)
    s = DbSession(conn["config"], secret)
    try:
        cols = s.describe(str(args["table"]))
    finally:
        s.close()
    if not cols:
        return ToolResult(False, f"Table '{args['table']}' not found or not visible to this login.")
    lines = [f"{c['column']} {c['type']}{'' if c['nullable'] else ' NOT NULL'}"
             f"{' PRIMARY KEY' if c['primary_key'] else ''}{' -> ' + c['references'] if c['references'] else ''}"
             for c in cols]
    return ToolResult(True, "\n".join(lines), {"columns": len(cols)})


def _query(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    conn, secret = _conn(ctx, args)
    cfg = conn["config"]
    if not cfg.get("allow_data_read"):
        raise PermissionError(f"Database connection '{conn['name']}' allows schema only (data reads are off,"
                              " typical for production). Use db_list_tables and db_describe_table.")
    sql = str(args["sql"])
    check_read_query(sql)
    limit = min(int(args.get("max_rows") or cfg["max_rows"]), cfg["max_rows"])
    s = DbSession(cfg, secret)
    try:
        cols, rows, more = s.run(sql, max_rows=limit)
    finally:
        s.close()
    _audit(ctx, conn, "db.query", {"sql": sql[:500], "rows": len(rows)})
    return ToolResult(True, format_rows(cfg, cols, rows, more), {"rows": len(rows), "truncated": more})


def _execute(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    conn, secret = _conn(ctx, args)
    cfg = conn["config"]
    sql = str(args["sql"])
    if cfg["environment"] == "production" or not cfg.get("allow_write"):
        _audit(ctx, conn, "db.execute", {"sql": sql[:500]}, result="denied")
        raise PermissionError(f"Database connection '{conn['name']}' is read-only for agents"
                              f" ({cfg['environment']}, allow_write={cfg.get('allow_write')}).")
    kind = check_write_statement(sql)
    s = DbSession(cfg, secret, write=True)
    try:
        cur = s.conn.cursor()
        cur.execute(sql)
        count = cur.rowcount
        s.conn.commit()
    finally:
        s.close()
    _audit(ctx, conn, "db.execute", {"sql": sql[:2000], "kind": kind, "rowcount": count})
    return ToolResult(True, f"{kind.upper()} executed on '{conn['name']}' ({cfg['environment']}); rows affected:"
                      f" {count}", {"rowcount": count})


def register(reg: ToolRegistry) -> None:
    s = {"type": "string"}
    conn = {"type": "string", "description": "Connection name (optional; default: the project's database)"}

    def obj(props: dict[str, Any], req: list[str]) -> dict[str, Any]:
        return {"type": "object", "properties": props, "required": req}

    reg.register(Tool("db_list_tables", "List the tables and views of the project's database connection.",
                      obj({"connection": conn}, []), "read", _list_tables))
    reg.register(Tool("db_describe_table", "Show the columns, types, nullability and keys of a table.",
                      obj({"table": s, "connection": conn}, ["table"]), "read", _describe))
    reg.register(Tool("db_query", "Run ONE read-only SELECT query (row limit and timeout apply; sensitive columns are"
                      " masked). Not available on schema-only connections.",
                      obj({"sql": s, "max_rows": {"type": "integer"}, "connection": conn}, ["sql"]), "read", _query))
    reg.register(Tool("db_execute", "Run ONE data or schema change (INSERT/UPDATE/DELETE/CREATE/ALTER...) on a"
                      " development or test database whose connection allows writes. Never on production.",
                      obj({"sql": s, "connection": conn}, ["sql"]), "external", _execute))
