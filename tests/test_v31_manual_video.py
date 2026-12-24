"""v31: a missing narrated video is a warning on row 24, the help site and PDFs still fail it; the native-library
check names the real cause of a crash and is checked again after a fix; AAI's own C++ runtime is put in place without
administrator rights."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from aai import native_probe
from aai.pipeline import manual
from aai.pipeline.engine import PipelineEngine
from aai.prereq import vc_runtime


def _engine(tmp_path, cfg):
    ws = tmp_path / "ws"
    (ws / "docs/aai").mkdir(parents=True)
    (ws / "docs/aai/USER_MANUAL.md").write_text("# Manual\n", encoding="utf-8")
    done = {}

    class Stub:
        manual_video = cfg
        speech = None
        render_png = None
        pdf = None
        orch = type("O", (), {"project": staticmethod(lambda pid: {"name": "Bus Trip"})})()
        _workspace = staticmethod(lambda p: ws)
        get = staticmethod(lambda pid: {"id": pid})
        _make_package = staticmethod(lambda p: None)

        def _set_stage(self, sid, status, **kw):
            done[sid] = (status, kw)

    return Stub(), done


def _publish(pdf=True, videos=()):
    def fake(ws, **kw):
        return {"languages": ["en", "ar"], "manuals": {lg: {"sections": 62, "pdf": pdf} for lg in ("en", "ar")},
                "videos": {lg: {"seconds": 90} for lg in videos},
                "video_errors": {lg: "piper crashed while loading onnxruntime (0xC0000005)" for lg in ("en", "ar")
                                 if lg not in videos}}
    return fake


def test_missing_video_is_a_warning(tmp_path, monkeypatch):
    monkeypatch.setattr(manual, "publish", _publish())
    stub, done = _engine(tmp_path, {"required": True, "rate": 1.0})  # an aai.json saved before v31
    assert PipelineEngine._run_manual(stub, {"id": 1, "project_id": 1, "context": {}}, {"id": 24}, {}) is True
    status, kw = done[24]
    assert status == "succeeded" and "Warning: only the narrated video is missing" in kw["message"]
    assert "English: 62 sections, PDF, no video" in kw["message"] and "crashed while loading onnxruntime" in kw["message"]
    assert kw["evidence"]["warnings"] == ["No narrated video in English", "No narrated video in Arabic"]


def test_missing_pdf_or_opt_in_still_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(manual, "publish", _publish(pdf=False, videos=("en", "ar")))
    stub, done = _engine(tmp_path, {})
    assert PipelineEngine._run_manual(stub, {"id": 1, "project_id": 1, "context": {}}, {"id": 24}, {}) is False
    assert done[24][0] == "failed" and "no PDF" in done[24][1]["message"]
    monkeypatch.setattr(manual, "publish", _publish())
    stub, done = _engine(tmp_path / "b", {"fail_without_video": True})
    assert PipelineEngine._run_manual(stub, {"id": 1, "project_id": 1, "context": {}}, {"id": 24}, {}) is False
    assert done[24][0] == "failed" and "Piper voice" in done[24][1]["message"]


def test_crash_message_names_the_cause(monkeypatch):
    out = lambda info, step: "AAI-INFO " + json.dumps(info) + "\nAAI-STEP numpy\nAAI-STEP " + step + "\n"
    rt = r"C:\AAI\runtime\python\msvcp140.dll"
    no_avx = native_probe.explain("piper", 0xC000001D, out({"avx2": False, "dlls": {"msvcp140.dll": rt},
                                                          "msvcp140_version": "14.51.36231.0"}, "onnxruntime"), "")
    assert "while loading onnxruntime (0xC000001D)" in no_avx and "does not offer AVX2" in no_avx
    assert "not the cause" in no_avx and "Redistributable" not in no_avx
    old = native_probe.explain("piper", 0xC0000005, out({"avx2": True, "dlls": {
        "msvcp140.dll": r"C:\Windows\System32\msvcp140.dll"}, "msvcp140_version": "14.29.30133.0"}, "onnxruntime"), "")
    assert "older than 14.40 (msvcp140.dll 14.29.30133.0 from C:\\Windows\\System32" in old
    assert "patch installer" in old and "without administrator" in old
    fine = native_probe.explain("piper", 0xC0000005, out({"avx2": True, "dlls": {"msvcp140.dll": rt},
                                                        "msvcp140_version": "14.51.36231.0"}, "piper.espeakbridge"),
                                "Windows fatal exception: access violation")
    assert "crash is inside piper.espeakbridge itself" in fine and "AVX2 present" in fine
    assert "access violation" in fine


def test_failure_is_checked_again(monkeypatch):
    calls = []

    class R:
        returncode, stdout, stderr = 1, "", "ImportError: DLL load failed"

    def run(*a, **kw):
        calls.append(a[0])
        return R()

    native_probe.forget()
    monkeypatch.setattr(native_probe.subprocess, "run", run)
    assert native_probe.probe("piper")[0] is False and native_probe.probe("piper")[0] is False
    assert len(calls) == 1  # kept for FAIL_TTL
    native_probe.forget("piper")
    R.returncode = 0
    assert native_probe.probe("piper") == (True, "piper loads") and len(calls) == 2
    assert json.loads(calls[0][-1]) == native_probe.STEPS["piper"]
    native_probe.forget()


def test_real_child_reports_steps():
    native_probe.forget()
    ok, why = native_probe.probe("json")
    assert ok, why
    native_probe.forget()


def test_runtime_install_no_admin(tmp_path):
    src, dest = tmp_path / "src", tmp_path / "python"
    src.mkdir()
    dest.mkdir()
    for name in vc_runtime.DLLS:
        (src / name).write_bytes(b"new " + name.encode())
    (dest / "msvcp140.dll").write_bytes(b"old")
    ver = {"src": "14.51.36231.0", "old": "14.29.30133.0"}

    def version(path):
        if not path.is_file():
            return None
        return ver["src"] if path.read_bytes().startswith(b"new") else ver["old"]

    report = vc_runtime.install(src, dest, version=version)
    assert (dest / "msvcp140.dll").read_bytes() == b"new msvcp140.dll"
    assert all((dest / n).is_file() for n in vc_runtime.DLLS)
    assert any("msvcp140.dll: 14.29.30133.0 -> 14.51.36231.0" in line for line in report)
    again = vc_runtime.install(src, dest, version=version)
    assert all("already" in line for line in again), again
    # a newer copy already in place is kept
    ver["old"] = "14.60.0.0"
    (dest / "concrt140.dll").write_bytes(b"old")
    assert any("concrt140.dll: kept 14.60.0.0" in line for line in vc_runtime.install(src, dest, version=version))


@pytest.mark.skipif(os.name != "nt", reason="Windows file versions")
def test_runtime_install_real_dll(tmp_path):
    here = Path(sys.base_prefix) / "vcruntime140.dll"
    if not here.is_file():
        pytest.skip("this Python has no vcruntime140.dll next to it")
    src, dest = tmp_path / "src", tmp_path / "python"
    src.mkdir()
    dest.mkdir()
    shutil.copy2(here, src / "vcruntime140.dll")
    (dest / "vcruntime140.dll").write_bytes(b"not a dll")
    report = vc_runtime.install(src, dest)
    assert (dest / "vcruntime140.dll").read_bytes() == here.read_bytes(), report
