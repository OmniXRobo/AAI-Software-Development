"""Security foundation kits: the reviewed code that generated applications must use."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from aai import kits

KIT = Path(kits.__file__).parent


@pytest.fixture()
def sec(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(KIT / "python"))
    from aai_security import Security
    s = Security(str(tmp_path / "app.db"), permissions={"admin": {"*"}, "requester": {"trip.create", "trip.view"},
                                                        "approver": {"trip.view", "trip.approve"}})
    s.users.create("alice", "alice-pass-1", role="requester", group_id="depot-1")
    s.users.create("bob", "bob-pass-12", role="approver", group_id="depot-1")
    return s


def test_passwords_hashed_and_verified(sec):
    from aai_security import hash_password, verify_password
    h = hash_password("a-long-password")
    assert h.startswith("scrypt$") and "a-long-password" not in h
    assert verify_password("a-long-password", h) and not verify_password("wrong-password", h)
    assert hash_password("a-long-password") != h  # random salt
    with pytest.raises(ValueError):
        hash_password("short")


def test_login_sessions_logout(sec):
    assert sec.login("alice", "wrong-pass") is None and sec.login("nobody", "x") is None
    token = sec.login("alice", "alice-pass-1")
    assert token and "alice" not in token
    assert sec.sessions.get(token).username == "alice"
    assert sec.sessions.get("alice-token") is None  # the Bus Trip app's guessable token scheme
    sec.logout(token)
    assert sec.sessions.get(token) is None


def test_policy_roles_records_groups_separation(sec):
    from aai_security import AccessDenied, User
    alice, bob = User("alice", "requester", "depot-1"), User("bob", "approver", "depot-1")
    assert sec.policy.allowed(bob, "trip.approve") and not sec.policy.allowed(alice, "trip.approve")
    assert not sec.policy.allowed(None, "trip.view")
    with pytest.raises(AccessDenied):
        sec.policy.check_not_creator(bob, "bob", "approve")
    with pytest.raises(AccessDenied):
        sec.policy.check_owner(bob, "alice")
    sec.policy.check_owner(User("root", "admin"), "alice", "trip.view_all")
    sec.policy.check_group(bob, "depot-1")
    with pytest.raises(AccessDenied):
        sec.policy.check_group(bob, "depot-2")


def test_audit_chain_detects_tampering(sec, tmp_path):
    import sqlite3
    sec.audit.log("bob", "trip.approve", "trip:1")
    sec.audit.log("alice", "trip.create", "trip:2")
    assert sec.audit.verify()
    with sqlite3.connect(tmp_path / "app.db") as c:
        c.execute("UPDATE aai_audit SET actor='mallory' WHERE action='trip.approve'")
    assert not sec.audit.verify()


def test_fastapi_401_403_before_body_validation(sec):
    pytest.importorskip("fastapi")
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from pydantic import BaseModel

    class Body(BaseModel):
        note: str

    app = FastAPI()
    app.include_router(sec.auth_router())

    @app.post("/trips/{tid}/approve")
    def approve(tid: int, body: Body, user=Depends(sec.require("trip.approve"))):
        return {"ok": True}

    c = TestClient(app)
    assert c.post("/trips/1/approve").status_code == 401
    t_alice = c.post("/auth/login", json={"username": "alice", "password": "alice-pass-1"}).json()["access_token"]
    assert c.post("/trips/1/approve", headers={"Authorization": f"Bearer {t_alice}"}).status_code == 403
    assert c.post("/auth/login", json={"username": "bob", "password": "nope-nope"}).status_code == 401
    t_bob = c.post("/auth/login", data={"username": "bob", "password": "bob-pass-12"}).json()["access_token"]
    ok = c.post("/trips/1/approve", headers={"Authorization": f"Bearer {t_bob}"}, json={"note": "fine"})
    assert ok.status_code == 200
    c.post("/auth/logout", headers={"Authorization": f"Bearer {t_bob}"})
    assert c.post("/trips/1/approve", headers={"Authorization": f"Bearer {t_bob}"}, json={"note": "x"}).status_code == 401


@pytest.mark.skipif(not shutil.which("php"), reason="PHP is not installed")
def test_php_kit_selftest():
    r = subprocess.run(["php", str(KIT / "php" / "kit_selftest.php")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "FAIL" not in r.stdout and r.stdout.count("PASS") >= 18


def test_install_copies_once(tmp_path):
    assert kits.install(tmp_path, "python") == "aai_security"
    assert (tmp_path / "aai_security" / "policy.py").exists()
    (tmp_path / "aai_security" / "policy.py").write_text("# changed by the app team\n")
    kits.install(tmp_path, "python")
    assert (tmp_path / "aai_security" / "policy.py").read_text() == "# changed by the app team\n"
    assert kits.install(tmp_path, "java") is None and "Spring Security" in kits.describe("java")


def test_agents_cannot_change_the_kit(tmp_path):
    from aai.harness.policy import Policy, PolicyError
    kits.install(tmp_path, "python")
    pol = Policy(workspace=tmp_path, allowed_tools={"write_file"})
    with pytest.raises(PolicyError, match="read-only"):
        pol.resolve("aai_security/policy.py", for_write=True)
    assert pol.resolve("aai_security/policy.py").exists()      # reading is fine
    pol.resolve("app/security.py", for_write=True)              # the app's own files are writable


def test_changed_kit_is_detected(tmp_path):
    kits.install(tmp_path, "python")
    assert kits.changed_files(tmp_path, "python") == []
    f = tmp_path / "aai_security" / "fastapi_integration.py"
    f.write_text(f.read_text().replace('"access_token"', '"token"'))
    assert kits.changed_files(tmp_path, "python") == ["aai_security/fastapi_integration.py"]


def test_kit_refuses_an_in_memory_database(monkeypatch):
    """Found in the Bus Trip rebuild: Security(db_path=':memory:') gave every connection an empty database, and the
    agent's tests failed with 'no such table: aai_users' far from the cause."""
    monkeypatch.syspath_prepend(str(KIT / "python"))
    from aai_security import Security
    with pytest.raises(ValueError, match="database file path"):
        Security(":memory:", {})


def test_permission_dependency_works_in_every_usual_form(sec):
    """Found in the Bus Trip rebuild: dependencies=[sec.require(...)] crashed every request with the plain function."""
    from fastapi import APIRouter, Depends, FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(sec.auth_router())

    @app.get("/f1")
    def f1(u=Depends(sec.require("trip.approve"))):
        return {"u": u.username}

    @app.get("/f2")
    def f2(u=sec.require("trip.approve")):
        return {"u": u.username}

    r = APIRouter()

    @r.get("/f3")
    def f3():
        return {"ok": True}

    app.include_router(r, dependencies=[sec.require("trip.approve")])
    c = TestClient(app)
    assert [c.get(p).status_code for p in ("/f1", "/f2", "/f3")] == [401, 401, 401]
    for user, pw, want in (("alice", "alice-pass-1", 403), ("bob", "bob-pass-12", 200)):
        tok = c.post("/auth/login", json={"username": user, "password": pw}).json()["access_token"]
        c.cookies.clear()
        h = {"Authorization": f"Bearer {tok}"}
        assert [c.get(p, headers=h).status_code for p in ("/f1", "/f2", "/f3")] == [want] * 3
    assert not app.openapi()["paths"]["/f1"]["get"].get("parameters")
