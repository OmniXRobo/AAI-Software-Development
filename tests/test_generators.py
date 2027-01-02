"""The generators: what is written, what is kept, what changes, and the same behaviour from all three back ends.

The checks from outside need the build programs and their packages. They run with AAI_REAL_APPS=1; AAI_REAL_DB=pgsql uses PostgreSQL
(DB_HOST, DB_PORT, DB_USERNAME, DB_PASSWORD) instead of SQLite, AAI_REAL_DB=sqlsrv SQL Server. AAI_REAL_ONLY=hrms-laravel,visa-spring chooses some of the nine."""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import socket
import subprocess
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from openpyxl import load_workbook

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


def test_a_newer_generator_brings_its_own_new_columns():
    bp = watch()
    had = {n: copy.deepcopy(e) for n, e in definition.database(bp)["entities"].items() if n.startswith("sys_")}
    had["sys_defects"]["fields"].pop("analysis")
    first = g.steps(bp, None, [])[0]
    assert g.steps(bp, bp, first)[0] == first
    after, loses = g.steps(bp, bp, first, system=had)
    assert [len(after), loses, "ALTER TABLE sys_defects ADD" in after[1]["postgresql"]] == [2, [], True]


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


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
@pytest.mark.parametrize("stack", ["aspnet"])
@pytest.mark.parametrize("navigation", ["side", "top"])
def test_the_running_application_passes_its_own_checks_in_a_browser(tmp_path, stack, navigation):
    """The menu across the top keeps its pages behind the name of their group. The browser tests looked for them at the side only."""
    from aai.quality import evidence, generated
    if missing := [t for t in stacks.STACKS[stack].tools if not shutil.which(t)]:
        pytest.skip(f"missing on this computer: {', '.join(missing)}")
    if not generated.browser():
        pytest.skip("no Chromium, Chrome or Edge on this computer")
    bp = REFERENCES["hrms"]()
    bp["design"] = {**(bp.get("design") or {}), "navigation": navigation}
    g.into(tmp_path, bp, stack)
    # The checks build without internet, so the packages have to be in the npm cache of this computer first.
    # The very same command, because "--prefix" also decides which settings file npm reads, and so which cache it uses.
    filled = tmp_path.parent / f"{tmp_path.name}-packages"
    shutil.copytree(tmp_path / "frontend", filled / "frontend")
    env, argv = evidence._portable(generated.environment(), stacks.FRONT_BUILD[0])
    done = subprocess.run(argv, cwd=filled, env={**env, "npm_config_offline": "false"}, capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, (done.stdout + done.stderr)[-3000:]
    got = generated.run_gate(tmp_path)
    rows = [r for r in got["results"] if r["area"] == "Browser"]
    assert len(rows) >= 11 and not [r for r in got["results"] if r["result"] in ("failed", "blocked")], json.dumps([r for r in got["results"] if r["result"] != "passed"], indent=1)


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
@pytest.mark.parametrize("stack", ["aspnet"])
def test_the_running_application_starts_on_this_pc_as_the_test_server(tmp_path, stack):
    """The deployment has an environment of its own. On Windows NuGet stopped in it: "Value cannot be null. (Parameter 'path1')"."""
    from aai.integrations import deploy, local_deploy
    from aai.quality import evidence, generated
    if missing := [t for t in stacks.STACKS[stack].tools if not shutil.which(t)]:
        pytest.skip(f"missing on this computer: {', '.join(missing)}")
    ws = tmp_path / "ws"
    ws.mkdir()
    g.into(ws, REFERENCES["visa"](), stack)
    filled = tmp_path / "packages"
    shutil.copytree(ws / "frontend", filled / "frontend")
    env, argv = evidence._portable(generated.environment(), stacks.FRONT_BUILD[0])
    done = subprocess.run(argv, cwd=filled, env={**env, "npm_config_offline": "false"}, capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, (done.stdout + done.stderr)[-3000:]
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    target = {"name": "This PC", "config": deploy.validate_deploy_target(local_deploy.local_target(port, "/api/health"))}
    try:
        got = deploy.run_deployment(target, ws, None, health_attempts=30)
        assert got["ok"] and local_deploy.TRIAL_READY in got["output"], got["output"]
        password = local_deploy.run_config(ws)["users"][0]["password"]
        assert password in local_deploy.sign_in_hint(ws, got["output"]) and not local_deploy.sign_in_hint(ws, "")
        pages = {}
        for name in ("admin", local_deploy.TRIAL):
            with httpx.Client(base_url=got["url"] + "/api/", trust_env=False, timeout=30) as http:
                assert http.post("login", json={"username": name, "password": password}).json()["must_change"] is False
                pages[name] = set(http.get("meta").json()["entities"])
        assert pages["admin"] < pages[local_deploy.TRIAL]  # the trial person sees more
        local_deploy._add_trial_person(ws, local_deploy.run_config(ws), port)  # a second deployment finds the person
    finally:
        local_deploy.stop(ws / ".aai_deploy/test/server.json")


def shelf() -> dict:
    """A table with lines below it, to be changed later."""
    may = {op: ["keeper"] for op in ("read", "create", "update", "delete")}
    text = {"type": "text", "length": 40, "required": True}
    return {"format": 1, "project": {"name": "Shelf"}, "roles": [{"key": "keeper", "label": "Keeper"}], "data_model": {"entities": {
        "box": {"access": may, "fields": {"name": text, "place": {"type": "text", "length": 40}}},
        "item": {"access": may, "fields": {"box": {"type": "reference", "to": "box", "required": True, "on_delete": "cascade"}, "name": text}}}}}


def test_a_step_without_a_change_of_the_tables_is_not_written():
    bp, new = shelf(), shelf()
    first = g.steps(bp, None, [])[0]
    new["data_model"]["entities"]["box"]["fields"]["place"]["description"] = "Where it stands"
    assert g.steps(new, bp, first)[0] == first
    new["data_model"]["entities"]["box"]["fields"]["place"]["required"] = True
    assert len(g.steps(new, bp, first)[0]) == 2


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
@pytest.mark.parametrize("stack", sorted(g.BACKENDS))
def test_the_running_application_keeps_its_records_when_a_table_changes(tmp_path, stack):
    s, bp = stacks.STACKS[stack], shelf()
    if ONLY and f"shelf-{stack}" not in ONLY:
        pytest.skip("not chosen")
    if missing := [t for t in s.tools if not shutil.which(t)]:
        pytest.skip(f"missing on this computer: {', '.join(missing)}")
    if os.environ.get("AAI_REAL_DB") == "sqlsrv":
        if stack not in g.MORE:
            pytest.skip("not generated for SQL Server")
        bp["stack"] = {"framework": stack, "database": "sqlserver"}
    database, seen = _database(f"shelf-{stack}", tmp_path), {}
    for change in (False, True, None):  # the first version, a changed table, and one more start
        if change:
            fields = bp["data_model"]["entities"]["box"]["fields"]
            fields["place"]["required"] = True
            fields["colour"] = {"type": "text", "length": 20}
        if change is not None:
            g.into(tmp_path, bp, stack)
            for argv in [*s.install, *s.build]:
                done = subprocess.run([shutil.which(argv[0]) or argv[0], *argv[1:]], cwd=tmp_path, capture_output=True, text=True, timeout=900)
                assert done.returncode == 0, (done.stdout + done.stderr)[-3000:]
        with serve.running(tmp_path, stack, database, tmp_path / "server.log") as app:
            if not seen:
                c = conformance.World(app.base).person("keeper1", "A-SALES", "keeper")
                box = c.new("box", name="A", place="Hall")["id"]
                seen = {"box": box, "item": c.new("item", box=box, name="Lamp")["id"]}
                continue
            c = conformance.Client(app.base, "keeper1")
            assert c.get("box", seen["box"])["values"]["place"] == "Hall"
            assert c.get("item", seen["item"])["values"]["name"] == "Lamp", "the lines stay when the table above them is made again"
            assert c.new("box", name="B", place="Yard", colour="red")
            assert c.ask("POST", "records/item", {"values": {"box": 999, "name": "x"}})[0] == 422, "the links between the tables are watched again"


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
            "workshop": table(vehicle={"type": "reference", "to": "vehicle", "required": True}, begins=time, ends=time),
            "leave": table(driver={"type": "reference", "to": "driver", "required": True}, begins=time, ends=time, note={"type": "text", "length": 40})}},
        "entities": {
            "trip": {"number": "TRP", "bookings": [{"resource": "vehicle", "from": "departs", "to": "arrives", "free_states": ["cancelled"], "draft_states": ["draft"]}]},
            "crew": {"bookings": [{"resource": "driver", "from": "departs", "to": "arrives", "period_of": "trip", "free_states": ["cancelled"], "draft_states": ["draft"], "gap_minutes": 30}]},
            "workshop": {"bookings": [{"resource": "vehicle", "from": "begins", "to": "ends"}]},
            "leave": {"bookings": [{"resource": "driver", "from": "begins", "to": "ends", "over": {"label": "Driver not available", "people": [{"creator": True}], "text": "{number}: a driver is away."}}]}},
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
        w = conformance.World(app.base)
        c = w.person("planner1", "A-SALES", "planner")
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
        # Leave may lie over a planned trip, after a question; its people are told. The other way round it is refused.
        dana, away = w.person("planner2", "A-SALES", "planner"), {"driver": omar, "begins": "2027-01-20T14:00:00", "ends": "2027-01-20T15:00:00"}
        got = dana.ask("POST", "records/leave", {"values": away})
        refused(got, 409, "confirm")
        assert "TRP-" in got[1]["error"]["message"] and dana.ask("GET", "records/leave")[1]["total"] == 0, got
        status, made = dana.ask("POST", "records/leave", {"values": away, "confirm": True})
        assert status == 201 and [n["label"] for n in c.get("trip", late)["notices"]] == ["Driver not available"]
        assert [n["message"] for n in c.ask("GET", "notes")[1]] == [f"{c.get('trip', late)['number']}: a driver is away."]
        assert dana.ask("PUT", f"records/leave/{made['id']}", {"version": 1, "values": {"note": "Family"}})[0] == 200, "no question when the time stays"
        refused(dana.ask("PUT", f"records/leave/{made['id']}", {"version": 2, "values": {"ends": "2027-01-20T15:01:00"}}), 409, "confirm")
        status, others = c.ask("GET", "options/crew/driver/others", params={"parents": json.dumps({"trip": trip("14:40", "14:50")["id"]})})
        assert status == 200 and {x["label"]: [t["from"] for t in x["taken"]] for x in others}["Omar"] == ["2027-01-20T14:00:00", "2027-01-20T14:30:00"], others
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
        w = conformance.World(app.base, definition.define(depots()))
        w.person("everywhere", "A", "planner")  # the checks of AAI choose "all" where a limit is required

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


