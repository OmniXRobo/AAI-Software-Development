"""Offline voice components for the Prerequisite Manager, and verified offline voice resource packages.

``components()`` lists every engine, model, voice and library the voice features use, with its version, purpose,
status, hardware needs, licence (read from the model card shipped with the model, never assumed), size and an
installation note. Nothing is downloaded.

Voice resource packages carry models that are too large for the core installer. A package is a zip file with
``voice_package.json`` at its root listing every file with its SHA-256. ``import_package`` checks every file before
anything is installed, accepts only the model folders below, and installs all files or none.
"""

from __future__ import annotations

import hashlib
import importlib.metadata as md
import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

ALLOWED_ROOTS = ("models/whisper/", "models/sherpa-whisper/", "models/piper/", "models/vad/")
MANIFEST = "voice_package.json"
REQUIRED = {"faster-whisper": "1.2.1", "ctranslate2": "4.9.1", "piper-tts": "1.8.0", "onnxruntime": "1.32.0",
            "numpy": "2.5.5", "sherpa-onnx": "2.0.3"}
PURPOSE = {
    "faster-whisper": "Speech recognition engine (Whisper on CTranslate2), CPU int8 or NVIDIA GPU",
    "ctranslate2": "Inference runtime used by faster-whisper",
    "piper-tts": "Speech synthesis engine (Piper voices, ONNX, CPU); includes espeak-ng data and the Arabic diacritizer",
    "onnxruntime": "ONNX runtime used by Piper, sherpa-onnx and the Silero VAD model",
    "numpy": "Audio buffers",
    "sherpa-onnx": "Alternative speech recognition engine (Whisper exported to ONNX), CPU",
}


