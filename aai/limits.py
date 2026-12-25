"""Memory, processors and priority for the programs that agents start, so that a build cannot take the whole computer.

Windows: a job object. Memory that the program and everything it starts ask for beyond the limit is refused by Windows.
Linux: the memory of the whole group is read once a second, and the group is ended when it is above the limit.
Both: fewer processors and a lower priority. On another system nothing is limited."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .llm.procinfo import memory

WIN = os.name == "nt"
LEAST_MB = 256


@dataclass(frozen=True)
class Limits:
    memory_mb: int = 0  # 0: no limit
    processors: int = 0  # 0: all

    @classmethod
    def of(cls, harness: dict[str, Any]) -> "Limits":
        """From the settings; 0 there means: chosen by AAI (three quarters of the memory; one processor stays free for people)."""
        mb, cores = int(harness.get("command_memory_mb") or 0), int(harness.get("command_processors") or 0)
        have = os.cpu_count() or 1
        return cls(max(LEAST_MB, mb) if mb else int((memory().get("total_mb") or 0) * 0.75), min(cores, have) if cores else have - 1 if have >= 4 else 0)


class Watch:
    """The limits on one started program. ``exceeded`` says in words that the limit was reached, or is empty."""

    def __init__(self, pid: int, limits: Limits, handle: int | None = None) -> None:
        self.pid, self.limits, self.job, self.exceeded = pid, limits, None, ""
        try:
            if WIN:
                self._windows(int(handle or 0))
            elif sys.platform == "linux":
                os.setpriority(os.PRIO_PGRP, pid, 10)
                if limits.processors:
                    os.sched_setaffinity(pid, sorted(os.sched_getaffinity(0))[:limits.processors])
        except (OSError, AttributeError):  # already ended, or this system does not permit it: the program runs without limits
            pass

    def _windows(self, handle: int) -> None:
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD), ("least", ctypes.c_size_t), ("most", ctypes.c_size_t),
                        ("processes", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                        ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]

        self._extended, self._k32 = Extended, ctypes.WinDLL("kernel32", use_last_error=True)
        k32 = self._k32
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return
        info = Extended()
        info.basic.flags, info.basic.priority = 0x20, 0x4000  # JOB_OBJECT_LIMIT_PRIORITY_CLASS, below normal
        if self.limits.memory_mb:
            info.basic.flags |= 0x200  # JOB_OBJECT_LIMIT_JOB_MEMORY
            info.job_memory = self.limits.memory_mb * 2**20
        if self.limits.processors:
            info.basic.flags |= 0x10  # JOB_OBJECT_LIMIT_AFFINITY
            info.basic.affinity = (1 << min(self.limits.processors, 64)) - 1
        if k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) and k32.AssignProcessToJobObject(job, handle):
            self.job = job
        else:
            k32.CloseHandle(job)

    def _words(self) -> str:
        return (f"The command reached the memory limit of {self.limits.memory_mb} MB for commands of agents. Use less memory, for example fewer parallel workers. "
                "An administrator can change the limit: Settings, Agent harness, command_memory_mb.")

    def too_much(self) -> bool:
        """Linux: whether the program and what it started use more memory than permitted now."""
        if sys.platform != "linux" or not self.limits.memory_mb:
            return False
        page, used = os.sysconf("SC_PAGE_SIZE"), 0
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                text = stat.read_text()
                part = text[text.rindex(")") + 2:].split()
            except (OSError, ValueError):
                continue
            if int(part[2]) == self.pid:  # the group that proc.run made for this program
                used += int(part[21]) * page
        if used > self.limits.memory_mb * 2**20:
            self.exceeded = self._words()
        return bool(self.exceeded)

    def close(self, failed: bool) -> None:
        """Windows: look whether a program that failed had reached the limit, and let go of the job. Programs still running keep their limits."""
        if self.job is None:
            return
        import ctypes
        info = self._extended()
        if failed and self.limits.memory_mb and self._k32.QueryInformationJobObject(self.job, 9, ctypes.byref(info), ctypes.sizeof(info), None) \
                and info.peak_job >= self.limits.memory_mb * 2**20 * 0.95:
            self.exceeded = self._words()
        self._k32.CloseHandle(self.job)
        self.job = None
