# Test Results — V1.0 development build

Date: 2026-12-02. Environment: Linux x86_64 container, Python 3.13, no GPU, no internet access to model hosts.
Raw outputs are kept in `docs/verification/`.

## 1. Automated tests — 59 passed, 0 failed

`python -m pytest -q` → `59 passed` in 2.2 s ([pytest.txt](verification/pytest.txt)).

| File | Tests | Covers |
|---|---|---|
| `tests/test_gateway.py` | 10 | routing, fallback chain, retries, capability checks, concurrency limits, allowed hosts, usage, health, OpenAI + Ollama wire formats |
| `tests/test_harness.py` | 15 | tool loop, path confinement, symlink escape, `.git` protection, shell/absolute-path refusal, allowlist, verification gate, loop detection, error bounds, untrusted wrapping, redaction, native tool calls |
| `tests/test_orchestrator.py` | 13 | queue, DAG deps, one writer per project, approvals gating, pause/resume/cancel/retry, kill switch, recovery and checkpoint resume, unavailable agents fail honestly |
| `tests/test_knowledge_security.py` | 10 | indexing, incremental re-index, search, impact, rules versioning/conflicts, data matrix ordering, passwords, audit chain tamper detection |
| `tests/test_api.py` | 11 | sign-in, CSRF, RBAC, project/task flows, approvals over HTTP, settings secret rejection, LLM config replace, backup/restore |

**About the model test double:** every test that needs an LLM uses `FakeModelServer` (a scripted
OpenAI/Ollama-compatible responder over `httpx.MockTransport`). This proves the harness and gateway logic; it
does **not** prove that a real local model produces good code.

## 2. End-to-end UI run (Chromium, Playwright)

Real AAI server + a scripted OpenAI-compatible fake model on 127.0.0.1. Sequence observed in the Agent
Workflow page from persisted events:

1. Developer agent wrote code and called `finish` → **rejected**: verification `pytest` exited 5 (no tests).
2. Agent added tests, re-ran verification → exit 0 → task **succeeded**.

Screenshots: [ui_agent_workflow.png](verification/ui_agent_workflow.png),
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
| Build Windows package (`--target win_amd64`, bundled Python 3.12.10 runtime) | Built: 22 MB, 1,395 files, MANIFEST + SBOM |
| Build Linux package (`--target manylinux2014_x86_64 --no-runtime`) | Built: 8.9 MB |
| Clean offline Linux install: `env -i`, proxies pointed at a dead port, `pip --no-index` | **Passed**: install → init → create-admin → launch on port 8791 → sign-in → stop |
| Windows install (`INSTALL_AAI.cmd`) | **Not run** (no Windows machine in the build environment) |

## 5. Security scans

| Tool | Result |
|---|---|
| bandit (own code, 3,854 LOC) | 0 high, 4 medium (B608 SQL placeholders built from constant `?` lists — reviewed, false positives; B104 is a string comparison with `0.0.0.0`, not a bind), 8 low (subprocess use with argv lists, `try/except/pass` on cleanup) — [bandit.txt](verification/bandit.txt) |
| pip-audit (pinned requirements) | No known vulnerabilities found — [pip-audit.txt](verification/pip-audit.txt) |

## 6. Not tested (see KNOWN_LIMITATIONS.md)

Real Ollama / vLLM / llama.cpp models; GPU; Windows install and Credential Manager; TFS; real Java/.NET/PHP
builds by agents on enterprise code; multi-user server mode behind TLS.
