"""Server-side sessions: random opaque tokens (never derived from the username), expiry, revocation on logout.

Only a SHA-256 of the token is stored, so a copy of the database does not hold usable tokens."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import threading
import time

from .policy import User
from .users import check_db_path


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()



class SessionStore:
    def __init__(self, db_path: str, *, minutes: int = 30) -> None:
        self.db_path = check_db_path(db_path)
        self.seconds = minutes * 60
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS aai_sessions (token_hash TEXT PRIMARY KEY, username TEXT NOT NULL,"
                      " role TEXT NOT NULL, group_id TEXT, expires REAL NOT NULL)")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path, timeout=10)

    def create(self, user: User) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO aai_sessions VALUES (?,?,?,?,?)",
                      (_h(token), user.username, user.role, user.group_id, time.time() + self.seconds))
        return token

    def get(self, token: str | None) -> User | None:
        if not token:
            return None
        with self._conn() as c:
            row = c.execute("SELECT username, role, group_id, expires FROM aai_sessions WHERE token_hash=?",
                            (_h(token),)).fetchone()
            if row is None:
                return None
            if row[3] < time.time():
                c.execute("DELETE FROM aai_sessions WHERE token_hash=?", (_h(token),))
                return None
            # Sliding expiry: activity keeps the session alive.
            c.execute("UPDATE aai_sessions SET expires=? WHERE token_hash=?", (time.time() + self.seconds, _h(token)))
        return User(row[0], row[1], row[2])

    def revoke(self, token: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM aai_sessions WHERE token_hash=?", (_h(token),))

    def revoke_user(self, username: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM aai_sessions WHERE username=?", (username,))
