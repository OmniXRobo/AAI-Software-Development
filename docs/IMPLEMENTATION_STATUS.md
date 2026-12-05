# Implementation Status — AAI Software Factory V1.0 (development build 1.0.0-dev)

Last updated: 2026-12-05. Branch `claude/project-thread-4efb8q` (voice orchestrator).

This file is the single source of truth for **what exists and how it was verified**. Legend:

- **Implemented + verified**: code exists and an automated test or a recorded manual run exercised it (evidence linked).
- **Implemented, not verified on target**: code exists and runs here, but was not exercised in the real target environment.
- **Planned**: not built. Since 2026-12-04 every menu entry is a working page; what is still missing is listed in
  [TRACEABILITY_MATRIX.md](TRACEABILITY_MATRIX.md), which is now the requirement-by-requirement view.

Nothing in the product simulates agent activity, test results, builds, deployments or TFS sync. An agent whose
required adapter is not built is listed as *unavailable* and a task assigned to it fails with that reason.

## Core platform

| Area | Status | Evidence / notes |
|---|---|---|
| SQLite storage (WAL, numbered migrations, backup API) | Implemented + verified | `aai/storage/db.py`; all tests |
| Settings (no secrets allowed in settings file, validation, reload) | Implemented + verified | `aai/config.py`; `test_api.py` |
| Secret storage (Windows Credential Manager via keyring, user-only file fallback) | Implemented; keyring backend not verified on Windows | `aai/security/secrets.py` |
| Users, PBKDF2-SHA256 (600k), sessions (hashed tokens), password policy, no default account | Implemented + verified | `test_knowledge_security.py`, `test_api.py` |
| RBAC (15 roles), project access, stage approvers | Implemented + verified | `aai/security/rbac.py`; tests |
| CSRF header token, CSP, security headers, SameSite=Strict cookie | Implemented + verified | `test_api.py` |
| Tamper-evident audit log (SHA-256 hash chain) + `aai verify-audit` | Implemented + verified | `test_knowledge_security.py` |
| Log/output redaction | Implemented + verified (adapted from SkyGuard) | `aai/security/redaction.py` |
| Backup / verify / restore (checksummed zip, no secrets) | Implemented + verified | `aai/backup.py`; `test_api.py` |

## AI layer

| Area | Status | Evidence / notes |
|---|---|---|
| Universal LLM Gateway: endpoints, models, purpose routes, fallback chains, retries, per-endpoint concurrency limits, capability checks, allowed-host list, usage accounting, health | Implemented + verified against a **test double** | `test_gateway.py` (10 tests) |
| Ollama adapter | Implemented, **not verified against a real Ollama** | ollama.com was blocked in the build environment |
| OpenAI-compatible adapter (vLLM, llama.cpp server, LM Studio aliases) | Implemented, **not verified against a real server** | Verified only against a scripted fake OpenAI-compatible server |
| JSON repair for small local models | Reused verbatim from SkyGuard | `aai/llm/json_repair.py` |
| Local LLM Manager: engine detection (llama.cpp, Ollama, vLLM), served models, GGUF files with header metadata, register/remove models, checksum-verified offline import, managed llama-server / Ollama processes (start, stop, restart, log, start with AAI, pid-reuse safe, shared endpoints never touched), per-agent model and fallbacks, monitoring (CPU, RAM, GPU/VRAM, tokens/s, context use, error rate, queues) | Implemented + verified with a **fake llama-server** and a **test double**; not with a real engine | `test_llm_manager.py`; [LOCAL_LLM_MANAGER.md](LOCAL_LLM_MANAGER.md); `ui_llm_*.png` |
| Model benchmarking: 20 tasks in 18 categories, graded on this PC (hidden tests, compilers, SQL fixture, field-by-field JSON, mutation testing, one-retry recovery); per-agent recommendations from scores, never parameter count | Implemented + verified with a **scripted test double** only; no real model has been benchmarked | `test_llm_manager.py`; `ui_llm_bench.png` |
| Embedding-based semantic search | Implemented (optional; used only when an `embeddings` route is configured), not verified with a real model | `KnowledgeEngine.search(semantic=True)` |

## Agent harness and orchestration

