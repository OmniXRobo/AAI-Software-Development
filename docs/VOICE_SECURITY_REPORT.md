# Voice Security Report

Status: 2026-12-05. Scope: the Universal Voice Orchestrator, its API and the browser voice components.

## Offline

No cloud speech service is used or reachable from the voice code: speech recognition (faster-whisper,
sherpa-onnx), voice activity detection (Silero ONNX), speech synthesis (Piper) and the LLM (Local LLM Gateway) all run
on the AAI machine. Models are loaded only from `home/models/...`; nothing is downloaded at run time
(`HF_HUB_OFFLINE` stays forced). The browser fallback uses only Windows voices that report `localService`.

## Controls

| Requirement | Implementation | Verified by |
|---|---|---|
| Microphone only with permission | The microphone opens only when the user presses 🎤 or 〰; the browser asks for permission; `Permissions-Policy: microphone=(self)`. Ending a dictation or conversation stops every audio track | Browser check (tracks stopped on Stop / End) |
| Secure transport | Same-origin requests with the session cookie and CSRF header; HTTPS in server mode, localhost on a PC | Existing API tests + `test_voice_api_isolation_permissions_and_settings` |
| User isolation | Every session call checks the owner; another user's token is answered as "not found" (no disclosure). Recovery lists only the caller's own dictations | `test_voice_api_isolation_permissions_and_settings` |
| Project isolation | Opening a session for a project, meeting or workspace chat checks project access; records answers are limited to the user's projects | Same test; `test_conversation_records_answer_with_acknowledgement_and_audio` |
| Voice command authorisation | Each action checks the speaker's own roles (`task.create`, `task.control`, function permissions, `project.read`); denials are spoken and audited (`voice.command.denied`) | `test_voice_command_needs_permission_confirmation_and_reports_real_progress`, `test_task_control_by_voice_is_confirmed_and_permission_checked` |
| Confirmation | Starting tests, pausing/cancelling tasks and running business functions are proposed and run only after an explicit "yes" (spoken or button) | Same tests |
| Human approvals | Change functions go to the existing approval flow; voice cannot approve its own request | `test_voice_application_operation_goes_through_registry_and_approval` |
| Voice is not authentication | The voice session inherits the signed-in web session; speaker identity is never derived from audio | Design |
| Audio retention | Audio is processed in memory and discarded (`voice.store_audio: false`). Speech clips live in memory, are fetched once and expire after 5 minutes | `test_barge_in_drops_buffered_speech_and_never_touches_tasks` |
| Transcript retention | `voice.transcript_retention_days` (30); a scheduler job deletes older sessions and segments | `test_session_limits_and_retention` |
| Audit | `voice.session.open/close`, `voice.dictation.finish`, `voice.command.task`, `voice.command.task_control`, `voice.command.function`, `voice.command.denied`, `voice.settings.update`, `voice.term.add/delete`, `voice.package.import`, `voice.benchmark.start`. Transcript text is not copied into the audit log | Tests above |
| Limits | Upload size caps (8 MB piece, 6 MB utterance), session limits per user and in total, dictation length cap | `test_session_limits_and_retention` |
| Offline packages | Voice packages are verified (SHA-256 of every file against `voice_package.json`, allowed folders only, no path traversal) before anything is written | `test_voice_package_import_verifies_everything` |
| Feedback loop | Browser echo cancellation; the server ignores utterances that repeat recent AI speech (similarity ≥ `voice.echo_similarity`) | `test_echo_of_own_voice_is_not_a_command` |
| Tasks survive voice | Ending or interrupting a voice session never pauses or cancels a task | `test_barge_in_drops_buffered_speech_and_never_touches_tasks`, `test_task_continues_and_notifies_after_voice_session_closes` |

## Residual risks

- Shared-PC risk: anyone at an unlocked, signed-in browser can speak commands as that user. Confirmations reduce
  but do not remove this; use Windows screen lock and session timeouts.
- Transcripts may contain sensitive business information; set the retention period to the organisation's policy.
- Licences: piper-tts is GPL-3.0 (unmodified, separate package); some Piper voices are non-commercial
  (en_US-ryan: CC BY-NC-SA 4.0). Legal review before distribution.
- Not penetration-tested by a third party.
