# Voice Architecture (offline speech in and out)

Status: 2026-12-05. Windows 11 with Edge or Chrome is the target. Nothing in the voice path uses the internet.

AAI has **one** voice service, the Universal Voice Orchestrator (`aai/voice/orchestrator.py`). Every agent, page
and generated-application chatbot uses it. There is no per-agent speech engine and no per-agent model copy. The
design is described in [UNIVERSAL_VOICE_ORCHESTRATOR.md](UNIVERSAL_VOICE_ORCHESTRATOR.md); this page is the overview.

```
Microphone (browser: echo cancellation, noise suppression, AGC; level-based speech detection for barge-in)
  -> 16 kHz mono WAV over HTTPS/localhost (CSRF, same-origin cookie)
  -> Voice Activity Detection (Silero VAD ONNX, energy fallback) ......... aai/voice/vad.py
  -> Speech-to-text engine hub (shared models, priority queue, fallback) .. aai/voice/engines.py
       faster-whisper (CTranslate2)  ->  sherpa-onnx Whisper (ONNX)
  -> Terminology review (enterprise dictionary; values flagged, never changed) aai/voice/terminology.py
  -> Conversation manager (sessions, memory, routing, confirmations) ..... aai/voice/orchestrator.py
       -> Management AI Command Center (project records)
       -> Master Orchestrator (create / pause / resume / cancel tasks; run tests)
       -> Application Operations registry (functions with approval)
       -> AI Stand-Up Meetings (questions to named agents)
       -> Workspace chat (development agents)
       -> Universal Local LLM Gateway (route "voice", streamed)
  -> Agent execution events (task_events) -> progress sentences ........ aai/voice/progress.py
  -> Text-to-speech, sentence by sentence (Piper, agent identity voice) .. aai/voice/speech.py via the hub
  -> Speaker (browser queue, chosen output device; clips dropped after an interruption)
```

## The two voice modes

| Mode | Button | What happens |
|---|---|---|
| Voice dictation | 🎤 microphone (`data-testid="voice-button"`) | Records until the user presses **Stop**. Shows a recording dot, live waveform, duration, Stop and Cancel. The audio is cut into pieces of about 20 s at natural pauses and each piece is transcribed while the user keeps talking, with the previous text as context. Text is inserted at the cursor, stays editable and is never submitted unless `voice.auto_submit_dictation` is on. Uncertain technical words and every number are listed for review. Pieces are stored on the server, so text survives a closed tab or lost connection (Voice Command Center → Recover) |
| Real-time conversation | 〰 sound wave (`data-testid="voice-conversation-button"`) | Opens the conversation panel. Hands-free (automatic end-of-turn detection with configurable silence and patience) or push-to-talk. The AI answers by voice, sentence by sentence while the language model is still writing. The user can interrupt by speaking (barge-in) or with **Stop speaking**. Typed and spoken turns share one conversation. States shown: Listening, Understanding, Thinking, Executing, Searching, Waiting, Speaking, Completed, Error |

Both buttons are added by one reusable component, `AAI.voiceInput(textarea, options)` in
`aai/web/static/voice.js`. It is used beside the prompt boxes of the Delivery Pipeline request, change requests,
design feedback, project description, new task instructions, the Requirements, Reverse Engineering,
Modernization, Master Data, Architecture and UI/UX stage pages, defects, the Development Workspace agent chat,
the Management AI Command Center, AI Stand-Up Meetings and Production Support, and on the Voice Command Center
page.

## Engines (selected after measurement, see VOICE_ENGINE_COMPARISON.md)

| Part | Engine | Notes |
|---|---|---|
| Speech to text | faster-whisper 1.2.1 (CTranslate2) first, sherpa-onnx 2.0.3 Whisper ONNX second | Same Whisper model family, two runtimes. The hub tries them in `voice.stt_engines` order and falls back on failure. One loaded model per engine, shared by every session |
| Voice activity | Silero VAD v5 ONNX (`models/vad/silero_vad.onnx`), energy detector fallback | Removes silent pieces before recognition; in the browser a level detector handles barge-in and end of turn |
| Text to speech | Piper 1.8.0 | Voices from the Agent Identity Manager; Windows offline voices as a last resort in the browser |
| Language model | Existing Universal Local LLM Gateway, route `voice` (falls back to `default`) | Streamed. No separate LLM stack |

## Data

Migration 17 adds `voice_sessions`, `voice_segments` (transcript), `voice_watches` (tasks the voice session is
following) and `voice_terms` (terminology). Audio is not stored unless `voice.store_audio` is on; transcripts
are deleted after `voice.transcript_retention_days` (30 by default).

## Related documents

[UNIVERSAL_VOICE_ORCHESTRATOR.md](UNIVERSAL_VOICE_ORCHESTRATOR.md) ·
[VOICE_ENGINE_COMPARISON.md](VOICE_ENGINE_COMPARISON.md) · [VOICE_MODEL_BENCHMARKS.md](VOICE_MODEL_BENCHMARKS.md) ·
[ARABIC_VOICE_BENCHMARKS.md](ARABIC_VOICE_BENCHMARKS.md) · [VOICE_PERFORMANCE_REPORT.md](VOICE_PERFORMANCE_REPORT.md) ·
[VOICE_SECURITY_REPORT.md](VOICE_SECURITY_REPORT.md) · [VOICE_TEST_RESULTS.md](VOICE_TEST_RESULTS.md) ·
[VOICE_CONFIGURATION_GUIDE.md](VOICE_CONFIGURATION_GUIDE.md) · [VOICE_TROUBLESHOOTING.md](VOICE_TROUBLESHOOTING.md)
