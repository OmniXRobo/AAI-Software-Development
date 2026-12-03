# Implementation Plan — milestones

Status markers: ✅ done in this build · 🟡 partial · ⬜ not started. Each milestone ends with tests and an
update of IMPLEMENTATION_STATUS.md and TEST_RESULTS.md.

| # | Milestone | Status | Scope / exit criteria |
|---|---|---|---|
| M0 | Analysis, SkyGuard assessment, reuse matrix | ✅ | ANALYSIS_AND_RECOMMENDATIONS.md, SKYGUARD_ASSESSMENT.md, COMPONENT_REUSE_MATRIX.md |
| M1 | Core platform: storage, settings, security, audit, backup | ✅ | tests pass |
| M2 | LLM Gateway + Ollama/OpenAI-compatible adapters | 🟡 | Done against test doubles; **exit needs a run against a real local model** |
| M3 | Agent harness, policy engine, orchestrator, approvals, checkpoints | ✅ | tests + UI E2E |
| M4 | Model operations: managed llama-server/Ollama start, model benchmarking agent, GPU scheduling | ⬜ | |
| M5 | Scheduler execution, recurring tasks | ✅ | Notifications in UI still to do |
| M6 | Development Workspace: chat with agents, file browser, diff review and accept/reject | ⬜ | |
| M7 | Enterprise QA engine: browser automation with record/playback ✅, TFS adapter ✅ (test double only); still to do: TFS test plans/results sync, comparison/OCR, JMeter, security testing | 🟡 | legacy_discovery, playwright_automation, tfs_management now available when a connection is configured |
| M8 | Voice Command Center (faster-whisper/Vosk/Piper, EN/AR) from SkyGuard | 🟡 | Voice input (faster-whisper, EN/AR) done; spoken replies (Piper) and wake-word commands not built |
| M9 | Integration adapters: Git branch/PR, SQL Server/DB2/Oracle/PostgreSQL connections, Red Hat Fuse/ActiveMQ, CI server, deployment targets | 🟡 | Database connections (SQL Server, Oracle, PostgreSQL, MySQL, SQLite) and deployment targets done; DB2, Git PR, Fuse/ActiveMQ, CI not built |
| M10 | Reporting (PDF), e-mail notifications and e-mail approvals | ⬜ | |
| M11 | Server mode hardening: PostgreSQL storage, LDAP/AD, Windows service, OS sandbox for agent commands | ⬜ | |
| M12 | Patch/update mechanism (signed packages, backup, migrate, rollback) | ⬜ | |
| M13 | Offline maps/GIS, production chatbot runtime | 🟡 | Production support assistant + help widget + tickets done; maps/GIS not built |
| M14 | End-to-end delivery pipeline (request → TFS → build → test → deploy → CR → production) | ✅ | See END_TO_END_FLOW_ANALYSIS.md; voice entry available |

## Immediate next steps (in order)

1. Run the Windows installer on a real Windows 10/11 PC (per-user, no admin) and fix anything found.
2. Connect a real local model (Ollama with Qwen2.5-Coder) and run the E2E coding task; record results.
3. Test the TFS adapter against the organisation's TFS with a read-only token.
4. Copy a faster-whisper model onto the PC and check English and Arabic dictation quality.
5. Test database connections against the organisation's SQL Server / Oracle with read-only logins.
6. M6 Development Workspace chat; JMeter; DB2.
