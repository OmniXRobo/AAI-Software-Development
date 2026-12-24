"""Items: the example to copy for each kind of record. Rules live here, away from HTTP, so tests can call them."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from .database import connect


class Refused(Exception):
    """The request breaks a rule. ``status`` is the HTTP answer."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _clean(data: Any) -> tuple[str, str, str]:
    data = data if isinstance(data, dict) else {}
    code, name, status = (str(data.get(k) or "").strip() for k in ("code", "name", "status"))
    if not 1 <= len(code) <= 20:
        raise Refused("The code must have 1 to 20 characters")
    if not 1 <= len(name) <= 100:
        raise Refused("The name must have 1 to 100 characters")
    if (status or "active") not in ("active", "inactive"):
        raise Refused("The status must be active or inactive")
    return code, name, status or "active"


def search(text: str = "") -> list[dict[str, Any]]:
    like = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    with connect() as db:
        rows = db.execute("SELECT * FROM items WHERE code LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\'"
                          " ORDER BY code LIMIT 200", (like, like))
        return [dict(r) for r in rows]


def save(data: Any, item_id: int | None = None) -> dict[str, Any]:
    values = (*_clean(data), datetime.now(timezone.utc).isoformat(timespec="seconds"))
    try:
        with connect() as db:
            if item_id is None:
                item_id = db.execute("INSERT INTO items (code, name, status, updated_at) VALUES (?, ?, ?, ?)", values).lastrowid
            elif not db.execute("UPDATE items SET code=?, name=?, status=?, updated_at=? WHERE id=?", (*values, item_id)).rowcount:
                raise Refused("There is no such item", 404)
            return dict(db.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone())
    except sqlite3.IntegrityError:
        raise Refused("This code is already used", 409) from None


def delete(item_id: int) -> None:
    with connect() as db:
        if not db.execute("DELETE FROM items WHERE id=?", (item_id,)).rowcount:
            raise Refused("There is no such item", 404)