class PackageError(ValueError):
    pass


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _dir_size(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.is_dir() else (p.stat().st_size if p.exists() else 0)


def _version(dist: str) -> str | None:
    try:
        return md.version(dist)
    except md.PackageNotFoundError:
        return None


def _model_card(folder: Path, stem: str | None = None) -> dict[str, str]:
    """Licence and dataset as written in the MODEL_CARD that ships with a Piper voice (if any)."""
    for name in ([f"{stem}.MODEL_CARD", f"{stem}.md"] if stem else []) + ["MODEL_CARD", "MODEL_CARD.md"]:
        p = folder / name
        if p.is_file():
            text = p.read_text(encoding="utf-8", errors="replace")
            lic = re.search(r"License:\s*(.+)", text)
            url = re.search(r"URL:\s*(\S+)", text)
            return {"license": lic.group(1).strip() if lic else "not stated in model card",
                    "dataset": url.group(1).strip() if url else ""}
    return {"license": "unknown: no model card found next to the voice; check before production use", "dataset": ""}


def _rel(home: Path, v: str | None, d: str) -> Path:
    p = Path(v or d)
    return p if p.is_absolute() else home / p


def gpu_info() -> dict[str, Any]:
    """Native GPU imports can terminate Python on Windows. Probe each in a bounded child."""
    import subprocess
    import sys

    out: dict[str, Any] = {"cuda_devices_ctranslate2": None, "onnxruntime_providers": []}
    checks = (
        ("cuda_devices_ctranslate2", "cuda_error",
         "import json, ctranslate2; print(json.dumps(int(ctranslate2.get_cuda_device_count())))"),
        ("onnxruntime_providers", "onnxruntime_error",
         "import json, onnxruntime; print(json.dumps(list(onnxruntime.get_available_providers())))"),
    )
    for key, error_key, code in checks:
        try:
            proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=30, stdin=subprocess.DEVNULL,
                                  creationflags=0x08000000 if os.name == "nt" else 0)
            if proc.returncode:
                out[error_key] = (f"Probe exited {proc.returncode} (0x{proc.returncode & 0xffffffff:08X}): "
                                  + (proc.stderr.strip() or "no error output")[-400:])
                continue
            out[key] = json.loads(proc.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            out[error_key] = f"{type(exc).__name__}: {exc}"[:400]
    return out


def components(home: Path, voice_cfg: dict[str, Any], tts_cfg: dict[str, Any], *, checksums: bool = False) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for dist, req in REQUIRED.items():
        v = _version(dist)
        optional = dist == "sherpa-onnx"
        out.append({"name": dist, "kind": "library", "required_version": req, "installed_version": v,
                    "purpose": PURPOSE[dist], "optional": optional,
                    "status": "installed" if v else ("optional, not installed" if optional else "missing"),
                    "hardware": "x64 CPU with AVX2; Microsoft Visual C++ 2015-2022 runtime 14.40+ on Windows",
                    "install": "Bundled as a wheel in the Master Installer (offline). Re-run the installer to repair."})
    # speech recognition models
    wdir = _rel(home, voice_cfg.get("models_dir"), "models/whisper")
    sdir = _rel(home, voice_cfg.get("sherpa_models_dir"), "models/sherpa-whisper")
    found_stt = 0
    for engine, folder, need in (("faster_whisper", wdir, ("model.bin", "config.json", "tokenizer.json")),
                                 ("sherpa_whisper", sdir, None)):
        if folder.is_dir():
            for d in sorted(p for p in folder.iterdir() if p.is_dir()):
                files = [d / n for n in need] if need else sorted(d.glob("*.onnx")) + sorted(d.glob("*-tokens.txt"))
                ok = all(f.is_file() for f in files) and bool(files)
                found_stt += ok
                item = {"name": f"{engine}: {d.name}", "kind": "stt_model", "engine": engine, "status":
                        "installed" if ok else "incomplete", "path": str(d), "size_bytes": _dir_size(d),
                        "purpose": "Speech recognition model (English, Arabic and 97 other languages for multilingual"
                                   " Whisper models; '.en' models are English only)",
                        "license": "MIT (OpenAI Whisper model weights)",
                        "hardware": "CPU: 2+ GB RAM for small, 4+ GB for medium/turbo; GPU optional (CUDA 12)",
                        "multilingual": not d.name.endswith(".en") and "-en" not in d.name.split("whisper")[-1]}
                if checksums and ok:
                    item["sha256"] = {f.name: sha256_file(f) for f in files}
                out.append(item)
    if not found_stt:
        out.append({"name": "speech recognition model", "kind": "stt_model", "status": "missing",
                    "purpose": "Needed for dictation and conversation", "required_version": "Whisper small or better"
                    " (multilingual) for Arabic",
                    "install": f"Copy a CTranslate2 Whisper folder into {wdir} or a sherpa-onnx Whisper folder into {sdir},"
                               " or import an AAI voice resource package (Voice > Components > Import)."})
    # voices
    pdir = _rel(home, tts_cfg.get("models_dir"), "models/piper")
    from .speech import KNOWN_GENDER
    genders = tts_cfg.get("voices", {}) or {}
    cover = {("en", "male"): [], ("en", "female"): [], ("ar", "male"): [], ("ar", "female"): []}
    if pdir.is_dir():
        for m in sorted(pdir.glob("*.onnx")):
            conf = m.with_name(m.name + ".json")
            lang = ""
            if conf.is_file():
                try:
                    c = json.loads(conf.read_text(encoding="utf-8"))
                    lang = str((c.get("language") or {}).get("code") or c.get("espeak", {}).get("voice") or "")[:2]
                except ValueError:
                    pass
            parts = m.stem.split("-")
            g = genders.get(m.stem) or KNOWN_GENDER.get(parts[1] if len(parts) > 1 else m.stem, "")
            if (lang, g) in cover:
                cover[(lang, g)].append(m.stem)
            card = _model_card(pdir, m.stem)
            item = {"name": f"voice: {m.stem}", "kind": "voice", "language": lang, "gender": g or "not declared",
                    "status": "installed" if conf.is_file() else "incomplete (missing .onnx.json)",
                    "size_bytes": m.stat().st_size + (conf.stat().st_size if conf.is_file() else 0),
                    "license": card["license"], "dataset": card["dataset"], "engine": "piper",
                    "hardware": "CPU, about 100 MB RAM per loaded voice"}
            if checksums:
                item["sha256"] = sha256_file(m)
            out.append(item)
    for (lang, g), voices in cover.items():
        out.append({"name": f"{'English' if lang == 'en' else 'Arabic'} {g} voice", "kind": "voice_coverage",
                    "status": "installed" if voices else "missing", "voices": voices,
                    "purpose": "Agent voices for this language and gender",
                    "install": "" if voices else ("No public Piper voice exists for this combination at the time of"
                                                  " writing; a custom-trained Piper voice can be imported, or the"
                                                  " browser can use an offline Windows voice (e.g. Microsoft Hoda for"
                                                  " Arabic female) when the Windows speech pack is installed."
                                                  if (lang, g) == ("ar", "female") else
                                                  f"Copy a Piper voice into {pdir} or import a voice package.")})
    vad = _rel(home, voice_cfg.get("vad_model"), "models/vad/silero_vad.onnx")
    out.append({"name": "Silero VAD model", "kind": "vad_model", "status": "installed" if vad.is_file() else
                "not installed (energy detector used)", "path": str(vad), "license": "MIT (Silero VAD)",
                "purpose": "Voice activity detection on the server (more robust against noise than the energy"
                           " detector)", "size_bytes": vad.stat().st_size if vad.is_file() else 0,
                "sha256": sha256_file(vad) if checksums and vad.is_file() else None})
    g = gpu_info()
    out.append({"name": "GPU acceleration", "kind": "gpu", "status": "available" if g.get("cuda_devices_ctranslate2")
                else "not available (CPU is used)", "detail": g,
                "purpose": "Optional: faster speech recognition with faster-whisper on an NVIDIA GPU (CUDA 12, cuDNN 9)."
                           " Set voice.device to 'cuda' only when the GPU has spare VRAM next to the local LLM."})
    return out


# ----------------------------------------------------------------------------- packages
def build_package(files: dict[str, Path], out_zip: Path, *, name: str, version: str,
                  notes: dict[str, Any] | None = None) -> dict[str, Any]:
    """files: target path under the AAI home (e.g. models/piper/x.onnx) -> source file."""
    entries = []
    for target, src in sorted(files.items()):
        t = target.replace("\\", "/")
        if not t.startswith(ALLOWED_ROOTS) or ".." in Path(t).parts:
            raise PackageError(f"{t}: not an allowed voice model location")
        entries.append({"path": t, "sha256": sha256_file(src), "size": src.stat().st_size})
    manifest = {"name": name, "version": version, "format": 1, "files": entries, **(notes or {})}
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as z:
        z.writestr(MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False))
        for target, src in sorted(files.items()):
            z.write(src, target.replace("\\", "/"))
    return manifest


