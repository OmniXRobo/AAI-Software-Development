"""PHP: Xdebug connects to AAI for every request or script and speaks DBGp (https://xdebug.org/docs/dbgp): a command is one
line, an answer one XML document. PHP hears a new breakpoint only while it stands; the next request gets all of them."""

from __future__ import annotations

import base64
import re
import socket
import subprocess
import threading
import xml.etree.ElementTree as ET  # nosec B405 - written by the local Xdebug; ElementTree loads no external entities
from typing import Any

from .driver import MAX_FRAMES, MAX_VALUE, Driver, uri

NS = "{urn:debugger_protocol_v1}"
VERBS = {"continue": "run", "step": "step_into", "next": "step_over", "out": "step_out"}


class Gone(Exception):
    pass


class Session:
    def __init__(self, conn: socket.socket) -> None:
        self.conn, self.n, self.data = conn, 0, b""

    def read(self) -> ET.Element:
        while self.data.count(b"\0") < 2:
            try:
                piece = self.conn.recv(65536)
            except OSError:
                piece = b""
            if not piece:
                raise Gone
            self.data += piece
        _, text, self.data = self.data.split(b"\0", 2)
        return ET.fromstring(text)  # nosec B314 - see the import

    def ask(self, name: str, args: str = "", data: str | None = None) -> ET.Element:
        self.n += 1
        line = f"{name} -i {self.n} {args}".rstrip() + (f" -- {base64.b64encode(data.encode()).decode()}" if data is not None else "")
        try:
            self.conn.sendall(line.encode() + b"\0")
        except OSError:
            raise Gone from None
        while True:
            answer = self.read()
            if answer.get("transaction_id") == str(self.n):
                return answer