def journeys() -> dict:
    """Trips that need a valid licence, an authentication code and a sign-in of every driver; a station lets them go."""
    planner = {op: ["planner"] for op in ("read", "create", "update", "delete")}

    def table(access=planner, **fields):
        return {"access": access, "fields": fields}

    def to(entity, required=True, **more):
        return {"type": "reference", "to": entity, "required": required} | more
    text, time = {"type": "text", "length": 60, "required": True}, {"type": "datetime", "required": True}
    seen = {op: ["planner", "driver", "station"] for op in ("read",)}
    return {
        "format": 1, "project": {"name": "Journeys", "name_ar": "الرحلات"}, "localization": {"languages": ["en", "ar"]},
        "roles": [{"key": r, "label": r.title()} for r in ("planner", "officer", "driver", "station")],
        "data_model": {"entities": {
            "depot": table(planner | {"read": ["planner", "officer", "driver", "station"]}, name=text, reference_format=text),
            "driver": table(planner | {"read": ["planner", "officer", "driver"]}, name=text, account={"type": "text", "length": 60}),
            "licence": table(driver=to("driver"), kind={"type": "text", "length": 10, "required": True}, first_day={"type": "date", "required": True}, last_day={"type": "date", "required": True}),
            "fitness": table(driver=to("driver"), checked={"type": "date", "required": True}, result={"type": "text", "length": 10, "required": True, "values": ["fit", "unfit"]}),
            "trip": table(planner | {"read": ["planner", "officer", "driver", "station"]}, depot=to("depot"), kind={"type": "text", "length": 10, "required": True}, note={"type": "text", "length": 200},
                          passengers={"type": "integer"}, departs=time, arrives=time, left_at={"type": "datetime"}, bay={"type": "text", "length": 10},
                          released_by={"type": "text", "length": 60}, released_at={"type": "datetime"}),
            "crew": table(planner | seen, trip=to("trip", on_delete="cascade"), driver=to("driver")),
            "event": table(seen | {"create": ["station"], "update": [], "delete": []}, trip=to("trip"), kind={"type": "text", "length": 10, "required": True, "values": ["departure", "arrival"]}, at=time)}},
        "settings": {"code_attempts": {"label": "Wrong codes", "default": 3, "minimum": 1, "maximum": 10}, "code_lock_minutes": {"label": "Lock of a code", "default": 15, "minimum": 1, "maximum": 1440},
                     "sign_in_minutes": {"label": "Sign-in opens before departure", "default": 60, "minimum": 0, "maximum": 1440},
                     "rest_minutes": {"label": "Rest between trips", "default": 0, "minimum": 0, "maximum": 2880, "second_person": True}},
        "exports": ["pdf"],
        "entities": {
            "trip": {"label": "Trip", "label_ar": "رحلة", "plural": "Trips", "plural_ar": "الرحلات", "number": "TRP", "number_by": {"link": "depot", "format": "reference_format"},
                     "filters": {"driver": [{"via": "crew.trip", "field": "driver.account", "op": "=", "user": "username"}]},
                     "steps": {"release": {"code": True, "fields": ["bay"], "required": ["bay"], "stamp": {"at": "released_at", "by": "released_by"}},
                               "send_back": {"clear": ["bay", "released_by", "released_at"]}}},
            "crew": {"filters": {"driver": [{"field": "driver.account", "op": "=", "user": "username"}]},
                     "bookings": [{"resource": "driver", "from": "departs", "to": "arrives", "period_of": "trip", "gap_setting": "rest_minutes"}],
                     "steps": {"sign": {"opens": {"before": "trip.departs", "setting": "sign_in_minutes"}}},
                     "checks": [{"key": "licence", "table": "licence", "match": {"driver": "driver", "kind": "trip.kind"}, "valid_from": "first_day", "valid_to": "last_day",
                                 "from": "trip.departs", "to": "trip.arrives", "above_steps": ["release"], "message": "{driver} has no licence for {trip.kind} until {trip.arrives}.", "message_ar": "لا توجد رخصة: {driver}"},
                                {"key": "fit", "table": "fitness", "match": {"driver": "driver"}, "latest": "checked", "above": "trip", "where": [{"field": "result", "op": "=", "value": "fit"}],
                                 "above_steps": ["release"], "steps": ["sign"], "message": "{driver} is not eligible."}],
                     "moves": [{"on": "sign", "link": "trip", "action": "crew_ready", "every": [{"field": "sys_state", "op": "=", "value": "signed"}]}]},
            "event": {"moves": [{"link": "trip", "action": "depart", "when": [{"field": "kind", "op": "=", "value": "departure"}], "unless_states": ["under_way"], "set": {"left_at": "at"}}]}},
        "fields": {"trip": {f: {"read_only": True} for f in ("left_at", "bay", "released_by", "released_at")} | {"note": {"label": "Note", "label_ar": "ملاحظة"}}},
        "workflows": {
            "trip_flow": {"entity": "trip", "initial": "planned", "states": {"planned": {}, "released": {}, "ready": {}, "under_way": {"final": True}}, "transitions": {
                "release": {"from": ["planned"], "to": "released", "roles": ["officer", "planner"], "not_by": ["start"]},
                "send_back": {"from": ["released"], "to": "planned", "roles": ["officer"], "comment": True},
                "crew_ready": {"from": ["released"], "to": "ready", "roles": ["driver"]}, "depart": {"from": ["ready"], "to": "under_way", "roles": ["station"]}}},
            "crew_flow": {"entity": "crew", "initial": "waiting", "states": {"waiting": {}, "signed": {"final": True}}, "transitions": {"sign": {"from": ["waiting"], "to": "signed", "roles": ["driver"]}}}},
        "screens": {"trip": {"columns": ["depot", "kind", "passengers", "departs", "note"]}},
        "reports": [{"key": "long_trips", "label": "Large trips", "label_ar": "الرحلات الكبيرة", "entity": "trip", "measure": "count", "chart": "list", "columns": ["depot", "passengers", "departs", "note"],
                     "where": [{"field": "passengers", "op": ">", "value": 10}], "sort": "departs"},
                    {"key": "seats", "label": "Passengers", "entity": "trip", "measure": "sum", "field": "passengers", "group_by": "depot"}]}


def watch() -> dict:
    """Journeys with stops, delays and dashboards: times relative to now, counted lines, choices that look into other tables, alerts, and people who change only their own."""
    bp = journeys()
    tables, own = bp["data_model"]["entities"], bp["entities"]
    planner = {op: ["planner"] for op in ("create", "update", "delete")} | {"read": ["planner", "officer"]}
    trip, time = {"type": "reference", "to": "trip", "required": True, "on_delete": "cascade"}, {"type": "datetime", "required": True}
    tables["depot"]["fields"]["name_ar"] = {"type": "text", "length": 60}
    tables["depot"]["fields"]["phone"] = {"type": "text", "length": 20}
    tables["trip"]["fields"] |= {"minutes": {"type": "integer"}, "late": {"type": "integer"}, "phone": {"type": "text", "length": 20}, "refused_because": {"type": "text", "length": 20}}
    tables["trip"]["access"]["update"] = tables["trip"]["access"]["create"] = ["planner", "officer"]
    tables["stop"] = {"access": planner, "fields": {"trip": trip, "place_no": {"type": "integer", "required": True}, "starts": time, "ends": time}}
    bp["fields"]["stop"] = {"place_no": {"numbered": "trip"}}
    tables["crew"]["fields"]["duty"] = {"type": "text", "length": 10, "required": True, "values": ["first", "trainee"], "default": "first"}
    tables["event"]["access"]["update"] = ["officer"]
    tables["town"] = {"access": planner, "fields": {"name": {"type": "text", "length": 60, "required": True}}}
    tables["depot_town"] = {"access": planner, "fields": {"depot": {"type": "reference", "to": "depot", "required": True}, "town": {"type": "reference", "to": "town", "required": True}}}
    tables["trip"]["fields"]["town"] = {"type": "reference", "to": "town"}
    bp["settings"] |= {"late_minutes": {"label": "A trip is late after", "default": 10, "minimum": 0, "maximum": 600}, "longest_minutes": {"label": "Longest trip", "default": 600, "minimum": 1, "maximum": 9999}}
    bp["fields"]["trip"] |= {"minutes": {"compute": {"op": "minutes", "fields": ["departs", "arrives"]}}, "late": {"compute": {"op": "minutes", "fields": ["departs", "left_at"]}},
                             "phone": {"take": {"from": "depot.phone"}}, "refused_because": {"read_only": True}}
    licensed = [{"field": "kind", "op": "=", "path": "trip.kind"}, {"field": "last_day", "op": ">=", "path": "trip.arrives"}]
    bp["fields"]["crew"] = {"driver": {"choices": {"offer_only": True, "where": [{"via": "licence.driver", "all": licensed}]}}}
    own["trip"] |= {"own_changes": ["planner"], "checks": [
        {"key": "future", "table": "trip", "match": {"id": "id"}, "where": [{"field": "departs", "op": "<", "now": {}}], "at_most": 0, "changed": ["departs"], "message": "{number}: the departure {departs} is in the past."},
        {"key": "one_first", "table": "crew", "match": {"trip": "id"}, "where": [{"field": "duty", "op": "=", "value": "first"}], "at_least": 1, "at_most": 1, "only_steps": True, "steps": ["release"], "message": "A trip needs exactly one first driver.", "message_ar": "سائق أول واحد"},
        {"key": "town", "table": "depot_town", "match": {"depot": "depot", "town": "town"}, "unless_none": ["depot"], "message": "{depot} does not go to {town}."}]}
    own["trip"] |= {"attachments": True, "attachment_roles": ["planner", "driver"]}
    own["trip"]["steps"]["send_back"]["stamp"] = {"note": "refused_because"}
    own["depot"] = {"title": ["name"], "title_ar": ["name_ar"], "checks": [{"key": "format_stays", "table": "trip", "match": {"depot": "id"}, "at_most": 0, "changed": ["reference_format"], "message": "The format is used."}]}
    own["stop"] = {"checks": [{"key": "apart", "table": "stop", "match": {"trip": "trip"}, "others": True, "at_most": 0, "message": "Two stops overlap.",
                               "where": [{"field": "starts", "op": "<", "path": "ends"}, {"field": "ends", "op": ">", "path": "starts"}]}]}
    own["driver"] = own.get("driver", {}) | {"available": [{"where": [{"via": "licence.driver", "all": [{"field": "last_day", "op": ">=", "now": {}}]}], "message": "{name} has no licence."}]}
    own["trip"]["copies"] = {"from": "departs", "lines": ["stop", "crew"]}
    own["crew"]["checks"].append({"key": "alone", "table": "crew", "match": {"trip": "trip"}, "when": [{"field": "duty", "op": "=", "value": "trainee"}], "others": True, "message": "A trainee is never alone."})
    own["event"]["moves"].append({"on": "update", "link": "trip", "when": [{"field": "kind", "op": "=", "value": "departure"}, {"field": "trip.left_at", "op": "!=", "path": "at"}], "set": {"left_at": "at"}})
    own["event"]["creates"] = {"officer": [{"field": "kind", "op": "=", "value": "arrival"}]}
    tables["event"]["access"]["create"].append("officer")
    # The trainee does not have to sign in, and another bay needs new sign-ins.
    own["crew"]["moves"][0]["among"] = [{"field": "duty", "op": "=", "value": "first"}]
    bp["workflows"]["crew_flow"]["states"]["signed"] = {}
    bp["workflows"]["crew_flow"]["transitions"]["again"] = {"from": ["signed"], "to": "waiting", "roles": ["driver"]}
    bp["workflows"]["trip_flow"]["transitions"]["other_bay"] = {"from": ["ready"], "to": "released", "roles": ["officer"]}
    own["trip"]["steps"]["other_bay"] = {"fields": ["bay"], "required": ["bay"], "below": {"crew": "again"}}
    bp["settings_access"] = {"change": ["officer"], "confirm": ["planner"]}
    bp["defects"] = {"see": ["planner"], "work": ["officer"]}
    bp["manual"] = [{"key": "sign", "title": "Sign in to a trip", "title_ar": "تسجيل الحضور للرحلة", "roles": ["driver"], "steps": ["Open your trip.", "Choose Sign."], "steps_ar": ["افتح رحلتك.", "اختر تسجيل."]},
                    {"key": "release", "title": "Release a trip", "steps": ["Open the trip and choose Release."], "words": ["let it go"]}]
    bp["rights"] = {"conflicts": [{"rights": ["trip:create", "trip:step:release"], "message": "One role would plan and release.", "message_ar": "دور واحد"}]}
    tables["trip"]["fields"]["kind"]["default"] = "bus"
    bp["assistant"] = {"roles": ["planner"], "see": ["officer"], "words": {"trip.planned": ["not released"]}, "examples": [{"text": "Trip from North tomorrow at 9"}], "prepare": {"entity": "trip", "ready": "release", "fields": [
        {"field": "depot", "after": ["from", "من"]}, {"field": "departs"}, {"field": "arrives"}, {"field": "passengers", "optional": True, "words": ["people"]}], "lines": [{"entity": "crew", "field": "driver", "offer": True}]}}
    bp["business_rules"] = {"LONG": {"name": "Longest trip", "entity": "trip", "sources": {"longest": "settings.longest_minutes"}, "logic": {
        "inputs": {"minutes": {"type": "number", "required": False}, "longest": {"type": "number"}}, "when": {"field": "minutes", "op": ">", "other": "longest"}, "then": {"decision": "deny", "message": "The trip is too long."}}}}
    late = [{"field": "left_at", "op": "is_empty"}, {"field": "departs", "op": "<", "now": {"setting": "late_minutes", "before": True}}]
    bp["alerts"] = [{"key": "late", "label": "Late", "label_ar": "متأخر", "entity": "trip", "where": late, "roles": ["planner"], "people": [{"via": "crew.trip", "field": "driver.account"}],
                     "text": "{number} should have left at {departs}.", "text_ar": "تأخرت الرحلة {number}"}]
    bp["notifications"] = [{"event": "trip.send_back", "people": [{"creator": True}], "text": "{number} came back: {comment}"}]
    bp["dashboards"] = [{"key": "today", "label": "Today", "roles": ["planner"]}]
    bp["report_filters"] = ["depot"]
    count = {"entity": "trip", "measure": "count", "dashboard": True, "on": "today"}
    bp["reports"] += [{"key": "days", "label": "Days in each state", "entity": "trip", "measure": "days", "chart": "table"},
                      {"key": "by_driver", "label": "Trips by driver", "entity": "crew", "measure": "count", "group_by": "driver", "chart": "table", "period": "trip.departs", "every": [{"field": "name", "op": "!=", "value": "Omar"}]}]
    bp["reports"] += [count | {"key": "late_now", "label": "Late trips", "where": late, "period": "departs"}, count | {"key": "by_day", "label": "Trips by day", "group_by": "departs", "by": "day", "period": "departs"},
                      count | {"key": "by_kind", "label": "By kind", "group_by": "kind"}, {"key": "towns", "label": "Towns", "entity": "town", "measure": "count", "dashboard": True, "on": "today"},
                      count | {"key": "free_drivers", "label": "Drivers without a trip", "entity": "driver", "where": [{"via": "crew.driver", "all": [{"field": "trip.sys_state", "op": "!=", "value": "under_way"}], "none": True}]}]
    return bp


