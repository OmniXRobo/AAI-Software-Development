# Voice Performance Report

Status: 2026-12-05. All numbers were measured on the build machine (4-core Xeon 2.1 GHz container, 15.7 GB RAM, no
GPU). They are not target-hardware results.

## Optimisations implemented

- Incremental dictation: ~20 s pieces cut at natural pauses, recognised while the user keeps talking; only one
  piece is held in browser memory.
- Sentence-level synthesis: the LLM answer is streamed; each finished sentence is synthesised and played while the
  next is generated.
- One shared model per engine, loaded once and warmed up at start (`voice.warm_up`); no copy per agent or user.
- Bounded inference queues with priorities (conversation before meetings before dictation before benchmarks).
- Silence is discarded by VAD before recognition.
- Interruptions drop queued audio immediately (generation counter) and stop the LLM stream.

## Measured

| Measure | Result | How |
|---|---|---|
| STT real-time factor | 0.039 (tiny) to 0.217 (small); turbo 0.150 | Benchmark, 39 s of recorded English |
| STT load + warm-up | 0.6 s (tiny) to 3.2 s (turbo) | Benchmark |
| TTS first sentence | 0.23–0.36 s per voice | Benchmark |
| Time from end of user turn to first audio ready (server) | 0.52 s and 0.54 s (warm), 1.38 s (first turn after start); Arabic 0.69 s | Browser conversation with whisper-base, Piper, and a **stand-in LLM that answers instantly**. With a real local LLM add its time to the first sentence |
| Turn detection delay | Configured, not measured separately: the browser waits `voice.turn.silence_ms` (1,100 ms) of silence, scaled by patience | The end of the turn is by design 1.1 s after the user stops speaking |
| Interruption | Client-side: queued and playing audio is stopped in the same click handler; server: the next clip of the old generation is refused | Browser test: after "Stop speaking" the panel returned to Listening and no further clip was fetched. A millisecond figure for audible stop on real speakers was not measured |
| Concurrent recognition | 4 parallel requests on one whisper-base: p50 3.1 s for 16.7 s audio each (throughput 20.7 audio-s/s); turbo 9.4 s | Benchmark |
| Memory | STT 0.9–4.2 GB per model; Piper voice ~240–290 MB each | Benchmark, child-process peak RSS |
| CPU | Recognition uses 84–98 % of all 4 cores while it runs | Benchmark |
| GPU / VRAM | Not measured (no GPU) | |

## Provisional targets (to confirm on the target PC)

| Measure | Target |
|---|---|
| End of turn → first spoken audio, simple answer | ≤ 2.5 s (turn delay 1.1 s + STT + LLM first sentence + TTS 0.3 s) |
| Stop speaking → silence | ≤ 200 ms |
| Dictation lag behind the speaker | ≤ one piece (~20 s) |
| Concurrent conversations per CPU-only PC | 4 with whisper-base, 2 with turbo (based on the concurrency table) |

## Capacity for 80 users

80 concurrent browser users is a different number from 80 concurrent voice conversations. A single 4-core CPU
cannot serve 80 simultaneous voice turns (throughput of ~20 audio-seconds per second with whisper-base). The
service limits sessions (`voice.max_sessions`) and queues the rest. **80 concurrent voice conversations have not been
demonstrated**; measure the GPU server with `aai voice-benchmark --concurrency 1,4,8,16,32`.
