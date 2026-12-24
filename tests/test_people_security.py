"""Second factor, roles of the organization, stand-ins for approvals."""

import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from aai.approvals.engine import ApprovalError
from aai.security import rbac
from aai.security.auth import AuthError
from aai.security.second_factor import STEP, SecondFactorNeeded, code_at
from aai.web.server import create_app

PW = "Str0ng!Passw0rd#1"


@pytest.fixture
def site(factory):
    factory.users.create("admin", PW, roles=["administrator"], projects=["*"])
    app = create_app(factory, start_workers=False)
    opened = []

    def sign_in(name, **more):
        c = TestClient(app)
        opened.append(c)
        r = c.post("/api/auth/login", json={"username": name, "password": PW, **more})
        c.answer = r
        if r.status_code == 200:
            c.headers["X-CSRF-Token"] = r.json()["csrf"]
        return c
    yield sign_in
    for r in factory.own_roles.list():
        factory.db.execute("DELETE FROM own_roles")
    factory.own_roles.apply()


def test_the_codes_are_the_ones_of_the_standard():
    # RFC 6238, appendix B (the last six digits)
    key = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert [code_at(key, s // 30) for s in (59, 1111111109, 1234567890, 20000000000)] == ["287082", "081804", "005924", "353130"]


def test_sign_in_with_a_second_factor(site, factory):
    c, other = site("admin"), site("admin")
    assert c.post("/api/auth/second-factor", json={"password": "wrong"}).status_code == 400
    key = c.post("/api/auth/second-factor", json={"password": PW}).json()["key"]
    assert site("admin").answer.status_code == 200  # not on until the first right code
    now = int(time.time() // STEP)
    recovery = c.post("/api/auth/second-factor/confirm", json={"code": code_at(key, now - 1)}).json()["recovery_codes"]
    assert len(recovery) == 8 and c.get("/api/auth/me").json()["second_factor"] is True
    assert other.get("/api/auth/me").status_code == 401  # opened without it
    r = site("admin").answer
    assert r.status_code == 401 and r.json()["second_factor"] is True
    assert site("admin", code=code_at(key, now - 1)).answer.status_code == 401  # used
    assert site("admin", code=code_at(key, now)).answer.status_code == 200
    assert site("admin", code=code_at(key, now)).answer.status_code == 401
    assert site("admin", code=recovery[0].upper()).answer.status_code == 200
    assert site("admin", code=recovery[0]).answer.status_code == 401
    stored = str(factory.db.query("SELECT * FROM second_factors")) + str(factory.audit.list(limit=100))
    assert key not in stored and recovery[1] not in stored
    assert c.request("DELETE", "/api/auth/second-factor", json={"password": PW}).status_code == 400  # needs a code too
    assert c.request("DELETE", "/api/auth/second-factor", json={"password": PW, "code": recovery[1]}).status_code == 200
    assert site("admin").answer.status_code == 200


def test_five_wrong_codes_stop_also_the_right_one(factory):
    u = factory.users.create("ann", PW, roles=["viewer"])
    sf = factory.second_factor
    clock = [1_000_000 * STEP]
    sf.clock = lambda: clock[0]
    key = sf.begin(u)["key"]
    sf.confirm(u, code_at(key, 1_000_000))
    with pytest.raises(SecondFactorNeeded):
        sf.verify(u, "")
    clock[0] += 10 * STEP
    right = code_at(key, 1_000_010)
    wrong = "000000" if right != "000000" else "111111"
    for _ in range(5):
        with pytest.raises(AuthError, match="wrong"):
            sf.verify(u, wrong)
    with pytest.raises(AuthError, match="15 minutes"):
        sf.verify(u, right)
    factory.db.execute("UPDATE second_factors SET locked_until=?", ((datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),))
    sf.verify(u, right)


def test_a_role_can_require_it_and_an_administrator_can_reset_it(site, factory):
    factory.settings.update({"security": {"second_factor_roles": ["release_manager"]}})
    u = factory.users.create("rel", PW, roles=["release_manager"], projects=["*"])
    c = site("rel")
    assert c.answer.json()["second_factor_needed"] is True and c.get("/api/projects").status_code == 403
    key = c.post("/api/auth/second-factor", json={"password": PW}).json()["key"]
    assert c.post("/api/auth/second-factor/confirm", json={"code": code_at(key, int(time.time() // STEP))}).status_code == 200
    assert c.get("/api/projects").status_code == 200
    assert c.delete(f"/api/users/{u.id}/second-factor").status_code == 403
    admin = site("admin")
    assert next(x for x in admin.get("/api/users").json()["users"] if x["username"] == "rel")["second_factor"] is True
    assert admin.delete(f"/api/users/{u.id}/second-factor").status_code == 200
    assert c.get("/api/projects").status_code == 403  # must set it up again
    assert admin.delete(f"/api/users/{factory.users.get(1).id}/second-factor").status_code == 400  # not one's own


def test_a_role_of_the_organization(site, factory):
    admin = site("admin")
    pid = factory.orchestrator.create_project(name="P", created_by="admin")
    for name, body in [("developer", {}), ("Chief", {}), ("chief", {"permissions": ["users.manage"]}), ("chief", {"permissions": ["fly"]}), ("chief", {"stages": ["moon"]}), ("chief", {"permissions": ["*"]})]:
        assert admin.put(f"/api/roles/{name}", json=body).status_code == 400, (name, body)
    assert admin.put("/api/roles/chief", json={"permissions": ["project.read"], "stages": ["architecture", "po_acceptance"]}).status_code == 200
    u = admin.post("/api/users", json={"username": "cleo", "password": PW, "roles": ["chief"], "projects": [pid]})
    assert u.status_code == 200
    factory.db.execute("UPDATE users SET must_change_password=0")
    cleo = site("cleo")
    assert set(cleo.answer.json()["permissions"]) == {"dashboard.view", "project.read", "approval.decide"}
    aid = factory.approvals.request(project_id=pid, stage="architecture", title="A", artifact_ref="a", artifact_sha="s", requested_by="x")
    assert cleo.post(f"/api/approvals/{aid}/decide", json={"decision": "approve", "artifact_sha": "s"}).json()["status"] == "approved"
    assert "chief" in rbac.CONFIRMERS["po_acceptance"] and cleo.put("/api/roles/chief", json={}).status_code == 403
    r = admin.delete("/api/roles/chief")
    assert r.status_code == 400 and "cleo" in r.text
    admin.patch(f"/api/users/{u.json()['id']}", json={"roles": ["viewer"]})
    assert admin.delete("/api/roles/chief").status_code == 200
    assert "chief" not in rbac.ROLE_PERMISSIONS and "chief" not in rbac.STAGE_APPROVERS["architecture"]
    assert admin.delete("/api/roles/chief").status_code == 404 and admin.delete("/api/roles/viewer").status_code == 404
    assert rbac.STAGE_APPROVERS["architecture"] == {"technical_lead"}


@pytest.fixture
def desk(factory):
    f = factory
    f.users.create("admin", PW, roles=["administrator"], projects=["*"])
    pid = f.orchestrator.create_project(name="P", created_by="admin")
    people = {n: f.users.create(n, PW, roles=[r], projects=[pid]) for n, r in
              [("lead", "technical_lead"), ("lead2", "technical_lead"), ("dev", "qa_lead"), ("other", "security_engineer"), ("view", "viewer")]}

    def ask(stage="architecture", by="x", **kw):
        return f.approvals.request(project_id=pid, stage=stage, title="A", artifact_ref="a", artifact_sha=f"s{time.time_ns()}", requested_by=by, **kw)

    def decide(aid, who, what="approve"):
        return f.approvals.decide(aid, people[who], what, artifact_sha=f.approvals.get(aid)["artifact_hash"], comment="c")

    def lend(a, b, start=-1, end=1, **kw):
        now = datetime.now(timezone.utc)
        return f.approvals.name_stand_in(people[a], b, starts_at=(now + timedelta(days=start)).isoformat(), ends_at=(now + timedelta(days=end)).isoformat(), **kw)
    f.desk = (people, ask, decide, lend, pid)
    return f


def test_a_stand_in_decides_and_both_names_are_kept(desk):
    people, ask, decide, lend, _ = desk.desk
    aid = ask()
    with pytest.raises(ApprovalError):
        decide(aid, "dev")
    sid = lend("lead", "dev", stages=["architecture"])
    assert "dev" in desk.approvals.approvers(desk.approvals.get(aid))
    assert decide(aid, "dev") == "approved"
    d = desk.approvals.get(aid)["decisions"][0]
    assert (d["username"], d["on_behalf_of"], d["role"]) == ("dev", "lead", "technical_lead")
    with pytest.raises(ApprovalError):
        decide(ask("technology"), "dev")  # another stage
    with pytest.raises(LookupError):
        desk.approvals.end_stand_in(sid, people["other"])
    desk.approvals.end_stand_in(sid, people["lead"])
    with pytest.raises(ApprovalError):
        decide(ask(), "dev")


def test_a_stand_in_cannot_do_more_than_the_absent_person(desk):
    people, ask, decide, lend, pid = desk.desk
    for bad in (lambda: lend("lead", "lead"), lambda: lend("lead", "view"), lambda: lend("lead", "ghost"), lambda: lend("lead", "dev", end=-0.5),
                lambda: lend("lead", "dev", end=200), lambda: lend("lead", "dev", stages=["production_release"]), lambda: lend("view", "dev")):
        with pytest.raises(ApprovalError):
            bad()
    lend("lead", "dev")
    with pytest.raises(ApprovalError, match="only hand over"):  # not passed on
        lend("dev", "other", stages=["architecture"])
    with pytest.raises(ApprovalError):
        decide(ask(by="lead"), "dev")  # what the absent person asked for
    with pytest.raises(ApprovalError):
        decide(ask(by="dev"), "dev")
    two = ask(policy={"type": "count", "count": 2})
    assert decide(two, "lead") == "pending"
    with pytest.raises(ApprovalError):  # the same authority twice
        decide(two, "dev")
    assert decide(two, "lead2") == "approved"
    turned = ask(policy={"type": "count", "count": 2})
    assert decide(turned, "dev") == "pending"
    with pytest.raises(ApprovalError, match="stand-in has already"):
        decide(turned, "lead")
    desk.db.execute("UPDATE users SET active=0 WHERE username='lead'")
    with pytest.raises(ApprovalError):
        decide(ask(), "dev")


def test_a_stand_in_for_later_does_not_count_yet(desk):
    _, ask, decide, lend, _ = desk.desk
    lend("lead", "dev", start=1, end=2)
    with pytest.raises(ApprovalError):
        decide(ask(), "dev")