def test_times_lines_and_people_of_conditions_are_checked():
    assert not blueprint.problems(watch())
    for change, said in (
            (lambda b: b["alerts"][0]["where"].append({"field": "kind", "op": "=", "now": {}}), "is not a date"),
            (lambda b: b["alerts"][0]["where"][1]["now"].update(setting="nothing"), "not one of the settings"),
            (lambda b: b["alerts"][0].update(text="{nothing} is late"), "{nothing} does not lead to a field"),
            (lambda b: b["alerts"][0].update(people=[{"field": "departs"}]), "holds a user name"),
            (lambda b: b["alerts"][0].update(roles=[], people=[]), "name the roles"),
            (lambda b: b["alerts"][0]["where"].append({"field": "kind", "op": "=", "path": "kind"}), "does not lead to a field here"),
            (lambda b: b["alerts"][0]["where"].append({"all": [{"field": "kind", "op": "=", "value": "x"}]}), "needs 'via'"),
            (lambda b: b["alerts"][0]["where"].append({"field": "kind"}), "needs a field and op"),
            (lambda b: b["entities"]["trip"]["checks"][2].update(unless_none=["name"]), "not one of the fields of match"),
            (lambda b: b["entities"]["event"].update(creates={"driver": []}), "may not create event"),
            (lambda b: b["entities"]["trip"]["steps"]["other_bay"].update(below={"stop": "again"}), "not a transition of lines"),
            (lambda b: b["settings_access"].update(confirm=["nobody"]), "not one of the roles"),
            (lambda b: b["entities"]["stop"].update(own_changes=["station"]), "may not change stop"),
            (lambda b: b["rights"]["conflicts"][0].update(rights=["trip:create", "trip:create"]), "twice"),
            (lambda b: b["manual"][0]["steps_ar"].pop(), "the same number of steps"),
            (lambda b: b["manual"].append(b["manual"][0]), "stands there twice"),
            (lambda b: b["rights"]["conflicts"][0]["rights"].append("trip:step:fly"), "not a right of this application"),
            (lambda b: b["assistant"]["roles"].append("nobody"), "not one of the roles"),
            (lambda b: b["assistant"]["prepare"].update(entity="nothing"), "is not an entity"),
            (lambda b: b["assistant"]["prepare"].update(ready="nothing"), "is not a transition of trip"),
            (lambda b: b["assistant"]["prepare"]["fields"].pop(0), "the required field depot is missing"),
            (lambda b: b["assistant"]["prepare"]["fields"].pop(1), "name the start and the end"),
            (lambda b: b["assistant"]["prepare"]["fields"].append({"field": "minutes"}), "not a field of trip that people enter"),
            (lambda b: b["assistant"]["prepare"]["fields"][0].update(count_field="name"), "is not a whole number"),
            (lambda b: b["assistant"]["prepare"]["lines"].append({"entity": "town", "field": "name", "offer": True}), "has no line under trip"),
            (lambda b: b["assistant"]["prepare"]["lines"][0].pop("offer"), "either from and to, or offer"),
            (lambda b: b["assistant"]["words"].update({"trip.nowhere": ["x"]}), "neither an entity nor one of its states"),
            (lambda b: b["entities"]["trip"]["copies"].update({"from": "minutes"}), "is not a date or time that people enter"),
            (lambda b: b["entities"]["trip"]["copies"].update(lines=["town"]), "has no line under trip"),
            (lambda b: b["fields"]["trip"]["phone"].update(take={"from": "depot.nothing"}), "of the same kind"),
            (lambda b: b["fields"]["trip"]["late"].update(compute={"op": "minutes", "fields": ["departs", "kind"]}), "is not a time"),
            (lambda b: b["business_rules"]["LONG"]["sources"].update(longest="settings.nothing"), "must be one of the settings"),
            (lambda b: b["entities"]["town"].update(available=[]) if "town" in b["entities"] else b["entities"].update(town={"available": []}), "nothing books town"),
            (lambda b: b["entities"]["driver"]["available"][0].update(message="{nothing}"), "does not lead to a field"),
            (lambda b: b["reports"][-1].update(on="nothing"), "not one of the dashboards"),
            (lambda b: b["reports"][-1].update(by="day", group_by="name"), "can be grouped by day"),
            (lambda b: b["reports"][-1].update(period="name"), "is not a date or a time"),
            (lambda b: b["reports"][-1].update(period="name.departs"), "is not a date or a time"),
            (lambda b: b["reports"][-1].update(measure="days"), "days in each state need"),
            (lambda b: b["reports"][-1].update(every=[]), "by a reference can list"),
            (lambda b: b["fields"]["stop"]["place_no"].update(numbered="starts"), "must be the link to it")):
        change(bp := watch())
        assert any(said in p for p in blueprint.problems(bp)), (said, blueprint.problems(bp))
    for stack in ("laravel", "spring"):
        with pytest.raises(g.GeneratorError):
            g.generate(watch(), stack)


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
def test_the_running_application_watches_the_time(tmp_path):
    from datetime import datetime, timedelta, timezone
    refused, equal = conformance.refused, conformance.equal
    with _aspnet(tmp_path, watch(), "watch-aspnet") as app:
        w = conformance.World(app.base)

        def account(name, role):
            status, got = w.admin.ask("POST", "users", {"username": name, "name": name, "password": conformance.PASSWORD, "must_change": False, "org": w.units["A"], "roles": [{"role": role}], "employee_no": name})
            assert status == 200, got
            return conformance.Client(app.base, name)
        paula, peter, olaf, ali, stan = (account(*x) for x in (("paula", "planner"), ("peter", "planner"), ("olaf", "officer"), ("ali", "driver"), ("stan", "station")))
        now = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)

        def at(minutes):
            return (now + timedelta(minutes=minutes)).isoformat()

        def failed(answer, *said):
            refused(answer, 422, "check")
            assert all(s in answer[1]["error"]["message"] for s in said) and len(answer[1]["error"]["reasons"]) == len(said), answer
        year = (now + timedelta(hours=4)).year
        north, south = (paula.new("depot", name=n, reference_format=f"{n[0]}-{{year}}-{{number}}", phone=p)["id"] for n, p in (("North", "111"), ("South", "222")))
        equal(paula.ask("PUT", f"records/depot/{south}", {"version": 1, "values": {"name_ar": "الجنوب"}})[0], 200)
        ajman, hatta = (paula.new("town", name=n)["id"] for n in ("Ajman", "Hatta"))
        paula.new("depot_town", depot=north, town=ajman)

        def plan(c, start, end, **more):
            return c.ask("POST", "records/trip", {"values": {"depot": north, "kind": "bus", "departs": at(start), "arrives": at(end)} | more})
        # Relative to now, a limit from the settings, a table that limits only those it names, and all reasons at once.
        failed(plan(paula, -5, 60, town=hatta), f"N-{year}-000001: the departure 20", "North does not go to Hatta.")
        refused(plan(paula, 5, 606), 422, "rule")
        trip = plan(paula, 5, 125, town=ajman)[1]
        equal([trip["values"][n] for n in ("minutes", "phone", "late")], [120, "111", None])
        equal(plan(paula, 5, 60, depot=south, town=hatta, phone="9")[1]["values"]["phone"], "9")
        # A format that could give the same number twice is refused.
        for form, code in (("N-{year}-{number}", "duplicate"), ("X-{number}", "number_format"), ("X-{year}", "number_format"), ("X-{month}-{number}", "number_format")):
            refused(paula.ask("PUT", f"records/depot/{south}", {"version": 2, "values": {"reference_format": form}}), 422, "validation", reference_format=code)
        # An administrator gives a right and takes it again: it counts with the next request, conflicting duties need a reason, and the log keeps it.
        rights = lambda role, **more: w.admin.ask("PUT", f"roles/{role}", more)  # noqa: E731
        equal([paula.ask("GET", "roles")[0], paula.ask("PUT", "roles/planner", {"rights": {"trip:delete": True}})[0], rights("planner", rights={"trip:fly": True})[0], rights("nobody", rights={})[0]], [403, 403, 422, 404])
        refused(rights("driver", rights={"trip:step:release": True, "trip:create": True}), 409, "conflicting_duties", reason="required")
        equal(rights("driver", rights={"trip:step:release": True, "trip:create": True}, reason="One person at night")[0], 200)
        logged = w.admin.ask("GET", "audit", params={"action": "rights"})[1]["items"]
        equal(["One person at night" in json.dumps(logged[0]), len(logged)], [True, 1])
        equal([ali.ask("GET", "meta")[1]["entities"]["trip"]["can"]["create"], rights("driver", rights={"trip:step:release": False, "trip:create": False})[0]], [True, 200])
        got = rights("planner", rights={"trip:read": False})[1]
        equal([paula.ask("GET", "records/trip")[0], next(r for r in got["roles"] if r["key"] == "planner")["changed"]], [403, ["trip:read"]])
        equal([rights("planner", rights={"trip:read": True})[0], paula.ask("GET", "records/trip")[0], rights("planner", active=False)[0], paula.ask("GET", "records/trip")[0]], [200, 200, 200, 403])
        equal([w.admin.ask("DELETE", "roles/planner")[0], rights("planner", active=True)[0], paula.ask("GET", "records/trip")[0]], [409, 200, 200])
        # An error has one defect with a number, however often it happens; without what people entered. Another person confirms that it is solved.
        app.sql("EXEC sp_rename 'town', 'town_away'" if app.env["DB_CONNECTION"] == "sqlsrv" else "ALTER TABLE town RENAME TO town_away")
        errors = [c.ask("GET", "records/town", params={"q": "password=Hidden-Word-77"})[1]["error"] for c in (paula, peter, paula, peter)]
        app.sql("EXEC sp_rename 'town_away', 'town'" if app.env["DB_CONNECTION"] == "sqlsrv" else "ALTER TABLE town_away RENAME TO town")
        equal([{e["code"] for e in errors}, len({e["message"] for e in errors})], [{"defect"}, 1])
        found = paula.ask("GET", "defects", params={"state": "open"})[1]["items"]
        equal([[d["times"], d["state"], d["severity"], d["number"] in errors[0]["message"]] for d in found], [[4, "new", "high", True]])
        equal(["Hidden" in json.dumps(found), "SELECT" in errors[0]["message"], ali.ask("GET", "defects")[0], paula.ask("POST", f"defects/{found[0]['id']}/status", {"state": "in_work"})[0]], [False, False, 403, 403])
        equal(len([n for n in olaf.ask("GET", "notes")[1] if n["entity"] == "sys_defects"]), 1)
        equal("Hidden" in app.log.read_text(encoding="utf-8", errors="replace"), False)

        # A first analysis is only a text. The manual answers with its own steps, or says that it has no answer.
        equal(paula.ask("POST", f"defects/{found[0]['id']}/analysis")[0], 403)
        analysed = olaf.ask("POST", f"defects/{found[0]['id']}/analysis")[1]
        equal([analysed["analysis_by"], analysed["state"], "Hidden" in analysed["analysis"], "Proposal" in analysed["analysis"]], ["rules", "new", False, True])
        ask = lambda text: [p["key"] for p in ali.ask("POST", "help/questions", {"text": text})[1]["parts"]]  # noqa: E731
        equal([ask("How do I sign in to my trip?"), ask("كيف أسجل حضوري"), ask("How do I order a fuel card?"), ask("the")], [["sign"], ["sign"], [], []])
        equal([p["own"] for p in ali.ask("GET", "help")[1]["parts"]], [True, True])

        def move(c, state, **more):
            return c.ask("POST", f"defects/{found[0]['id']}/status", {"state": state} | more)
        refused(move(olaf, "confirmed"), 409, "wrong_state")
        equal(move(olaf, "in_work")[0], 200)
        refused(move(olaf, "confirmed"), 409, "wrong_state")
        refused(move(olaf, "solved"), 422, "validation", version="required")
        equal(move(olaf, "solved", version="1.0.1")[1]["solved_in"], "1.0.1")
        refused(move(olaf, "confirmed"), 409, "same_person")
        equal(move(w.admin, "confirmed")[1]["state"], "confirmed")
        status, told = ali.ask("POST", "defects", {"kind": "report", "text": "The list is empty, my password: Hidden-Word-77 and phone 0501234567", "place": "/e/trip/7"})
        said = json.dumps(paula.ask("GET", "defects", params={"state": "open"})[1]["items"])
        equal([status, "The list is empty" in said, "Hidden" in said, "0501234567" in said], [201, True, False, False])
        # Files are for fewer people than the record, and a renamed program is no document.
        address, paper = f"records/trip/{trip['id']}/files", conformance.base64.b64encode(b"%PDF-1.4 list").decode()
        equal([paula.ask("POST", address, {"name": "list.pdf", "content": paper})[0], peter.ask("GET", address)[0], olaf.ask("GET", address)[0]], [201, 200, 403])
        refused(paula.ask("POST", address, {"name": "run.pdf", "content": conformance.base64.b64encode(b"MZ" + bytes(90)).decode()}), 415, "file")
        # Somebody locked out is let in again by an administrator.
        for _ in range(6):
            conformance.Client(app.base, "stan", "wrong")
        equal(conformance.Client(app.base, "stan").token, "")
        one = next(u for u in w.admin.ask("GET", "users")[1] if u["username"] == "stan")
        equal(one["locked"], True)
        equal(w.admin.ask("PUT", f"users/{one['id']}", {"name": "Stan", "org": one["org"], "roles": [{"role": "station"}], "employee_no": "stan", "unlock": True})[0], 200)
        assert conformance.Client(app.base, "stan").token
        # Who reads Arabic sees the Arabic names, and the other name where there is none.
        equal([sorted(x["label"] for x in paula.ask("GET", "options/trip/depot", headers=h)[1]) for h in ({}, {"X-Language": "ar"})], [["North", "South"], ["North", "الجنوب"]])
        # Each planner changes only the own trips; an officer changes all.
        mine = peter.get("trip", trip["id"])
        equal([mine["can"]["update"], mine["can"]["actions"], paula.get("trip", trip["id"])["can"]["update"]], [False, [], True])
        refused(peter.ask("PUT", f"records/trip/{trip['id']}", {"version": 1, "values": {"note": "x"}}), 403)
        refused(peter.ask("POST", "records/stop", {"values": {"trip": trip["id"], "starts": at(6), "ends": at(7)}}), 403)
        refused(peter.act("trip", trip["id"], "release"), 403, "forbidden")
        equal(olaf.ask("PUT", f"records/trip/{trip['id']}", {"version": 1, "values": {"note": "x"}})[0], 200)
        # Lines are compared with each other.
        paula.new("stop", trip=trip["id"], starts=at(20), ends=at(40))
        paula.new("stop", trip=trip["id"], starts=at(40), ends=at(50))
        failed(paula.ask("POST", "records/stop", {"values": {"trip": trip["id"], "starts": at(39), "ends": at(45)}}), "Two stops overlap.")
        # Lines number themselves, and close the gap when one goes.
        extra = [paula.new("stop", trip=trip["id"], starts=at(60 + n), ends=at(61 + n)) for n in (0, 5)]
        equal([x["values"]["place_no"] for x in extra], [3, 4])
        equal(paula.ask("DELETE", f"records/stop/{extra[0]['id']}?version=1")[0], 200)
        last = paula.get("stop", extra[1]["id"])
        equal([last["values"]["place_no"], paula.ask("DELETE", f"records/stop/{last['id']}?version={last['version']}")[0]], [3, 200])
        # A copy takes the lines along and moves every time; the number is new, and nothing of the way of the first one stays.
        status, copy = paula.ask("POST", f"records/trip/{trip['id']}/copy", {"start": at(1445)})
        equal([status, copy["left_out"], copy["values"]["arrives"], copy["values"]["minutes"], copy["state"], copy["number"] != trip["number"]], [201, [], at(1565), 120, trip["state"], True])
        stops = paula.ask("GET", "records/stop", params={"filter": json.dumps([{"field": "trip", "op": "=", "value": copy["id"]}]), "dir": "asc"})[1]["items"]
        equal([[s["values"][n] for n in ("starts", "ends")] for s in stops], [[at(1460), at(1480)], [at(1480), at(1490)]])
        refused(paula.ask("POST", f"records/trip/{trip['id']}/copy", {"start": "soon"}), 422, "validation", departs="invalid")
        refused(paula.ask("POST", f"records/depot/{north}/copy", {"start": at(1)}), 404)
        equal(paula.ask("DELETE", f"records/trip/{copy['id']}?version={copy['version']}")[0], 200)
        equal([paula.get("trip", trip["id"])["can"]["copy"], paula.get("depot", north)["can"]["copy"]], [True, False])
        # A driver is offered only with a licence for this kind until the end of the trip.
        good, no_licence = (paula.new("driver", name=n, account=a)["id"] for n, a in (("Ali", "ali"), ("Omar", "omar")))
        day = (now + timedelta(hours=4)).date()
        for d in (good, no_licence):
            paula.new("fitness", driver=d, checked=str(day), result="fit")
        paula.new("licence", driver=good, kind="bus", first_day=str(day - timedelta(days=1)), last_day=str(day + timedelta(days=1)))
        paula.new("licence", driver=no_licence, kind="car", first_day=str(day - timedelta(days=1)), last_day=str(day + timedelta(days=1)))
        equal(w.admin.ask("PUT", "settings/longest_minutes", {"value": 9999})[0], 200)
        long = plan(paula, 5, 4 * 1440)[1]
        for t, offered in ((trip, [good]), (long, [])):
            equal([x["id"] for x in paula.ask("GET", "options/crew/driver", params={"parents": json.dumps({"trip": t["id"]})})[1]], offered)
        # A choice is found by what it shows: its number and the names in it, in any order.
        typed = lambda text: trip["id"] in [x["id"] for x in paula.ask("GET", "options/crew/trip", params={"q": text})[1]]  # noqa: E731
        equal([typed(trip["number"]), typed(f"{trip['number'][-3:]} {trip['number'][:2]}"), typed("north nowhere"), typed("%")], [True, True, False, False])
        crew = {"trip": trip["id"], "driver": no_licence}
        failed(paula.ask("POST", "records/crew", {"values": crew | {"duty": "trainee"}}), "Omar has no licence", "A trainee is never alone.")
        release = {"version": 2, "employee_no": "olaf", "code": "482913", "values": {"bay": "B7"}}
        equal(olaf.ask("POST", "code", {"old": conformance.PASSWORD, "code": "482913"})[0], 200)
        failed(olaf.ask("POST", f"records/trip/{trip['id']}/actions/release", release), "A trip needs exactly one first driver.")
        line = paula.new("crew", trip=trip["id"], driver=good, duty="first")
        # The reason of a return stays in the record, and only its creator hears of it.
        equal(olaf.ask("POST", f"records/trip/{trip['id']}/actions/release", release)[0], 200)
        back = olaf.ask("POST", f"records/trip/{trip['id']}/actions/send_back", {"version": 3, "comment": "The route is not clear at all."})[1]
        equal(back["values"]["refused_because"], "The route is not cle")
        equal([[n["message"] for n in c.ask("GET", "notes")[1]] for c in (paula, peter)], [[f"N-{year}-000001 came back: The route is not clear at all."], []])
        equal(olaf.ask("POST", f"records/trip/{trip['id']}/actions/release", release | {"version": 4})[0], 200)
        refused(paula.ask("PUT", f"records/depot/{north}", {"version": 1, "values": {"reference_format": "Z-{year}-{number:4}"}}), 422, "check")
        equal(paula.ask("PUT", f"records/depot/{north}", {"version": 1, "values": {"phone": "333"}})[0], 200)
        # Late after the minutes of the setting: one alert for each trip, for planners and the driver, until it leaves.
        equal(ali.act("crew", line["id"], "sign")[0], 200)
        # Another bay takes back the sign-in; nobody can do that alone. Roles of the blueprint change and confirm settings.
        refused(ali.act("crew", line["id"], "again"), 409, "automatic")
        equal(paula.get("trip", trip["id"])["state"], "ready")
        moved = olaf.ask("POST", f"records/trip/{trip['id']}/actions/other_bay", {"version": olaf.get("trip", trip["id"])["version"], "values": {"bay": "C1"}})
        equal([moved[0], moved[1]["state"], paula.get("crew", line["id"])["state"]], [200, "released", "waiting"], str(moved))
        equal(ali.act("crew", line["id"], "sign")[0], 200)
        equal(paula.get("trip", trip["id"])["state"], "ready")
        rest = "settings/rest_minutes"
        refused(paula.ask("PUT", rest, {"value": 30, "source": "Policy 1"}), 403)
        refused(ali.ask("GET", "settings"), 403)
        equal(olaf.ask("PUT", rest, {"value": 30, "source": "Policy 1"})[0], 200)
        refused(olaf.ask("POST", f"{rest}/decide", {"yes": True}), 403)
        got = paula.ask("POST", f"{rest}/decide", {"yes": True})
        equal([got[0], next((x["value"], x["can_change"], x["can_confirm"]) for x in got[1] if x["name"] == "rest_minutes")], [200, (30, False, True)])

        def board(c, **more):
            return c.ask("GET", "dashboard", params=more)[1]

        def told(c):
            return [n["message"] for n in c.ask("GET", "notes")[1] if "should have left" in n["message"]]
        equal([board(paula)["alerts"], told(paula)], [[], []])
        app.sql("UPDATE trip SET departs = ? WHERE id = ?", at(-11).replace("T", " "), trip["id"])
        for _ in range(2):  # a second run sends nothing again
            app.tick()
        equal([[a["title"] for a in board(paula)["alerts"]], len(told(paula)), len(told(peter)), len(told(ali)), len(told(olaf)), len(told(stan))], [[f"N-{year}-000001 bus"], 1, 1, 1, 0, 0])
        equal(paula.get("trip", trip["id"])["number"] in told(ali)[0], True)
        # Figures, groups by day and the records behind them agree; a filter that a report does not know is named.
        got = {r["key"]: r for r in board(paula, on="today")["reports"]}
        equal([got["late_now"]["rows"][0]["value"], got["free_drivers"]["rows"][0]["value"], sum(int(r["value"]) for r in got["by_day"]["rows"])], ["1", "1", 3])
        refused(olaf.ask("GET", "dashboard", params={"on": "today"}), 404)
        local = str((now + timedelta(minutes=5, hours=4)).date())
        some = next(r for r in got["by_day"]["rows"] if r["group"] == local)
        behind = paula.ask("GET", "records/trip", params={"behind": json.dumps({"report": "by_day", "group": local, "scope": {}})})[1]
        equal(str(behind["total"]), some["value"])
        got = {r["key"]: r for r in board(paula, on="today", scope=json.dumps({"depot": south, "from": local}))["reports"]}
        equal([got["by_kind"]["rows"], got["by_kind"]["left"], got["towns"]["left"]], [[{"group": "bus", "label": "bus", "value": "1"}], ["from"], ["depot", "from"]])
        equal(paula.ask("GET", "records/trip", params={"behind": json.dumps({"report": "by_kind", "group": "bus", "scope": {"depot": south}})})[1]["total"], 1)
        refused(paula.ask("GET", "reports/by_kind", params={"scope": json.dumps({"town": 1})}), 400, "filter")
        # The same figures at another moment; who has nothing to count is listed with 0; and how long each trip was in its state.
        clock = lambda minutes: (now + timedelta(minutes=minutes, hours=4)).strftime("%Y-%m-%dT%H:%M")  # noqa: E731
        got = {r["key"]: r for r in board(paula, on="today", scope=json.dumps({"at": clock(-10)}))["reports"]}
        equal([got["late_now"]["rows"][0]["value"], got["late_now"]["left"], got["by_kind"]["left"]], ["0", [], ["at"]])
        equal(paula.ask("GET", "records/trip", params={"behind": json.dumps({"report": "late_now", "group": "", "scope": {"at": clock(-10)}})})[1]["total"], 0)
        refused(paula.ask("GET", "reports/late_now", params={"scope": json.dumps({"at": "noon"})}), 400, "filter")
        for scope, count in (({}, "1"), ({"to": "2001-01-01"}, "0")):
            equal([(x["label"], x["value"]) for x in paula.ask("GET", "reports/by_driver", params={"scope": json.dumps(scope)})[1]["rows"]], [("Ali", count)])
        with pytest.raises(Exception, match="does not change"):
            app.sql("UPDATE sys_audit SET at = at")
        engine = os.environ.get("AAI_REAL_DB", "")
        app.sql({"sqlsrv": "DROP TRIGGER sys_audit_stays", "pgsql": "DROP TRIGGER sys_audit_stays ON sys_audit"}.get(engine, "DROP TRIGGER sys_audit_stays_update"))
        app.sql("UPDATE sys_audit SET at = ? WHERE entity = 'trip' AND record_id = ? AND action = 'create'", at(-3 * 1440).replace("T", " "), long["id"])
        since = str((now + timedelta(hours=4) - timedelta(days=1)).date())
        mine = [x for x in paula.ask("GET", "reports/days", params={"scope": json.dumps({"from": since})})[1]["rows"] if x["group"] == long["id"]]
        equal([(x["state"], x["value"]) for x in mine], [("planned", "2")])
        # The calendar of a driver: the trip, and every reason against a period.
        period = lambda first, last: paula.ask("GET", f"records/driver/{good}/calendar", params={"from": at(first), "to": at(last)})  # noqa: E731
        got = period(-60, 60)[1]
        equal([[(x["id"], x["from"]) for x in got["uses"]], got["missing"]], [[(trip["id"], at(-11))], []])
        equal([[x["id"] for x in period(5 * 1440, 6 * 1440)[1][n]] for n in ("uses", "taken")], [[], []])
        equal([m["message"] for m in period(5 * 1440, 6 * 1440)[1]["missing"]], ["Ali has no licence."])
        equal([period(60, 0)[0], period(0, 90 * 1440)[0], paula.ask("GET", "records/town/1/calendar", params={"from": at(0), "to": at(1)})[0]], [400, 400, 404])
        # The log says who tried what without permission, and nothing about a record that never was.
        refused(ali.ask("GET", f"records/trip/{long['id']}"), 404)
        ali.ask("GET", "records/trip/987654")
        tried = w.admin.ask("GET", "audit", params={"username": "ali", "action": "refused"})[1]
        equal([tried["items"][0][n] for n in ("username", "request", "record_id")], ["ali", f"GET /api/records/trip/{long['id']}", long["id"]])
        equal([w.admin.ask("GET", "audit", params={"username": "ali", "to": "2001-01-01"})[1]["total"], ali.ask("GET", "audit/export", params={"format": "xlsx"})[0]], [0, 403])
        assert w.admin.ask("GET", "audit/export", params={"format": "xlsx", "action": "refused"})[1][:2] == b"PK"
        refused(paula.ask("GET", "records/town", params={"behind": json.dumps({"report": "by_kind"})}), 404)
        # It leaves: the alert closes by itself, and a corrected time reaches the trip.
        refused(olaf.ask("POST", "records/event", {"values": {"trip": trip["id"], "kind": "departure", "at": at(3)}}), 403)
        event = stan.new("event", trip=trip["id"], kind="departure", at=at(3))
        app.tick()
        equal([board(paula)["alerts"], paula.get("trip", trip["id"])["values"]["late"]], [[], 14])
        equal(olaf.ask("PUT", f"records/event/{event['id']}", {"version": 1, "values": {"at": at(-1)}})[0], 200)
        equal(paula.get("trip", trip["id"])["values"]["late"], 10)
        # The assistant prepares a trip from a sentence. It asks for what is missing, writes nothing before the confirmation, gives true reasons, and never decides.
        day = (now + timedelta(days=9)).date()
        fresh = [paula.new("driver", name=n)["id"] for n in ("Zara", "Yasin")]
        paula.new("licence", driver=fresh[0], kind="bus", first_day=str(day), last_day=str(day))
        paula.new("fitness", driver=fresh[0], checked=str(now.date()), result="fit")

        def say(c, text="", draft=None, **more):
            status, got = c.ask("POST", "assistant/messages", {"text": text, "draft": draft} | more)
            assert status == 200, got
            return got
        many = paula.ask("GET", "records/trip")[1]["total"]
        a = say(paula, f"Please plan a trip with 12 people on {day} at 9 AM")
        equal([a["result"], [p["label"] for p in a["picks"]], a["proposal"]], ["ASKED", ["North", "South"], None])
        b = say(paula, "", a["draft"], field="depot", value=str(north))
        assert b["result"] == "ASKED" and "Arrives" in b["say"], b
        c = say(paula, "11:30", b["draft"])
        values = c["summary"][0]["item"]["values"]
        equal([c["result"], values["depot"], values["passengers"], values["departs"][:16], values["arrives"][11:16], c["summary"][1]["item"]["labels"]["driver"], c["summary"][1]["notes"]],
              ["PROPOSED", north, 12, f"{day}T05:00", "07:30", "Zara", {"driver": "only"}])
        equal([paula.ask("GET", "records/trip")[1]["total"], peter.ask("POST", "assistant/confirm", {"proposal": c["proposal"]})[0]], [many, 404])
        newer = say(paula, "14 people", c["draft"])
        refused(paula.ask("POST", "assistant/confirm", {"proposal": c["proposal"]}), 409, "old_summary")
        done = paula.ask("POST", "assistant/confirm", {"proposal": newer["proposal"]})
        equal([done[0], paula.ask("POST", "assistant/confirm", {"proposal": newer["proposal"]})[1], paula.ask("GET", "records/trip")[1]["total"]], [201, done[1], many + 1])
        made = paula.get("trip", done[1]["id"])
        equal([made["values"]["passengers"], made["state"], "assistant" in [x["action"] for x in paula.ask("GET", f"records/trip/{made['id']}/audit")[1]]], [14, "planned", True])
        why = say(paula, f"why can Zara not drive on {day} at 10?")
        assert made["number"] in why["reasons"][0]["error"]["error"]["message"], why
        equal(say(paula, f"كم رحلة يوم {day}")["say"].split()[0], "1")
        count = say(paula, f"How many trips are there on {day}?")
        equal([count["say"][:6], paula.ids("trip", filter=count["links"][0]["filter"])], ["1 Trip", [made["id"]]])
        # A decision, a code and a request with the mark of the assistant are refused and recorded; the code is nowhere.
        equal([say(paula, f"Release {made['number']}")["result"], say(paula, "my code is 482913")["result"]], ["REFUSED", "REFUSED"])
        refused(olaf.ask("POST", f"records/trip/{made['id']}/actions/release", {"version": 1}, headers={"X-Assistant": "1"}), 403, "assistant")
        refused(paula.ask("PUT", f"records/trip/{made['id']}", {"version": 1, "values": {"passengers": 3}}, headers={"X-Assistant": "1"}), 403, "assistant")
        seen = olaf.ask("GET", "assistant/actions")[1]
        equal([seen["items"][0]["result"], "482913" in json.dumps(seen), len([x for x in seen["items"] if x["result"] == "CONFIRMED" and x["record_id"] == made["id"]])], ["REFUSED", False, 1])
        equal([paula.ask("GET", "assistant/actions")[0], ali.ask("POST", "assistant/messages", {"text": "hello"})[0]], [403, 403])
        # What it filled in is noted by the names of the fields.
        note = {"entity": "trip", "fields": ["depot", "passengers"], "stopped": True}
        equal([paula.ask("POST", "assistant/fills", note)[0], ali.ask("POST", "assistant/fills", note)[0], paula.ask("POST", "assistant/fills", note | {"fields": ["4 seats"]})[0]], [201, 403, 422])
        equal([olaf.ask("GET", "assistant/actions")[1]["items"][0][k] for k in ("request", "result")], ["depot, passengers", "STOPPED"])


