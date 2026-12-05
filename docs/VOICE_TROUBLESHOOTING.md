# Voice Troubleshooting

Start at the **Voice Command Center** page: it shows the service state, which engines and voices are ready and
why not, active sessions, queue use and recent failures. `GET /api/system/health` has the same summary.

| Symptom | Likely cause | What to do |
|---|---|---|
| 🎤 is greyed out, "Voice input is not available" | No speech-recognition model installed, or both engines failed to load | Voice Command Center → *Speech recognition engines* shows the reason per engine. Install a model folder (VOICE_CONFIGURATION_GUIDE.md §1) and press *Restart (reload models)* |
| The browser never asks for the microphone | Page not on `localhost` or HTTPS | Open AAI through `http://localhost:<port>` on the PC, or configure HTTPS in server mode |
| "Microphone blocked" / permission denied | The site permission was refused | Edge/Chrome: padlock icon → Site permissions → Microphone → Allow, then reload. Windows: Settings → Privacy & security → Microphone → allow desktop apps and the browser |
| Wrong microphone or speaker | Windows default device used | Voice Command Center → *Microphone and speakers*: choose devices and use *Test microphone* / *Test speaker* |
| Waveform is flat while speaking | Muted device, wrong input, or the conversation is paused/muted | Check the Windows input level, the selected device and the Mute / Pause buttons |
| Dictation stops showing new text | A piece failed to upload (network or server busy) | The panel shows the error; the piece is retried once. Text already recognised is kept on the server: Voice Command Center → *Recover dictation* |
| Browser tab closed during dictation | — | Open the page again: *Recover dictation* lists recent dictations with their text |
| The AI answers too early while I pause | Turn detection too eager | Increase *patience* in the conversation settings (⚙) or `voice.turn.silence_ms`; or use push-to-talk |
| The AI answers too late | Patience high or noisy room | Lower patience; use a headset; push-to-talk |
| The AI hears itself | Speaker output reaches the microphone | Use a headset; keep echo cancellation on (default); lower `voice.echo_similarity` (e.g. 0.65) so more of its own speech is ignored |
| No spoken reply, text appears | No Piper voice for that language, or synthesis failed | The note in the panel says so. Install a voice for the language; the reply always stays as text |
| Arabic reply in a male voice for a female agent | No Arabic female Piper voice exists | Install the Windows Arabic speech pack (Hoda) for the browser fallback, or import a custom Arabic female voice |
| "Local LLM is not available" spoken | Local LLM server stopped | LLM Manager page: start the server; the conversation context is kept |
| "You do not have permission ..." spoken | The signed-in user lacks the role for that action | Ask an administrator; voice uses exactly the same permissions as the screens |
| "Too many voice sessions" | `voice.max_sessions` or per-user limit reached | Close other voice panels, or raise the limits if the hardware allows (see VOICE_PERFORMANCE_REPORT.md) |
| Slow recognition | Model too large for the CPU, or queue full | Use whisper-small/base on CPU, enable the GPU for faster-whisper, check queue figures on the Voice Command Center |
| Voice package import refused | Checksum mismatch, file outside the model folders, or missing manifest | Rebuild the package on the source machine; never edit files inside it |
