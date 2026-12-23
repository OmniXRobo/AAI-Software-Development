"""Before/after benchmark of AAI itself (not of a language model).

    python tools/benchmark_platform.py --repo <checkout> --out result.json [--rounds 15]

Runs the same measurements against any AAI checkout, so two versions can be compared on one PC:

* API: median and p95 time and bytes on the wire of the endpoints the dashboard polls, on a large database;
* load: requests per second and p95 with several users while an agent writes events;
* database: agent events written per second; the time a worker needs to claim the next task;
* knowledge: first index, index with nothing changed, index with one changed file;
* agent: one scripted development task (the same "model" replies in every version), counting model calls, prompt
  size, commands really executed and elapsed time.

The model is a script, so the numbers show the platform's own overhead. They say nothing about how good or how fast
a real local model is; `aai` benchmarks models on the Local LLM Manager page.
"""

from __future__ import annotations

import argparse
import gc
import http.client
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

PROJECTS, TASKS, EVENTS, AUDIT, USAGE, APPROVALS, NOTES = 60, 3000, 60_000, 20_000, 30_000, 1500, 2000
PASSWORD = "Bench-Passw0rd!x"  # a throwaway account in a temporary folder


def ms(values: list[float]) -> dict[str, float]:
    values = sorted(values)
    return {"median_ms": round(statistics.median(values) * 1000, 1),
            "p95_ms": round(values[min(len(values) - 1, int(len(values) * 0.95))] * 1000, 1)}


def settings_for(home: Path):
    from aai.config import DEFAULTS, Settings, deep_merge
    s = Settings(home, deep_merge(DEFAULTS, {}))
    s.save()
    return s


