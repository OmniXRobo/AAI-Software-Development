# Test Results

The results of version 1.1.0 are in [ACCEPTANCE_REPORT_V1.1.0.md](ACCEPTANCE_REPORT_V1.1.0.md). This page keeps the results of the
earlier builds.

Date: 2026-12-02. Environment: Linux x86_64 container, Python 3.13, no GPU, no internet access to model hosts.
Raw outputs are kept in `docs/verification/`.

## 1. Automated tests — 204 passed, 2 skipped (2026-12-04, manual videos)

`python -m pytest -q` → `204 passed, 2 skipped` ([pytest.txt](verification/pytest.txt)). Both skipped tests need a
PostgreSQL server. With `AAI_TEST_POSTGRES` pointing at a local PostgreSQL 16, AAI's own storage runs on PostgreSQL
for every test: `205 passed, 1 skipped` ([pytest_postgresql.txt](verification/pytest_postgresql.txt)).

New in the manual-video run:

| File | Tests | Covers |
|---|---|---|
| `tests/test_manual_video.py` | 3 | sentence groups for subtitles (English and Arabic punctuation, long sentences split); slide HTML right to left for Arabic, escaped, theme colour checked; a real H.264/AAC encode with a synthetic voice: video and audio streams, duration, WebVTT cues, chapters, errors when there is nothing to narrate or the browser misses a slide |
| `tests/test_pipeline.py` (changed) | 7 | the documentation agent writes the English and Arabic manuals with screenshots; "Publish the user manual" stops when the Arabic voice is missing and succeeds after it is installed and the stage is retried; language choice page, English and Arabic (right to left) pages with photos, video, subtitles and "play this part" links; two PDFs; two MP4 files read back with their streams |

The help site was also opened in a real Chromium: the language choice keeps the section (`#trip-search`), the
Arabic video loads, and the next visit goes straight to the remembered language. The real English and Arabic Piper
voices were not available in the build environment (synthetic test voices were used), so how they sound has to be
checked on the target PC.

Earlier in the same day (delivery flow and server mode):

New in this run:

| File | Tests | Covers |
|---|---|---|
| `tests/test_pipeline.py` | 7 | Epic → Feature → Story hierarchy in TFS (parent links checked), test plan with feature and requirement suites; test design and UI/UX design in parallel after BA approval; mock-up validation; designer redesign from text and an uploaded image (wrong role refused, design approval invalidated); technology detail form validation; security findings and failed system tests back to development; manual published as help site + F1 script + real Chromium PDF with escaped Markdown; screens API, sandboxed mock-up preview headers, path traversal and wrong upload types refused |
| `tests/test_messaging.py` | 5 | broker configuration rules (no sends or receives on production, destination patterns); STOMP client against a STOMP broker double over a real socket (receipts, ACK, header escaping, NUL in bodies, bad login); Jolokia Camel routes and queue depths, write requests refused; Messaging Integration Testing Agent end to end (send refused until allowed, other destinations refused, round trip, audit); DB2 connection string, SYSCAT catalogue and timeout through a driver double |
| `tests/test_access.py` | 3 | policy validation; group, owner, department and field-level policies over the API (administrators unrestricted, hidden records answer 404, disabling a policy); directory groups kept as short names |
| `tests/test_postgres.py` | 2 | SQL and DDL translation; live PostgreSQL: ids, case-insensitive unique user names, rollback, idempotent migrations |

Not run against real servers: TFS, ActiveMQ, Fuse, DB2 (test doubles only). Starting a local ActiveMQ broker was
not allowed in the build environment.

