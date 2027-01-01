"""Speech engine adapters behind one interface, shared by every agent and every voice session.

The Voice Orchestrator never talks to a speech library directly; it asks the :class:`EngineHub` for an STT or TTS
engine. Each engine is loaded once per process and reused by all sessions and agents (no per-agent or per-user model
copies). Replacing an engine or a model is a configuration change: agents only know voice *profiles*.

Speech-to-text engines
    ``faster_whisper``  CTranslate2 Whisper model folders in ``models/whisper/<name>`` (existing V1.0 engine).
    ``sherpa_whisper``  Whisper exported to ONNX for sherpa-onnx, in ``models/sherpa-whisper/<name>``
                        (``<x>-encoder[.int8].onnx``, ``<x>-decoder[.int8].onnx``, ``<x>-tokens.txt``).

Text-to-speech engines
    ``piper``           Piper voices in ``models/piper`` (``<voice>.onnx`` + ``<voice>.onnx.json``), existing engine.

Nothing here downloads anything. A missing engine or model is reported with the reason, never simulated.
"""

from __future__ import annotations

import importlib.util
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

SAMPLE_RATE = 16000


class EngineError(RuntimeError):
    """An engine or model is not usable; the message says why."""


@dataclass
class SttResult:
    text: str
    language: str | None
    engine: str
    model: str
    seconds_audio: float
    seconds_compute: float
    segments: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"text": self.text, "language": self.language, "engine": self.engine, "model": self.model,
                "seconds": round(self.seconds_audio, 2), "compute_seconds": round(self.seconds_compute, 3),
                "segments": self.segments}


class SttEngine(Protocol):
    id: str

    def status(self) -> dict[str, Any]: ...

    def transcribe(self, samples: Any, *, language: str | None, prompt: str | None, model: str | None) -> SttResult: ...

    def unload(self) -> None: ...


def _module_ok(mod: str) -> tuple[bool, str]:
    if importlib.util.find_spec(mod) is None:
        return False, f"python package '{mod}' is not installed"
    try:
        from ..native_probe import probe  # loads native libraries in a child process first (crash-safe)
        return probe(mod)
    except Exception as e:  # pragma: no cover - probe itself failed
        return False, f"{mod}: {e}"


def _rel(home: Path, value: str | None, default: str) -> Path:
    p = Path(value or default)
    return p if p.is_absolute() else home / p


# ----------------------------------------------------------------------------- faster-whisper
class FasterWhisperEngine:
    id = "faster_whisper"
    MODEL_FILES = ("model.bin", "config.json", "tokenizer.json")

    def __init__(self, cfg: dict[str, Any], home: Path, service: Any = None) -> None:
        self.cfg = cfg
        self.models_dir = _rel(home, cfg.get("models_dir"), "models/whisper")
        self._model: Any = None
        self._name: str | None = None
        # The V1.0 VoiceService (POST /api/voice/transcribe) and this engine share one loaded model and one lock.
        self.service = service
        self._lock = service._lock if service is not None else threading.Lock()

    def models(self) -> list[str]:
        if not self.models_dir.is_dir():
            return []
        return sorted(p.name for p in self.models_dir.iterdir()
                      if p.is_dir() and all((p / f).is_file() for f in self.MODEL_FILES))

    def status(self) -> dict[str, Any]:
        ok, msg = _module_ok("faster_whisper")
        models = self.models()
        device = self.cfg.get("device", "cpu")
        return {"id": self.id, "installed": ok, "engine": msg, "models": models, "models_dir": str(self.models_dir),
                "device": device, "loaded": self._name,
                "available": ok and bool(models), "reason": "ready" if ok and models else
                (msg if not ok else f"no CTranslate2 Whisper model in {self.models_dir}")}

    def _load(self, name: str) -> Any:
        if self.service is not None:
            self._name = name
            return self.service._load(name)
        if self._model is not None and self._name == name:
            return self._model
        os.environ["HF_HUB_OFFLINE"] = "1"
        from .whisper_worker import IsolatedWhisperModel as WhisperModel
        self._model = WhisperModel(str(self.models_dir / name), device=self.cfg.get("device", "cpu"),
                                   compute_type=self.cfg.get("compute_type", "int8"),
                                   cpu_threads=int(self.cfg.get("cpu_threads", 0)), local_files_only=True)
        self._name = name
        return self._model

    def transcribe(self, samples: Any, *, language: str | None, prompt: str | None, model: str | None) -> SttResult:
        models = self.models()
        name = model if model in models else (self.cfg.get("model") if self.cfg.get("model") in models else
                                              (models[0] if models else None))
        if not name:
            raise EngineError(f"faster-whisper: no model in {self.models_dir}")
        t0 = time.perf_counter()
        with self._lock:
            m = self._load(name)
            segs, info = m.transcribe(samples, language=language, initial_prompt=prompt or None,
                                      beam_size=int(self.cfg.get("beam_size", 5)), vad_filter=True,
                                      condition_on_previous_text=False)
            segments = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
                         "avg_logprob": round(s.avg_logprob, 3), "no_speech_prob": round(s.no_speech_prob, 3)}
                        for s in segs]
        text = " ".join(s["text"] for s in segments).strip()
        return SttResult(text, info.language, self.id, name, len(samples) / SAMPLE_RATE, time.perf_counter() - t0,
                         segments)

    def unload(self) -> None:
        with self._lock:
            self._model, self._name = None, None
            if self.service is not None:
                self.service._model, self.service._model_name = None, None


