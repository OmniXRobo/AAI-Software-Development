"""Voice activity detection and turn detection on the server.

The browser decides in real time when a spoken turn has ended (it has the microphone); the server checks each piece
of audio again before spending a speech-model run on it:

* ``EnergyVad`` - frame energy against an adaptive noise floor. Always available, no model, very cheap.
* ``SileroVad`` - the Silero VAD ONNX model (``models/vad/silero_vad.onnx``) on onnxruntime, used when the file is
  present. More robust against background noise.

Both return speech regions in seconds. ``TurnDetector`` applies the same end-of-utterance rule as the browser
(configurable silence, minimum speech, maximum turn length) so the two sides agree and tests can check the rule.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

RATE = 16000


@dataclass
class VadResult:
    engine: str
    speech_seconds: float
    total_seconds: float
    regions: list[tuple[float, float]]

    @property
    def has_speech(self) -> bool:
        return self.speech_seconds >= 0.25

    def as_dict(self) -> dict[str, Any]:
        return {"engine": self.engine, "speech_seconds": round(self.speech_seconds, 2),
                "total_seconds": round(self.total_seconds, 2), "regions": [(round(a, 2), round(b, 2)) for a, b in self.regions]}


def _merge(flags: list[bool], hop: float, min_gap: float = 0.3) -> list[tuple[float, float]]:
    regions: list[list[float]] = []
    for i, f in enumerate(flags):
        if not f:
            continue
        a, b = i * hop, (i + 1) * hop
        if regions and a - regions[-1][1] <= min_gap:
            regions[-1][1] = b
        else:
            regions.append([a, b])
    return [(a, b) for a, b in regions]


class EnergyVad:
    id = "energy"

    def __init__(self, threshold_db: float = 12.0, frame_ms: int = 30, floor_dbfs: float = -55.0) -> None:
        self.threshold_db, self.frame, self.floor_dbfs = threshold_db, int(RATE * frame_ms / 1000), floor_dbfs

    def detect(self, samples: np.ndarray) -> VadResult:
        n = len(samples) // self.frame
        if n == 0:
            return VadResult(self.id, 0.0, len(samples) / RATE, [])
        frames = samples[: n * self.frame].reshape(n, self.frame).astype(np.float64)
        rms = np.sqrt(np.mean(frames ** 2, axis=1)) + 1e-9
        db = 20 * np.log10(rms)
        noise = max(float(np.percentile(db, 15)), self.floor_dbfs)  # adaptive floor, never below the absolute floor
        flags = list(db > noise + self.threshold_db)
        regions = _merge(flags, self.frame / RATE)
        return VadResult(self.id, sum(b - a for a, b in regions), len(samples) / RATE, regions)


class SileroVad:
    id = "silero"

    def __init__(self, model_path: Path, threshold: float = 0.5) -> None:
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads, opts.inter_op_num_threads = 1, 1  # light work: keep it off the big cores
        self.sess = ort.InferenceSession(str(model_path), sess_options=opts, providers=["CPUExecutionProvider"])
        self.threshold = threshold
        self.inputs = {i.name for i in self.sess.get_inputs()}
        self._lock = threading.Lock()

    def detect(self, samples: np.ndarray) -> VadResult:
        win, ctx_len = 512, 64  # 512-sample windows at 16 kHz (v5 also takes a 64-sample context)
        flags = []
        x = samples.astype(np.float32)
        v5 = "state" in self.inputs
        state = np.zeros((2, 1, 128), dtype=np.float32)
        h = c = np.zeros((2, 1, 64), dtype=np.float32)  # v4 model (inputs x, h, c)
        context = np.zeros((1, ctx_len), dtype=np.float32)
        with self._lock:
            for i in range(0, len(x) - win + 1, win):
                chunk = x[i:i + win].reshape(1, -1)
                if v5:
                    inp = np.concatenate([context, chunk], axis=1)
                    out, state = self.sess.run(None, {"input": inp, "state": state,
                                                      "sr": np.array(RATE, dtype=np.int64)})
                    context = inp[:, -ctx_len:]
                else:
                    feed = {"x": chunk, "h": h, "c": c}
                    if "sr" in self.inputs:
                        feed["sr"] = np.array([RATE], dtype=np.int64)
                    out, h, c = self.sess.run(None, feed)
                flags.append(float(np.asarray(out).reshape(-1)[0]) >= self.threshold)
        regions = _merge(flags, win / RATE)
        return VadResult(self.id, sum(b - a for a, b in regions), len(x) / RATE, regions)


def make_vad(cfg: dict[str, Any], home: Path) -> Any:
    """Silero when its model file is present and loads; otherwise the energy detector."""
    p = Path(cfg.get("vad_model") or "models/vad/silero_vad.onnx")
    p = p if p.is_absolute() else home / p
    if cfg.get("vad", "auto") in ("auto", "silero") and p.is_file():
        try:
            return SileroVad(p, float(cfg.get("vad_threshold", 0.5)))
        except Exception:  # nosec B110 - fall back to the energy detector; status shows which one is used
            pass
    return EnergyVad(float(cfg.get("energy_threshold_db", 12.0)))


@dataclass
class TurnDetector:
    """End-of-utterance rule used for hands-free conversation.

    A turn ends after ``silence_ms`` of silence following at least ``min_speech_ms`` of speech, or when it reaches
    ``max_turn_seconds``. ``patience`` (0..1) lengthens the silence needed for people who pause while explaining.
    """

    silence_ms: int = 1100
    min_speech_ms: int = 350
    max_turn_seconds: int = 120
    patience: float = 0.0

    def required_silence(self) -> float:
        return self.silence_ms / 1000 * (1 + 2 * max(0.0, min(1.0, self.patience)))

    def turn_end(self, vad: VadResult) -> float | None:
        """Second at which the turn ended, or None while the person is still speaking."""
        if not vad.regions:
            return None
        speech = sum(b - a for a, b in vad.regions)
        if speech * 1000 < self.min_speech_ms:
            return None
        last_end = vad.regions[-1][1]
        if vad.total_seconds - last_end >= self.required_silence():
            return last_end
        if vad.total_seconds >= self.max_turn_seconds:
            return vad.total_seconds
        return None

    def as_dict(self) -> dict[str, Any]:
        return {"silence_ms": self.silence_ms, "min_speech_ms": self.min_speech_ms,
                "max_turn_seconds": self.max_turn_seconds, "patience": self.patience,
                "required_silence_seconds": round(self.required_silence(), 2)}