def import_package(zip_path: Path, home: Path) -> dict[str, Any]:
    try:
        z = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as e:
        raise PackageError(f"not a zip file: {e}") from None
    with z:
        try:
            manifest = json.loads(z.read(MANIFEST).decode("utf-8"))
        except KeyError:
            raise PackageError(f"{MANIFEST} is missing: not an AAI voice resource package") from None
        except ValueError as e:
            raise PackageError(f"{MANIFEST} is not valid JSON: {e}") from None
        listed = {e["path"]: e for e in manifest.get("files", [])}
        names = {n for n in z.namelist() if not n.endswith("/") and n != MANIFEST}
        if names != set(listed):
            raise PackageError("package contents do not match its manifest (extra or missing files)")
        for n in names:
            p = Path(n)
            if p.is_absolute() or ".." in p.parts or not n.startswith(ALLOWED_ROOTS) or "\\" in n:
                raise PackageError(f"{n}: not an allowed voice model location")
        stage = Path(tempfile.mkdtemp(prefix="aai_voice_pkg_", dir=str(home)))
        try:
            for n in sorted(names):
                dest = stage / n
                dest.parent.mkdir(parents=True, exist_ok=True)
                h = hashlib.sha256()
                with z.open(n) as src, dest.open("wb") as out:
                    for chunk in iter(lambda: src.read(1 << 20), b""):
                        h.update(chunk)
                        out.write(chunk)
                if h.hexdigest() != listed[n]["sha256"]:
                    raise PackageError(f"{n}: SHA-256 does not match the manifest; nothing was installed")
            for n in sorted(names):  # all verified: move into place
                target = home / n
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(stage / n, target)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
    return {"name": manifest.get("name"), "version": manifest.get("version"), "installed": sorted(names)}
