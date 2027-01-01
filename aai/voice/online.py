"""Speech recognition and spoken answers of an online service, for computers without the offline engines.

Any service with the OpenAI-compatible addresses ``/v1/audio/transcriptions`` and ``/v1/audio/speech`` works, also one in the
own network. It is off until an administrator turns it on, its host must be one of the approved hosts of the language models
(``llm.allowed_hosts``), and it comes after the offline engines. Every use is written to the audit log: how long, never what was said.
"""

from __future__ import annotations

import io
import time
import wave
from typing import Any
from urllib.parse import urlsplit

import httpx

from .engines import SAMPLE_RATE, EngineError, SttResult

SECRET = "voice.online.api_key"  # nosec B105 - the name under which the key is kept
VOICES = ("alloy", "ash", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer")


class OnlineSpeech:
    id = "online"

    def __init__(self, settings: Any, secrets: Any, audit: Any, transport: httpx.BaseTransport | None = None) -> None:
        self.settings, self.secrets, self.audit, self.transport = settings, secrets, audit, transport

    @property
    def conf(self) -> dict[str, Any]:
        return self.settings.get("speech_online", {}) or {}

    def problem(self) -> str:
        """Why it cannot be used, or ""."""
        c = self.conf
        if not c.get("enabled"):
            return "turned off by the administrator"
        url = urlsplit(str(c.get("base_url") or ""))
        if url.scheme not in ("http", "https") or not url.hostname:
            return "no address is set"
        if url.hostname not in set(self.settings.get("llm.allowed_hosts", []) or []):
            return f"{url.hostname} is not an approved host"
        local = url.hostname in ("localhost", "127.0.0.1", "::1")
        if url.scheme == "http" and not local:
            return "the address must start with https"
        if not local and not self.secrets.get(SECRET):
            return "no API key is set"
        return ""

    def ready(self) -> bool:
        return not self.problem()

    def status(self) -> dict[str, Any]:
        why = self.problem()
        return {"id": self.id, "available": not why, "reason": why or "ready", "models": [str(self.conf.get("stt_model") or "")] if not why else []}

    def voices(self) -> list[dict[str, Any]]:
        return [{"id": f"online:{v}", "name": v, "language": lang, "lang": lang, "gender": "", "sample_rate": 24000} for lang in ("en", "ar") for v in VOICES]

    def _post(self, path: str, **kw: Any) -> httpx.Response:
        why = self.problem()
        if why:
            raise EngineError(f"The online speech service cannot be used: {why}.")
        key = self.secrets.get(SECRET)
        url = str(self.conf["base_url"]).rstrip("/").removesuffix("/v1") + path
        try:
            with httpx.Client(timeout=float(self.conf.get("timeout_seconds") or 120), transport=self.transport) as c:
                r = c.post(url, headers={"Authorization": f"Bearer {key}"} if key else {}, **kw)
        except httpx.HTTPError as e:
            raise EngineError(f"The online speech service does not answer ({type(e).__name__}).") from None
        if r.status_code >= 400:  # the answer could repeat the key: only the number is told
            raise EngineError({401: "The online speech service refuses the API key.", 429: "The limit of the online speech service is reached."}.get(
                r.status_code, f"The online speech service answered with HTTP {r.status_code}."))
        return r

    def transcribe(self, samples: Any, *, language: str | None, prompt: str | None, model: str | None) -> SttResult:
        import numpy as np
        start, buf = time.perf_counter(), io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes((np.clip(np.asarray(samples, dtype=np.float32), -1, 1) * 32767).astype("<i2").tobytes())
        name = str(self.conf.get("stt_model") or "whisper-1")
        data = {"model": name, "response_format": "json", **({"language": language} if language in ("en", "ar") else {}), **({"prompt": prompt[:800]} if prompt else {})}
        body = self._post("/v1/audio/transcriptions", data=data, files={"file": ("speech.wav", buf.getvalue(), "audio/wav")}).json()
        seconds = len(samples) / SAMPLE_RATE
        self.audit.record(actor="voice", actor_type="system", action="voice.online.transcribe", details={"seconds": round(seconds, 1), "model": name})
        return SttResult(str(body.get("text") or "").strip(), body.get("language") or language, self.id, name, seconds, time.perf_counter() - start)

    def synthesize(self, text: str, *, language: str, voice_id: str | None = None, rate: float = 1.0) -> tuple[bytes, dict[str, Any]]:
        text = (text or "").strip()[:4000]
        if not text:
            raise EngineError("Nothing to say")
        voice = str(voice_id or "").removeprefix("online:") or str(self.conf.get("voice_ar" if language == "ar" else "voice_en") or VOICES[0])
        name = str(self.conf.get("tts_model") or "tts-1")
        r = self._post("/v1/audio/speech", json={"model": name, "voice": voice, "input": text, "response_format": "wav", "speed": min(2.0, max(0.5, float(rate or 1.0)))})
        self.audit.record(actor="voice", actor_type="system", action="voice.online.speak", details={"characters": len(text), "model": name})
        return r.content, {"id": f"online:{voice}", "name": voice, "language": language, "lang": language, "gender": ""}

    def unload(self) -> None:
        pass
