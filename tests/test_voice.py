"""Voice input: WAV validation, model discovery, offline transcription plumbing and the API.

The speech model itself is not available in the test environment (models cannot be downloaded here), so the
recognizer is a scripted backend. The real faster-whisper import is checked separately.
"""

import io
import math
import struct
import wave

import pytest
from fastapi.testclient import TestClient

from aai.voice.transcriber import VoiceError, VoiceService, engine_status, read_wav
from aai.web.server import create_app
from test_api import login


def wav(seconds=1.0, rate=16000, channels=1, width=2):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels); w.setsampwidth(width); w.setframerate(rate)
        n = int(seconds * rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 10))) * channels for i in range(n))
                      if width == 2 else b"\x00" * n * channels * width)
    return buf.getvalue()


def make_model(home, name="faster-whisper-small"):
    d = home / "models" / "whisper" / name
    d.mkdir(parents=True)
    (d / "model.bin").write_bytes(b"x")
    (d / "config.json").write_text("{}")
    (d / "tokenizer.json").write_text("{}")
    return d


def test_read_wav_validates_format():
    samples, secs = read_wav(wav(1.0))
    assert secs == pytest.approx(1.0) and samples.dtype.name == "float32" and abs(samples).max() <= 1.0
    for bad, msg in [(b"", "no audio"), (b"not a wav", "valid WAV"), (wav(1.0, rate=44100), "16 kHz"),
                     (wav(1.0, channels=2), "16 kHz mono"), (wav(0.1), "too short")]:
        with pytest.raises(VoiceError, match=msg):
            read_wav(bad)


def test_status_and_transcription_with_local_model(tmp_path):
    calls = []
    svc = VoiceService({"enabled": True}, tmp_path, backend=lambda s, lang: (calls.append(lang) or "create transport software", "en"))
    st = svc.status()
    assert not st["available"] and "no speech model found" in st["reason"]
    with pytest.raises(VoiceError, match="not available"):
        svc.transcribe(wav())
    make_model(tmp_path)
    (tmp_path / "models" / "whisper" / "incomplete").mkdir()  # missing model.bin: ignored
    st = svc.status()
    assert st["available"] and st["models"] == ["faster-whisper-small"]
    r = svc.transcribe(wav(2.0), "ar")
    assert r == {"text": "create transport software", "language": "en", "seconds": 2.0, "model": "faster-whisper-small"}
    assert calls == ["ar"]
    svc.transcribe(wav(), "auto")
    assert calls[-1] is None
    with pytest.raises(VoiceError, match="language"):
        svc.transcribe(wav(), "fr")
    assert not VoiceService({"enabled": False}, tmp_path).status()["available"]
    assert "not found" in VoiceService({"model": "large"}, tmp_path, backend=lambda s, l: ("", "")).status()["reason"]


def test_real_engine_is_installed():
    ok, msg = engine_status()
    assert ok, msg


def test_voice_api(factory, tmp_path):
    factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"], projects=["*"])
    factory.users.create("viewer", "V1ewer!OnlyPass", roles=["viewer"])
    make_model(factory.settings.home)
    factory.voice = VoiceService({}, factory.settings.home, backend=lambda s, lang: ("Build a bus booking system", "en"))
    with TestClient(create_app(factory, start_workers=False)) as c:
        login(c, "viewer", "V1ewer!OnlyPass")
        assert c.get("/api/voice/status").status_code == 403
        login(c, "admin", "Adm1n!Passw0rd")
        assert "microphone=(self)" in c.get("/api/voice/status").headers["permissions-policy"]
        assert c.get("/api/voice/status").json()["available"] is True
        r = c.post("/api/voice/transcribe?language=en", content=wav(1.5), headers={"Content-Type": "audio/wav"})
        assert r.status_code == 200 and r.json()["text"] == "Build a bus booking system"
        bad = c.post("/api/voice/transcribe", content=b"junk", headers={"Content-Type": "audio/wav"})
        assert bad.status_code == 400 and "WAV" in bad.json()["message"]
    rows = factory.db.query("SELECT details FROM audit WHERE action='voice.transcribe'")
    assert len(rows) == 1 and "bus" not in rows[0]["details"]  # the spoken text is not written to the audit log
