"""Narrated manual video: sentence chunks, slides, and a real encode with a synthetic voice."""

from __future__ import annotations

import io
import wave

import av
import numpy as np
import pytest

from aai.pipeline.manual_video import VideoError, chunks, make_video, slide_html


def test_chunks_keep_sentences_and_split_long_ones():
    assert chunks("One. Two? Three!", 8) == ["One.", "Two?", "Three!"]
    long = "word " * 200
    parts = chunks(long, 100)
    assert all(len(p) <= 101 for p in parts) and " ".join(parts).split() == long.split()
    assert chunks("الأولى. الثانية؟ الثالثة.", 1000) == ["الأولى. الثانية؟ الثالثة."]


def test_slide_is_rtl_for_arabic_and_escapes_text():
    s = slide_html(title="<b>x</b>", app_title="App", lang="ar", image=None, image_type="", points=["a<script>"],
                   index=1, total=2, theme={"primary_color": "javascript:1"})
    assert 'dir="rtl"' in s and "&lt;b&gt;" in s and "a&lt;script&gt;" in s and "#1f5fbf" in s


def _wav(seconds: float, rate: int = 16000) -> bytes:
    t = np.arange(int(seconds * rate)) / rate
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes((np.sin(2 * np.pi * 440 * t) * 8000).astype("<i2").tobytes())
    return buf.getvalue()


def _png() -> bytes:
    frame = av.VideoFrame.from_ndarray(np.full((720, 1280, 3), 200, dtype=np.uint8), format="rgb24")
    buf = io.BytesIO()
    with av.open(buf, "w", format="image2pipe") as c:
        s = c.add_stream("png")
        s.width, s.height, s.pix_fmt = 1280, 720, "rgb24"
        for p in s.encode(frame):
            c.mux(p)
        for p in s.encode(None):
            c.mux(p)
    return buf.getvalue()


def test_make_video_has_audio_video_subtitles_and_chapters(tmp_path):
    said = []

    def synthesize(text, language, rate):
        said.append((language, text))
        return _wav(0.5 + len(text) / 200), {"id": f"{language}-test"}

    sections = [{"id": "trip-create", "title": "Plan a trip", "text": "Open Trips. Press Save.", "images": []},
                {"id": "trip-search", "title": "Find trips", "text": "Enter dates.", "images": ["missing.png"]}]
    out = make_video(lang="en", title="Fleet", sections=sections, images=tmp_path, out_dir=tmp_path / "en",
                     synthesize=synthesize, render=lambda pages: [_png() for _ in pages])
    assert [c["id"] for c in out["chapters"]] == ["trip-create", "trip-search"]
    assert out["chapters"][0]["start"] == 0 and out["chapters"][1]["start"] > 1
    assert said[0] == ("en", "Plan a trip. Open Trips. Press Save.") and out["voice"] == "en-test"
    vtt = (tmp_path / "en" / "manual.vtt").read_text(encoding="utf-8")
    assert vtt.startswith("WEBVTT") and "Find trips. Enter dates." in vtt
    with av.open(str(tmp_path / "en" / out["file"])) as c:
        kinds = {s.type for s in c.streams}
        dur = float(c.duration / av.time_base)
    assert kinds == {"video", "audio"} and abs(dur - out["seconds"]) < 1.0

    with pytest.raises(VideoError, match="no sections"):
        make_video(lang="en", title="x", sections=[], images=tmp_path, out_dir=tmp_path, synthesize=synthesize,
                   render=lambda p: [])
    with pytest.raises(VideoError, match="every slide"):
        make_video(lang="en", title="x", sections=sections, images=tmp_path, out_dir=tmp_path / "x",
                   synthesize=synthesize, render=lambda p: [])
