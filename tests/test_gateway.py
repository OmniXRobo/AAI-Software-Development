import httpx
import pytest

from aai.llm.gateway import Gateway
from aai.llm.types import ChatMessage, ChatRequest, ChatResponse, LLMError
from conftest import FakeModelServer, llm_config


def req(text: str = "hi") -> ChatRequest:
    return ChatRequest([ChatMessage("user", text)])


def test_openai_compatible_chat_and_usage(fake_server):
    fake_server.replies = ["hello"]
    gw = Gateway(llm_config(), transports={"ep1": fake_server.transport()})
    r = gw.chat("default", req())
    assert r.content == "hello" and r.model_id == "m1" and r.prompt_tokens == 100
    assert fake_server.requests[0]["body"]["model"] == "fake-coder"


def test_ollama_adapter_wire_format():
    server = FakeModelServer(["from ollama"])
    cfg = llm_config(endpoints=[{"id": "ep1", "kind": "ollama", "base_url": "http://127.0.0.1:11434"}])
    gw = Gateway(cfg, transports={"ep1": server.transport()})
    r = gw.chat("default", req())
    assert r.content == "from ollama" and r.completion_tokens == 15
    assert server.requests[0]["path"] == "/api/chat"
    # A short prompt gets the smallest window that fits, capped by the configured 32768 ...
    assert server.requests[0]["body"]["options"]["num_ctx"] == 8192
    big = ChatRequest([ChatMessage("user", "x " * 30000)])
    gw.chat("default", big)
    assert server.requests[1]["body"]["options"]["num_ctx"] == 32768
    # ... and it never shrinks again, because Ollama reloads the model whenever num_ctx changes.
    gw.chat("default", req())
    assert server.requests[2]["body"]["options"]["num_ctx"] == 32768


def test_ollama_thinking_is_sent_only_when_the_model_says_so():
    server = FakeModelServer(["a", "b"])
    cfg = llm_config(endpoints=[{"id": "ep1", "kind": "ollama", "base_url": "http://127.0.0.1:11434"}])
    Gateway(cfg, transports={"ep1": server.transport()}).chat("default", req())
    assert "think" not in server.requests[0]["body"]
    cfg["models"] = [{**m, "thinking": False} for m in cfg["models"]]
    Gateway(cfg, transports={"ep1": server.transport()}).chat("default", req())
    assert server.requests[1]["body"]["think"] is False


def test_retry_then_success():
    server = FakeModelServer(["ok"], fail_times=2)
    gw = Gateway(llm_config(), transports={"ep1": server.transport()})
    assert gw.chat("default", req()).content == "ok"


def test_fallback_to_second_model_and_no_agent_change():
    bad = FakeModelServer(fail_times=99)
    good = FakeModelServer(["from fallback"])
    cfg = llm_config(
        endpoints=[{"id": "ep1", "kind": "openai_compatible", "base_url": "http://127.0.0.1:8000"},
                   {"id": "ep2", "kind": "ollama", "base_url": "http://localhost:11434"}],
        models=[{"id": "qwen", "endpoint": "ep1", "model": "qwen", "capabilities": ["chat"]},
                {"id": "glm", "endpoint": "ep2", "model": "glm", "capabilities": ["chat"]}],
        routes={"default": ["qwen", "glm"]}, retries=1)
    gw = Gateway(cfg, transports={"ep1": bad.transport(), "ep2": good.transport()})
    r = gw.chat("default", req())
    assert r.model_id == "glm" and r.content == "from fallback"


def test_switching_model_is_configuration_only():
    s1, s2 = FakeModelServer(["a"], models=["qwen"]), FakeModelServer(["b"], models=["deepseek"])
    cfg = llm_config(models=[{"id": "x", "endpoint": "ep1", "model": "qwen", "capabilities": ["chat"]}],
                     routes={"default": ["x"]})
    gw = Gateway(cfg, transports={"ep1": s1.transport()})
    assert gw.chat("default", req()).content == "a"
    cfg2 = llm_config(models=[{"id": "x", "endpoint": "ep1", "model": "deepseek", "capabilities": ["chat"]}],
                      routes={"default": ["x"]})
    gw2 = Gateway(cfg2, transports={"ep1": s2.transport()})
    assert gw2.chat("default", req()).content == "b"
    assert s2.requests[0]["body"]["model"] == "deepseek"


