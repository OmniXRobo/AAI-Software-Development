"""Checks a running generated application from outside, only through its addresses. The same checks for every back end.

``run`` gives one line for each check: name, passed or failed, and what was seen. A back end counts as supported only when the three
reference applications pass here (tests/test_generators.py)."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx

ADMIN, PASSWORD = ("admin", "First-Password-42"), "Check-the-App-42"


class Client:
    def __init__(self, base: str, username: str, password: str = PASSWORD) -> None:
        self.http = httpx.Client(base_url=base + "/api/", timeout=60, trust_env=False)
        self.username = username
        got = self.http.post("login", json={"username": username, "password": password})
        self.token = got.json().get("token", "") if got.status_code == 200 else ""
        self.http.cookies.clear()
        self.http.headers["Authorization"] = f"Bearer {self.token}"

    def ask(self, method: str, path: str, body: Any = None, **more: Any) -> tuple[int, Any]:
        r = self.http.request(method, path, json=body, **more)
        return r.status_code, r.json() if "json" in r.headers.get("content-type", "") else r.content

    def new(self, entity: str, key: str = "", **values: Any) -> dict[str, Any]:
        status, got = self.ask("POST", f"records/{entity}", {"values": values}, headers={"Idempotency-Key": key} if key else {})
        assert status == 201, f"{self.username} creates {entity}: {status} {got}"
        return got

    def get(self, entity: str, i: int) -> dict[str, Any]:
        status, got = self.ask("GET", f"records/{entity}/{i}")
        assert status == 200, f"{self.username} reads {entity} {i}: {status} {got}"
        return got

    def act(self, entity: str, i: int, action: str, comment: str = "", to: str = "", version: int | None = None) -> tuple[int, Any]:
        if version is None:
            status, seen = self.ask("GET", f"records/{entity}/{i}")
            version = seen["version"] if status == 200 else 0
        return self.ask("POST", f"records/{entity}/{i}/actions/{action}", {"version": version, "comment": comment, "to": to})

    def ids(self, entity: str, **ask: Any) -> list[int]:
        status, got = self.ask("GET", f"records/{entity}", params={k: json.dumps(v) if k == "filter" else v for k, v in ask.items()})
        assert status == 200, f"{self.username} lists {entity}: {status} {got}"
        return [r["id"] for r in got["items"]]


def refused(got: tuple[int, Any], status: int, code: str = "", **fields: str) -> None:
    seen = got[1].get("error", {}) if isinstance(got[1], dict) else {}
    assert got[0] == status and (not code or seen.get("code") == code), f"expected {status} {code}, got {got[0]} {got[1]}"
    for f, c in fields.items():
        assert seen["fields"].get(f) == c, f"expected {f}={c}, got {seen['fields']}"


def equal(got: Any, wanted: Any, what: str = "") -> None:
    assert got == wanted, f"{what}: expected {wanted!r}, got {got!r}"


class World:
    """Two companies, the first with a branch and two departments, and people in them."""

    def __init__(self, base: str, app: dict[str, Any] | None = None) -> None:
        self.base, self.people = base, {}
        # An account needs a choice for every kind of data limit that is required; 0 means all.
        self.limits = {"limits": x} if (x := {k["entity"]: [0] for k in (app or {}).get("data_limits", []) if k["required"]}) else {}
        self.admin = Client(base, *ADMIN)
        assert self.admin.token, "the first account cannot sign in"
        self.units: dict[str, int] = {}
        for kind, code, parent in (("company", "A", None), ("branch", "A-DXB", "A"), ("department", "A-SALES", "A-DXB"), ("department", "A-IT", "A-DXB"),
                                   ("branch", "A-AUH", "A"), ("company", "B", None)):
            status, got = self.admin.ask("POST", "units", {"kind": kind, "code": code, "name": f"Unit {code}", "parent": self.units.get(parent or "")})
            assert status == 200, f"unit {code}: {status} {got}"
            self.units = {u["code"]: u["id"] for u in got}

    def person(self, username: str, unit: str, *roles: str, until: str | None = None) -> Client:
        status, got = self.admin.ask("POST", "users", {"username": username, "name": username.title(), "password": PASSWORD, "must_change": False,
                                                       "org": self.units[unit], "roles": [{"role": r, "until": until} for r in roles], **self.limits})
        assert status == 200, f"account {username}: {status} {got}"
        self.people[username] = Client(self.base, username)
        return self.people[username]


def places(c: Client) -> dict[str, int]:
    """Two countries with an emirate, a city and an area each."""
    out = {}
    for country, emirate, city, area in (("UAE", "Dubai", "Dubai City", "Deira"), ("Oman", "Muscat", "Muscat City", "Ruwi")):
        out[country] = c.new("country", name=country, name_ar="دولة")["id"]
        out[emirate] = c.new("emirate", country=out[country], name=emirate)["id"]
        out[city] = c.new("city", emirate=out[emirate], name=city)["id"]
        out[area] = c.new("area", city=out[city], name=area)["id"]
    return out


Check = tuple[str, Callable[[], None]]


def security(w: World, app: dict[str, Any]) -> list[Check]:
    def without_session() -> None:
        bare = httpx.Client(base_url=w.base + "/api/", timeout=30, trust_env=False)
        for path in ("meta", "users", "audit", "dashboard", "notes", *(f"records/{n}" for n in app["entities"])):
            equal(bare.get(path).status_code, 401, path)
        equal(bare.post("login", json={"username": "admin", "password": "wrong"}).status_code, 401, "wrong password")
        equal(bare.get("health").status_code, 200, "health")

    def cookie() -> None:
        c = httpx.Client(base_url=w.base + "/api/", timeout=30, trust_env=False)
        got = c.post("login", json={"username": ADMIN[0], "password": ADMIN[1]})
        told = got.headers["set-cookie"].lower()
        assert "httponly" in told and "samesite=strict" in told, told
        equal(c.get("meta").status_code, 200, "cookie reads")
        equal(c.post("notes/seen").status_code, 403, "cookie without the header changes nothing")
        equal(c.post("notes/seen", headers={"X-Requested-With": "app"}).status_code, 200, "cookie with the header")
        equal(c.post("logout", headers={"X-Requested-With": "app"}).status_code, 200, "sign out")
        equal(httpx.get(w.base + "/api/meta", headers={"Authorization": "Bearer " + got.json()["token"]}, trust_env=False).status_code, 401, "session after sign-out")

    def headers() -> None:
        got = httpx.get(w.base + "/api/health", trust_env=False).headers
        equal(got.get("x-content-type-options"), "nosniff")
        assert "frame-ancestors 'none'" in got.get("content-security-policy", ""), "Content-Security-Policy"

    def nobody() -> None:
        c = w.person("nobody", "A-IT")
        for n, e in app["entities"].items():
            refused(c.ask("POST", f"records/{n}", {"values": {}}), 403)
            equal(c.ask("GET", f"records/{n}")[0], 200 if "*" in e["access"]["read"] else 403, n)
        for path in ("users", "audit"):
            refused(c.ask("GET", path), 403)
        refused(c.ask("POST", "units", {"kind": "company", "code": "X", "name": "X"}), 403)
        equal(sorted(c.ask("GET", "meta")[1]["entities"]), sorted(n for n, e in app["entities"].items() if "*" in e["access"]["read"]), "what the page shows")

    def administrator() -> None:
        some = next(n for n, e in app["entities"].items() if "*" not in e["access"]["read"])
        refused(w.admin.ask("GET", f"records/{some}"), 403)
        me = next(u for u in w.admin.ask("GET", "users")[1] if u["username"] == "admin")
        refused(w.admin.ask("PUT", f"users/{me['id']}", {"name": "admin", "roles": [{"role": next(iter(app["roles"]))}]}), 403)
        assert "pbkdf2" not in json.dumps(w.admin.ask("GET", "users")[1]), "a password hash is shown"
        assert any(a["action"] == "sign_in_failed" for a in w.admin.ask("GET", "audit?action=sign_in_failed")[1]["items"]), "failed sign-in is not recorded"

    def passwords() -> None:
        role = next(iter(app["roles"]))
        refused(w.admin.ask("POST", "users", {"username": "weak", "name": "Weak", "password": "short", "roles": [{"role": role}], **w.limits}), 422, "password")
        c = w.person("changer", "A-IT", role)
        other = Client(w.base, "changer")
        refused(c.ask("POST", "password", {"old": "wrong", "new": "Another-Password-1"}), 422, "password")
        equal(c.ask("POST", "password", {"old": PASSWORD, "new": "Another-Password-1"})[0], 200)
        equal(other.ask("GET", "meta")[0], 401, "the other session after the change")
        equal(c.ask("GET", "meta")[0], 200, "the own session after the change")
        w.person("guessed", "A-IT", role)
        for _ in range(5):
            Client(w.base, "guessed", "wrong")
        equal(Client(w.base, "guessed").token, "", "the account after five wrong passwords")

    def ends() -> None:
        c = w.person("former", "A-IT", next(iter(app["roles"])), until="2020-01-01T00:00:00")
        equal(c.ask("GET", "meta")[1]["person"]["roles"], [], "a role that has ended")

    def odd_requests() -> None:
        refused(w.admin.ask("GET", "records/sys_users"), 404)
        refused(w.admin.ask("GET", "records/nothing"), 404)
        assert w.admin.ask("POST", "records/" + next(iter(app["entities"])), {"wrong": 1})[0] in (400, 403), "a request without values"

    return [("Security: nothing without sign-in", without_session), ("Security: cookie and foreign pages", cookie), ("Security: headers", headers),
            ("Security: an account without a role", nobody), ("Security: administrator and business data are separate", administrator),
            ("Security: passwords and lock", passwords), ("Security: a role ends at its time", ends), ("Security: system tables cannot be reached", odd_requests)]


def hrms(w: World, set_back: Callable[[str, int, int], None]) -> list[Check]:
    hr, director = w.person("hana", "A-DXB", "hr_officer"), w.person("dora", "A", "hr_director")
    ali, ben = w.person("ali", "A-SALES", "employee"), w.person("ben", "A-SALES", "employee")
    mia, max_ = w.person("mia", "A-SALES", "manager"), w.person("max", "A-IT", "manager")
    foreign = w.person("fred", "B", "hr_officer")
    at = places(hr)
    address = {"country": at["UAE"], "emirate": at["Dubai"], "city": at["Dubai City"], "area": at["Deira"]}
    leave = {"starts_on": "2027-03-01", "ends_on": "2027-03-05", "days": 5}
    kind: dict[str, int] = {}

    def basic() -> None:
        kind["annual"] = hr.new("leave_type", name="Annual", yearly_days=30)["id"]
        equal(hr.get("leave_type", kind["annual"])["values"], {"name": "Annual", "paid": True, "yearly_days": 30}, "default value and types")
        refused(hr.ask("POST", "records/leave_type", {"values": {"name": "Annual", "yearly_days": 1}}), 422, "validation", name="duplicate")
        refused(hr.ask("POST", "records/leave_type", {"values": {"name": "x" * 61, "yearly_days": 366}}), 422, "validation", name="too_long", yearly_days="too_large")
        refused(hr.ask("POST", "records/leave_type", {"values": {"yearly_days": "many", "nothing": 1}}), 422, "validation", yearly_days="invalid", nothing="unknown")
        refused(hr.ask("POST", "records/leave_type", {"values": {"yearly_days": -1}}), 422, "validation", name="required", yearly_days="too_small")
        refused(ali.ask("POST", "records/leave_type", {"values": {"name": "Mine", "yearly_days": 9}}), 403)
        hr.new("leave_type", name="Study", yearly_days=5)
        equal([o["label"] for o in ali.ask("GET", "options/leave_request/leave_type")[1]], ["Annual", "Study"], "a list in its own order")

    def cascade() -> None:
        ask = lambda f, **p: [o["label"] for o in hr.ask("GET", f"options/employee/{f}", params={"parents": json.dumps(p)})[1]]  # noqa: E731
        equal(ask("country"), ["Oman", "UAE"])
        equal(ask("emirate"), [], "a dependent list before the choice above")
        equal(ask("emirate", country=at["UAE"]), ["Dubai"])
        equal(ask("city", emirate=at["Muscat"]), ["Muscat City"])
        refused(hr.ask("POST", "records/employee", {"values": {"code": "E0", "full_name": "X", "hired_on": "2026-01-01", **address, "emirate": at["Muscat"]}}), 422,
                "validation", emirate="dependent", city="dependent")
        one = hr.new("employee", code="E1", full_name="Aisha", hired_on="2026-01-01", **address)
        refused(hr.ask("PUT", f"records/employee/{one['id']}", {"version": 1, "values": {"country": at["Oman"]}}), 422, "validation", emirate="dependent")
        equal(one["labels"]["emirate"], "Dubai")

    def fields() -> None:
        made = hr.ids("employee", q="aisha")
        equal(len(made), 1, "search")
        i = made[0]
        refused(hr.ask("PUT", f"records/employee/{i}", {"version": 1, "values": {"salary": "9000"}}), 422, "validation", salary="not_permitted")
        got = director.ask("PUT", f"records/employee/{i}", {"version": 1, "values": {"salary": "12345.67"}})
        equal((got[0], got[1]["values"]["salary"], got[1]["version"]), (200, "12345.67", 2))
        refused(director.ask("PUT", f"records/employee/{i}", {"version": 2, "values": {"salary": "1.005"}}), 422, "validation", salary="invalid")
        equal(hr.get("employee", i)["values"]["salary"], "12345.67")
        assert "salary" not in w.admin.ask("GET", "meta")[1]["entities"].get("employee", {}).get("fields", {})
        both = w.person("maja", "A-DXB", "manager")
        refused(both.ask("GET", f"records/employee/{i}"), 404)  # a manager sees the own department; HR keeps the file in the branch
        refused(both.ask("GET", "records/employee", params={"filter": json.dumps([{"field": "salary", "op": ">", "value": 1}])}), 403)
        refused(both.ask("GET", "records/employee", params={"sort": "salary"}), 400)

    def conflict() -> None:
        i = hr.ids("employee")[0]
        v = hr.get("employee", i)["version"]
        equal(hr.ask("PUT", f"records/employee/{i}", {"version": v, "values": {"full_name": "Aisha Ali"}})[0], 200)
        refused(hr.ask("PUT", f"records/employee/{i}", {"version": v, "values": {"full_name": "Lost"}}), 409, "conflict")
        equal(hr.get("employee", i)["values"]["full_name"], "Aisha Ali")

        def change(n: int) -> int:
            return hr.ask("PUT", f"records/employee/{i}", {"version": v + 1, "values": {"full_name": f"Name {n}"}})[0]
        with ThreadPoolExecutor(6) as pool:
            got = sorted(pool.map(change, range(6)))
        equal(got, [200, 409, 409, 409, 409, 409], "six people save at once")

    def scope() -> None:
        i = hr.ids("employee")[0]
        refused(foreign.ask("GET", f"records/employee/{i}"), 404)
        equal(foreign.ids("employee"), [])
        mine = ali.new("leave_request", leave_type=kind["annual"], **leave)
        refused(ben.ask("GET", f"records/leave_request/{mine['id']}"), 404)
        refused(max_.ask("GET", f"records/leave_request/{mine['id']}"), 404)
        equal(mia.get("leave_request", mine["id"])["number"][:3], "LV-")
        refused(mia.ask("PUT", f"records/leave_request/{mine['id']}", {"version": 1, "values": {"days": 4}}), 403)
        equal(ali.ask("DELETE", f"records/leave_request/{mine['id']}", params={"version": 1})[0], 200)
        refused(ali.ask("GET", f"records/leave_request/{mine['id']}"), 404)

    def rules() -> None:
        refused(ali.ask("POST", "records/leave_request", {"values": {"leave_type": kind["annual"], **leave, "days": 31}}), 422, "rule")
        refused(ali.ask("POST", "records/leave_request", {"values": {"leave_type": kind["annual"], **leave, "ends_on": "2027-02-28"}}), 422, "rule")

    def approval() -> None:
        i = ali.new("leave_request", leave_type=kind["annual"], **leave)["id"]
        refused(mia.act("leave_request", i, "confirm"), 409, "wrong_state")
        equal(ali.act("leave_request", i, "submit")[1]["state"], "submitted")
        refused(ali.ask("PUT", f"records/leave_request/{i}", {"version": 2, "values": {"days": 1}}), 409, "locked")
        refused(ali.act("leave_request", i, "confirm"), 403, "not_permitted")
        assert any(n["record_id"] == i for n in mia.ask("GET", "notes")[1]), "the manager got no message"
        assert not any(n["record_id"] == i for n in max_.ask("GET", "notes")[1]), "a manager of another department got the message"
        equal(mia.act("leave_request", i, "confirm")[1]["pending"]["action"], "confirm")
        assert any(t["id"] == i for t in hr.ask("GET", "dashboard")[1]["tasks"]), "HR does not see the task"
        refused(mia.act("leave_request", i, "approve"), 403, "same_person")
        refused(foreign.act("leave_request", i, "approve"), 404)
        equal(hr.act("leave_request", i, "approve")[1]["state"], "approved")
        equal([h["action"] for h in ali.get("leave_request", i)["history"]], ["start", "submit", "confirm", "approve", "confirm"])
        refused(ali.act("leave_request", i, "cancel"), 409, "comment")
        equal(ali.act("leave_request", i, "cancel", "plans changed")[1]["state"], "cancelled")
        refused(ali.act("leave_request", i, "reopen", "again"), 403)
        equal(director.act("leave_request", i, "reopen", "by mistake")[1]["state"], "draft")

    def long_leave() -> None:
        i = ali.new("leave_request", leave_type=kind["annual"], starts_on="2027-05-01", ends_on="2027-05-20", days=20)["id"]
        ali.act("leave_request", i, "submit")
        mia.act("leave_request", i, "confirm")
        equal(hr.act("leave_request", i, "approve")[1]["state"], "submitted", "more than 14 days need the director too")
        refused(hr.act("leave_request", i, "approve"), 403)
        refused(director.act("leave_request", i, "reject"), 409, "comment")
        equal(director.act("leave_request", i, "reject", "too long")[1]["state"], "draft")

    def delegation() -> None:
        i = ali.new("leave_request", leave_type=kind["annual"], **leave)["id"]
        ali.act("leave_request", i, "submit")
        mia.act("leave_request", i, "confirm")
        refused(hr.act("leave_request", i, "delegate", to="nobody-here"), 422)
        refused(ben.ask("GET", f"records/leave_request/{i}"), 404)
        equal(hr.act("leave_request", i, "delegate", to="ben")[0], 200)
        equal(ben.act("leave_request", i, "approve")[1]["state"], "approved")
        equal(max_.ids("leave_request"), [])
        refused(mia.ask("POST", "substitute", {"username": "max", "until": "2020-01-01T00:00:00"}), 422)
        equal(mia.ask("POST", "substitute", {"username": "ben", "until": later(5)})[1]["roles"], ["manager"])
        assert "manager" in ben.ask("GET", "meta")[1]["person"]["roles"], "the substitute has the role"

    def time_limits() -> None:
        i = ali.new("leave_request", leave_type=kind["annual"], **leave)["id"]
        ali.act("leave_request", i, "submit")
        set_back("leave_request", i, 241)
        equal(ali.get("leave_request", i)["state"], "draft", "after 240 hours without an answer")
        ali.act("leave_request", i, "submit")
        mia.act("leave_request", i, "confirm")
        set_back("leave_request", i, 49)
        got = director.get("leave_request", i)
        equal(got["pending"]["escalated"], True, "after 48 hours without a decision")
        equal(director.act("leave_request", i, "approve")[1]["state"], "approved")

    def repeated() -> None:
        first = ali.new("leave_request", key="once-1", leave_type=kind["annual"], **leave)
        equal(ali.new("leave_request", key="once-1", leave_type=kind["annual"], **leave)["id"], first["id"], "the same request again")
        refused(ali.ask("POST", "records/leave_request", {"values": {**leave, "leave_type": kind["annual"], "days": 3}}, headers={"Idempotency-Key": "once-1"}), 422, "idempotency")
        with ThreadPoolExecutor(5) as pool:
            made = list(pool.map(lambda _: ali.new("leave_request", key="once-2", leave_type=kind["annual"], **leave)["id"], range(5)))
        equal(len(set(made)), 1, "five times at once")

    def tables() -> None:
        rows = "code,full_name,hired_on,country,emirate,city\n" + "".join(f"I{n:03d},Import {n:03d},2026-02-01,UAE,Dubai,Dubai City\n" for n in range(60))
        got = hr.ask("POST", "records/employee/import", {"csv": rows + "I001,Twice,2026-02-01,UAE,Dubai,Dubai City\n"})[1]
        equal((got["imported"], got["errors"][0]["line"], got["errors"][0]["fields"]), (0, 62, {"code": "duplicate"}), "one wrong line, nothing is taken over")
        equal(hr.ask("POST", "records/employee/import", {"csv": rows, "try": True})[1]["imported"], 0, "a trial")
        equal(hr.ids("employee", q="Import"), [])
        equal(hr.ask("POST", "records/employee/import", {"csv": rows})[1]["imported"], 60)
        status, got = hr.ask("GET", "records/employee", params={"q": "import", "size": 25, "page": 3, "sort": "code", "dir": "asc"})
        equal((got["total"], [r["values"]["code"] for r in got["items"]]), (60, [f"I{n:03d}" for n in range(50, 60)]), "page 3")
        equal(len(hr.ids("employee", filter=[{"field": "code", "op": "in", "value": ["I001", "I002"]}, {"field": "hired_on", "op": "<", "value": "2026-02-02"}])), 2)
        equal(hr.ids("employee", q="100%"), [], "a sign of LIKE is an ordinary sign")
        equal(hr.ids("employee", q="' OR 1=1 --"), [])
        refused(hr.ask("GET", "records/employee", params={"sort": "code; drop table employee"}), 400)
        hr.new("employee", code="F1", full_name="=1+1", hired_on="2026-01-01", **address)
        out = hr.ask("GET", "records/employee/export", params={"q": "=1+1"})[1].decode("utf-8-sig")
        assert "'=1+1" in out and out.startswith("id,code,full_name") and "Dubai City" in out, out
        maja = w.people["maja"].ask("GET", "records/employee/export")[1].decode("utf-8-sig")
        assert "salary" not in maja, "the export shows a hidden field"

    def files() -> None:
        i = hr.ids("employee")[0]
        put = lambda name, text: hr.ask("POST", f"records/employee/{i}/files", {"name": name, "content": base64.b64encode(text).decode()})  # noqa: E731
        put("contract.pdf", b"%PDF-1.4 one")
        got = put("contract.pdf", b"%PDF-1.4 two")[1]
        equal([f["version"] for f in got], [2, 1], "versions")
        equal(hr.ask("GET", f"records/employee/{i}/files/{got[1]['id']}")[1], b"%PDF-1.4 one")
        for name in ("run.exe", "../x.pdf", "a/b.pdf", ".pdf"):
            refused(put(name, b"x"), 422, "file")
        refused(foreign.ask("GET", f"records/employee/{i}/files/{got[0]['id']}"), 404)

    def reports() -> None:
        total = {r["group"]: r["value"] for r in hr.ask("GET", "reports/leave_by_state")[1]["rows"]}
        assert int(total["approved"]) >= 2, total
        equal(hr.ask("GET", "reports/salary_total")[1]["rows"][0]["value"], "12345.67")
        refused(ali.ask("GET", "reports/salary_total"), 403)
        equal(foreign.ask("GET", "reports/leave_by_state")[1]["rows"], [], "a report of another company")

    def trail() -> None:
        i = hr.ids("employee", filter=[{"field": "code", "op": "=", "value": "E1"}])[0]
        lines = director.ask("GET", f"records/employee/{i}/audit")[1]
        equal(next(x["changes"]["salary"] for x in lines if "salary" in x["changes"]), [None, "12345.67"])
        equal(lines[-1]["action"], "create")
        views = ali.ask("POST", "views/leave_request", {"name": "Mine", "settings": {"sort": "days"}})[1]
        equal([v["name"] for v in views], ["Mine"])
        equal(ben.ask("GET", "views/leave_request")[1], [], "views of another person")
        refused(hr.ask("DELETE", f"records/country/{at['UAE']}", params={"version": 1}), 409, "in_use")

    return [("Values: types, limits, required, duplicates", basic), ("Dependent lists: country, emirate, city, area", cascade), ("Fields: read and write by role", fields),
            ("Two people change the same record", conflict), ("Records: own, department, company", scope), ("Business rules", rules),
            ("Workflow: approval, cancel, reopen", approval), ("Workflow: conditional second approval, reject", long_leave),
            ("Workflow: delegate and substitute", delegation), ("Workflow: time limit and escalation", time_limits), ("A repeated request works once", repeated),
            ("Tables: import, export, pages, search, filter", tables), ("Attached files with versions", files), ("Reports by role and scope", reports),
            ("Audit, saved views, records in use", trail)]


def later(days: int) -> str:
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def procurement(w: World, set_back: Callable[[str, int, int], None]) -> list[Check]:
    rita, mark = w.person("rita", "A-IT", "requester"), w.person("mark", "A-IT", "manager")
    bob, fay, finn = w.person("bob", "A-DXB", "buyer"), w.person("fay", "A", "finance"), w.person("finn", "A", "finance")
    dan, audi = w.person("dan", "A", "director"), w.person("audi", "B", "auditor")
    suppliers: dict[str, int] = {}

    def request(*lines: tuple[int, str], **more: Any) -> int:
        i = rita.new("purchase_request", subject="Laptops", needed_on="2027-01-10", **more)["id"]
        for n, (quantity, price) in enumerate(lines):
            rita.new("request_line", purchase_request=i, item=f"Item {n}", quantity=quantity, unit_price=price)
        return i

    def totals() -> None:
        suppliers["good"] = bob.new("supplier", name="Good Trading", trade_licence="TL-1", licence_until="2028-01-01", bank_account="AE07")["id"]
        suppliers["bad"] = bob.new("supplier", name="Bad Trading", trade_licence="TL-2", licence_until="2028-01-01", blocked=True)["id"]
        i = request((3, "19.99"), (7, "0.1"))
        equal(rita.get("purchase_request", i)["values"]["total"], "60.67", "3 x 19.99 + 7 x 0.1")
        line = rita.ask("GET", "records/request_line", params={"filter": json.dumps([{"field": "purchase_request", "op": "=", "value": i}])})[1]["items"][0]
        rita.ask("PUT", f"records/request_line/{line['id']}", {"version": line["version"], "values": {"quantity": 10}})
        equal(rita.ask("DELETE", f"records/request_line/{line['id']}", params={"version": line["version"]})[0], 409, "an old version")
        equal(rita.ask("DELETE", f"records/request_line/{line['id']}", params={"version": line["version"] + 1})[0], 200)
        assert rita.get("purchase_request", i)["values"]["total"] in ("59.97", "0.7"), "the total after a line is gone"
        refused(rita.ask("POST", "records/purchase_request", {"values": {"subject": "X", "needed_on": "2027-01-01", "total": "1"}}), 422, "validation", total="not_permitted")
        refused(rita.ask("POST", "records/request_line", {"values": {"purchase_request": i, "item": "X", "quantity": 0, "unit_price": "-1"}}), 422, "validation",
                quantity="too_small", unit_price="too_small")

    def rules() -> None:
        refused(rita.ask("POST", "records/purchase_request", {"values": {"subject": "X", "needed_on": "2027-01-01", "supplier": suppliers["bad"]}}), 422, "rule")
        got = rita.new("purchase_request", subject="Fast", needed_on="2027-01-01", supplier=suppliers["good"], priority="urgent")
        equal([x["rule"] for x in got["warnings"]], ["PR-URGENT"], "a warning does not stop")
        refused(rita.act("purchase_request", got["id"], "submit"), 409, "condition")

    def small() -> None:
        i = request((1, "10000.00"))
        rita.act("purchase_request", i, "submit")
        refused(rita.ask("POST", "records/request_line", {"values": {"purchase_request": i, "item": "Late", "quantity": 1, "unit_price": "1"}}), 409, "locked")
        equal(bob.act("purchase_request", i, "authorize")[1]["pending"]["steps"].__len__(), 1)
        equal(mark.act("purchase_request", i, "approve")[1]["state"], "approved")
        equal(bob.act("purchase_request", i, "order")[1]["state"], "ordered")
        refused(bob.act("purchase_request", i, "cancel", "no"), 409, "wrong_state")

    def large() -> None:
        i = request((1, "50000.01"))
        rita.act("purchase_request", i, "submit")
        equal([s["role"] for s in bob.act("purchase_request", i, "authorize")[1]["pending"]["steps"]], ["manager", "finance", "director"])
        refused(fay.act("purchase_request", i, "approve"), 403)
        mark.act("purchase_request", i, "approve")
        fay.act("purchase_request", i, "approve")
        equal(dan.act("purchase_request", i, "approve")[1]["state"], "approved")
        refused(bob.act("purchase_request", i, "approve"), 409, "nothing_pending")

    def withdraw() -> None:
        i = request((1, "20.00"))
        rita.act("purchase_request", i, "submit")
        bob.act("purchase_request", i, "authorize")
        equal(bob.act("purchase_request", i, "withdraw")[1]["pending"], None)
        with ThreadPoolExecutor(4) as pool:
            v = bob.get("purchase_request", i)["version"]
            got = sorted(pool.map(lambda _: bob.act("purchase_request", i, "authorize", version=v)[0], range(4)))
        equal(got, [200, 409, 409, 409], "four times the same step at once")
        mark.act("purchase_request", i, "reject", "wrong item")
        equal(rita.get("purchase_request", i)["state"], "draft")

    def reversal() -> None:
        equal([o["id"] for o in fay.ask("GET", "options/payment/supplier")[1]], [suppliers["good"]], "a list with only what its condition allows")
        pay = {"reference": "INV-0", "amount": "10.00", "paid_on": "2027-01-02"}
        refused(fay.ask("POST", "records/payment", {"values": {**pay, "supplier": suppliers["bad"]}}), 422, "validation", supplier="not_found")
        i = fay.new("payment", supplier=suppliers["good"], reference="INV-1", amount="1500.50", paid_on="2027-01-02")["id"]
        refused(dan.ask("POST", f"records/payment/{i}/reverse", {"comment": "x"}), 409, "not_reversible")
        fay.act("payment", i, "post")
        refused(fay.act("payment", i, "approve"), 403, "same_person")
        equal(finn.act("payment", i, "approve")[1]["state"], "posted")
        before = fay.get("payment", i)
        refused(fay.ask("PUT", f"records/payment/{i}", {"version": before["version"], "values": {"amount": "1"}}), 409, "locked")
        refused(fay.ask("DELETE", f"records/payment/{i}", params={"version": before["version"]}), 409, "locked")
        refused(fay.ask("POST", f"records/payment/{i}/reverse", {"comment": "wrong supplier"}), 409, "not_reversible")
        refused(dan.ask("POST", f"records/payment/{i}/reverse", {"comment": " "}), 409, "comment")
        back = dan.ask("POST", f"records/payment/{i}/reverse", {"comment": "wrong supplier"})[1]
        equal((back["values"]["amount"], back["reverses"], back["state"]), ("-1500.5", i, "posted"))
        after = fay.get("payment", i)
        equal((after["values"], after["version"]), (before["values"], before["version"]), "the posted record itself")
        refused(dan.ask("POST", f"records/payment/{i}/reverse", {"comment": "again"}), 409, "not_reversible")
        equal(before["number"].startswith("PAY-") and back["number"] > before["number"], True, "numbers")

    def fields() -> None:
        assert "bank_account" in fay.get("supplier", suppliers["good"])["values"]
        assert "bank_account" not in rita.get("supplier", suppliers["good"])["values"], "a requester sees the bank account"
        assert "bank_account" not in json.dumps(rita.ask("GET", f"records/supplier/{suppliers['good']}/audit")[1]), "the audit shows a hidden field"
        assert audi.ids("purchase_request"), "an auditor sees every company"
        refused(audi.ask("POST", "records/purchase_request", {"values": {}}), 403)
        refused(rita.ask("GET", "records/payment"), 403)

    def reports() -> None:
        assert any(n["entity"] == "payment" for n in dan.ask("GET", "notes")[1]), "the director got no message about the payment"
        rows = dan.ask("GET", "reports/spend_by_supplier")[1]["rows"]
        assert any(r["label"] == "Good Trading" for r in rows), rows
        equal(dan.ask("GET", "reports/open_requests")[1]["rows"][0]["value"], "0")

    def numbers() -> None:
        with ThreadPoolExecutor(6) as pool:
            got = list(pool.map(lambda n: rita.new("purchase_request", subject=f"N{n}", needed_on="2027-01-01")["number"], range(12)))
        equal(len(set(got)), 12, "numbers given at the same time")

    return [("Totals of lines, without rounding errors", totals), ("Rules that read another record, warnings", rules), ("Workflow: one approval, closed record", small),
            ("Workflow: three approvals by amount", large), ("Workflow: withdraw, reject, same step at once", withdraw),
            ("Posted records: reversal instead of change", reversal), ("Fields and records by role", fields), ("Reports and messages", reports),
            ("Document numbers without doubles", numbers)]


def visa(w: World, set_back: Callable[[str, int, int], None]) -> list[Check]:
    amy, abe = w.person("amy", "A-DXB", "agent"), w.person("abe", "A-DXB", "agent")
    tom, tina = w.person("tom", "A-DXB", "team_lead"), w.person("tina", "A-AUH", "team_lead")
    cora, fin, olga = w.person("cora", "A", "compliance"), w.person("fin", "A", "finance"), w.person("olga", "A", "operations")
    at = places(olga)
    made: dict[str, int] = {}

    def applicant(number: str, until: str = "2030-01-01") -> int:
        return amy.new("applicant", full_name=f"Person {number}", passport_no=number, passport_until=until, nationality=at["Oman"], country=at["UAE"], emirate=at["Dubai"],
                       city=at["Dubai City"])["id"]

    def application(**more: Any) -> int:
        return amy.new("visa_application", applicant=made["person"], visa_type=made["type"], travel_on="2027-06-01", **more)["id"]

    def scope() -> None:
        made["type"] = olga.new("visa_type", name="Tourist 30 days", fee="350.00", days=30)["id"]
        made["person"] = applicant("P1")
        refused(abe.ask("GET", f"records/applicant/{made['person']}"), 404)
        equal(tom.ids("applicant"), [made["person"]])
        equal(tina.ids("applicant"), [], "another branch")
        refused(abe.ask("POST", "records/visa_application", {"values": {"applicant": made["person"], "visa_type": made["type"], "travel_on": "2027-06-01"}}), 422,
                "validation", applicant="not_found")
        assert "passport_no" not in fin.get("applicant", made["person"])["values"], "finance sees the passport number"
        equal(fin.ids("applicant", q="P1x"), [])

    def rule() -> None:
        old = applicant("P2", "2027-07-01")
        refused(amy.ask("POST", "records/visa_application", {"values": {"applicant": old, "visa_type": made["type"], "travel_on": "2027-06-01"}}), 422, "rule")

    def parallel() -> None:
        i = application(service_fee="100.10", government_fee="350.25")
        equal(amy.get("visa_application", i)["values"]["fee_total"], "450.35")
        amy.act("visa_application", i, "submit")
        assert any(n["record_id"] == i for n in cora.ask("GET", "notes")[1]), "compliance got no message"
        olga.act("visa_application", i, "release")
        equal(fin.act("visa_application", i, "approve")[1]["state"], "in_check", "finance first")
        refused(fin.act("visa_application", i, "approve"), 403)
        equal(cora.act("visa_application", i, "approve")[1]["state"], "ready", "compliance second")
        equal(olga.act("visa_application", i, "send")[1]["state"], "sent")
        refused(olga.act("visa_application", i, "refuse"), 409, "comment")
        equal(olga.act("visa_application", i, "issue")[1]["state"], "issued")
        assert any(n["record_id"] == i for n in amy.ask("GET", "notes")[1]), "the agent got no message"

    def risky() -> None:
        i = application(risk="high")
        amy.act("visa_application", i, "submit")
        equal(len(olga.act("visa_application", i, "release")[1]["pending"]["steps"]), 3, "a high risk needs the team lead too")
        fin.act("visa_application", i, "approve")
        cora.act("visa_application", i, "approve")
        equal(tom.act("visa_application", i, "reject", "a document is missing")[1]["state"], "draft")

    def limit() -> None:
        i = application()
        amy.act("visa_application", i, "submit")
        set_back("visa_application", i, 71)
        equal(amy.get("visa_application", i)["state"], "in_check", "before the limit")
        set_back("visa_application", i, 73)
        equal(amy.get("visa_application", i)["state"], "draft", "after 72 hours")

    def never() -> None:
        i = application()
        refused(tom.ask("DELETE", f"records/visa_application/{i}", params={"version": 1}), 403)
        refused(tom.ask("DELETE", f"records/applicant/{made['person']}", params={"version": 1}), 409, "in_use")
        rows = tom.ask("GET", "reports/fees_by_type")[1]["rows"]
        equal([(r["label"], r["value"]) for r in rows], [("Tourist 30 days", "450.35")])

    return [("Records: own, branch, company", scope), ("Rule: passport and travel date", rule), ("Workflow: two checks at the same time", parallel),
            ("Workflow: third check by condition, reject", risky), ("Workflow: time limit", limit), ("Deleting is not permitted or not possible", never)]


class NotExecuted(Exception):
    """The check could not be made for this application; the message says why."""


def _sample(f: dict[str, Any], refs: dict[str, int], variant: int, place: int) -> Any:
    """A value that fits the field. The variants differ in the dates, because rules often compare them; ``place`` counts the dates of the table."""
    if f["values"]:
        return f["values"][0]["value"]
    kind = f["type"]
    if kind == "reference":
        return refs.get(f["to"])
    if kind in ("date", "datetime"):
        day = {1: f"2030-{min(12, 1 + place):02d}-01", 2: f"2030-{max(1, 12 - place):02d}-01", 3: "2020-06-01"}.get(variant, "2030-06-01")
        hour = {4: min(23, 6 + place), 5: max(0, 20 - place), 6: min(23, 6 + place)}.get(variant, 9)
        return day if kind == "date" else f"{day}T{hour:02d}:00:00"
    if kind in ("integer", "decimal"):
        low, high = f["min"] if f["min"] is not None else 1, f["max"]
        number = max(low, 1) if high is None else min(max(low, 1), high)
        return int(number) if kind == "integer" else str(number)
    if kind == "boolean":
        return bool(f["default"])
    text = {"email": "person@example.com", "url": "https://example.com/"}.get(kind) or {"email": "person@example.com", "url": "https://example.com/", "phone": "+971501234567"}.get(f["format"]) or "Sample"
    return text[: f["length"] or None]


def samples(c: Client, app: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """One record in every table, parents first. Gives the records and, for the others, why there is none."""
    made: dict[str, dict[str, Any]] = {}
    refused_: dict[str, str] = {}
    left = [n for n in app["entities"]]
    while left:
        ready = [n for n in left if all(f["to"] in made or f["to"] == n and not f["required"] for f in app["entities"][n]["fields"].values()
                                        if f["type"] == "reference" and f["required"] and not f["given"])]
        if not ready:
            refused_ |= {n: "a table that it needs has no record" for n in left}
            break
        # A table with an optional reference waits while its target can still come.
        name = min(ready, key=lambda n: sum(f["to"] in left and f["to"] != n for f in app["entities"][n]["fields"].values() if f["type"] == "reference"))
        left.remove(name)
        entity, refs = app["entities"][name], {k: v["id"] for k, v in made.items()}
        times = [n for n, f in entity["fields"].items() if f["type"] in ("date", "datetime") and not f["given"]]
        for variant in range(7):  # the last one has only what is needed
            values = {n: _sample(f, refs, variant, times.index(n) if n in times else 0) for n, f in entity["fields"].items() if not f["given"] and (variant < 6 or f["required"])}
            status, got = c.ask("POST", f"records/{name}", {"values": {k: v for k, v in values.items() if v is not None}})
            if status == 201:
                made[name] = got
                break
            refused_[name] = f"{status} {json.dumps(got.get('error', got) if isinstance(got, dict) else str(got))[:300]}"
        if name in made:
            refused_.pop(name, None)
    return made, refused_


def every(w: World, app: dict[str, Any]) -> list[Check]:
    """Checks that follow from the blueprint alone, for every application."""
    made: dict[str, dict[str, Any]] = {}
    people: dict[str, Client] = {}

    def access() -> None:
        wrong = []
        for i, (role, r) in enumerate(app["roles"].items()):
            people[role] = c = w.person(f"role-{i}", "A-SALES", role)
            for n, e in app["entities"].items():
                may = {op: "*" in who or bool(set(who) & set(r["includes"])) for op, who in e["access"].items()}
                if (c.ask("GET", f"records/{n}")[0] == 200) != may["read"]:
                    wrong.append(f"{role} reads {n}: should be {'permitted' if may['read'] else 'refused'}")
                if (c.ask("POST", f"records/{n}", {"values": {"no_such_field": 1}})[0] == 403) == may["create"]:
                    wrong.append(f"{role} creates {n}: should be {'permitted' if may['create'] else 'refused'}")
            for key, report in app["reports"].items():
                may_see = "*" in report["roles"] or bool(set(report["roles"]) & set(r["includes"]))
                if (c.ask("GET", f"reports/{key}")[0] == 200) != may_see:
                    wrong.append(f"{role} opens report {key}: should be {'permitted' if may_see else 'refused'}")
        assert not wrong, "; ".join(wrong)

    def create() -> None:
        c = people["*"] = w.person("everything", "A-SALES", *app["roles"])
        got, why = samples(c, app)
        made.update(got)
        bad = {n: x for n, x in why.items() if x.startswith("5")}
        assert not bad, bad
        # "Already used at that time" is the answer of a rule that works: the sample of another table used the same thing.
        why = {n: x for n, x in why.items() if app["entities"][n]["access"]["create"] and not x.startswith('409 {"code": "booked"')}
        if why:
            raise NotExecuted(f"{len(made)} of {len(app['entities'])} tables got a sample record. Not: " + "; ".join(f"{n}: {x}" for n, x in why.items()))

    def change() -> None:
        c, tried = people["*"], 0
        for n, one in made.items():
            e = app["entities"][n]
            status, seen = c.ask("GET", f"records/{n}/{one['id']}")
            if status == 404 and "*" not in e["access"]["read"] and not e["access"]["read"]:
                continue
            equal(status, 200, f"{n} after creating")
            # The sample of another table may have written into this record since then.
            moved = {k for x in app["entities"].values() for m in x.get("moves") or [] if x["fields"][m["link"]]["to"] == n for k in m["set"]}
            for k, v in one["values"].items():
                if not e["fields"][k]["rollup"] and k not in moved:
                    equal(seen["values"].get(k), v, f"{n}.{k} after reading again")
            if e["access"]["update"] and seen["state"] not in e["locked_states"]:
                got = c.ask("PUT", f"records/{n}/{one['id']}", {"version": seen["version"], "values": {}})
                if got[0] == 200:
                    refused(c.ask("PUT", f"records/{n}/{one['id']}", {"version": seen["version"] - 1, "values": {}}), 409, "conflict")
                    tried += 1
        if not tried:
            raise NotExecuted("There is no record that may be changed.")

    def needed() -> None:
        c = people["*"]
        for n, e in app["entities"].items():
            need = [k for k, f in e["fields"].items() if f["required"] and not f["given"] and f["default"] is None]
            if need and e["access"]["create"]:
                status, got = c.ask("POST", f"records/{n}", {"values": {}})
                equal(status, 422, f"{n} without values")
                assert set(need) <= set(got["error"]["fields"]), f"{n}: {got}"

    def steps() -> None:
        wrong = []
        for n, one in made.items():
            flow = app["entities"][n]["workflow"]
            state, now = one["state"], people["*"].ask("GET", f"records/{n}/{one['id']}")[1].get("version", 1)
            for t, step in (flow["transitions"] if flow else {}).items():
                if state in step["from"]:
                    for role, r in app["roles"].items():
                        if not set(step["roles"]) & set(r["includes"]) and people[role].act(n, one["id"], t, "check", version=now)[0] not in (403, 404):
                            wrong.append(f"{role} may do {t} on {n}")
        assert not wrong, "; ".join(wrong)

    return [("Access: every role, table and report as approved", access), ("Every table takes a record", create), ("Every record: read again, change, conflict", change),
            ("Every table: needed values", needed), ("Every first workflow step: only the approved roles", steps)]


SCENARIOS = {"hrms": hrms, "procurement": procurement, "visa": visa}


def run(base: str, name: str, app: dict[str, Any], set_back: Callable[[str, int, int], None]) -> list[dict[str, str]]:
    """``name``: a reference application with its own checks, or empty for any other one. ``set_back(entity, id, hours)`` moves the times
    in the workflow of a record into the past and runs the regular job."""
    w = World(base, app)
    out = []
    for title, check in [*(SCENARIOS[name](w, set_back) if name else []), *security(w, app), *every(w, app)]:
        try:
            check()
            out.append({"check": title, "result": "passed", "detail": ""})
        except NotExecuted as e:
            out.append({"check": title, "result": "not_executed", "detail": str(e)[:1500]})
        except Exception as e:  # noqa: BLE001 - one failed check must not hide the others
            out.append({"check": title, "result": "failed", "detail": f"{type(e).__name__}: {e}"[:1500]})
    return out
