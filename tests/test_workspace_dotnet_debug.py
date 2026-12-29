"""Stop a .NET application at a line. The build is real; the debugger is a stand-in that speaks the same protocol, so these
tests show that AAI follows the protocol, not that netcoredbg works. With a real netcoredbg on this computer the last test uses it."""

import shutil
import sys

import pytest

from aai.workspace import debuggers
from aai.workspace.jobs import compile_commands, project_of, test_commands as commands_for_tests
from test_workspace_jobs import ended, jobs, paused, put, until  # noqa: F401

STAND_IN = r'''#!%s
import json, sys
seq, marks, told = 0, {}, open(%r, "a")
def read():
    size = 0
    while (line := sys.stdin.buffer.readline()) not in (b"\r\n", b""):
        size = int(line.split(b":")[1])
    return json.loads(sys.stdin.buffer.read(size)) if size else None
def send(**m):
    global seq
    seq += 1
    data = json.dumps({"seq": seq, **m}).encode()
    sys.stdout.buffer.write(b"Content-Length: %%d\r\n\r\n" %% len(data) + data)
    sys.stdout.buffer.flush()
def event(name, **body): send(type="event", event=name, body=body)
line, path = 0, ""
while (m := read()):
    c, a, body = m["command"], m["arguments"], {}
    told.write(json.dumps([c, a]) + "\n"); told.flush()
    if c == "setBreakpoints":
        marks[a["source"]["path"]] = [b["line"] for b in a["breakpoints"]]
        body = {"breakpoints": [{"verified": True, "line": b["line"]} for b in a["breakpoints"]]}
    elif c == "stackTrace":
        body = {"stackFrames": [{"id": 1, "name": "Order.Total()", "line": line, "source": {"path": path}}, {"id": 2, "name": "Program.Main()", "line": 3, "source": {"path": path}}, {"id": 3, "name": "[External Code]", "line": 0}]}
    elif c == "scopes": body = {"scopes": [{"name": "Locals", "variablesReference": a["frameId"] * 10}]}
    elif c == "variables":
        body = {"variables": {10: [{"name": "this", "value": "{Order}", "type": "Order", "variablesReference": 99}, {"name": "sum", "value": "12", "type": "int", "variablesReference": 0}],
                              20: [{"name": "order", "value": "{Order}", "type": "Order", "variablesReference": 0}], 99: [{"name": "Price", "value": "5", "type": "int", "variablesReference": 0}]}[a["variablesReference"]]}
    elif c == "evaluate": body = {"result": "24", "variablesReference": 0}
    send(type="response", request_seq=m["seq"], command=c, success=True, body=body)
    if c == "launch": event("initialized")
    elif c == "configurationDone":
        path, lines = next((p, n) for p, n in marks.items() if n)
        line = lines[0]
        event("stopped", reason="breakpoint", threadId=7)
    elif c == "next":
        line += 1
        event("stopped", reason="step", threadId=7)
    elif c == "continue":
        event("output", category="stdout", output="total 12\n")
        event("exited", exitCode=0)
        event("terminated")
    elif c == "disconnect": break
'''
PROJECT = '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>\n'
PROGRAM = "class Order\n{\n    public int Price = 5;\n    public int Total(int add)\n    {\n        int sum = Price;\n        sum += add;\n        return sum;\n    }\n}\nclass Program\n{\n    static void Main()\n    {\n        System.Console.WriteLine(\"total \" + new Order().Total(7));\n    }\n}\n"
RUN = '{"start": ["dotnet", "run", "--project", "backend/App"]}'
needs_sdk = pytest.mark.skipif(shutil.which("dotnet") is None, reason="needs the .NET SDK")


def app(ws):
    put(ws, "backend/App/App.csproj", PROJECT)
    put(ws, "backend/App/Program.cs", PROGRAM)
    put(ws, "docs/aai/run.json", RUN)


@pytest.fixture
def stand_in(tmp_path, monkeypatch):
    tool, told = tmp_path / "netcoredbg", tmp_path / "told.txt"
    tool.write_text(STAND_IN % (sys.executable, str(told)), encoding="utf-8")
    tool.chmod(0o755)
    monkeypatch.setattr(debuggers, "netcoredbg", lambda: tool)
    return told


@needs_sdk
@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in is a script with a first line for Linux")
def test_stop_look_step_and_go_on(jobs, stand_in):  # noqa: F811
    app(jobs.ws)
    file = "backend/App/Program.cs"
    job = jobs.get(jobs.start(1, "debug_app", actor="a", breakpoints=[{"file": file, "line": 7}])["id"])
    v = until(job, paused(7), 90)
    at, names = v["stopped"], {x["name"]: x["value"] for x in v["stopped"]["variables"]}
    assert at["stack"][0] == {"file": file, "line": 7, "function": "Order.Total()", "ours": True} and at["stack"][2]["ours"] is False
    assert names == {"this": "{Order}", "this.Price": "5", "sum": "12"}
    job.act("eval", text="sum * 2")
    assert until(job, lambda v: v["values"])["values"] == [{"expression": "sum * 2", "value": "24"}]
    job.act("frame", at=1)
    assert until(job, lambda v: v["stopped"]["frame"] == 1)["stopped"]["variables"][0]["name"] == "order"
    job.act("break", file=file, line=8)
    job.act("next")
    until(job, paused(8))
    job.act("continue")
    v = until(job, ended)
    assert v["status"] == "succeeded" and "total 12" in v["output"]
    told = stand_in.read_text(encoding="utf-8")
    assert "backend/App/bin/Debug/net8.0/App.dll" in told and '"breakpoints": [{"line": 7}, {"line": 8}]' in told


