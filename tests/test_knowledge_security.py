import time

import pytest

from aai.knowledge.engine import KnowledgeEngine, extract_symbols
from aai.security.audit import AuditLog
from aai.security.auth import AuthError, UserStore
from aai.security.rbac import can_approve_stage, has_permission
from aai.security.redaction import redact, redact_text
from aai.storage.db import Database


def make_repo(root):
    (root / "src/main/java/com/acme").mkdir(parents=True)
    (root / "src/main/java/com/acme/TripService.java").write_text(
        "package com.acme;\nimport com.acme.DriverRepository;\npublic class TripService {\n"
        "  public boolean isDriverEligible(Driver d) {\n    return d.hasMedicalClearance();\n  }\n}\n")
    (root / "src/main/java/com/acme/DriverRepository.java").write_text(
        "package com.acme;\npublic interface DriverRepository { }\n")
    (root / "app.py").write_text("class Bus:\n    def available(self):\n        return True\n")
    (root / "schema.sql").write_text("CREATE TABLE trips (id INT);\nCREATE PROCEDURE assign_driver AS SELECT 1;\n")
    (root / "web").mkdir()
    (root / "web/trip.php").write_text("<?php\nclass TripController {\n function create() {}\n}\n")
    (root / "notes_ar.md").write_text("السائق يجب أن يكون لديه تصريح طبي ساري\n", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules/x.js").write_text("function ignored() {}")


@pytest.fixture
def kdb(tmp_path):
    db = Database(tmp_path / "k.db")
    db.execute("INSERT INTO projects (name, created_by, created_at) VALUES ('p','t','now')")
    yield db
    db.close()


def test_index_search_symbols_incremental(tmp_path, kdb):
    repo = tmp_path / "repo"
    repo.mkdir()
    make_repo(repo)
    k = KnowledgeEngine(kdb)
    s1 = k.index(1, repo)
    assert s1["indexed"] == 6 and s1["symbols"] >= 6
    names = {s["name"] for s in kdb.query("SELECT name FROM symbols")}
    assert {"TripService", "isDriverEligible", "Bus", "available", "trips", "assign_driver",
            "TripController"} <= names
    assert "ignored" not in names
    assert k.search(1, "medical clearance")[0]["path"].endswith("TripService.java")
    assert k.search(1, "تصريح طبي")[0]["path"] == "notes_ar.md"  # Arabic search
    assert k.find_symbol(1, "isDriverEligible")[0]["line"] == 4
    # incremental: nothing changed
    s2 = k.index(1, repo)
    assert s2["indexed"] == 0 and s2["unchanged"] == 6
    # change one, delete one
    (repo / "app.py").write_text("class Bus:\n    def under_maintenance(self):\n        return False\n")
    (repo / "schema.sql").unlink()
    s3 = k.index(1, repo)
    assert s3["indexed"] == 1 and s3["removed"] == 1
    assert not k.find_symbol(1, "available") and k.find_symbol(1, "under_maintenance")
    assert k.dependents(1, "DriverRepository") == ["src/main/java/com/acme/TripService.java"]


def test_rules_versioning_and_context(kdb, tmp_path):
    k = KnowledgeEngine(kdb)
    rid = k.upsert_rule(1, "BR-001", "Medical clearance", "Driver needs valid medical clearance",
                        body={"fields": ["driver"]}, source="TripService.java:4", created_by="agent")
    k.set_rule_status(rid, "approved", by="po")
    # changing an approved rule creates a new draft version; approved v1 stays
    rid2 = k.upsert_rule(1, "BR-001", "Medical clearance", "Changed text", body={}, source="", created_by="agent")
    assert rid2 != rid
    versions = k.rules(1, all_versions=True)
    assert [(v["version"], v["status"]) for v in versions] == [(2, "draft"), (1, "approved")]
    k.add_decision(1, "Use Spring Boot 3", "Approved by TL", author="lead")
    ctx = k.build_context(1, "driver")
    assert "RECENT DECISIONS" in ctx
    assert "BR-001 v1: Medical clearance - Driver needs" in ctx  # in effect until the new draft is approved


def test_data_matrix_cascade_order_and_cycles(kdb):
    k = KnowledgeEngine(kdb)
    for field, parents in [("origin", []), ("destination", ["origin"]), ("route", ["origin", "destination"]),
                           ("group", ["route"]), ("bus", ["group"]), ("driver", ["group", "bus"])]:
        k.upsert_matrix_row(1, "trip", field, parents, {"api": f"/lookups/{field}"})
    assert k.dependency_order(1, "trip") == ["origin", "destination", "route", "group", "bus", "driver"]
    k.upsert_matrix_row(1, "trip", "origin", ["driver"], {})
    with pytest.raises(ValueError, match="cycle"):
        k.dependency_order(1, "trip")


def test_python_symbols():
    syms = extract_symbols("python", "class A:\n    def f(self, x):\n        pass\n")
    assert ("A", "class", 1, "class A") in syms and ("f", "function", 2, "def f(self, x)") in syms


# --- security -----------------------------------------------------------------------

def test_password_policy_lockout_and_sessions(tmp_path):
    db = Database(tmp_path / "u.db")
    users = UserStore(db, iterations=1000)
    with pytest.raises(AuthError):
        users.create("bob", "short")
    with pytest.raises(AuthError):
        users.create("bob", "password")
    u = users.create("bob", "C0rrect!Horse", roles=["developer"])
    row = db.one("SELECT password_hash FROM users WHERE id=?", (u.id,))
    assert "C0rrect" not in row["password_hash"] and row["password_hash"].startswith("pbkdf2_sha256$")
    for _ in range(5):
        with pytest.raises(AuthError):
            users.authenticate("bob", "wrong")
    with pytest.raises(AuthError, match="locked"):
        users.authenticate("bob", "C0rrect!Horse")
    db.execute("UPDATE users SET locked_until=NULL")
    user = users.authenticate("bob", "C0rrect!Horse")
    token, csrf = users.create_session(user)
    assert users.session_user(token)[0].username == "bob"
    assert db.one("SELECT token_hash FROM sessions")["token_hash"] != token  # only hash stored
    users.end_session(token)
    assert users.session_user(token) is None


def test_last_admin_protected(tmp_path):
    users = UserStore(Database(tmp_path / "u.db"), iterations=1000)
    a = users.create("root", "Adm1n!Passw0rd", roles=["administrator"])
    with pytest.raises(AuthError):
        users.update(a.id, roles=["viewer"])
    with pytest.raises(AuthError):
        users.update(a.id, active=False)


def test_rbac():
    assert has_permission(["administrator"], "users.manage")
    assert not has_permission(["viewer"], "task.create")
    assert has_permission(["developer"], "task.create")
    assert not has_permission(["qa_engineer"], "project.write")  # QA reviews without modifying
    assert can_approve_stage(["release_manager"], "production_release") == ["release_manager"]
    assert can_approve_stage(["administrator"], "production_release") == []
    assert can_approve_stage(["developer"], "requirements") == []


def test_audit_chain_detects_tampering(tmp_path):
    db = Database(tmp_path / "a.db")
    audit = AuditLog(db)
    for i in range(5):
        audit.record(actor="u", action=f"act{i}", details={"password": "p@ss", "n": i})
    assert audit.verify() == {"ok": True, "checked": 5}
    assert "p@ss" not in db.one("SELECT details FROM audit WHERE id=1")["details"]
    db.execute("UPDATE audit SET result='failed' WHERE id=3")
    assert audit.verify()["broken_at"] == 3


def test_redaction():
    text = "Authorization: Bearer abcdefghijklmnop12345 token=xyz123 jdbc:sqlserver://sa:Secret1@db\n" \
           "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"
    out = redact_text(text)
    for secret in ("abcdefghijklmnop12345", "xyz123", "Secret1", "MIIabc"):
        assert secret not in out
    assert redact({"api_key": "k", "nested": {"pwd": "p"}}) == {"api_key": "***REDACTED***",
                                                                "nested": {"pwd": "***REDACTED***"}}


def test_index_benchmark_small(tmp_path, kdb):
    repo = tmp_path / "big"
    for i in range(300):
        d = repo / f"module{i % 20}"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"Screen{i}.java").write_text(f"public class Screen{i} {{\n  public void load{i}() {{}}\n}}\n")
    k = KnowledgeEngine(kdb)
    t0 = time.monotonic()
    s = k.index(1, repo)
    assert s["indexed"] == 300 and time.monotonic() - t0 < 10
    assert k.find_symbol(1, "Screen299")


def test_redaction_keeps_code_readable():
    # Found in the Bus Trip acceptance test: agents saw their own login code as ***REDACTED***.
    code = ('class LoginRequest(BaseModel):\n    password: str\n'
            'token = authorization.split(" ")[1]\n'
            'if not user or user["password"] != req.password:\n    raise HTTPException(401)\n')
    assert redact_text(code) == code
    out = redact_text('USERS = {"admin": {"password": "adminpass"}}\npassword: hunter2x\nDB_PASSWORD=abc\n')
    assert "adminpass" not in out and "hunter2x" not in out and "=abc" not in out