| Area | Status | Evidence / notes |
|---|---|---|
| Tool-using agent loop (JSON action protocol or native tool calls) | Implemented + verified with test double | `test_harness.py` (15 tests) |
| Policy engine: workspace confinement, symlink-safe paths, `.git` protected, no shells, executable allowlist, argv only, minimal env, proxy blackhole | Implemented + verified | `test_harness.py` |
| Untrusted-content wrapping of tool output; redaction of tool output | Implemented + verified | |
| Verification gate: `finish` accepted only after configured verify commands exit 0 | Implemented + verified | `test_harness.py`; UI E2E |
| Loop/stall detection, strategy change, error and verify-failure bounds, max steps | Implemented + verified | |
| Persistent checkpoints and resume after restart | Implemented + verified | `test_orchestrator.py` |
| Context compression for long runs | Implemented + verified (unit level) | |
| Orchestrator: persistent queue, DAG dependencies, one writer per project, parallel read-only agents, worker threads, pause/resume/cancel/retry, kill switch, recovery on restart | Implemented + verified | `test_orchestrator.py` (13 tests) |
| Agents continue when the browser is closed (server-side workers; idle shutdown only when no active work) | Implemented + verified | `test_orchestrator.py`, `aai/web/server.py` idle monitor |
| Independent review: approvals cannot be decided by the requester; reviewer profile is read-only | Implemented + verified | `test_orchestrator.py`, approvals tests |
| Agent catalog: the 50 agents of the specification plus the AI Scrum Master (51), 7 capability profiles | Implemented; every agent's tools are built | `aai/agents/catalog.py`. 40 work with no setup. 11 become available once their connection exists: Legacy Discovery and Playwright Automation (web application), Database Testing, Data Reconciliation and Data Migration (database), TFS Management (TFS), Email and Approval (SMTP), Performance and Load Testing (test/UAT target), CI/CD (CI server), Deployment (test/UAT deploy target), AI Application Operations (a registered business function). The Agents page lists what each one still needs with a Set up link |
| Production Chatbot Agent tools (documentation search, unanswered questions, tickets, draft guides not published until reviewed) and business function registry for the AI Application Operations Agent (http/command functions, typed parameters, approvals for changes, one run per approval, call log) | Implemented + verified (support assistant with scripted model, HTTP double, real commands) | `test_operations_chatbot.py` (4 tests); [APPLICATION_OPERATIONS.md](APPLICATION_OPERATIONS.md); `ui_functions.png`, `ui_agents_setup_*.png` |
| CI/CD Agent tools for Jenkins and TFS / Azure DevOps Server builds (allowed jobs only, start builds only when allowed, status, logs) and Deployment Agent tools (deploy to development/test/UAT with health check; production refused) | Implemented; CI verified against REST test doubles, deployments with real commands and health checks on a local server | `test_ci_deploy.py` (3 tests); [CI_AND_DEPLOYMENT.md](CI_AND_DEPLOYMENT.md) |
| Performance and Load Testing Agent tools: built-in HTTP load, JMeter (`.jmx`, JTL results) and k6 (summary export) against non-production targets only, capped load, host checks on plans and scripts, results saved and audited | Implemented; built-in engine verified against a real local HTTP server; JMeter and k6 verified only with stand-in executables | `test_loadtest.py` (3 tests); [PERFORMANCE_TESTING.md](PERFORMANCE_TESTING.md) |
| SMTP e-mail: `smtp` connection (STARTTLS/SSL, password in the secret store, internal domains only, hourly limit, header-injection safe, secrets redacted), e-mail log and audit, approval requests e-mailed to authorised approvers with sign-in links (no tokens), reminders, notifications copied to e-mail, user e-mail addresses; Email and Approval Agent tools | Implemented + verified against a **local SMTP test server** (no encryption); not with a real mail server | `test_email.py` (9 tests); [EMAIL_AND_APPROVALS.md](EMAIL_AND_APPROVALS.md); `ui_email_*.png` |
| Approvals bound to artifact SHA-256; invalidated when the artifact changes; stage approver roles; any/count/roles policies | Implemented + verified | approvals tests |

## Knowledge

