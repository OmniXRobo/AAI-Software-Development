"""Model-independent request/response types used by agents and the gateway."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema (object)

    def openai(self) -> dict[str, Any]:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": self.parameters}}


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any]
    id: str = ""


@dataclass
class ChatMessage:
    role: str  # system | user | assistant | tool
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str = ""
    name: str = ""
    # (mime type, bytes) for vision-capable models; only sent when the model has the "vision" capability
    images: list[tuple[str, bytes]] = field(default_factory=list)


@dataclass
class ChatRequest:
    messages: list[ChatMessage]
    tools: list[ToolSpec] = field(default_factory=list)
    json_mode: bool = False
    temperature: float = 0.2
    max_tokens: int | None = None


@dataclass
class ChatResponse:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model_id: str = ""
    endpoint_id: str = ""
    latency_ms: int = 0
    raw: dict[str, Any] = field(default_factory=dict)
    looped: bool = False  # stopped by AAI because the answer only repeated itself
    served_model: str = ""  # the model name the engine says answered (may differ from the configured one)


class LLMError(Exception):
    """A model call failed. ``retryable`` is False for errors a retry cannot fix (bad config, 4xx)."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


def estimate_tokens(text: str) -> int:
    """Rough token estimate used only when the engine does not report usage (about 4 chars/token,
    Arabic and code are denser, so this overestimates slightly, which is the safe direction)."""
    return max(1, len(text) // 3)