class Xdebug(Driver):
    def __init__(self, job: Any) -> None:
        super().__init__(job)
        self.server = socket.create_server(("127.0.0.1", 0), backlog=20)
        self.port = self.server.getsockname()[1]
        self.set_now: dict[tuple[str, int], str] = {}

    def settings(self) -> str:
        return (f"xdebug.mode=debug\nxdebug.start_with_request=yes\nxdebug.client_host=127.0.0.1\nxdebug.client_port={self.port}\n"
                "xdebug.discover_client_host=0\nxdebug.connect_timeout_ms=2000\nxdebug.log_level=0\n")

    def run(self, program: subprocess.Popen[bytes]) -> None:
        def accept() -> None:
            while True:
                try:
                    conn, _ = self.server.accept()
                except OSError:
                    return
                self.queue.put(("session", conn))
        threading.Thread(target=accept, daemon=True).start()
        threading.Thread(target=lambda: (program.wait(), self.queue.put(("ended", None))), daemon=True).start()
        self.job._event({"event": "running"})
        while True:
            kind, x = self.queue.get()
            if kind == "ended":
                self.server.close()
                return
            if kind == "session":
                try:
                    self._session(Session(x))
                except (Gone, ET.ParseError):
                    pass
                finally:
                    x.close()
                    if self.job.phase == "paused":
                        self.job._event({"event": "running"})
            # A command of the person needs a stopped program; breakpoints are in job.marks already.

    # --------------------------------------------------------------- one request
    def _session(self, s: Session) -> None:
        s.read()  # init
        for name, value in (("max_depth", 1), ("max_children", 60), ("max_data", MAX_VALUE), ("show_hidden", 1)):
            s.ask("feature_set", f"-n {name} -v {value}")
        self.set_now = {}
        self._marks(s)
        answer, last = s.ask("run"), "run"
        while answer.get("status") == "break":
            where = self._where(answer)
            if last != "run" and not where[0]:  # a step ended in the code of a package
                stack = s.ask("stack_get")
                last_try = any(self.rel(f.get("filename", "")) for f in stack.iter(f"{NS}stack"))
                answer = s.ask("step_out" if last_try else "run")
                if last == "step_into" and self._where(answer) == self.before:
                    answer = s.ask("step_into")
                continue
            last = self._stopped(s, answer)
            self.before = where
            self._marks(s)
            answer = s.ask(last)
        if answer.get("status") == "stopping":
            try:
                s.ask("run")  # lets PHP finish the request
            except Gone:
                pass

    before: tuple[str, int] = ("", 0)

    def _where(self, answer: ET.Element) -> tuple[str, int]:
        m = next((x for x in answer if x.tag.endswith("message")), None)
        return (self.rel(m.get("filename", "")), int(m.get("lineno") or 0)) if m is not None else ("", 0)

    def _marks(self, s: Session) -> None:
        want = set(self.job.marks)
        for place in [p for p in self.set_now if p not in want]:
            s.ask("breakpoint_remove", f"-d {self.set_now.pop(place)}")
        for file, line in sorted(want - set(self.set_now)):
            if file.endswith(".php"):
                self.set_now[(file, line)] = s.ask("breakpoint_set", f"-t line -f {uri(self.full(file))} -n {line}").get("id", "")

    def _stopped(self, s: Session, answer: ET.Element) -> str:
        """Show the place and answer the person until they go on; the command to go on with."""
        frames = sorted(s.ask("stack_get").iter(f"{NS}stack"), key=lambda f: int(f.get("level") or 0))[:MAX_FRAMES]
        stack = [{"file": self.rel(f.get("filename", "")) or f.get("filename", "").rsplit("/", 1)[-1], "line": int(f.get("lineno") or 0),
                  "function": f.get("where", ""), "ours": bool(self.rel(f.get("filename", "")))} for f in frames]
        at = next((i for i, f in enumerate(stack) if f["ours"]), 0)
        why = "line"
        self.show(why, at, stack, self._variables(s, at))
        while True:
            kind, x = self.queue.get()
            if kind == "ended":
                self.queue.put((kind, x))
                raise Gone
            if kind == "session":  # another request at the same time: it waits for its turn
                threading.Timer(0.5, self.queue.put, [("session", x)]).start()
                continue
            do = x["do"]
            if do in VERBS:
                return VERBS[do]
            if do == "eval":
                self.value(x["text"], self._evaluate(s, x["text"], at))
            elif do == "frame" and 0 <= x["at"] < len(stack):
                at = x["at"]
                self.show(why, at, stack, self._variables(s, at))
            elif do in ("break", "clear"):
                self._marks(s)

    def _evaluate(self, s: Session, text: str, at: int) -> str:
        code = text.strip().rstrip(";")
        if at == 0:
            answer = s.ask("eval", "", code)
        elif re.fullmatch(r"\$[\w>\[\]'-]+", code):  # Xdebug calculates only where the program stands
            answer = s.ask("property_get", f"-d {at} -n {code}")
        else:
            return "In an earlier call only a variable can be shown, for example $order. Choose the first call to calculate."
        error = answer.find(f"{NS}error")
        if error is not None:
            return "".join(error.itertext()).strip()
        found = answer.find(f"{NS}property")
        return "null" if found is None else self._text(found)

    def _variables(self, s: Session, at: int) -> list[dict[str, str]]:
        tops = [p for p in s.ask("context_get", f"-d {at} -c 0").findall(f"{NS}property") if p.get("type") != "uninitialized" and not _word(p, "name").startswith("::")]
        rows = [{"name": _word(p, "name"), "value": self._text(p), "type": _word(p, "classname") or p.get("type", "")} for p in tops]
        this = next((p for p in tops if _word(p, "name") == "$this"), None)
        if this is not None:
            rows += [{"name": f"$this->{_word(c, 'name')}", "value": self._text(c), "type": _word(c, "classname") or c.get("type", "")} for c in this.findall(f"{NS}property")]
        return rows

    def _text(self, p: ET.Element, inside: bool = False) -> str:
        kind, children = p.get("type", ""), p.findall(f"{NS}property")
        if kind in ("array", "object"):
            count = int(p.get("numchildren") or 0)
            title = _word(p, "classname") if kind == "object" else ""
            if inside or (count and not children):
                return f"{title or 'array'}({count})"
            body = ", ".join((f"{_word(c, 'name')}: " if kind == "object" or not _word(c, "name").isdigit() else "") + self._text(c, True) for c in children)
            text = f"{title} {{{body}}}" if title else f"[{body}]"
            return text if len(text) <= MAX_VALUE else text[:MAX_VALUE] + "..."
        value = p.find(f"{NS}value")
        data = (value if value is not None else p)
        text = data.text or ""
        if data.get("encoding") == "base64" or p.get("encoding") == "base64":
            text = base64.b64decode(text).decode("utf-8", "replace")
        if kind == "bool":
            return "true" if text == "1" else "false"
        return "null" if kind == "null" else f"\"{text}\"" if kind == "string" else text


def _word(p: ET.Element, name: str) -> str:
    """An attribute; Xdebug writes it as an encoded element when it holds unusual characters."""
    found = p.find(f"{NS}{name}")
    if found is None:
        return p.get(name, "")
    return base64.b64decode(found.text or "").decode("utf-8", "replace") if found.get("encoding") == "base64" else found.text or ""
