"""Check that a native extension (onnxruntime, ctranslate2) loads, in a separate process.

On PCs with an old Microsoft Visual C++ runtime these libraries can crash the process that imports them
(0xC0000005) instead of raising an ImportError. Importing them first in a short child process keeps the AAI
service alive and lets the page say what is wrong. The result is cached for the life of the service.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading

_cache: dict[str, tuple[bool, str]] = {}
_lock = threading.Lock()
VC_HINT = ("the Microsoft Visual C++ runtime on this PC is probably older than 14.40; install the Microsoft Visual "
           "C++ 2015-2022 Redistributable (x64) or use the AAI package that bundles it")


def probe(module: str, timeout: float = 120) -> tuple[bool, str]:
    with _lock:
        if module in _cache:
            return _cache[module]
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        try:
            p = subprocess.run([sys.executable, "-c", f"import {module}"], capture_output=True, text=True, check=False,
                               timeout=timeout, stdin=subprocess.DEVNULL, creationflags=flags, errors="replace")
            code = p.returncode & 0xFFFFFFFF
            if p.returncode == 0:
                res = (True, f"{module} loads")
            elif code == 0xC0000005 or code == 0xC0000409:
                res = (False, f"{module} crashed while loading (0x{code:08X}): {VC_HINT}")
            else:
                last = (p.stderr or "").strip().splitlines()[-1:] or ["no error output"]
                res = (False, f"{module} cannot be loaded: {last[0][:300]}")
        except subprocess.TimeoutExpired:
            res = (False, f"{module} did not load within {int(timeout)} s")
        except OSError as e:
            res = (False, f"{module} check failed: {e}")
        _cache[module] = res
        return res
