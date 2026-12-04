"""Performance and Load Testing Agent tools: real HTTP load on a local test server, JMeter and k6 runs (fake
executables that write the same result files the real tools write), and the safety rules."""

from __future__ import annotations

import json
import os
import stat
import sys
import textwrap
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from aai.harness.policy import Policy
from aai.harness.tools import ToolContext


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        code = 500 if self.path.startswith("/broken") else 200
        body = b"ok"
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def app_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture
def lt(factory, app_server, tmp_path):
    f = factory
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin")
    agent = next(a for a in f.catalog.list() if a["id"] == "performance_load_testing")
    assert not agent["available"] and agent["missing_adapters"] == ["load_tools"]
    f.connections.create(kind="deploy_target", name="test-server", created_by="admin", config={
        "environment": "test", "command": ["deploy.cmd"], "url": app_server})
    f.connections.create(kind="deploy_target", name="prod-server", created_by="admin", config={
        "environment": "production", "command": ["deploy.cmd"], "url": "http://127.0.0.1:9"})
    spec = f.catalog.spec("performance_load_testing")
    ws = tmp_path / "ws"
    ws.mkdir()
    ctx = ToolContext(Policy(ws, spec.tools, read_only=spec.read_only), task_id=3, project_id=pid,
                      services=f.orchestrator.services)
    return f, ctx, ws


def test_agent_available_and_builtin_load_test(lt, app_server):
    f, ctx, ws = lt
    assert next(a for a in f.catalog.list() if a["id"] == "performance_load_testing")["available"]
    r = f.registry.execute(ctx, "load_test_targets", {})
    assert r.ok and "test-server" in r.output and "prod-server" not in r.output
    r = f.registry.execute(ctx, "load_test_run", {"target": "test-server", "requests": 60, "concurrency": 4})
    assert r.ok and r.data["ok"] and r.data["requests"] == 60 and r.output.startswith("PASSED")
    saved = json.loads((ws / r.data["saved"]).read_text())
    assert saved["p95_ms"] == r.data["p95_ms"]
    bad = f.registry.execute(ctx, "load_test_run", {"target": "test-server", "paths": ["/", "/broken"],
                                                     "requests": 20, "concurrency": 2})
    assert bad.ok and not bad.data["ok"] and bad.data["error_rate"] == 0.5 and bad.output.startswith("FAILED")
    assert any(r["action"] == "loadtest.run" for r in f.db.query("SELECT action FROM audit"))


def test_safety_rules(lt):
    f, ctx, _ = lt
    for args, msg in (({"target": "prod-server"}, "never load tested"),
                      ({"target": "elsewhere"}, "not a non-production target"),
                      ({"target": "test-server", "requests": 100000}, "requests must be"),
                      ({"target": "test-server", "concurrency": 500}, "concurrency must be"),
                      ({"target": "test-server", "paths": ["http://other.host/"]}, "relative")):
        r = f.registry.execute(ctx, "load_test_run", args)
        assert not r.ok and msg in r.output, (args, r.output)


def _fake(bin_dir: Path, name: str, code: str) -> None:
    p = bin_dir / name
    p.write_text(f"#!{sys.executable}\n" + textwrap.dedent(code))
    p.chmod(p.stat().st_mode | stat.S_IEXEC)


FAKE_JMETER = """
import sys
a = sys.argv[1:]
out = a[a.index("-l") + 1]
host = [x for x in a if x.startswith("-Jtarget_host=")][0].split("=", 1)[1]
rows = ["timeStamp,elapsed,label,responseCode,responseMessage,threadName,dataType,success,failureMessage"]
for i in range(40):
    ok = i % 20 != 0
    rows.append(f"{1700000000000 + i * 50},{100 + i},GET {host},{200 if ok else 500},OK,t,text,{str(ok).lower()},")
open(out, "w").write("\\n".join(rows) + "\\n")
"""

FAKE_K6 = """
import json, os, sys
a = sys.argv[1:]
out = a[a.index("--summary-export") + 1]
assert os.environ["TARGET_URL"].startswith("http://127.0.0.1")
json.dump({"metrics": {"http_reqs": {"count": 300, "rate": 10.0},
                       "http_req_duration": {"med": 40.0, "p(95)": 120.5, "max": 300.0},
                       "http_req_failed": {"value": 0.0}}}, open(out, "w"))
"""

GOOD_JMX = """<?xml version="1.0"?><jmeterTestPlan><hashTree><HTTPSamplerProxy>
<stringProp name="HTTPSampler.domain">${__P(target_host)}</stringProp>
<stringProp name="HTTPSampler.path">/</stringProp></HTTPSamplerProxy></hashTree></jmeterTestPlan>"""


def test_jmeter_and_k6(lt, tmp_path, monkeypatch):
    f, ctx, ws = lt
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    r = f.registry.execute(ctx, "jmeter_run", {"target": "test-server", "plan": "plan.jmx"})
    if not r.ok and "not installed" in r.output:  # true when no JMeter is on PATH
        _fake(bin_dir, "jmeter", FAKE_JMETER)
    (ws / "plan.jmx").write_text(GOOD_JMX)
    (ws / "evil.jmx").write_text(GOOD_JMX.replace("${__P(target_host)}", "intranet.company.local"))
    r = f.registry.execute(ctx, "jmeter_run", {"target": "test-server", "plan": "evil.jmx"})
    assert not r.ok and "intranet.company.local" in r.output
    r = f.registry.execute(ctx, "jmeter_run", {"target": "test-server", "plan": "plan.jmx", "threads": 4, "loops": 10})
    assert r.ok and r.data["engine"] == "jmeter" and r.data["requests"] == 40, r.output
    assert r.data["error_rate"] == 0.05 and not r.data["ok"]  # 5 % errors > 1 % threshold
    _fake(bin_dir, "k6", FAKE_K6)
    (ws / "load.js").write_text("import http from 'k6/http';\nexport default () => http.get(__ENV.TARGET_URL);\n")
    (ws / "evil.js").write_text("import http from 'k6/http';\nexport default () => http.get('http://example.org');\n")
    r = f.registry.execute(ctx, "k6_run", {"target": "test-server", "script": "evil.js"})
    assert not r.ok and "example.org" in r.output
    r = f.registry.execute(ctx, "k6_run", {"target": "test-server", "script": "load.js", "duration_seconds": 5})
    assert r.ok and r.data["ok"] and r.data["p95_ms"] == 120.5 and r.data["requests"] == 300, r.output
    r = f.registry.execute(ctx, "k6_run", {"target": "test-server", "script": "../outside.js"})
    assert not r.ok