# ----------------------------------------------------------------------------- sherpa-onnx Whisper
def _sherpa_files(d: Path) -> dict[str, Path] | None:
    """Find encoder/decoder/tokens in a sherpa-onnx Whisper folder (int8 preferred)."""
    enc = sorted(d.glob("*-encoder.int8.onnx")) or sorted(d.glob("*-encoder.onnx"))
    dec = sorted(d.glob("*-decoder.int8.onnx")) or sorted(d.glob("*-decoder.onnx"))
    tok = sorted(d.glob("*-tokens.txt"))
    if enc and dec and tok:
        return {"encoder": enc[0], "decoder": dec[0], "tokens": tok[0]}
    return None


class SherpaWhisperEngine:
    id = "sherpa_whisper"

    def __init__(self, cfg: dict[str, Any], home: Path) -> None:
        self.cfg = cfg
        self.models_dir = _rel(home, cfg.get("sherpa_models_dir"), "models/sherpa-whisper")
        self._rec: dict[tuple[str, str], Any] = {}
        self._lock = threading.Lock()

    def models(self) -> list[str]:
        if not self.models_dir.is_dir():
            return []
        return sorted(p.name for p in self.models_dir.iterdir() if p.is_dir() and _sherpa_files(p))

    def status(self) -> dict[str, Any]:
        ok, msg = _module_ok("sherpa_onnx")
        models = self.models()
        return {"id": self.id, "installed": ok, "engine": msg, "models": models, "models_dir": str(self.models_dir),
                "device": "cpu", "loaded": sorted({k[0] for k in self._rec}),
                "available": ok and bool(models), "reason": "ready" if ok and models else
                (msg if not ok else f"no sherpa-onnx Whisper model in {self.models_dir}")}

    def _load(self, name: str, language: str) -> Any:
        key = (name, language)
        if key not in self._rec:
            import sherpa_onnx
            f = _sherpa_files(self.models_dir / name)
            if not f:
                raise EngineError(f"sherpa-onnx Whisper model '{name}' is incomplete")
            self._rec[key] = sherpa_onnx.OfflineRecognizer.from_whisper(
                encoder=str(f["encoder"]), decoder=str(f["decoder"]), tokens=str(f["tokens"]),
                language=language, task="transcribe", num_threads=int(self.cfg.get("cpu_threads", 0) or os.cpu_count() or 2),
                tail_paddings=int(self.cfg.get("tail_paddings", 300)))
        return self._rec[key]

    def transcribe(self, samples: Any, *, language: str | None, prompt: str | None, model: str | None) -> SttResult:
        models = self.models()
        name = model if model in models else (self.cfg.get("sherpa_model") if self.cfg.get("sherpa_model") in models
                                              else (models[-1] if models else None))
        if not name:
            raise EngineError(f"sherpa-onnx: no Whisper model in {self.models_dir}")
        t0 = time.perf_counter()
        with self._lock:  # loading is serialised; decoding runs concurrently on the shared recogniser
            rec = self._load(name, language or "")
        st = rec.create_stream()
        st.accept_waveform(SAMPLE_RATE, samples)
        rec.decode_stream(st)
        res = st.result
        text = (res.text or "").strip()
        lang = (getattr(res, "lang", "") or "").strip("<|>") or language
        return SttResult(text, lang, self.id, name, len(samples) / SAMPLE_RATE, time.perf_counter() - t0,
                         [{"start": 0.0, "end": round(len(samples) / SAMPLE_RATE, 2), "text": text}])

    def unload(self) -> None:
        with self._lock:
            self._rec.clear()


