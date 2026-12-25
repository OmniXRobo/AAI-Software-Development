"""Staying signed in: renewal while AAI is used, trusted devices, idle policy, and a copied cookie."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from aai.security.sessions import Sessions, token_hash
from aai.web.server import COOKIE, create_app

PW = "Adm1n!Passw0rd"


@pytest.fixture
def web(factory):
    factory.users.create("admin", PW, roles=["administrator"])
    app = create_app(factory, start_workers=False)

    def client(**body):
        c = TestClient(app, headers={"user-agent": "Test Chrome/1 Windows"})
        r = c.post("/api/auth/login", json={"username": "admin", "password": PW, **body})
        assert r.status_code == 200, r.text
        c.headers["x-csrf-token"] = r.json()["csrf"]
        c.sent = r.headers["set-cookie"]
        return c
    return client, factory


def back(f, c, **kw):
    """Move the session of this browser into the past."""
    digest = token_hash(c.cookies[COOKIE])
    row = f.db.one("SELECT * FROM sessions WHERE token_hash=?", (digest,))
    for key in ("created_at", "expires_at", "last_seen_at", "active_at", "rotated_at", "confirmed_at"):
        if row[key] and (key != "active_at" or not kw.get("busy")):
            f.db.execute(f"UPDATE sessions SET {key}=? WHERE token_hash=?",
                         ((datetime.fromisoformat(row[key]) - timedelta(**{k: v for k, v in kw.items() if k != "busy"})).isoformat(), digest))


def test_a_session_lasts_while_it_is_used_and_its_token_changes(web):
    client, f = web
    c = client()
    first = c.cookies[COOKIE]
    for _ in range(5):  # 35 hours of work with a session length of 8 hours
        back(f, c, hours=7)
        assert c.get("/api/heartbeat").status_code == 200
    assert c.cookies[COOKIE] != first and f.db.one("SELECT COUNT(*) AS n FROM sessions")["n"] == 1
    assert c.post("/api/auth/logout").status_code == 200  # the CSRF token of the open page still fits
    assert c.get("/api/auth/me").status_code == 401
    c = client()
    back(f, c, hours=9)  # not used for longer than the session length
    assert c.get("/api/auth/me").status_code == 401


def test_a_trusted_device_stays_signed_in_for_weeks_but_not_for_ever(web):
    client, f = web
    c = client(remember=True)
    assert "Max-Age=2592000" in c.sent and "HttpOnly" in c.sent and "SameSite=strict" in c.sent
    for _ in range(4):
        back(f, c, days=20)
        assert c.get("/api/auth/me").json()["session"]["remembered"] is True
    back(f, c, days=20)  # day 100: longer than max_days
    assert c.get("/api/auth/me").status_code == 401
    f.settings.update({"security": {"sessions": {"remember": False}}})
    c = client(remember=True)
    assert "Max-Age=28800" in c.sent
    back(f, c, hours=9)
    assert c.get("/api/auth/me").status_code == 401


def test_the_idle_policy_counts_people_not_pages(web):
    client, f = web
    c = client(remember=True)
    back(f, c, days=3)
    assert c.get("/api/heartbeat").status_code == 200  # by default nobody is signed out for being away
    f.settings.update({"security": {"sessions": {"idle_minutes": 30}}})
    c = client()
    back(f, c, minutes=20)
    s = c.get("/api/heartbeat").json()["session"]  # an open page alone does not count
    assert s["why"] == "idle" and 500 < s["seconds"] <= 600
    assert c.get("/api/heartbeat?active=true").json()["session"]["seconds"] > 1700
    back(f, c, minutes=31)
    assert c.get("/api/heartbeat?active=true").status_code == 401


def test_a_copied_token_ends_the_session_for_both(web):
    client, f = web
    c = client(remember=True)
    stolen = c.cookies[COOKIE]
    back(f, c, days=2)
    c.get("/api/heartbeat")
    assert c.cookies[COOKIE] != stolen and c.get("/api/auth/me").status_code == 200
    users = f.users
    assert users.session_user(stolen)  # a request that was on its way
    back(f, c, minutes=2)
    assert users.session_user(stolen) is None and c.get("/api/auth/me").status_code == 401
    assert f.db.one("SELECT actor FROM audit WHERE action='auth.session_copied'")["actor"] == "admin"


def test_a_lost_answer_does_not_sign_anybody_out(factory):
    s = Sessions(factory.db, lambda: 8)
    uid = factory.users.create("admin", PW, roles=["administrator"]).id
    old, _ = s.create(uid, remember=True)
    factory.db.execute("UPDATE sessions SET rotated_at=?", ((datetime.now(timezone.utc) - timedelta(days=2)).isoformat(),))
    new, _ = s.renew(s.find(old), old)
    assert new != old and s.renew(s.find(old), old)[0] == ""  # two tabs at the same moment: one new token
    factory.db.execute("UPDATE sessions SET rotated_at=?", ((datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(),))
    again, _ = s.renew(s.find(old), old)  # the browser never got the new one
    assert again not in ("", old, new) and s.find(again) and s.find(new) is None


def test_own_sessions_can_be_seen_and_ended(web):
    client, f = web
    a, b = client(), client(remember=True)
    rows = a.get("/api/auth/sessions").json()
    assert len(rows) == 2 and "Chrome" in rows[0]["device"] and token_hash(b.cookies[COOKIE]) not in str(rows)
    other = next(r for r in rows if not r["here"])
    assert a.delete(f"/api/auth/sessions/{other['id']}").status_code == 200
    assert b.get("/api/auth/me").status_code == 401 and a.get("/api/auth/me").status_code == 200
    bad = Sessions(f.db, lambda: 0, lambda: {"remember_days": -1, "idle_minutes": "x", "max_days": None})
    assert bad.policy() == {"remember": True, "remember_days": 30, "max_days": 90, "idle_minutes": 0, "rotate_hours": 24, "hours": 8}
