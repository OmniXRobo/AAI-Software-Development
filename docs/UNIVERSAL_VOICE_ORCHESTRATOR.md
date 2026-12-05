# Universal Voice Orchestrator

Status: 2026-12-05. Code: `aai/voice/` (orchestrator, engines, vad, terminology, progress, benchmark, components),
`aai/web/routes_voice.py`, `aai/web/static/voice.js`. Tests: `tests/test_voice_orchestrator.py`.

## Principles

1. **One service, shared models.** `EngineHub` loads each speech model once per AAI process. Every dictation,
   conversation and meeting of every user uses that instance through a prioritised queue. Agents only own a voice
   *profile* (name, voice, gender, language, speaking rate) in the Agent Identity Manager. The 50 built-in agents and
   any future agent get voice without code changes.
2. **Replaceable parts.** Speech engines are adapters behind `EngineHub` (`STT_ENGINES`), voices are files, the LLM is
   a Gateway route (`voice.llm_route`). Changing any of them does not touch agent code.
3. **Real events only.** Spoken progress is generated from `task_events` rows and task records, never from the LLM's
   imagination. The LLM prompt for free conversation forbids claiming work was done.
4. **Voice never bypasses security.** Every action uses the speaker's own AAI roles, is confirmed first, and change
   functions still need an approval by another person. Interrupting speech never stops a task.

## Components

| Component | File | Responsibility |
|---|---|---|
| `EngineHub` | `engines.py` | STT adapters (`faster_whisper`, `sherpa_whisper`) with fallback order `voice.stt_engines`; TTS through the existing Piper `SpeechService`; status cache; warm-up; unload; failure log |
| `InferenceQueue` | `engines.py` | Bounded slots (`voice.stt_concurrency`, `voice.tts_concurrency`) with priorities: 0 conversation, 1 meeting, 2 dictation, 5 benchmark. Keeps speech from taking all CPU/GPU from development agents |
| `make_vad`, `TurnDetector` | `vad.py` | Silero VAD v5 (or v4) ONNX on the CPU, energy fallback; end-of-turn timing (`voice.turn`) |
| `Terminology` | `terminology.py` | Built-in and per-project terms (Spring Boot, IBM DB2, TFS, ...); recognition prompt; review list after dictation (suggestions for near-misses, every number flagged for checking, nothing changed automatically); pronunciations (`spoken_as`) for speech |
| `progress` | `progress.py` | Maps real tool calls and commands to activities (searching project information, reading source code, compiling, running tests, deploying, waiting for approval, error, recovery, ...) in English and Arabic; `ProgressThrottle` (off / milestones / detailed, minimum interval) prevents repetition |
| `VoiceOrchestrator` | `orchestrator.py` | Sessions, limits, isolation, dictation pieces, utterances, routing, confirmations, speaker queue, interruption, watches, meeting turns, transcripts, retention, audit |
| Routes | `routes_voice.py` | REST API (below) |
| UI | `voice.js` | `AAI.voiceInput` (two buttons), dictation panel, conversation panel, Voice Command Center page |
| Benchmark | `benchmark.py` | `aai voice-benchmark` (see VOICE_MODEL_BENCHMARKS.md) |
| Components | `components.py` | Prerequisite Manager voice rows, checksums, licences, offline voice package build/import |

## Session model

A session has a token, an owner, a mode (`dictation`, `conversation`, `meeting`), an optional project, an optional
agent, a language (`auto`, `en`, `ar`), a binding and settings (voice, rate, progress updates).

| Binding | A spoken turn goes to |
|---|---|
| `assistant` / `support` (default) | intent routing below |
| `command` | Management AI Command Center records first |
| `workspace_chat` | the Development Workspace conversation (`chat.post`), the agent answers in its own voice |
| `meeting` | the live stand-up (`meetings.ask`); a name at the start ("Ahmed, why ...") targets that agent; every new meeting turn is spoken in the speaking agent's voice |

Intent routing for a conversation turn, in order:

1. "stop", "قف" while the AI speaks: stop speaking only.
2. A pending proposal: "yes / confirm / نعم" runs it, "no / cancel / لا" drops it.
3. Task control ("pause task 12", "cancel task 12", "أوقف المهمة 12"): permission check (`task.control`), proposal,
   confirmation, `MasterOrchestrator.control`.
4. Task status ("status of task 12"): read the task and its last events.
5. "Run the regression tests ...": permission check (`task.create`), proposal, confirmation, a real task for the
   `regression_testing` agent, then a watch that speaks its progress and result.
