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
