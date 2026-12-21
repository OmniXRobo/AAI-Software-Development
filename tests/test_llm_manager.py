"""Local LLM Manager and the model benchmarking engine."""

from __future__ import annotations

import json
import os
import socket
import textwrap
import time
from pathlib import Path

import pytest
from conftest import fake_executable

from aai.llm import procinfo
from aai.llm.benchmark import FARE_BUGGY, Grader, tasks
from aai.llm.gguf import read_metadata, write_test_file
from aai.llm.manager import ManagerError


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


FAKE_SERVER = textwrap.dedent("""
    import json, sys
    from http.server import BaseHTTPRequestHandler, HTTPServer
    args = sys.argv[1:]
    if "--version" in args:
        print("version: 4100 (fake)"); sys.exit(0)
    port = int(args[args.index("--port") + 1])
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            body = json.dumps({"status": "ok", "data": [{"id": "tiny"}]}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body)
    HTTPServer(("127.0.0.1", port), H).serve_forever()
""")


@pytest.fixture
def fake_engine(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = fake_executable(bin_dir, "llama-server", FAKE_SERVER)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    model = tmp_path / "tiny.gguf"
    write_test_file(model, {"general.architecture": "qwen2", "general.name": "Tiny", "qwen2.context_length": 4096,
                            "general.file_type": 15, "tokenizer.ggml.tokens": ["a", "b", "c"]})
    return script, model


def test_gguf_metadata(tmp_path):
    p = tmp_path / "m.gguf"
    write_test_file(p, {"general.architecture": "llama", "general.name": "Coder", "tokenizer.ggml.tokens": ["x"] * 50,
                        "llama.context_length": 32768, "general.file_type": 15, "general.size_label": "7B"})
    meta = read_metadata(p)
    assert (meta["architecture"], meta["context_length"], meta["quantization"], meta["size_label"]) == \
        ("llama", 32768, "Q4_K_M", "7B")
    (tmp_path / "bad.gguf").write_bytes(b"NOTGGUF")
    with pytest.raises(ValueError):
        read_metadata(tmp_path / "bad.gguf")


def test_models_routes_and_import(factory, fake_engine, tmp_path):
    m = factory.llm
    _script, model = fake_engine
    engines = {e["id"]: e for e in m.engines()}
    assert engines["llama_server"]["installed"] and engines["llama_server"]["version"] == "4100"
    m.register_model({"id": "m2", "endpoint": "ep1", "model": "fake-small", "context_window": 4096}, actor="admin")
    assert "m2" in factory.gateway.models
    with pytest.raises(ManagerError):
        m.register_model({"id": "m3", "endpoint": "nope", "model": "x"}, actor="admin")
    m.set_routes({"default": ["m1", "m2"], "backend_development": ["m2", "m1"]}, actor="admin")
    assert factory.gateway.chain("backend_development") == ["m2", "m1"]
    with pytest.raises(ManagerError):
        m.set_routes({"default": ["ghost"]}, actor="admin")
    with pytest.raises(ManagerError):
        m.set_routes({"backend_development": ["m1"]}, actor="admin")  # no default
    with pytest.raises(ManagerError):
        m.remove_model("m2", actor="admin")  # still used by routes
    # import an approved offline model: checksum enforced, metadata read from the file
    with pytest.raises(ManagerError):
        m.import_model(str(model), name="tiny", sha256="0" * 64, actor="admin")
    import hashlib
    res = m.import_model(str(model), name="tiny", sha256=hashlib.sha256(model.read_bytes()).hexdigest(),
                         actor="admin")
    assert res["verified"] and Path(res["path"]).is_file() and res["metadata"]["context_length"] == 4096
    found = m.discover()
    assert any(f["file"] == "tiny.gguf" and f["quantization"] == "Q4_K_M" for f in found["files"])
    assert factory.db.one("SELECT COUNT(*) AS n FROM llm_imports")["n"] == 1


def test_managed_process_lifecycle(factory, fake_engine):
    m = factory.llm
    script, model = fake_engine
    port = free_port()
    entry = m.save_process({"id": "local-llama", "engine": "llama_server", "port": port, "model_path": str(model),
                            "context": 4096}, actor="admin")
    ep = next(e for e in m.cfg["endpoints"] if e["id"] == "local-llama")
    assert ep["managed_by"] == "local-llama" and ep["base_url"] == f"http://127.0.0.1:{port}"
    argv = m.argv(entry)[0]
    # Windows file names are case-insensitive and PATH lookups report the extension as PATHEXT spells it (.CMD)
    assert [os.path.normcase(argv[0])] + argv[1:3] == [os.path.normcase(str(script)), "-m", str(model)]
    assert "127.0.0.1" in argv
    # a shared endpoint is never taken over
    with pytest.raises(ManagerError):
        m.save_process({"id": "x", "engine": "llama_server", "port": free_port(), "model_path": str(model),
                        "endpoint": "ep1"}, actor="admin")
    try:
        st = m.start("local-llama", actor="admin", wait=30)
        assert st["status"] == "running" and st["pid"]
        assert procinfo.process_info(st["pid"])["rss_mb"] is not None
        mon = m.monitor()
        row = next(e for e in mon["endpoints"] if e["endpoint"] == "local-llama")
        assert row["ok"] and row["management"].startswith("managed locally")
        assert next(e for e in mon["endpoints"] if e["endpoint"] == "ep1")["management"].startswith("shared")
        with pytest.raises(ManagerError):
            m.delete_process("local-llama", actor="admin")  # running
        # a recorded pid whose start time does not match is not treated as ours (pid reuse)
        factory.db.execute("UPDATE llm_processes SET start_token='other' WHERE proc_id='local-llama'")
        assert m.process_status("local-llama")["status"] == "exited"
        assert procinfo.process_info(st["pid"]) is not None  # and it was not killed
        info = procinfo.process_info(st["pid"])
        factory.db.execute("UPDATE llm_processes SET start_token=?, status='running' WHERE proc_id='local-llama'",
                           (str(info["start"]),))
        # the port is busy now, so a second server is refused instead of fighting over it
        m.save_process({"id": "second", "engine": "llama_server", "port": port, "model_path": str(model),
                        "endpoint": "second"}, actor="admin")
        with pytest.raises(ManagerError, match="already used"):
            m.start("second", actor="admin")
        assert m.stop("local-llama", actor="admin")["status"] == "stopped"
        assert procinfo.process_info(st["pid"]) is None
    finally:
        m.shutdown()
    actions = [r["action"] for r in factory.audit.db.query("SELECT action FROM audit")]
    assert "llm.process.start" in actions and "llm.process.stop" in actions


def test_monitoring_speed_context_and_queue(factory, monkeypatch):
    from aai.llm import procinfo
    # A large PC keeps the configured concurrency; V1.0.2 lowers it to 1 on small PCs (tested separately).
    monkeypatch.setattr(procinfo, "memory", lambda: {"total_mb": 65536, "used_mb": 8192})
    monkeypatch.setattr(procinfo, "gpu_memory", lambda: {"total_mb": None, "used_mb": None})
    monkeypatch.setattr("os.cpu_count", lambda: 8)
    factory.gateway.reload(factory.gateway.config)
    db = factory.db
    for lat, out_tok, prompt in ((1000, 50, 8000), (2000, 50, 16000)):
        db.execute("INSERT INTO llm_usage (ts, model_id, endpoint_id, purpose, prompt_tokens, completion_tokens,"
                   " latency_ms, ok, error) VALUES (?,'m1','ep1','default',?,?,?,1,NULL)",
                   (time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()), prompt, out_tok, lat))
    stats = {s["model_id"]: s for s in factory.llm.model_stats()}["m1"]
    assert stats["tokens_per_s"] == pytest.approx(33.3, abs=0.1)
    assert stats["max_context_pct"] == pytest.approx(48.8, abs=0.1)
    assert factory.gateway.queue_status()["ep1"] == {"in_flight": 0, "waiting": 0, "max_concurrency": 2,
                                                     "configured_max_concurrency": 2}
    monkeypatch.setattr(procinfo, "memory", lambda: {"total_mb": 16384, "used_mb": 8192})
    factory.gateway.reload(factory.gateway.config)
    assert factory.gateway.queue_status()["ep1"]["max_concurrency"] == 1  # 16 GB PC: one local call at a time