def test_steps_checks_and_moves_name_known_things():
    assert not blueprint.problems(journeys())
    bp = journeys()
    e = bp["entities"]
    e["trip"]["steps"] = {"fly": {}, "release": {"fields": ["bay"], "required": ["note"], "stamp": {"at": "bay"}, "clear": ["departs"], "opens": {"before": "depot.name", "setting": "never"}}}
    e["trip"]["number_by"]["format"] = "colour"
    e["crew"]["checks"][0] |= {"match": {"driver": "driver.nothing"}, "above_steps": ["jump"]}
    e["event"]["moves"][0] |= {"action": "land"}
    e["trip"]["filters"]["driver"][0]["via"] = "crew.driver"
    said = " ".join(blueprint.problems(bp))
    for part in ("steps.fly: is not a transition", "field note is not one of", "bay must be a datetime", "departs cannot be emptied", "'never' is not one of the settings", "'depot.name' is not a time",
                 "'colour' is not a text", "'driver.nothing' does not lead", "'land' is not a transition", "'crew.driver' is not a reference to trip"):
        assert part in said, f"{part} // {said}"
    del (plain := journeys())["entities"]["crew"]["bookings"]
    for other in set(g.BACKENDS) - set(g.WORK):
        with pytest.raises(g.GeneratorError, match="does not know"):
            g.generate(plain, other)


