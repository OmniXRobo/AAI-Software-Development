"""Inference-engine adapters.

Model-specific and engine-specific differences live here only (spec section 14). Agents never
see an engine's wire format.

* ``OllamaAdapter``: Ollama native API (``/api/chat``, ``/api/tags``, ``/api/embed``).
* ``OpenAICompatibleAdapter``: any OpenAI-style server - vLLM, llama.cpp ``llama-server``,
  LM Studio, TGI, LocalAI (``/v1/chat/completions``, ``/v1/models``, ``/v1/embeddings``).

All HTTP clients use ``trust_env=False`` so system proxy variables can never route model
traffic outside the intranet.
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any, Iterator

import httpx

from .stop import told_to_stop
from .types import ChatMessage, ChatRequest, ChatResponse, LLMError, ToolCall, estimate_tokens


def repeats(text: str, *, tail: int = 1600, longest: int = 320) -> bool:
    """True when the end of an answer is one short piece again and again. Small models can fall into this and then
    write until the token limit, which takes minutes on a PC without a graphics card."""
    end = text[-tail:]
    if len(end) < tail // 2:
        return False
    if any(end[-800 + n:] == end[-800:-n] for n in (1, 2, 4)):
        return True  # only empty lines, spaces or one sign
    if len(end) < tail:
        return False
    # The distance between the last 40 characters and their previous place is the length of the piece.
    at = end.rfind(end[-40:], 0, tail - 1)
    period = tail - 40 - at
    return at >= 0 and period <= longest and end[period:] == end[:-period]


class _Answer:
    """Collects a streamed answer and says when to stop because it only repeats itself."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.looped = False
        self._tail = ""
        self._since = 0

    def add(self, piece: str) -> bool:
        self.parts.append(piece)
        self._tail = (self._tail + piece)[-1600:]
        self._since += len(piece)
        if self._since >= 200:
            self._since = 0
            self.looped = repeats(self._tail)
        return self.looped

    @property
    def text(self) -> str:
        return "".join(self.parts)


class Adapter:
    kind = "base"

    def __init__(self, endpoint: dict[str, Any], *, transport: httpx.BaseTransport | None = None) -> None:
        self.endpoint = endpoint
        self.base_url = endpoint["base_url"].rstrip("/")
        self.timeout = float(endpoint.get("timeout_seconds", 600))
        self._client = httpx.Client(base_url=self.base_url, timeout=httpx.Timeout(self.timeout, connect=min(10.0, self.timeout), pool=min(10.0, self.timeout)), trust_env=False,
                                    transport=transport, headers=self._headers())

    def _headers(self) -> dict[str, str]:
        key = self.endpoint.get("_api_key")  # injected from the secret store, never from config
        return {"Authorization": f"Bearer {key}"} if key else {}

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            r = self._client.post(path, json=body)
        except httpx.TimeoutException as e:
            raise LLMError(f"Timeout calling {self.base_url}{path}", retryable=False) from e
        except httpx.HTTPError as e:
            raise LLMError(f"Cannot reach {self.base_url}{path}: {e}") from e
        if r.status_code >= 500 or r.status_code == 429:
            raise LLMError(f"{self.base_url}{path} returned HTTP {r.status_code}: {r.text[:300]}")
        if r.status_code >= 400:
            raise LLMError(f"{self.base_url}{path} returned HTTP {r.status_code}: {r.text[:300]}", retryable=False)
        try:
            return r.json()
        except ValueError as e:
            raise LLMError(f"{self.base_url}{path} returned non-JSON") from e

    def _get(self, path: str) -> dict[str, Any]:
        try:
            r = self._client.get(path, timeout=10)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise LLMError(f"{self.base_url}{path}: {e}") from e

    # interface
    def chat(self, model: dict[str, Any], req: ChatRequest) -> ChatResponse:  # pragma: no cover
        raise NotImplementedError

    def stream_chat(self, model: dict[str, Any], req: ChatRequest) -> Iterator[str]:  # pragma: no cover
        raise NotImplementedError

    def embed(self, model: dict[str, Any], texts: list[str]) -> list[list[float]]:  # pragma: no cover
        raise NotImplementedError

    def list_models(self) -> list[str]:  # pragma: no cover
        raise NotImplementedError

    def close(self) -> None:
        self._client.close()


