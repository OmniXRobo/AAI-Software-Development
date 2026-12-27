"""The generators: what is written, what is kept, what changes, and the same behaviour from all three back ends.

The checks from outside need the build programs and their packages. They run with AAI_REAL_APPS=1; AAI_REAL_DB=pgsql uses PostgreSQL
(DB_HOST, DB_PORT, DB_USERNAME, DB_PASSWORD) instead of SQLite, AAI_REAL_DB=sqlsrv SQL Server. AAI_REAL_ONLY=hrms-laravel,visa-spring chooses some of the nine."""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
from contextlib import contextmanager

import pytest

from aai import generators as g
from aai.engineering import blueprint, blueprint_edit
from aai.generators import aspnet, conformance, definition, output, serve, stacks
from aai.generators.references import REFERENCES

NINE = [(r, s) for r in sorted(REFERENCES) for s in g.BACKENDS]
REAL = os.environ.get("AAI_REAL_APPS") == "1"
ONLY = {x for x in os.environ.get("AAI_REAL_ONLY", "").split(",") if x}


@pytest.fixture(scope="module")
def made():
    return {(r, s): g.generate(REFERENCES[r](), s) for r, s in NINE}


def test_every_offered_choice_has_a_generator_and_no_other_claims_one():
    ready = [c["id"] for c in stacks.CHOICES["framework"] if c["ready"]]
    assert ready == list(g.BACKENDS) and {c["id"] for c in stacks.CHOICES["database"] if c["ready"]} == {*g.DATABASES, "sqlserver"}
    assert stacks.problems({**stacks.STANDARD, "frontend": "vue"}) and stacks.problems({**stacks.STANDARD, "database": "mysql"}), "without a tested generator it is refused"


def test_sql_server_only_with_the_back_end_that_was_tested_with_it():
    assert not stacks.problems({**stacks.STANDARD, "framework": "aspnet", "database": "sqlserver"})
    assert "only with ASP.NET" in stacks.problems({**stacks.STANDARD, "database": "sqlserver"})[0]
    bp = REFERENCES["procurement"]()
    plain = g.generate(bp, "aspnet")["files"]
    assert not any(n.endswith(".sqlsrv.sql") for n in plain) and b"SqlClient\"" not in plain["backend/Application/Application.csproj"]
    bp["stack"] = {**bp["stack"], "framework": "aspnet", "database": "sqlserver"}
    made = g.generate(bp, "aspnet")["files"]
    assert b"IDENTITY(1,1)" in made["backend/Application/database/0001.sqlsrv.sql"] and b"SQLSERVER" in made["backend/Application/Application.csproj"]
    assert "sqlsrv" in made["docs/DEPLOYMENT.md"].decode() and "PostgreSQL 14" not in made["docs/DEPLOYMENT.md"].decode()
    with pytest.raises(g.GeneratorError, match="no generator"):
        g.generate(bp, "laravel")


def test_an_application_moves_to_sql_server_with_its_first_step(tmp_path):
    bp = REFERENCES["visa"]()
    g.into(tmp_path, bp, "aspnet")
    bp["stack"] = {**bp["stack"], "framework": "aspnet", "database": "sqlserver"}
    bp["data_model"]["entities"][next(iter(bp["data_model"]["entities"]))]["fields"]["remark"] = {"type": "text", "length": 50}
    g.into(tmp_path, bp, "aspnet")
    names = sorted(p.name for p in (tmp_path / "backend/Application/database").glob("*.sqlsrv.sql"))
    assert names == ["0001.sqlsrv.sql", "0002.sqlsrv.sql"]


@pytest.mark.parametrize("ref,stack", NINE)
def test_the_files_are_complete_and_always_the_same(made, ref, stack):
    files = made[ref, stack]["files"]
    again = g.generate(REFERENCES[ref](), stack)["files"]
    assert files == again, "the same blueprint gives the same bytes"
    for name in ("README.md", "docs/openapi.json", "frontend/package.json", "frontend/src/custom.tsx", "frontend/e2e/app.spec.ts",
                 "tests/load/load.jmx", "tests/load/stress.jmx", "tests/load/spike.jmx", "tests/load/endurance.jmx"):
        assert name in files, name
    assert any(n.endswith("/definition.json") for n in files)
    for name, data in files.items():
        assert ".." not in name and not name.startswith("/")
        text = data.decode("utf-8", "replace")
        assert "{{NAME}}" not in text and "{{DATABASE}}" not in text and "TODO" not in text, name
        if name.endswith(".json"):
            json.loads(text)
        assert not re.search(r"(?i)(password|secret)\s*[=:]\s*[\"'][A-Za-z0-9!@#$%]{8,}[\"']", text) or "test" in name.lower(), f"a secret in {name}"


