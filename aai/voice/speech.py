"""Offline text-to-speech for agent replies (English and Arabic, male and female voices).

Engine: Piper (ONNX, runs on the CPU, bundles espeak-ng phoneme data and an Arabic diacritizer, so nothing is
downloaded). Voices are Piper voice files copied onto the server: ``<name>.onnx`` with ``<name>.onnx.json`` in
``models/piper``. A voice's gender is not stored in the voice file, so it comes from the ``tts.voices`` setting or
from the list of well-known Piper voice names below; unknown voices are shown without a gender.

Audio is generated on request and never stored.
"""

from __future__ import annotations

import io
import json
import threading
import wave
from pathlib import Path
from typing import Any

MAX_CHARS = 1500
KNOWN_GENDER = {  # well-known Piper voice names
    "ryan": "male", "joe": "male", "john": "male", "alan": "male", "danny": "male", "kareem": "male",
    "norman": "male", "bryce": "male", "kusal": "male", "sam": "male",
    "lessac": "female", "amy": "female", "kathleen": "female", "jenny_dioco": "female", "alba": "female",
    "cori": "female", "kristin": "female", "ljspeech": "female", "southern_english_female": "female",
}


class SpeechError(ValueError):
    pass


def engine_status() -> tuple[bool, str]:
    import importlib.util

    if importlib.util.find_spec("piper") is None:
        return False, "speech engine not installed (piper is missing)"
    from ..native_probe import probe  # native libraries are loaded in a child process first (see native_probe)

    loads, why = probe("piper")
    return (True, "Piper installed") if loads else (False, why)


class SpeechService:
    def __init__(self, cfg: dict[str, Any], home: Path) -> None:
        self.cfg = cfg or {}
        d = Path(self.cfg.get("models_dir", "models/piper"))
        self.models_dir = d if d.is_absolute() else home / d
        self._voices: dict[str, Any] = {}
        self._lock = threading.Lock()

    def voices(self) -> list[dict[str, Any]]:
        if not self.models_dir.is_dir():
            return []
        out = []
        genders = self.cfg.get("voices", {}) or {}
        for model in sorted(self.models_dir.glob("*.onnx")):
            conf = model.with_name(model.name + ".json")
            if not conf.is_file():
                continue
            try:
                c = json.loads(conf.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            lang = str((c.get("language") or {}).get("code") or c.get("espeak", {}).get("voice") or "")
            parts = model.stem.split("-")
            name = parts[1] if len(parts) > 1 else model.stem
            gender = genders.get(model.stem) or KNOWN_GENDER.get(name, "")
            out.append({"id": model.stem, "name": name, "language": lang.replace("_", "-"),
                        "lang": lang[:2].lower(), "gender": gender,
                        "sample_rate": int((c.get("audio") or {}).get("sample_rate", 22050))})
        return out

    def status(self) -> dict[str, Any]:
        ok, msg = engine_status()
        voices = self.voices() if ok else []
        if not self.cfg.get("enabled", True):
            reason = "Spoken replies are turned off in settings (tts.enabled)."
        elif not ok:
            reason = msg
        elif not voices:
            reason = f"No Piper voice found in {self.models_dir} (copy <voice>.onnx and <voice>.onnx.json there)."
        else:
            reason = "ready"
        langs = {v["lang"] for v in voices}
        return {"available": reason == "ready", "reason": reason, "engine": msg, "models_dir": str(self.models_dir),
                "voices": voices, "languages": sorted(langs)}

    def pick(self, language: str, *, voice_id: str | None = None, gender: str = "") -> dict[str, Any]:
        voices = self.voices()
        if voice_id:
            for v in voices:
                if v["id"] == voice_id and v["lang"] == language:
                    return v
        same = [v for v in voices if v["lang"] == language]
        if not same:
            raise SpeechError(f"No offline voice installed for language '{language}'")
        return next((v for v in same if gender and v["gender"] == gender), same[0])

    def _load(self, vid: str) -> Any:
        with self._lock:
            if vid not in self._voices:
                from piper import PiperVoice
                model = self.models_dir / f"{vid}.onnx"
                # download_dir points at the models folder; only Chinese voices would ever fetch extra data.
                self._voices[vid] = PiperVoice.load(model, download_dir=self.models_dir)
            return self._voices[vid]

    def synthesize(self, text: str, *, language: str, voice_id: str | None = None, gender: str = "",
                   rate: float = 1.0) -> tuple[bytes, dict[str, Any]]:
        if not self.cfg.get("enabled", True):
            raise SpeechError("Spoken replies are turned off in settings")
        text = (text or "").strip()
        if not text:
            raise SpeechError("Nothing to say")
        text = text[:MAX_CHARS]
        if language not in ("en", "ar"):
            raise SpeechError("language must be en or ar")
        ok, msg = engine_status()
        if not ok:
            raise SpeechError(msg)
        v = self.pick(language, voice_id=voice_id, gender=gender)
        from piper import SynthesisConfig
        rate = min(2.0, max(0.5, float(rate or 1.0)))
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            self._load(v["id"]).synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=1.0 / rate))
        return buf.getvalue(), v