# ----------------------------------------------------------------------------- hub
STT_ENGINES: dict[str, Callable[[dict[str, Any], Path], Any]] = {
    "faster_whisper": FasterWhisperEngine,
    "sherpa_whisper": SherpaWhisperEngine,
}


class InferenceQueue:
    """Bounded, prioritised access to a shared engine.

    Lower ``priority`` numbers go first (0 = live conversation, 1 = meeting, 2 = dictation, 5 = benchmark), FIFO
    inside a priority. ``slots`` is the number of concurrent inferences the hardware should run.
    """

    def __init__(self, slots: int) -> None:
        self.slots = max(1, int(slots))
        self._cv = threading.Condition()
        self._busy = 0
        self._waiting: list[tuple[int, int]] = []
        self._seq = 0
        self.completed = 0
        self.failed = 0

    def __call__(self, priority: int, fn: Callable[[], Any], timeout: float = 600.0) -> Any:
        with self._cv:
            self._seq += 1
            ticket = (priority, self._seq)
            self._waiting.append(ticket)
            deadline = time.monotonic() + timeout
            while self._busy >= self.slots or min(self._waiting) != ticket:
                left = deadline - time.monotonic()
                if left <= 0:
                    self._waiting.remove(ticket)
                    self._cv.notify_all()
                    raise EngineError("speech engine busy: request timed out in the queue")
                self._cv.wait(left)
            self._waiting.remove(ticket)
            self._busy += 1
        try:
            out = fn()
            self.completed += 1
            return out
        except Exception:
            self.failed += 1
            raise
        finally:
            with self._cv:
                self._busy -= 1
                self._cv.notify_all()

    def stats(self) -> dict[str, int]:
        with self._cv:
            return {"slots": self.slots, "running": self._busy, "waiting": len(self._waiting),
                    "completed": self.completed, "failed": self.failed}


