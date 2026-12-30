"""Tamper-evident audit log (spec section 92).

Every record stores the SHA-256 of the previous record, so editing or deleting a row breaks
the chain and ``verify`` reports the first broken record. Details are redacted before storage.
"""

from __future__ import annotations

import hashlib
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

from ..storage.db import Database, dumps, loads, now_iso
from .redaction import redact

GENESIS = "0" * 64
COLUMNS = ("ts", "actor", "actor_type", "project_id", "action", "target", "result", "details")


def _digest(prev_hash: str, row: dict[str, Any]) -> str:
    payload = dumps({k: row[k] for k in COLUMNS})
    return hashlib.sha256((prev_hash + payload).encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._lock = threading.Lock()
        self._checked: dict[str, Any] | None = None  # last record proved by a full check, for ``status``
        self._status_lock = threading.Lock()

    def record(self, *, actor: str, action: str, result: str = "ok", actor_type: str = "user",
               project_id: int | None = None, target: str | None = None,
               details: dict[str, Any] | None = None) -> int:
        with self.together() as db:
            return self._append(db, {"ts": now_iso(), "actor": actor, "actor_type": actor_type, "project_id": project_id,
                                     "action": action, "target": target, "result": result, "details": dumps(redact(details or {}))})

    @contextmanager
    def together(self) -> Iterator[Any]:
        """A transaction in which records can be added with ``adopt``. The order of the two locks is that of ``record``."""
        with self._lock, self.db.transaction() as db:
            yield db

    @staticmethod
    def _append(db: Any, row: dict[str, Any]) -> int:
        last = db.one("SELECT hash FROM audit ORDER BY id DESC LIMIT 1")
        prev = last["hash"] if last else GENESIS
        cur = db.execute("INSERT INTO audit (ts, actor, actor_type, project_id, action, target, result, details, prev_hash, hash)"
                         " VALUES (?,?,?,?,?,?,?,?,?,?)", (*(row[k] for k in COLUMNS), prev, _digest(prev, row)))
        return int(cur.lastrowid)

    def adopt(self, db: Any, row: dict[str, Any], source: str) -> None:
        """A record of an imported project, with its own time and actor. ``source`` marks it for ever as not made on this computer."""
        kept = loads(row["details"], {})
        self._append(db, {**row, "details": dumps({**(kept if isinstance(kept, dict) else {"details": kept}), "imported_from": source})})

    def verify(self) -> dict[str, Any]:
        """Check the whole chain. Read in parts, so other work is not held up while a long log is checked."""
        result, last, prev = self._walk(0, GENESIS, 0)
        with self._status_lock:
            self._checked = {"id": last, "hash": prev, "count": result["checked"],
                             "at": time.monotonic()} if result["ok"] else None
        return result

    def _walk(self, after: int, prev: str, count: int) -> tuple[dict[str, Any], int, str]:
        while True:
            rows = self.db.query("SELECT * FROM audit WHERE id>? ORDER BY id LIMIT 2000", (after,))
            for row in rows:
                if row["prev_hash"] != prev or _digest(prev, row) != row["hash"]:
                    return {"ok": False, "broken_at": row["id"], "checked": count}, after, prev
                prev, after = row["hash"], row["id"]
                count += 1
            if len(rows) < 2000:
                return {"ok": True, "checked": count}, after, prev

    def status(self, full_every: float = 600.0) -> dict[str, Any]:
        """For the dashboard, which asks every few seconds: the records added since the last check are checked every
        time, together with the count and the last hash of the part checked before; the whole chain is checked again
        every ``full_every`` seconds, and always by ``verify``."""
        with self._status_lock:
            known = dict(self._checked) if self._checked else None
        if not known or time.monotonic() - known["at"] > full_every:
            return self.verify()
        seen = self.db.one("SELECT COUNT(*) AS n FROM audit WHERE id<=?", (known["id"],))["n"]
        edge = self.db.one("SELECT hash FROM audit WHERE id=?", (known["id"],))
        if seen != known["count"] or (known["id"] and (not edge or edge["hash"] != known["hash"])):
            return self.verify()
        result, last, prev = self._walk(known["id"], known["hash"], known["count"])
        with self._status_lock:
            if result["ok"]:
                self._checked = {"id": last, "hash": prev, "count": result["checked"], "at": known["at"]}
            else:
                self._checked = None
        return result

    def list(self, *, limit: int = 200, project_id: int | None = None) -> list[dict[str, Any]]:
        if project_id is None:
            return self.db.query("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))
        return self.db.query("SELECT * FROM audit WHERE project_id=? ORDER BY id DESC LIMIT ?", (project_id, limit))
