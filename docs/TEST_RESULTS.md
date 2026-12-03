# Test Results — V1.0 development build

Date: 2026-12-02. Environment: Linux x86_64 container, Python 3.13, no GPU, no internet access to model hosts.
Raw outputs are kept in `docs/verification/`.

## 1. Automated tests — 78 passed, 0 failed (2026-12-03)

`python -m pytest -q` → `78 passed` in 42 s ([pytest.txt](verification/pytest.txt)).

| File | Tests | Covers |
|---|---|---|
| `tests/test_gateway.py` | 10 | routing, fallback chain, retries, capability checks, concurrency limits, allowed hosts, usage, health, OpenAI + Ollama wire formats |
| `tests/test_harness.py` | 15 | tool loop, path confinement, symlink escape, `.git` protection, shell/absolute-path refusal, allowlist, verification gate, loop detection, error bounds, untrusted wrapping, redaction, native tool calls |
| `tests/test_orchestrator.py` | 13 | queue, DAG deps, one writer per project, approvals gating, pause/resume/cancel/retry, kill switch, recovery and checkpoint resume, unavailable agents fail honestly |
| `tests/test_knowledge_security.py` | 10 | indexing, incremental re-index, search, impact, rules versioning/conflicts, data matrix ordering, passwords, audit chain tamper detection |
| `tests/test_api.py` | 13 | sign-in, CSRF, RBAC, project/task flows, approvals over HTTP, settings secret rejection, LLM config replace, backup/restore, schedules, connections (secrets hidden) |
| `tests/test_pipeline.py` | 4 | full lifecycle to production: stories with acceptance criteria and test cases with steps/test data in TFS (linked), role checks at every gate, technology answer, verified build, review verdict, real deploy command + health check, real load test, manual + PO sign-off, production approval and deploy, audit chain; change request (impact → developer approval → rebuild, new test-deploy approval); failed system test returns to development with details; missing TFS blocks honestly and skip is recorded |
| `tests/test_scheduler.py` | 4 | due runs create real tasks, no overlap, no catch-up storm, kill switch, disable, validation, approval gates still apply |
| `tests/test_integrations.py` | 8 | **real Chromium** against a local legacy web app: discovery agent signs in with stored credentials (never exposed), sees the lookup screen, third-party request blocked, other-host navigation refused, screenshot saved; automation agent records a script that replays successfully and fails with a wrong password; production connection blocks clicks; connection Test reports real HTTP status; TFS query/create/comment against a REST test double, writes refused unless allowed |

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
| Windows install (`INSTALL_AAI.cmd`) | **Not run** (no Windows machine in the build environment) |

## 5. Security scans

| Tool | Result |
|---|---|
| bandit (own code) | 0 high, 5 medium (4 × B608 SQL strings built only from constant clauses or `?` placeholders — reviewed, false positives; B104 is a string comparison with `0.0.0.0`, not a bind), 12 low (subprocess use with argv lists incl. the admin-defined deployment command, `try/except/pass` on cleanup) — [bandit.txt](verification/bandit.txt) |
| pip-audit (pinned requirements) | No known vulnerabilities found — [pip-audit.txt](verification/pip-audit.txt) |

## 6. Not tested (see KNOWN_LIMITATIONS.md)

Real Ollama / vLLM / llama.cpp models; GPU; Windows install, Credential Manager and the Edge channel; a real TFS server; real Java/.NET/PHP
builds by agents on enterprise code; multi-user server mode behind TLS.

## 7. Delivery pipeline in the browser (2026-12-03)

Real AAI server, real Chromium, scripted OpenAI-compatible model test double, local "test/production server"
(HTTP) and a deployment command; seven users with different roles acting through the API. The pipeline went
from the typed request through all 21 stages to `completed` (TFS stages skipped with a recorded reason because
no TFS server exists here). Screenshots: [ui_pipeline_completed.png](verification/ui_pipeline_completed.png),
[ui_pipeline_technology_question.png](verification/ui_pipeline_technology_question.png),
[ui_pipeline_approval_document.png](verification/ui_pipeline_approval_document.png),
[ui_pipeline_arabic.png](verification/ui_pipeline_arabic.png).
