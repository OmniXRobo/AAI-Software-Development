"""CPU, memory and GPU readings without third-party packages (Windows through the Win32 API, Linux through /proc).

Every function returns None for a value it cannot read, so callers show "not available" instead of a guess.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

WIN = os.name == "nt"


# --- system --------------------------------------------------------------------------------
def memory() -> dict[str, Any]:
    if WIN:
        import ctypes

        class MEMSTAT(ctypes.Structure):
            _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("avail", ctypes.c_ulonglong), ("tpage", ctypes.c_ulonglong), ("apage", ctypes.c_ulonglong),
                        ("tvirt", ctypes.c_ulonglong), ("avirt", ctypes.c_ulonglong), ("aext", ctypes.c_ulonglong)]

        st = MEMSTAT()
        st.len = ctypes.sizeof(MEMSTAT)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return {"total_mb": None, "used_mb": None}
        return {"total_mb": st.total // 2**20, "used_mb": (st.total - st.avail) // 2**20}
    try:
        info = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, v = line.split(":", 1)
            info[k] = int(v.split()[0])
        return {"total_mb": info["MemTotal"] // 1024, "used_mb": (info["MemTotal"] - info["MemAvailable"]) // 1024}
    except (OSError, KeyError, ValueError):
        return {"total_mb": None, "used_mb": None}


def _cpu_times() -> tuple[float, float] | None:
    """(busy, total) seconds since boot."""
    if WIN:
        import ctypes
        from ctypes import wintypes

        idle, kern, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
            return None
        f = lambda ft: (ft.dwHighDateTime << 32 | ft.dwLowDateTime) / 1e7
        total = f(kern) + f(user)  # kernel time includes idle time
        return total - f(idle), total
    try:
        vals = [float(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        return sum(vals) - idle, sum(vals)
    except (OSError, ValueError, IndexError):
        return None


def cpu_percent(interval: float = 0.3) -> float | None:
    a = _cpu_times()
    time.sleep(interval)
    b = _cpu_times()
    if not a or not b or b[1] <= a[1]:
        return None
    return round(100.0 * (b[0] - a[0]) / (b[1] - a[1]), 1)


# --- processes ---------------------------------------------------------------------------------
def process_info(pid: int) -> dict[str, Any] | None:
    """rss_mb, cpu_seconds and start (an opaque start-time value used to detect a reused pid); None if not running."""
    if WIN:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000 | 0x0010, False, pid)  # QUERY_LIMITED_INFORMATION | VM_READ
        if not h:
            return None
        try:
            code = wintypes.DWORD()
            if k32.GetExitCodeProcess(h, ctypes.byref(code)) and code.value != 259:  # STILL_ACTIVE
                return None
            c, e, kt, ut = (wintypes.FILETIME() for _ in range(4))
            k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut))
            f = lambda ft: ft.dwHighDateTime << 32 | ft.dwLowDateTime

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + \
                           [(n, ctypes.c_size_t) for n in ("peak_ws", "ws", "qpp", "qp", "qnpp", "qnp", "pf",
                                                           "peak_pf")]

            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            rss = pmc.ws // 2**20 if k32.K32GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb) else None
            return {"rss_mb": rss, "cpu_seconds": (f(kt) + f(ut)) / 1e7, "start": str(f(c))}
        finally:
            k32.CloseHandle(h)
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        fields = stat[stat.rindex(")") + 2:].split()
        if fields[0] == "Z":
            return None
        tick = os.sysconf("SC_CLK_TCK")
        rss = None
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                rss = int(line.split()[1]) // 1024
        return {"rss_mb": rss, "cpu_seconds": (int(fields[11]) + int(fields[12])) / tick, "start": fields[19]}
    except (OSError, ValueError, IndexError):
        return None


# --- GPU ---------------------------------------------------------------------------------------
def _nvidia(args: list[str]) -> list[list[str]] | None:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, *args, "--format=csv,noheader,nounits"], capture_output=True, text=True,
                             timeout=10, check=False, stdin=subprocess.DEVNULL,
                             creationflags=0x08000000 if WIN else 0).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return [[x.strip() for x in line.split(",")] for line in out.strip().splitlines() if line.strip()]


def gpu_memory() -> dict[str, Any]:
    rows = _nvidia(["--query-gpu=memory.used,memory.total,utilization.gpu"])
    if not rows:
        return {"available": False, "used_mb": None, "total_mb": None, "utilization_pct": None}
    try:
        return {"available": True, "used_mb": sum(int(r[0]) for r in rows), "total_mb": sum(int(r[1]) for r in rows),
                "utilization_pct": max(int(r[2]) for r in rows)}
    except (ValueError, IndexError):
        return {"available": True, "used_mb": None, "total_mb": None, "utilization_pct": None}


def gpu_memory_by_pid() -> dict[int, int]:
    rows = _nvidia(["--query-compute-apps=pid,used_memory"]) or []
    out: dict[int, int] = {}
    for r in rows:
        try:
            out[int(r[0])] = out.get(int(r[0]), 0) + int(r[1])
        except (ValueError, IndexError):
            continue
    return out


def snapshot() -> dict[str, Any]:
    return {"cpu_pct": cpu_percent(0.2), "cpu_count": os.cpu_count(), "ram": memory(), "gpu": gpu_memory(),
            "platform": sys.platform}