@needs_sdk
def test_without_a_debugger_the_reason_is_told_and_the_rest_works(jobs, monkeypatch):  # noqa: F811
    monkeypatch.setattr(debuggers, "netcoredbg", lambda: None)
    app(jobs.ws)
    assert "netcoredbg" in jobs.options(1)["debug_missing"]
    v = until(jobs.get(jobs.start(1, "compile", actor="a")["id"]), ended, 90)
    assert v["status"] == "succeeded", v["output"]
    v = until(jobs.get(jobs.start(1, "debug_app", actor="a")["id"]), ended, 90)
    assert v["status"] == "failed" and "netcoredbg" in v["error"]


def test_applications_in_a_folder_of_the_project(jobs):  # noqa: F811
    ws = jobs.ws
    assert project_of(ws) == ("python", "")
    app(ws)
    put(ws, "backend/Tests/Tests.csproj", '<PackageReference Include="Microsoft.NET.Test.Sdk" />')
    put(ws, "backend/Tests/OrderTest.cs", "class OrderTest {}")
    put(ws, "frontend/src/app.test.tsx", "")
    assert project_of(ws) == ("dotnet", "backend") and len(compile_commands(ws)) == 2
    assert commands_for_tests(ws, []) == [["dotnet", "test", "backend/Tests/Tests.csproj", "--nologo"]]
    assert commands_for_tests(ws, [], "backend/Tests/OrderTest.cs")[0][-1] == "FullyQualifiedName~OrderTest"
    assert jobs.options(1)["tests"] == ["backend/Tests/OrderTest.cs"], "a test of the pages does not run with dotnet test"
    shutil.rmtree(ws / "backend")
    put(ws, "backend/pom.xml", "<project/>")
    assert project_of(ws) == ("java", "backend") and compile_commands(ws) == [["mvn", "-B", "-f", "backend/pom.xml", "test-compile"]]
    shutil.rmtree(ws / "backend")
    put(ws, "backend/composer.json", "{}")
    put(ws, "backend/phpunit.xml", "<phpunit/>")
    assert project_of(ws) == ("php", "backend") and commands_for_tests(ws, [])[0][0] == "composer"
    assert commands_for_tests(ws, [])[1] == ["php", "backend/vendor/bin/phpunit", "-c", "backend/phpunit.xml"]


@pytest.fixture
def real(tmp_path, monkeypatch):
    monkeypatch.setenv("AAI_TOOLS_DIR", str(tmp_path / "tools"))
    if debuggers.netcoredbg() is None:
        pytest.skip("needs netcoredbg")


@needs_sdk
def test_with_the_real_debugger(jobs, real):  # noqa: F811
    app(jobs.ws)
    file = "backend/App/Program.cs"
    job = jobs.get(jobs.start(1, "debug_app", actor="a", breakpoints=[{"file": file, "line": 7}])["id"])
    v = until(job, paused(7), 120)
    values = {x["name"]: x["value"] for x in v["stopped"]["variables"]}
    assert values["add"] == "7" and values["sum"] == "5" and values["this.Price"] == "5"
    assert [(f["file"], f["line"]) for f in v["stopped"]["stack"] if f["ours"]] == [(file, 7), (file, 15)]
    job.act("eval", text="sum * 2 + add")
    assert until(job, lambda v: v["values"])["values"][0]["value"] == "17"
    job.act("next")
    assert {x["name"]: x["value"] for x in until(job, paused(8))["stopped"]["variables"]}["sum"] == "12"
    job.act("continue")
    v = until(job, ended)
    assert v["status"] == "succeeded" and "total 12" in v["output"]


def test_the_debuggers_that_come_with_aai(tmp_path, monkeypatch):
    monkeypatch.setenv("AAI_TOOLS_DIR", str(tmp_path))
    names = {p.name for p in debuggers.CARRIED.iterdir()}
    assert {"netcoredbg-3.2.0-1092-win64.zip", "netcoredbg-LICENSE.txt", "Xdebug-LICENSE.txt"} <= names
    for version in ("8.0", "8.1", "8.2", "8.3", "8.4", "8.5"):
        for threads in ("ts", "nts"):
            assert any(n.startswith(f"php_xdebug-3.5.3-{version}-{threads}-vs") for n in names)
    if sys.platform == "win32":
        assert debuggers.netcoredbg() == next(tmp_path.glob("debuggers/netcoredbg-*-win64/netcoredbg/netcoredbg.exe"))
        assert debuggers.xdebug_file({"version": "8.4", "threads": "nts", "bits": "64"}).name.startswith("php_xdebug-3.5.3-8.4-nts")
