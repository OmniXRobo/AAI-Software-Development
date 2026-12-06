"""Voice hardware benchmark utility: measures, never estimates.

    python -m aai voice-benchmark --audio-dir <folder> [--out <folder>] [--concurrency 1,2,4]

What it does, on the machine it runs on:

1. Detects the hardware: CPU model and cores, RAM, GPU and VRAM (nvidia-smi), GPU support of the speech runtimes,
   operating system, free disk, and the memory and CPU already used by running local LLM servers.
2. Speech recognition: for every installed engine and model, in a separate child process (so memory readings are
   per model): load and warm-up time, per-recording compute time, real-time factor, peak RAM, CPU use, word error
   rate (WER) and character error rate (CER) against the reference text, language detection, and glossary-term hits.
3. Speech synthesis: for every installed voice: load time, time to the first sentence, real-time factor, peak RAM,
   and sample WAV files for human listening. Optionally a *synthetic round trip* (voice -> best recogniser) as an
   intelligibility proxy. Round-trip numbers are labelled synthetic and are never counted as recognition accuracy.
4. Concurrency: N simultaneous recognitions on one shared model instance; latency p50/p95 and throughput.

Test recordings
    ``<audio-dir>/manifest.json``: a list of
    ``{"file": "a.wav", "language": "en"|"ar", "reference": "...", "source": "...", "synthetic": false,
    "terms": ["Spring Boot", ...]}``. Without a manifest, ``<name>.wav`` with ``<name>.txt`` is used and the language
    comes from a ``en_``/``ar_`` file name prefix. Record your own speakers (Gulf Arabic, mixed technical terms) for the
    acceptance decision: public read-speech samples do not represent your users.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

RATE = 16000
TTS_SENTENCES = {
    "en": ["The Development Agent has completed the trip creation module.",
           "The QA Agent is currently executing automated tests on Spring Boot and SQL Server.",
           "Final authorization is waiting for an authorized human approver."],
    "ar": ["أكمل وكيل التطوير وحدة إنشاء الرحلات.",
           "يقوم وكيل الجودة حالياً بتنفيذ الاختبارات الآلية.",
           "الموافقة النهائية بانتظار شخص مخول."],
}


# ----------------------------------------------------------------------------- hardware
def _cpu_model() -> str:
    if sys.platform.startswith("linux"):
        try:
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
        except OSError:
            pass
    if os.name == "nt":
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
        except OSError:
            pass
    return platform.processor() or "unknown"


def _physical_cores() -> int | None:
    if sys.platform.startswith("linux"):
        try:
            pairs = set()
            phys = core = None
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.startswith("physical id"):
                    phys = line.split(":")[1].strip()
                elif line.startswith("core id"):
                    core = line.split(":")[1].strip()
                    pairs.add((phys, core))
            return len(pairs) or None
        except OSError:
            return None
    return None


def peak_rss_mb() -> float | None:
    if sys.platform.startswith("linux"):
        try:
            for line in Path("/proc/self/status").read_text().splitlines():
                if line.startswith("VmHWM:"):
                    return round(int(line.split()[1]) / 1024, 1)
        except OSError:
            return None
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + \
                           [(n, ctypes.c_size_t) for n in ("peak_ws", "ws", "qpp", "qp", "qnpp", "qnp", "pf", "peak_pf")]
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            h = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.kernel32.K32GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
                return round(pmc.peak_ws / 2**20, 1)
        except Exception:
            return None
    return None


def _cpu_seconds() -> float:
    t = os.times()
    return t.user + t.system


def detect_hardware(home: Path | None = None) -> dict[str, Any]:
    from ..llm import procinfo
    from .components import gpu_info
    mem = procinfo.memory()
    gpus = []
    rows = procinfo._nvidia(["--query-gpu=name,memory.total,memory.used,driver_version"]) or []
    for r in rows:
        if len(r) >= 4:
            gpus.append({"name": r[0], "vram_total_mb": r[1], "vram_used_mb": r[2], "driver": r[3]})
    try:
        free = shutil.disk_usage(str(home or ".")).free
    except OSError:
        free = None
    llm_procs = []
    try:  # memory and CPU already used by local LLM servers (Ollama, llama.cpp, vLLM) on this machine
        names = re.compile(r"ollama|llama-server|llama_cpp|vllm|lmstudio", re.I)
        if sys.platform.startswith("linux"):
            for d in Path("/proc").iterdir():
                if d.name.isdigit():
                    try:
                        cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
                    except OSError:
                        continue
                    if names.search(cmd):
                        info = procinfo.process_info(int(d.name)) or {}
                        llm_procs.append({"pid": int(d.name), "cmd": cmd[:120], "rss_mb": info.get("rss_mb")})
        elif os.name == "nt":
            out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=15,
                                 check=False, creationflags=0x08000000).stdout
            for line in out.splitlines():
                parts = [p.strip('"') for p in line.split('","')]
                if parts and names.search(parts[0]):
                    llm_procs.append({"name": parts[0], "pid": parts[1] if len(parts) > 1 else None,
                                      "memory": parts[4] if len(parts) > 4 else None})
    except Exception as e:  # pragma: no cover
        llm_procs.append({"error": str(e)[:200]})
    hw = {"cpu_model": _cpu_model(), "logical_cores": os.cpu_count(), "physical_cores": _physical_cores(),
          "ram_total_mb": mem.get("total_mb"), "ram_used_mb": mem.get("used_mb"), "gpus": gpus,
          "gpu_runtime": gpu_info(), "os": f"{platform.system()} {platform.release()} ({platform.version()[:60]})",
          "machine": platform.machine(), "python": platform.python_version(),
          "disk_free_gb": round(free / 2**30, 1) if free else None, "local_llm_processes": llm_procs,
          "nvidia_driver": gpus[0]["driver"] if gpus else None}
    hw["summary"] = (f"{hw['cpu_model']}, {hw['logical_cores']} logical cores, "
                     f"{round((hw['ram_total_mb'] or 0) / 1024, 1)} GB RAM, "
                     + (", ".join(f"{g['name']} {g['vram_total_mb']} MB" for g in gpus) if gpus else "no NVIDIA GPU")
                     + f", {hw['os']}")
    return hw


# ----------------------------------------------------------------------------- text metrics
_AR_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")


def normalize(text: str, lang: str) -> list[str]:
    t = text.lower()
    if lang == "ar" or re.search(r"[؀-ۿ]", t):
        t = _AR_DIACRITICS.sub("", t)
        t = re.sub("[إأآٱ]", "ا", t).replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
        t = t.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    t = re.sub(r"[^\w\s]", " ", t)
    return t.split()


def _lev(a: list[Any], b: list[Any]) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, y in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y))
        prev = cur
    return prev[-1]


def wer(ref: str, hyp: str, lang: str = "en") -> float:
    r, h = normalize(ref, lang), normalize(hyp, lang)
    return round(_lev(r, h) / max(1, len(r)), 4)


def cer(ref: str, hyp: str, lang: str = "en") -> float:
    r, h = "".join(normalize(ref, lang)), "".join(normalize(hyp, lang))
    return round(_lev(list(r), list(h)) / max(1, len(r)), 4)


def term_hits(terms: list[str], hyp: str) -> dict[str, Any]:
    low = " ".join(normalize(hyp, "en"))
    found = [t for t in terms if " ".join(normalize(t, "en")) in low]
    return {"expected": len(terms), "found": len(found), "missing": [t for t in terms if t not in found]}


# ----------------------------------------------------------------------------- audio
def load_audio(path: Path) -> np.ndarray:
    """PCM WAV (any rate, mono or stereo, 16-bit) -> 16 kHz mono float32 (linear resampling)."""
    with wave.open(str(path), "rb") as w:
        ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if width != 2:
        raise ValueError(f"{path.name}: only 16-bit PCM WAV is supported")
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if rate != RATE:
        t_old = np.arange(len(x)) / rate
        t_new = np.arange(int(len(x) * RATE / rate)) / RATE
        x = np.interp(t_new, t_old, x).astype(np.float32)
    return x


def load_cases(audio_dir: Path) -> list[dict[str, Any]]:
    if not audio_dir.is_dir():
        return []
    man = audio_dir / "manifest.json"
    if man.is_file():
        cases = json.loads(man.read_text(encoding="utf-8"))
    else:
        cases = []
        for w in sorted(audio_dir.glob("*.wav")):
            ref = w.with_suffix(".txt")
            if ref.is_file():
                lang = "ar" if w.name.startswith("ar_") else "en"
                cases.append({"file": w.name, "language": lang, "reference": ref.read_text(encoding="utf-8").strip(),
                              "source": "unspecified", "synthetic": False})
    for c in cases:
        c["path"] = str(audio_dir / c["file"])
    return [c for c in cases if Path(c["path"]).is_file()]


# ----------------------------------------------------------------------------- child processes
def _child(argv: list[str], timeout: float = 3600) -> dict[str, Any]:
    p = subprocess.run([sys.executable, "-m", "aai.voice.benchmark", *argv], capture_output=True, text=True,
                       timeout=timeout, check=False, cwd=str(Path(__file__).resolve().parents[2]),
                       creationflags=0x08000000 if os.name == "nt" else 0, encoding="utf-8", errors="replace")
    for line in reversed(p.stdout.strip().splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    return {"error": f"child exited {p.returncode}: {(p.stderr or '').strip()[-800:]}"}


def _stt_child(home: Path, cfg: dict[str, Any], engine: str, model: str, cases: list[dict[str, Any]],
               detect: bool, concurrency: list[int]) -> dict[str, Any]:
    from .engines import STT_ENGINES, InferenceQueue
    eng = STT_ENGINES[engine](cfg, home)
    base_rss = peak_rss_mb()
    t0 = time.perf_counter()
    eng.transcribe(np.zeros(RATE, dtype=np.float32), language="en", prompt=None, model=model)
    load_s = time.perf_counter() - t0
    out_cases = []
    cores = os.cpu_count() or 1
    for c in cases:
        x = load_audio(Path(c["path"]))
        c0, w0 = _cpu_seconds(), time.perf_counter()
        res = eng.transcribe(x, language=c["language"], prompt=None, model=model)
        wall = time.perf_counter() - w0
        cpu = _cpu_seconds() - c0
        row = {"file": c["file"], "language": c["language"], "source": c.get("source"), "synthetic": c.get("synthetic",
                                                                                                         False),
               "audio_seconds": round(len(x) / RATE, 2), "compute_seconds": round(wall, 3),
               "rtf": round(wall / max(0.01, len(x) / RATE), 3), "cpu_util_pct": round(100 * cpu / wall / cores, 1),
               "wer": wer(c["reference"], res.text, c["language"]), "cer": cer(c["reference"], res.text, c["language"]),
               "hypothesis": res.text, "reference": c["reference"]}
        if c.get("terms"):
            row["terms"] = term_hits(c["terms"], res.text)
        if detect:
            d = eng.transcribe(x, language=None, prompt=None, model=model)
            row["detected_language"] = d.language
            row["language_detected_correctly"] = (d.language or "")[:2] == c["language"]
        out_cases.append(row)
    conc = []
    if concurrency and cases:
        longest = max(cases, key=lambda c: Path(c["path"]).stat().st_size)
        x = load_audio(Path(longest["path"]))
        for n in concurrency:
            q = InferenceQueue(n)
            lat: list[float] = []

            def one() -> None:
                s = time.perf_counter()
                q(0, lambda: eng.transcribe(x, language=longest["language"], prompt=None, model=model))
                lat.append(time.perf_counter() - s)
            w0 = time.perf_counter()
            ths = [threading.Thread(target=one) for _ in range(n)]
            for t in ths:
                t.start()
            for t in ths:
                t.join()
            wall = time.perf_counter() - w0
            lat.sort()
            conc.append({"concurrent_requests": n, "audio_seconds_each": round(len(x) / RATE, 2),
                         "latency_p50": round(statistics.median(lat), 3),
                         "latency_p95": round(lat[min(len(lat) - 1, int(0.95 * len(lat)))], 3),
                         "wall_seconds": round(wall, 3),
                         "throughput_audio_s_per_s": round(n * len(x) / RATE / wall, 2)})
    return {"engine": engine, "model": model, "load_and_warmup_seconds": round(load_s, 3),
            "peak_rss_mb": peak_rss_mb(), "rss_before_load_mb": base_rss, "cases": out_cases, "concurrency": conc}


def _tts_child(home: Path, tts_cfg: dict[str, Any], voice_id: str, lang: str, out_dir: Path) -> dict[str, Any]:
    from .speech import SpeechService
    svc = SpeechService(tts_cfg, home)
    t0 = time.perf_counter()
    svc._load(voice_id)
    load_s = time.perf_counter() - t0
    rows = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, s in enumerate(TTS_SENTENCES[lang]):
        c0, w0 = _cpu_seconds(), time.perf_counter()
        audio, v = svc.synthesize(s, language=lang, voice_id=voice_id)
        wall = time.perf_counter() - w0
        cpu = _cpu_seconds() - c0
        with wave.open(__import__("io").BytesIO(audio), "rb") as w:
            secs = w.getnframes() / w.getframerate()
        sample = out_dir / f"{voice_id}_{i + 1}.wav"
        sample.write_bytes(audio)
        rows.append({"text": s, "synth_seconds": round(wall, 3), "audio_seconds": round(secs, 2),
                     "rtf": round(wall / max(0.01, secs), 3),
                     "cpu_util_pct": round(100 * cpu / wall / (os.cpu_count() or 1), 1), "sample": str(sample)})
    return {"voice": voice_id, "language": lang, "load_seconds": round(load_s, 3),
            "first_sentence_seconds": rows[0]["synth_seconds"] if rows else None, "sentences": rows,
            "peak_rss_mb": peak_rss_mb()}


# ----------------------------------------------------------------------------- orchestration
def run(home: Path, voice_cfg: dict[str, Any], tts_cfg: dict[str, Any], *, audio_dir: Path, out_dir: Path,
        concurrency: list[int] | None = None, stt_models: list[str] | None = None, detect: bool = True,
        round_trip: bool = True) -> dict[str, Any]:
    from .engines import EngineHub
    from .speech import SpeechService
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    report: dict[str, Any] = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                              "hardware": detect_hardware(home), "audio_dir": str(audio_dir), "stt": [], "tts": [],
                              "round_trip": [], "notes": []}
    cases = load_cases(audio_dir)
    report["cases"] = [{k: c.get(k) for k in ("file", "language", "source", "synthetic", "reference")} for c in cases]
    if not cases:
        report["notes"].append(f"No test recordings in {audio_dir}: recognition accuracy was not measured.")
    hub = EngineHub(voice_cfg, home, speech=SpeechService(tts_cfg, home))
    for st in hub.stt_status(fresh=True):
        if not st["available"]:
            report["notes"].append(f"STT engine {st['id']} not measured: {st['reason']}")
            continue
        for m in st["models"]:
            if stt_models and m not in stt_models:
                continue
            arg = json.dumps({"home": str(home), "cfg": voice_cfg, "engine": st["id"], "model": m,
                              "cases": cases, "detect": detect, "concurrency": concurrency or []})
            res = _child(["stt-child", arg])
            report["stt"].append(res)
    tts = hub.tts_status()
    if not tts.get("available"):
        report["notes"].append(f"TTS not measured: {tts.get('reason')}")
    for v in tts.get("voices", []):
        arg = json.dumps({"home": str(home), "cfg": tts_cfg, "voice": v["id"], "lang": v["lang"],
                          "out": str(out_dir / f"samples_{stamp}")})
        res = _child(["tts-child", arg])
        res["gender"] = v.get("gender") or "not declared"
        report["tts"].append(res)
    # synthetic round trip: intelligibility proxy only
    good = [s for s in report["stt"] if not s.get("error")]
    if round_trip and good and report["tts"]:
        best = min(good, key=lambda s: statistics.mean([c["wer"] for c in s["cases"]]) if s["cases"] else 9)
        rt_cases = []
        for t in report["tts"]:
            for s in t.get("sentences", []):
                rt_cases.append({"file": s["sample"], "path": s["sample"], "language": t["language"],
                                 "reference": s["text"], "source": f"synthetic: Piper voice {t['voice']}",
                                 "synthetic": True, "voice": t["voice"]})
        if rt_cases:
            arg = json.dumps({"home": str(home), "cfg": voice_cfg, "engine": best["engine"], "model": best["model"],
                              "cases": rt_cases, "detect": False, "concurrency": []})
            res = _child(["stt-child", arg])
            for c, rc in zip(res.get("cases", []), rt_cases):
                c["voice"] = rc["voice"]
            report["round_trip"] = {"recogniser": f"{best['engine']}:{best['model']}", "cases": res.get("cases", []),
                                    "error": res.get("error"),
                                    "label": "SYNTHETIC speech (TTS output). Intelligibility proxy only; not speech"
                                             " recognition accuracy and not a voice quality rating."}
    report["concurrency"] = [{"engine": s["engine"], "model": s["model"], **c} for s in good
                             for c in s.get("concurrency", [])]
    report["summary"] = summarise(report)
    jp = out_dir / f"voice_benchmark_{stamp}.json"
    jp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / f"voice_benchmark_{stamp}.md").write_text(to_markdown(report), encoding="utf-8")
    report["files"] = [str(jp), str(jp.with_suffix(".md"))]
    return report


def summarise(r: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for s in r.get("stt", []):
        if s.get("error"):
            out.append({"engine": s.get("engine"), "model": s.get("model"), "error": s["error"]})
            continue
        by: dict[tuple[str, bool], list[dict[str, Any]]] = {}
        for c in s["cases"]:
            by.setdefault((c["language"], c["synthetic"]), []).append(c)
        for (lang, syn), cs in sorted(by.items()):
            out.append({"engine": s["engine"], "model": s["model"], "language": lang, "synthetic": syn,
                        "recordings": len(cs), "audio_seconds": round(sum(c["audio_seconds"] for c in cs), 1),
                        "wer": round(_wavg(cs, "wer"), 4), "cer": round(_wavg(cs, "cer"), 4),
                        "rtf": round(sum(c["compute_seconds"] for c in cs) / max(0.01, sum(c["audio_seconds"] for c in cs)), 3),
                        "language_id_correct": sum(1 for c in cs if c.get("language_detected_correctly")),
                        "load_seconds": s["load_and_warmup_seconds"], "peak_rss_mb": s["peak_rss_mb"]})
    return out


def _wavg(cs: list[dict[str, Any]], key: str) -> float:
    w = sum(len(normalize(c["reference"], c["language"])) for c in cs) or 1
    return sum(c[key] * len(normalize(c["reference"], c["language"])) for c in cs) / w


def to_markdown(r: dict[str, Any]) -> str:
    hw = r["hardware"]
    L = [f"# Voice benchmark {r['generated_at']}", "", f"Hardware: {hw['summary']}", "",
         f"GPU runtime: {json.dumps(hw.get('gpu_runtime'))}", ""]
    L += ["## Speech recognition (per model, per language)", "",
          "| Engine | Model | Lang | Synthetic | Recordings | Audio s | WER | CER | RTF | Lang-ID ok | Load s | Peak RAM MB |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in r.get("summary", []):
        if s.get("error"):
            L.append(f"| {s['engine']} | {s['model']} | error: {s['error'][:80]} |||||||||")
            continue
        L.append(f"| {s['engine']} | {s['model']} | {s['language']} | {'yes' if s['synthetic'] else 'no'} | "
                 f"{s['recordings']} | {s['audio_seconds']} | {s['wer']:.3f} | {s['cer']:.3f} | {s['rtf']} | "
                 f"{s['language_id_correct']}/{s['recordings']} | {s['load_seconds']} | {s['peak_rss_mb']} |")
    L += ["", "## Speech synthesis", "", "| Voice | Lang | Gender (declared) | Load s | First sentence s | Mean RTF | Peak RAM MB |",
          "|---|---|---|---|---|---|---|"]
    for t in r.get("tts", []):
        if t.get("error"):
            L.append(f"| {t.get('voice')} | error: {t['error'][:80]} ||||||")
            continue
        rtf = statistics.mean([s["rtf"] for s in t["sentences"]]) if t["sentences"] else 0
        L.append(f"| {t['voice']} | {t['language']} | {t.get('gender')} | {t['load_seconds']} | "
                 f"{t['first_sentence_seconds']} | {rtf:.3f} | {t['peak_rss_mb']} |")
    rt = r.get("round_trip") or {}
    if rt:
        L += ["", f"## Synthetic round trip ({rt.get('recogniser')})", "", rt.get("label", ""), "",
              "| Voice | Lang | WER | CER | Text heard |", "|---|---|---|---|---|"]
        for c in rt.get("cases", []):
            L.append(f"| {c.get('voice')} | {c['language']} | {c['wer']:.3f} | {c['cer']:.3f} | {c['hypothesis'][:90]} |")
    if r.get("concurrency"):
        L += ["", "## Concurrency (one shared model instance)", "",
              "| Engine | Model | Concurrent | Audio s each | p50 s | p95 s | Throughput audio-s/s |", "|---|---|---|---|---|---|---|"]
        for c in r["concurrency"]:
            L.append(f"| {c['engine']} | {c['model']} | {c['concurrent_requests']} | {c['audio_seconds_each']} | "
                     f"{c['latency_p50']} | {c['latency_p95']} | {c['throughput_audio_s_per_s']} |")
    if r.get("notes"):
        L += ["", "## Notes", ""] + [f"- {n}" for n in r["notes"]]
    L += ["", "## Recordings", ""] + [f"- {c['file']} ({c['language']}, {'synthetic' if c.get('synthetic') else 'recorded'}):"
                                      f" {c.get('source')}" for c in r.get("cases", [])]
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("stt-child", "tts-child"):
        a = json.loads(argv[1])
        try:
            if argv[0] == "stt-child":
                res = _stt_child(Path(a["home"]), a["cfg"], a["engine"], a["model"], a["cases"], a["detect"],
                                 a["concurrency"])
            else:
                res = _tts_child(Path(a["home"]), a["cfg"], a["voice"], a["lang"], Path(a["out"]))
        except Exception as e:
            res = {"error": f"{type(e).__name__}: {e}", "engine": a.get("engine"), "model": a.get("model"),
                   "voice": a.get("voice")}
        print(json.dumps(res, ensure_ascii=False))
        return 0
    ap = argparse.ArgumentParser(prog="aai voice-benchmark")
    ap.add_argument("--home", default=None)
    ap.add_argument("--audio-dir", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--concurrency", default="1,2,4")
    ap.add_argument("--models", default="", help="comma-separated STT model folder names (default: all)")
    ap.add_argument("--no-detect", action="store_true")
    ap.add_argument("--no-round-trip", action="store_true")
    ns = ap.parse_args(argv)
    from ..config import load_settings
    s = load_settings(Path(ns.home) if ns.home else None)
    audio = Path(ns.audio_dir) if ns.audio_dir else s.home / "voice_benchmarks" / "audio"
    out = Path(ns.out) if ns.out else s.home / "voice_benchmarks"
    conc = [int(x) for x in ns.concurrency.split(",") if x.strip()]
    r = run(s.home, s.data.get("voice", {}), s.data.get("tts", {}), audio_dir=audio, out_dir=out, concurrency=conc,
            stt_models=[m for m in ns.models.split(",") if m] or None, detect=not ns.no_detect,
            round_trip=not ns.no_round_trip)
    print(to_markdown(r))
    print("Saved:", ", ".join(r["files"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