@pytest.mark.parametrize("ref", sorted(REFERENCES))
def test_one_contract_for_all_back_ends(made, ref):
    apis = [json.loads(made[ref, s]["files"]["docs/openapi.json"]) for s in g.BACKENDS]
    assert apis[0]["paths"] == apis[1]["paths"] == apis[2]["paths"] and apis[0]["openapi"].startswith("3.")

    def refs(node):
        if isinstance(node, dict):
            if "$ref" in node:
                yield node["$ref"]
            for v in node.values():
                yield from refs(v)
        elif isinstance(node, list):
            for v in node:
                yield from refs(v)
    for r in set(refs(apis[0])):
        place = apis[0]
        for part in r.removeprefix("#/").split("/"):
            place = place[part.replace("~1", "/")]
    ids = [o["operationId"] for p in apis[0]["paths"].values() for m, o in p.items() if m in ("get", "post", "put", "delete", "patch")]
    assert len(ids) == len(set(ids))
    front = [{n: d for n, d in made[ref, s]["files"].items() if n.startswith("frontend/src/")} for s in g.BACKENDS]
    assert front[0] == front[1] == front[2]


def test_changes_of_people_stay_and_the_database_goes_on(tmp_path):
    bp = REFERENCES["procurement"]()
    first = g.into(tmp_path, bp, "laravel")
    assert first["files"]["new"] and g.into(tmp_path, bp, "laravel")["files"]["changed"] == [], "nothing to do the second time"
    own, changed = tmp_path / "frontend/src/custom.tsx", tmp_path / "README.md"
    own.write_text("// mine\n", encoding="utf-8")
    changed.write_text("My words\n", encoding="utf-8")
    second = copy.deepcopy(bp)
    second["project"]["name"] = "Buying"
    second["data_model"]["entities"]["supplier"]["fields"]["rating"] = {"type": "integer", "min": 1, "max": 5}
    plan = g.into(tmp_path, second, "laravel", preview=True)
    assert changed.read_text(encoding="utf-8") == "My words\n" and not (tmp_path / "README.md.aai-new").exists(), "a preview writes nothing"
    got = g.into(tmp_path, second, "laravel")
    assert got["files"] == plan["files"] and "README.md" in got["files"]["kept"]
    assert own.read_text(encoding="utf-8") == "// mine\n" and changed.read_text(encoding="utf-8") == "My words\n" and "Buying" in (tmp_path / "README.md.aai-new").read_text(encoding="utf-8")
    steps = output.record(tmp_path)["steps"]
    assert len(steps) == 2 and "rating" in steps[1]["postgresql"] and "rating" not in steps[0]["postgresql"], "the first step is never changed"