def seed(f) -> None:
    from aai.storage.db import dumps, now_iso
    db, now = f.db, now_iso()
    text = "Build the module from the approved stories and keep the tests green. " * 60
    log = "Tests run: 48, Failures: 0, Errors: 0, Skipped: 0\n" * 60
    status = ["succeeded"] * 6 + ["failed", "cancelled", "blocked", "queued"]
    agents = ["autonomous_coding", "code_review", "ui_ux_design", "business_requirements", "regression_testing"]
    with db.transaction():
        for i in range(PROJECTS):
            db.execute("INSERT INTO projects (name, description, scenario, technology, automation_mode, created_by,"
                       " created_at) VALUES (?,?,?,?,?,?,?)", (f"Project {i}", "Bench", "new_application",
                                                               '{"language":"java"}', "semi_automatic", "bench", now))
        for i in range(TASKS):
            st = status[i % 10]
            result = dumps({"summary": "done", "steps": 12, "verified": True, "verification": [
                {"argv": ["mvn", "-q", "verify"], "ok": True, "exit_code": 0, "output": log}]})
            # Queued tasks wait for a dependency that has not succeeded, as in a long backlog.
            deps = dumps([i - 1]) if st == "queued" and i > 9 else "[]"
            db.execute("INSERT INTO tasks (project_id, title, instructions, agent_id, stage, status, depends_on, result,"
                       " created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (1 + i % PROJECTS, f"Task {i}", text, agents[i % 5], "development",
                        "paused" if st == "blocked" else st, deps, result, "bench", now))
        db.executemany("INSERT INTO task_events (task_id, ts, kind, data) VALUES (?,?,?,?)",
                       [(1 + i % TASKS, now, "observation", '{"tool":"read_file","ok":true,"output":"' + "x" * 300 + '"}')
                        for i in range(EVENTS)])
        db.executemany("INSERT INTO llm_usage (ts, model_id, endpoint_id, purpose, prompt_tokens, completion_tokens,"
                       " latency_ms, ok) VALUES (?,?,?,?,?,?,?,1)",
                       [(now, "coder", "local-ollama", agents[i % 5], 4000, 300, 9000) for i in range(USAGE)])
        db.executemany("INSERT INTO approvals (project_id, stage, title, artifact_ref, artifact_hash, status,"
                       " requested_by, requested_at) VALUES (?,?,?,?,?,?,?,?)",
                       [(1 + i % PROJECTS, "requirements", f"Approval {i}", "docs/aai/x.md", "0" * 64,
                         "approved" if i % 5 else "pending", "bench", now) for i in range(APPROVALS)])
        db.executemany("INSERT INTO notifications (recipient_type, recipient, kind, title, created_at)"
                       " VALUES ('user','admin','info',?,?)", [(f"Note {i}", now) for i in range(NOTES)])
    for i in range(AUDIT // 100):  # the real writer, so the hash chain is valid
        with db.transaction() as tx:
            _audit_rows(f, tx, 100)


def _audit_rows(f, tx, n: int) -> None:
    from aai.security import audit as a
    from aai.storage.db import now_iso
    last = tx.one("SELECT hash FROM audit ORDER BY id DESC LIMIT 1")
    prev = last["hash"] if last else a.GENESIS
    for _ in range(n):
        row = {"ts": now_iso(), "actor": "bench", "actor_type": "user", "project_id": 1, "action": "task.create",
               "target": "task:1", "result": "ok", "details": "{}"}
        h = a._digest(prev, row)
        tx.execute("INSERT INTO audit (ts, actor, actor_type, project_id, action, target, result, details, prev_hash,"
                   " hash) VALUES (?,?,?,?,?,?,?,?,?,?)", (*row.values(), prev, h))
        prev = h


class Server:
    def __init__(self, f) -> None:
        import uvicorn
        from aai.web.server import create_app
        self.srv = uvicorn.Server(uvicorn.Config(create_app(f, start_workers=False), host="127.0.0.1", port=0,
                                                 log_level="error"))
        self.th = threading.Thread(target=self.srv.run, daemon=True)
        self.th.start()
        while not self.srv.started:
            time.sleep(0.02)
        self.port = self.srv.servers[0].sockets[0].getsockname()[1]
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("POST", "/api/auth/login", json.dumps({"username": "admin", "password": PASSWORD}),
                  {"Content-Type": "application/json"})
        r = c.getresponse()
        assert r.status == 200, r.read()
        r.read()
        self.cookie = r.getheader("set-cookie").split(";")[0]

    def get(self, conn, path: str) -> tuple[float, int, int]:
        t0 = time.perf_counter()
        conn.request("GET", path, headers={"Cookie": self.cookie, "Accept-Encoding": "gzip"})
        r = conn.getresponse()
        body = r.read()
        return time.perf_counter() - t0, len(body), r.status

    def stop(self) -> None:
        self.srv.should_exit = True
        self.th.join(10)


POLLED = ["/api/dashboard", "/api/tasks", "/api/projects", "/api/approvals", "/api/pipelines", "/api/audit",
          "/api/scorecard", "/api/notifications", "/api/agents", "/api/llm/monitor", "/static/app.js",
          "/static/voice.js", "/static/app.css"]


def bench_api(srv: Server, rounds: int) -> dict:
    out = {}
    conn = http.client.HTTPConnection("127.0.0.1", srv.port)
    for path in POLLED:
        srv.get(conn, path)  # warm
        runs = [srv.get(conn, path) for _ in range(rounds)]
        out[path] = {**ms([r[0] for r in runs]), "wire_bytes": runs[-1][1], "status": runs[-1][2]}
    return out


USER = """
import http.client, json, sys, time
port, cookie, seconds = int(sys.argv[1]), sys.argv[2], float(sys.argv[3])
conn, times, stop = http.client.HTTPConnection("127.0.0.1", port), [], time.perf_counter() + seconds
while time.perf_counter() < stop:
    for path in ("/api/dashboard", "/api/tasks?view=list", "/api/notifications"):
        t0 = time.perf_counter()
        conn.request("GET", path, headers={"Cookie": cookie, "Accept-Encoding": "gzip"})
        conn.getresponse().read()
        times.append(time.perf_counter() - t0)
print(json.dumps(times))
"""


def bench_load(f, srv: Server, users: int = 8, seconds: float = 6.0) -> dict:
    """Every user is a program of its own, so the users do not take computing time from inside AAI.
    They ask for what the pages ask for; versions before 1.1.0 ignore "view" and answer with the full list."""
    writes = []
    procs = [subprocess.Popen([sys.executable, "-c", USER, str(srv.port), srv.cookie, str(seconds)], text=True,
                              stdout=subprocess.PIPE) for _ in range(users)]
    stop = time.perf_counter() + seconds
    while time.perf_counter() < stop:
        t0 = time.perf_counter()
        f.orchestrator.add_event(1, "observation", {"tool": "read_file", "output": "x" * 500})
        writes.append(time.perf_counter() - t0)
        time.sleep(0.002)
    times = [t for p in procs for t in json.loads(p.communicate(timeout=120)[0])]
    return {"users": users, "requests_per_second": round(len(times) / seconds, 1), **ms(times),
            "agent_events_written": len(writes), "agent_write": ms(writes)}


def bench_db(f, rounds: int) -> dict:
    n = 1500
    t0 = time.perf_counter()
    for _ in range(n):
        f.orchestrator.add_event(2, "observation", {"tool": "read_file", "output": "x" * 500})
    ev = n / (time.perf_counter() - t0)
    t = []
    f.orchestrator.claim("bench")  # settles tasks whose dependency failed
    for _ in range(rounds):
        t0 = time.perf_counter()
        f.orchestrator.claim("bench")
        t.append(time.perf_counter() - t0)
    return {"events_per_second": round(ev), "claim": ms(t)}


def bench_index(f, root: Path) -> dict:
    for i in range(2500):
        p = root / f"src/main/java/com/acme/m{i % 50}/Service{i}.java"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"package com.acme.m{i % 50};\nimport com.acme.m{(i + 1) % 50}.Service{i + 1};\n"
                     f"public class Service{i} {{\n" + "".join(
                         f"  public String findDriverTrip{j}(String id) {{ return id + {j}; }}\n" for j in range(40))
                     + "}\n", encoding="utf-8")
    out = {}
    out["first_seconds"] = f.knowledge.index(1, root)["seconds"]
    time.sleep(2.2)  # a file changed long enough ago to trust its time stamp
    f.knowledge.index(1, root)
    out["nothing_changed_seconds"] = min(f.knowledge.index(1, root)["seconds"] for _ in range(3))
    (root / "src/main/java/com/acme/m0/Service0.java").write_text("package com.acme.m0;\npublic class Changed {}\n")
    out["one_changed_seconds"] = f.knowledge.index(1, root)["seconds"]
    t = []
    for _ in range(15):
        t0 = time.perf_counter()
        f.knowledge.search(1, "find driver trip")
        t.append(time.perf_counter() - t0)
    out["search"] = ms(t)
    return out


