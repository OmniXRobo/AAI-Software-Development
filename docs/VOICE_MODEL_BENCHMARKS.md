# Voice Model Benchmarks

Measured 2026-12-05 with `aai voice-benchmark` on the **build machine**, not on the target PC or GPU server.
Raw results: `docs/verification/voice/benchmark_cloud_container_20261205.json` and `.md`.

## Hardware used

| Item | Value |
|---|---|
| CPU | Intel Xeon @ 2.10 GHz, 4 logical cores (cloud container) |
| RAM | 15.7 GB |
| GPU | none (no NVIDIA device; onnxruntime CPU provider only) |
| OS | Linux 6.18 x86_64, Python 3.13 |
| Local LLM running during the test | none |

**These numbers do not describe the target Windows 11 PC or the GPU server.** Run the same utility there (see
"Running it on your hardware") before accepting the voice configuration.

## Test audio

| File | Kind | Source |
|---|---|---|
| en_jfk.wav (11.0 s) | Recorded human speech | J. F. Kennedy, 1961 (public domain), from the whisper.cpp repository |
| en_libri_0.wav, en_libri_1.wav | Recorded human read speech | LibriSpeech test samples (CC BY 4.0), shipped with sherpa-onnx |
| en_libri_8k.wav | Same, 8 kHz telephone band | LibriSpeech (CC BY 4.0) |

Total 39.2 s of English. **No recorded Arabic human speech was available** in this environment (see
ARABIC_VOICE_BENCHMARKS.md).

## Speech recognition (sherpa-onnx Whisper, int8 ONNX, CPU)

| Model | WER | CER | Real-time factor | Process CPU (of all cores) | Load + warm-up | Peak RAM | Language ID |
|---|---|---|---|---|---|---|---|
| whisper-tiny | 0.051 | 0.013 | 0.039 | 84–93 % | 0.63 s | 880 MB | 4/4 |
| whisper-base | 0.051 | 0.013 | 0.069 | 84–95 % | 0.90 s | 1,330 MB | 4/4 |
| whisper-small | 0.030 | 0.002 | 0.217 | 97–98 % | 2.01 s | 2,929 MB | 4/4 |
| whisper-turbo (large-v3-turbo) | 0.030 | 0.002 | 0.150 | 96–98 % | 3.19 s | 4,164 MB | 4/4 |

Real-time factor 0.069 means 10 s of speech is recognised in about 0.7 s. WER on four short English clips is a
sanity check, not a statistically meaningful accuracy figure.

faster-whisper (CTranslate2) was **not measured**: its models are distributed through Hugging Face, which is not
reachable from this build environment. The utility measures it automatically when a model folder is in
`models/whisper/`.

## Concurrency on one shared model instance (16.7 s clip each)

| Model | 1 request p50 | 2 at once p50 | 4 at once p50 | Throughput at 4 (audio s per s) |
|---|---|---|---|---|
| whisper-tiny | 0.70 s | 1.07 s | 1.76 s | 36.5 |
| whisper-base | 1.22 s | 1.97 s | 3.13 s | 20.7 |
| whisper-small | 4.35 s | 6.90 s | 11.36 s | 5.8 |
| whisper-turbo | 2.62 s | 5.38 s | 9.37 s | 6.9 |

## Speech synthesis (Piper 1.8.0, medium voices, CPU)

| Voice | Language | Gender (from model card) | Load | First sentence | Real-time factor | Peak RAM |
|---|---|---|---|---|---|---|
| en_US-ryan-medium | English | male | 0.33 s | 0.23 s | 0.042 | 241 MB |
| en_US-lessac-medium | English | female | 0.32 s | 0.26 s | 0.043 | 241 MB |
| en_US-amy-medium | English | female | 0.37 s | 0.36 s | 0.048 | 291 MB |
| ar_JO-kareem-medium | Arabic | male | 0.29 s | 0.34 s | 0.048 | 284 MB |

Voice *quality* was not rated: that needs human listeners. Sample WAV files are written by the utility for that
purpose.

## Synthetic round trip (intelligibility proxy only)

Each voice spoke three status sentences; whisper-small transcribed them. English: WER 0 for all three voices.
Arabic (kareem): WER 0, 0 and 0.20 ("النهائية" heard as "النهاية"). This is **synthetic speech**; it is not speech
recognition accuracy and not a quality rating.

## End-to-end measurement in the browser

See VOICE_PERFORMANCE_REPORT.md (time from end of the user's turn to first audio ready).

## Running it on your hardware

```
aai voice-benchmark --audio-dir D:\voice-tests --out D:\voice-results --concurrency 1,2,4,8
```

`--audio-dir` holds your recordings with `manifest.json`
(`[{"file": "a.wav", "language": "ar", "reference": "...", "source": "...", "terms": ["Spring Boot"]}]`) or
`name.wav` + `name.txt` pairs named `en_...`/`ar_...`. Record real users: Gulf Arabic, Modern Standard Arabic,
English, and Arabic sentences with English technical terms. The report records the hardware it ran on. The Voice
Command Center page can also start a benchmark and shows the latest results.
