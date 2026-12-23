"""fix v27: on Windows every program AAI starts gets CREATE_NO_WINDOW unless the caller chose its own flags."""
import subprocess
import sys

from aai.winproc import CREATE_NO_WINDOW, hide_consoles


def test_processes_get_no_window_unless_flags_were_chosen():
    seen = []

    class FakePopen:
        def __init__(self, *args, **kwargs):
            seen.append(kwargs.get("creationflags", 0))

    assert hide_consoles(FakePopen, nt=True)
    assert not hide_consoles(FakePopen, nt=True)  # installed once
    FakePopen(["mvn", "-v"])
    FakePopen(["aai", "serve"], creationflags=0x200 | 0x8)  # the launcher's own detached start keeps its flags
    assert seen == [CREATE_NO_WINDOW, 0x208]


def test_nothing_changes_off_windows():
    class FakePopen:
        def __init__(self, *args, **kwargs):
            pass
    assert not hide_consoles(FakePopen, nt=False)


def test_output_capture_and_timeouts_still_work():
    r = subprocess.run([sys.executable, "-c", "print('out')"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.strip() == "out"
    try:
        subprocess.run([sys.executable, "-c", "import time; time.sleep(30)"], timeout=1)
    except subprocess.TimeoutExpired:
        pass
    else:
        raise AssertionError("the timeout did not stop the process")
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    p.kill()
    assert p.wait(timeout=30) is not None


def test_installed_on_windows():
    import os
    assert bool(getattr(subprocess.Popen, "_aai_no_window", False)) == (os.name == "nt")
