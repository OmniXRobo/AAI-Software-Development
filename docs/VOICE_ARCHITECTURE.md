# Voice Architecture (offline speech in and out)

Status: 2026-12-03. Windows 11 is the target. Nothing in the voice path uses the internet.

## Speech to text (voice commands and questions)

| Part | How |
|---|---|
| Recording | The browser records the selected microphone (Web Audio API) and converts it to a 16 kHz mono WAV in the page. Recording starts and stops only when the person presses the button (push to talk). A microphone is never opened by a schedule or by an agent |
| Transport | The WAV is posted to `POST /api/voice/transcribe` with the CSRF token. `Permissions-Policy: microphone=(self)` |
| Engine | `faster-whisper` 1.2.1 (CTranslate2, CPU int8 by default, GPU if configured). The model folder (`home/models/whisper/<model>`, containing `model.bin`, `config.json` and `tokenizer.json`) is copied onto the PC. The Hugging Face hub is forced offline |
| Languages | English, Arabic, auto-detect |
| Privacy | Audio is not stored. Only the text goes back into an editable box, and the audit log records the length and language, not the text |
| Where | Delivery Pipeline request, change requests, support chat, stand-up questions |

## Text to speech (agent replies)

| Part | How |
|---|---|
| Engine | Piper 1.8.0 (ONNX on onnxruntime, CPU). espeak-ng phoneme data and the Arabic diacritizer (tashkeel) model are inside the wheel, so Arabic text is vocalised offline |
| Voices | `<voice>.onnx` and `<voice>.onnx.json` files in `home/models/piper/`. Language comes from the voice file. Gender comes from the `tts.voices` setting or a list of known Piper voice names |
| Choosing a voice | 1. The agent's `voice_id` in the Agent Identity Manager, if it is installed for that language. 2. A voice of the agent's gender for that language. 3. Any voice for that language. 4. Otherwise an error saying no offline voice exists for the language |
| Speed | The identity's `speaking_rate` (0.5–2.0) becomes Piper's `length_scale` |
| API | `GET /api/voice/tts` (status and voices), `POST /api/voice/speak` (`text` up to 1,500 characters, `language`, `agent_id` or `voice_id`), which returns `audio/wav`. Nothing is stored. CSP allows `media-src 'self' blob:` for playback |
| Browser | Replies are queued and played one at a time, so speakers do not talk over each other. Volume and the output device follow Windows. Stopping the page stops playback |
| Fallback | Without Piper voices for a language, the page uses Windows voices that report `localService` (offline), through the browser speech engine. Examples: David/Zira for English, Naayf/Hoda for Arabic when the Arabic speech pack is installed. The page shows which voice will be used, or says that none is installed |

## Verification

- `tests/test_voice.py` (4 tests): the speech-to-text path.
- `tests/test_speech.py` (2 tests): the real Piper engine with a generated test-tone ONNX voice.
  - It covers espeak-ng phonemes for English and Arabic, the diacritizer, onnxruntime, WAV output, voice and
    gender selection, settings overrides and the API choosing a voice from the agent's identity.
  - The sound is a tone, not speech, because real voices cannot be downloaded in this environment.
- Browser check: the meeting room with "Read replies aloud" played 8 replies in order, choosing a male or female
  voice by agent identity (Sarah: female voice; Adam and Alex: male voice).

## Not verified

- Speech quality of real Whisper models and real Piper voices.
- Windows 11 audio devices and the Windows speech voices.
- Arabic female voice: the public Piper voice set has an Arabic male voice (`ar_JO-kareem`). For a female Arabic
  voice, use the Windows "Hoda" voice (Arabic speech pack) or a custom Piper voice.
- Microphone and speaker selection inside the page is not built; Windows default devices are used.