def test_host_not_allowed_is_never_called():
    called = []
    transport = httpx.MockTransport(lambda r: called.append(r) or httpx.Response(200, json={}))
    cfg = llm_config(endpoints=[{"id": "ep1", "kind": "openai_compatible", "base_url": "https://api.example.com"}])
    gw = Gateway(cfg, transports={"ep1": transport})
    with pytest.raises(LLMError):
        gw.chat("default", req())
    assert not called and gw.blocked_endpoints() == ["ep1"]


def test_capability_check_skips_incapable_model(fake_server):
    gw = Gateway(llm_config(), transports={"ep1": fake_server.transport()})
    with pytest.raises(LLMError, match="missing capabilities"):
        gw.chat("default", req(), required=["vision"])
    assert gw.compatibility_warnings("default", ["vision"])


def test_client_error_not_retried():
    server = FakeModelServer(fail_times=5, status=400)
    gw = Gateway(llm_config(), transports={"ep1": server.transport()})
    with pytest.raises(LLMError):
        gw.chat("default", req())
    assert len(server.requests) == 1


def test_native_tool_calls_parsed():
    server = FakeModelServer([{"tool_calls": [{"id": "c1", "type": "function", "function": {
        "name": "read_file", "arguments": "{\"path\": \"a.py\"}"}}]}])
    cfg = llm_config(models=[{"id": "m1", "endpoint": "ep1", "model": "fake", "capabilities": ["chat"],
                              "native_tools": True}])
    gw = Gateway(cfg, transports={"ep1": server.transport()})
    from aai.llm.types import ToolSpec
    r = gw.chat("default", ChatRequest([ChatMessage("user", "x")], tools=[ToolSpec("read_file", "d", {
        "type": "object", "properties": {"path": {"type": "string"}}})]))
    assert r.tool_calls[0].name == "read_file" and r.tool_calls[0].arguments == {"path": "a.py"}
    assert server.requests[0]["body"]["tools"][0]["function"]["name"] == "read_file"


def test_health_and_embeddings(fake_server):
    cfg = llm_config(models=[{"id": "m1", "endpoint": "ep1", "model": "fake-coder", "capabilities": ["chat"]},
                             {"id": "e", "endpoint": "ep1", "model": "embedder", "capabilities": ["embeddings"]}],
                     routes={"default": ["m1"], "embeddings": ["e"]})
    gw = Gateway(cfg, transports={"ep1": fake_server.transport()})
    h = gw.health()[0]
    assert h["ok"] and h["missing_models"] == ["embedder"]
    mid, vecs = gw.embed(["abc", "de"])
    assert mid == "e" and vecs == [[3.0, 1.0], [2.0, 1.0]]


def test_usage_summary_adds_each_call_once(factory):
    g, db = factory.gateway, factory.db
    old = ("SELECT model_id, purpose, COUNT(*) AS calls, SUM(ok) AS ok_calls, COUNT(*)-SUM(ok) AS failed_calls,"
           " SUM(prompt_tokens) AS prompt_tokens, SUM(completion_tokens) AS completion_tokens,"
           " CAST(AVG(CASE WHEN ok=1 THEN latency_ms END) AS INTEGER) AS avg_latency_ms FROM llm_usage"
           " {} GROUP BY model_id, purpose ORDER BY model_id, purpose")
    marked = "WHERE id {} (SELECT usage_id FROM llm_usage_patch_versions)"

    def same():
        for period, where in (("all", ""), ("current", marked.format("IN")), ("historical", marked.format("NOT IN"))):
            rows = [{k: v if v is None or isinstance(v, str) else int(v) for k, v in r.items()} for r in db.query(old.format(where))]
            new = sorted(g.usage_summary(period), key=lambda r: (r["model_id"], r["purpose"]))
            for a, b in zip(new, rows, strict=True):  # PostgreSQL rounds the average, SQLite cuts it
                assert abs((a.pop("avg_latency_ms") or 0) - (b.pop("avg_latency_ms") or 0)) <= 1 and a == b
    same()
    db.execute("INSERT INTO llm_usage (ts, model_id, endpoint_id, purpose, prompt_tokens, completion_tokens, latency_ms, ok)"
               " VALUES ('2026-01-01', 'm1', 'ep1', 'coder', 5, 6, 7, 1)")
    for i in range(3):
        g._usage("m1", "ep1", "coder", ChatResponse("x", prompt_tokens=10, completion_tokens=i, latency_ms=11 * i + 1), None)
        g._usage("m2", "ep1", "default", None, "down", failure_ms=3)
        same()
    assert g.usage_summary()[0]["calls"] == 4
