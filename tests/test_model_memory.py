"""A computer with 16 GB holds one model: AAI takes the model it used before out of the memory, and only that one."""

import json

import httpx
import pytest

from aai.llm import procinfo
from aai.llm.gateway import Gateway
from aai.llm.types import ChatMessage, ChatRequest


@pytest.mark.parametrize("ram,setting,freed", [(16000, None, True), (64000, None, False), (64000, True, True), (16000, False, False)])
def test_the_model_before_leaves_the_memory(monkeypatch, ram, setting, freed):
    monkeypatch.setattr(procinfo, "memory", lambda: {"total_mb": ram, "used_mb": 1000})
    calls = []

    def server(request):
        body = json.loads(request.content)
        calls.append((request.url.path, body["model"], body.get("keep_alive")))
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "ok"}, "done": True} if request.url.path == "/api/chat" else {})
    ep = {"id": "o", "kind": "ollama", "base_url": "http://127.0.0.1:11434", "max_concurrency": 1, "timeout_seconds": 5, **({} if setting is None else {"one_model_at_a_time": setting})}
    gw = Gateway({"endpoints": [ep], "models": [{"id": x, "endpoint": "o", "model": x, "context_window": 8192, "capabilities": ["chat"]} for x in ("a", "b")],
                     "routes": {"default": ["a"], "reviewer": ["b"]}, "retries": 0, "allowed_hosts": ["127.0.0.1"]}, transports={"o": httpx.MockTransport(server)})
    for purpose in ("default", "default", "reviewer"):
        gw.chat(purpose, ChatRequest(messages=[ChatMessage("user", "x")]))
    assert [c for c in calls if c[0] == "/api/generate"] == ([("/api/generate", "a", 0)] if freed else [])
