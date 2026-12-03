# Implementation Status — AAI Software Factory V1.0 (development build 1.0.0-dev)

Last updated: 2026-12-03. Branch `claude/project-thread-ba55is`.

This file is the single source of truth for **what exists and how it was verified**. Legend:

- **Implemented + verified**: code exists and an automated test or a recorded manual run exercised it (evidence linked).
- **Implemented, not verified on target**: code exists and runs here, but was not exercised in the real target environment.
- **Planned**: not built. The UI shows these menus as "Planned" and the API does not pretend they exist.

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
| Managed start of llama-server / Ollama by AAI | Planned (M4) | |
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
| Agent catalog: 50 logical agents across 7 capability profiles | Implemented | `aai/agents/catalog.py`. 38 run with no adapter. Legacy Discovery, Playwright Automation and TFS Management become available once a connection is configured. The other 9 still need unbuilt adapters (databases, JMeter, CI, deployment, chatbot, SMTP, function registry) and are shown as unavailable |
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
| Development Workspace chat, Voice Command Center, Maps, Reports, QA pages | Planned (menus labelled Planned) | IMPLEMENTATION_PLAN.md |

## Operations and installer

| Area | Status | Evidence / notes |
|---|---|---|
| CLI: init, create-admin, serve, launch, stop, status, prereq, index, backup, restore, verify-audit | Implemented + verified on Linux | |
| Prerequisite manager (detects existing Git, JDK, Maven, Gradle, .NET, MSBuild, PHP, Composer, Node, Python, sqlcmd, DB2, Edge, Chrome, Ollama, NVIDIA GPU) | Implemented; detection verified on Linux only | `aai/prereq/detector.py` |
| Offline master installer builder (pinned wheels, bundled Python runtime for Windows, MANIFEST.json SHA-256, SBOM.json) | Implemented + verified (build) | `installer/build_installer.py` |
| Linux offline install (no network, `pip --no-index`) | **Verified** (clean environment, proxies broken on purpose) | TEST_RESULTS.md |
| Windows offline install (`INSTALL_AAI.cmd` → `install.ps1`, per-user, no admin) | Built, **not executed on Windows** | Ready to test on a Windows PC |
| Patch / update mechanism | Planned (M12) | |

## Scheduling and integrations (added 2026-12-03)

| Area | Status | Evidence / notes |
|---|---|---|
| Scheduler (M5): recurring agent tasks, no overlap, no catch-up storm, kill switch, audit; API + UI | Implemented + verified | `tests/test_scheduler.py` (4), `test_api.py`, `ui_scheduler.png` |
| Connection registry (web apps, TFS); credentials only in the secret store; per-project or global; Test button | Implemented + verified | `tests/test_integrations.py`, `test_api.py` |
| Browser automation adapter (Playwright + installed Edge/Chrome): open, snapshot, click, fill, fill secret, select, screenshot, export replayable script; host allowlist blocks all other hosts; production connections read-only | Implemented + **verified with real Chromium** against a local test web app (login, cascading lookup screen, blocked third-party request, recorded script replayed and fails on a wrong password) | `tests/test_integrations.py` |
| Windows Edge channel (`msedge`) | **Not verified** (no Windows here) | Uses Playwright's standard `channel="msedge"` |
| TFS / Azure DevOps Server adapter: WIQL query, read work items, create work item, add comment (writes only with `allow_write`), PAT auth | Implemented, verified only against a **REST test double** | No TFS server reachable here; NTLM/Windows auth not supported |

## Not yet built (summary)

Git branch/PR workflow adapter, build adapters (Maven/Gradle/MSBuild/dotnet as
first-class tools rather than allowlisted commands), database adapters (SQL Server, DB2, Oracle, PostgreSQL),
QA engine beyond browser automation (test case management, comparison/OCR), JMeter, security testing, Red Hat Fuse/ActiveMQ, voice, maps, PDF reporting, email, PostgreSQL storage for server mode, LDAP/AD sign-in, patch installer. See
IMPLEMENTATION_PLAN.md for order and FUTURE_ENHANCEMENT_BACKLOG.md.

## End-to-end delivery pipeline (added 2026-12-03, see END_TO_END_FLOW_ANALYSIS.md)

| Area | Status | Evidence / notes |
|---|---|---|
| Pipeline engine: 21 stages from request to production support; stage types agent / approval / question / confirmation / TFS sync / deploy / load test; evidence per stage; history kept on restart | Implemented + verified | `tests/test_pipeline.py` (4), `ui_pipeline_completed.png` |
| Requirements → user stories (with acceptance criteria) → test cases (steps + test data) as validated artifacts (`save_artifact`) | Implemented + verified with the model test double | Validation feedback lets small models correct their output |
| Push of approved stories (acceptance criteria, priority, area/iteration) and test cases (TFS steps format, test data, "Tested By" link to the story) to TFS; idempotent retry; skip only with a recorded reason | Implemented, verified against the **TFS REST test double** | Real TFS not available here |
| "Which technology?" question (.NET, Java, PHP, Node, Python or custom with its own build/test commands) | Implemented + verified in the browser | `ui_pipeline_technology_question.png` |
| UI/UX → development (task succeeds only when the chosen build/test commands pass) → independent code review (verdict) | Implemented + verified with the test double | Real model quality not verified |
| Approval-gated deployment to test and to production through administrator-defined deployment targets; health check; output recorded | Implemented + verified (local command + local HTTP server) | Real IIS/Linux server deployment depends on the organisation's deploy script |
| Automated functional/UI/API tests on the test server (agent) + built-in HTTP load test (p50/p95, throughput, errors) | Implemented + verified | JMeter not built |
| Automatic fix cycles: failed review, system test or performance → back to development with the failure details (max 3, then human) | Implemented + verified | |
| Manual testing sign-off (QA roles) — rejection sends defects back to development; product-owner acceptance | Implemented + verified | |
| Change requests: impact analysis agent → developer/technical-lead approval → re-implement → review, redeploy and all tests again | Implemented + verified | |
| Production support runbook stage | Implemented | AI support chat for the delivered app not built (M13) |
| Voice input of the request | **Not built** (M8) | Type or paste the request; offline speech models must be supplied |
