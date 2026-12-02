"""Tamper-evident audit log (spec section 92).

Every record stores the SHA-256 of the previous record, so editing or deleting a row breaks
the chain and ``verify`` reports the first broken record. Details are redacted before storage.
"""

from __future__ import annotations

import hashlib
import threading
from typing import Any

from ..storage.db import Database, dumps, now_iso
from .redaction import redact

GENESIS = "0" * 64


def _digest(prev_hash: str, row: dict[str, Any]) -> str:
    payload = dumps({k: row[k] for k in ("ts", "actor", "actor_type", "project_id", "action", "target",
                                         "result", "details")})
    return hashlib.sha256((prev_hash + payload).encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._lock = threading.Lock()

    def record(self, *, actor: str, action: str, result: str = "ok", actor_type: str = "user",
               project_id: int | None = None, target: str | None = None,
               details: dict[str, Any] | None = None) -> int:
        with self._lock, self.db.transaction() as db:
            last = db.one("SELECT hash FROM audit ORDER BY id DESC LIMIT 1")
            prev = last["hash"] if last else GENESIS
            row = {"ts": now_iso(), "actor": actor, "actor_type": actor_type, "project_id": project_id,
                   "action": action, "target": target, "result": result, "details": dumps(redact(details or {}))}
            h = _digest(prev, row)
            cur = db.execute(
                "INSERT INTO audit (ts, actor, actor_type, project_id, action, target, result, details, prev_hash, hash)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (row["ts"], actor, actor_type, project_id, action, target, result, row["details"], prev, h))
            return int(cur.lastrowid)

    def verify(self) -> dict[str, Any]:
        prev = GENESIS
        count = 0
        for row in self.db.query("SELECT * FROM audit ORDER BY id"):
            if row["prev_hash"] != prev or _digest(prev, row) != row["hash"]:
                return {"ok": False, "broken_at": row["id"], "checked": count}
            prev = row["hash"]
            count += 1
        return {"ok": True, "checked": count}

    def list(self, *, limit: int = 200, project_id: int | None = None) -> list[dict[str, Any]]:
        if project_id is None:
            return self.db.query("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))
        return self.db.query("SELECT * FROM audit WHERE project_id=? ORDER BY id DESC LIMIT ?", (project_id, limit))
