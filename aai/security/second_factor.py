"""A second factor at sign-in: the six digits of an authenticator app (TOTP, RFC 6238). It works without a network.

* The key is in the secret store (``secrets.py``), not in the database, so a copy of the database does not contain it.
* A code counts once, for its half minute and the one before and after it. Five wrong codes stop the account for 15 minutes.
* Eight recovery codes, each usable once, replace a lost phone; only their hash is kept. An administrator can take the second
  factor away, and on the server ``aai reset-second-factor NAME`` does it.
* Accounts of single sign-on are not asked: there, the identity provider checks the second factor.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets as random
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import quote

from ..storage.db import Database, dumps, loads, now_iso
from .auth import LOCK_MINUTES, MAX_FAILED, AuthError, User
from .secrets import SecretStore

STEP = 30


class SecondFactorNeeded(AuthError):
    """The password was right; the code is missing."""


def code_at(key: str, step: int) -> str:
    mac = hmac.new(base64.b32decode(key), step.to_bytes(8, "big"), hashlib.sha1).digest()  # nosec B324 - RFC 6238, what the apps use
    at = mac[-1] & 15
    return f"{(int.from_bytes(mac[at:at + 4], 'big') & 0x7FFFFFFF) % 1_000_000:06d}"


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


class SecondFactor:
    def __init__(self, db: Database, secrets: SecretStore, *, required: Callable[[], list[str]], clock: Callable[[], float] = time.time) -> None:
        self.db, self.secrets, self.required, self.clock = db, secrets, required, clock

    def _row(self, user_id: int) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM second_factors WHERE user_id=?", (user_id,))

    def on(self, user_id: int) -> bool:
        row = self._row(user_id)
        return bool(row and row["confirmed_at"])

    def users(self) -> set[int]:
        return {r["user_id"] for r in self.db.query("SELECT user_id FROM second_factors WHERE confirmed_at IS NOT NULL")}

    def must_set_up(self, user: User) -> bool:
        """The setting ``security.second_factor_roles`` asks this person for a second factor that is not there yet."""
        if not set(user.roles) & set(self.required()) or self.on(user.id):
            return False
        row = self.db.one("SELECT auth_source FROM users WHERE id=?", (user.id,))
        return not row or row["auth_source"] != "oidc"

    # --- set up -------------------------------------------------------------------------------
    def begin(self, user: User) -> dict[str, str]:
        if self.on(user.id):
            raise AuthError("The second factor is already on. Switch it off first.")
        key = base64.b32encode(random.token_bytes(20)).decode("ascii")
        self.secrets.set(f"second_factor:{user.id}", key)
        with self.db.transaction():
            self.db.execute("DELETE FROM second_factors WHERE user_id=?", (user.id,))
            self.db.execute("INSERT INTO second_factors (user_id, created_at) VALUES (?,?)", (user.id, now_iso()))
        return {"key": key, "uri": f"otpauth://totp/AAI:{quote(user.username)}?secret={key}&issuer=AAI"}

    def confirm(self, user: User, code: str) -> list[str]:
        """The first right code switches it on. Returns the recovery codes; they are shown this one time."""
        row = self._row(user.id)
        if not row or row["confirmed_at"]:
            raise AuthError("Start the set-up again.")
        self._check(row, code)
        codes = [f"{random.token_hex(3)}-{random.token_hex(3)}" for _ in range(8)]
        self.db.execute("UPDATE second_factors SET confirmed_at=?, recovery=? WHERE user_id=?",
                        (now_iso(), dumps([_hash(c) for c in codes]), user.id))
        return codes

    def remove(self, user_id: int) -> None:
        self.db.execute("DELETE FROM second_factors WHERE user_id=?", (user_id,))
        self.secrets.delete(f"second_factor:{user_id}")

    # --- sign in ------------------------------------------------------------------------------
    def verify(self, user: User, code: str) -> None:
        """Raises unless this person has no second factor or the code is right."""
        row = self._row(user.id)
        if not row or not row["confirmed_at"]:
            return
        if not code.strip():
            raise SecondFactorNeeded("Enter the code of your authenticator app.")
        self._check(row, code)

    def _check(self, row: dict[str, Any], code: str) -> None:
        now = datetime.now(timezone.utc)
        if row["locked_until"] and datetime.fromisoformat(row["locked_until"]) > now:
            raise AuthError("Too many wrong codes. Try again in 15 minutes.")
        code = code.strip().lower().replace(" ", "")
        if self._use(row, code):
            self.db.execute("UPDATE second_factors SET failed=0, locked_until=NULL WHERE id=?", (row["id"],))
            return
        # Counted in the database, so attempts at the same moment all count.
        self.db.execute("UPDATE second_factors SET failed=failed+1 WHERE id=?", (row["id"],))
        self.db.execute("UPDATE second_factors SET failed=0, locked_until=? WHERE id=? AND failed>=?",
                        ((now + timedelta(minutes=LOCK_MINUTES)).isoformat(), row["id"], MAX_FAILED))
        raise AuthError("The code is wrong or was used already.")

    def _use(self, row: dict[str, Any], code: str) -> bool:
        if len(code) == 6 and code.isascii() and code.isdigit():
            key = self.secrets.get(f"second_factor:{row['user_id']}")
            if not key:
                raise AuthError("The key of the second factor is missing on this server. Use a recovery code or ask an administrator.")
            step = int(self.clock() // STEP)
            for s in (step - 1, step, step + 1):
                if hmac.compare_digest(code_at(key, s), code):  # the second condition of the update: only one request can use it
                    return self.db.execute("UPDATE second_factors SET last_step=? WHERE id=? AND last_step<?", (s, row["id"], s)).rowcount == 1
            return False
        left = loads(row["recovery"], [])
        if _hash(code) not in left:
            return False
        rest = dumps([c for c in left if c != _hash(code)])
        return self.db.execute("UPDATE second_factors SET recovery=? WHERE id=? AND recovery=?", (rest, row["id"], row["recovery"])).rowcount == 1