def shifts() -> dict:
    """Journeys with limits of the working time, rest between duties, and dates moved by a number of the record."""
    bp = journeys()
    tables, own = bp["data_model"]["entities"], bp["entities"]
    planner = {op: ["planner"] for op in ("create", "update", "delete")} | {"read": ["planner", "officer"]}
    who, time = {"type": "reference", "to": "driver", "required": True}, {"type": "datetime", "required": True}
    tables["driver"]["fields"]["drives_since"] = {"type": "date"}
    tables["trip"]["fields"]["experience"] = {"type": "integer"}
    tables["duty"] = {"access": planner, "fields": {"driver": who, "starts": time, "ends": time, "really_ends": {"type": "datetime"}, "pause": {"type": "integer"}}}
    bp["settings"] |= {"most_driving": {"label": "Most driving", "default": 540, "minimum": 1, "maximum": 1440}, "most_work": {"label": "Most work in two days", "default": 1200, "minimum": 1, "maximum": 2880},
                       "least_rest": {"label": "Rest", "default": 660, "minimum": 0, "maximum": 2880}, "most_people": {"label": "People of a trip", "default": 50, "minimum": 1, "maximum": 500}}
    own["crew"]["checks"] = [
        {"key": "experience", "table": "driver", "match": {"id": "driver"}, "where": [{"field": "drives_since", "op": "<=", "path": "trip.departs", "plus": {"path": "trip.experience", "unit": "months", "before": True}}],
         "when": [{"field": "trip.experience", "op": ">", "value": 0}], "message": "{driver} drives not long enough."}]
    own["crew"]["hours"] = [{"key": "driving", "resource": "driver", "period_of": "trip", "from": "departs", "to": "arrives", "minutes": 1440, "setting": "most_driving", "free_states": ["under_way"], "steps": ["release"],
                             "message": "{driver} would drive {worked} hours in 24 hours. The limit is {limit}.", "message_ar": "{driver}: {worked}"}]
    own["trip"]["checks"] = [{"key": "small", "table": "trip", "match": {"id": "id"}, "where": [{"field": "passengers", "op": ">", "setting": "most_people"}], "at_most": 0, "message": "Too many people."}]
    own["duty"] = {"hours": [{"key": "work", "resource": "driver", "from": "starts", "to": "ends", "real_to": "really_ends", "less": "pause", "days": 2, "setting": "most_work", "message": "{driver} would work {worked}."}],
                   "checks": [{"key": "rest", "table": "duty", "match": {"driver": "driver"}, "others": True, "at_most": 0, "message": "{driver} needs the rest.", "where": [
                       {"field": "starts", "op": "<", "path": "ends", "plus": {"setting": "least_rest"}}, {"field": "ends", "op": ">", "path": "starts", "plus": {"setting": "least_rest", "before": True}}]}]}
    return bp


