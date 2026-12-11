"""Offline speech-to-text for voice commands.

Audio is recorded in the browser, converted there to 16 kHz mono 16-bit PCM WAV and posted to the server.
The server transcribes it with ``faster-whisper`` using a model folder that is already on disk; nothing is
downloaded and the Hugging Face hub is forced offline. Audio is never stored: only the text is returned, and
the caller decides what to do with it (the dashboard puts it into an editable box so the person can correct it
before anything starts).
"""

from __future__ import annotations

import io
import os
import threading
import wave
from pathlib import Path
from typing import Any, Callable

MAX_AUDIO_BYTES = 20 * 1024 * 1024  # about 10 minutes of 16 kHz mono 16-bit audio
MAX_SECONDS = 600
LANGUAGES = {"auto", "en", "ar"}
MODEL_FILES = ("model.bin", "config.json", "tokenizer.json")  # tokenizer.json: else it would try the internet


class VoiceError(ValueError):
    """A problem the user can fix (bad audio, missing model)."""


def engine_status() -> tuple[bool, str]:
    import importlib.util

    if importlib.util.find_spec("faster_whisper") is None:
        return False, "speech engine not installed (faster_whisper is missing)"
    from ..native_probe import probe  # native libraries are loaded in a child process first (see native_probe)

    loads, why = probe("faster_whisper")
    return (True, "faster-whisper installed") if loads else (False, why)


def find_models(models_dir: Path) -> list[str]:
    """Model folders are CTranslate2 Whisper models (e.g. a copy of 'faster-whisper-small')."""
    if not models_dir.is_dir():
        return []
    return sorted(p.name for p in models_dir.iterdir()
                  if p.is_dir() and all((p / f).is_file() for f in MODEL_FILES))


def read_wav(data: bytes) -> tuple[Any, float]:
    """Decode a 16 kHz mono 16-bit PCM WAV into float32 samples in [-1, 1]. Returns (samples, seconds)."""
    if not data:
        raise VoiceError("no audio received")
    if len(data) > MAX_AUDIO_BYTES:
        raise VoiceError(f"recording too long (limit {MAX_SECONDS // 60} minutes)")
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            channels, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(frames)
    except (wave.Error, EOFError) as exc:
        raise VoiceError(f"audio is not a valid WAV file: {exc}") from exc
    if channels != 1 or width != 2 or rate != 16000:
        raise VoiceError(f"expected 16 kHz mono 16-bit WAV, got {rate} Hz, {channels} channel(s), {8 * width}-bit")
    import numpy as np
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    seconds = len(samples) / 16000.0
    if seconds < 0.3:
        raise VoiceError("recording is too short")
    if seconds > MAX_SECONDS:
        raise VoiceError(f"recording too long (limit {MAX_SECONDS // 60} minutes)")
    return samples, seconds


class VoiceService:
    def __init__(self, cfg: dict[str, Any], home: Path, *,
                 backend: Callable[[Any, str | None], tuple[str, str]] | None = None) -> None:
        self.cfg = cfg
        md = Path(cfg.get("models_dir") or "models/whisper")
        self.models_dir = md if md.is_absolute() else home / md
        self._backend = backend  # tests inject a backend; real use loads faster-whisper lazily
        self._model: Any = None
        self._model_name: str | None = None
        self._lock = threading.Lock()

    def selected_model(self) -> str | None:
        models = find_models(self.models_dir)
        want = self.cfg.get("model")
        if want:
            return want if want in models else None
        return models[0] if models else None

    def status(self) -> dict[str, Any]:
        if not self.cfg.get("enabled", True):
            return {"available": False, "reason": "voice input is turned off in the configuration",
                    "models_dir": str(self.models_dir), "models": []}
        models = find_models(self.models_dir)
        if self._backend is not None:
            ok, msg = True, "test backend"
        else:
            ok, msg = engine_status()
        model = self.selected_model()
        if not ok:
            reason = msg
        elif not model:
            reason = (f"no speech model found in {self.models_dir}" if not self.cfg.get("model")
                      else f"configured model '{self.cfg['model']}' not found in {self.models_dir}")
        else:
            reason = "ready"
        return {"available": ok and bool(model), "reason": reason, "model": model, "models": models,
                "models_dir": str(self.models_dir), "languages": sorted(LANGUAGES)}

    def _load(self, name: str) -> Any:
        if self._model is not None and self._model_name == name:
            return self._model
        os.environ["HF_HUB_OFFLINE"] = "1"  # never reach the internet, even by accident
        from .whisper_worker import IsolatedWhisperModel as WhisperModel
        self._model = WhisperModel(str(self.models_dir / name), device=self.cfg.get("device", "cpu"),
                                   compute_type=self.cfg.get("compute_type", "int8"),
                                   cpu_threads=int(self.cfg.get("cpu_threads", 0)), local_files_only=True)
        self._model_name = name
        return self._model

    def transcribe(self, data: bytes, language: str | None = None) -> dict[str, Any]:
        lang = (language or self.cfg.get("language") or "auto").lower()
        if lang not in LANGUAGES:
            raise VoiceError(f"language must be one of {sorted(LANGUAGES)}")
        st = self.status()
        if not st["available"]:
            raise VoiceError(f"voice input not available: {st['reason']}")
        samples, seconds = read_wav(data)
        with self._lock:  # one transcription at a time; the model is CPU/GPU heavy
            if self._backend is not None:
                text, detected = self._backend(samples, None if lang == "auto" else lang)
            else:
                model = self._load(st["model"])
                segments, info = model.transcribe(samples, language=None if lang == "auto" else lang,
                                                  beam_size=int(self.cfg.get("beam_size", 5)), vad_filter=True)
                text = " ".join(s.text.strip() for s in segments).strip()
                detected = info.language
        return {"text": text, "language": detected, "seconds": round(seconds, 1), "model": st["model"]}
