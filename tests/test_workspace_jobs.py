"""Compile, test, start and debug from the workspace, with real programs."""

import shutil
import time

import pytest

from aai.harness.policy import Policy
from aai.workspace.jobs import JobError, Jobs

ALLOWED = ["python", "java", "mvn", "node", "npm", "php", "dotnet"]


class Audit:
    def record(self, **kw):
        pass


@pytest.fixture
def jobs(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    j = Jobs(policy_of=lambda pid: Policy(ws, set(), set(ALLOWED)), workspace_of=lambda pid: ws, audit=Audit(),
             verify_of=lambda pid: [])
    j.ws = ws
    yield j
    j.stop_all()


def put(ws, rel, text):
    p = ws / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def until(job, ok, seconds=40):
    end = time.time() + seconds
    while time.time() < end:
        v = job.view()
        if ok(v):
            return v
        time.sleep(0.05)
    raise AssertionError(f"timeout: {job.view()}")


def ended(v):
    return v["status"] != "running"


def paused(at=None):
    def ok(v):
        assert v["status"] == "running", v
        return v["phase"] == "paused" and (at is None or v["stopped"]["stack"][v["stopped"]["frame"]]["line"] == at)
    return ok


def test_compile_and_test_in_a_copy_with_the_first_error(jobs):
    ws = jobs.ws
    put(ws, "calc.py", "def add(a, b):\n    return a - b\n")
    put(ws, "tests/test_calc.py", "import sys\nsys.path.insert(0, '.')\nfrom calc import add\n\ndef test_add():\n    assert add(1, 2) == 3\n")
    assert until(jobs.get(jobs.start(1, "compile", actor="u")["id"]), ended)["status"] == "succeeded"
    v = until(jobs.get(jobs.start(1, "test", actor="u")["id"]), ended)
    assert v["status"] == "failed" and "tests/test_calc.py line 6" in v["error"], v
    assert "1 failed" in v["output"] and "exit" not in v["error"]
    put(ws, "calc.py", "def add(a, b)\n    return a + b\n")
    v = until(jobs.get(jobs.start(1, "compile", actor="u")["id"]), ended)
    assert v["status"] == "failed" and v["error"].startswith("calc.py line 1"), v
    assert sorted(p.name for p in ws.iterdir()) == ["calc.py", "tests"]  # nothing left in the project
    assert not (jobs.get(v["id"]).tmp).exists()
    assert jobs.options(1)["tests"] == ["tests/test_calc.py"] and jobs.options(1)["debug_test"]


def test_start_shows_the_address_and_stops_on_request(jobs):
    put(jobs.ws, "app.py", "import http.server, os\nprint('up', flush=True)\n"
        "http.server.HTTPServer(('127.0.0.1', int(os.environ['PORT'])), http.server.SimpleHTTPRequestHandler).serve_forever()\n")
    v = until(jobs.get(jobs.start(1, "start", actor="u")["id"]), ended)
    assert v["status"] == "failed" and "docs/aai/run.json" in v["error"]
    put(jobs.ws, "docs/aai/run.json", '{"start": ["python", "app.py"]}')
    job = jobs.get(jobs.start(1, "start", actor="u")["id"])
    v = until(job, lambda v: "up" in v["output"])
    import httpx
    deadline = time.time() + 10
    while True:
        try:
            assert httpx.get(v["url"] + "/app.py", trust_env=False).status_code == 200
            break
        except httpx.HTTPError:
            assert time.time() < deadline
            time.sleep(0.1)
    with pytest.raises(JobError, match="already"):
        jobs.start(1, "start", actor="u")
    jobs.stop(job.id, actor="u")
    assert until(job, ended)["status"] == "stopped"
    with pytest.raises(httpx.HTTPError):
        httpx.get(v["url"], timeout=2, trust_env=False)


def test_commands_stay_inside_the_allow_list(jobs):
    put(jobs.ws, "docs/aai/run.json", '{"start": ["curl", "http://example.org"]}')
    v = until(jobs.get(jobs.start(1, "start", actor="u")["id"]), ended)
    assert v["status"] == "failed" and "not in the allowed list" in v["error"]
    with pytest.raises(Exception, match="outside"):
        jobs.start(1, "test", actor="u", file="../x.py")


PY = """import threading

def total(items):
    n = 0
    for i in items:
        n += i
    return n

def work():
    x = total([1, 2])
    print('worked', x, flush=True)

t = threading.Thread(target=work)
t.start()
t.join()
print('sum', total([5]), flush=True)
raise RuntimeError('at the end')
"""


def test_python_debugger(jobs):
    put(jobs.ws, "app.py", PY)
    put(jobs.ws, "docs/aai/run.json", '{"start": ["python", "app.py"]}')
    job = jobs.get(jobs.start(1, "debug_app", actor="u", breakpoints=[{"file": "app.py", "line": 6}])["id"])
    v = until(job, paused(6))  # in another thread than the main one
    s = v["stopped"]
    assert s["stack"][0]["file"] == "app.py" and s["stack"][0]["function"] == "total" and s["stack"][1]["function"] == "work"
    assert {x["name"]: x["value"] for x in s["variables"]} == {"items": "[1, 2]", "n": "0", "i": "1"}
    job.act("eval", text="sum(items) * 10")
    assert until(job, lambda v: v["values"])["values"][-1]["value"] == "30"
    job.act("frame", at=1)
    until(job, lambda v: v["phase"] == "paused" and v["stopped"]["frame"] == 1)
    job.act("next")
    until(job, paused(5))
    job.act("clear", file="app.py", line=6)
    job.act("break", file="app.py", line=7)
    job.act("continue")
    v = until(job, paused(7))
    assert {x["name"]: x["value"] for x in v["stopped"]["variables"]}["n"] == "3"
    job.act("out")
    v = until(job, lambda v: v["phase"] == "paused" and v["stopped"]["stack"][0]["function"] != "total" or ended(v))
    assert v["stopped"]["stack"][0]["function"] == "work"
    assert v["stopped"]["stack"][0]["line"] == 11
    job.act("continue")
    until(job, paused(7))
    job.act("step")
    v = until(job, paused(17))
    job.act("continue")
    v = until(job, lambda v: v["phase"] == "paused" and v["stopped"]["why"] != "line")  # stops where it breaks
    assert v["stopped"]["why"] == "RuntimeError: at the end" and "worked 3" in v["output"] and "sum 5" in v["output"]
    assert "\x1e" not in v["output"]
    job.act("continue")
    assert until(job, ended)["status"] == "failed"
    with pytest.raises(JobError, match="ended"):
        job.act("step")


def test_python_debugger_in_a_test(jobs):
    put(jobs.ws, "calc.py", "def add(a, b):\n    c = a + b\n    return c\n")
    put(jobs.ws, "test_calc.py", "from calc import add\n\ndef test_add():\n    assert add(1, 2) == 3\n")
    job = jobs.get(jobs.start(1, "debug_test", actor="u", file="test_calc.py", breakpoints=[{"file": "calc.py", "line": 3}])["id"])
    v = until(job, paused(3))
    assert {"name": "c", "value": "3", "type": "int"} in v["stopped"]["variables"]
    job.act("continue")
    v = until(job, ended)
    assert v["status"] == "succeeded" and "1 passed" in v["output"], v


JAVA = """package demo;

public class App {
    private int seen = 7;

    int add(int a, String name) {
        int c = a + seen;
        System.out.println(name + " " + c);
        return c;
    }

    public static void main(String[] args) throws Exception {
        App app = new App();
        for (int i = 0; i < 2; i++) {
            app.add(i, "run");
        }
        System.out.println("bye");
    }
}
"""


@pytest.mark.skipif(not (shutil.which("jdb") and shutil.which("javac")), reason="needs a JDK")
def test_java_debugger(jobs):
    import subprocess
    put(jobs.ws, "src/main/java/demo/App.java", JAVA)
    subprocess.run(["javac", "-g", "-d", str(jobs.ws / "classes"), str(jobs.ws / "src/main/java/demo/App.java")], check=True)
    put(jobs.ws, "docs/aai/run.json", '{"start": ["java", "-cp", "classes", "demo.App"]}')
    job = jobs.get(jobs.start(1, "debug_app", actor="u", breakpoints=[
        {"file": "src/main/java/demo/App.java", "line": 8}, {"file": "src/main/java/demo/App.java", "line": 5}])["id"])
    v = until(job, paused(8))
    s = v["stopped"]
    assert s["stack"][0] == {"file": "src/main/java/demo/App.java", "line": 8, "function": "add", "ours": True}
    assert s["stack"][1]["function"] == "main"
    values = {x["name"]: x["value"] for x in s["variables"]}
    assert values["a"] == "0" and values["name"] == '"run"' and values["c"] == "7" and values["this.seen"] == "7"
    job.act("eval", text="a + 5")
    assert until(job, lambda v: v["values"])["values"][-1]["value"] == "5"
    job.act("next")
    until(job, paused(9))
    job.act("frame", at=1)
    v = until(job, lambda v: v["phase"] == "paused" and v["stopped"]["frame"] == 1)
    assert "i" in {x["name"] for x in v["stopped"]["variables"]} and v["stopped"]["stack"][0]["line"] == 9
    job.act("continue")
    until(job, lambda v: v["phase"] == "paused" and '1' in {x["value"] for x in v["stopped"]["variables"] if x["name"] == "a"})
    job.act("clear", file="src/main/java/demo/App.java", line=8)
    job.act("continue")
    v = until(job, ended)
    assert v["status"] == "succeeded" and "bye" in v["output"], v


def test_java_stop_is_kept_when_it_arrives_with_the_answers_about_breakpoints(tmp_path):
    """jdb writes "Breakpoint hit: " and the place one after the other; the first part must not be thrown away."""
    import queue
    import threading
    from types import SimpleNamespace

    from aai.workspace.jobs import _Jdb
    said, shown = [], []
    d = _Jdb.__new__(_Jdb)
    d.job, d.commands, d.new, d.ended = SimpleNamespace(say=said.append), queue.Queue(), threading.Condition(), threading.Event()
    d._show = lambda frame, why: shown.append(why)
    d.text = ("> Set deferred breakpoint demo.App:8\nUnable to set deferred breakpoint demo.App:5 : No code at line 5 in demo.App\n"
              "\nStopping due to deferred breakpoint errors.\n\nBreakpoint hit: ")
    d._running()
    assert said == ["[Unable to set deferred breakpoint demo.App:5 : No code at line 5 in demo.App]\n"] and not shown
    d.text += '"thread=main", demo.App.add(), line=8 bci=7\n\nmain[1] '
    d._running()
    assert shown == ["line"] and len(said) == 1