def good_answer(body: dict) -> str:
    """Correct answers for the scripted 'good' model; the 'bad' model gets plausible wrong ones."""
    user = [m["content"] for m in body["messages"] if m["role"] == "user"][-1]
    bad = body.get("model") == "fake-bad"
    if "tests still fail" in user:
        return "```python\n" + "def fare(km, night=False):\n    t = 5 + 1.2 * km\n    return round(t * 1.25 if night else t, 2)\n```"
    if "Rules: R1" in user:
        return json.dumps({"A": "eligible", "B": "R1", "C": "R2", "D": "R3", "E": "R2" if bad else "eligible"})
    if "SQLite tables" in user:
        q = ("SELECT d.name, SUM(t.km) AS total_km FROM drivers d JOIN trips t ON t.driver_id = d.id WHERE d.active = 1"
             " AND t.trip_date BETWEEN '2026-11-01' AND '2026-11-30' GROUP BY d.name ORDER BY total_km DESC")
        return "```sql\n" + (q.replace("DESC", "ASC") if bad else q) + "\n```"
    if "fails its tests" in user:
        return "```python\n" + (FARE_BUGGY if bad else "def fare(km, night=False):\n    t = 5 + 1.2 * km\n"
                                "    return round(t * 1.25 if night else t, 2)\n") + "```"
    if "You can call one tool" in user:
        return json.dumps({"tool": "run_command", "args": {"argv": ["python", "-m", "pytest", "-q", "tests"]}})
    if "VB6" in user:
        return "255" if bad else "290"
    return "I am not sure."