| File | Tests | Covers |
|---|---|---|
| `tests/test_gateway.py` | 10 | routing, fallback chain, retries, capability checks, concurrency limits, allowed hosts, usage, health, OpenAI + Ollama wire formats |
| `tests/test_harness.py` | 15 | tool loop, path confinement, symlink escape, `.git` protection, shell/absolute-path refusal, allowlist, verification gate, loop detection, error bounds, untrusted wrapping, redaction, native tool calls |
| `tests/test_orchestrator.py` | 13 | queue, DAG deps, one writer per project, approvals gating, pause/resume/cancel/retry, kill switch, recovery and checkpoint resume, unavailable agents fail honestly |
| `tests/test_knowledge_security.py` | 10 | indexing, incremental re-index, search, impact, rules versioning/conflicts, data matrix ordering, passwords, audit chain tamper detection |
| `tests/test_api.py` | 14 | sign-in, CSRF, RBAC, project/task flows, approvals over HTTP, settings secret rejection, LLM config replace, backup/restore, schedules, connections (secrets hidden) |
| `tests/test_pipeline.py` | 4 | full lifecycle to production: stories with acceptance criteria and test cases with steps/test data in TFS (linked), role checks at every gate, technology answer, verified build, review verdict, real deploy command + health check, real load test, manual + PO sign-off, production approval and deploy, audit chain; change request (impact → developer approval → rebuild, new test-deploy approval); failed system test returns to development with details; missing TFS blocks honestly and skip is recorded |
| `tests/test_scheduler.py` | 4 | due runs create real tasks, no overlap, no catch-up storm, kill switch, disable, validation, approval gates still apply |
| `tests/test_integrations.py` | 8 | **real Chromium** against a local legacy web app: discovery agent signs in with stored credentials (never exposed), sees the lookup screen, third-party request blocked, other-host navigation refused, screenshot saved; automation agent records a script that replays successfully and fails with a wrong password; production connection blocks clicks; connection Test reports real HTTP status; TFS query/create/comment against a REST test double, writes refused unless allowed |
| `tests/test_standup.py` | 6 | stand-up facts from real task history (failure then fix, files, verification, dependencies), controlled turns, dependency turns, EN/AR answers, no-model honesty, permission-checked instructions, minutes (Arabic HTML, CSV), TFS publishing, meeting memory, blocker resolution evidence and escalation, schedules, API |
| `tests/test_workspace.py` | 5 | explorer, editor, search, safe paths (`..` and `.git` refused); checkpoint before an agent task; accept selected blocks, reject a file, revert, safety checkpoint undo; writes, reviews and commands refused while a task runs; chat answers and the example "stop … and investigate …" instruction turned into a confirmed plan (pause + new task); API permissions |
| `tests/test_windows_fixes.py` | 9 | every dependency pinned and its wheel present (build check fails otherwise); Edge/Chrome (incl. Beta) found in Program Files without PATH; C++ runtime prerequisite; start-up crash explained with exit code and log tail; native libraries probed in a child process; password message; unattended install and uninstaller scripts; "1 agent" wording; follow-up questions answered by the model when one is available |; busy port (another program answering) moves AAI to the next free port and saves it
| `tests/test_llm_manager.py` | 7 | GGUF header metadata; engine detection; register/remove models and routes (default required, unknown refused, model in use kept); offline import refuses a wrong SHA-256; managed llama-server (fake) start/stop with audit, 127.0.0.1 only, pid reuse never stops another process, busy port refused, shared endpoint never taken over; tokens/s and context use from usage; benchmark with a good and a bad scripted model (real graders, recovery after one retry, toolchain-missing tasks skipped, recommendations); strict graders; API permissions
| `tests/test_email.py` | 9 | against a real local SMTP server: validation; connection test sends nothing; internal domains only; header injection; secret redaction; partial delivery reported; hourly limit; unreachable server fails and is logged; password never sent without encryption; approval e-mails go only to authorised approvers of the project (not the requester) with a sign-in link and no token; notifications copied to e-mail; Email and Approval Agent available with its tools, other-project approvals refused; API permissions and user e-mail
| `tests/test_loadtest.py` | 3 | agent unavailable without a test target and available with one; built-in load test against a real local HTTP server (pass, and fail on 50 % errors), result saved and audited; production and unknown targets, oversize load and absolute URLs refused; JMeter plan and k6 script runs (stand-in executables writing real JTL / summary formats), plans and scripts addressing other hosts refused, files outside the workspace refused
| `tests/test_ci_deploy.py` | 3 | Jenkins (REST double): connection validation, CI/CD agent available, job list, start refused until allowed, only listed jobs, start with parameters and CSRF crumb, build status, log with secrets redacted, audit; TFS builds (REST double): list, queue, status, builds of other definitions refused; Deployment agent: available with a non-production target, production refused, real command deploys and health check passes, failing command reported with exit code, health check, audit
| `tests/test_operations_chatbot.py` | 4 | Production Chatbot Agent: documentation search, unanswered question from a real assistant run, ticket linked to the conversation, draft guide not served to users; business functions: definition and parameter validation (no hosts in paths, no shell pieces, no program parameter), read call with bearer secret, path-traversal parameter refused, change call needs approval, other parameters or reused approval refused, response redacted; command functions and the HTTP API incl. approval detail and approval by another person
| `tests/test_speech.py` | 2 | real Piper engine with a generated test-tone voice: English and Arabic phonemes, diacritizer, WAV output, voice and gender choice, settings override, API voice from the agent identity |
| `tests/test_voice.py` | 4 | WAV validation (format, length), model discovery (incomplete folders ignored), language handling, API permissions, `Permissions-Policy`, spoken text not written to the audit log; faster-whisper engine installed |
| `tests/test_support.py` | 6 | doc chunking and ranking, public vs staff document sets, source code never used, secrets redacted, grounded answer with citations, "not in documentation" handling, conversation ownership, model failure reported (not faked), no model call without docs; widget channel: hashed token, CORS origin check, wrong token/origin refused, rate limit 429, tickets, disable; ticket → change request in the pipeline |
| `tests/test_database.py` | 24 | read-query checker (allowed and 11 blocked forms incl. data-modifying CTE, SELECT INTO, FOR UPDATE, pg_sleep, OPENROWSET, file reads), write checker, config validation (production schema-only, never writable); SQLite read-only session, masking, row limit, timeout; agent run: list/describe/query, DELETE refused, write refused then allowed and audited; production schema only; **real PostgreSQL 16**: tables, keys, read-only session refuses CREATE even for a login that could write, statement timeout |
| `tests/test_management.py` | 5 | Command Center intents from the database with record links, project scoping, model fallback grounded on facts (scripted model) and honest answer without a model; scorecard measures from recorded tasks, test-command detection, recommendations; API permissions |
| `tests/test_reports.py` | 5 | every report kind in HTML, CSV (BOM), Excel (right-to-left, charts, formula-injection guard) and a **real Chromium PDF**; checksum on download; schedules (next run, recipients must have access to every project), e-mail with attachment to a local SMTP server, retention cleanup; API permissions |
| `tests/test_quality.py` | 3 | built-in security rules on Java, C#, PHP and Python samples, bandit, fingerprints keep triage across scans, fixed findings, triage reason required; defects: flow, finding → defect, fix task for the Debugging agent, fixed only after the fix task passes; agent tools; API permissions |
| `tests/test_enterprise.py` | 5 | real git: init, commit, branches, protected branches, merge request approval bound to the commit, conflict aborted and reported, revert, busy workspace refused; TeamCity (REST double); application catalogue with evidence-backed dependencies; knowledge graph edges, impact and the `graph_impact` tool; stage pages; API permissions |
| `tests/test_directory.py` | 4 | LDAP (test double): escaped filters, empty password refused, TLS required, group → role mapping, unmapped users refused; OpenID Connect (test double): PKCE, state and nonce checks, group mapping; sign-in API |
| `tests/test_patches_maps.py` | 4 | patch verify, apply (backup), rollback, sequential numbering, version range, unsafe paths and tampered files refused; GeoJSON validation and attribution, MBTiles tiles (TMS flip), trip status by events, map report; API permissions |
| `tests/test_demo.py` | 2 | transport demonstration seed: requirements, synthetic data, 12 draft rules, cascading matrix order, map layer, no fake tasks; pipeline start |
| `tests/test_acceptance.py` | 2 | the acceptance utility against the scripted model: executed checks pass, tester answers reported as confirmed, excluded and unavailable checks never reported as passed, Markdown report |

