"""An answer that only repeats itself is stopped, on both kinds of model server."""
import json
from pathlib import Path

import httpx
import pytest

from aai.harness.loop import _only_empty_lines_repeat
from aai.llm.adapters import OllamaAdapter, OpenAICompatibleAdapter, repeats
from aai.llm.types import ChatMessage, ChatRequest, LLMError
from conftest import act
from test_edit_recovery import _run

MODEL = {"model": "m"}
ASK = ChatRequest([ChatMessage("user", "hello")], json_mode=True, max_tokens=4000)


class Lines(httpx.SyncByteStream):
    def __init__(self, make):
        self.make, self.sent, self.closed = make, 0, False

    def __iter__(self):
        for line in self.make():
            self.sent += 1
            yield line.encode()

    def close(self):
        self.closed = True


def sse(pieces, end="data: [DONE]\n\n"):
    def make():
        for p in pieces:
            yield "data: " + json.dumps({"model": "m", "choices": [{"delta": {"content": p}}]}) + "\n\n"
        yield end
    return Lines(make)


def openai(stream=None, handler=None):
    return OpenAICompatibleAdapter({"base_url": "http://127.0.0.1:1"}, transport=httpx.MockTransport(
        handler or (lambda r: httpx.Response(200, json={"data": []}) if r.url.path.endswith("/models")  # AAI asks once which server it is
                    else httpx.Response(200, stream=stream, headers={"content-type": "text/event-stream"}))))


def test_openai_stops_a_repeating_answer():
    stream = sse(['{"tool": "write_file", "args": {"content": "'] + ["def test_a(): pass\\n"] * 5000)
    r = openai(stream).chat(MODEL, ASK)
    assert r.looped and stream.closed and stream.sent < 200 and r.content.startswith('{"tool"')


def test_ollama_stops_a_repeating_answer():
    stream = Lines(lambda: (json.dumps({"model": "m", "message": {"content": "  "}, "done": False}) + "\n" for _ in range(5000)))
    r = OllamaAdapter({"base_url": "http://127.0.0.1:1"}, transport=httpx.MockTransport(
        lambda q: httpx.Response(200, stream=stream))).chat(MODEL, ASK)
    assert r.looped and stream.closed and stream.sent < 1200


def test_normal_answers_pass():
    r = openai(sse(["hel", "lo"])).chat(MODEL, ASK)
    assert (r.content, r.looped, r.raw["model"]) == ("hello", False, "m")
    root = Path(__file__).parents[1]
    for f in [*root.glob("aai/**/*.py"), *root.glob("aai/**/*.js"), *root.glob("aai/**/*.css"), *root.glob("docs/*.md")]:
        text = f.read_text(encoding="utf-8")
        assert not any(repeats(text[:n]) for n in range(1600, len(text), 400)), f
    rows = "".join(f"INSERT INTO items (id, name) VALUES ({i}, 'Item {i}');\n" for i in range(1000, 1100))
    assert not any(repeats(rows[:n]) for n in range(1600, len(rows), 7))


def test_a_broken_connection_is_not_an_answer():
    with pytest.raises(LLMError, match="ended before the answer was complete"):
        openai(sse(["half"], end="")).chat(MODEL, ASK)


def test_servers_without_streaming():
    whole = {"choices": [{"message": {"content": "ok"}}], "usage": {"completion_tokens": 2}}

    def ignores(request):
        return httpx.Response(200, json=whole)

    def refuses(request):
        return httpx.Response(400, text="unknown field stream") if "stream" in json.loads(request.content) else httpx.Response(200, json=whole)
    assert [openai(handler=h).chat(MODEL, ASK).content for h in (ignores, refuses)] == ["ok", "ok"]


def test_the_agent_is_told_and_goes_on(factory, fake_server):
    script = ['{"tool": "write_file", "args": {"path": "trip.py", "content": "' + "x = 1\\n" * 900,
              act("write_file", path="trip.py", content="def details():\n    return 'new'\n"), act("finish", summary="done")]
    _, _, status, seen = _run(factory, fake_server, script)
    told = [m for m in seen if "repeated the same text again and again" in m]
    assert status == "succeeded" and told and all(len(m) < 1000 for m in told)


def test_code_followed_by_endless_empty_lines_is_kept(factory, fake_server):
    script = ['{"tool": "write_file", "args": {"path": "trip.py", "content": "def details():\\n    return \'new\'' + "\\n" * 900,
              act("finish", summary="done")]
    _, _, status, seen = _run(factory, fake_server, script)
    assert status == "succeeded" and not any("again and again" in m for m in seen)


def test_only_a_complete_write_is_kept():
    ok = _only_empty_lines_repeat('{"tool": "write_file", "args": {"path": "a", "content": "x' + "\\n" * 400)
    assert ok and ok.arguments == {"path": "a", "content": "x\n"}
    for bad in ('{"tool": "run_command", "args": {"argv": ["a' + "\\n" * 400, '{"tool": "write_file", "args": {"path": "a' + "\\n" * 400,
                '{"tool": "write_file", "args": {"path": "a", "content": "' + "x = 1;" * 300, "\n" * 900):
        assert _only_empty_lines_repeat(bad) is None
