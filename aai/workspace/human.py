"""The files people changed by hand in a project, so that no agent and no AAI generator overwrites them unseen.

``.aai_human/index.json`` in the workspace names each file with who saved it, when and its checksum.

* AAI writes some files itself (security configuration, pom.xml, the screens' templates) and writes them again later.
  ``kept`` puts a person's version back after such a function.
* An agent may change the file only after it has read the person's version (see ``unread``, asked by the harness). Its
  change then ends the protection: the person's version is part of what it wrote.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable

FOLDER = ".aai_human"


def _index(ws: Path) -> Path:
    return Path(ws) / FOLDER / "index.json"


def files(ws: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(_index(ws).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(ws: Path, data: dict[str, dict[str, Any]]) -> None:
    p = _index(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def sha(ws: Path, rel: str) -> str:
    """Checksum of the file now; '' when it does not exist."""
    try:
        return hashlib.sha256((Path(ws) / rel).read_bytes()).hexdigest()
    except OSError:
        return ""


def remember(ws: Path, rel: str, *, by: str, at: str) -> None:
    data = files(ws)
    data[rel] = {"by": by, "at": at, "sha": sha(ws, rel)}
    _save(ws, data)


def forget(ws: Path, rels: list[str]) -> None:
    data = files(ws)
    if any(data.pop(r, None) for r in list(rels)):
        _save(ws, data)


def owns(ws: Path, rel: str) -> bool:
    return rel in files(ws)


def kept(fn: Callable[..., Any]) -> Callable[..., Any]:
    """For AAI's own generators ``fn(workspace, ...)``: afterwards every file a person changed is as it was before."""
    @functools.wraps(fn)
    def wrapped(ws: Path, *args: Any, **kw: Any) -> Any:
        before: dict[str, bytes | None] = {}
        for rel in files(ws):
            p = Path(ws) / rel
            try:
                before[rel] = p.read_bytes() if p.is_file() else None
            except OSError:
                continue
        try:
            return fn(ws, *args, **kw)
        finally:
            for rel, data in before.items():
                p = Path(ws) / rel
                if data is None:
                    if p.is_file():
                        p.unlink()
                elif not p.is_file() or p.read_bytes() != data:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(data)
    return wrapped


# ---------------------------------------------------------------- asked by the harness for the agents' tools
def unread(ws: Path, state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The people's files whose present version this task has not read."""
    seen = state.get("human_seen") or {}
    return {rel: x for rel, x in files(ws).items() if seen.get(rel) != x.get("sha")}


def refuse(ws: Path, state: dict[str, Any], rel: str) -> str:
    """Why an agent may not write ``rel`` yet, or ''."""
    x = unread(ws, state).get(rel)
    if not x:
        return ""
    if not (Path(ws) / rel).is_file():
        state.setdefault("human_seen", {})[rel] = x.get("sha")  # told now; the next try is a decision
        return (f"{x['by']} deleted {rel} by hand. Do not create it again unless the task really needs it; then repeat"
                " this action.")
    return (f"{x['by']} changed {rel} by hand and you have not seen that version. Read it with read_file first, then"
            " change only what the task needs and keep that person's changes.")


def note(ws: Path, state: dict[str, Any]) -> str:
    rows = unread(ws, state)
    if not rows:
        return ""
    return ("People changed these files by hand: " + ", ".join(sorted(rows)[:20]) + (" and more" if len(rows) > 20 else "")
            + ". Their versions are deliberate: read a file before you change it and keep what they did.")
