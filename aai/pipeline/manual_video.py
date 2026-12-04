"""Narrated user-manual videos, made offline: one video per language (English, Arabic).

For each section of the manual (one per screen or task):

1. a slide is rendered by the installed Edge/Chromium: the section title, the screen's screenshot when the manual
   has one (``docs/aai/screenshots``), otherwise its key points; right-to-left for Arabic;
2. the section text is spoken by the offline Piper voice of that language (``models/piper``), sentence group by
   sentence group, so every subtitle cue has its real timing;
3. the slides and the narration are encoded with the bundled FFmpeg (PyAV): H.264 + AAC in MP4, which Edge plays
   offline; VP9 + Opus in WebM when H.264 is not in the FFmpeg build.

Outputs in ``out_dir``: ``manual.mp4`` (or ``manual.webm``), ``manual.vtt`` (subtitles in the same language), and
the chapter list (section id -> start second) used by the help page's "play this part" links.

Nothing is downloaded and no cloud service is used. If a voice for the language is not installed, the video is not
made and the reason says which voice to install.
"""

from __future__ import annotations

import base64
import html
import io
import math
import re
import wave
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable

import numpy as np

WIDTH, HEIGHT, FPS = 1280, 720, 2
GAP_SECONDS = 0.6
CUE_CHARS = 260
MAX_SECTIONS = 120


class VideoError(RuntimeError):
    pass