# JSON without indentation, for a llama.cpp server. Measured with Qwen3.6-35B: a third of each answer was indentation, asking for less did not
# help, and a computer without a graphics card writes 8 tokens a second.
COMPACT_JSON = r"""root ::= object
value ::= object | array | string | number | "true" | "false" | "null"
object ::= "{" ( pair ( "," " "? pair )* )? "}"
pair ::= string ":" " "? value
array ::= "[" ( value ( "," " "? value )* )? "]"
string ::= "\"" char* "\""
char ::= [^"\\\x7F\x00-\x1F] | "\\" ( ["\\/bfnrt] | "u" [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] )
number ::= "-"? ( "0" | [1-9] [0-9]{0,15} ) ( "." [0-9]{1,15} )? ( [eE] [-+]? [0-9]{1,3} )?
"""


def _messages_openai(messages: list[ChatMessage], native_tools: bool) -> list[dict[str, Any]]:
    out = []
    for m in messages:
        if m.role == "tool" and not native_tools:
            out.append({"role": "user", "content": m.content})
            continue
        d: dict[str, Any] = {"role": m.role, "content": m.content}
        if m.images:
            d["content"] = [{"type": "text", "text": m.content}] + [
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(b).decode()}"}}
                for mime, b in m.images]
        if m.tool_calls and native_tools:
            d["tool_calls"] = [{"id": c.id or f"call_{i}", "type": "function",
                                "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                               for i, c in enumerate(m.tool_calls)]
        if m.role == "tool":
            d["tool_call_id"] = m.tool_call_id
        out.append(d)
    return out


def _parse_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        val = json.loads(raw or "{}")
        return val if isinstance(val, dict) else {"value": val}
    except (TypeError, ValueError):
        return {"_unparsed": str(raw)}


class OpenAICompatibleAdapter(Adapter):
    kind = "openai_compatible"
    _is_llama_cpp: bool | None = None

    def _llama_cpp(self) -> bool:
        """A llama.cpp server, which takes a grammar; asked once. Other servers refuse or ignore the field."""
        if self._is_llama_cpp is None:
            try:
                self._is_llama_cpp = any(str(m.get("owned_by")) == "llamacpp" for m in self._get("/v1/models").get("data", []))
            except (LLMError, AttributeError, TypeError, ValueError):
                return False  # not reachable now: asked again with the next answer
        return self._is_llama_cpp

    def chat(self, model: dict[str, Any], req: ChatRequest) -> ChatResponse:
        native = bool(model.get("native_tools")) and bool(req.tools)
        body: dict[str, Any] = {"model": model["model"], "temperature": req.temperature,
                                "messages": _messages_openai(req.messages, native)}
        if req.max_tokens:
            body["max_tokens"] = req.max_tokens
        if native:
            body["tools"] = [t.openai() for t in req.tools]
        if req.json_mode and not native:
            if self._llama_cpp():
                body["grammar"] = COMPACT_JSON
            else:
                body["response_format"] = {"type": "json_object"}
        t0 = time.monotonic()
        # An answer in the engine's native tool format arrives in one piece; any other is read while it is written, so
        # that an answer that only repeats itself can be stopped.
        data = self._post("/v1/chat/completions", body) if native else self._read_stream(body)
        try:
            msg = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError("Unexpected chat response shape") from e
        calls = [ToolCall(c["function"]["name"], _parse_args(c["function"].get("arguments")), c.get("id", ""))
                 for c in (msg.get("tool_calls") or [])]
        usage = data.get("usage") or {}
        return ChatResponse(content=msg.get("content") or "", tool_calls=calls,
                            prompt_tokens=int(usage.get("prompt_tokens") or 0),
                            completion_tokens=int(usage.get("completion_tokens") or 0),
                            latency_ms=int((time.monotonic() - t0) * 1000), raw=data,
                            looped=bool(data.get("looped")))

    def _read_stream(self, body: dict[str, Any]) -> dict[str, Any]:
        """The answer in the shape of a normal one. The timeout is for silence, not for the whole answer."""
        path = "/v1/chat/completions"
        answer, usage, served, finished = _Answer(), {}, "", False
        deadline = time.monotonic() + max(900.0, self.timeout * 2)
        try:
            with self._client.stream("POST", path, json={**body, "stream": True,
                                                         "stream_options": {"include_usage": True}}) as r:
                if r.status_code >= 400:
                    why = r.read()[:300].decode(errors="replace")
                    if r.status_code in (400, 422, 501) and "stream" in why.lower():
                        return self._post(path, body)  # a server without streaming
                    raise LLMError(f"{self.base_url}{path} returned HTTP {r.status_code}: {why}",
                                   retryable=r.status_code >= 500 or r.status_code == 429)
                if "event-stream" not in r.headers.get("content-type", ""):
                    return json.loads(r.read())  # the server ignored "stream" and sent the whole answer
                for line in r.iter_lines():
                    if told_to_stop():
                        raise LLMError("The task was stopped", retryable=False)
                    if time.monotonic() > deadline:
                        raise LLMError(f"{self.base_url}{path}: the answer took too long", retryable=False)
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        finished = True
                        break
                    chunk = json.loads(payload)
                    if chunk.get("error"):
                        raise LLMError(f"{self.base_url}{path}: {str(chunk['error'])[:300]}")
                    usage, served = chunk.get("usage") or usage, chunk.get("model") or served
                    for choice in chunk.get("choices") or []:
                        finished = finished or bool(choice.get("finish_reason"))
                        answer.add((choice.get("delta") or {}).get("content") or "")
                    if answer.looped:
                        finished = True
                        break  # leaving closes the connection, and the engine stops
        except httpx.TimeoutException as e:
            raise LLMError(f"Timeout calling {self.base_url}{path}", retryable=False) from e
        except httpx.HTTPError as e:
            raise LLMError(f"Cannot reach {self.base_url}{path}: {e}") from e
        except ValueError as e:
            raise LLMError(f"{self.base_url}{path} returned non-JSON") from e
        if not finished:
            raise LLMError(f"{self.base_url}{path}: the connection ended before the answer was complete")
        return {"choices": [{"message": {"content": answer.text}}], "usage": usage, "model": served,
                "looped": answer.looped}

    def stream_chat(self, model: dict[str, Any], req: ChatRequest) -> Iterator[str]:
        body = {"model": model["model"], "temperature": req.temperature, "stream": True,
                "messages": _messages_openai(req.messages, False)}
        with self._client.stream("POST", "/v1/chat/completions", json=body) as r:
            if r.status_code >= 400:
                raise LLMError(f"HTTP {r.status_code}", retryable=r.status_code >= 500)
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    delta = json.loads(payload)["choices"][0].get("delta", {}).get("content")
                except (ValueError, KeyError, IndexError):
                    continue
                if delta:
                    yield delta

    def embed(self, model: dict[str, Any], texts: list[str]) -> list[list[float]]:
        data = self._post("/v1/embeddings", {"model": model["model"], "input": texts})
        return [d["embedding"] for d in sorted(data["data"], key=lambda d: d.get("index", 0))]

    def list_models(self) -> list[str]:
        return [m["id"] for m in self._get("/v1/models").get("data", [])]


class OllamaAdapter(Adapter):
    kind = "ollama"

    def make_room(self, model: str) -> str | None:
        """Take the model that AAI used before out of the memory. For computers that cannot hold two; the server would
        otherwise keep both for ten minutes. A model that another program loaded is not touched."""
        before, self._in_memory = getattr(self, "_in_memory", None), model
        if before in (None, model):
            return None
        try:
            self._post("/api/generate", {"model": before, "keep_alive": 0})
        except LLMError:
            return None  # the server then decides itself
        return before

    def chat(self, model: dict[str, Any], req: ChatRequest) -> ChatResponse:
        native = bool(model.get("native_tools")) and bool(req.tools)
        msgs = []
        for m in req.messages:
            if m.role == "tool" and not native:
                msgs.append({"role": "user", "content": m.content})
                continue
            d: dict[str, Any] = {"role": m.role, "content": m.content}
            if m.images:
                d["images"] = [base64.b64encode(b).decode() for _, b in m.images]
            if m.tool_calls and native:
                d["tool_calls"] = [{"function": {"name": c.name, "arguments": c.arguments}} for c in m.tool_calls]
            msgs.append(d)
        # Avoid allocating a 32K KV cache for a short agent action. Retain the
        # configured maximum and enough space for the actual prompt and answer.
        ceiling = max(1024, int(model.get("context_window", 8192)))
        prompt_size = sum(estimate_tokens(m.content) + 12 for m in req.messages)
        if native:
            prompt_size += estimate_tokens(json.dumps([t.openai() for t in req.tools]))
        wanted = prompt_size + (req.max_tokens or 4096) + 512
        context = min(ceiling, next((n for n in (8192, 16384, 32768, 65536, 131072) if n >= wanted), ceiling))
        # Ollama reloads the model whenever num_ctx changes, which costs far more than a larger KV cache on a
        # CPU PC. So the window only grows for a model (to the next size an actual prompt needed), never shrinks.
        sticky = getattr(self, "_num_ctx", None)
        if sticky is None:
            sticky = self._num_ctx = {}
        context = max(context, sticky.get(model["model"], 0))
        sticky[model["model"]] = context
        options: dict[str, Any] = {"temperature": req.temperature, "num_ctx": context}
        if req.max_tokens:
            options["num_predict"] = req.max_tokens
        body: dict[str, Any] = {"model": model["model"], "messages": msgs, "stream": True, "options": options, "keep_alive": "10m"}
        if native:
            body["tools"] = [t.openai() for t in req.tools]
        if req.json_mode and not native:
            body["format"] = "json"
        if isinstance(model.get("thinking"), bool):  # a reasoning model without a graphics card: its thoughts would use up the answer
            body["think"] = model["thinking"]
        t0 = time.monotonic()
        data = self._chat_stream(body)
        msg = data.get("message") or {}
        calls = [ToolCall(c["function"]["name"], _parse_args(c["function"].get("arguments")))
                 for c in (msg.get("tool_calls") or [])]
        return ChatResponse(content=msg.get("content") or "", tool_calls=calls,
                            prompt_tokens=int(data.get("prompt_eval_count") or 0),
                            completion_tokens=int(data.get("eval_count") or 0),
                            latency_ms=int((time.monotonic() - t0) * 1000), raw=data,
                            looped=bool(data.get("looped")))

    def _chat_stream(self, body: dict[str, Any]) -> dict[str, Any]:
        """Ollama NDJSON: timeout is an idle timeout, not the whole generation.
        Preserve tools and usage; never accept a disconnected partial answer.
        """
        answer = _Answer()
        calls: list[dict[str, Any]] = []
        final: dict[str, Any] | None = None
        deadline = time.monotonic() + max(900.0, self.timeout * 2)
        try:
            with self._client.stream("POST", "/api/chat", json=body) as r:
                if r.status_code >= 400:
                    raise LLMError(f"{self.base_url}/api/chat returned HTTP {r.status_code}: "
                                   f"{r.read()[:300]!r}", retryable=r.status_code >= 500 or r.status_code == 429)
                for line in r.iter_lines():
                    if told_to_stop():
                        raise LLMError("The task was stopped", retryable=False)
                    if time.monotonic() > deadline:
                        raise LLMError("Ollama generation exceeded its time budget", retryable=False)
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    if chunk.get("error"):
                        raise LLMError(str(chunk["error"]), retryable=False)
                    msg = chunk.get("message") or {}
                    if msg.get("content"):
                        answer.add(msg["content"])
                    for call in msg.get("tool_calls") or []:
                        if call not in calls:
                            calls.append(call)
                    if chunk.get("done") is True:
                        final = chunk
                        break
                    if answer.looped:
                        final = {"model": chunk.get("model"), "done": True, "looped": True}
                        break  # leaving closes the connection, and the engine stops
        except httpx.TimeoutException as e:
            raise LLMError(f"Ollama stalled at {self.base_url}/api/chat (no response data within "
                           f"{self.timeout:g}s); check model load, GPU/RAM and server logs", retryable=False) from e
        except (httpx.HTTPError, ValueError) as e:
            raise LLMError(f"Ollama streaming response interrupted: {e}", retryable=False) from e
        if final is None:
            raise LLMError("Ollama stream ended before completion", retryable=False)
        final = dict(final)
        final["message"] = {"content": answer.text, "tool_calls": calls}
        return final

    def stream_chat(self, model: dict[str, Any], req: ChatRequest) -> Iterator[str]:
        body = {"model": model["model"], "stream": True,
                "messages": [{"role": "user" if m.role == "tool" else m.role, "content": m.content}
                             for m in req.messages]}
        with self._client.stream("POST", "/api/chat", json=body) as r:
            if r.status_code >= 400:
                raise LLMError(f"HTTP {r.status_code}", retryable=r.status_code >= 500)
            for line in r.iter_lines():
                if not line.strip():
                    continue
                try:
                    chunk = json.loads(line)
                except ValueError:
                    continue
                text = (chunk.get("message") or {}).get("content")
                if text:
                    yield text
                if chunk.get("done"):
                    break

    def embed(self, model: dict[str, Any], texts: list[str]) -> list[list[float]]:
        data = self._post("/api/embed", {"model": model["model"], "input": texts})
        return data["embeddings"]

    def list_models(self) -> list[str]:
        return [m["name"] for m in self._get("/api/tags").get("models", [])]


ADAPTERS: dict[str, type[Adapter]] = {
    "ollama": OllamaAdapter,
    "openai_compatible": OpenAICompatibleAdapter,
    "vllm": OpenAICompatibleAdapter,
    "llama_cpp": OpenAICompatibleAdapter,
    "lm_studio": OpenAICompatibleAdapter,
}
