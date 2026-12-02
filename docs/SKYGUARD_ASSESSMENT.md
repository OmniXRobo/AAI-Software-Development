# SkyGuard QA Enterprise — Source Assessment for AAI Reuse

Source: `OmniXRobo/ai-agentic-test-agent-enterprise` (confirmed by the product owner as SkyGuard QA
Enterprise on 2026-12-02), commit `4776a20` (merge of PR #69), read-only shallow clone. SkyGuard was
**not modified**. Assessment date: 2026-12-02.

## 1. What SkyGuard is

| Item | Finding |
|---|---|
| Size | 1,272 files, ~75,000 lines of own Python (excluding ~56,000 vendored lines: pypdf, yaml), ~18,700 lines of dashboard JS |
| Stack | FastAPI + Uvicorn, pydantic, httpx, SQLite (WAL, numbered migrations), plain ES-module dashboard (no CDN), Playwright, JMeter, Vosk / faster-whisper, Piper, keyring |
| Version | 23.3.35 (many numbered patches) |
| Tests | 170 test files, ~1,290 test functions |
| Install | Per-user NSIS installer (`RequestExecutionLevel user`, `$LOCALAPPDATA\Programs\AIAgenticTestAgent`) and an all-in-one offline zip with Python, Chromium, Java, JMeter, Qwen GGUF + llama-server, faster-whisper, Vosk |
| Architecture | Event bus (`QAEvent`, persisted, SSE stream with replay), `BaseAgent.activity()` context manager so agent status is never guessed, structured JSON errors, secret redaction in logs, terminology map |

The overall engineering quality is good: honest status reporting, offline-first packaging, redaction,
per-user install without admin rights. Those principles match AAI's and were adopted.

## 2. Architecture strengths worth carrying over

1. **Status from real events only** (`BaseAgent.activity`, "agent status is never guessed"). AAI applies the same rule:
   Agent Workflow shows only persisted task events.
2. **Interrupted work shown as interrupted** after restart. AAI goes further and resumes from checkpoints.
3. **Lenient JSON parsing for small local models** (`ai/json_repair.py`). **Reused verbatim** in AAI.
4. **Secret redaction patterns** (`logging_setup.py`). **Adapted** in `aai/security/redaction.py` with more patterns.
5. **PBKDF2 hash format** — AAI uses a compatible format so accounts could be migrated.
6. **Per-user installer, no admin; bundled portable runtime** — same approach in AAI's installer.
7. **Proxy-ignoring on-prem AI calls** (`trust_env=False` behaviour) — same in AAI's gateway.

## 3. Architectural weaknesses (for AAI's purposes)

| # | Weakness | Impact on AAI | AAI approach |
|---|---|---|---|
| W-1 | One LLM mode at a time (on-prem *or* cloud), one model per call site | No routing, fallback, per-agent models | Universal gateway with routes, fallback chains, capability checks |
| W-2 | Agents are activity wrappers around fixed pipelines, not tool-using loops | Not an autonomous coding harness | New harness with tool registry, policy, verification |
| W-3 | Single-process, PC-scoped design (job object kills everything on window close) | Conflicts with 24/7 server mode | Orchestrator with persistent queue; idle shutdown only when no work |
| W-4 | Roles are coarse (admin/tester/developer/manager) | No project/data-level access, no stage approvers | Role + project + stage-approver model |
| W-5 | Settings in one JSON, patch scripts per version | Patch sprawl (`packaging/patch-*` × 15) | V1.0 master installer; patch mechanism designed but not built yet |

## 4. Security findings

| ID | Severity | Finding | Evidence | Treatment in AAI |
|---|---|---|---|---|
| S-1 | Medium | First run creates **`admin` / `admin`**; password change is forced at first sign-in, but the account exists with a known password until then (and on any network-enabled install before first login). The master prompt forbids default credentials. | `qa_platform/auth.py:4, 42` | Not reused. AAI has no default account; the installer creates the first administrator interactively. |
| S-2 | High (when Network access is on / multi-user PC) | **Authentication bypass for "local programs"**: any request from loopback with none of `Origin`/`Sec-Fetch-*` headers is treated as the built-in `admin` user. Any local process (another user on a shared PC, a script, malware, an SSRF-capable local tool, a test being automated by SkyGuard itself) gets full admin API access without credentials. | `qa_platform/api/auth.py:23-55`, `auth.py:90` | Not reused. AAI authenticates every request; CLI tools act on the database directly with OS-level access instead of via an unauthenticated API. Recommend fixing in SkyGuard (e.g. a per-install token file readable only by the user). |
| S-3 | Low | No CSRF token; relies on `SameSite=Strict` cookie only. Adequate in modern browsers, but defence in depth is missing. | `api/auth.py:85-87` | AAI adds a per-session CSRF token header. |
| S-4 | Info | Server binds `0.0.0.0` when Network access is on, over HTTP unless HTTPS is enabled. | `api/auth.py:238-243` | AAI defaults to 127.0.0.1; server mode docs require TLS via reverse proxy. |
| S-5 | Info | 103 `subprocess` call sites (pytest, JMeter, PowerShell, firewall). None use `shell=True` in own code (checked). PowerShell quoting helper exists. | grep | AAI's agent commands go through the policy engine (argv only, allowlist). |

No use of `eval`, `pickle`, `yaml.load` without safe loader, or `verify=False` was found in SkyGuard's own code
(vendored code excluded). This is a targeted review, not a full audit.

## 5. Reuse decision summary

See [COMPONENT_REUSE_MATRIX.md](COMPONENT_REUSE_MATRIX.md). In this build only two small, self-contained,
well-tested pieces were reused (JSON repair, redaction patterns). The large QA capabilities (Playwright
recording/playback, JMeter, TFS client, voice, comparison, reports, security testing) are the next
reuse targets: they will be wrapped as AAI tools/adapters rather than copied wholesale, because AAI needs
them callable by agents under the policy engine and per-project permissions.
