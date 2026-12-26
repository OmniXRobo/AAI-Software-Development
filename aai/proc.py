"""Run a program with a timeout that really ends it.

``subprocess.run(timeout=...)`` kills only the program it started. ``mvn.cmd`` starts ``cmd.exe``, which starts
``java.exe``: after a timeout the Java process went on (holding ``target/`` open, using the CPU) and, because it had
inherited the output pipe, the caller could wait for it far beyond the timeout. ``run`` here:

* ends the whole process tree on a timeout, on cancel, and when the caller is interrupted;
* writes the output to temporary files, so a surviving grandchild can never block the caller;
* asks ``cancel()`` about once a second, so stopping a task stops its build and does not wait for it;
* keeps the program within ``limits`` (memory, processors), when it has some.

A program that deliberately detaches itself (the test deployment's server) is left alone on a normal exit.
"""

from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Sequence

from .limits import Limits, Watch

POLL_SECONDS = 0.05
CANCEL_SECONDS = 1.0


class Cancelled(Exception):
    """The caller asked for the program to stop; ``output`` is what it had printed."""

    def __init__(self, output: str) -> None:
        super().__init__("The command was stopped")
        self.output = output


def kill_tree(proc: "subprocess.Popen[Any]") -> None:
    """End the program and everything it started. Safe to call when it has already ended."""
    if os.name == "nt":
        if proc.poll() is None:  # the tree can only be followed while the parent is alive
            try:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=30,
                               check=False)
            except (OSError, subprocess.SubprocessError):
                pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        pass


def _text(handle: Any) -> str:
    handle.seek(0)
    return handle.read().decode("utf-8", errors="replace").replace("\r\n", "\n")


def run(argv: Sequence[str], *, cwd: str | Path | None = None, env: dict[str, str] | None = None,
        timeout: float | None = None, cancel: Callable[[], bool] | None = None,
        input: str | None = None, limits: Limits | None = None) -> "subprocess.CompletedProcess[str]":  # noqa: A002 - same name as subprocess.run
    """``subprocess.run(argv, capture_output=True, text=True, shell=False)`` with a tree-wide stop.

    Raises ``subprocess.TimeoutExpired`` (with the partial output) or ``Cancelled``."""
    argv = [str(a) for a in argv]
    kw: dict[str, Any] = {} if os.name == "nt" else {"start_new_session": True}
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err, tempfile.TemporaryFile() as inp:
        if input is not None:
            inp.write(input.encode("utf-8"))
            inp.seek(0)
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdout=out, stderr=err, shell=False,
                                stdin=inp if input is not None else subprocess.DEVNULL, **kw)
        watch = Watch(proc.pid, limits, getattr(proc, "_handle", None)) if limits else None
        start = asked = time.monotonic()
        try:
            while True:
                try:
                    proc.wait(timeout=POLL_SECONDS)
                    break
                except subprocess.TimeoutExpired:
                    now = time.monotonic()
                    if timeout is not None and now - start >= timeout:
                        kill_tree(proc)
                        raise subprocess.TimeoutExpired(argv, timeout, _text(out), _text(err)) from None
                    if now - asked >= CANCEL_SECONDS:
                        asked = now
                        if watch and watch.too_much():
                            kill_tree(proc)
                            break
                        if cancel is not None and cancel():
                            kill_tree(proc)
                            raise Cancelled(_text(out) + _text(err)) from None
        except BaseException:
            if proc.poll() is None:
                kill_tree(proc)
            raise
        finally:
            if watch:
                watch.close(proc.returncode != 0)
        return subprocess.CompletedProcess(argv, proc.returncode, _text(out), _text(err) + (f"\n{watch.exceeded}\n" if watch and watch.exceeded else ""))
