"""A command of an agent cannot take the whole computer: memory, processors, priority."""

import os
import sys

import pytest

from aai import proc
from aai.harness.policy import Policy
from aai.harness.tools import run_argv
from aai.limits import Limits

HUNGRY = "import time\nblocks = []\nfor _ in range(40):\n    blocks.append(bytearray(b'x' * 20_000_000)); time.sleep(.1)\nprint('all taken')"
supported = pytest.mark.skipif(os.name != "nt" and sys.platform != "linux", reason="limits exist for Windows and Linux")


def test_the_limits_follow_the_settings_and_the_computer(monkeypatch):
    monkeypatch.setattr("aai.limits.memory", lambda: {"total_mb": 16000})
    monkeypatch.setattr("os.cpu_count", lambda: 8)
    assert Limits.of({}) == Limits(12000, 7)
    assert Limits.of({"command_memory_mb": 3000, "command_processors": 2}) == Limits(3000, 2)
    assert Limits.of({"command_memory_mb": 1, "command_processors": 99}) == Limits(256, 8)
    monkeypatch.setattr("aai.limits.memory", lambda: {"total_mb": None})
    monkeypatch.setattr("os.cpu_count", lambda: 2)
    assert Limits.of({}) == Limits(0, 0)


@supported
def test_a_program_that_takes_too_much_memory_ends_and_says_why(tmp_path):
    (tmp_path / "hungry.py").write_text(HUNGRY)
    policy = Policy(tmp_path, set(), {"python"}, 60, 5000, limits=Limits(memory_mb=300))
    done = run_argv(policy, ["python", "hungry.py"])
    assert not done.ok and "all taken" not in done.output.split("[stderr]")[0] and "memory limit of 300 MB" in done.output
    policy.limits = Limits(memory_mb=2000)
    assert "all taken" in run_argv(policy, ["python", "hungry.py"]).output


@supported
def test_programs_that_were_started_by_the_program_count_too():
    child = "import subprocess, sys; sys.exit(subprocess.run([sys.executable, '-c', %r]).returncode)" % HUNGRY
    done = proc.run([sys.executable, "-c", child], timeout=60, limits=Limits(memory_mb=300))
    assert done.returncode and "all taken" not in done.stdout and "memory limit of 300 MB" in done.stderr


@supported
@pytest.mark.skipif((os.cpu_count() or 1) < 2, reason="needs two processors")
def test_fewer_processors_and_a_lower_priority():
    look = "import time, os, sys; time.sleep(1)\n" + ("import ctypes; from ctypes import wintypes; k = ctypes.WinDLL('kernel32'); k.GetCurrentProcess.restype = wintypes.HANDLE\n"
        "k.GetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p]; k.GetPriorityClass.argtypes = [wintypes.HANDLE]\n"
        "a, b = ctypes.c_size_t(), ctypes.c_size_t(); k.GetProcessAffinityMask(k.GetCurrentProcess(), ctypes.byref(a), ctypes.byref(b))\n"
        "print(bin(a.value).count('1'), k.GetPriorityClass(k.GetCurrentProcess()) == 0x4000)" if os.name == "nt" else "print(len(os.sched_getaffinity(0)), os.nice(0) >= 10)")
    assert proc.run([sys.executable, "-c", look], timeout=60, limits=Limits(processors=1)).stdout.split() == ["1", "True"]
