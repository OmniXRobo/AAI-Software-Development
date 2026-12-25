"""Signed-in sessions: they stay alive while AAI is open, and for weeks on a device the person trusts.

* The browser holds a random 256-bit token in an HttpOnly cookie, never a password. AAI stores only the token's SHA-256.
* A session is renewed while it is used, so nobody is signed out in the middle of work. ``max_days`` ends it for good.
* The token is replaced regularly. The replaced one works until the browser has the new one, and one minute longer for requests on
  their way. When it appears after that, someone copied it: the session ends for both, and the audit log says so.
* ``idle_minutes`` (0: never) ends a session without a person at the screen. Pages that refresh themselves do not count.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from ..storage.db import Database

DEFAULTS: dict[str, Any] = {"remember": True, "remember_days": 30, "max_days": 90, "idle_minutes": 0, "rotate_hours": 24}
GRACE = timedelta(seconds=60)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


class Sessions:
    def __init__(self, db: Database, hours: Callable[[], int], policy: Callable[[], dict[str, Any]] | None = None) -> None:
        self.db = db
        self._hours = hours
        self._policy = policy or dict
        self.on_reuse: Callable[[int, dict[str, Any]], None] = lambda user_id, session: None  # audit, set by the Factory

    def policy(self) -> dict[str, Any]:
        """The administrator's settings; a value that makes no sense falls back to the default."""
        given = self._policy() or {}
        out = {"remember": given.get("remember", True) is not False}
        for key, least in (("remember_days", 1), ("max_days", 0), ("idle_minutes", 0), ("rotate_hours", 1)):
            value = given.get(key, DEFAULTS[key])
            out[key] = value if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= least else DEFAULTS[key]
        hours = self._hours()
        out["hours"] = hours if isinstance(hours, (int, float)) and hours > 0 else 8
        return out

    def _span(self, remember: Any, policy: dict[str, Any]) -> timedelta:
        return timedelta(days=policy["remember_days"]) if remember and policy["remember"] else timedelta(hours=policy["hours"])

    def _end(self, row: dict[str, Any], policy: dict[str, Any], now: datetime) -> datetime:
        end = now + self._span(row["remember"], policy)
        return min(end, _time(row["created_at"]) + timedelta(days=policy["max_days"])) if policy["max_days"] else end

    def create(self, user_id: int, *, remember: bool = False, device: str = "", address: str = "") -> tuple[str, str]:
        """(token for the cookie, CSRF token)."""
        policy, now = self.policy(), datetime.now(timezone.utc)
        token, csrf, stamp = secrets.token_urlsafe(32), secrets.token_urlsafe(24), now.isoformat()
        remember = bool(remember and policy["remember"])
        end = self._end({"remember": remember, "created_at": stamp}, policy, now)
        self.db.execute("DELETE FROM sessions WHERE expires_at<?", (stamp,))
        self.db.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at, last_seen_at, csrf_token, remember, active_at,"
                        " rotated_at, device, address) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (token_hash(token), user_id, stamp, end.isoformat(), stamp, csrf, int(remember), stamp, stamp, device[:300], address[:100]))
        return token, csrf

    def find(self, token: str | None) -> dict[str, Any] | None:
        """The live session of this token; an ended one is deleted."""
        if not token:
            return None
        digest = token_hash(token)
        row = self.db.one("SELECT * FROM sessions WHERE token_hash=?", (digest,))
        now = datetime.now(timezone.utc)
        if row is None:
            row = self.db.one("SELECT * FROM sessions WHERE previous_hash=?", (digest,))
            if row is None:
                return None
            if row["confirmed_at"] and now - _time(row["confirmed_at"]) > GRACE:
                self.db.execute("DELETE FROM sessions WHERE token_hash=?", (row["token_hash"],))
                self.on_reuse(row["user_id"], row)
                return None
        elif row["previous_hash"] and not row["confirmed_at"]:
            self.db.execute("UPDATE sessions SET confirmed_at=? WHERE token_hash=?", (now.isoformat(), digest))
        if self.ends(row, now)[0] <= 0:
            self.db.execute("DELETE FROM sessions WHERE token_hash=?", (row["token_hash"],))
            return None
        if now - _time(row["last_seen_at"]) >= timedelta(seconds=30):
            # Not on every request: an open page asks every few seconds, and each write makes the agents' writes wait.
            row["last_seen_at"], row["expires_at"] = now.isoformat(), self._end(row, self.policy(), now).isoformat()
            self.db.execute("UPDATE sessions SET last_seen_at=?, expires_at=? WHERE token_hash=?",
                            (row["last_seen_at"], row["expires_at"], row["token_hash"]))
        return row

    def ends(self, row: dict[str, Any], now: datetime | None = None) -> tuple[int, str]:
        """(seconds until this session ends when nothing is done, why: "idle" or "end")."""
        policy, now = self.policy(), now or datetime.now(timezone.utc)
        end = _time(row["expires_at"])
        if policy["max_days"]:
            end = min(end, _time(row["created_at"]) + timedelta(days=policy["max_days"]))
        out = (int((end - now).total_seconds()), "end")
        if policy["idle_minutes"]:
            idle = _time(row["active_at"] or row["last_seen_at"]) + timedelta(minutes=policy["idle_minutes"])
            out = min(out, (int((idle - now).total_seconds()), "idle"))
        return out

    def active(self, row: dict[str, Any]) -> None:
        """A person did something."""
        now = datetime.now(timezone.utc)
        if not row["active_at"] or now - _time(row["active_at"]) >= timedelta(seconds=20):
            row["active_at"] = now.isoformat()
            self.db.execute("UPDATE sessions SET active_at=? WHERE token_hash=?", (row["active_at"], row["token_hash"]))

    def renew(self, row: dict[str, Any], token: str) -> tuple[str, int]:
        """(token for the cookie, its age in seconds). A new token when the present one is old, or when the browser never got the new one."""
        now = datetime.now(timezone.utc)
        lost = token_hash(token) != row["token_hash"]
        if lost and row["confirmed_at"]:
            token = ""  # another request of this browser already brought the new one: leave its cookie alone
        elif lost and now - _time(row["rotated_at"]) <= GRACE:
            token = ""  # the answer with the new one may still be on its way
        elif lost or now - _time(row["rotated_at"] or row["created_at"]) >= timedelta(hours=self.policy()["rotate_hours"]):
            old, token = token_hash(token), secrets.token_urlsafe(32)
            n = self.db.execute("UPDATE sessions SET token_hash=?, previous_hash=?, rotated_at=?, confirmed_at=NULL WHERE token_hash=?",
                                (token_hash(token), old, now.isoformat(), row["token_hash"])).rowcount
            if not n:
                token = ""  # another request was faster
        return token, max(1, self.ends(row, now)[0] if not self.policy()["idle_minutes"] else int((_time(row["expires_at"]) - now).total_seconds()))

    def of_user(self, user_id: int) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        return [r for r in self.db.query("SELECT * FROM sessions WHERE user_id=? ORDER BY last_seen_at DESC", (user_id,)) if self.ends(r, now)[0] > 0]

    def delete(self, user_id: int, session_id: str) -> bool:
        """``session_id``: the start of the token's hash, which is useless for signing in."""
        for r in self.db.query("SELECT token_hash FROM sessions WHERE user_id=?", (user_id,)):
            if session_id and r["token_hash"][:16] == session_id:
                self.db.execute("DELETE FROM sessions WHERE token_hash=?", (r["token_hash"],))
                return True
        return False
