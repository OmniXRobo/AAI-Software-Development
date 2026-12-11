"""Isolate native faster-whisper inference from the AAI server."""
from __future__ import annotations
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace


class IsolatedWhisperModel:
    """WhisperModel-compatible adapter, one bounded subprocess per utterance."""
    def __init__(self, path, *, device="cpu", compute_type="int8", cpu_threads=0, local_files_only=True):
        self.options = dict(path=str(Path(path).resolve()), device=device,
                            compute_type=compute_type, cpu_threads=int(cpu_threads) or 4)

    def transcribe(self, samples, **options):
        import numpy as np
        audio = np.asarray(samples, dtype="<f4")
        if audio.ndim != 1 or len(audio) > 16000 * 600:
            raise ValueError("Invalid Whisper audio buffer")
        req = dict(model=self.options, options=options,
                   samples=base64.b64encode(audio.tobytes()).decode("ascii"))
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").is_file():
            exe = exe.with_name("python.exe")
        env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONIOENCODING="utf-8")
        try:
            proc = subprocess.run([str(exe), "-u", str(Path(__file__).resolve()), "--worker"],
                                  input=json.dumps(req).encode("utf-8"), capture_output=True,
                                  env=env, timeout=600,
                                  creationflags=0x08000000 if os.name == "nt" else 0)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Whisper worker exceeded 600 seconds; AAI remains running") from exc
        if proc.returncode:
            detail = proc.stderr.decode("utf-8", "replace").strip()[-500:]
            raise RuntimeError(f"Whisper worker exited {proc.returncode} (0x{proc.returncode & 0xffffffff:08X}): {detail}")
        try:
            result = json.loads(proc.stdout.decode("utf-8"))
            return (iter(SimpleNamespace(**s) for s in result["segments"]),
                    SimpleNamespace(language=result["language"]))
        except (ValueError, KeyError, TypeError) as exc:
            raise RuntimeError("Invalid Whisper worker response") from exc


def _worker():
    # Reserve stdout for JSON. Any native/library diagnostic belongs on stderr.
    from contextlib import redirect_stdout
    with redirect_stdout(sys.stderr):
        import numpy as np
        from faster_whisper import WhisperModel
        req = json.load(sys.stdin)
        model = dict(req["model"])
        path = model.pop("path")
        audio = np.frombuffer(base64.b64decode(req["samples"], validate=True), dtype="<f4").copy()
        engine = WhisperModel(path, local_files_only=True, **model)
        segs, info = engine.transcribe(audio, **req["options"])
        result = dict(language=info.language,
                      segments=[dict(start=s.start, end=s.end, text=s.text,
                                     avg_logprob=s.avg_logprob, no_speech_prob=s.no_speech_prob)
                                for s in segs])
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    _worker()
