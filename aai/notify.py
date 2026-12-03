"""In-app notifications (and the hook point for internal e-mail).

Recipients are a user name or a role; a role notification is visible to every user holding that role. Senders are
the system, agents or the Scrum Master; nothing here performs an action, it only informs people.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .storage.db import Database, dumps, now_iso


class Notifier:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.mailers: list[Callable[[dict[str, Any]], None]] = []  # e-mail delivery plugs in here

    def send(self, *, recipient_type: str, recipient: str, kind: str, title: str, body: str = "",
             project_id: int | None = None, link: str | None = None, dedupe_hours: float = 0) -> int | None:
        if recipient_type not in ("user", "role"):
            raise ValueError("recipient_type must be user or role")
        if dedupe_hours:
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=dedupe_hours)).isoformat(timespec="milliseconds")
            recent = self.db.one("SELECT id FROM notifications WHERE recipient_type=? AND recipient=? AND kind=? AND"
                                 " title=? AND created_at > ?", (recipient_type, recipient, kind, title[:300], cutoff))
            if recent:
                return None
        cur = self.db.execute("INSERT INTO notifications (recipient_type, recipient, project_id, kind, title, body,"
                              " link, created_at) VALUES (?,?,?,?,?,?,?,?)",
                              (recipient_type, recipient, project_id, kind, title[:300], body[:4000], link, now_iso()))
        note = {"id": int(cur.lastrowid), "recipient_type": recipient_type, "recipient": recipient, "kind": kind,
                "title": title, "body": body, "project_id": project_id, "link": link}
        for m in self.mailers:
            try:
                m(note)
            except Exception:  # nosec B110 - e-mail failure is logged by the mailer; in-app note still exists
                pass
        return note["id"]

    def for_user(self, username: str, roles: list[str], *, unread_only: bool = False, limit: int = 50) -> list[dict[str, Any]]:
        marks = ",".join("?" * len(roles)) or "''"
        rows = self.db.query("SELECT * FROM notifications WHERE (recipient_type='user' AND recipient=?) OR"  # nosec B608
                             f" (recipient_type='role' AND recipient IN ({marks})) ORDER BY id DESC LIMIT ?",
                             (username, *roles, limit * 3))
        out = []
        for r in rows:
            read = username in json.loads(r["read_by"])
            if unread_only and read:
                continue
            r["read"] = read
            r.pop("read_by")
            out.append(r)
        return out[:limit]

    def mark_read(self, note_id: int, username: str) -> None:
        row = self.db.one("SELECT read_by FROM notifications WHERE id=?", (note_id,))
        if row:
            readers = set(json.loads(row["read_by"])) | {username}
            self.db.execute("UPDATE notifications SET read_by=? WHERE id=?", (dumps(sorted(readers)), note_id))
