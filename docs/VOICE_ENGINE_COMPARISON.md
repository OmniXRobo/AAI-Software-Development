# Voice Engine Comparison and Recommendation

Status: 2026-12-05. Measurements are from the build machine (4-core Xeon container, no GPU); see
VOICE_MODEL_BENCHMARKS.md. The recommendation must be confirmed on the target hardware with `aai voice-benchmark`.

## Evaluated

| Area | Candidate | Evaluated how | Result |
|---|---|---|---|
| Speech to text | faster-whisper 1.2.1 (CTranslate2) | Already in AAI; adapter kept | Not measured here: models only come from Hugging Face, which is blocked in this build environment. Supports CUDA GPUs and int8 CPU |
| Speech to text | sherpa-onnx 2.0.3 Whisper (ONNX Runtime) | New adapter; benchmarked tiny, base, small, turbo | Works fully offline from a GitHub-release model archive; measured WER, RTF, RAM and concurrency (below) |
| Speech to text | whisper.cpp | Reviewed | Not integrated: same Whisper models as above through a third runtime and a native build per platform; no gain expected on CPU over ONNX/CTranslate2 int8. Can be added later as another adapter |
| Text to speech | Piper 1.8.0 | Already in AAI; four voices measured | English male and female, Arabic male available; no Arabic female voice exists |
| Text to speech | Windows offline voices (SAPI via the browser) | Fallback in the page | Not verifiable without Windows 11 |
| Voice activity | Silero VAD v5 (ONNX, MIT) | Implemented and tested on real speech | Used on the server; energy detector as fallback |
| Voice activity | WebRTC VAD | Reviewed | Not used: needs a native wheel; Silero runs on the onnxruntime already shipped |
| Transport | WebSocket / WebRTC streaming | Reviewed | Not used for V1.0. Utterance-level HTTP uploads with browser-side end-of-turn detection, long-poll events and sentence-level audio clips. Simpler through proxies and the existing CSRF/session security; the latency cost is measured in VOICE_PERFORMANCE_REPORT.md |

## Measured comparison (speech to text, CPU, English recordings)

| Model | WER | RTF | Peak RAM | 4 concurrent p50 (16.7 s audio) | Recommended use |
|---|---|---|---|---|---|
| whisper-tiny | 0.051 | 0.039 | 0.9 GB | 1.76 s | Very weak PCs only; not for Arabic |
| whisper-base | 0.051 | 0.069 | 1.3 GB | 3.13 s | English conversation on a small CPU |
| whisper-small | 0.030 | 0.217 | 2.9 GB | 11.36 s | Dictation and Arabic on CPU |
| whisper-turbo | 0.030 | 0.150 | 4.2 GB | 9.37 s | Best accuracy/speed on CPU here; first choice with a GPU |

## Recommendation

| Item | Recommendation | Why |
|---|---|---|
| STT engine | faster-whisper on a GPU server; sherpa-onnx Whisper on CPU-only PCs. Both are installed; order is `voice.stt_engines` | Both measured or supported offline; automatic fallback |
| STT model | **whisper-turbo** (large-v3-turbo) as default where 4–5 GB RAM is free; **whisper-small** on smaller PCs | Lowest WER measured with RTF below 0.25 on 4 CPU cores |
| English voices | `en_US-lessac-medium` (female), `en_US-ryan-medium` (male) | Fastest first sentence (0.26 s, 0.23 s). **Licence check:** ryan is CC BY-NC-SA 4.0 (non-commercial); lessac uses the Blizzard 2013 licence; legal review before use |
| Arabic voices | `ar_JO-kareem-medium` (male). Female: Windows Hoda or a custom voice | Only Arabic Piper voice available |
| VAD | Silero VAD v5 | Accurate, small, CPU |
| CPU configuration | 8+ physical cores, 16 GB RAM free for voice + LLM; `stt_concurrency` = cores ÷ 4 | On 4 cores, 4 parallel requests still finished a 16.7 s clip within 9.4 s (turbo) |
| GPU configuration | faster-whisper `device: cuda`, `compute_type: float16`, one model instance; keep `stt_concurrency` small so development agents keep GPU capacity | Not measured: no GPU here |
| Fallback | sherpa-onnx CPU when faster-whisper/GPU fails; text answers when TTS fails; browser Windows voices when no Piper voice exists for the language | Implemented and tested (engine fallback test) |

Selection is based on the numbers above, licence and offline availability, not popularity. It is **provisional**
until the benchmark runs on the target PC/GPU server.
