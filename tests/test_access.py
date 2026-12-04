"""Record-level and field-level access policies, enforced in the API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aai.security.access import AccessError, validate_policy
from aai.security.directory import sync_user
from aai.web.server import create_app
from test_api import login


def test_policy_validation():
    assert validate_policy("defects", ["qa_engineer"], {"group_name": "$user.groups"}, ["description"]) == (
        ["qa_engineer"], {"group_name": "$user.groups"}, ["description"])
    for args, msg in [(("bugs", [], {"x": 1}, []), "resource"),
                      (("defects", ["administrator"], {"status": "open"}, []), "never restricted"),
                      (("defects", [], {"password": "x"}, []), "not a filterable field"),
                      (("defects", [], {"created_by": "$user.email"}, []), "Unknown reference"),
                      (("defects", [], {"status": {"$ne": 1}}, []), "plain value"),
                      (("defects", [], {}, ["project_id"]), "cannot be hidden"),
                      (("defects", [], {}, []), "needs a condition")]:
        with pytest.raises(AccessError, match=msg):
            validate_policy(*args)


@pytest.fixture
def setup(factory):
    u, o = factory.users, factory.orchestrator
    ops = o.create_project(name="Fleet ops", created_by="admin", department="Operations")
    fin = o.create_project(name="Fleet finance", created_by="admin", department="Finance")
    admin = u.create("admin", "Adm1n!Passw0rd", roles=["administrator"], projects=["*"])
    qa1 = u.create("qa1", "Qa!Engineer2026", roles=["qa_engineer"], projects=[ops, fin])
    qa2 = u.create("qa2", "Qa!Engineer2027", roles=["qa_engineer"], projects=[ops, fin])
    sup = u.create("sup", "Supp0rt!Eng2026", roles=["support_engineer"], projects=[ops, fin])
    u.update(qa1.id, groups=["Depot A"], department="Operations")
    u.update(qa2.id, groups=["Depot B"], department="Operations")
    u.update(sup.id, department="Operations")
    d = factory.defects
    a1 = d.create(ops, title="Trip saved twice in depot A", actor="admin", group_name="Depot A",
                  description="steps with driver phone")
    b1 = d.create(ops, title="Bus list slow in depot B", actor="admin", group_name="depot b")
    d.create(ops, title="Unassigned defect for everyone", actor="qa2")
    factory.support.create_ticket(ops, summary="Cannot print trip sheet", user="sup", contact="omar@fleet.local")
    return {"ops": ops, "fin": fin, "a1": a1["id"], "b1": b1["id"], "admin": admin}


def test_group_department_and_field_level_policies(factory, setup):
    s = setup
    with TestClient(create_app(factory, start_workers=False)) as c:
        login(c, "qa1", "Qa!Engineer2026")
        assert c.get("/api/access-policies").status_code == 403  # only user managers configure policies
        before = c.get(f"/api/projects/{s['ops']}/defects").json()
        assert len(before) == 3 and before[0].get("description") is not None  # no policy yet: project-level only
        login(c, "admin", "Adm1n!Passw0rd")
        r = c.post("/api/access-policies", json={"resource": "defects", "roles": ["qa_engineer"],
                                                 "condition": {"group_name": "$user.groups"},
                                                 "hidden_fields": ["description"],
                                                 "description": "QA sees only the defects of their depot"})
        assert r.status_code == 200, r.text
        own = c.post("/api/access-policies", json={"resource": "defects", "roles": ["qa_engineer"],
                                                   "condition": {"created_by": "$user.username"}}).json()
        assert c.post("/api/access-policies", json={"resource": "defects", "roles": ["administrator"],
                                                    "condition": {"status": "open"}}).status_code == 400
        c.post("/api/access-policies", json={"resource": "support_tickets", "roles": ["support_engineer"],
                                             "condition": {}, "hidden_fields": ["contact"]})
        c.post("/api/access-policies", json={"resource": "projects", "roles": ["support_engineer"],
                                             "condition": {"department": "$user.department"}})
        assert len(c.get("/api/access-policies").json()["policies"]) == 4
        assert len(c.get(f"/api/projects/{s['ops']}/defects").json()) == 3  # administrators are never restricted

        login(c, "qa1", "Qa!Engineer2026")
        seen = c.get(f"/api/projects/{s['ops']}/defects").json()
        assert [x["id"] for x in seen] == [s["a1"]] and "description" not in seen[0]
        assert c.post(f"/api/defects/{s['b1']}/status", json={"status": "rejected"}).status_code == 404
        login(c, "qa2", "Qa!Engineer2027")  # group match is case-insensitive; own defects via the 2nd policy
        assert {x["title"] for x in c.get(f"/api/projects/{s['ops']}/defects").json()} == {
            "Bus list slow in depot B", "Unassigned defect for everyone"}

        login(c, "sup", "Supp0rt!Eng2026")
        assert [p["name"] for p in c.get("/api/projects").json()] == ["Fleet ops"]
        assert c.get(f"/api/projects/{s['fin']}").status_code == 404  # other department: not even its existence
        tickets = c.get(f"/api/projects/{s['ops']}/support").json()["tickets"]
        assert tickets and "contact" not in tickets[0] and tickets[0]["summary"] == "Cannot print trip sheet"

        login(c, "admin", "Adm1n!Passw0rd")
        assert c.post(f"/api/access-policies/{own['id']}/enabled", json={"enabled": False}).json()["enabled"] is False
        login(c, "qa2", "Qa!Engineer2027")
        assert [x["title"] for x in c.get(f"/api/projects/{s['ops']}/defects").json()] == ["Bus list slow in depot B"]
    acts = {e["action"] for e in factory.audit.list(limit=200)}
    assert {"access_policy.create", "access_policy.enabled", "access.record_denied"} <= acts


def test_directory_groups_are_kept_as_short_names(factory):
    user = sync_user(factory.db, factory.users, source="ldap", username="omar", display_name="Omar", email=None,
                     roles=["qa_engineer"], projects=[], audit=factory.audit,
                     groups=["CN=Depot A,OU=Groups,DC=fleet,DC=local", "AAI-QA"])
    assert user.groups == ["AAI-QA", "Depot A"]
