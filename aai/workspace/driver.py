"""What the debuggers for .NET and PHP have in common: the person's commands and the debugger's messages arrive in one queue,
and one thread, the job's own, answers them one after the other."""

from __future__ import annotations

import os
import queue
import urllib.parse
from pathlib import Path
from typing import Any

MAX_FRAMES, MAX_NAMES, MAX_VALUE = 40, 80, 300
OTHERS = ("vendor/", "bin/", "obj/", "node_modules/", "storage/framework/")  # in the project's folder, but nobody's own code


class Driver:
    def __init__(self, job: Any) -> None:
        self.job = job
        self.real = job.ws.resolve()  # the debugger names files by their real path (Windows: long names, not ADMINI~1)
        self.queue: queue.Queue[tuple[str, Any]] = queue.Queue()

    def put(self, command: dict[str, Any]) -> None:
        self.queue.put(("person", command))

    def rel(self, name: str) -> str:
        """The path in the project of a file the debugger names, or '' when it is not the project's own code."""
        if name.startswith("file://"):
            name = urllib.parse.unquote(name[7:])
            if os.name == "nt":
                name = name.lstrip("/")
        try:
            rel = os.path.relpath(name, self.real).replace("\\", "/")
        except ValueError:  # another drive
            return ""
        inside = f"/{rel}"
        return "" if rel.startswith("../") or rel == ".." or os.path.isabs(rel) or any(f"/{o}" in inside for o in OTHERS) else rel

    def full(self, rel: str) -> str:
        return str(self.real / rel)

    def by_file(self) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {}
        for f, n in sorted(self.job.marks):
            out.setdefault(f, []).append(n)
        return out

    def show(self, why: str, frame: int, stack: list[dict[str, Any]], rows: list[dict[str, str]]) -> None:
        self.job._event({"event": "stopped", "why": why, "frame": frame, "thread": "", "stack": stack, "variables": rows[:MAX_NAMES]})

    def value(self, expression: str, value: str) -> None:
        self.job._event({"event": "value", "expression": expression, "value": value[:2000]})


def uri(path: str) -> str:
    return Path(path).as_uri()