def test_a_new_name_moves_the_records_and_deleting_needs_a_yes(tmp_path):
    bp = REFERENCES["procurement"]()
    g.into(tmp_path, bp, "aspnet")
    other = blueprint_edit.renamed(bp, "field", "trade_licence", "licence_no", entity="supplier", base=bp)
    assert not blueprint.problems(other)
    assert not g.into(tmp_path, other, "aspnet")["loses"]
    assert "RENAME" in output.record(tmp_path)["steps"][1]["postgresql"]
    less, _ = blueprint_edit.removed(other, "field", "licence_no", entity="supplier")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(g.GeneratorError, match="deletes data"):
        g.into(tmp_path, less, "aspnet")
    assert before == {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert g.into(tmp_path, less, "aspnet", accept_loss=True)["loses"]


def test_another_technology_only_after_a_yes(tmp_path):
    bp = REFERENCES["visa"]()
    g.into(tmp_path, bp, "laravel")
    mine = tmp_path / "backend/app/Rules/Custom.php"
    mine.parent.mkdir(parents=True, exist_ok=True)
    mine.write_text("<?php // mine\n", encoding="utf-8")
    with pytest.raises(g.GeneratorError, match="confirm it first"):
        g.into(tmp_path, bp, "spring")
    assert (tmp_path / "backend/composer.json").is_file()
    got = g.into(tmp_path, bp, "spring", change_stack=True)
    assert got["stack_changed"] and not (tmp_path / "backend/composer.json").exists() and (tmp_path / "backend/pom.xml").is_file()
    assert mine.is_file(), "files of people stay"


def test_a_link_out_of_the_project_is_not_followed(tmp_path):
    outside, project = tmp_path / "outside", tmp_path / "project"
    outside.mkdir()
    project.mkdir()
    try:
        (project / "backend").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("no links on this computer")
    with pytest.raises(Exception):  # noqa: B017 - any refusal is right, writing is wrong
        g.into(project, REFERENCES["hrms"](), "laravel")
    assert not list(outside.iterdir())


def _database(name: str, root) -> dict[str, str]:
    if os.environ.get("AAI_REAL_DB") == "sqlsrv":
        at = {"DB_HOST": "127.0.0.1", "DB_PORT": "1433", "DB_USERNAME": "sa", **{k: v for k, v in os.environ.items() if k in ("DB_HOST", "DB_PORT", "DB_USERNAME", "DB_PASSWORD")}}
        db = f"aai_t_{name.replace('-', '_')}"
        with serve.sql_server(at, "master") as ms, ms.cursor() as c:
            c.execute(f"IF DB_ID('{db}') IS NOT NULL BEGIN ALTER DATABASE {db} SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE {db} END")
            c.execute(f"CREATE DATABASE {db} COLLATE {aspnet.COLLATION}")
            c.execute(f"ALTER DATABASE {db} SET READ_COMMITTED_SNAPSHOT ON")
        return {"DB_CONNECTION": "sqlsrv", "DB_DATABASE": db, "DB_SSLMODE": "require", **at}
    if os.environ.get("AAI_REAL_DB") != "pgsql":
        f = root / "check.sqlite"
        f.touch()
        return {"DB_CONNECTION": "sqlite", "DB_DATABASE": str(f)}
    import psycopg
    at = {k: os.environ.get(k, d) for k, d in (("DB_HOST", "127.0.0.1"), ("DB_PORT", "5432"), ("DB_USERNAME", "postgres"), ("DB_PASSWORD", "postgres"))}
    db = f"aai_t_{name.replace('-', '_')}"
    with psycopg.connect(host=at["DB_HOST"], port=at["DB_PORT"], user=at["DB_USERNAME"], password=at["DB_PASSWORD"], dbname="postgres", autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {db}")
        c.execute(f"CREATE DATABASE {db}")
    return {"DB_CONNECTION": "pgsql", "DB_DATABASE": db, **at}


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
@pytest.mark.parametrize("ref,stack", NINE)
def test_the_running_application_behaves_as_described(tmp_path, ref, stack):
    if ONLY and f"{ref}-{stack}" not in ONLY:
        pytest.skip("not chosen")
    s, bp = stacks.STACKS[stack], REFERENCES[ref]()
    if missing := [t for t in s.tools if not shutil.which(t)]:
        pytest.skip(f"missing on this computer: {', '.join(missing)}")
    if os.environ.get("AAI_REAL_DB") == "sqlsrv":
        if stack not in g.MORE:
            pytest.skip("not generated for SQL Server")
        bp["stack"] = {**bp["stack"], "framework": stack, "database": "sqlserver"}
    g.into(tmp_path, bp, stack)
    for argv in [*s.install, *s.build]:
        done = subprocess.run([shutil.which(argv[0]) or argv[0], *argv[1:]], cwd=tmp_path, capture_output=True, text=True, timeout=900)
        assert done.returncode == 0, (done.stdout + done.stderr)[-3000:]
    with serve.running(tmp_path, stack, _database(f"{ref}-{stack}", tmp_path), tmp_path / "server.log") as app:
        got = conformance.run(app.base, ref, definition.define(bp), app.set_back)
    bad = [x for x in got if x["result"] not in ("passed", "not_applicable")]
    assert not bad, f"{bad}\n{(tmp_path / 'server.log').read_text(encoding='utf-8', errors='replace')[-4000:]}"
    assert len(got) >= 19


# --- bookings: a resource is used once at a time ---------------------------------------------------------------------------------
def fleet() -> dict:
    """Trips with a vehicle of their own and drivers in a table below; the workshop also takes vehicles."""
    everybody = {op: ["planner"] for op in ("read", "create", "update", "delete")}

    def table(**fields):
        return {"access": everybody, "fields": fields}
    text, time = {"type": "text", "length": 40, "required": True}, {"type": "datetime", "required": True}
    return {
        "format": 1, "project": {"name": "Fleet"}, "roles": [{"key": "planner", "label": "Planner"}],
        "data_model": {"entities": {
            "vehicle": table(code=text), "driver": table(name=text),
            "trip": table(place=text, vehicle={"type": "reference", "to": "vehicle"}, departs=time, arrives=time),
            "crew": table(trip={"type": "reference", "to": "trip", "required": True, "on_delete": "cascade"}, driver={"type": "reference", "to": "driver", "required": True}),
            "workshop": table(vehicle={"type": "reference", "to": "vehicle", "required": True}, begins=time, ends=time)}},
        "entities": {
            "trip": {"number": "TRP", "bookings": [{"resource": "vehicle", "from": "departs", "to": "arrives", "free_states": ["cancelled"], "draft_states": ["draft"]}]},
            "crew": {"bookings": [{"resource": "driver", "from": "departs", "to": "arrives", "period_of": "trip", "free_states": ["cancelled"], "draft_states": ["draft"], "gap_minutes": 30}]},
            "workshop": {"bookings": [{"resource": "vehicle", "from": "begins", "to": "ends"}]}},
        "workflows": {"trip_flow": {"entity": "trip", "initial": "draft", "states": {"draft": {}, "planned": {}, "cancelled": {"final": True}}, "transitions": {
            "plan": {"from": ["draft"], "to": "planned", "roles": ["planner"]}, "cancel": {"from": ["draft", "planned"], "to": "cancelled", "roles": ["planner"]}}}}}


def test_bookings_need_a_time_a_reference_and_known_states():
    assert not blueprint.problems(fleet())
    bp = fleet()
    bp["entities"]["trip"]["bookings"][0] |= {"resource": "place", "to": "vehicle", "free_states": ["gone"]}
    bp["entities"]["crew"]["bookings"][0]["period_of"] = "driver_name"
    said = " ".join(blueprint.problems(bp))
    for part in ("resource must be a reference", "'vehicle' must be a date with time", "'gone' is not a state", "must be a required reference"):
        assert part in said, said


def test_only_a_back_end_that_refuses_double_bookings_takes_them():
    made = g.generate(fleet(), "aspnet")
    assert made["definition"]["entities"]["crew"]["fields"]["driver"]["period"] == ["trip"] and "bookings" not in made["definition"]["entities"]["vehicle"]
    for other in set(g.BACKENDS) - set(g.BOOKINGS):
        with pytest.raises(g.GeneratorError, match="overlapping bookings"):
            g.generate(fleet(), other)


@contextmanager
def _aspnet(root, bp: dict, name: str):
    """A blueprint of this file as a running application."""
    s = stacks.STACKS["aspnet"]
    if ONLY and name not in ONLY:
        pytest.skip("not chosen")
    if missing := [t for t in s.tools if not shutil.which(t)]:
        pytest.skip(f"missing on this computer: {', '.join(missing)}")
    if os.environ.get("AAI_REAL_DB") == "sqlsrv":
        bp["stack"] = {"framework": "aspnet", "database": "sqlserver"}
    g.into(root, bp, "aspnet")
    for argv in [*s.install, *s.build]:
        done = subprocess.run([shutil.which(argv[0]) or argv[0], *argv[1:]], cwd=root, capture_output=True, text=True, timeout=900)
        assert done.returncode == 0, (done.stdout + done.stderr)[-3000:]
    with serve.running(root, "aspnet", _database(name, root), root / "server.log") as app:
        yield app


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
def test_the_running_application_gives_a_vehicle_and_a_driver_once(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    with _aspnet(tmp_path, fleet(), "fleet-aspnet") as app:
        refused = conformance.refused
        c = conformance.World(app.base).person("planner1", "A-SALES", "planner")
        bus, van = (c.new("vehicle", code=x)["id"] for x in ("BUS-1", "VAN-1"))
        ali, omar = (c.new("driver", name=x)["id"] for x in ("Ali", "Omar"))

        def trip(departs, arrives, vehicle=bus):
            return c.new("trip", place="Al Ain", vehicle=vehicle, departs=f"2027-01-20T{departs}:00", arrives=f"2027-01-20T{arrives}:00")

        def offered(entity, field, **parents):
            status, got = c.ask("GET", f"options/{entity}/{field}", params={"parents": json.dumps(parents)})
            assert status == 200, got
            return {x["id"] for x in got}
        first, draft = trip("08:00", "12:00")["id"], trip("09:00", "10:00")["id"]
        assert c.act("trip", first, "plan")[0] == 200, "two drafts can want the same vehicle"
        got = c.act("trip", draft, "plan")
        refused(got, 409, "booked", vehicle="booked")
        said = got[1]["error"]["message"]
        assert "BUS-1" in said and "TRP-" in said and "2027-01-20 12:00 to 2027-01-20 16:00" in said, f"names vehicle, trip and the time in Dubai: {said}"
        assert c.get("trip", draft)["state"] == "draft"
        refused(c.ask("POST", "records/trip", {"values": {"place": "Hatta", "vehicle": bus, "departs": "2027-01-20T11:59:00", "arrives": "2027-01-20T13:00:00"}}), 409, "booked")
        after = trip("12:00", "14:00")["id"]
        assert c.act("trip", after, "plan")[0] == 200, "a trip can start in the minute in which another one ends"
        # Moving a planned trip over another one is refused as well, and so is the workshop.
        now = c.get("trip", after)
        refused(c.ask("PUT", f"records/trip/{after}", {"version": now["version"], "values": {"departs": "2027-01-20T11:00:00"}}), 409, "booked")
        refused(c.ask("POST", "records/workshop", {"values": {"vehicle": bus, "begins": "2027-01-20T07:00:00", "ends": "2027-01-20T09:00:00"}}), 409, "booked")
        c.new("workshop", vehicle=van, begins="2027-01-20T07:00:00", ends="2027-01-20T09:00:00")
        times = {"departs": "2027-01-20T08:30:00", "arrives": "2027-01-20T09:30:00"}
        assert offered("trip", "vehicle") == {bus, van} and offered("trip", "vehicle", **times) == set() and offered("trip", "vehicle", id=first, **times) == {bus}
        # Drivers are in the table below and need 30 minutes between two trips.
        c.new("crew", trip=first, driver=ali)
        refused(c.ask("POST", "records/crew", {"values": {"trip": after, "driver": ali}}), 409, "booked", driver="booked")
        assert offered("crew", "driver", trip=after) == {omar}
        c.new("crew", trip=after, driver=omar)
        late = trip("14:29", "15:00", van)["id"]
        refused(c.ask("POST", "records/crew", {"values": {"trip": late, "driver": omar}}), 409, "booked")
        now = c.get("trip", late)
        assert c.ask("PUT", f"records/trip/{late}", {"version": now["version"], "values": {"departs": "2027-01-20T14:30:00"}})[0] == 200
        c.new("crew", trip=late, driver=omar)
        # The change of the trip above moves its drivers with it.
        assert c.act("trip", late, "plan")[0] == 200
        now = c.get("trip", late)
        refused(c.ask("PUT", f"records/trip/{late}", {"version": now["version"], "values": {"departs": "2027-01-20T14:10:00"}}), 409, "booked")
        # A cancelled trip gives everything back.
        assert c.act("trip", first, "cancel")[0] == 200 and c.act("trip", draft, "plan")[0] == 200
        # Many at the same moment: exactly one gets the vehicle, each time.
        for hour in (16, 18, 20):
            wanted = [trip(f"{hour}:00", f"{hour + 1}:00", van)["id"] for _ in range(6)]
            with ThreadPoolExecutor(6) as pool:
                answers = [x[0] for x in pool.map(lambda i: c.act("trip", i, "plan"), wanted)]
            assert sorted(answers) == [200, *[409] * 5], answers


def depots() -> dict:
    """Trips of vehicle groups between cities. People are limited to groups, categories and cities."""
    everybody = {op: ["planner"] for op in ("read", "create", "update", "delete")}

    def table(**fields):
        return {"access": everybody, "fields": {"name": {"type": "text", "length": 40, "required": True}} | fields}

    def to(entity, required=True, **more):
        return {"type": "reference", "to": entity, "required": required} | more
    return {
        "format": 1, "project": {"name": "Depots"}, "roles": [{"key": "planner", "label": "Planner"}],
        "data_model": {"entities": {
            "fleet_group": table(), "category": table(fleet_group=to("fleet_group")), "city": table(),
            "vehicle": table(fleet_group=to("fleet_group"), category=to("category")),
            "trip": table(fleet_group=to("fleet_group"), vehicle=to("vehicle", False), from_city=to("city"), to_city=to("city")),
            "stop": table(trip=to("trip", on_delete="cascade"))}},
        "data_limits": {"fleet_group": {"required": True}, "category": {}, "city": {}},
        "entities": {
            "fleet_group": {"limits": {"fleet_group": ["id"]}}, "category": {"limits": {"fleet_group": ["fleet_group"], "category": ["id"]}},
            "vehicle": {"limits": {"fleet_group": ["fleet_group"], "category": ["category"]}},
            "trip": {"limits": {"fleet_group": ["fleet_group"], "city": ["from_city", "to_city"]}},
            "stop": {"limits": {"fleet_group": ["trip.fleet_group"], "city": ["trip.from_city", "trip.to_city"]}}},
        "workflows": {"trip_flow": {"entity": "trip", "initial": "draft", "states": {"draft": {}, "planned": {"final": True}}, "transitions": {
            "plan": {"from": ["draft"], "to": "planned", "roles": ["planner"], "notify": ["planner"]}}}},
        "reports": [{"key": "trips", "label": "Trips", "entity": "trip", "measure": "count"}]}


def test_data_limits_name_known_kinds_and_references():
    assert not blueprint.problems(depots())
    bp = depots()
    bp["data_limits"]["nothing"] = {}
    assert blueprint.problems(bp) == ["data_limits.nothing: is not an entity."]
    del bp["data_limits"]["nothing"]
    bp["entities"]["trip"]["limits"] = {"fleet_group": ["from_city"], "depot": ["name"], "category": ["vehicle.category"]}
    bp["entities"]["vehicle"]["limits"] = {"fleet_group": ["id"]}
    said = " ".join(blueprint.problems(bp))
    for part in ("'from_city' does not refer to fleet_group", "'depot' is not one of the data_limits", "'vehicle' must be a required reference", "'id' does not refer"):
        assert part in said, said
    for other in set(g.BACKENDS) - set(g.LIMITS):
        with pytest.raises(g.GeneratorError, match="data_limits"):
            g.generate(depots(), other)
    assert "sys_limits" not in definition.database(fleet())["entities"] and "sys_limits" in definition.database(depots())["entities"]


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
def test_the_running_application_keeps_people_inside_their_data(tmp_path):
    refused, equal = conformance.refused, conformance.equal
    with _aspnet(tmp_path, depots(), "depots-aspnet") as app:
        w = conformance.World(app.base)

        def account(name, limits):
            return w.admin.ask("POST", "users", {"username": name, "name": name, "password": conformance.PASSWORD, "must_change": False,
                                                 "org": w.units["A"], "roles": [{"role": "planner"}], "limits": limits})

        def person(name, **limits):
            status, got = account(name, limits)
            assert status == 200, got
            return conformance.Client(app.base, name)

        def names(c, entity):
            return sorted(r["values"]["name"] for r in c.ask("GET", f"records/{entity}")[1]["items"])
        refused(account("lost", {}), 422, **{"limits.fleet_group": "required"})
        boss = person("boss", fleet_group=[0])
        bus, van = (boss.new("fleet_group", name=x)["id"] for x in ("Bus", "Van"))
        big, small, box = (boss.new("category", name=n, fleet_group=x)["id"] for n, x in (("Big", bus), ("Small", bus), ("Box", van)))
        dubai, hatta, ajman = (boss.new("city", name=x)["id"] for x in ("Dubai", "Hatta", "Ajman"))
        b1, b2, v1 = (boss.new("vehicle", name=n, fleet_group=x, category=k)["id"] for n, x, k in (("B1", bus, big), ("B2", bus, small), ("V1", van, box)))
        trips = {n: boss.new("trip", name=n, fleet_group=x, from_city=a, to_city=b)["id"]
                 for n, x, a, b in (("bus-out", bus, dubai, hatta), ("bus-in", bus, ajman, dubai), ("bus-far", bus, ajman, hatta), ("van", van, dubai, hatta))}
        for n, t in trips.items():
            boss.new("stop", name=f"stop {n}", trip=t)
        # An impossible choice is refused, and the page of the administrator gets the kinds with what is above them.
        refused(account("wrong", {"fleet_group": [bus], "category": [box]}), 422, **{"limits.category": "dependent"})
        refused(account("wrong", {"fleet_group": [999]}), 422, **{"limits.fleet_group": "not_found"})
        refused(account("wrong", {"fleet_group": ["x"], "city": [1], "sys_users": [1]}), 422, **{"limits.fleet_group": "invalid", "limits.sys_users": "invalid"})
        kinds = {k["entity"]: k for k in w.admin.ask("GET", "limits")[1]}
        equal([kinds["fleet_group"]["required"], kinds["category"]["above"], kinds["category"]["items"][0]], [True, ["fleet_group"], {"id": big, "label": "Big", "above": {"fleet_group": bus}}])
        # Lists, single records, choices, tables below, reports and the search know the limits.
        c = person("carla", fleet_group=[bus], category=[big], city=[dubai])
        refused(c.ask("GET", "limits"), 403)
        equal([names(c, n) for n in ("fleet_group", "category", "vehicle", "trip", "stop", "city")],
              [["Bus"], ["Big"], ["B1"], ["bus-in", "bus-out"], ["stop bus-in", "stop bus-out"], ["Ajman", "Dubai", "Hatta"]])
        equal(names(boss, "trip"), ["bus-far", "bus-in", "bus-out", "van"])
        equal([x["id"] for x in c.ask("GET", "options/trip/vehicle")[1]], [b1])
        equal(c.ask("GET", "reports/trips")[1]["rows"][0]["value"], "2")
        for far in ("bus-far", "van"):
            refused(c.ask("GET", f"records/trip/{trips[far]}"), 404)
            refused(c.act("trip", trips[far], "plan"), 404)
        # Nothing is written outside, and nothing is moved outside.
        base = {"name": "new", "fleet_group": bus, "from_city": dubai, "to_city": hatta}
        refused(c.ask("POST", "records/trip", {"values": base | {"fleet_group": van}}), 422, fleet_group="not_found")
        refused(c.ask("POST", "records/trip", {"values": base | {"vehicle": b2}}), 422, vehicle="not_found")
        refused(c.ask("POST", "records/trip", {"values": base | {"from_city": ajman}}), 403, "outside")
        refused(c.ask("POST", "records/stop", {"values": {"name": "x", "trip": trips["van"]}}), 422, trip="not_found")
        mine = c.new("trip", **base)
        refused(c.ask("PUT", f"records/trip/{mine['id']}", {"version": mine["version"], "values": {"from_city": ajman}}), 403, "outside")
        equal(c.get("trip", mine["id"])["values"]["from_city"], dubai)
        # A message goes only to people who may see the record.
        d = person("dan", fleet_group=[van])
        equal(c.act("trip", mine["id"], "plan")[0], 200)
        equal([len(x.ask("GET", "notes")[1]) for x in (boss, d)], [1, 0])
        # A change of the limits counts from the next request, and the audit names it.
        row = next(u for u in w.admin.ask("GET", "users")[1] if u["username"] == "carla")
        equal(row["limits"], {"category": [big], "city": [dubai], "fleet_group": [bus]})
        equal(w.admin.ask("PUT", f"users/{row['id']}", {"name": "Carla", "roles": [{"role": "planner"}], "limits": {"fleet_group": [van]}})[0], 200)
        equal(names(c, "trip"), ["van"])
