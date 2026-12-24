"""The program that runs a Python application or test under the workspace's debugger.

It is started with the project's own Python, not with AAI's, so it uses only the standard library:

    python pydebug.py [-m module | script.py] args...

Commands arrive on stdin and events leave on stdout, one JSON object each; an event stands between two marker characters
so that the program's own output can be shown beside it.
"""

import bdb
import json
import os
import queue
import runpy
import sys
import threading
import traceback

OPEN, CLOSE = "\x1e", "\x1f"
MAX_VALUE, MAX_NAMES, MAX_FRAMES = 300, 80, 40


class Debugger(bdb.Bdb):
    def __init__(self, root, commands, events):
        super().__init__()
        self.root = os.path.realpath(root)
        self.commands, self.events = commands, events
        self.waiting = queue.Queue()
        self.one_at_a_time = threading.Lock()  # one stopped thread at a time
        self.stepping = None  # the thread a step belongs to
        self.running = True

    # ------------------------------------------------------------- talking to AAI
    def tell(self, **event):
        data = (OPEN + json.dumps(event) + CLOSE).encode("ascii")
        while data:
            data = data[os.write(self.events, data):]

    def listen(self):
        with os.fdopen(self.commands, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    c = json.loads(line)
                except ValueError:
                    continue
                if c.get("do") in ("break", "clear"):
                    self.mark(c)
                else:
                    self.waiting.put(c)
        os._exit(1)  # AAI is gone

    def mark(self, c):
        path = self.canonic(os.path.join(self.root, c["file"]))
        if c["do"] == "clear":
            self.clear_break(path, int(c["line"]))
            return
        problem = self.set_break(path, int(c["line"]))
        if problem:
            self.tell(event="note", text="%s line %s: %s" % (c["file"], c["line"], problem))

    # ------------------------------------------------------------- where to stop
    def canonic(self, filename):
        if filename.startswith("<"):
            return filename
        return os.path.normcase(os.path.realpath(filename))

    def ours(self, frame):
        name = frame.f_code.co_filename
        if name.startswith("<"):
            return False
        path = os.path.realpath(name)
        return path.startswith(self.root + os.sep) and "site-packages" not in path

    def stop_here(self, frame):
        if self.stepping is None or self.stepping != threading.get_ident():
            return False
        return super().stop_here(frame) and self.ours(frame)

    def user_line(self, frame):
        self.pause(frame, "line")

    def go(self):
        """Run on; tracing stays on, so that a breakpoint set later is still met."""
        self.stepping = None
        self._set_stopinfo(self.botframe, None, -1)

    # ------------------------------------------------------------- stopped
    def value(self, x):
        try:
            text = repr(x)
        except Exception as e:
            text = "<%s: %s>" % (type(e).__name__, e)
        return text if len(text) <= MAX_VALUE else text[:MAX_VALUE] + "..."

    def variables(self, frame):
        skip = (type(sys), type(self.go), type, type(len)) if frame.f_locals is frame.f_globals else (type(sys),)
        return [{"name": k, "value": self.value(v), "type": type(v).__name__}
                for k, v in list(frame.f_locals.items()) if not k.startswith("__") and not isinstance(v, skip)][:MAX_NAMES]

    def show(self, frames, at, why):
        self.tell(event="stopped", why=why, frame=at, thread=threading.current_thread().name,
                  stack=[{"file": os.path.relpath(os.path.realpath(f.f_code.co_filename), self.root).replace("\\", "/")
                          if self.ours(f) else f.f_code.co_filename, "line": n, "function": f.f_code.co_name,
                          "ours": self.ours(f)} for f, n in frames],
                  variables=self.variables(frames[at][0]))

    def pause(self, frame, why, frames=None):
        with self.one_at_a_time:
            if frames is None:
                frames, f = [], frame
                while f is not None and len(frames) < MAX_FRAMES:
                    frames.append((f, f.f_lineno))
                    f = f.f_back
            at = next((i for i, (f, _) in enumerate(frames) if self.ours(f)), 0)
            self.show(frames, at, why)
            while True:
                c = self.waiting.get()
                do = c.get("do")
                if do == "eval":
                    self.tell(event="value", expression=c["text"], value=self.evaluate(c["text"], frames[at][0]))
                    continue
                if do == "frame" and 0 <= int(c.get("at", -1)) < len(frames):
                    at = int(c["at"])
                    self.show(frames, at, why)
                    continue
                self.stepping = threading.get_ident()
                if do == "step":
                    self.set_step()
                elif do == "next":
                    self.set_next(frame)
                elif do == "out":
                    self.set_return(frame)
                elif do == "continue":
                    self.go()
                else:
                    continue
                self.tell(event="running")
                return

    def evaluate(self, text, frame):
        try:
            try:
                return self.value(eval(text, frame.f_globals, frame.f_locals))
            except SyntaxError:
                exec(text, frame.f_globals, frame.f_locals)
                return "done"
        except Exception as e:
            return "%s: %s" % (type(e).__name__, e)

    # ------------------------------------------------------------- the program
    def start(self, args):
        first = json.loads(self.first_line())
        for b in first.get("breakpoints", []):
            self.mark({"do": "break", **b})
        threading.Thread(target=self.listen, daemon=True).start()
        self.reset()
        code = 0
        self.tell(event="running")
        try:
            threading.settrace(self.traced)
            sys.settrace(self.traced)
            if args[0] == "-m":
                sys.argv = args[1:]
                sys.path.insert(0, os.getcwd())
                runpy.run_module(args[1], run_name="__main__", alter_sys=True)
            else:
                sys.argv = args
                sys.path.insert(0, os.path.dirname(os.path.abspath(args[0])))
                runpy.run_path(args[0], run_name="__main__")
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else int(e.code is not None)
            if isinstance(e.code, str):
                print(e.code, file=sys.stderr)
        except BaseException:
            sys.settrace(None)
            kind, error, tb = sys.exc_info()
            traceback.print_exception(kind, error, tb)
            sys.stderr.flush()
            frames = []
            while tb is not None:
                frames.insert(0, (tb.tb_frame, tb.tb_lineno))
                tb = tb.tb_next
            if any(self.ours(f) for f, _ in frames):
                self.pause(frames[0][0], "%s: %s" % (kind.__name__, error), frames[:MAX_FRAMES])
            code = 1
        sys.settrace(None)
        threading.settrace(None)
        try:
            sys.stdout.flush()
        except (OSError, ValueError):
            pass
        self.tell(event="ended", code=code)
        os._exit(code)

    def traced(self, frame, event, arg):
        if self.botframe is None:
            self.botframe = frame
        return self.trace_dispatch(frame, event, arg)

    def dispatch_call(self, frame, arg):
        # Only a function that can stop is traced line by line; everything else runs at nearly full speed.
        if frame.f_code.co_filename.startswith("<"):
            return None
        if self.break_anywhere(frame) or (self.stepping == threading.get_ident() and self.ours(frame)):
            return super().dispatch_call(frame, arg) or (self.traced if self.break_anywhere(frame) else None)
        return None

    def first_line(self):
        data = b""
        while not data.endswith(b"\n"):
            piece = os.read(self.commands, 1)
            if not piece:
                os._exit(1)
            data += piece
        return data


def main():
    # The program gets an empty stdin and may replace stdout: AAI's two channels are copies of the original ones.
    commands, events = os.dup(0), os.dup(1)
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]  # the program must not import from here
    Debugger(os.getcwd(), commands, events).start(sys.argv[1:])


if __name__ == "__main__":
    main()
