# Requirements Traceability Matrix: AAI Software Factory V1.0

Last updated: 2026-12-04. Branch `claude/project-thread-ba55is`.

The 2026-12-05 voice specification (Universal Voice Orchestrator) is traced separately in
[REQUIREMENTS_TRACEABILITY_MATRIX.md](REQUIREMENTS_TRACEABILITY_MATRIX.md).

This matrix covers every section of:

- the V1.0 completion prompt (`docs/prompts/V1_MASTER_COMPLETION_PROMPT.md`, 49 sections, IDs `C-nn`);
- the original 104-section master prompt (`docs/MASTER_REQUIREMENTS.md`, IDs `M-nnn`);
- the recommended architecture (`docs/RECOMMENDED_ARCHITECTURE.md`) and the last status report
  (`docs/IMPLEMENTATION_STATUS.md`), whose items are folded into the rows they belong to.

## Statuses

| Status | Meaning in this matrix |
|---|---|
| **Verified** | Implemented and verified: code exists and an automated test or a recorded run on this build machine exercised it. |
| **Awaiting external** | Implemented but awaiting external verification: it needs Windows 11, a real local model, a real speech model, or an organisation server (TFS, LDAP, Keycloak, TeamCity, SQL Server, DB2, ...), none of which exist in the build environment. |
| **Partial** | Partially implemented: the row says what is missing. |
| **Not implemented** | Nothing built. |
| **Blocked** | Blocked by unavailable infrastructure: it can only be built or run with infrastructure that is not available. |
| **N/A** | Not applicable, with the justification in the row. |

"Scripted model" means the scripted test double for the local model (`tests/conftest.py`). A result that was
verified only against the scripted model is never listed as verified with a real model. No row is marked
verified because a screen exists: each verified row names the test or recorded run.