class EngineHub:
    """Owns every speech engine instance in the process (one per engine, shared by all sessions)."""

    def __init__(self, cfg: dict[str, Any], home: Path, *, speech: Any = None, voice: Any = None,
                 stt_override: dict[str, Any] | None = None) -> None:
        self.cfg, self.home = cfg or {}, home
        self.speech = speech  # SpeechService (Piper)
        order = list(self.cfg.get("stt_engines") or ["faster_whisper", "sherpa_whisper"])
        self.stt: dict[str, Any] = {}
        for eid in order:
            if stt_override and eid in stt_override:
                self.stt[eid] = stt_override[eid]
            elif eid == "faster_whisper":
                self.stt[eid] = FasterWhisperEngine(self.cfg, home, service=voice)
            elif eid in STT_ENGINES:
                self.stt[eid] = STT_ENGINES[eid](self.cfg, home)
        for eid, eng in (stt_override or {}).items():
            self.stt.setdefault(eid, eng)
        self.stt_queue = InferenceQueue(int(self.cfg.get("stt_concurrency", 1)))
        self.tts_queue = InferenceQueue(int(self.cfg.get("tts_concurrency", 2)))
        self.failures: list[dict[str, Any]] = []
        self.online: Any = None  # voice/online.py: what the offline engines cannot do, when an administrator allows it
        self._status_cache: tuple[float, list[dict[str, Any]]] | None = None

    # -- status
    def stt_status(self, fresh: bool = False) -> list[dict[str, Any]]:
        if not fresh and self._status_cache and time.time() - self._status_cache[0] < 30:
            return self._status_cache[1]
        out = [e.status() for e in self.stt.values()]
        self._status_cache = (time.time(), out)
        return out

    def add_online(self, service: Any) -> None:
        """Last in the order: a recording leaves this computer only when no offline engine could do the work."""
        self.online = service
        self.stt[service.id] = service
        self._status_cache = None

    def stt_available(self) -> list[str]:
        return [s["id"] for s in self.stt_status() if s["available"]]

    def tts_status(self) -> dict[str, Any]:
        own = self.speech.status() if self.speech is not None else {"available": False, "reason": "no text-to-speech engine configured", "voices": [], "languages": []}
        if self.online is None or not self.online.ready():
            return own
        return {**own, "available": True, "reason": own["reason"] if own["available"] else "online speech service",
                "voices": [*own["voices"], *self.online.voices()], "languages": ["ar", "en"]}

    # -- operations
    def transcribe(self, samples: Any, *, language: str | None = None, prompt: str | None = None,
                   priority: int = 2, engine: str | None = None, model: str | None = None) -> SttResult:
        """Transcribe with the preferred engine; on an engine failure try the next available one (fallback)."""
        order = self.stt_available()
        if engine:
            if engine not in order:
                raise EngineError(f"speech recognition engine '{engine}' is not available")
            order = [engine] + [e for e in order if e != engine]
        if not order:
            reasons = "; ".join(f"{s['id']}: {s['reason']}" for s in self.stt_status())
            raise EngineError(f"no offline speech recognition engine is ready ({reasons})")
        errors = []
        for eid in order:
            try:
                return self.stt_queue(priority, lambda e=self.stt[eid]: e.transcribe(
                    samples, language=language, prompt=prompt, model=model if eid == (engine or order[0]) else None))
            except Exception as e:  # engine crashed or model broken: record and fall back
                errors.append(f"{eid}: {e}")
                self.failures.append({"ts": time.time(), "engine": eid, "error": str(e)[:300]})
                del self.failures[:-50]
        raise EngineError("speech recognition failed: " + " | ".join(errors))

    def synthesize(self, text: str, *, language: str, voice_id: str | None = None, gender: str = "",
                   rate: float = 1.0, priority: int = 0) -> tuple[bytes, dict[str, Any]]:
        online = self.online is not None and self.online.ready()
        if online and str(voice_id or "").startswith("online:"):
            return self.tts_queue(priority, lambda: self.online.synthesize(text, language=language, voice_id=voice_id, rate=rate))
        try:
            if self.speech is None:
                raise EngineError("no text-to-speech engine configured")
            return self.tts_queue(priority, lambda: self.speech.synthesize(text, language=language, voice_id=voice_id,
                                                                           gender=gender, rate=rate))
        except (EngineError, ValueError):
            if not online:
                raise
            return self.tts_queue(priority, lambda: self.online.synthesize(text, language=language, rate=rate))

    def warm_up(self) -> dict[str, Any]:
        """Load the preferred STT model and each language's first voice once, so the first user does not wait."""
        import numpy as np
        out: dict[str, Any] = {}
        silence = np.zeros(SAMPLE_RATE, dtype=np.float32)
        for eid in self.stt_available()[:1]:
            t0 = time.perf_counter()
            try:
                self.stt[eid].transcribe(silence, language="en", prompt=None, model=None)
                out[eid] = round(time.perf_counter() - t0, 2)
            except Exception as e:
                out[eid] = f"failed: {e}"
        st = self.tts_status()
        for lang in st.get("languages", []):
            t0 = time.perf_counter()
            try:
                self.speech.synthesize("ready" if lang == "en" else "جاهز", language=lang)
                out[f"tts_{lang}"] = round(time.perf_counter() - t0, 2)
            except Exception as e:
                out[f"tts_{lang}"] = f"failed: {e}"
        return out

    def unload(self) -> None:
        for e in self.stt.values():
            try:
                e.unload()
            except Exception:  # nosec B110 - best effort
                pass
        if self.speech is not None:
            with self.speech._lock:
                self.speech._voices.clear()
        self._status_cache = None