**About the model test double:** every test that needs an LLM uses `FakeModelServer` (a scripted
OpenAI/Ollama-compatible responder over `httpx.MockTransport`). This proves the harness and gateway logic; it
does **not** prove that a real local model produces good code.

## 2. End-to-end UI run (Chromium, Playwright)

Real AAI server + a scripted OpenAI-compatible fake model on 127.0.0.1. Sequence observed in the Agent
Workflow page from persisted events:

1. Developer agent wrote code and called `finish` → **rejected**: verification `pytest` exited 5 (no tests).
2. Agent added tests, re-ran verification → exit 0 → task **succeeded**.

Screenshots: [ui_agent_workflow.png](verification/ui_agent_workflow.png),
[ui_integration.png](verification/ui_integration.png) (connection Test: the first connection shows the honest
failure when no browser is found, the second succeeds), [ui_scheduler.png](verification/ui_scheduler.png),
[ui_dashboard_ar_dark.png](verification/ui_dashboard_ar_dark.png) (Arabic, RTL, dark theme).

## 2b. Local LLM Manager in Chromium (2026-12-03)

Real AAI server, a **fake llama-server** script (answers health and model list only) and a **scripted
OpenAI-compatible test double** as a "shared" endpoint with two models (`good`, `bad`). Observed: engines and
GGUF header details listed; a model process added, started (pid, RAM, log) and stopped from the page; a benchmark
on 7 categories ran with real graders (good 0.643 overall, bad 0.343; Java scored 0 for both because the double
gives no Java answer); the Apply button set the recommended model for the Backend Development Agent
(`["good","bad"]`); Arabic dark view. These numbers describe the test double, not a model. Screenshots:
`verification/ui_llm_overview.png`, `ui_llm_models.png`, `ui_llm_processes.png`, `ui_llm_bench.png`,
`ui_llm_routing.png`, `ui_llm_overview_ar_dark.png`.

