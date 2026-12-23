"""fix v27: no console window for the programs AAI starts on Windows.

Found on the intranet PC: a black C:\\Windows\\system32\\cmd.exe window kept blinking over the browser while AAI
worked. The AAI service runs detached, without a console (``aai launch`` starts it with DETACHED_PROCESS), so every
console program it starts (mvn.cmd through cmd.exe, java, git, the test server) got a new console window of its own.
Every process AAI starts now gets CREATE_NO_WINDOW unless the caller chose its own creation flags. Output capture,
timeouts and stopping are unchanged: the flag only decides whether Windows opens a window.
"""
from __future__ import annotations

import os
import subprocess
from typing import Any

CREATE_NO_WINDOW = 0x08000000


def hide_consoles(popen: Any = None, nt: bool | None = None) -> bool:
    """Make ``subprocess.Popen`` (and so run, call, check_output and asyncio's subprocesses) start console programs
    without a window. Returns True when installed. ``popen`` and ``nt`` are for tests."""
    popen = popen or subprocess.Popen
    if not (os.name == "nt" if nt is None else nt) or getattr(popen, "_aai_no_window", False):
        return False
    original = popen.__init__

    def __init__(self: Any, *args: Any, **kwargs: Any) -> None:
        if len(args) < 14 and not kwargs.get("creationflags"):  # creationflags is Popen's 14th positional argument
            kwargs["creationflags"] = CREATE_NO_WINDOW
        original(self, *args, **kwargs)

    popen.__init__ = __init__
    popen._aai_no_window = True
    return True
