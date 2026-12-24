"""Stop a model call that is running.

A local model can take many minutes for one answer. Pausing or cancelling a task used to wait for it. A worker says with
``stopping(check)`` how to find out that its task must stop; the gateway asks about once a second while a call runs, ends
the call (closing the connection makes the model server stop generating) and raises ``Stopped``.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Any, Callable, Iterator

ASK_SECONDS = 1.0
_local = threading.local()


class Stopped(BaseException):
    """The task must stop now. Not an Exception: a handler for failed calls must never take it for one."""


@contextmanager
def stopping(check: Callable[[], bool]) -> Iterator[None]:
    before = getattr(_local, "check", None)
    _local.check = check
    try:
        yield
    finally:
        _local.check = before


def check_of_this_thread() -> Callable[[], bool] | None:
    return getattr(_local, "check", None)


def told_to_stop() -> bool:
    """Asked by the adapters between two pieces of an answer."""
    flag = getattr(_local, "flag", None)
    return bool(flag and flag.is_set())


def call(fn: Callable[[], Any], check: Callable[[], bool], when_left: Callable[[], None]) -> Any:
    """``fn()`` in a helper thread, given up when ``check()`` says so. ``when_left`` runs when the helper has really
    ended after being given up: until then the model server is still busy with the call."""
    flag, done, lock = threading.Event(), threading.Event(), threading.Lock()
    box: dict[str, Any] = {}

    def work() -> None:
        _local.flag = flag
        try:
            box["value"] = fn()
        except BaseException as e:  # noqa: BLE001 - handed to the caller
            box["error"] = e
        finally:
            with lock:
                done.set()
                left = box.get("left")
            if left:
                when_left()

    threading.Thread(target=work, name="aai-model-call", daemon=True).start()
    while not done.wait(ASK_SECONDS):
        if check():
            flag.set()
            with lock:
                if not done.is_set():
                    box["left"] = True
            if box.get("left"):
                raise Left
            raise Stopped
    if "error" in box:
        raise box["error"]
    return box["value"]


class Left(Stopped):
    """Stopped while the helper still runs; it releases the model's slot itself."""