| Area | Status | Evidence / notes |
|---|---|---|
| Incremental code indexer (Java, C#, PHP, JS/TS, Python, SQL, XML, …), symbols, references, FTS5 search with identifier splitting | Implemented + verified | `test_knowledge_security.py`; benchmark 10k / 50k files |
| Impact analysis (dependents of a symbol/file) | Implemented + verified (regex-level, not a compiler-grade call graph) | |
| Context builder for agents | Implemented + verified | |
| Business rules engine (versioned, approval status, conflict detection) | Implemented + verified | see BUSINESS_RULES_ENGINE.md |
| Data matrix engine (entities/fields/sources, dependency ordering, cycle detection) | Implemented + verified | see DATA_MATRIX_ENGINE.md |
| Decision log | Implemented | |

## Web dashboard and API

| Area | Status | Evidence / notes |
|---|---|---|
| FastAPI REST API (auth, projects, tasks, events, approvals, rules, matrix, LLM, settings, users, audit, system) | Implemented + verified | `test_api.py` (11 tests) |
| Offline SPA (no CDN), English + Arabic with RTL, light/dark | Implemented + verified in Chromium | `docs/verification/ui_*.png` |
| Agent Workflow page (lanes, live timeline from persisted events, diffs, controls) | Implemented + verified E2E | `ui_agent_workflow.png` |
| Integration Manager / TFS pages (connections, adapter status, Test button) | Implemented + verified in Chromium | `ui_integration.png` |
| Scheduler page | Implemented + verified in Chromium | `ui_scheduler.png` |
| Voice page, Production Support page, Database Manager page | Implemented + verified in Chromium | `ui_voice_input.png`, `ui_support_*.png`, `ui_database_connection.png` |
| Development Workspace: explorer, editor with highlighting, text/file/symbol search, outline and dependencies, checkpoints before every agent task, side-by-side review (accept, reject, keep selected blocks, revert), terminal with allow-listed commands, task checklist, execution logs, project context | Implemented + verified in Chromium (scripted model) | `test_workspace.py`, `ui_workspace_*.png`, DEVELOPMENT_WORKSPACE.md |
| Workspace agent chat (individual and group, voice or text, resumable history); instructions become a validated Master Orchestrator plan that runs only after a person confirms; pauses at a safe step, never deployment tasks | Implemented + verified with the rule planner; local-model planner verified only by unit test double | `test_workspace.py`, `ui_workspace_chat_*.png` |
| Maps, Reports, Security Testing, Defects, Testing, Performance, Deployments, Source Control, CI/CD, Applications, Knowledge Graph, Command Center, Scorecard, Versions pages | Implemented + verified in Chromium | see the V1.0 completion section below |

## Operations and installer

| Area | Status | Evidence / notes |
|---|---|---|
| CLI: init, create-admin, serve, launch, stop, status, prereq, index, backup, restore, verify-audit, patch, secret-set, demo, acceptance | Implemented + verified on Linux | |
| Prerequisite manager (detects existing Git, JDK, Maven, Gradle, .NET, MSBuild, PHP, Composer, Node, Python, sqlcmd, DB2, Edge, Chrome, Ollama, NVIDIA GPU) | Implemented; detection verified on Linux only | `aai/prereq/detector.py` |
| Offline master installer builder (pinned wheels, bundled Python runtime for Windows, MANIFEST.json SHA-256, SBOM.json) | Implemented + verified (build) | `installer/build_installer.py` |
| Linux offline install (no network, `pip --no-index`) | **Verified** (clean environment, proxies broken on purpose) | TEST_RESULTS.md |
| Windows offline install (`INSTALL_AAI.cmd` → `install.ps1`, per-user, no admin) | Built, **not executed on Windows** | Ready to test on a Windows PC |
| Patch / update mechanism | Implemented + verified (Linux) | see below |

## Scheduling and integrations (added 2026-12-03)

| Area | Status | Evidence / notes |
|---|---|---|
| Scheduler (M5): recurring agent tasks, no overlap, no catch-up storm, kill switch, audit; API + UI | Implemented + verified | `tests/test_scheduler.py` (4), `test_api.py`, `ui_scheduler.png` |
| Connection registry (web apps, TFS); credentials only in the secret store; per-project or global; Test button | Implemented + verified | `tests/test_integrations.py`, `test_api.py` |
| Browser automation adapter (Playwright + installed Edge/Chrome): open, snapshot, click, fill, fill secret, select, screenshot, export replayable script; host allowlist blocks all other hosts; production connections read-only | Implemented + **verified with real Chromium** against a local test web app (login, cascading lookup screen, blocked third-party request, recorded script replayed and fails on a wrong password) | `tests/test_integrations.py` |
| Windows Edge channel (`msedge`) | **Not verified** (no Windows here) | Uses Playwright's standard `channel="msedge"` |
| TFS / Azure DevOps Server adapter: WIQL query, read work items, create work item, add comment (writes only with `allow_write`), PAT auth | Implemented, verified only against a **REST test double** | No TFS server reachable here; NTLM/Windows auth not supported |

## Not yet built (summary)

SOAP adapter, TFVC, CA Plex analysis, screenshot comparison, OCR, fuzz testing, cross-application data comparison,
legacy data synchronisation. See [TRACEABILITY_MATRIX.md](TRACEABILITY_MATRIX.md).

Built on 2026-12-04 (see [DELIVERY_FLOW.md](DELIVERY_FLOW.md) and [ENTERPRISE_SERVER_MODE.md](ENTERPRISE_SERVER_MODE.md)):
epics/features/stories with parent links and test plans in TFS; parallel test and UI/UX design; mock-ups with a
redesign loop (text, voice, uploaded images) in the organisation's theme; technology detail form with integrations
and developer APIs; development task plan with ticks and screen previews; security scan gate; Python Playwright
system tests; user manual as F1 help site and PDF; PostgreSQL storage for server mode (verified on PostgreSQL 16);
record-level and field-level access policies; ActiveMQ/AMQ messaging and Fuse/Camel route status; IBM DB2
connections (the last three verified against test doubles only).

## End-to-end delivery pipeline (added 2026-12-03, see END_TO_END_FLOW_ANALYSIS.md)

| Area | Status | Evidence / notes |
|---|---|---|
| Pipeline engine: 26 stages from request to production support (test design and UI/UX design in parallel); stage types agent / approval / design review / question / confirmation / TFS sync / security scan / deploy / load test / manual; evidence per stage; history kept on restart | Implemented + verified | `tests/test_pipeline.py` (7), `ui_pipeline_completed.png` |
| Requirements → user stories (with acceptance criteria) → test cases (steps + test data) as validated artifacts (`save_artifact`) | Implemented + verified with the model test double | Validation feedback lets small models correct their output |
| Push of approved stories (acceptance criteria, priority, area/iteration) and test cases (TFS steps format, test data, "Tested By" link to the story) to TFS; idempotent retry; skip only with a recorded reason | Implemented, verified against the **TFS REST test double** | Real TFS not available here |
| "Which technology?" question (.NET, Java, PHP, Node, Python or custom with its own build/test commands) | Implemented + verified in the browser | `ui_pipeline_technology_question.png` |
| UI/UX → development (task succeeds only when the chosen build/test commands pass) → independent code review (verdict) | Implemented + verified with the test double | Real model quality not verified |
| Approval-gated deployment to test and to production through administrator-defined deployment targets; health check; output recorded | Implemented + verified (local command + local HTTP server) | Real IIS/Linux server deployment depends on the organisation's deploy script |
| Automated functional/UI/API tests on the test server (agent) + built-in HTTP load test (p50/p95, throughput, errors) | Implemented + verified | JMeter not built |
| Automatic fix cycles: failed review, system test or performance → back to development with the failure details (max 3, then human) | Implemented + verified | |
| Manual testing sign-off (QA roles) — rejection sends defects back to development; product-owner acceptance | Implemented + verified | |
| Change requests: impact analysis agent → developer/technical-lead approval → re-implement → review, redeploy and all tests again | Implemented + verified | |
| Production support runbook stage | Implemented | Feeds the support assistant below |
| Voice input of the request | Implemented (see below) | Needs a speech model folder copied onto the PC |

## Voice input, production support assistant, database connections (added 2026-12-03)

| Area | Status | Evidence / notes |
|---|---|---|
| Voice input: Speak button on the Delivery Pipeline request, change requests and support chat; browser records and converts to 16 kHz WAV; server transcribes offline with faster-whisper (English, Arabic, auto-detect); text goes into the box for review; audio never stored | Implemented + verified (recording → upload → transcription path, in Chromium with a fake microphone) | `tests/test_voice.py` (4), `ui_voice_input.png`. **Actual speech recognition not verified**: no Whisper model can be downloaded here, so the recognizer was a probe. The faster-whisper engine itself is installed and imports; model loading uses its documented API with `local_files_only` |
| Voice page: shows model folder, models found, and a test recorder | Implemented | |
| Production support assistant (staff chat in AAI): answers only from the delivered app's approved docs (requirements, stories, UI/UX, runbook, test report, `docs/support/` guides), cites sources, says when it does not know; never reads source code; redacts secrets | Implemented + verified with the model test double | `tests/test_support.py` (6), `ui_support_staff_chat.png`. Answer quality depends on the local model |
| Help widget for the delivered app (one script tag): end users ask questions from the public doc set and raise tickets; channel token stored hashed; origin allow-list (CORS); rate limit; text inserted as text only (no HTML) | Implemented + verified in Chromium across two origins | `ui_support_widget.png`. Needs the AAI server reachable from users (team server mode with HTTPS) |
| Support tickets → change request into the delivery pipeline (impact analysis, approval, re-implement, retest) | Implemented + verified | `test_ticket_becomes_change_request_in_pipeline`, `ui_support_tickets.png` |
| Database connections for agents: SQL Server, Oracle, PostgreSQL, MySQL/MariaDB, SQLite; tools `db_list_tables`, `db_describe_table`, `db_query` (one SELECT, row limit, timeout, masking), `db_execute` (dev/test only, `allow_write`, audited); production = schema only by default | Implemented. **SQLite and PostgreSQL verified against real servers**; SQL Server, Oracle and MySQL **not verified** (no servers here) | `tests/test_database.py` (24), `ui_database_connection.png` (real PostgreSQL 16, read-only login) |

## AI stand-ups, blockers, agent identities (V1.0 completion, milestone 1, 2026-12-03)

| Area | Status | Evidence / notes |
|---|---|---|
| AI Scrum Master agent; meetings prepared from frozen execution facts (6 questions per agent, evidence per statement, no fabricated estimates) | Implemented + verified | `tests/test_standup.py`, `docs/AI_STANDUP_MEETINGS.md` |
| Controlled turn-taking (next/skip/select/mute/pause/end), agent-to-agent turns from real task dependencies only | Implemented + verified | `ui_standup_room.png` |
| Manager questions (EN/AR intents from facts; local model grounded on facts, says when unavailable) and permission-checked instructions | Implemented + verified | Free-form model answers not verified with a real model |
| Minutes: EN / AR (RTL) / bilingual HTML, PDF via Edge/Chromium, CSV; approval; publish action items to TFS (comment on existing #id or new Task) | Implemented + verified (TFS test double) | `standup_minutes_ar_sample.pdf` |
| Meeting memory vs the previous meeting's timestamp; asynchronous reports; schedules with time zones and reminders (no auto microphone) | Implemented + verified | |
| Blocker Management: derived from live state, resolution evidence, chains to root, cycle detection, escalation, notifications | Implemented + verified | `ui_blockers.png` |
| Agent Identity Manager (immutable id, AI badge, example team) | Implemented + verified | `ui_agent_identities.png` |
| Spoken agent replies: bundled Piper engine (EN/AR, voice per agent, male/female by identity, speed), queued playback; Windows voices as fallback | Implemented + verified with a generated test-tone voice | Real voice quality and Windows 11 audio not verified; see `docs/VOICE_ARCHITECTURE.md` |

## V1.0 completion: management, quality, enterprise and platform (2026-12-04)

Guide: [MANAGEMENT_QUALITY_PLATFORM.md](MANAGEMENT_QUALITY_PLATFORM.md).

| Area | Status | Evidence / notes |
|---|---|---|
| Management AI Command Center (EN/AR, typed or spoken; database intents with record links; local-model fallback grounded on facts; per-user history; scoped to the user's projects) | Implemented + verified (model fallback with the scripted model) | `tests/test_management.py`, `ui_command.png`, `ui_command_ar_dark.png` |
| Agent Performance Scorecard (measured only) and recommendations | Implemented + verified | `tests/test_management.py`, `ui_scorecard.png` |
| Reports: 7 kinds, HTML/PDF/CSV/Excel, EN/AR/both, schedules e-mailed to authorised users, retention, checksums | Implemented + verified (real Chromium PDF, local SMTP) | `tests/test_reports.py`, `ui_reports.png` |
| Security Testing: built-in CWE rules, bandit, semgrep (local rules), dotnet vulnerable packages; triage with reasons; findings carried across scans | Implemented + verified (built-in rules and bandit; semgrep and dotnet only when installed) | `tests/test_quality.py`, `ui_security.png` |
| Defect register, fix tasks for the Debugging and Self-Healing agent, fixed only from a passing fix task | Implemented + verified (scripted model) | `tests/test_quality.py`, `ui_defects.png` |
| Source control: Git status, branches, history, diff, commit, branch, revert, push; protected branches; merge requests approved per commit; conflicts aborted | Implemented + verified with real git (no remote server) | `tests/test_enterprise.py`, `ui_sourcecontrol.png` |
| TeamCity builds | Implemented, verified against a REST test double | `tests/test_enterprise.py`, `ui_cicd.png` |
| Enterprise Application Catalogue and Knowledge Graph (verified and inferred edges, impact, `graph_impact` tool) | Implemented + verified | `tests/test_enterprise.py`, `ui_applications.png`, `ui_graph.png` |
| Enterprise sign-in: LDAP / Active Directory, OpenID Connect (Keycloak, AD FS) with PKCE, group → role mapping | Implemented, verified against LDAP and OIDC test doubles | `tests/test_directory.py`. Real AD and Keycloak not available here |
| Offline patches: numbered, checksummed, allowed folders, version range, compile check, backup, apply, roll back | Implemented + verified on Linux | `tests/test_patches_maps.py`, `ui_versions.png` |
| Offline maps: GeoJSON and raster MBTiles, attribution, own map renderer, trip status by recorded events, map report | Implemented + verified | `tests/test_patches_maps.py`, `ui_maps.png` |
| Transport demonstration seed (`aai demo transport`) | Implemented + verified; the application itself needs a real-model pipeline run | `tests/test_demo.py`, [TRANSPORT_DEMO.md](TRANSPORT_DEMO.md) |
| Windows 11 / offline acceptance test utility (`ACCEPTANCE_TEST_AAI.cmd`, `aai acceptance`, 18 checks) | Implemented; the utility is tested, the acceptance run has **not** been executed | `tests/test_acceptance.py`, [WINDOWS_ACCEPTANCE_TEST.md](WINDOWS_ACCEPTANCE_TEST.md) |
| Requirements traceability matrix (153 rows) | Done | [TRACEABILITY_MATRIX.md](TRACEABILITY_MATRIX.md) |

## Universal Voice Orchestrator (added 2026-12-05)

| Item | Status | Evidence |
|---|---|---|
| One shared voice service: engine hub (faster-whisper + sherpa-onnx Whisper with fallback, Piper), Silero VAD, priority queues, sessions with user/project isolation | Implemented + verified | `tests/test_voice_orchestrator.py` (24 pass, incl. 3 with real models) |
| Dictation mode (🎤): continuous, incremental ~20 s pieces, waveform, duration, Stop/Cancel, editable, review of uncertain terms and values, recovery | Implemented + verified in Chromium with real recorded English speech | `docs/verification/voice/dictation_real_recording.png` |
| Conversation mode (〰): hands-free turn detection, push-to-talk, barge-in, stop speaking, pause, mute, voice/text switch, states, agent/language/voice/speed/volume/progress settings | Implemented + verified in Chromium with synthetic spoken input (EN/AR) | `conversation_en.png`, `conversation_ar.png` |
| Agentic voice: acknowledgement, records answers, task status/control, run tests, application operations, all confirmed and permission-checked; spoken progress from real task events; notification after the session ends | Implemented + verified (logic tests with scripted speech engines) | VOICE_TEST_RESULTS.md |
| Stand-up meetings by voice, each agent in its identity voice | Implemented + verified (logic) | `test_meeting_question_by_name_uses_each_agents_voice` |
| Voice Command Center page: service control, health, engines, voices + preview, devices + tests, settings, terminology, recovery, benchmark, components, package import, troubleshooting | Implemented + verified in Chromium | `voice_command_center.png` |
| Prerequisite Manager voice components with versions, licences, checksums; offline voice packages | Implemented + verified | `test_components_report_coverage_and_licences`, `test_voice_package_import_verifies_everything` |
| Benchmark utility `aai voice-benchmark` | Implemented + run on the build machine | `docs/verification/voice/benchmark_cloud_container_20261205.md` |
| Physical microphone, Windows 11 Edge/Chrome, Arabic real-speaker accuracy, Arabic female voice, GPU, 80 concurrent voice users, six demonstrations | Not verified (open acceptance tests) | VOICE_TEST_RESULTS.md, KNOWN_LIMITATIONS.md 51–59 |