Test results come from the full suite run recorded in [verification/pytest.txt](verification/pytest.txt)
(201 passed, 2 skipped on SQLite: both skipped tests need a PostgreSQL server. With AAI's own storage on PostgreSQL 16 the suite gives 202 passed, 1 skipped, recorded in [verification/pytest_postgresql.txt](verification/pytest_postgresql.txt)). The Windows 11 acceptance run
([WINDOWS_ACCEPTANCE_TEST.md](WINDOWS_ACCEPTANCE_TEST.md)) has **not** been executed: every check it covers is
listed as awaiting external verification.

Agent ids are those in `aai/agents/catalog.py`. "Platform" means the row is a service of AAI itself, not work an
agent does.

---

## Part A: V1.0 completion prompt

| ID | Requirement | Status | Source code | Responsible agent | Test case (result) | Evidence | Security considerations | Known limitations | External verification |
|---|---|---|---|---|---|---|---|---|---|
| C-01 | Continue development, preserve working functionality, analyse gaps | Verified | whole repo | Platform | full suite (pass) | `IMPLEMENTATION_STATUS.md`, `ANALYSIS_AND_RECOMMENDATIONS.md` | No regressions: every earlier test still runs | | |
| C-02 | Complete the nine pending modules | Partial | see C-03 to C-32 | | | rows below | | Modules 3, 4 and 7 have gaps listed in C-21 to C-29 | |
| C-03 | Professional AI development workspace (explorer, editor, search, checkpoints, diff review, terminal, chat, plans) | Verified | `aai/workspace/`, `aai/web/static/workspace*.js` | all developer agents | `test_workspace.py` (pass) | `ui_workspace_*.png` | Terminal limited to allow-listed executables; agents confined to the workspace | Editor is a highlighting editor, not a full IDE | Real-model chat planning |
| C-04 | Advanced local LLM management (engines, models, import, start/stop, per-agent models, monitoring) | Awaiting external | `aai/llm/manager.py`, `gguf.py`, `procinfo.py` | Platform | `test_llm_manager.py` (pass, fake llama-server) | `ui_llm_*.png` | Checksum-verified model import; only allowed hosts | Not run with a real llama.cpp, Ollama or vLLM | Acceptance checks `model_startup`, `inference` |
| C-05 | Local model benchmarking engine (graded tasks, per-agent recommendations) | Awaiting external | `aai/llm/benchmark.py` | Platform | `test_llm_manager.py` (pass, scripted model) | `ui_llm_bench.png` | Benchmark code runs in the sandboxed harness | No real model benchmarked | Run a benchmark on the PC |
| C-06 | Strengthen the proprietary agent harness | Verified | `aai/harness/` | Platform | `test_harness.py` (pass) | | Workspace confinement, no shells, argv only, minimal env, untrusted-output wrapping | | Real-model behaviour |
| C-07 | Verify all 50 agents | Partial | `aai/agents/catalog.py` | all | `test_orchestrator.py`, `test_pipeline.py` (pass, scripted model) | Agents page | Read-only profiles cannot write or execute | Every agent's tools are built and tested; the quality of each agent's work with a real model is not verified | Real-model runs |
| C-08 | AI Scrum Master agent | Verified | `aai/standup/meetings.py` (`scrum_master`) | scrum_master | `test_standup.py` (pass) | `ui_standup_*.png` | Statements carry evidence; no invented estimates | Free-form answers need a real model | Real-model meeting |
| C-09 | AI daily stand-up meeting centre (12-step preparation) | Verified | `aai/standup/` | scrum_master | `test_standup.py` (pass) | `ui_standup_overview.png` | Facts frozen from recorded history | | Acceptance check `standup` |
| C-10 | Individual agent stand-up reporting (6 questions, evidence) | Verified | `aai/standup/facts.py` | each active agent | `test_standup.py` (pass) | `ui_standup_room.png` | | | |
| C-11 | Interactive manager-to-agent communication | Partial | `aai/standup/meetings.py` | scrum_master | `test_standup.py` (pass) | | Instructions permission-checked | Intent answers verified; model answers only with the scripted model | Real-model questions |
| C-12 | Agent-to-agent meeting communication | Verified | `aai/standup/meetings.py` (edge turns) | involved agents | `test_standup.py` (pass) | | Turns only from real task dependencies | | |
| C-13 | Customisable agent identities | Verified | `aai/standup/identities.py` | Platform | `test_standup.py` (pass) | `ui_agent_identities.png` | Immutable id and AI badge | | |
| C-14 | Offline English and Arabic voice (recognition and spoken replies, male and female) | Awaiting external | `aai/voice/` (Universal Voice Orchestrator: `orchestrator.py`, `engines.py`, `vad.py`) | Platform | `test_voice.py`, `test_speech.py`, `test_voice_orchestrator.py` (pass; 3 real-engine tests with real Whisper, Piper and Silero on recorded English speech) | `ui_voice_input.png` | Audio never stored | Real Whisper ONNX and Piper models measured on the build machine; physical microphone, Windows 11, Arabic speakers and Arabic female voice open (see VOICE_TEST_RESULTS.md) | Acceptance checks `tts`, `stt` |
| C-15 | Professional AI meeting interface | Verified | `aai/web/static/standup.js` | Platform | browser run (recorded) | `ui_standup_room.png`, `ui_standup_arabic.png` | | | |
| C-16 | Meeting memory and historical comparison | Verified | `aai/standup/meetings.py` | scrum_master | `test_standup.py` (pass) | | | | |
| C-17 | Automatic minutes and management reports (EN/AR/bilingual, PDF) | Verified | `aai/standup/render.py` | scrum_master | `test_standup.py` (pass) | `standup_minutes_ar_sample.pdf` | | PDF via installed Edge/Chromium | Edge PDF on Windows |
| C-18 | Automatic blocker and dependency management | Verified | `aai/standup/blockers.py` | scrum_master | `test_standup.py` (pass) | `ui_blockers.png` | Resolution needs evidence | | |
| C-19 | Automatic stand-up scheduling | Verified | `aai/standup/meetings.py`, `aai/orchestrator/scheduler.py` | Platform | `test_standup.py` (pass) | | No automatic microphone | | |
| C-20 | Management AI Command Center | Verified | `aai/management/command_center.py`, `aai/web/static/mgmt.js` | Platform | `test_management.py` (pass) | `ui_command_ar_dark.png` | Answers scoped to the user's projects | Record text stays English in Arabic mode; free-form questions need a real model | Real-model questions |
| C-21 | Advanced automated QA and SkyGuard component reuse | Partial | `aai/integrations/browser.py`, `loadtest.py`, `aai/quality/` | playwright_automation, test_execution, database_testing | `test_integrations.py`, `test_quality.py` (pass) | `COMPONENT_REUSE_MATRIX.md` | SkyGuard used read-only | Built: Playwright automation, recording and playback, API and database testing, load testing, security scans, defects, fix and retest. Not built: screenshot comparison, OCR, fuzz testing, cross-application data comparison UI, TFS test-result sync | |
| C-22 | JMeter and performance engineering | Awaiting external | `aai/integrations/loadtest.py` | performance_testing | `test_loadtest.py` (pass; built-in engine real, JMeter/k6 stand-ins) | `PERFORMANCE_TESTING.md` | Non-production targets only, capped load | | JMeter on the PC |
| C-23 | Security testing and vulnerability management | Verified | `aai/quality/security.py` | security_testing | `test_quality.py` (pass) | `ui_security.png` | Triage needs a reason; findings carried over by fingerprint | bandit, semgrep and `dotnet list package --vulnerable` run only when installed; no DAST | |
| C-24 | Complete enterprise integrations | Partial | `aai/integrations/` | tfs_management, cicd, database_development, messaging_integration_testing | `test_integrations.py`, `test_ci_deploy.py`, `test_database.py`, `test_enterprise.py`, `test_messaging.py` (pass) | `CI_AND_DEPLOYMENT.md`, `ENTERPRISE_SERVER_MODE.md` | Credentials in the secret store only; broker sends off by default and never on production | Built: Git, merge requests with approval, TFS work items, test plans and suites (REST), Jenkins, TFS builds, TeamCity, deployments, SQL Server/Oracle/PostgreSQL/MySQL/DB2/SQLite, ActiveMQ/Artemis/AMQ 7 messaging (STOMP), Red Hat Fuse/Camel route status and queue depths (Jolokia). ActiveMQ, Fuse and DB2 verified only against test doubles. Not built: SOAP, TFVC, CA Plex | Real TFS, TeamCity, SQL Server, Oracle, DB2, ActiveMQ, Fuse |
| C-25 | Enterprise application scale and context engineering | Partial | `aai/knowledge/engine.py`, `aai/enterprise/graph.py` | Platform | `test_knowledge_security.py` (pass), `bench_indexer.py` | `bench_indexer_50k.json` | | Indexed 50k files; 2,300-screen scale not tested; semantic search needs an embedding model | Large real repository |
| C-26 | Business rules and data matrix verification | Partial | `aai/knowledge/engine.py` | business_rules_discovery, data_matrix | `test_knowledge_security.py`, `test_demo.py` (pass) | `BUSINESS_RULES_ENGINE.md` | Rules are drafts until a business analyst approves | No executable rule format; rules are verified through agent-written unit tests | |
| C-27 | Complete PDF and enterprise reporting (PDF, Excel, CSV, schedules, e-mail) | Verified | `aai/reports/engine.py` | Platform | `test_reports.py` (pass, real Chromium PDF) | `ui_reports.png` | Formula injection guarded; recipients must have access to every project | No logo in Excel | Edge PDF on Windows |
| C-28 | E-mail and approval management | Awaiting external | `aai/integrations/email.py`, `aai/approvals/` | email_approval | `test_email.py` (pass, local SMTP server) | `ui_email_*.png` | Internal domains only, no tokens in links | | Real mail server |
| C-29 | Enterprise server hardening (200 users, 80 concurrent, LDAP/Keycloak, data-level access) | Partial | `aai/security/directory.py`, `rbac.py`, `access.py`, `aai/storage/postgres.py` | Platform | `test_directory.py` (pass, LDAP and OIDC doubles), `test_access.py` (pass), full suite on PostgreSQL 16 (202 passed) | `ENTERPRISE_SERVER_MODE.md` | Escaped LDAP filters, TLS required, PKCE, state and nonce; record policies never restrict administrators | Built: PostgreSQL storage for server mode, record-level and field-level access policies, directory groups for group-level policies. Not built: multiple inference workers across servers. 80 concurrent users not load-tested | Real AD and Keycloak; load test; the organisation's PostgreSQL |
| C-30 | Intelligent service lifecycle management | Verified | `aai/cli.py`, `aai/web/server.py` | Platform | `test_api.py`, `test_windows_fixes.py` (pass) | | Port conflict detection; idle shutdown only with no active work | | Acceptance checks `service`, `restart_recovery` |
| C-31 | Offline maps and GIS | Verified | `aai/maps/engine.py`, `aai/web/static/platform.js` | Platform | `test_patches_maps.py` (pass) | `ui_maps.png` | No internet tiles; attribution required; trip status only by recorded events | Own renderer (no Leaflet); raster MBTiles only | |
| C-32 | Future patch and update management | Verified | `aai/patches/manager.py` | Platform | `test_patches_maps.py` (pass) | `ui_versions.png` | Published SHA-256, per-file checksums, allowed folders only, backup before apply | No code signature: authenticity rests on the checksum from an approved channel | Apply a patch on Windows |
| C-33 | AI project knowledge graph | Verified | `aai/enterprise/graph.py` | Platform (tool `graph_impact` for all agents) | `test_enterprise.py` (pass) | `ui_graph.png` | Inferred edges marked as inferred | Regex-level analysis, not compiler-grade | |
| C-34 | Digital enterprise application catalogue | Verified | `aai/enterprise/catalog.py` | Platform | `test_enterprise.py` (pass) | `ui_applications.png` | Verified dependencies need evidence | | |
| C-35 | AI agent performance scorecard | Verified | `aai/management/scorecard.py` | Platform | `test_management.py` (pass) | `ui_scorecard.png` | Only measured values; no invented scores | | |
| C-36 | Intelligent task and resource allocation | Partial | `aai/management/scorecard.py` (`recommend`), `aai/orchestrator/engine.py` | Platform | `test_management.py` (pass) | | | Built: dependencies, priority, one writer per project, model per agent, recommendations from the scorecard. Not built: automatic assignment by GPU availability and task complexity | |
| C-37 | Automated architecture and code quality review | Partial | agents `code_review`, `architecture` | code_review | `test_pipeline.py` (pass, scripted model) | | Reviewer profile read-only | No configurable architecture rule set; review quality depends on the model | Real-model review |
| C-38 | Legacy modernisation safety engine | Partial | agents `legacy_discovery`, `reverse_engineering`, read-only connections | legacy_discovery | `test_integrations.py` (pass) | | Production connections read-only | No historical-totals reconciliation engine beyond the Data Reconciliation agent's tools | Real legacy system |
| C-39 | Autonomous development evaluation framework | Partial | `aai/llm/benchmark.py` | Platform | `test_llm_manager.py` (pass) | | | Benchmark covers code tasks in several languages; the 12 end-to-end scenarios are not packaged as a suite | Real model |
| C-40 | Complete enterprise transport demonstration | Partial | `aai/demo/transport.py`, `aai demo transport` | all pipeline agents | `test_demo.py` (pass) | `TRANSPORT_DEMO.md` | Synthetic data only | The seed (requirements for all 19 modules, 12 rules, cascading matrix, synthetic data, map layer) is built. The application itself must be produced by the agents with a real model, which has not been done | Run the pipeline on the PC |
| C-41 | Multi-technology development verification (Java, .NET, PHP) | Blocked | `aai/pipeline/engine.py` | developer agents | none | | | Needs a real model and the JDK, .NET SDK and PHP toolchains | Run on the PC |
| C-42 | Automatic prerequisite detection and configuration | Partial | `aai/prereq/detector.py` | Platform | `test_api.py` (pass) | | No global changes | Detection verified on Linux only; offline import of SDKs is by instructions, not an importer | Run `aai prereq` on Windows |
| C-43 | Real Windows 11 and offline verification | Awaiting external | `aai/acceptance.py`, `ACCEPTANCE_TEST_AAI.cmd` | Platform | `test_acceptance.py` (pass: tests the utility, not the PC) | `WINDOWS_ACCEPTANCE_TEST.md` | Statuses separate executed results from tester answers | Not executed on Windows 11 | The full acceptance run |
| C-44 | Requirements traceability matrix | Verified | this file | | | | | | |
| C-45 | Updated application menu (18 modules, roles, EN/AR, themes, no placeholders) | Verified | `aai/web/static/app.js` (`MENU`) | Platform | browser run of every page (recorded) | `ui_*.png` | Menu by permission and every API checks permissions | | |
| C-46 | Final offline master installer | Awaiting external | `installer/` | Platform | build and checksum (pass); Linux offline install (pass) | `TEST_RESULTS.md` | MANIFEST SHA-256, SBOM, no admin | Not installed on Windows 11 | Acceptance run |
| C-47 | Persistent development and execution strategy | Verified | `docs/` | | | `IMPLEMENTATION_STATUS.md` | | | |
| C-48 | Final non-negotiable instructions (no fakes, offline, security) | Verified | whole repo | | full suite (pass) | `SECURITY_REPORT.md` | No default credentials, no CDN, no runtime downloads | | |
| C-49 | Final objective | Partial | | | | | | See the Partial and Awaiting rows | |

---

## Part B: original 104-section master prompt

Columns as in Part A. Rows whose content is covered by a Part A row point to it.

| ID | Requirement | Status | Source code | Responsible agent | Test case (result) | Evidence | Security considerations | Known limitations | External verification |
|---|---|---|---|---|---|---|---|---|---|
| M-001 | Role and responsibility | N/A | | | | | | Instruction to the developer, not a product feature | |
| M-002 | Own analysis and recommendations | Verified | `docs/ANALYSIS_AND_RECOMMENDATIONS.md` | | | | | | |
| M-003 | One complete initial delivery | Partial | | | | | | See C-49 | |
| M-004 | Proprietary software factory | Verified | `aai/` | | full suite (pass) | | | | |
| M-005 | Reuse SkyGuard QA components | Verified | `aai/llm/json_repair.py`, `aai/security/redaction.py` | | `test_harness.py` (pass) | `COMPONENT_REUSE_MATRIX.md` | SkyGuard read-only | | |
| M-006 | Enterprise scale, 2,300+ screens | Partial | `aai/knowledge/` | | `bench_indexer.py` | `bench_indexer_50k.json` | | See C-25 | Large real repository |
| M-007 | Complete SDLC | Verified | `aai/pipeline/engine.py` | all | `test_pipeline.py` (pass, scripted model) | `ui_pipeline_completed.png` | Approval gates bound to SHA-256 | Real-model quality not verified | Real model |
| M-008 | Four scenarios (maintenance, integration, modernisation, new) | Verified | `aai/orchestrator/engine.py` (`scenario`) | | `test_orchestrator.py` (pass) | | Source copied, original never modified | | |
| M-009 | Fully offline architecture | Verified | whole repo | | `test_harness.py` proxy blackhole; Linux offline install | `TEST_RESULTS.md` | No CDN, no runtime downloads | | Acceptance check `offline` |
| M-010 | Local PC first, GPU server later | Partial | `aai/config.py` | | | | | Server mode on SQLite; no PostgreSQL (C-29) | |
| M-011 | Python-based proprietary agents | Verified | `aai/agents/` | | `test_orchestrator.py` (pass) | | | | |
| M-012 | Advanced agent harness | Verified | `aai/harness/` | | `test_harness.py` (pass) | | See C-06 | | |
| M-013 | Autonomous agentic execution loop | Verified | `aai/harness/loop.py` | | `test_harness.py` (pass) | | Verification gate before finish | | Real model |
| M-014 | Universal offline LLM gateway | Awaiting external | `aai/llm/gateway.py`, `adapters.py` | | `test_gateway.py` (pass, test double) | | Allowed hosts only | | Real engine |
| M-015 | Model routing and benchmarking | Awaiting external | `aai/llm/` | | `test_llm_manager.py` (pass) | | | See C-05 | Real model |
| M-016 | Advanced context engineering | Verified | `aai/knowledge/engine.py` (`build_context`), `aai/harness/loop.py` (compression) | | `test_harness.py` (pass) | | | | |
| M-017 | Persistent application knowledge | Verified | `aai/knowledge/` | | `test_knowledge_security.py` (pass) | | | | |
| M-018 | Master orchestrator and workflow | Verified | `aai/orchestrator/` | master_orchestrator | `test_orchestrator.py` (pass) | `ui_agent_workflow.png` | | | |
| M-019 | Specialised AI agents (50) | Partial | `aai/agents/catalog.py` | all | see C-07 | | | See C-07 | Real model |
| M-020 | Fully and semi-automatic modes | Verified | `aai/orchestrator/engine.py` | | `test_orchestrator.py` (pass) | | Production always gated | | |
| M-021 | Requirements module, two options | Verified | `aai/pipeline/engine.py` | requirements | `test_pipeline.py` (pass) | | | | |
| M-022 | Requirements and prompt engineering | Verified | `aai/pipeline/artifacts.py` | requirements, user_story | `test_pipeline.py` (pass) | | | Quality depends on the model | Real model |
| M-023 | Reverse engineering from TFS | Awaiting external | `aai/integrations/tfs.py` | reverse_engineering, tfs_management | `test_integrations.py` (pass, REST double) | | PAT in secret store | NTLM not supported | Real TFS |
| M-024 | Reverse engineering from source code | Verified | `aai/knowledge/`, reverse page | reverse_engineering | `test_knowledge_security.py` (pass) | | | | |
| M-025 | Reverse engineering from running applications | Verified | `aai/integrations/browser.py` | legacy_discovery | `test_integrations.py` (pass, real Chromium) | | Host allow-list, production read-only | | Edge on Windows |
| M-026 | Reverse engineering from databases, reports, documents | Partial | `aai/integrations/database.py` | database_development | `test_database.py` (pass) | | Production schema only | Report and document parsing limited to text formats | |
| M-027 | Combined reverse engineering and modernisation advisory | Partial | modernization page, agents | modernization_advisor | `test_pipeline.py` (pass) | | | Advisory quality depends on the model | Real model |
| M-028 | Business rules discovery and management | Verified | `aai/knowledge/engine.py` | business_rules_discovery | `test_knowledge_security.py` (pass) | `BUSINESS_RULES_ENGINE.md` | | See C-26 | |
| M-029 | Complex transport business rules | Partial | `aai/demo/transport.py` | business_rules_discovery | `test_demo.py` (pass) | `TRANSPORT_DEMO.md` | | See C-40 | Real model |
| M-030 | Data matrix and cascading lookups | Verified | `aai/knowledge/engine.py` | data_matrix | `test_knowledge_security.py`, `test_demo.py` (pass) | `DATA_MATRIX_ENGINE.md` | | | |
| M-031 | Master data and lookup screens | Partial | masterdata page | master_data | browser run | | | Generated by agents for each application; AAI shows the catalogue | Real model |
| M-032 | Workflow and approval engine | Verified | `aai/approvals/` | | approvals tests, `test_autopilot.py` (pass) | | SHA-bound, requester cannot approve | | |
| M-033 | Multiple enterprise databases | Partial | `aai/integrations/database.py` | database_development | `test_database.py`, `test_messaging.py` (pass) | | | SQLite and PostgreSQL verified; DB2 built (ibm_db, verified against a driver double); SQL Server, Oracle, MySQL, DB2 unverified against real servers | Real servers |
| M-034 | Enterprise integration engine | Partial | `aai/integrations/` | integration | see C-24 | | | See C-24 | |
| M-035 | Data synchronisation with legacy applications | Not implemented | | data_migration | | | | No sync engine; the Data Migration agent can run approved scripts | |
| M-036 | Cross-application dependency and impact analysis | Verified | `aai/enterprise/catalog.py`, `graph.py` | impact_analysis | `test_enterprise.py` (pass) | | | | |
| M-037 | Legacy data migration and reconciliation | Partial | database tools | data_migration, data_reconciliation | `test_database.py` (pass) | | Writes dev/test only | No dedicated reconciliation report | Real databases |
| M-038 | Universal technology selection | Verified | `aai/pipeline/engine.py` (technology question) | | `test_pipeline.py` (pass) | `ui_pipeline_technology_question.png` | | | |
| M-039 | Java profile | Blocked | technology profiles | java developer agents | | | | See C-41 | JDK on PC |
| M-040 | .NET profile | Blocked | technology profiles | dotnet agents | | | | See C-41 | .NET SDK on PC |
| M-041 | PHP profile | Blocked | technology profiles | php agents | | | | See C-41 | PHP on PC |
| M-042 | Additional technologies and legacy toolchains | Partial | custom technology option | | `test_pipeline.py` (pass) | | | Custom build/test commands; no CA Plex | |
| M-043 | Technology version and compatibility manager | Verified | technology page | | browser run | `TECHNOLOGY_COMPATIBILITY.md` | | | |
| M-044 | Prerequisite detection | Partial | `aai/prereq/detector.py` | | see C-42 | | | See C-42 | Windows |
| M-045 | Offline dependency and SDK management | Partial | installer | | build (pass) | `OFFLINE_DEPENDENCIES.md` | Pinned wheels with SHA-256 | SDKs installed from the organisation's share by instructions | |
| M-046 | Human-readable, maintainable source | Partial | agent instructions | developer agents | | | | Depends on the model | Real model |
| M-047 | Coding standards and preferences | Partial | agent instructions, review | code_review | | | | Not configurable per organisation | |
| M-048 | Enterprise UI/UX design agent | Partial | uiux page | uiux | `test_pipeline.py` (pass) | | | Model-dependent | Real model |
| M-049 | Unique web component identifiers | Verified | AAI UI (`testid`), agent instructions | uiux, developer agents | browser runs | | | Enforced in AAI's own UI; in generated apps through instructions and review | |
| M-050 | Arabic and English | Verified | `aai/web/static/i18n*.js` | | browser runs | `ui_*_ar_dark.png` | | Some record text stays English (C-20) | |
| M-051 | Offline voice command centre | Awaiting external | `aai/voice/` | | see C-14 | | | | Acceptance `stt`, `tts` |
| M-052 | Offline map and GIS development capability | Verified | `aai/maps/` | | `test_patches_maps.py` (pass) | | | See C-31 | |
| M-053 | Enterprise reporting engine | Verified | `aai/reports/` | | see C-27 | | | | |
| M-054 | Autonomous development workspace | Verified | `aai/workspace/` | | see C-03 | | | | |
| M-055 | Build, compilation and self-healing | Verified | `aai/harness/loop.py`, `aai/quality/defects.py` | debugging_self_healing | `test_harness.py`, `test_quality.py` (pass) | | | Real toolchains not exercised | PC toolchains |
| M-056 | Independent code review agent | Verified | `code_review` agent | code_review | `test_pipeline.py` (pass) | | Read-only profile | | Real model |
| M-057 | TFS and Azure DevOps Server | Awaiting external | `aai/integrations/tfs.py`, `ci.py` | tfs_management | `test_integrations.py`, `test_ci_deploy.py` (pass, doubles) | | | | Real TFS |
| M-058 | Product management and sprint planning | Partial | sprints in `aai/standup/meetings.py` | scrum_master, product_owner | `test_standup.py` (pass) | | | No backlog board; TFS is the backlog | |
| M-059 | Source-code version control | Verified | `aai/integrations/git.py` | | `test_enterprise.py` (pass, real git) | `ui_sourcecontrol.png` | Protected branches, merges need approval tied to the commit | Remote push not tested against a real server | Real Git server |
| M-060 | TeamCity and CI/CD | Awaiting external | `aai/integrations/ci.py` | cicd | `test_ci_deploy.py`, `test_enterprise.py` (pass, doubles) | | Allowed jobs only | | Real TeamCity |
| M-061 | Automatic test server deployment | Verified | `aai/integrations/deploy.py` | deployment | `test_ci_deploy.py` (pass, local server) | | Production refused without approval | | Real servers |
| M-062 | Complete automated QA engine | Partial | see C-21 | | | | | See C-21 | |
| M-063 | Playwright automation and browser configuration | Verified | `aai/integrations/browser.py` | playwright_automation | `test_integrations.py` (pass, real Chromium) | | | Edge channel unverified | Edge on Windows |
| M-064 | Business rule and data matrix automated testing | Partial | agent tasks | unit_testing | | | | Through generated tests only | Real model |
| M-065 | Automatic defect management and correction | Verified | `aai/quality/defects.py` | debugging_self_healing | `test_quality.py` (pass) | `ui_defects.png` | | Fix quality depends on the model | Real model |
| M-066 | Cross-application data comparison | Not implemented | | data_reconciliation | | | | Only database query tools | |
| M-067 | Performance and load testing | Awaiting external | see C-22 | | | | | | JMeter |
| M-068 | Enterprise security (release requirement) | Verified | `aai/security/`, `SECURITY_REPORT.md` | | `test_knowledge_security.py`, `test_api.py` (pass), bandit, pip-audit | `verification/bandit.txt`, `pip-audit.txt` | | No external penetration test | Organisation's pen test |
| M-069 | Agent security and sandboxing | Verified | `aai/harness/policy.py` | | `test_harness.py` (pass) | | | Process sandbox, not an OS container | |
| M-070 | User login and accounts | Verified | `aai/security/auth.py`, `directory.py` | | `test_api.py`, `test_directory.py` (pass) | | PBKDF2, no default account | | Real AD |
| M-071 | Role-based and data-level access | Verified | `aai/security/rbac.py`, `aai/security/access.py` | | `test_api.py`, `test_access.py` (pass) | `ENTERPRISE_SERVER_MODE.md` | Project-level isolation in every API; record-level (group, department, owner) and field-level policies on tasks, approvals, defects, tickets, change requests and projects; hidden records answer 404 | Screen-level access is by role permission only | |
| M-072 | E-mail configuration and notifications | Awaiting external | see C-28 | | | | | | Real mail server |
| M-073 | Human approval management | Verified | `aai/approvals/` | | approvals tests, `test_autopilot.py` (pass) | `ui_pipeline_approval_document.png` | | | |
| M-074 | Change request and impact analysis | Verified | `aai/pipeline/engine.py` | impact_analysis | `test_pipeline.py` (pass) | | | | |
| M-075 | Demo and UAT | Verified | pipeline UAT stage | | `test_pipeline.py` (pass) | | QA roles only | | |
| M-076 | Automatic production deployment | Verified | `aai/integrations/deploy.py` | deployment | `test_ci_deploy.py` (pass) | | Needs human approval, unless a release manager switched that off for the project | | Real servers |
| M-077 | Documentation and user manual agent | Partial | `documentation` agent, `aai/pipeline/manual.py` | documentation | `test_pipeline.py` (pass, scripted model; real Chromium PDF) | `DELIVERY_FLOW.md` | Manual Markdown is escaped; help page has its own CSP | Published as an offline help site (English and Arabic) with F1 context help, PDFs and narrated videos. Quality model-dependent | Real model |
| M-078 | Production AI chatbot | Verified | `aai/support/` | production_chatbot | `test_support.py` (pass) | `ui_support_*.png` | Origin allow-list, hashed channel token | Answer quality model-dependent | Real model |
| M-079 | AI application operations agent | Verified | `aai/operations/registry.py` | application_operations | `test_operations_chatbot.py` (pass) | `ui_functions.png` | Changes need approval, one run per approval | | |
| M-080 | Production support agent | Verified | `aai/support/` | production_support | `test_support.py` (pass) | | | | |
| M-081 | Support ticket tracking | Verified | `aai/support/engine.py` | | `test_support.py` (pass) | `ui_support_tickets.png` | | | |
| M-082 | Continuous learning and controlled improvement | Partial | decision log, approved guides | | | | Draft guides published only after review | No model fine-tuning (by design: offline, controlled) | |
| M-083 | Enterprise dashboard | Verified | `aai/web/static/app.js` | | browser run | `ui_dashboard_ar_dark.png` | | | |
| M-084 | Live agent workflow page | Verified | workflow page, `aai/orchestrator/live.py` | | `test_people_and_agents.py`, `test_ui_projects.py` (pass) | `ui_agent_workflow.png` | | | |
| M-085 | Complete application menu | Verified | see C-45 | | | | | | |
| M-086 | Settings and administration | Verified | `aai/config.py`, settings page | | `test_api.py` (pass) | | No secrets in settings | | |
| M-087 | Intelligent application service management | Verified | see C-30 | | | | | | Windows |
| M-088 | Desktop shortcut and web launcher | Awaiting external | `installer/scripts/install.ps1`, `aai launch` | | Linux launch (pass) | | | | Acceptance `shortcut` |
| M-089 | Task scheduler and continuous execution | Verified | `aai/orchestrator/scheduler.py` | | `test_scheduler.py` (pass) | `ui_scheduler.png` | No catch-up storm | | |
| M-090 | GPU resource management | Partial | `aai/llm/procinfo.py`, gpu page | | `test_llm_manager.py` (pass) | | | NVIDIA only (nvidia-smi); no scheduling by VRAM | GPU on PC |
| M-091 | Agent recovery and checkpoints | Verified | `aai/orchestrator/engine.py` (`recover`), `aai/workspace/checkpoints.py` | | `test_orchestrator.py` (pass) | | | | Acceptance `restart_recovery` |
| M-092 | Audit and compliance | Verified | `aai/security/audit.py` | | `test_knowledge_security.py` (pass) | | SHA-256 hash chain | | |
| M-093 | Backup and restore | Verified | `aai/backup.py` | | `test_api.py`, `test_acceptance.py` (pass) | | No secrets in backups | | Acceptance `backup_restore` |
| M-094 | Complete offline master installer | Awaiting external | see C-46 | | | | | | Windows |
| M-095 | Patch and version management | Verified | see C-32 | | | | | | |
| M-096 | Enterprise quality gates | Verified | verification gate, approvals, security scan | | `test_harness.py`, `test_pipeline.py` (pass) | | | | |
| M-097 | Transport demonstration | Partial | see C-40 | | | | | | |
| M-098 | Multi-technology verification | Blocked | see C-41 | | | | | | |
| M-099 | Large application scalability verification | Partial | `tests/bench_indexer.py` | | 50k-file index benchmark | `bench_indexer_50k.json` | | No 80-user load test | Server |
| M-100 | Final offline and security verification | Awaiting external | see C-43, M-068 | | | | | | Acceptance run |
| M-101 | Final deliverables | Partial | installer, docs | | | | | See Awaiting rows | |
| M-102 | Persistent development documentation | Verified | `docs/` | | | | | | |
| M-103 | Non-negotiable rules | Verified | see C-48 | | | | | | |
| M-104 | Final objective | Partial | see C-49 | | | | | | |

## Part C: delivery flow requested by the product owner (2026-12-04)

The flow is described in [DELIVERY_FLOW.md](DELIVERY_FLOW.md). Narrated manual videos in English and Arabic were
added on 2026-12-04 at the product owner's request (F-17).

| ID | Step | Status | Code | Tests / evidence | Missing or external |
|---|---|---|---|---|---|
| F-01 | Voice requirement becomes the requirements specification | Awaiting external | `aai/voice/`, pipeline stage `requirements` | `test_voice*.py`, `test_pipeline.py` (pass, scripted model) | A real Whisper model and a real local LLM |
| F-02 | Epics, features, user stories, acceptance criteria and details in TFS, linked parent/child | Awaiting external | `aai/integrations/tfs.py`, `PipelineEngine._tfs_epics_features` | `test_pipeline.py::test_full_lifecycle_to_production` (pass, TFS double checks Epic → Feature → Story links) | A real TFS / Azure DevOps Server |
| F-03 | After BA approval, test design and UI/UX design run in parallel | Verified | `aai/pipeline/engine.py` (group `design`, tracks `tests` and `ui`) | `test_pipeline.py` (pass) | |
| F-04 | Test plan, test cases and test data; plan and suites in TFS | Awaiting external | `create_test_plan`, `create_suite`, stage `tfs_test_plan` | `test_pipeline.py` (pass, TFS double) | A real TFS |
| F-05 | Screen-wise mock-ups for approval; redesign from text, voice or uploaded images; organisation theme and colours | Verified | `validate_mockup`, `design_feedback`, `design` settings | `test_pipeline.py` (pass), `verification/ui_pipeline_design_review.png` | Describing uploaded images needs a vision-capable local model (said honestly when none is configured) |
| F-06 | Developer chooses the technology (.NET, Java, PHP, Node, Python, custom) | Verified | stage `technology` | `test_pipeline.py`, `verification/ui_pipeline_technology_details.png` | |
| F-07 | Detail form per technology: framework, version, data access, architecture, coding style, database | Verified | `TECH_DETAILS`, `COMMON_DETAILS`, `check_details` | `test_pipeline.py::test_technology_details_validation` (pass) | |
| F-08 | Integration choices (REST, SOAP, Fuse/Camel, ActiveMQ/JMS, Kafka, outbox, files) and developer-supplied APIs | Verified | `COMMON_DETAILS["integration"]`, `api_specs` | `test_pipeline.py` (pass) | |
| F-09 | "Start generating": the agent reads requirements, tests and test data, writes the code, builds, tests and fixes itself | Awaiting external | stage `development` | `test_pipeline.py` (pass, scripted model; build and test commands really run) | A real local model; quality on large applications unmeasured |
| F-10 | Two-pane progress: task breakdown with ticks and screen previews | Verified | `/api/pipelines/{id}/screens`, pipeline page | `test_pipeline.py::test_pipeline_screens_api_previews_and_design_upload` (pass), browser check | |
| F-11 | Agent reports done; deployment to the test server needs human confirmation | Verified | stages `approve_test_deploy`, `deploy_test` | `test_pipeline.py` (pass) | |
| F-12 | On the test server: Python Playwright scripts, functional, end-to-end UI, security and performance tests; issues go back to the developer | Awaiting external | stages `security_scan`, `system_test`, `performance` | `test_pipeline.py::test_security_findings_and_failed_tests_go_back_to_development` (pass) | A real test server and a real model writing the scripts |
| F-13 | Product owner demo; change request → impact analysis → developer approval → same cycle | Verified | `create_change_request`, stage `po_acceptance` | `test_pipeline.py` (pass) | |
| F-14 | PDF user manual and F1 help site in the application before production, in English and Arabic, with screenshots | Verified | `aai/pipeline/manual.py`, stage `publish_manual` | `test_pipeline.py` (pass, real Chromium PDFs; help site checked in a real browser) | Manual content quality depends on the model |
| F-15 | Production deployment with approval, then AI support embedded in the application | Verified | stages `approve_production`, `deploy_production`, `support_handover`; `aai/support/` | `test_pipeline.py`, `test_operations_chatbot.py` (pass) | Real production server |
| F-16 | Applications of 300 to 700 pages with rules and data matrices, with correct TFS links | Partial | pipeline + business rules and data matrix (`aai/knowledge/engine.py`, `BUSINESS_RULES_ENGINE.md`, `DATA_MATRIX_ENGINE.md`) | TFS link structure verified on the double | Never run at that scale with a real model; no measurement of page throughput yet |
| F-17 | Narrated user-manual video, one in English and one in Arabic; F1 asks for the language and shows the text-and-photo manual and the video in that language | Verified | `aai/pipeline/manual_video.py`, `aai/pipeline/manual.py`, `aai/reports/pdf.py::html_to_pngs`, stage `publish_manual` | `test_manual_video.py`, `test_pipeline.py` (pass: H.264/AAC MP4 per language, WebVTT subtitles, chapters, RTL Arabic page, stage stops without a voice) | Real Piper voices on the target PC; videos are narrated slides, not screen recordings |

## Summary

| Status | Part A (49) | Part B (104) | Part C (16) |
|---|---|---|---|
| Verified | 26 | 59 | 10 |
| Awaiting external | 7 | 11 | 5 |
| Partial | 15 | 27 | 1 |
| Not implemented | 0 | 2 | 0 |
| Blocked | 1 | 4 | 0 |
| N/A | 0 | 1 | 0 |

The counts are recomputed by `python -c` over this file in the release check; if a row changes, recount.
