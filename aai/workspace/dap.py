""".NET: netcoredbg, driven over the Debug Adapter Protocol on its standard input and output."""

from __future__ import annotations

import json
import subprocess
import threading
from typing import Any

from .driver import MAX_FRAMES, Driver

VERBS = {"continue": "continue", "step": "stepIn", "next": "next", "out": "stepOut"}


class NetCoreDbg(Driver):
    def __init__(self, job: Any, p: subprocess.Popen[bytes]) -> None:
        super().__init__(job)
        self.p, self.n = p, 0
        self.later: list[tuple[str, Any]] = []  # what arrived while an answer was awaited
        self.set_in: set[str] = set()
        self.thread = 0
        threading.Thread(target=self._read, daemon=True).start()

    # --------------------------------------------------------------- the protocol
    def _read(self) -> None:
        out = self.p.stdout
        try:
            while True:
                size = 0
                while (line := out.readline()) not in (b"\r\n", b"\n"):  # type: ignore[union-attr]
                    if not line:
                        raise EOFError
                    if line.lower().startswith(b"content-length:"):
                        size = int(line.split(b":")[1])
                m = json.loads(out.read(size))  # type: ignore[union-attr]
                if m.get("type") == "event" and m.get("event") == "output":  # what the program prints
                    if m["body"].get("category") in (None, "stdout", "stderr", "console"):
                        self.job.say(m["body"].get("output", ""))
                else:
                    self.queue.put(("debugger", m))
        except (EOFError, ValueError, OSError):
            self.queue.put(("ended", None))

    def _send(self, command: str, **arguments: Any) -> int:
        self.n += 1
        data = json.dumps({"seq": self.n, "type": "request", "command": command, "arguments": arguments}).encode()
        try:
            self.p.stdin.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)  # type: ignore[union-attr]
            self.p.stdin.flush()  # type: ignore[union-attr]
        except (OSError, ValueError):
            self.queue.put(("ended", None))
        return self.n

    def _ask(self, command: str, **arguments: Any) -> dict[str, Any]:
        n = self._send(command, **arguments)
        while True:
            kind, m = self.queue.get(timeout=60)
            if kind == "debugger" and m.get("type") == "response" and m.get("request_seq") == n:
                return m
            if kind == "ended":
                self.queue.put((kind, m))
                return {"success": False, "message": "The debugger has ended", "body": {}}
            self.later.append((kind, m))

    def _next(self) -> tuple[str, Any]:
        return self.later.pop(0) if self.later else self.queue.get()

    # --------------------------------------------------------------- the program
    def run(self, how: str, **arguments: Any) -> int:
        """``how``: launch or attach. Returns the program's exit code."""
        self._ask("initialize", clientID="aai", adapterID="coreclr", pathFormat="path", linesStartAt1=True, columnsStartAt1=True)
        begun = self._send(how, justMyCode=True, **arguments)
        code = 0
        while True:
            kind, m = self._next()
            if kind == "ended":
                return code
            if kind == "person":
                self._command(m, None)
            elif m.get("type") == "response":
                if m.get("request_seq") == begun and not m.get("success"):
                    raise ValueError(f"The .NET debugger could not start the program: {m.get('message') or ''}")
            elif m.get("event") == "initialized":
                self._marks(set(self.by_file()))
                self._ask("setExceptionBreakpoints", filters=["user-unhandled"])
                self._ask("configurationDone")
                self.job._event({"event": "running"})
            elif m.get("event") == "stopped":
                self._stopped(m["body"])
            elif m.get("event") == "exited":
                code = int(m["body"].get("exitCode") or 0)
            elif m.get("event") == "terminated":
                self._send("disconnect", terminateDebuggee=how == "launch")
                return code

    def _marks(self, files: set[str]) -> None:
        now = self.by_file()
        for file in sorted(f for f in files | self.set_in if f.endswith((".cs", ".vb", ".fs", ".cshtml", ".razor"))):
            self._ask("setBreakpoints", source={"path": self.full(file), "name": file.rsplit("/", 1)[-1]}, breakpoints=[{"line": n} for n in now.get(file, [])])
        self.set_in = set(now)

    # --------------------------------------------------------------- stopped
    def _stopped(self, body: dict[str, Any]) -> None:
        self.thread = int(body.get("threadId") or 0)
        frames = (self._ask("stackTrace", threadId=self.thread, startFrame=0, levels=MAX_FRAMES).get("body") or {}).get("stackFrames") or []
        stack = []
        for f in frames:
            path = (f.get("source") or {}).get("path") or ""
            rel = self.rel(path) if path else ""
            stack.append({"file": rel or path.replace("\\", "/").rsplit("/", 1)[-1], "line": int(f.get("line") or 0), "function": f.get("name", ""), "ours": bool(rel)})
        reason = body.get("reason", "")
        ours = next((i for i, f in enumerate(stack) if f["ours"]), None)
        if ours is None:  # the test host waits for its debugger, or a step left the project's code
            self._send("continue", threadId=self.thread)
            return
        why = "line"
        if reason == "exception":
            info = self._ask("exceptionInfo", threadId=self.thread).get("body") or {}
            why = f"{info.get('exceptionId') or 'Exception'}: {info.get('description') or body.get('text') or ''}".strip()
        at = ours
        self.show(why, at, stack, self._variables(frames[at]["id"]))
        while True:
            kind, m = self._next()
            if kind == "ended":
                self.queue.put((kind, m))
                return
            if kind == "debugger":
                if m.get("event") in ("exited", "terminated"):
                    self.later.insert(0, (kind, m))
                    return
                continue
            if m["do"] == "frame" and 0 <= m["at"] < len(stack):
                at = m["at"]
                self.show(why, at, stack, self._variables(frames[at]["id"]))
            elif self._command(m, frames[at]["id"]):
                return

    def _command(self, c: dict[str, Any], frame: int | None) -> bool:
        """True when the program runs on."""
        if c["do"] in ("break", "clear"):
            self._marks({c["file"]})
        elif frame is not None and c["do"] == "eval":
            r = self._ask("evaluate", expression=c["text"], frameId=frame, context="repl")
            self.value(c["text"], str((r.get("body") or {}).get("result", "")) if r.get("success") else str(r.get("message") or "The expression could not be evaluated"))
        elif frame is not None and c["do"] in VERBS:
            r = self._ask(VERBS[c["do"]], threadId=self.thread)
            if not r.get("success"):
                self._send("continue", threadId=self.thread)
            return True
        return False

    def _variables(self, frame: int) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        for scope in (self._ask("scopes", frameId=frame).get("body") or {}).get("scopes") or []:
            for v in self._children(scope.get("variablesReference")):
                rows.append(_row(v["name"], v))
                if v["name"] == "this":
                    rows += [_row(f"this.{x['name']}", x) for x in self._children(v.get("variablesReference")) if x["name"] != "Static members"]
        return rows

    def _children(self, ref: Any) -> list[dict[str, Any]]:
        return ((self._ask("variables", variablesReference=ref).get("body") or {}).get("variables") or []) if ref else []


def _row(name: str, v: dict[str, Any]) -> dict[str, str]:
    return {"name": name, "value": str(v.get("value", ""))[:300], "type": str(v.get("type") or "")}
