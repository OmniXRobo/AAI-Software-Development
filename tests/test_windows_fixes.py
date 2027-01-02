"""Fixes from the first real Windows test: bundled wheels, browser detection, C++ runtime, start-up errors,
unattended install, uninstaller, stand-up wording and follow-up answers."""

from __future__ import annotations

import sys

import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "installer"))


def test_every_dependency_is_pinned_for_the_offline_package(tmp_path):
    import build_installer as b

    req = b.pinned(ROOT / "requirements.txt")
    assert {n: v for n, v in b.pyproject_deps().items() if req.get(n) != v} == {}
    for n in ("piper-tts", "tzdata", "pathvalidate"):
        assert n in req
    # the build check reports a missing wheel
    (tmp_path / "fastapi-0.165.0-py3-none-any.whl").write_bytes(b"")
    try:
        b.check_wheels(tmp_path)
        raise AssertionError("check should fail")
    except SystemExit as e:
        assert "piper-tts==1.8.0 has no wheel" in str(e)


def test_browsers_found_in_program_files_without_path(tmp_path, monkeypatch):
    from aai import browsers
    from aai.browsers import find_browsers, launch_candidates

    # Only the folders given below count: hide the registry and PATH, which find this machine's own browsers.
    monkeypatch.setattr(browsers, "_app_path", lambda exe: None)
    monkeypatch.setattr(browsers.shutil, "which", lambda name, *a, **kw: None)

    pf, local = tmp_path / "pf", tmp_path / "local"
    edge = pf / "Microsoft" / "Edge" / "Application"
    (edge / "131.0.2903.70").mkdir(parents=True)
    (edge / "msedge.exe").write_bytes(b"")
    beta = local / "Google" / "Chrome Beta" / "Application"
    (beta / "132.0.6834.6").mkdir(parents=True)
    (beta / "chrome.exe").write_bytes(b"")
    found = find_browsers({"PROGRAMFILES": str(pf), "LOCALAPPDATA": str(local)}, windows=True)
    assert [(b["id"], b["version"]) for b in found] == [("edge", "131.0.2903.70"), ("chrome_beta", "132.0.6834.6")]
    assert launch_candidates()[-1] == {}  # bundled Chromium stays the last resort


def test_prereq_reports_browsers_and_runtime(monkeypatch):
    from aai.prereq import detector

    monkeypatch.setattr(detector, "find_browsers", lambda: [{"id": "chrome_beta", "name": "Google Chrome Beta",
                                                              "channel": "chrome-beta", "path": "C:/x/chrome.exe",
                                                              "version": "132.0"}])
    items = {i["id"]: i for i in detector.detect_all()["items"]}
    assert items["chrome"]["status"] == "installed" and items["chrome"]["name"] == "Google Chrome Beta"
    assert items["edge"]["status"] == "missing"
    assert items["vcruntime"]["status"] == "installed"  # not needed outside Windows


def test_start_failure_explains_native_crash(tmp_path):
    from aai.cli import _start_failure

    log = tmp_path / "service.log"
    log.write_text("old run\n")
    start = log.stat().st_size
    log.write_text("old run\nTraceback ...\nOSError: [WinError 1114]\n")
    text = _start_failure(-1073741819, log, start)  # 0xC0000005 as a signed exit code
    assert "0xC0000005" in text and "Visual C++" in text and "WinError 1114" in text and "old run" not in text


def test_native_probe_runs_in_a_child_process():
    from aai.native_probe import probe

    assert probe("json")[0] is True
    ok, why = probe("aai_module_that_does_not_exist")
    assert not ok and "cannot be loaded" in why


def test_password_message_says_how_long_it_is():
    from aai.security.auth import password_problems

    assert "this one has 10" in password_problems("Abcdefgh1!")[0]


def test_installer_scripts_support_unattended_install_and_full_uninstall():
    ps1 = (ROOT / "installer/scripts/install.ps1").read_text()
    assert "[string]$AdminUser" in ps1 and "IsInputRedirected" in ps1
    un = (ROOT / "installer/scripts/UNINSTALL_AAI.cmd").read_text()
    assert "GetFolderPath('Desktop')" in un and 'rmdir /s /q "%%F"' in un