## 2c. E-mail in Chromium (2026-12-03)

Real AAI server and a local SMTP test server. Observed: `smtp` connection created and tested from the
Integration Manager; test e-mail delivered; an external address refused with a message; a user's e-mail set on the
Users page; a new approval e-mailed to the business analyst with the link to `#/approvals/1`; the reminder button
sent a second e-mail; the Email and Approval Agent became available. Screenshots: `verification/ui_email_integration.png`,
`ui_email_approval.png`.

## 3. Indexer benchmark (synthetic enterprise-shaped repository)

`python tests/bench_indexer.py --files N` (Java services, C# controllers, PHP screens, SQL; generated, not real code).

| Metric | 10,000 files (302k lines) | 50,000 files (1.5M lines) |
|---|---|---|
| Full index | 2.4 s (126k symbols) | 11.6 s (625k symbols) |
| No-op re-index | 0.32 s | 1.10 s |
| One changed file | 0.26 s | 1.06 s |
| 10 % of files changed | 0.56 s | 2.86 s |
| Keyword search | 9.4 ms | 33 ms |
| Symbol lookup | 0.01 ms | 0.02 ms |
| Context build | 4.5 ms | 18.8 ms |
| Database size | 41 MB | 194 MB |
| Peak RSS | 29 MB | 52 MB |

Raw: [bench_indexer_10k.json](verification/bench_indexer_10k.json), [bench_indexer_50k.json](verification/bench_indexer_50k.json).

## 4. Installer

| Check | Result |
|---|---|
| Build Windows package (`--target win_amd64`, bundled Python 3.12.10 runtime) | Built: ~65 MB (Playwright driver included, no browser), MANIFEST + SBOM |
| Build Linux package (`--target manylinux2014_x86_64 --no-runtime`) | Built: ~63 MB; needs glibc 2.28+ (greenlet wheel) |
| Clean offline Linux install: `env -i`, proxies pointed at a dead port, `pip --no-index` | **Passed**: install → init → create-admin → launch on port 8791 → sign-in → stop |
| Repeat on 2026-12-03 with the Playwright adapter (Python 3.12, `env -i`, dead proxy, `--no-index`) | **Passed**: all 30 packages installed from the bundle, init, create-admin; the installed package launched a browser |
| Windows install (`INSTALL_AAI.cmd`), first real test reported 2026-12-03: Windows Server 2022, CPU only, llama.cpp with qwen2.5-coder-1.5b, package from commit 1a990f0 | Install, sign-in, a real-model agent task and a stand-up worked **after workarounds**. Found: missing piper-tts/tzdata/pathvalidate wheels (install failed at step 7); old C++ runtime broke onnxruntime and could crash the service; Edge not detected; step 12 waited for input when unattended; uninstaller missed a redirected Desktop and left program files; "1 agents" wording; a follow-up stand-up question got a fixed summary. All fixed in the next package (see below); the fixed package has not yet been re-run on Windows |
| Package check after the fixes (Linux build host) | All 22 pinned requirements and every `pyproject.toml` dependency have wheels; `pip install --dry-run --no-index --platform win_amd64` resolves the full set offline; C++ runtime 14.51 DLLs present in `runtime/python` |

## 5. Security scans

| Tool | Result |
|---|---|
| bandit (own code) | 0 high, 8 medium (7 × B608 SQL strings built only from constant clauses and placeholders, values always bound as parameters; identifiers validated — reviewed, false positives; B104 is a string comparison with `0.0.0.0`, not a bind), 12 low (subprocess use with argv lists incl. the admin-defined deployment command, `try/except/pass` on cleanup) — [bandit.txt](verification/bandit.txt) |
| pip-audit (pinned requirements incl. voice and database drivers) | No known vulnerabilities found — [pip-audit.txt](verification/pip-audit.txt) |

## 6. Not tested (see KNOWN_LIMITATIONS.md)

Real Ollama / vLLM / llama.cpp models; real speech recognition (no Whisper model available); SQL Server, Oracle and MySQL servers; GPU; Windows install, Credential Manager and the Edge channel; a real TFS server; real Java/.NET/PHP
builds by agents on enterprise code; multi-user server mode behind TLS.

## 7. Delivery pipeline in the browser (2026-12-03)

Real AAI server, real Chromium, scripted OpenAI-compatible model test double, local "test/production server"
(HTTP) and a deployment command; seven users with different roles acting through the API. The pipeline went
from the typed request through all 21 stages to `completed` (TFS stages skipped with a recorded reason because
no TFS server exists here). Screenshots: [ui_pipeline_completed.png](verification/ui_pipeline_completed.png),
[ui_pipeline_technology_question.png](verification/ui_pipeline_technology_question.png),
[ui_pipeline_approval_document.png](verification/ui_pipeline_approval_document.png),
[ui_pipeline_arabic.png](verification/ui_pipeline_arabic.png).

## 8. Voice, support assistant and database connections in the browser (2026-12-03)

Real server, Chromium via Playwright:

- **Voice**: Chromium with a fake microphone. Speak → 3 s recording → Stop: the page sent a 16 kHz WAV, the server
  received 3.1 s of audio with a non-zero level, and the text was appended to the request box
  ([ui_voice_input.png](verification/ui_voice_input.png)). The recognizer was a probe that reports what it
  received, because no Whisper model is available here.
- **Support assistant**: staff chat answered "How do I cancel a booking?" from REQUIREMENTS.md with a citation and
  refused "weather in Dubai" as not documented ([ui_support_staff_chat.png](verification/ui_support_staff_chat.png)).
  A channel was created for `http://127.0.0.1:8098`; a stand-in delivered app on that origin embedded the snippet;
  the widget answered from the FAQ, declined an off-topic question and raised ticket #1
  ([ui_support_widget.png](verification/ui_support_widget.png)), which appeared on the Support page
  ([ui_support_tickets.png](verification/ui_support_tickets.png)). Model: scripted test double that quotes the
  retrieved excerpt.
- **Database**: a PostgreSQL connection was created through the Database Manager form with a SELECT-only login;
  Test reported "Connected to postgresql; 2 tables/views visible; read-only session"
  ([ui_database_connection.png](verification/ui_database_connection.png)).

## 9. AI stand-up meetings in the browser (2026-12-03)

Real server and orchestrator; a scripted model test double produced the task history (real files and real
verification commands), then the model was made unavailable. Screenshots: `ui_standup_room.png` (cards and
transcript), `ui_standup_arabic.png` (Arabic transcript of a bilingual meeting), `ui_standup_minutes.png` (ended,
minutes approved), `ui_blockers.png` (chain to root blocker), `ui_agent_identities.png`, `ui_standup_overview.png`.
The Arabic PDF minutes (`standup_minutes_ar_sample.pdf`) were rendered by Chromium. No console errors other than
the expected 401 before sign-in.

## 10. Development Workspace in the browser (2026-12-03)

Real server and orchestrator; a scripted model test double wrote the files of task #1 and kept task #2 ("Reporting
module") running slowly; the planner calls to the model were refused, so the rule planner was used. Steps and
results:

1. While task #2 ran, the page showed it and refused edits (`ui_workspace_busy.png`).
2. Chat to the Backend Development Agent: "Development Agent, stop working on the reporting module temporarily and
   investigate the driver eligibility defect." The Master Orchestrator proposed: pause task #2, create
   "Investigate the driver eligibility defect" with priority 1 (`ui_workspace_chat_plan.png`). After Confirm,
   task #2 paused at its next step and task #3 was created and ran (`ui_workspace_chat_applied.png`).
3. Text search for `MAX_HOURS` found 2 lines; the file opened with highlighting; "Index project now" filled the
   outline and showed `test_eligibility.py` as an importer; two lines were edited and saved (checkpoint #4)
   (`ui_workspace_editor.png`).
4. Changes against checkpoint #4 showed 2 blocks side by side (`ui_workspace_diff.png`). Block 2 was unticked and
   "Keep selected blocks" applied: the file kept `MAX_HOURS = 12` and the comment went back to the original.
5. Terminal: `python3 -m pytest -q` → exit code 0, 2 passed (`ui_workspace_terminal.png`).
6. Tasks checklist (`ui_workspace_tasks.png`) and the execution log of task #3 (9 events); Arabic dark view
   (`ui_workspace_ar_dark.png`). No console errors other than the expected 401 before sign-in.