@pytest.fixture
def bench_factory(factory, fake_server):
    fake_server.replies = good_answer
    factory.llm.register_model({"id": "bad", "endpoint": "ep1", "model": "fake-bad"}, actor="admin")
    return factory


def test_benchmark_runs_real_checks_and_recommends(bench_factory):
    f = bench_factory
    cats = ["business_rules", "sql", "debugging", "tool_calling", "legacy", "java"]
    rid = f.benchmarks.start(["m1", "bad"], cats, actor="admin", wait=True)
    run = f.benchmarks.run_detail(rid)
    assert run["status"] == "completed", run["error"]
    res = {(r["model_id"], r["task_id"]): r for r in run["results"]}
    assert res[("m1", "rules_classify")]["score"] == 1.0 and res[("bad", "rules_classify")]["score"] == 0.8
    assert res[("m1", "sql_query")]["score"] == 1.0 and res[("bad", "sql_query")]["score"] == 0.5
    assert res[("m1", "debug_fare")]["measures"]["tests_ok"] is True
    # the bad model's first fix fails; after seeing the failure once it recovers (scored lower)
    assert res[("bad", "debug_fare")]["score"] == 0.6, res[("bad", "debug_fare")]["detail"]
    assert res[("bad", "debug_fare")]["score"] == 0.6 and res[("bad", "debug_fare")]["measures"]["recovered"]
    assert res[("m1", "tool_call")]["score"] == 1.0 and res[("m1", "tool_choice")]["score"] == 0.0
    assert res[("bad", "legacy_vb")]["score"] == 0.0
    java = res[("m1", "java_impl")]
    import shutil
    if not (shutil.which("javac") and shutil.which("java")):
        assert java["status"] == "skipped" and java["score"] is None  # never counted as pass or fail
    sc = run["scores"]
    assert sc["m1"]["overall"] > sc["bad"]["overall"]
    assert sc["m1"]["tokens_per_s"] is not None and sc["m1"]["tool_reliability"] == 1.0
    recs = {r["agent_id"]: r for r in f.benchmarks.recommendations()}
    assert recs["backend_development"]["recommended"] == "m1"
    assert "highest average score" in recs["backend_development"]["reason"]
    assert recs["requirements_analysis"]["recommended"] is None if "requirements_analysis" in recs else True


def test_graders_are_strict():
    g = Grader(lambda msgs: ("", None))
    t = {x.id: x for x in tasks()}
    assert g.grade(t["arabic_reply"], "The certificate expired.", [])["score"] == 0.0
    ok = g.grade(t["arabic_reply"], "لا يمكن تعيين السائق لأن الشهادة الطبية منتهية الصلاحية منذ الأمس.", [])
    assert ok["score"] == 1.0
    sec = g.grade(t["security_review"], json.dumps({"issues": [{"line": 3, "type": "SQL injection"},
                                                               {"line": 5, "type": "command injection"}]}), [])
    assert sec["score"] == pytest.approx(0.67, abs=0.01)
    assert g.grade(t["sql_query"], "```sql\nDELETE FROM drivers\n```", [])["score"] == 0.0
    gen = g.grade(t["gen_tests"], "```python\nfrom solution import fare\ndef test_a():\n    assert fare(10) == 17.0\n"
                                  "def test_n():\n    assert fare(10, night=True) == 21.25\n```", [])
    assert gen["score"] == 1.0 and "caught 2/2" in gen["detail"]


def test_llm_api_permissions(factory, fake_engine):
    from fastapi.testclient import TestClient
    from test_api import login

    from aai.web.server import create_app
    factory.users.create("viewer1", "View!er2026xx", roles=["viewer"])
    factory.users.create("boss", "Adm!nistrat0r26", roles=["administrator"])
    with TestClient(create_app(factory, start_workers=False)) as c:
        login(c, "viewer1", "View!er2026xx")
        assert c.get("/api/llm/monitor").status_code == 200
        assert c.post("/api/llm/benchmarks", json={"models": ["m1"]}).status_code == 403
        assert c.post("/api/llm/processes/x/start").status_code == 403
        login(c, "boss", "Adm!nistrat0r26")
        assert c.get("/api/llm/engines").status_code == 200
        r = c.post("/api/llm/models", json={"id": "Bad Id", "endpoint": "ep1", "model": "x"})
        assert r.status_code == 400
        assert c.put("/api/llm/routes", json={"routes": {"default": ["m1"]}}).json()["routes"] == {"default": ["m1"]}
        assert c.post("/api/llm/processes/nope/start").status_code == 400
        assert c.get("/api/llm/benchmarks").json()["suite"]["categories"]["sql"] == "SQL generation"