def test_standup_wording_and_follow_up_questions(monkeypatch):
    from aai.standup import render
    from aai.standup.meetings import MeetingEngine

    assert "1 agent has something" in render.t("en", "open", part="morning", title="Daily stand-up", n=1)
    assert "1 piece of work is finished" in render.t("en", "close", c=1, p=0, b=0, a=0)
    assert "3 agents have" in render.t("en", "open", part="morning", title="x", n=3)

    eng = MeetingEngine.__new__(MeetingEngine)
    facts = {"completed": [], "current": [], "problems": [], "fixed": [], "waiting": [], "next": [], "tests": [],
             "tests_passed": 0, "tests_failed": 0, "files_changed": []}
    meeting = {"summary": {"facts": {"a": facts}}, "project_id": 1, "id": 1}
    monkeypatch.setattr(render, "agent_sections", lambda f, lang: [("problems", "canned problems", ["task:1"])])
    monkeypatch.setattr(eng, "_llm_answer", lambda a, q, f, lang, **kw: ("model answer", True), raising=False)
    assert eng._answer(meeting, "a", "Why did the test fail?", "en") == ("model answer", ["task:1"])
    assert eng._answer(meeting, "a", "Any problems?", "en")[0] == "canned problems"
    monkeypatch.setattr(eng, "_llm_answer", lambda a, q, f, lang, **kw: ("no model", False), raising=False)
    assert eng._answer(meeting, "a", "Why did the test fail?", "en")[0] == "canned problems"


def test_busy_port_moves_aai_to_a_free_port(tmp_path):
    import http.server
    import threading

    from aai.cli import ensure_port
    from aai.config import load_settings

    class Other(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"<html><title>Only the SkyGuard extension can use this service</title></html>"
            self.send_response(403)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Other)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    busy = srv.server_address[1]
    settings = load_settings(tmp_path)
    settings.update({"server": {"port": busy}})
    try:
        new = ensure_port(settings)
    finally:
        srv.shutdown()
    assert new != busy and load_settings(tmp_path).get("server.port") == new


def test_installer_ignores_wheels_left_by_an_older_version(tmp_path):
    """An upgrade copies wheels over an existing install folder; an older aai wheel must not stop step 7."""
    import os
    import shutil
    import subprocess

    ps1 = (ROOT / "installer/scripts/install.ps1").read_text(encoding="utf-8")
    assert "/MIR" in ps1 and 'Join-Path $Package "wheels"' in ps1
    assert "Expected exactly one AAI application wheel." not in ps1
    pwsh = os.environ.get("AAI_PWSH") or shutil.which("pwsh")
    if not pwsh:
        pytest.skip("PowerShell is not installed; static checks only")
    block = ps1[ps1.index("# Pick the application wheel"):ps1.index("# Validate existing environments")]
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    for name in ("aai_software_factory-1.0.25-py3-none-any.whl", "aai_software_factory-1.0.26-py3-none-any.whl",
                 "fastapi-0.1-py3-none-any.whl"):
        (wheels / name).write_bytes(b"")
    script = tmp_path / "step7.ps1"
    script.write_text(
        'function Fail($m){ Write-Host "FAIL $m"; exit 1 }\nfunction Warn($m){ }\n'
        f'$Version="1.0.26"; $wheelDir="{wheels}"\n{block}\nWrite-Host "SELECTED $($appWheel[0].Name)"\n',
        encoding="utf-8")
    out = subprocess.run([pwsh, "-NoProfile", "-File", str(script)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "SELECTED aai_software_factory-1.0.26-py3-none-any.whl" in out.stdout
    assert sorted(p.name for p in wheels.iterdir()) == ["aai_software_factory-1.0.26-py3-none-any.whl",
                                                        "fastapi-0.1-py3-none-any.whl"]
