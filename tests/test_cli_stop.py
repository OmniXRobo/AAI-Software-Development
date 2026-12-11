"""aai stop never ends another program named by a stale pid file (Windows reuses process ids)."""
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from aai import cli

POSIX = pytest.mark.skipif(os.name == "nt", reason="uses POSIX processes")


def _home(tmp_path):
    from aai.config import load_settings
    settings = load_settings(tmp_path / "home")
    (settings.home / "data").mkdir(parents=True, exist_ok=True)
    return settings


@POSIX
def test_stale_pid_of_another_program_is_left_alone(tmp_path, capsys):
    settings = _home(tmp_path)
    other = subprocess.Popen(["sleep", "30"])
    try:
        cli._pid_file(settings).write_text(str(other.pid))
        assert cli._is_aai_process(other.pid) is False
        assert cli.cmd_stop(SimpleNamespace(home=settings.home)) == 0
        assert other.poll() is None  # still running
        assert not cli._pid_file(settings).exists()
        assert "another program" in capsys.readouterr().out
    finally:
        other.kill()


@POSIX
def test_pid_that_no_longer_exists(tmp_path):
    settings = _home(tmp_path)
    p = subprocess.Popen(["true"])
    p.wait()
    cli._pid_file(settings).write_text(str(p.pid))
    assert cli._is_aai_process(p.pid) is None
    assert cli.cmd_stop(SimpleNamespace(home=settings.home)) == 0 and not cli._pid_file(settings).exists()


@POSIX
def test_stops_a_real_aai_server_and_removes_the_pid_file(tmp_path):
    settings = _home(tmp_path)
    proc = subprocess.Popen([sys.executable, "-m", "aai", "--home", str(settings.home), "serve"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        pid_file = cli._pid_file(settings)
        for _ in range(200):
            if pid_file.exists():
                break
            time.sleep(0.1)
        assert pid_file.exists() and int(pid_file.read_text()) == proc.pid
        assert cli._is_aai_process(proc.pid) is True
        assert cli.cmd_stop(SimpleNamespace(home=settings.home)) == 0
        proc.wait(10)
        assert not pid_file.exists()
    finally:
        if proc.poll() is None:
            proc.kill()
