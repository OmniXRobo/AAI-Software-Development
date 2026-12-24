"""Local user accounts and sessions (spec section 70).

* PBKDF2-SHA256 (600,000 iterations, random salt). Hash format is compatible with SkyGuard QA's
  ``pbkdf2_sha256$iterations$salt$digest`` so accounts could be migrated.
* No default credentials: the first administrator is created explicitly by the installer
  or ``aai create-admin`` (SkyGuard's admin/admin first-run account is NOT reused, see
  docs/SKYGUARD_ASSESSMENT.md finding S-1).
* Five failed logins lock the account for 15 minutes.
* Sessions are random 256-bit tokens; only their SHA-256 is stored. Each session has a CSRF token.
* There is no "local program" bypass: every request authenticates (SkyGuard finding S-2).
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from ..storage.db import Database, dumps, loads, now_iso

PBKDF2_ITERATIONS = 600_000
MAX_FAILED = 5
LOCK_MINUTES = 15
_COMMON = {"password", "admin", "administrator", "12345678", "123456789", "1234567890", "qwerty123",
           "password1", "welcome1", "changeme"}


class AuthError(Exception):
    pass


@dataclass
class User:
    id: int
    username: str
    display_name: str
    roles: list[str]
    projects: list[Any] = field(default_factory=list)
    must_change_password: bool = False
    department: str | None = None
    groups: list[str] = field(default_factory=list)

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "username": self.username, "display_name": self.display_name,
                "roles": self.roles, "projects": self.projects, "must_change_password": self.must_change_password,
                "department": self.department, "groups": self.groups}


def hash_password(password: str, *, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    test = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(iterations))
    return hmac.compare_digest(test.hex(), digest)


def password_problems(password: str, username: str = "") -> list[str]:
    problems = []
    if len(password) < 12:
        problems.append(f"Use at least 12 characters (this one has {len(password)}).")
    if password.lower() in _COMMON or (len(username) >= 4 and username.lower() in password.lower()):
        problems.append("Choose a password that is not common and does not contain the user name.")
    classes = sum(bool(any(f(c) for c in password)) for f in (str.islower, str.isupper, str.isdigit,
                                                             lambda c: not c.isalnum()))
    if classes < 3:
        problems.append("Mix at least three of: lower case, upper case, digits, symbols.")
    return problems


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class LoginThrottle:
    """Failed sign-ins per client address. The account lock stops guessing one account; this stops trying one
    password on many accounts, and keeps the slow password hash from being used to load the server."""

    def __init__(self, limit: int = 30, window: float = 300.0) -> None:
        self.limit, self.window = limit, window
        self._failed: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, address: str, now: float) -> "deque[float]":
        q = self._failed.setdefault(address, deque())
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def blocked(self, address: str) -> bool:
        with self._lock:
            q = self._recent(address, time.monotonic())
            if not q:
                self._failed.pop(address, None)
            return bool(self.limit) and len(q) >= self.limit

    def failed(self, address: str) -> None:
        with self._lock:
            now = time.monotonic()
            if len(self._failed) > 10_000:
                for a in [a for a, q in self._failed.items() if not q or now - q[-1] > self.window]:
                    del self._failed[a]
            self._recent(address, now).append(now)


class UserStore:
    def __init__(self, db: Database, *, iterations: int = PBKDF2_ITERATIONS, session_hours: int = 8) -> None:
        self.db = db
        self.iterations = iterations
        self.session_hours = session_hours

    # --- accounts -------------------------------------------------------
    def count(self) -> int:
        return self.db.one("SELECT COUNT(*) AS n FROM users")["n"]

    def create(self, username: str, password: str, *, display_name: str = "", roles: list[str] | None = None,
               projects: list[Any] | None = None, email: str | None = None,
               must_change_password: bool = False) -> User:
        username = username.strip()
        if not username or not username.replace(".", "").replace("_", "").replace("-", "").isalnum():
            raise AuthError("User name may contain letters, digits, '.', '_' and '-'.")
        problems = password_problems(password, username)
        if problems:
            raise AuthError(" ".join(problems))
        if self.db.one("SELECT id FROM users WHERE username=?", (username,)):
            raise AuthError("User name already exists.")
        cur = self.db.execute(
            "INSERT INTO users (username, display_name, email, password_hash, roles, projects, must_change_password,"
            " created_at) VALUES (?,?,?,?,?,?,?,?)",
            (username, display_name or username, email, hash_password(password, iterations=self.iterations),
             dumps(roles or ["viewer"]), dumps(projects or []), int(must_change_password), now_iso()))
        return self.get(int(cur.lastrowid))

    def get(self, user_id: int) -> User:
        row = self.db.one("SELECT * FROM users WHERE id=?", (user_id,))
        if not row:
            raise AuthError("Unknown user.")
        return self._user(row)

    @staticmethod
    def _user(row: dict[str, Any]) -> User:
        return User(row["id"], row["username"], row["display_name"], loads(row["roles"], []),
                    loads(row["projects"], []), bool(row["must_change_password"]), row.get("department"),
                    loads(row.get("groups"), []))

    def list(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT id, username, display_name, email, roles, projects, department, groups, active,"
                             " locked_until, last_login_at, created_at FROM users ORDER BY username")
        for r in rows:
            r["roles"] = loads(r["roles"], [])
            r["projects"] = loads(r["projects"], [])
            r["groups"] = loads(r["groups"], [])
        return rows

    def update(self, user_id: int, *, roles: list[str] | None = None, projects: list[Any] | None = None,
               active: bool | None = None, email: str | None = None, department: str | None = None,
               groups: list[str] | None = None) -> None:
        if department is not None:
            self.db.execute("UPDATE users SET department=? WHERE id=?", (department.strip()[:120] or None, user_id))
        if groups is not None:
            clean = sorted({str(g).strip()[:120] for g in groups if str(g).strip()})
            self.db.execute("UPDATE users SET groups=? WHERE id=?", (dumps(clean), user_id))
        if email is not None:
            email = email.strip()
            if email and not re.match(r"^[^@\s]{1,64}@[^@\s]{1,255}$", email):
                raise AuthError("Not an e-mail address.")
            self.db.execute("UPDATE users SET email=? WHERE id=?", (email or None, user_id))
        if roles is not None:
            if "administrator" not in roles and self._is_last_admin(user_id):
                raise AuthError("The last active administrator cannot be demoted.")
            self.db.execute("UPDATE users SET roles=? WHERE id=?", (dumps(roles), user_id))
        if projects is not None:
            self.db.execute("UPDATE users SET projects=? WHERE id=?", (dumps(projects), user_id))
        if active is not None:
            if not active and self._is_last_admin(user_id):
                raise AuthError("The last active administrator cannot be deactivated.")
            self.db.execute("UPDATE users SET active=? WHERE id=?", (int(active), user_id))
            if not active:
                self.db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))

    def _is_last_admin(self, user_id: int) -> bool:
        admins = [r for r in self.db.query("SELECT id, roles FROM users WHERE active=1")
                  if "administrator" in loads(r["roles"], [])]
        return len(admins) == 1 and admins[0]["id"] == user_id

    def set_password(self, user_id: int, new_password: str, *, temporary: bool = False) -> None:
        user = self.get(user_id)
        problems = password_problems(new_password, user.username)
        if problems:
            raise AuthError(" ".join(problems))
        self.db.execute("UPDATE users SET password_hash=?, must_change_password=?, failed_logins=0, locked_until=NULL"
                        " WHERE id=?", (hash_password(new_password, iterations=self.iterations), int(temporary),
                                        user_id))
        self.db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))

    # --- login / sessions ------------------------------------------------
    def authenticate(self, username: str, password: str) -> User:
        row = self.db.one("SELECT * FROM users WHERE username=?", (username.strip(),))
        if not row or not row["active"]:
            # Spend the same time as a real check so user names cannot be enumerated by timing.
            verify_password(password, hash_password("x", iterations=self.iterations))
            raise AuthError("Invalid user name or password.")
        now = datetime.now(timezone.utc)
        if row["locked_until"] and datetime.fromisoformat(row["locked_until"]) > now:
            raise AuthError("Account is temporarily locked. Try again later.")
        if not verify_password(password, row["password_hash"]):
            failed = row["failed_logins"] + 1
            locked = (now + timedelta(minutes=LOCK_MINUTES)).isoformat() if failed >= MAX_FAILED else None
            self.db.execute("UPDATE users SET failed_logins=?, locked_until=? WHERE id=?",
                            (0 if locked else failed, locked, row["id"]))
            raise AuthError("Invalid user name or password.")
        self.db.execute("UPDATE users SET failed_logins=0, locked_until=NULL, last_login_at=? WHERE id=?",
                        (now_iso(), row["id"]))
        return self._user(row)

    def create_session(self, user: User) -> tuple[str, str]:
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)
        now = datetime.now(timezone.utc)
        self.db.execute("DELETE FROM sessions WHERE expires_at<?", (now.isoformat(),))
        self.db.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at, last_seen_at, csrf_token)"
                        " VALUES (?,?,?,?,?,?)",
                        (_token_hash(token), user.id, now.isoformat(),
                         (now + timedelta(hours=self.session_hours)).isoformat(), now.isoformat(), csrf))
        return token, csrf

    def session_user(self, token: str | None) -> tuple[User, str] | None:
        if not token:
            return None
        row = self.db.one("SELECT s.*, u.active FROM sessions s JOIN users u ON u.id=s.user_id WHERE token_hash=?",
                          (_token_hash(token),))
        if not row or not row["active"]:
            return None
        now = datetime.now(timezone.utc)
        if datetime.fromisoformat(row["expires_at"]) <= now:
            self.db.execute("DELETE FROM sessions WHERE token_hash=?", (row["token_hash"],))
            return None
        if now - datetime.fromisoformat(row["last_seen_at"]) >= timedelta(seconds=30):
            # Not on every request: an open page asks every few seconds, and each write makes the agents' writes wait.
            self.db.execute("UPDATE sessions SET last_seen_at=? WHERE token_hash=?", (now.isoformat(), row["token_hash"]))
        return self.get(row["user_id"]), row["csrf_token"]

    def end_other_sessions(self, user_id: int, csrf: str) -> None:
        """All sessions of the person except the one with this CSRF token."""
        self.db.execute("DELETE FROM sessions WHERE user_id=? AND csrf_token<>?", (user_id, csrf))

    def end_session(self, token: str) -> None:
        self.db.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))

    def active_session_count(self, within_minutes: int = 5) -> int:
        since = (datetime.now(timezone.utc) - timedelta(minutes=within_minutes)).isoformat()
        return self.db.one("SELECT COUNT(*) AS n FROM sessions WHERE last_seen_at>=?", (since,))["n"]
