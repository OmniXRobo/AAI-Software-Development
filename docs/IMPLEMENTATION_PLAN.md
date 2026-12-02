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
| M5 | Scheduler execution (table exists), recurring tasks, notifications in UI | ⬜ | |
| M6 | Development Workspace: chat with agents, file browser, diff review and accept/reject | ⬜ | |
| M7 | Enterprise QA engine from SkyGuard: Playwright record/playback, test case generation, API/DB testing, comparison/OCR, security testing, JMeter, TFS adapter | ⬜ | Unlocks legacy_discovery, playwright_automation, database_testing, data_reconciliation, performance_load_testing, tfs_management |
| M8 | Voice Command Center (faster-whisper/Vosk/Piper, EN/AR) from SkyGuard | ⬜ | |
| M9 | Integration adapters: Git branch/PR, SQL Server/DB2/Oracle/PostgreSQL connections, Red Hat Fuse/ActiveMQ, CI server, deployment targets | ⬜ | Unlocks remaining unavailable agents |
| M10 | Reporting (PDF), e-mail notifications and e-mail approvals | ⬜ | |
| M11 | Server mode hardening: PostgreSQL storage, LDAP/AD, Windows service, OS sandbox for agent commands | ⬜ | |
| M12 | Patch/update mechanism (signed packages, backup, migrate, rollback) | ⬜ | |
| M13 | Offline maps/GIS, production chatbot runtime | ⬜ | |

## Immediate next steps (in order)

1. Run the Windows installer on a real Windows 10/11 PC (per-user, no admin) and fix anything found.
2. Connect a real local model (Ollama with Qwen2.5-Coder) and run the E2E coding task; record results.
3. Start M7 with the TFS adapter and Playwright wrapper (highest reuse value from SkyGuard).