6. Project questions recognised by the Command Center classifier: an acknowledgement is spoken immediately
   ("I will check the development, testing and approval status"), the records are read, then the headline and up
   to five facts are spoken automatically.
7. Application operations ("create a trip from Dubai to Abu Dhabi ...") in a project with registered business
   functions: the LLM chooses a registered function and fills its parameters; missing or invalid parameters produce
   a clarification question; a proposal is read back; after confirmation the function runs through the Application
   Operations registry with the user's permissions; change functions go to approval, and the real result
   (reference number or approval request) is spoken.
8. Everything else: the Local LLM Gateway, streamed; each finished sentence is synthesised and played while the
   rest is generated. The last `voice.memory_turns` turns of the session are the memory.

## Interruption commands (kept separate)

| Command | Effect | Touches tasks? |
|---|---|---|
| Stop speaking (button, Esc, or saying "stop") | Raises the session generation; queued and in-flight clips and the LLM stream are dropped | No |
| Barge-in (user speaks while the AI speaks) | Same as Stop speaking, then the new utterance is handled | No |
| Stop listening (Mute microphone) | The microphone track is disabled; the AI can still finish speaking | No |
| Pause conversation (`vc-pause`) | Stops speaking and listening, keeps the session and its context; Resume continues | No |
| End conversation (`vc-end`) | Microphone released, session closed; watched tasks keep running and finish as notifications | No |
| Pause task N / Resume task N | Confirmed, permission-checked `orchestrator.control` | Yes, only this |
| Cancel task N | Confirmed, permission-checked `orchestrator.control` | Yes, only this |

## Agentic progress

`watch(task)` stores a row in `voice_watches`. The background pump reads new `task_events` for watched tasks,
turns them into sentences with `progress.describe` (activity from the real tool or command, milestones such as
tests passed/failed, approval requested, completed, failed, recovered) and speaks those the session's throttle lets
through. When the session is gone the task continues under the normal AAI policies and the final result is sent as
an in-app notification (`voice_task_result`).

## Concurrency and limits

`voice.max_sessions` (20) and `voice.max_sessions_per_user` (3; the user's oldest session is replaced),
`voice.max_dictation_minutes` (60), one shared model per engine, `stt_concurrency`/`tts_concurrency` slots. The
measured capacity on the build machine is in VOICE_PERFORMANCE_REPORT.md; 80 concurrent voice conversations have
**not** been demonstrated.

## Service management

Voice Command Center page and `/api/voice/service/{start|stop|restart}` (permission `system.control`). Health
(`/api/voice/health` and the voice part of `/api/system/health`) reports engines, models, VAD, active sessions by
mode, queue use, failures, watched tasks and the last errors. If an STT engine fails the next engine is tried. If
synthesis fails the answer stays as text in the transcript. If the LLM is down the error is spoken and the context
is kept. The voice service runs beside the workers, so a voice failure never stops development tasks.

## API

| Method and path | Purpose |
|---|---|
| `GET /api/voice/config` | Engines ready, voices, agents, client settings |
| `GET /api/voice/health`, `POST /api/voice/service/{op}` | Health; start/stop/restart (`system.control`) |
| `PATCH /api/voice/settings` | Whitelisted voice settings (`settings.write`) |
| `GET /api/voice/hardware`, `GET /api/voice/components` | Hardware detection; voice prerequisites |
| `POST /api/voice/sessions`; `GET/PATCH/DELETE /api/voice/sessions/{token}` | Open (project/meeting/chat access checked), read, change, close |
| `GET .../events` | Long-poll stream of states, transcripts, audio clip ids, progress, latency |
| `POST .../chunk`, `GET .../dictation`, `GET /api/voice/dictations/recover` | Dictation pieces, text so far, recovery |
| `POST .../utterance`, `POST .../text`, `POST .../interrupt`, `POST .../confirm` | Spoken turn, typed turn, stop speaking, confirm/decline |
| `GET .../clips/{id}` | One sentence of speech, delivered once |
| `POST .../meeting-speak`, `GET .../transcript` | Speak new meeting turns; session transcript |
| `POST /api/voice/review` | Terminology review of a text |
| `GET/POST/DELETE /api/voice/terms` | Terminology (`project.write` or `settings.write`) |
| `POST /api/voice/preview` | Voice preview |
| `GET/POST /api/voice/benchmarks` | Run and read benchmarks |
| `POST /api/voice/packages` | Import an offline voice resource package |

Generated applications reach the same service through these APIs with an AAI account (no second speech stack). The
public chatbot widget of generated applications does not have voice yet (see KNOWN_LIMITATIONS.md).
