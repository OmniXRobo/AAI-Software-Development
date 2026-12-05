"""Append-only audit log with a SHA-256 hash chain: any change to an earlier entry breaks verify()."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import datetime, timezone

from .users import check_db_path

GENESIS = "0" * 64



class AuditLog:
    def __init__(self, db_path: str) -> None:
        self.db_path = check_db_path(db_path)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS aai_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,"
                      " actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT, details TEXT, prev TEXT NOT NULL,"
                      " hash TEXT NOT NULL)")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path, timeout=10)

    @staticmethod
    def _hash(prev: str, ts: str, actor: str, action: str, target: str, details: str) -> str:
        return hashlib.sha256("|".join([prev, ts, actor, action, target, details]).encode()).hexdigest()

    def log(self, actor: str, action: str, target: str = "", details: dict | None = None) -> None:
        ts = datetime.now(timezone.utc).isoformat()
        det = json.dumps(details or {}, sort_keys=True, ensure_ascii=False)
        with self._lock, self._conn() as c:
            row = c.execute("SELECT hash FROM aai_audit ORDER BY id DESC LIMIT 1").fetchone()
            prev = row[0] if row else GENESIS
            c.execute("INSERT INTO aai_audit (ts, actor, action, target, details, prev, hash) VALUES (?,?,?,?,?,?,?)",
                      (ts, actor, action, target, det, prev, self._hash(prev, ts, actor, action, target, det)))

    def entries(self, limit: int = 100) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT id, ts, actor, action, target, details FROM aai_audit ORDER BY id DESC LIMIT ?",
                             (limit,)).fetchall()
        return [dict(zip(("id", "ts", "actor", "action", "target", "details"), r)) for r in rows]

    def verify(self) -> bool:
        prev = GENESIS
        with self._conn() as c:
            for _, ts, actor, action, target, det, p, h in c.execute("SELECT * FROM aai_audit ORDER BY id"):
                if p != prev or h != self._hash(prev, ts, actor, action, target or "", det or ""):
                    return False
                prev = h
        return True
