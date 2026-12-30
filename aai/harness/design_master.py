"""One screen first. A person looks at it, asks for changes or approves it, and only then AAI makes all the others like it.

A design of 33 screens took hours, and only then could a person see that the look or the language was wrong. The task now stops after one page
(status "paused", see orchestrator/engine.py) and keeps its checkpoint. The decision comes from the design studio (pipeline/design_approval.py) and
is written into that checkpoint, never into a file that an agent could write. Used by the design of a delivery (screen_batches) and by a
redesign draft (design_pages). ``harness.design_master_first: false`` in the settings switches it off."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from . import design_request as wishes

WAITS = "waits_for_master_screen"
MIN = 3  # with fewer screens the first one saves no time


def enabled(ctx: Any) -> bool:
    return bool(getattr(ctx.services.get("orchestrator"), "harness_cfg", {}).get("design_master_first", True))


def new(screen: str) -> dict[str, Any]:
    return {"screen": screen, "ready": False, "approved": None, "changes": [], "used": 0}


def waits(state: Any) -> bool:
    """Whether the task of this checkpoint waits for the decision of a person."""
    m = state.get("master") if isinstance(state, dict) else None
    return bool(m and m["ready"] and not m["approved"] and m["used"] == len(m["changes"]))


def take_changes(state: dict[str, Any], gateway: Any, agent: Any, wrap: Any, page: dict[str, Any], languages: bool = True) -> None:
    """Add what the person asked for after seeing the page to ``state``: "understood", and "request" and "told" for the studio."""
    m = state["master"]
    while m["used"] < len(m["changes"]):
        text = m["changes"][m["used"]]["text"]
        request = state.setdefault("request", {"text": "", "screens": None, "done": [], "refused": []})
        told = state.setdefault("told", {"done": [], "refused": []})
        request["text"] = f"{request['text']}\n{text}".strip()
        try:
            seen = wishes.understand(gateway, agent, wrap, text, page)
        except ValueError:  # the page stays as it is, and the person can say it in other words
            seen = {"look": {}, "titles": {}, "words": {}, "pages": {}, "languages": False, "refused": [{"text": text[:200], "why": "not_understood"}]}
        have = state.setdefault("understood", {"look": {}, "titles": {}, "words": {}, "pages": {}, "refused": [], "languages": False})
        for key in ("look", "titles", "words"):
            have[key].update(seen[key])
        for name, data in seen["pages"].items():
            into = have["pages"].setdefault(name, {})
            into.setdefault("labels", {}).update(data.get("labels") or {})
            into.setdefault("add", []).extend(data.get("add") or [])
            into.update({k: v for k, v in data.items() if k in ("order", "layout")})
        have["languages"] = bool(have.get("languages") or seen.get("languages") and languages)
        told["done"] += [{"what": k, "value": v} for k, v in seen["look"].items()] + [{"what": "title_new", "value": v, "screen": k} for k, v in seen["titles"].items()]
        if seen.get("icons"):
            told["done"].append({"what": "icons", "value": ""})
        told["refused"] += seen["refused"]
        request.update(deepcopy(told))
        m["used"] += 1
