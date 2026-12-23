"""Check that a native extension (onnxruntime, ctranslate2) loads, in a separate process.

On PCs with an old Microsoft Visual C++ runtime, or a processor without AVX2, these libraries can crash the process
that imports them (0xC0000005) instead of raising an ImportError. Importing them first in a short child process keeps
the AAI service alive and lets the page say what is wrong.

The child reports, before it imports anything, whether the processor offers AVX2 and which msvcp140.dll and
vcruntime140.dll it loaded, then names each module just before importing it. When it crashes, the message says which
module crashed and what the likely cause is, instead of always blaming the runtime.

A success is kept for the life of the service. A failure is checked again after FAIL_TTL seconds, or at once after
``forget()``, so a fix (a copied runtime, a voice) is seen by a Retry without restarting AAI.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

_cache: dict[str, tuple[bool, str, float]] = {}
_lock = threading.Lock()
FAIL_TTL = 30.0
VC_MIN = (14, 40)
RUNTIME_FIX = ("run AAI's patch installer (v31 or later), which puts AAI's own C++ runtime 14.51 into runtime\\python "
               "without administrator rights")
# Kept for callers that still name the old hint.
VC_HINT = "the Microsoft Visual C++ runtime on this PC is probably older than 14.40; " + RUNTIME_FIX

# Modules imported one by one before the module itself, so a crash names the library that crashed.
STEPS: dict[str, list[str]] = {
    "piper": ["numpy", "onnxruntime", "piper.espeakbridge", "piper"],
    "faster_whisper": ["numpy", "ctranslate2", "onnxruntime", "faster_whisper"],
}

_CHILD = r"""
import importlib.util, json, os, sys
info = {"avx2": None, "dlls": {}}
if os.name == "nt":
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        info["avx2"] = bool(k.IsProcessorFeaturePresent(40))  # PF_AVX2_INSTRUCTIONS_AVAILABLE
    except Exception:
        pass
    k.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32]
    for dll in ("msvcp140.dll", "vcruntime140.dll"):
        try:
            h = ctypes.WinDLL(dll)._handle
            buf = ctypes.create_unicode_buffer(32768)
            k.GetModuleFileNameW(h, buf, 32768)
            info["dlls"][dll] = buf.value
        except OSError:
            info["dlls"][dll] = None
print("AAI-INFO " + json.dumps(info), flush=True)
steps = json.loads(sys.argv[1])
for i, step in enumerate(steps):
    if i < len(steps) - 1:  # the libraries before the module are optional; the module itself must load
        try:
            if importlib.util.find_spec(step) is None:
                continue
        except Exception:
            continue
    print("AAI-STEP " + step, flush=True)
    __import__(step)
print("AAI-OK", flush=True)
"""


def _file_version(path: str | None) -> str | None:
    if not path:
        return None
    try:
        from .prereq.detector import _file_version as fv
        return fv(Path(path))
    except Exception:  # noqa: BLE001 - a version is only extra detail
        return None


def _older(version: str | None) -> bool:
    try:
        return version is not None and tuple(int(x) for x in version.split(".")[:2]) < VC_MIN
    except ValueError:
        return False


def explain(module: str, code: int, out: str, err: str) -> str:
    """Name the crashed library and the likely cause from the child's report."""
    info: dict = {}
    step = module
    for line in (out or "").splitlines():
        if line.startswith("AAI-INFO "):
            try:
                info = json.loads(line[9:])
            except ValueError:
                pass
        elif line.startswith("AAI-STEP "):
            step = line[9:].strip()
    msvcp = (info.get("dlls") or {}).get("msvcp140.dll")
    ver = info.get("msvcp140_version") or _file_version(msvcp)
    runtime = (f"msvcp140.dll {ver} from {msvcp}" if msvcp and ver else
               f"msvcp140.dll from {msvcp}" if msvcp else "no msvcp140.dll could be loaded")
    head = f"{module} crashed while loading {step} (0x{code:08X})"
    if info.get("avx2") is False:
        return (f"{head}: this processor (or virtual machine) does not offer AVX2, which {step} needs; it cannot run "
                f"on this PC, and the C++ runtime is not the cause ({runtime})")
    if not msvcp:
        return f"{head}: {runtime}; " + RUNTIME_FIX
    if _older(ver):
        return f"{head}: the C++ runtime it loaded is older than 14.40 ({runtime}); " + RUNTIME_FIX
    last = (err or "").strip().splitlines()[-1:]
    detail = f"; last output: {last[0][:300]}" if last else ""
    known = "AVX2 present, " if info.get("avx2") else ""
    return (f"{head}: the C++ runtime is not the cause ({known}{runtime}); the crash is inside {step} itself, "
            f"for example a damaged or blocked file (antivirus){detail}")


def probe(module: str, timeout: float = 120) -> tuple[bool, str]:
    with _lock:
        hit = _cache.get(module)
        if hit and (hit[0] or time.monotonic() - hit[2] < FAIL_TTL):
            return hit[0], hit[1]
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        steps = STEPS.get(module, [module])
        try:
            p = subprocess.run([sys.executable, "-c", _CHILD, json.dumps(steps)], capture_output=True, text=True,
                               check=False, timeout=timeout, stdin=subprocess.DEVNULL, creationflags=flags,
                               errors="replace")
            code = p.returncode & 0xFFFFFFFF
            if p.returncode == 0:
                res = (True, f"{module} loads")
            elif code in (0xC0000005, 0xC0000409, 0xC000001D):
                res = (False, explain(module, code, p.stdout, p.stderr))
            else:
                last = (p.stderr or "").strip().splitlines()[-1:] or ["no error output"]
                res = (False, f"{module} cannot be loaded: {last[0][:300]}")
        except subprocess.TimeoutExpired:
            res = (False, f"{module} did not load within {int(timeout)} s")
        except OSError as e:
            res = (False, f"{module} check failed: {e}")
        _cache[module] = (res[0], res[1], time.monotonic())
        return res


def forget(module: str | None = None) -> None:
    """Check again at the next probe (after a fix, or when a stage is retried)."""
    with _lock:
        if module is None:
            _cache.clear()
        else:
            _cache.pop(module, None)