def bench_agent(root: Path) -> dict:
    """One development task. Reads, a repeated read, an edit, the tests run by the agent, then finish (verification)."""
    from aai.harness.loop import AgentRunner, AgentSpec, NullHooks
    from aai.harness.policy import Policy
    from aai.harness.tools import ToolContext, builtin_registry
    from aai.llm.types import ChatResponse
    root.mkdir(parents=True)
    (root / "app.py").write_text("def total(a, b):\n    return a - b\n" + "".join(
        f"\n\ndef helper_{i}(x):\n    return x + {i}\n" for i in range(120)))
    (root / "test_app.py").write_text("import time\nfrom app import total\n\n\ndef test_total():\n    time.sleep(2)\n"
                                      "    open('runs.log', 'a').write('x')\n    assert total(1, 2) == 3\n")
    test = [sys.executable and "python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    steps = [("read_file", {"path": "app.py"}), ("read_file", {"path": "test_app.py"}), ("list_files", {}),
             ("read_file", {"path": "app.py"}), ("run_command", {"argv": test}),
             ("read_file", {"path": "app.py"}),
             ("edit_file", {"path": "app.py", "old_text": "return a - b", "new_text": "return a + b"}),
             ("read_file", {"path": "test_app.py"}), ("run_command", {"argv": test}), ("run_command", {"argv": test}),
             ("finish", {"summary": "fixed"})]
    seen = {"calls": 0, "chars": 0}

    class Scripted:
        def model_for(self, _p):
            return {"id": "m", "context_window": 32768}

        def chat(self, _purpose, req, **_kw):
            seen["calls"] += 1
            seen["chars"] += sum(len(m.content) for m in req.messages)
            tool, args = steps[min(seen["calls"] - 1, len(steps) - 1)]
            return ChatResponse(json.dumps({"thought": "t", "tool": tool, "args": args}), prompt_tokens=1,
                                completion_tokens=1, model_id="m")
    reg = builtin_registry()
    tools = {"read_file", "list_files", "edit_file", "run_command", "finish"}
    ctx = ToolContext(Policy(root, tools, {"python"}), task_id=1, project_id=None, services={"cleanups": []})
    t0 = time.perf_counter()
    r = AgentRunner(Scripted(), reg).run(
        AgentSpec("backend_development", "Dev", "Fix it", tools), {"id": 1, "title": "Fix total()", "instructions": "",
                                                                    "verify_commands": [test]}, ctx, NullHooks())
    log = root / "runs.log"
    return {"status": r.status, "model_calls": seen["calls"], "prompt_chars": seen["chars"],
            "test_suite_runs": len(log.read_text()) if log.exists() else 0,
            "seconds": round(time.perf_counter() - t0, 2)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--out", default="")
    ap.add_argument("--rounds", type=int, default=15)
    a = ap.parse_args()
    sys.path.insert(0, a.repo)
    os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")
    from aai.app import Factory
    from aai.harness.prereq_gate import VERSION
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        f = Factory(settings_for(home), password_iterations=1000)
        f.users.create("admin", PASSWORD, roles=["administrator"])
        seed(f)
        srv = Server(f)
        out = {"version": VERSION, "python": platform.python_version(), "cpus": os.cpu_count(),
               "platform": platform.platform(),
               "data": {"projects": PROJECTS, "tasks": TASKS, "events": EVENTS, "audit": AUDIT, "llm_usage": USAGE},
               "api": bench_api(srv, a.rounds), "load": bench_load(f, srv), "database": bench_db(f, a.rounds)}
        srv.stop()
        out["index"] = bench_index(f, Path(tmp) / "code")
        out["agent"] = bench_agent(Path(tmp) / "agent")
        f.db.close()
        gc.collect()
    text = json.dumps(out, indent=2)
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
