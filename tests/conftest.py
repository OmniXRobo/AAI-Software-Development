"""Shared test fixtures.

``FakeModelServer`` is an in-process HTTP transport that speaks the real OpenAI-compatible and
Ollama wire formats and replies from a script. It exercises the real adapter, gateway and harness
code; only the model's text is scripted. It is a test double, never used outside tests.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Generated apps and verification commands run "python" from PATH, as the agents do. Put the interpreter running the
# tests first, so those commands see the same packages (FastAPI, pytest, ...) whatever python the machine has.
os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")

from aai.config import DEFAULTS, Settings, deep_merge  # noqa: E402
from aai.llm import gateway as gateway_mod  # noqa: E402

gateway_mod._sleep = lambda _s: None


class FakeModelServer:
    def __init__(self, replies: list[Any] | Callable[[dict[str, Any]], Any] | None = None,
                 models: list[str] | None = None, fail_times: int = 0, status: int = 500) -> None:
        self.replies = replies if replies is not None else []
        self.requests: list[dict[str, Any]] = []
        self.models = models or ["fake-coder"]
        self.fail_times = fail_times
        self.status = status

    def _next(self, body: dict[str, Any]) -> Any:
        if callable(self.replies):
            return self.replies(body)
        if not self.replies:
            return json.dumps({"tool": "finish", "args": {"summary": "nothing left"}})
        return self.replies.pop(0)

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": m} for m in self.models]})
        if request.method == "GET" and path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": m} for m in self.models]})
        body = json.loads(request.content or b"{}")
        self.requests.append({"path": path, "body": body})
        if self.fail_times > 0:
            self.fail_times -= 1
            return httpx.Response(self.status, text="engine overloaded")
        if path == "/v1/embeddings":
            return httpx.Response(200, json={"data": [{"index": i, "embedding": [float(len(t)), 1.0]}
                                                      for i, t in enumerate(body["input"])]})
        if path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [[float(len(t)), 1.0] for t in body["input"]]})
        reply = self._next(body)
        if path == "/v1/chat/completions" and body.get("stream"):  # server-sent events, a few characters each
            text = reply if isinstance(reply, str) else ""
            parts = [text[i:i + 7] for i in range(0, len(text), 7)]
            sse = "".join("data: " + json.dumps({"choices": [{"delta": {"content": p}}]}) + "\n\n" for p in parts)
            if (body.get("stream_options") or {}).get("include_usage"):
                sse += "data: " + json.dumps({"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 20}}) + "\n\n"
            return httpx.Response(200, text=sse + "data: [DONE]\n\n", headers={"Content-Type": "text/event-stream"})
        if path == "/v1/chat/completions":
            msg: dict[str, Any] = {"role": "assistant", "content": reply if isinstance(reply, str) else ""}
            if isinstance(reply, dict) and "tool_calls" in reply:
                msg["tool_calls"] = reply["tool_calls"]
            return httpx.Response(200, json={"choices": [{"message": msg}],
                                             "usage": {"prompt_tokens": 100, "completion_tokens": 20}})
        if path == "/api/chat":
            return httpx.Response(200, json={"message": {"role": "assistant", "content": reply},
                                             "prompt_eval_count": 90, "eval_count": 15, "done": True})
        return httpx.Response(404)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


def llm_config(**over: Any) -> dict[str, Any]:
    cfg = {
        "endpoints": [{"id": "ep1", "kind": "openai_compatible", "base_url": "http://127.0.0.1:8000",
                       "max_concurrency": 2, "timeout_seconds": 30}],
        "models": [{"id": "m1", "endpoint": "ep1", "model": "fake-coder", "context_window": 32768,
                    "capabilities": ["chat", "code", "json"]}],
        "routes": {"default": ["m1"]},
        "retries": 2,
        "allowed_hosts": ["127.0.0.1", "localhost"],
    }
    cfg.update(over)
    return cfg


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "aai_home"


def make_settings(home: Path, **override: Any) -> Settings:
    data = deep_merge(DEFAULTS, override)
    data["llm"] = llm_config()
    data["harness"]["design_master_first"] = False  # tests/test_design_master.py covers it; no person is there in the others
    data["harness"]["allowed_executables"] = sorted(set(data["harness"]["allowed_executables"]) |
                                                    {Path(sys.executable).name})
    s = Settings(home, data)
    s.save()
    return s


@pytest.fixture
def fake_server() -> FakeModelServer:
    return FakeModelServer()


@pytest.fixture
def factory(home: Path, fake_server: FakeModelServer):
    from aai.app import Factory
    from aai.llm.gateway import Gateway

    settings = make_settings(home, **pg_storage())
    gw = Gateway(settings.data["llm"], None, transports={"ep1": fake_server.transport()})
    f = Factory(settings, gateway=gw, password_iterations=1000)
    gw.db = f.db
    yield f
    f.orchestrator.stop_workers()
    if getattr(f.db, "dialect", "") == "postgresql":
        f.db.drop_schema()
    f.db.close()


def pg_storage() -> dict[str, Any]:
    """Run the suite against PostgreSQL: AAI_TEST_POSTGRES="host=127.0.0.1 port=5432 user=aai dbname=aai_test".

    Every test gets its own schema, dropped afterwards."""
    import os
    import uuid
    dsn = os.environ.get("AAI_TEST_POSTGRES")
    if not dsn:
        return {}
    cfg: dict[str, Any] = dict(kv.split("=", 1) for kv in dsn.split())
    cfg["schema"] = "t_" + uuid.uuid4().hex[:16]
    cfg["sslmode"] = cfg.get("sslmode", "disable")
    return {"storage": {"backend": "postgresql", "postgresql": cfg}}


def fake_executable(bin_dir: Path, name: str, code: str) -> Path:
    """A stand-in command-line tool written in Python. On Linux/macOS a script with a shebang; Windows cannot run
    those, so there the script sits beside a name.cmd launcher that PATH lookups (PATHEXT) find instead."""
    import stat
    if os.name == "nt":
        (bin_dir / f"{name}.py").write_text(code, encoding="utf-8")
        launcher = bin_dir / f"{name}.cmd"
        launcher.write_text(f'@"{sys.executable}" "%~dp0{name}.py" %*\r\n', encoding="utf-8")
        return launcher
    script = bin_dir / name
    script.write_text(f"#!{sys.executable}\n" + code, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def act(tool: str, **args: Any) -> str:
    return json.dumps({"thought": "test", "tool": tool, "args": args})
