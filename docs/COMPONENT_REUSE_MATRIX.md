# Component Reuse Matrix — SkyGuard QA Enterprise → AAI Software Factory

Legend: **Reused** = copied into AAI (attributed); **Adapted** = approach/code adapted; **Planned** = will be
wrapped as an AAI tool/adapter in the listed milestone; **Not reused** = deliberately not taken (reason given).
SkyGuard source: `qa_platform/` at commit `4776a20`.

| Spec §5 component | SkyGuard location | Decision | AAI location / milestone | Notes |
|---|---|---|---|---|
| Dashboard design | `web/css`, `web/js/pages/dashboard.js` | Adapted (principles) | `aai/web/static` | Same no-CDN, real-data-only rule; new layout for AAI menus, RTL |
| Agent Workflow page | `web/js/pages/workflow.js`, `events/` | Adapted (principles) | `aai/web/static/app.js` (workflow) | Event-sourced status; AAI adds lanes, evidence, controls |
| AI chat interface | `web/js/pages/ai-agent.js` | Planned | M6 Development Workspace chat | |
| Voice Command Center | `voice/` (6.4k lines), `GET_FASTER_WHISPER_MODEL.ps1` | Planned | M8 | faster-whisper + Vosk + Piper; reuse service + intent router |
| English / Arabic voice recognition | `voice/fw_service.py`, `voice/offline_stt.py`, Arabic speech kit | Planned | M8 | |
| Local LLM configuration | `ai/gateway.py`, `ai/managed.py` | Adapted | `aai/llm/` | Replaced by multi-endpoint gateway; managed llama-server start is a planned adapter |
| JSON repair for local models | `ai/json_repair.py` | **Reused** | `aai/llm/json_repair.py` | Verbatim, attributed |
| TFS integration / TFS Preferences | `tfs/client.py`, `tfs/service.py`, `tfs/fields.py` | Planned | M7 TFS adapter | Strong candidate: Online+Server modes, PAT in keyring, legacy Test API fallback |
| Test case generation | `design/` | Planned | M7 QA engine | |
| Automation script generation, guided automation, recording, playback | `automation/` (17.9k lines) | Planned | M7 | Wrap as agent tools; keep stable test-id strategy |
| Playwright integration | `automation/` | Planned | M7 | Uses installed Edge/Chrome channel |
| API testing | `apitesting/` | Planned | M7 | |
| Database testing | — (in `itest/`) | Planned | M7 | |
| Data comparison / screenshot comparison | `comparison/` (10.6k lines) | Planned | M7 | |
| OCR | `comparison/` OCR wheels | Planned | M7 | |
| Security testing / fuzz | `sectest/` | Planned | M7 | |
| Performance / load testing | `performance/` (JMeter) | Planned | M7 | |
| Red Hat Fuse / ActiveMQ testing | `fusetest/`, `amqtest/` | Planned | M9 integration adapters | |
| Defect management / AI defect analysis | `defects/` | Planned | M7 | |
| PDF reporting | `reports/` + vendored pypdf | Planned | M10 reporting engine | |
| Email notifications | `mailer.py` | Planned | M10 | Outlook/SMTP |
| Application settings | `config.py` | Adapted | `aai/config.py` | Same "no secrets in settings" rule |
| Secret storage | `credentials.py` (keyring) | Adapted | `aai/security/secrets.py` | keyring with user-only file fallback |
| Log redaction | `logging_setup.py` | **Adapted** | `aai/security/redaction.py` | Extended patterns |
| User accounts | `auth.py` | Adapted (hash format) | `aai/security/auth.py` | Default admin/admin and local bypass NOT reused (findings S-1, S-2) |
| Service startup / shutdown | `launcher.py`, `startup.py` | Adapted (principles) | `aai/cli.py` launch/stop, idle monitor | AAI never stops running agent work on window close |
| Scheduling | `performance` schedules, `schedules.js` | Planned | M5 scheduler | DB table exists (`schedules`) |
| Offline installation | `packaging/setup/SkyGuardSetup.nsi`, offline zip | Adapted (approach) | `installer/` | Per-user, bundled runtime, manifest checksums |
| Future patch installation | `packaging/patch-*` | Planned | M12 | Design in ARCHITECTURE.md §Updates |
