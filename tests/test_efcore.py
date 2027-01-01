"""The classes and migrations for Entity Framework Core: what is written, and that they really make and read the database of the application."""

from __future__ import annotations

import os
import re
import shutil
import subprocess

import pytest

from aai import generators as g
from aai.generators import conformance, definition, serve, stacks
from tests.test_generators import REAL, _database
from tests.test_work_pages import routes

CHOICE = {"framework": "aspnet", "frontend": "react", "database": "sqlserver", "deployment": "windows", "orm": "efcore"}


def test_every_table_and_field_has_a_class_and_a_property():
    bp = {**routes(), "stack": CHOICE}
    files = g.generate(bp, "aspnet")["files"]
    entities, context = files["backend/Data/Entities.cs"].decode(), files["backend/Data/AppDbContext.cs"].decode()
    for table, e in definition.database(bp)["entities"].items():
        assert f'ToTable("{table}")' in context
        part = context.split(f'ToTable("{table}")')[1].split("ToTable(")[0]
        assert set(re.findall(r'HasColumnName\("(\w+)"\)', part)) == {"id", *e["fields"]}
    assert "public Vehicle? Vehicle { get; set; }" in entities and "public long VehicleId { get; set; }" in entities
    assert "backend/Data/Migrations/Step0001.cs" in files


def test_they_are_only_there_when_asked_and_only_for_sql_server():
    assert not [n for n in g.generate(routes(), "aspnet")["files"] if n.startswith("backend/Data/")]
    with pytest.raises(g.GeneratorError, match="Entity Framework Core"):
        g.generate({**routes(), "stack": {**CHOICE, "database": "postgresql"}}, "aspnet")
    assert stacks.problems(CHOICE) == [] and stacks.problems({**CHOICE, "database": "postgresql"}) and stacks.problems({**CHOICE, "orm": "other"})


@pytest.mark.skipif(not REAL or os.environ.get("AAI_REAL_DB") != "sqlsrv" or not shutil.which("dotnet"), reason="needs SQL Server and .NET; set AAI_REAL_APPS=1 and AAI_REAL_DB=sqlsrv")
def test_the_migrations_make_the_database_and_the_application_goes_on_with_it(tmp_path):
    g.into(tmp_path, {**routes(), "stack": CHOICE}, "aspnet")

    def run(*argv: str, env=None) -> str:
        done = subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True, timeout=600, env={**os.environ, **(env or {})})
        assert done.returncode == 0, (done.stdout + done.stderr)[-3000:]
        return done.stdout
    run("dotnet", "build", "backend/Data", "-c", "Release", "-o", "data-out", "--nologo", "-v", "q")
    run(*stacks.STACKS["aspnet"].build[0])
    at = _database("efcore", tmp_path)
    tool = ("dotnet", "data-out/Application.Data.dll")
    run(*tool, "migrate", env=at)
    assert "trip: 0" in run(*tool, "check", env=at).splitlines()
    with serve.running(tmp_path, "aspnet", at, tmp_path / "server.log") as app:
        someone = conformance.World(app.base).person("planner1", "A-SALES", "planner")
        for n in ("One", "Two"):
            someone.new("station", name=n, latitude="25.1", longitude="55.2")
    run(*tool, "migrate", env=at)  # again: nothing happens
    said = run(*tool, "check", env=at)
    assert "station: 2" in said.splitlines() and "UNREADABLE" not in said
    run(*tool, "script", "all.sql", env=at)
    assert "CREATE TABLE trip_leg" in (tmp_path / "all.sql").read_text()