def chunks(text: str, limit: int = CUE_CHARS) -> list[str]:
    """Sentence groups of at most ``limit`` characters (a long sentence is split at commas, then words)."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?؟۔])\s+", text) if s.strip()]
    out: list[str] = []
    cur = ""
    for s in sentences:
        while len(s) > limit:
            cut = max(s.rfind("،", 0, limit), s.rfind(",", 0, limit), s.rfind(" ", 0, limit))
            cut = cut if cut > limit // 3 else limit
            out.append(s[:cut + 1].strip())
            s = s[cut + 1:].strip()
        if cur and len(cur) + 1 + len(s) > limit:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        out.append(cur)
    return out


def slide_html(*, title: str, app_title: str, lang: str, image: bytes | None, image_type: str, points: list[str],
               index: int, total: int, theme: dict[str, Any] | None = None) -> str:
    theme = theme or {}
    primary = theme.get("primary_color") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(theme.get("primary_color", ""))) \
        else "#1f5fbf"
    rtl = lang == "ar"
    if image:
        visual = f'<img src="data:{image_type};base64,{base64.b64encode(image).decode()}" alt="">'
    else:
        visual = "<ul>" + "".join(f"<li>{html.escape(p)}</li>" for p in points[:6]) + "</ul>"
    return (f'<!doctype html><html lang="{lang}" dir="{"rtl" if rtl else "ltr"}"><head><meta charset="utf-8">'
            "<style>*{box-sizing:border-box}body{margin:0;width:1280px;height:720px;background:#f4f6fa;"
            'font-family:"Segoe UI",Tahoma,Arial,sans-serif;color:#1d2433;display:flex;flex-direction:column}'
            f"header{{background:{primary};color:#fff;padding:22px 40px;font-size:34px;font-weight:600}}"
            "main{flex:1;display:flex;align-items:center;justify-content:center;padding:24px 40px;overflow:hidden}"
            "img{max-width:100%;max-height:560px;border-radius:8px;box-shadow:0 4px 18px rgba(0,0,0,.18);background:#fff}"
            "ul{font-size:28px;line-height:1.5;max-width:1100px}li{margin:6px 0}"
            "footer{display:flex;justify-content:space-between;padding:10px 40px;font-size:18px;color:#5b6475}</style>"
            f"</head><body><header>{html.escape(title)}</header><main>{visual}</main>"
            f"<footer><span>{html.escape(app_title)}</span><span>{index} / {total}</span></footer></body></html>")


def _pcm(wav_bytes: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(wav_bytes)) as w:
        if w.getsampwidth() != 2:
            raise VideoError("The voice did not return 16-bit audio")
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        if w.getnchannels() > 1:
            data = data.reshape(-1, w.getnchannels()).mean(axis=1).astype("<i2")
        return data, w.getframerate()


def _ts(sec: float) -> str:
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"


def encode(slides: list[bytes], audio: list[np.ndarray], rate: int, out_base: Path) -> tuple[Path, str]:
    """Slide i is shown while audio[i] plays. Returns (file, codec description)."""
    import av

    def has(name: str) -> bool:
        try:
            av.codec.Codec(name, "w")
            return True
        except Exception:
            return False

    if has("libx264") and has("aac"):
        path, fmt, vcodec, acodec, arate = out_base.with_suffix(".mp4"), "mp4", "libx264", "aac", rate
        vopts = {"preset": "veryfast", "crf": "26", "tune": "stillimage"}
    elif has("libvpx-vp9") and has("libopus"):
        path, fmt, vcodec, acodec, arate = out_base.with_suffix(".webm"), "webm", "libvpx-vp9", "libopus", 48000
        vopts = {"crf": "36", "b": "0", "deadline": "realtime", "cpu-used": "8"}
    else:
        raise VideoError("The bundled FFmpeg has neither H.264/AAC nor VP9/Opus encoders")
    container = av.open(str(path), "w", format=fmt)
    try:
        vs = container.add_stream(vcodec, rate=FPS, options=vopts)
        vs.width, vs.height, vs.pix_fmt = WIDTH, HEIGHT, "yuv420p"
        aus = container.add_stream(acodec, rate=arate, layout="mono")
        resampler = av.AudioResampler(format=aus.codec_context.format.name, layout="mono", rate=arate)
        vidx = 0
        apts = 0
        frame_size = aus.codec_context.frame_size or 1024
        pending = np.zeros(0, dtype="<i2")
        resampled: list[Any] = []
        for png, pcm in zip(slides, audio):
            img = next(av.open(io.BytesIO(png), format="png_pipe").decode(video=0))
            img = img.reformat(width=WIDTH, height=HEIGHT, format="yuv420p")
            frames = max(1, math.ceil(len(pcm) / rate * FPS))
            for _ in range(frames):
                f = img.reformat(format="yuv420p")
                f.pts, f.time_base = vidx, Fraction(1, FPS)
                vidx += 1
                for pkt in vs.encode(f):
                    container.mux(pkt)
            # pad the narration of this slide to the slide's exact length, so audio and slides stay in step
            pcm = np.concatenate([pcm, np.zeros(int(frames / FPS * rate) - len(pcm), dtype="<i2")]) \
                if int(frames / FPS * rate) > len(pcm) else pcm
            af = av.AudioFrame.from_ndarray(pcm.reshape(1, -1), format="s16", layout="mono")
            af.sample_rate = rate
            for r in resampler.resample(af):
                resampled.append(r.to_ndarray().reshape(-1))
        resampled_all = np.concatenate(resampled + [r.to_ndarray().reshape(-1) for r in resampler.resample(None)]) \
            if resampled else np.zeros(0)
        pending = resampled_all
        fmt_name = aus.codec_context.format.name
        for i in range(0, len(pending), frame_size):
            block = pending[i:i + frame_size]
            if len(block) < frame_size:
                block = np.concatenate([block, np.zeros(frame_size - len(block), dtype=block.dtype)])
            af = av.AudioFrame.from_ndarray(block.reshape(1, -1), format=fmt_name, layout="mono")
            af.sample_rate, af.pts, af.time_base = arate, apts, Fraction(1, arate)
            apts += frame_size
            for pkt in aus.encode(af):
                container.mux(pkt)
        for pkt in vs.encode(None):
            container.mux(pkt)
        for pkt in aus.encode(None):
            container.mux(pkt)
    finally:
        container.close()
    return path, f"{vcodec}+{acodec}"


def make_video(*, lang: str, title: str, sections: list[dict[str, Any]], images: Path, out_dir: Path,
               synthesize: Callable[..., tuple[bytes, dict[str, Any]]], render: Callable[[list[str]], list[bytes]],
               theme: dict[str, Any] | None = None, rate: float = 1.0) -> dict[str, Any]:
    """Build the narrated video of one manual. ``synthesize(text, language=, rate=)`` -> (wav, voice);
    ``render(html_pages)`` -> PNG screenshots of 1280x720 slides."""
    secs = [s for s in sections if (s.get("text") or s.get("title"))][:MAX_SECTIONS]
    if not secs:
        raise VideoError("The manual has no sections to narrate")
    pages, audio, cues, chapters = [], [], [], []
    rate_hz: int | None = None
    voice: dict[str, Any] = {}
    t = 0.0
    for i, s in enumerate(secs, 1):
        img, img_type = None, ""
        for name in s.get("images", []):
            f = images / name
            if f.is_file():
                img = f.read_bytes()
                img_type = "image/png" if name.lower().endswith(".png") else \
                    "image/webp" if name.lower().endswith(".webp") else "image/jpeg"
                break
        spoken = " ".join(x for x in [s.get("title", "").strip().rstrip(".:") + "." if s.get("title") else "",
                                      s.get("text", "")] if x).strip()
        parts = chunks(spoken)
        pages.append(slide_html(title=s.get("title") or title, app_title=title, lang=lang, image=img,
                                image_type=img_type, points=chunks(s.get("text", ""), 120), index=i, total=len(secs),
                                theme=theme))
        pcm_parts = []
        start = t
        for text in parts:
            wav, voice = synthesize(text, language=lang, rate=rate)
            pcm, r = _pcm(wav)
            if rate_hz is None:
                rate_hz = r
            elif r != rate_hz:
                raise VideoError("The voice changed sample rate within one video")
            cues.append((t, t + len(pcm) / r, text))
            t += len(pcm) / r
            pcm_parts.append(pcm)
        gap = np.zeros(int(GAP_SECONDS * (rate_hz or 22050)), dtype="<i2")
        pcm_all = np.concatenate(pcm_parts + [gap]) if pcm_parts else gap
        # the slide lasts a whole number of video frames; later cues start after that
        t = start + math.ceil(len(pcm_all) / (rate_hz or 22050) * FPS) / FPS
        audio.append(pcm_all)
        chapters.append({"id": s["id"], "title": s.get("title", ""), "start": round(start, 2)})
    slides = render(pages)
    if len(slides) != len(pages):
        raise VideoError("The browser did not render every slide")
    out_dir.mkdir(parents=True, exist_ok=True)
    path, codec = encode(slides, audio, rate_hz or 22050, out_dir / "manual")
    vtt = ["WEBVTT", ""]
    for n, (a, b, text) in enumerate(cues, 1):
        vtt += [str(n), f"{_ts(a)} --> {_ts(b)}", text, ""]
    (out_dir / "manual.vtt").write_text("\n".join(vtt), encoding="utf-8")
    return {"file": path.name, "subtitles": "manual.vtt", "chapters": chapters, "seconds": round(t, 1),
            "codec": codec, "voice": voice.get("id"), "bytes": path.stat().st_size}
