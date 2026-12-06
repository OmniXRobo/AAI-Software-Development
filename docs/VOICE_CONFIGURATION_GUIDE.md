# Voice Configuration Guide

Settings live in `<AAI_HOME>/config/aai.json` under `voice` and `tts`. Administrators can change the common ones on
the **Voice Command Center** page (sidebar → AI group → Voice), which saves through `PATCH /api/voice/settings`.

## 1. Install models (offline)

| What | Folder under the AAI home | Example |
|---|---|---|
| faster-whisper (CTranslate2) model | `models/whisper/<name>/` with `model.bin`, `config.json`, `tokenizer.json` | `models/whisper/large-v3-turbo` |
| sherpa-onnx Whisper model | `models/sherpa-whisper/<name>/` with `*-encoder*.onnx`, `*-decoder*.onnx`, `*-tokens.txt` (int8 preferred) | `models/sherpa-whisper/whisper-turbo` (from the k2-fsa/sherpa-onnx `asr-models` release `sherpa-onnx-whisper-turbo.tar.bz2`) |
| Piper voice | `models/piper/<voice>.onnx` + `<voice>.onnx.json`; optional `<voice>.MODEL_CARD` (licence) | `models/piper/en_US-lessac-medium.onnx` |
| Silero VAD | `models/vad/silero_vad.onnx` | from the `silero-vad` package (MIT) |

Or import a verified package: Voice Command Center → *Import offline voice package*, or
`aai voice-import voice_pack.zip`. A package is a zip with `voice_package.json` listing every file and its SHA-256;
only the four folders above are accepted. `aai voice-components --checksums` lists what is installed, with
versions, licences and checksums; the Technology Manager shows the same list under *Voice prerequisites*.

## 2. Main settings (`voice`)

| Key | Default | Meaning |
|---|---|---|
| `enabled` | true | Voice service on/off |
| `stt_engines` | `["faster_whisper", "sherpa_whisper"]` | Engines in fallback order |
| `model` / `sherpa_model` | none | Model folder name to use per engine. Set it explicitly; without it the engine takes an installed folder by name order |
| `device`, `compute_type`, `cpu_threads`, `beam_size` | `cpu`, `int8`, 0, 5 | faster-whisper options (`cuda` + `float16` on a GPU) |
| `language` | `auto` | Default recognition language: `auto`, `en`, `ar` |
| `stt_concurrency` / `tts_concurrency` | 1 / 2 | Parallel recognitions / syntheses (shared models) |
| `vad`, `vad_threshold` | `auto`, 0.5 | `silero`, `energy` or `auto` |
| `max_sessions`, `max_sessions_per_user` | 20, 3 | Session limits |
| `dictation_chunk_seconds`, `max_dictation_minutes` | 20, 60 | Dictation piece size and maximum length |
| `auto_submit_dictation` | false | Submit the prompt automatically after dictation |
| `turn.silence_ms`, `turn.min_speech_ms`, `turn.max_turn_seconds`, `turn.patience` | 1100, 350, 120, 0.3 | End-of-turn detection; higher patience waits longer during pauses |
| `progress_updates`, `progress_min_interval_seconds` | `milestones`, 15 | Spoken progress: `off`, `milestones`, `detailed` |
| `transcript_retention_days`, `store_audio` | 30, false | Retention |
| `llm_route`, `memory_turns` | `voice`, 12 | Local LLM Gateway route (falls back to `default`) and conversation memory |
| `echo_similarity` | 0.75 | Ignore utterances this similar to the AI's own recent speech |
| `warm_up` | true | Load and warm models at start |

Add a fast model to a `voice` route in `llm.routes` for quicker spoken answers, for example
`"voice": ["qwen-7b-instruct", "coder"]`.

## 3. Voices and agents

- Agent Identity Manager (AI Stand-Up Meetings → Agent identities): display name, gender, `voice_id` and speaking
  rate per agent. Renaming an agent or changing its voice keeps its history (the agent id does not change).
- Voice choice: the agent's `voice_id` if installed for the language, else a voice of the agent's gender in that
  language, else any voice in that language, else the browser's offline Windows voice. So one agent keeps a
  consistent gender across English and Arabic.
- `tts.voices`: `{"my-voice": "female"}` declares the gender of a voice whose name is not a known Piper voice.
- Preview any voice on the Voice Command Center page.

## 4. Terminology dictionary

Voice Command Center → *Terminology* (global) or per project through the API. Each term has optional aliases (what
the recogniser tends to hear, e.g. "spring boots") and an optional pronunciation for speech (`spoken_as`, e.g.
"T F S"). Terms are passed to the recogniser as context; after dictation, near-misses are offered as suggestions and
every number or value is listed for checking. Nothing is replaced without the user's click.

## 5. Microphone and speakers

Voice Command Center → *Microphone and speakers*: choose the input and output device (stored per browser), test
the microphone (records 3 s and plays it back) and the speaker. The browser needs `http://localhost` or HTTPS to use
the microphone.

## 6. Benchmark

Voice Command Center → *Benchmark* or `aai voice-benchmark --audio-dir <folder>`; see VOICE_MODEL_BENCHMARKS.md.
