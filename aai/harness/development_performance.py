"""The part of a task's conversation that is sent to the model.

The original messages stay in the checkpoint and are never changed. When they no longer fit, the oldest are left out.

The cut stays where it is until the budget is full again, and is then moved far enough to leave room for several steps.
Before, it moved by one exchange on every step. A local model keeps what it computed for the beginning of a prompt only
while that beginning is identical, so on a PC without a large GPU every step paid for reading the whole conversation
again; with a cut that stays, only the newest exchange is read."""

from __future__ import annotations

from typing import Any, Callable

KEEP_AFTER_CUT = 0.6  # of the budget


def _short(text: str) -> str:
    return text if len(text) <= 600 else text[:300] + "\n...[older content compressed]...\n" + text[-200:]


def window(messages: list[Any], budget: int, estimate: Callable[[str], int], message_type: Any,
           state: dict[str, Any], *, shorten: bool) -> tuple[list[Any], int]:
    """(messages to send, index of the first message that is sent in full). ``state`` remembers the cut.

    ``shorten``: also keep a shortened copy of messages before the full ones. Not for coding, where half a source file
    misleads the model."""
    def build(omit: int, full: int) -> list[Any]:
        out = [messages[0]]
        if omit > 1:
            out.append(message_type("user", f"[{omit - 1} older messages omitted. Existing workspace and dev_plan are"
                                    " authoritative; read relevant files before editing. Do not recreate completed"
                                    " work.]"))
        out += [message_type(m.role, _short(m.content)) for m in messages[omit:full]]
        return out + list(messages[full:])

    def size(ms: list[Any]) -> int:
        return sum(estimate(m.content) for m in ms)

    if not messages:
        return messages, 0
    cut = state.get("window")
    if cut is None or cut[1] > len(messages):
        cut = [1, 1]
    sent = build(*cut)
    if size(sent) <= budget or len(messages) <= 3:
        return sent, cut[1]
    room = int(budget * KEEP_AFTER_CUT) - estimate(messages[0].content)
    full = len(messages) - 2  # the newest exchange is always sent whole
    used = size(messages[full:])
    while full > 1 and used + estimate(messages[full - 1].content) <= room:
        full -= 1
        used += estimate(messages[full].content)
    omit = full
    if shorten:
        room += int(budget * 0.15)
        while omit > 1 and used + estimate(_short(messages[omit - 1].content)) <= room:
            omit -= 1
            used += estimate(_short(messages[omit].content))
    state["window"] = [omit, full]
    return build(omit, full), full