def test_limits_of_hours_and_moved_times_are_checked():
    assert not blueprint.problems(shifts()), blueprint.problems(shifts())
    for change, said in (
            (lambda b: b["crew"]["hours"][0].update(resource="trip", period_of="driver"), "must be a date with time"),
            (lambda b: b["crew"]["hours"][0].update(days=1), "either minutes or days"),
            (lambda b: b["crew"]["hours"][0].update(setting="nothing"), "not one of the settings"),
            (lambda b: b["crew"]["hours"][0].update(steps=["fly"]), "is not a transition"),
            (lambda b: b["crew"]["hours"][0].update(message="{nothing}"), "does not lead to a field"),
            (lambda b: b["duty"]["hours"][0].update(less="starts"), "must be a whole number"),
            (lambda b: b["duty"]["checks"][0]["where"][0]["plus"].update(setting="nothing"), "not one of the settings"),
            (lambda b: b["duty"]["checks"][0]["where"][0]["plus"].update(path="starts"), "does not lead to a whole number"),
            (lambda b: b["trip"]["checks"][0]["where"][0].update(field="kind"), "only a number")):
        change((bp := shifts())["entities"])
        assert any(said in p for p in blueprint.problems(bp)), (said, blueprint.problems(bp))
    for stack in ("laravel", "spring"):
        with pytest.raises(g.GeneratorError):
            g.generate(shifts(), stack)


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
def test_the_running_aspnet_application_limits_the_hours_of_people(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    refused, equal = conformance.refused, conformance.equal
    with _aspnet(tmp_path, shifts(), "shifts-aspnet") as app:
        w = conformance.World(app.base)
        c = w.person("planner1", "A-SALES", "planner")
        depot = c.new("depot", name="North", reference_format="N-{year}-{number}")["id"]
        ali, omar, sara = (c.new("driver", name=n, drives_since=d)["id"] for n, d in (("Ali", "2030-02-01"), ("Omar", "2010-01-01"), ("Sara", None)))

        def trip(start, end, **more):
            return c.new("trip", depot=depot, kind="bus", departs=start, arrives=end, **more)["id"]

        def crew(t, who):
            return c.ask("POST", "records/crew", {"values": {"trip": t, "driver": who}})
        # 9 hours in any 24 hours: 5 and 4 are fine, one minute more is not, and a day later it is fine again.
        equal(crew(trip("2031-03-01T06:00:00", "2031-03-01T11:00:00"), ali)[0], 201)
        equal(crew(trip("2031-03-01T14:00:00", "2031-03-01T18:00:00"), ali)[0], 201)
        got = crew(trip("2031-03-02T05:00:00", "2031-03-02T06:01:00"), ali)
        refused(got, 422, "check")
        equal(got[1]["error"]["message"], "Ali would drive 10:00 hours in 24 hours. The limit is 9:00.")
        equal(crew(trip("2031-03-02T11:00:00", "2031-03-02T14:00:00"), ali)[0], 201)
        # The trip moves, and with it the hours of its people.
        last = trip("2031-04-01T06:00:00", "2031-04-01T12:00:00")
        equal(crew(last, omar)[0], 201)
        refused(c.ask("PUT", f"records/trip/{last}", {"version": 1, "values": {"arrives": "2031-04-01T15:30:00"}}), 422, "check")
        refused(c.ask("POST", "records/trip", {"values": {"depot": depot, "kind": "bus", "departs": "2031-04-01T06:00:00", "arrives": "2031-04-01T07:00:00", "passengers": 51}}), 422, "check")
        # Two trips at the same moment for one person: only one fits.
        pair = [trip(f"2031-05-01T{h}:00:00", f"2031-05-01T{h + 5}:00:00") for h in (10, 16)]
        with ThreadPoolExecutor(2) as pool:
            equal(sorted(x[0] for x in pool.map(lambda t: crew(t, omar), pair)), [201, 422])
        # Experience in months until the day of the trip. Nothing known is not enough.
        hard = trip("2031-07-31T10:00:00", "2031-07-31T11:00:00", experience=18)
        refused(crew(hard, sara), 422, "check")
        refused(crew(trip("2031-07-31T10:00:00", "2031-07-31T11:00:00", experience=19), ali), 422, "check")
        equal(crew(trip("2031-08-01T10:00:00", "2031-08-01T11:00:00", experience=18), ali)[0], 201)

        def duty(start, end, **more):
            return c.ask("POST", "records/duty", {"values": {"driver": ali, "starts": start, "ends": end, **more}})
        # 11 hours of rest, and 20 hours in two days without the pauses.
        equal(duty("2031-03-01T06:00:00", "2031-03-01T16:00:00")[0], 201)
        refused(duty("2031-03-02T02:59:00", "2031-03-02T06:00:00"), 422, "check")
        refused(duty("2031-03-02T03:00:00", "2031-03-02T14:00:00"), 422, "check")
        equal(duty("2031-03-02T03:00:00", "2031-03-02T14:00:00", pause=60)[0], 201)
        refused(duty("2031-03-03T01:00:00", "2031-03-03T11:30:00"), 422, "check")
        equal(duty("2031-03-04T01:00:00", "2031-03-04T11:30:00")[0], 201)


def leave():
    """What a person asks for in whole days. 30 annual days a year; sick days are only counted."""
    everybody = ["driver", "supervisor", "hr"]
    return {"format": 1, "project": {"name": "Leave"}, "roles": [{"key": r, "label": r.title()} for r in everybody],
            "localization": {"languages": ["en", "ar"], "currency": "AED", "timezone": "Asia/Dubai"},
            "data_model": {"entities": {"request": {"fields": {
                "kind": {"type": "text", "length": 20, "values": ["ANNUAL", "SICK"], "required": True}, "starts": {"type": "date", "required": True}, "ends": {"type": "date", "required": True}},
                "access": {"create": ["driver"], "read": everybody, "update": ["driver"], "delete": []}}}},
            "entities": {"request": {"label": "Leave request", "label_ar": "طلب إجازة", "title": ["kind"], "number": "LR", "scopes": {"driver": "own"}, "person_days": {
                "from": "starts", "to": "ends", "apart": True, "kind": "kind", "free_states": ["rejected"], "limits": [{"setting": "annual_days", "value": "ANNUAL"}]}}},
            "fields": {"request": {"kind": {"label": "Kind", "label_ar": "النوع", "values": {"ANNUAL": {"label": "Annual", "label_ar": "سنوية"}, "SICK": {"label": "Sick", "label_ar": "مرضية"}}}}},
            "settings": {"annual_days": {"label": "Annual days a year", "default": 30, "minimum": 0, "maximum": 366}},
            "workflows": {"request_status": {"entity": "request", "initial": "pending", "states": {"pending": {}, "approved": {"final": True}, "rejected": {}}, "transitions": {
                "grant": {"from": ["pending"], "to": "approved", "roles": ["supervisor"], "not_by": ["start"]}, "refuse": {"from": ["pending"], "to": "rejected", "roles": ["supervisor"], "comment": True},
                "reopen": {"from": ["rejected"], "to": "pending", "roles": ["supervisor"]}}}},
            "reports": [{"key": "days", "label": "Leave days of each person", "label_ar": "أيام الإجازة", "entity": "request", "measure": "person_days", "chart": "table", "roles": everybody},
                        {"key": "my_days", "label": "My leave days", "label_ar": "أيام إجازتي", "entity": "request", "measure": "person_days", "chart": "table", "dashboard": True, "roles": everybody}]}


def test_days_of_people_name_dates_kinds_and_settings():
    assert not blueprint.problems(leave()), blueprint.problems(leave())
    for change, said in (
            ({"from": "kind"}, "must be a required date"), ({"free_states": ["gone"]}, "not a state"), ({"kind": "starts"}, "fixed values"),
            ({"limits": [{"setting": "nothing", "value": "ANNUAL"}]}, "not one of the settings"), ({"limits": [{"setting": "annual_days", "value": "PAID"}]}, "is not a value"),
            ({"apart": False, "limits": []}, "give a limit")):
        (bp := leave())["entities"]["request"]["person_days"].update(change)
        assert any(said in p for p in blueprint.problems(bp)), (said, blueprint.problems(bp))
    del (bp := leave())["entities"]["request"]["person_days"]
    assert any("person_days" in p for p in blueprint.problems(bp))  # the report needs them
    for stack in ("laravel", "spring"):
        with pytest.raises(g.GeneratorError):
            g.generate(leave(), stack)


def test_the_manual_explains_the_days_of_people(tmp_path):
    from aai.pipeline import generated_manual
    g.into(tmp_path, leave(), "aspnet")
    made = generated_manual.build(tmp_path)
    for part in ("One person cannot have two records for the same days.", "30. This is counted for each person.", "These records take no days: Rejected."):
        assert part in made["en"]
    assert "لا يمكن أن يكون للشخص الواحد سجلان للأيام نفسها." in made["ar"]


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
def test_the_running_application_counts_the_days_of_people(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    refused, equal = conformance.refused, conformance.equal
    with _aspnet(tmp_path, leave(), "leave-aspnet") as app:
        w = conformance.World(app.base)
        ali, omar, boss, hr = (w.person(n, "A-SALES", r) for n, r in (("ali", "driver"), ("omar", "driver"), ("boss", "supervisor"), ("hanna", "hr")))

        def ask(who, start, end, kind="ANNUAL"):
            return who.ask("POST", "records/request", {"values": {"kind": kind, "starts": start, "ends": end}})
        first = ask(ali, "2031-03-01", "2031-03-10")
        equal(first[0], 201)
        for start, end in (("2031-03-10", "2031-03-12"), ("2031-02-20", "2031-03-01"), ("2031-03-04", "2031-03-05"), ("2031-02-01", "2031-04-01")):
            got = ask(ali, start, end, "SICK")
            refused(got, 422, "check")
            assert "2031-03-01 – 2031-03-10" in got[1]["error"]["message"]
        equal(ask(ali, "2031-03-11", "2031-03-12", "SICK")[0], 201)  # the day after is free
        equal(ask(omar, "2031-03-01", "2031-03-10")[0], 201)  # another person
        # 10 of 30 are used: 21 are too many, 20 fit, and then nothing is left. Sick days have no limit.
        got = ask(ali, "2031-05-01", "2031-05-21")
        refused(got, 422, "check")
        equal(got[1]["error"]["message"], "Kind: Annual: 21 days are asked for in 2031, and 20 of 30 are left.")
        last = ask(ali, "2031-05-01", "2031-05-20")
        equal(last[0], 201)
        refused(ask(ali, "2031-06-01", "2031-06-01"), 422, "check")
        equal(ask(ali, "2031-06-01", "2031-07-30", "SICK")[0], 201)
        # Over the end of a year each year counts for itself.
        refused(ask(ali, "2031-12-31", "2032-01-05"), 422, "check")
        equal(ask(omar, "2031-12-22", "2032-01-30")[0], 201)
        refused(ask(omar, "2032-02-01", "2032-02-01"), 422, "check")
        # The supervisor sees what waits for a decision; the person who asked does not.
        waits = [t for t in boss.ask("GET", "dashboard")[1]["tasks"]]
        assert any(t["id"] == last[1]["id"] and t["state"] == "pending" and t["by"] == "Ali" for t in waits), waits
        equal([c.ask("GET", "dashboard")[1]["tasks"] for c in (ali, hr)], [[], []])
        # A refused request gives its days back, and takes them again when it is opened once more.
        i = last[1]["id"]
        equal(boss.act("request", i, "refuse", "Too many people are away")[0], 200)
        equal(ask(ali, "2031-05-20", "2031-05-25")[0], 201)
        refused(boss.act("request", i, "reopen"), 422, "check")
        # Changing the days of an own request is checked, and its own days are not counted twice.
        one = first[1]
        equal(ali.ask("PUT", f"records/request/{one['id']}", {"version": one["version"], "values": {"ends": "2031-03-09"}})[0], 200)
        refused(ali.ask("PUT", f"records/request/{one['id']}", {"version": one["version"] + 1, "values": {"ends": "2031-03-11"}}), 422, "check")
        # Two requests at the same moment: only one fits.
        with ThreadPoolExecutor(2) as pool:
            equal(sorted(x[0] for x in pool.map(lambda _: ask(omar, "2033-01-01", "2033-01-20"), range(2))), [201, 422])
        # A driver sees only the own days; HR sees everybody, also people without a request.
        w.person("zaid", "A-SALES", "driver")
        scope = {"scope": json.dumps({"to": "2031-12-31"})}

        def days(who, report="days"):
            return {(r["label"], r["kind"]): (r["value"], r["allowed"], r["left"]) for r in who.ask("GET", f"reports/{report}", params=scope)[1]["rows"]}
        equal(days(ali), {("Ali", "Annual"): (15, 30, 15), ("Ali", "Sick"): (62, None, None)})
        equal(days(hr), {**days(ali), ("Omar", "Annual"): (20, 30, 10), ("Omar", "Sick"): (0, None, None), ("Zaid", "Annual"): (0, 30, 30), ("Zaid", "Sick"): (0, None, None)})
        equal(days(ali, "my_days"), days(ali))
        equal({label for label, _ in days(hr, "my_days")}, {"Hanna"})  # the first page shows only the own days
        equal(hr.ask("GET", "reports/days/export", params={**scope, "format": "xlsx"})[0], 200)
        equal(omar.ask("GET", f"records/request/{i}")[0], 404)
        refused(ali.act("request", one["id"], "grant"), 403)


@pytest.mark.skipif(not REAL, reason="builds real applications; set AAI_REAL_APPS=1")
def test_the_running_application_proves_checks_and_exports(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta, timezone
    from zipfile import ZipFile
    refused, equal = conformance.refused, conformance.equal
    with _aspnet(tmp_path, journeys(), "journeys-aspnet") as app:
        w = conformance.World(app.base)

        def account(name, role, number, admin=False):
            status, got = w.admin.ask("POST", "users", {"username": name, "name": name, "password": conformance.PASSWORD, "must_change": False, "org": w.units["A"], "admin": admin,
                                                        "roles": [{"role": role}], "employee_no": number})
            assert status == 200, got
            return conformance.Client(app.base, name)
        planner, officer, station = account("paula", "planner", "E-1"), account("olaf", "officer", "E-2"), account("stan", "station", "E-3")
        ali, omar, second = account("ali", "driver", "E-4"), account("omar", "driver", "E-5"), account("sofia", "officer", "E-6", admin=True)
        refused(w.admin.ask("POST", "users", {"username": "twin", "name": "Twin", "password": conformance.PASSWORD, "roles": [], "employee_no": "e-2"}), 422, employee_no="duplicate")
        # A code is set with the own password, is never simple and never readable.
        refused(officer.ask("POST", "code", {"old": "wrong", "code": "482913"}), 422, "password")
        for simple in ("111111", "123456", "987654", "121212"):
            refused(officer.ask("POST", "code", {"old": conformance.PASSWORD, "code": simple}), 422, "code_simple")
        for c, code in ((officer, "482913"), (planner, "570261")):
            equal(c.ask("POST", "code", {"old": conformance.PASSWORD, "code": code})[0], 200)
        # Numbers by the format of the depot, counted for each depot.
        hpt, sal = (planner.new("depot", name=n, reference_format=f)["id"] for n, f in (("Heavy", "HPT-{year}-{number}"), ("Saloon", "SAL-{year}-{number:4}")))
        refused(planner.ask("POST", "records/depot", {"values": {"name": "Broken", "reference_format": "X"}}), 422, "validation", reference_format="number_format")
        now = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)

        def at(hours):
            return (now + timedelta(hours=hours)).isoformat()

        def trip(depot, start, end, **more):
            return planner.new("trip", depot=depot, kind="bus", departs=at(start), arrives=at(end), **more)
        first, other, third = trip(hpt, 0.5, 3, passengers=40, note="=1+1"), trip(sal, 100, 103, passengers=4), trip(hpt, 200, 203, passengers=30, note="ملاحظة عن HPT 12")
        year = (now + timedelta(hours=4)).year
        equal([first["number"], other["number"], third["number"]], [f"HPT-{year}-000001", f"SAL-{year}-0001", f"HPT-{year}-000002"])
        with ThreadPoolExecutor(6) as pool:
            made = [x["number"] for x in pool.map(lambda i: trip(sal, 300 + i, 301 + i), range(6))]
        equal(sorted(made), [f"SAL-{year}-{i:04d}" for i in range(2, 8)], "numbers of trips made at the same moment")
        # A driver needs a licence for this kind on every day, and the newest fitness must be good.
        d1, d2 = (planner.new("driver", name=n, account=a)["id"] for n, a in (("Ali", "ali"), ("Omar", "omar")))
        today = (now + timedelta(hours=4)).date()

        def crew(t, d):
            return planner.ask("POST", "records/crew", {"values": {"trip": t["id"], "driver": d}})
        got = crew(first, d1)
        refused(got, 422, "check")
        assert got[1]["error"]["message"].startswith("Ali has no licence for bus until 20") and got[1]["error"]["reasons"][1:] == ["Ali is not eligible."] and got[1]["error"]["message_ar"].startswith("لا توجد رخصة: Ali"), got
        for d in (d1, d2):
            planner.new("licence", driver=d, kind="bus", first_day=str(today - timedelta(days=9)), last_day=str(today + timedelta(days=5)))
        refused(crew(first, d1), 422, "check")
        old = planner.new("fitness", driver=d1, checked=str(today - timedelta(days=30)), result="fit")
        planner.new("fitness", driver=d2, checked=str(today - timedelta(days=30)), result="fit")
        lines = [crew(first, d) for d in (d1, d2)]
        equal([x[0] for x in lines], [201, 201])
        refused(crew(third, d1), 422, "check")
        # The release needs another person, employee number and code. What is not possible anyway counts no attempt.
        def release(c, number, code, values=None, t=first, key=""):
            return c.ask("POST", f"records/trip/{t['id']}/actions/release", {"version": 1, "employee_no": number, "code": code, "values": {"bay": "B7"} if values is None else values},
                         **({"headers": {"Idempotency-Key": key}} if key else {}))
        refused(release(planner, "E-1", "570261"), 403, "same_person")
        refused(release(station, "E-3", "482913"), 403, "not_permitted")
        refused(release(second, "E-6", "482913"), 422, "no_code")
        refused(release(officer, "E-2", ""), 422, "wrong_code")
        refused(release(officer, "E-1", "570261"), 422, "wrong_code")
        # The newest fitness decides, also after the crew was chosen.
        bad = planner.new("fitness", driver=d1, checked=str(today), result="unfit")
        refused(release(officer, "E-2", "482913"), 422, "check")
        equal(planner.ask("DELETE", f"records/fitness/{bad['id']}?version=1")[0], 200)
        refused(release(officer, "E-2", "482913", {}), 422, bay="required")
        refused(release(officer, "E-2", "482913", {"bay": "B7", "note": "x"}), 422, note="not_permitted")
        with ThreadPoolExecutor(8) as pool:
            tries = list(pool.map(lambda i: release(officer, "E-2", f"00000{i}")[1]["error"]["code"], range(8)))
        assert tries.count("wrong_code") <= 2 and "code_locked" in tries, tries
        equal([a["action"] for a in w.admin.ask("GET", "audit")[1]["items"]].count("code_refused"), 2 + 3, "wrong codes that were looked at: two before, and three until the lock")
        got = release(officer, "E-2", "482913")
        refused(got, 422, "code_locked")
        assert any("olaf" in n["message"] for n in w.admin.ask("GET", "notes")[1]), "administrators hear of the lock"
        person = next(u for u in w.admin.ask("GET", "users")[1] if u["username"] == "olaf")
        change = {"name": "olaf", "roles": [{"role": "officer"}], "org": w.units["A"], "employee_no": "E-2"}
        equal((person["employee_no"], person["code"]), ("E-2", True))
        equal(w.admin.ask("PUT", f"users/{person['id']}", change | {"clear_code": True})[0], 200)
        refused(release(officer, "E-2", "482913"), 422, "no_code")
        equal(officer.ask("POST", "code", {"old": conformance.PASSWORD, "code": "482913"})[0], 200)
        status, done = release(officer, "e-2", "482913", key="once")
        equal((status, done["state"], done["values"]["bay"], done["values"]["released_by"]), (200, "released", "B7", "olaf"), str(done))
        equal(release(officer, "e-2", "482913", key="once")[0], 200, "the same request again")
        trail = w.admin.ask("GET", "audit")[1]["items"]
        assert {"code_accepted", "code_refused", "code_locked", "code_set"} <= {a["action"] for a in trail}
        everything = json.dumps([w.admin.ask("GET", "users")[1], trail, officer.ask("GET", f"records/trip/{first['id']}")[1]]) + (tmp_path / "server.log").read_text()
        assert "482913" not in everything and "570261" not in everything, "a code is readable"
        # Steps that belong to other records cannot be chosen. Drivers see and sign only for themselves, inside the time.
        equal(officer.get("trip", first["id"])["can"]["actions"], ["send_back"])
        refused(ali.act("trip", first["id"], "crew_ready"), 409, "automatic")
        refused(station.ask("POST", "records/event", {"values": {"trip": first["id"], "kind": "departure", "at": at(0)}}), 409, "wrong_state")
        equal(ali.ids("trip"), [first["id"]])
        equal(ali.ids("crew"), [lines[0][1]["id"]])
        equal(w.admin.ask("PUT", "settings/sign_in_minutes", {"value": 5})[0], 200)
        refused(ali.act("crew", lines[0][1]["id"], "sign"), 409, "too_early")
        equal(w.admin.ask("PUT", "settings/sign_in_minutes", {"value": 60})[0], 200)
        refused(omar.act("crew", lines[0][1]["id"], "sign"), 404)
        equal(ali.act("crew", lines[0][1]["id"], "sign")[0], 200)
        equal(officer.get("trip", first["id"])["state"], "released")
        equal(omar.act("crew", lines[1][1]["id"], "sign")[0], 200)
        equal(officer.get("trip", first["id"])["state"], "ready")
        station.new("event", trip=first["id"], kind="departure", at=at(0))
        gone = officer.get("trip", first["id"])
        equal((gone["state"], gone["values"]["left_at"]), ("under_way", at(0)))
        station.new("event", trip=first["id"], kind="departure", at=at(1))
        # A setting that needs a second person counts only after it.
        refused(w.admin.ask("PUT", "settings/rest_minutes", {"value": 9999, "source": "Policy 1"}), 422, "setting")
        refused(w.admin.ask("PUT", "settings/rest_minutes", {"value": 600}), 422, "setting_source")
        refused(planner.ask("GET", "settings"), 403)
        near = trip(hpt, 4, 6)
        equal(w.admin.ask("PUT", "settings/rest_minutes", {"value": 600, "source": "Policy 1 of 2027"})[0], 200)
        refused(w.admin.ask("POST", "settings/rest_minutes/decide", {"yes": True}), 403, "same_person")
        equal(crew(near, d1)[0], 201, "the value waits and does not count yet")
        equal(second.ask("POST", "settings/rest_minutes/decide", {"yes": True})[0], 200)
        refused(crew(near, d2), 409, "booked")
        assert old["id"]
        # Files hold the rows, columns and limits of the screen.
        ask = {"format": "xlsx", "filter": json.dumps([{"field": "passengers", "op": ">", "value": 10}]), "columns": "depot,passengers,departs,note", "report": "long_trips", "sort": "departs", "dir": "asc"}

        def load(c, path, **params):
            return httpx.get(f"{app.base}/api/{path}", params=params, headers={"Authorization": f"Bearer {c.token}"}, trust_env=False, timeout=60)
        got = load(planner, "records/trip/export", **ask)
        assert got.status_code == 200, got.text
        (tmp_path / "x.xlsx").write_bytes(got.content)
        with ZipFile(tmp_path / "x.xlsx") as z:
            assert z.testzip() is None
        sheet = load_workbook(tmp_path / "x.xlsx").active
        rows = [[c.value for c in r] for r in sheet.iter_rows()]
        head = next(i for i, r in enumerate(rows) if r[0] == "Number")
        equal(rows[head], ["Number", "Depot", "Passengers", "Departs", "Note", "State"])
        equal([(r[0], r[2], r[4]) for r in rows[head + 1:]], [(first["number"], 40, "=1+1"), (third["number"], 30, "ملاحظة عن HPT 12")])
        assert sheet.cell(head + 2, 5).data_type == "s" and rows[head + 1][3] == now.replace(second=0) + timedelta(hours=4.5) or abs((rows[head + 1][3] - now - timedelta(hours=4.5)).total_seconds()) < 1
        equal(load(ali, "records/trip/export", **(ask | {"columns": "depot"})).status_code, 200)
        refused((lambda r: (r.status_code, r.json()))(load(planner, "records/trip/export", **(ask | {"format": "exe"}))), 400, "format")
        for path, params in (("records/trip/export", ask | {"format": "pdf", "language": "ar"}), ("records/trip/export", {"format": "pdf"}), ("reports/seats/export", {"format": "pdf"})):
            got = load(planner, path, **params)
            assert got.status_code == 200 and got.content.startswith(b"%PDF-"), got.text[:300]
            if keep := os.environ.get("AAI_KEEP_FILES"):
                (Path(keep) / f"{len(params)}-{path.split('/')[1]}.pdf").write_bytes(got.content)
        assert load(planner, "reports/seats/export", format="xlsx").content.startswith(b"PK")
        assert any(a["action"] == "export" for a in w.admin.ask("GET", "audit")[1]["items"])
