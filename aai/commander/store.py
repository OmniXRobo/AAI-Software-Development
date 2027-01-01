"""What AAI Commander remembers: conversations, messages, the versions of the project instructions, orders and everything
that was said to and by the agents. All of it in AAI's database, so work goes on when the browser is closed."""

from __future__ import annotations

from typing import Any

from ..security.redaction import redact_text
from ..storage.db import Database, dumps, loads, now_iso
from . import brief as briefs

OPEN_ORDERS = ("running", "waiting_confirmation", "working")


class CommanderError(ValueError):
    pass


class Store:
    def __init__(self, db: Database) -> None:
        self.db = db

    # --------------------------------------------------------------------- conversations and messages
    def new_talk(self, username: str, *, project_id: int | None = None, mode: str = "assisted", title: str = "") -> dict[str, Any]:
        now = now_iso()
        cur = self.db.execute("INSERT INTO commander_conversations (username, title, project_id, mode, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                              (username, title[:120], project_id, mode, now, now))
        return self.talk(int(cur.lastrowid))

    def talk(self, cid: int, username: str | None = None) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM commander_conversations WHERE id=?", (cid,))
        if not row or (username is not None and row["username"] != username):  # another person's conversation does not exist for you
            raise LookupError("There is no such conversation.")
        return row

    def talks(self, username: str, limit: int = 100) -> list[dict[str, Any]]:
        return self.db.query("SELECT c.*, p.name AS project FROM commander_conversations c LEFT JOIN projects p ON p.id=c.project_id WHERE c.username=? AND c.archived=0"
                             " ORDER BY c.updated_at DESC, c.id DESC LIMIT ?", (username, limit))

    def set_talk(self, cid: int, **fields: Any) -> None:
        fields["updated_at"] = now_iso()
        self.db.execute(f"UPDATE commander_conversations SET {', '.join(k + '=?' for k in fields)} WHERE id=?", (*fields.values(), cid))  # nosec B608 - own column names

    def say(self, cid: int, author: str, text: str, *, language: str = "en", via: str = "text", status: str = "done", data: dict[str, Any] | None = None,
            attachments: list[dict[str, Any]] | None = None) -> int:
        now = now_iso()
        cur = self.db.execute("INSERT INTO commander_messages (conversation_id, author, text, language, via, status, attachments, data, created_at, updated_at)"
                              " VALUES (?,?,?,?,?,?,?,?,?,?)", (cid, author, text if author == "user" else redact_text(text), language, via, status,
                                                                dumps(attachments or []), dumps(data or {}), now, now))
        self.db.execute("UPDATE commander_conversations SET updated_at=? WHERE id=?", (now, cid))
        return int(cur.lastrowid)

    def message(self, mid: int) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM commander_messages WHERE id=?", (mid,))
        if not row:
            raise LookupError("There is no such message.")
        return self._message(row)

    @staticmethod
    def _message(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "attachments": loads(row["attachments"], []), "data": loads(row["data"], {})}

    def messages(self, cid: int, *, after: int = 0, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM commander_messages WHERE conversation_id=? AND id>? ORDER BY id DESC LIMIT ?", (cid, after, limit))
        return [self._message(r) for r in reversed(rows)]

    def set_message(self, mid: int, **fields: Any) -> None:
        if "data" in fields:
            fields["data"] = dumps(fields["data"])
        fields["updated_at"] = now_iso()
        self.db.execute(f"UPDATE commander_messages SET {', '.join(k + '=?' for k in fields)} WHERE id=?", (*fields.values(), mid))  # nosec B608 - own column names

    def said(self, *, conversation_id: int | None, project_id: int | None) -> list[str]:
        """The person's own words about the project, oldest first: nothing of it is ever shortened."""
        rows = self.db.query("SELECT id, text, data, attachments FROM commander_messages WHERE author='user' AND (conversation_id=? OR conversation_id IN"
                             " (SELECT id FROM commander_conversations WHERE project_id=?)) ORDER BY id", (conversation_id or -1, project_id or -1))
        out = []
        for r in rows:
            data = loads(r["data"], {})
            if data.get("instruction") and (project_id is None or data.get("project_id") in (None, project_id)) and not (project_id is None and data.get("project_id")):
                out.append(r["text"] + "".join(f"\n\n[{a['name']}]\n{a['text']}" for a in loads(r["attachments"], []) if a.get("text")))
        return out

    def attached(self, project_id: int) -> list[dict[str, Any]]:
        """The messages with files that belong to the project."""
        rows = self.db.query("SELECT * FROM commander_messages WHERE author='user' AND attachments<>'[]' AND conversation_id IN (SELECT id FROM commander_conversations WHERE project_id=?) ORDER BY id", (project_id,))
        return [m for m in map(self._message, rows) if m["data"].get("project_id") == project_id]

    # --------------------------------------------------------------------- project instructions
    def brief(self, *, conversation_id: int | None = None, project_id: int | None = None, version: int | None = None) -> dict[str, Any] | None:
        where, key = ("project_id=?", project_id) if project_id else ("conversation_id=? AND project_id IS NULL", conversation_id)
        sql, params = f"SELECT * FROM commander_briefs WHERE {where}", [key]  # nosec B608 - one of two texts above
        if version:
            sql, params = sql + " AND version=?", [*params, version]
        row = self.db.one(sql + " ORDER BY version DESC, id DESC LIMIT 1", params)
        return {**row, "body": briefs.clean(loads(row["body"], {})), "changes": loads(row["changes"], [])} if row else None

    def save_brief(self, body: dict[str, list[str]], *, conversation_id: int | None, project_id: int | None, changes: list[dict[str, Any]], reason: str, by: str,
                   status: str = "draft") -> dict[str, Any]:
        last = self.brief(conversation_id=conversation_id, project_id=project_id)
        self.db.execute("INSERT INTO commander_briefs (conversation_id, project_id, version, body, changes, status, reason, changed_by, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (conversation_id, project_id, (last["version"] if last else 0) + 1, dumps(body), dumps(changes), status, reason[:500], by, now_iso()))
        return self.brief(conversation_id=conversation_id, project_id=project_id)  # type: ignore[return-value]

    def versions(self, *, conversation_id: int | None, project_id: int | None) -> list[dict[str, Any]]:
        where, key = ("project_id=?", project_id) if project_id else ("conversation_id=? AND project_id IS NULL", conversation_id)
        rows = self.db.query(f"SELECT id, version, changes, status, reason, changed_by, created_at FROM commander_briefs WHERE {where} ORDER BY version DESC LIMIT 100", (key,))  # nosec B608
        return [{**r, "changes": loads(r["changes"], [])} for r in rows]

    # --------------------------------------------------------------------- orders
    def new_order(self, *, conversation_id: int, message_id: int | None, project_id: int | None, username: str, title: str, language: str, steps: list[dict[str, Any]],
                  status: str = "running", data: dict[str, Any] | None = None) -> dict[str, Any]:
        now = now_iso()
        cur = self.db.execute("INSERT INTO commander_orders (conversation_id, message_id, project_id, username, title, language, status, steps, data, created_at, updated_at)"
                              " VALUES (?,?,?,?,?,?,?,?,?,?,?)", (conversation_id, message_id, project_id, username, title[:200], language, status, dumps(steps), dumps(data or {}), now, now))
        return self.order(int(cur.lastrowid))

    def order(self, oid: int) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM commander_orders WHERE id=?", (oid,))
        if not row:
            raise LookupError("There is no such order.")
        return {**row, "steps": loads(row["steps"], []), "data": loads(row["data"], {})}

    def orders(self, *, status: tuple[str, ...] = (), project_id: int | None = None, conversation_id: int | None = None, limit: int = 100) -> list[dict[str, Any]]:
        sql, params = "SELECT id FROM commander_orders WHERE 1=1", []  # type: ignore[var-annotated]
        if status:
            sql, params = sql + f" AND status IN ({','.join('?' * len(status))})", [*params, *status]
        if project_id:
            sql, params = sql + " AND project_id=?", [*params, project_id]
        if conversation_id:
            sql, params = sql + " AND conversation_id=?", [*params, conversation_id]
        return [self.order(r["id"]) for r in reversed(self.db.query(sql + " ORDER BY id DESC LIMIT ?", (*params, limit)))]

    def save_order(self, o: dict[str, Any]) -> None:
        self.db.execute("UPDATE commander_orders SET status=?, project_id=?, steps=?, data=?, updated_at=? WHERE id=?",
                        (o["status"], o["project_id"], dumps(o["steps"]), dumps(o["data"]), now_iso(), o["id"]))

    # --------------------------------------------------------------------- what Commander and the agents tell each other
    def note(self, project_id: int, sender: str, recipient: str, kind: str, body: str, *, order_id: int | None = None, task_id: int | None = None) -> None:
        self.db.execute("INSERT INTO commander_agent_messages (project_id, order_id, task_id, sender, recipient, kind, body, created_at) VALUES (?,?,?,?,?,?,?,?)",
                        (project_id, order_id, task_id, sender, recipient, kind, redact_text(body)[:20000], now_iso()))

    def notes(self, project_id: int, *, after: int = 0, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM commander_agent_messages WHERE project_id=? AND id>? ORDER BY id DESC LIMIT ?", (project_id, after, limit))
        return list(reversed(rows))
