"""Application accounts: username, password hash, role, optional group (for group-based record access)."""

from __future__ import annotations

import sqlite3
import threading

from .passwords import hash_password, verify_password
from .policy import User

# Compared against when the user does not exist, so a wrong username takes as long as a wrong password.
_DUMMY = hash_password("not-a-real-password")


def check_db_path(db_path: str) -> str:
    """The kit keeps users, sessions and audit in one SQLite file. ':memory:' would give every connection a new, empty
    database (no tables, no users), so it is refused with a clear message instead of failing later."""
    if not db_path or str(db_path).strip() == ":memory:" or str(db_path).startswith("file::memory:"):
        raise ValueError("aai_security needs a database file path, such as 'data/security.db'. ':memory:' creates a"
                         " new empty database for every connection, so users and sessions would vanish. In tests,"
                         " use a temporary file (pytest's tmp_path).")
    return str(db_path)


class UserStore:
    def __init__(self, db_path: str) -> None:
        self.db_path = check_db_path(db_path)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS aai_users (username TEXT PRIMARY KEY, password_hash TEXT NOT NULL,"
                      " role TEXT NOT NULL, group_id TEXT, active INTEGER NOT NULL DEFAULT 1)")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path, timeout=10)

    def create(self, username: str, password: str, *, role: str, group_id: str | None = None) -> None:
        with self._lock, self._conn() as c:
            c.execute("INSERT OR REPLACE INTO aai_users (username, password_hash, role, group_id, active) VALUES"
                      " (?,?,?,?,1)", (username, hash_password(password), role, group_id))

    def get(self, username: str) -> User | None:
        with self._conn() as c:
            row = c.execute("SELECT username, role, group_id FROM aai_users WHERE username=? AND active=1",
                            (username,)).fetchone()
        return User(*row) if row else None

    def authenticate(self, username: str, password: str) -> User | None:
        with self._conn() as c:
            row = c.execute("SELECT username, role, group_id, password_hash FROM aai_users WHERE username=? AND"
                            " active=1", (username,)).fetchone()
        if row is None:
            verify_password(password, _DUMMY)
            return None
        return User(row[0], row[1], row[2]) if verify_password(password, row[3]) else None

    def deactivate(self, username: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("UPDATE aai_users SET active=0 WHERE username=?", (username,))
