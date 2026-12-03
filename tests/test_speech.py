"""Offline spoken replies through the real Piper engine.

No real Piper voice can be downloaded in the test environment, so the test builds a tiny ONNX model with Piper's
input/output signature. That exercises the real path (espeak-ng phonemes, Arabic diacritizer, onnxruntime, WAV)
but the sound is a test tone, not speech. Voice quality is verified only with real voice files (see
KNOWN_LIMITATIONS)."""

import io
import json
import wave

import pytest

from aai.voice.speech import SpeechError, SpeechService

onnx = pytest.importorskip("onnx")
pytest.importorskip("piper")


def tone_voice(folder, name, espeak):
    from onnx import TensorProto, helper
    from piper.phoneme_ids import DEFAULT_PHONEME_ID_MAP
    g = helper.make_graph(
        [helper.make_node("Cast", ["input"], ["f"], to=TensorProto.FLOAT),
         helper.make_node("Constant", [], ["k"], value=helper.make_tensor("k", TensorProto.FLOAT, [], [0.05])),
         helper.make_node("Mul", ["f", "k"], ["m"]), helper.make_node("Sin", ["m"], ["s"]),
         helper.make_node("Constant", [], ["shape"], value=helper.make_tensor("shape", TensorProto.INT64, [4], [1, 1, 1, -1])),
         helper.make_node("Reshape", ["s", "shape"], ["output"])],
        "tone",
        [helper.make_tensor_value_info("input", TensorProto.INT64, [1, None]),
         helper.make_tensor_value_info("input_lengths", TensorProto.INT64, [1]),
         helper.make_tensor_value_info("scales", TensorProto.FLOAT, [3])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 1, 1, None])])
    m = helper.make_model(g, opset_imports=[helper.make_opsetid("", 13)])
    m.ir_version = 8
    onnx.save(m, str(folder / f"{name}.onnx"))
    (folder / f"{name}.onnx.json").write_text(json.dumps({
        "audio": {"sample_rate": 22050}, "espeak": {"voice": espeak}, "language": {"code": espeak.replace("-", "_")},
        "num_symbols": 256, "num_speakers": 1, "phoneme_id_map": DEFAULT_PHONEME_ID_MAP}), encoding="utf-8")


def test_voices_status_and_synthesis(tmp_path):
    svc = SpeechService({"models_dir": "models/piper", "voices": {"ar_JO-custom-medium": "female"}}, tmp_path)
    st = svc.status()
    assert not st["available"] and "No Piper voice found" in st["reason"]
    d = tmp_path / "models/piper"
    d.mkdir(parents=True)
    tone_voice(d, "en_US-ryan-medium", "en-us")
    tone_voice(d, "en_US-lessac-medium", "en-us")
    tone_voice(d, "ar_JO-kareem-medium", "ar")
    tone_voice(d, "ar_JO-custom-medium", "ar")
    (d / "broken.onnx").write_bytes(b"x")  # no .onnx.json: ignored
    st = svc.status()
    assert st["available"] and st["languages"] == ["ar", "en"] and len(st["voices"]) == 4
    g = {v["id"]: v["gender"] for v in st["voices"]}
    assert g["en_US-ryan-medium"] == "male" and g["en_US-lessac-medium"] == "female"
    assert g["ar_JO-kareem-medium"] == "male" and g["ar_JO-custom-medium"] == "female"  # from settings

    audio, v = svc.synthesize("Task 12 passed verification.", language="en", gender="female")
    assert v["id"] == "en_US-lessac-medium"
    with wave.open(io.BytesIO(audio)) as w:
        assert w.getframerate() == 22050 and w.getnchannels() == 1 and w.getnframes() > 10
    slow, _ = svc.synthesize("Task 12 passed verification.", language="en", voice_id="en_US-ryan-medium", rate=0.5)
    audio_ar, v = svc.synthesize("أنجزت المهمة رقم ١٢ وتم التحقق منها.", language="ar", gender="male")
    assert v["id"] == "ar_JO-kareem-medium" and len(audio_ar) > 44 + 2 * 50  # at least 50 phoneme samples: espeak + diacritizer ran
    with pytest.raises(SpeechError):
        svc.synthesize("Bonjour", language="fr")
    with pytest.raises(SpeechError):
        svc.synthesize("   ", language="en")
    d2 = tmp_path / "x"
    with pytest.raises(SpeechError):
        SpeechService({"models_dir": str(d2)}, tmp_path).synthesize("hi", language="en")


def test_speak_api_uses_agent_identity(factory):
    from fastapi.testclient import TestClient

    from aai.web.server import create_app
    from test_api import login
    d = factory.speech.models_dir
    d.mkdir(parents=True)
    tone_voice(d, "en_US-ryan-medium", "en-us")
    tone_voice(d, "en_US-lessac-medium", "en-us")
    factory.users.create("viewer1", "View!er2026xx", roles=["viewer"])
    factory.identities.apply_example_team(actor="admin")
    with TestClient(create_app(factory, start_workers=False)) as c:
        login(c, "viewer1", "View!er2026xx")
        assert c.get("/api/voice/tts").json()["available"]
        r = c.post("/api/voice/speak", json={"text": "Hello, I am Sarah.", "language": "en",
                                             "agent_id": "business_requirements"})
        assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
        assert r.headers["x-aai-voice"] == "en_US-lessac-medium"  # Sarah is female
        r = c.post("/api/voice/speak", json={"text": "مرحبا", "language": "ar"})
        assert r.status_code == 400 and "No offline voice" in r.json()["message"]
