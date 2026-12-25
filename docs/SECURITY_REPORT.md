# Security Report — V1.0 development build

Date 2026-12-02. Scope: AAI's own code (`aai/`, `installer/`). This is a developer self-assessment plus automated
scanning, not an independent penetration test.

## 1. Controls implemented

| Threat | Control | Verified by |
|---|---|---|
| Default / weak credentials | No default account; first administrator created interactively by the installer; ≥12 chars, 3 character classes, common-password and username checks; PBKDF2-SHA256 600,000 iterations | tests |
| Session theft | Random tokens stored only as SHA-256; HttpOnly, SameSite=Strict cookie (Secure flag when `server.tls` is set); replaced every 24 hours, and a token used after its replacement ends the session and is audited (1.5.0); ends after the last use and at a fixed maximum; people see and end their sessions; no password or token in browser storage | `test_sessions.py` |
| CSRF | Per-session token required in `X-CSRF-Token` for every state-changing request | `test_api.py` |
| XSS | Strict CSP (`default-src 'self'`, no inline script), DOM built with `textContent` only | code review, UI run |
| Privilege escalation | RBAC on every endpoint, project-level access, stage approvers; administrators are not automatic business approvers | tests |
| Self-approval | Requester cannot decide own approval; one decision per user | tests |
| Tampered approvals | Approval bound to artifact SHA-256; changed artifact invalidates it. Checked again before development and each deployment (1.3.0) | tests |
| Full Auto Mode goes around a control | It never approves `production_release` and never overrides a failed check; only four roles can allow it; every automatic step is audited with the person who allowed it (1.5.0) | `test_autopilot.py` |
| One person starts and releases a delivery | Segregation of duties in the approval engine: starter and people who changed files by hand cannot approve `production_release`; writers cannot approve their rule version (1.3.0) | tests |
| AAI releases without a person | Automatic approvals never cover `production_release` and `operations`; earlier ones no longer count (1.3.0) | tests |
| Stolen password | Optional or required second factor (TOTP): each code once, five wrong codes stop the account for 15 minutes, key outside the database, recovery codes hashed (1.4.0) | `test_people_security.py` |
| Stand-in used to go around a rule | Only stages the absent person may approve now; never what that person must not approve; not passed on; both count as one (1.4.0) | `test_people_security.py` |
| Own role with too many rights | `users.manage`, `settings.write` and `system.control` are refused; built-in roles cannot be changed (1.4.0) | `test_people_security.py` |
| Audit tampering | Hash-chained audit log; `aai verify-audit` detects edits/deletions | tests |
| Secrets in config/logs | Settings validation rejects secret-like keys; secrets in Windows Credential Manager / user-only file; redaction of logs, tool output and model input | tests |
| Prompt injection | Untrusted wrapping of all repository/tool content; policy engine; human gates | tests (policy) |
| Unrestricted agent execution | No shells, argv only, executable allowlist, workspace confinement incl. symlinks, `.git` protection, minimal env, timeouts, proxy blackhole | `test_harness.py` |
| Data exfiltration to the internet | LLM gateway `allowed_hosts` (loopback by default), `trust_env=False`; agent commands get a dead proxy | tests |
| External systems (TFS, legacy web apps) | Credentials only in the secret store, never returned by the API or shown to models; browser restricted to the connection's hosts; production web apps read-only by default; TFS writes need `allow_write` and are audited; `integrations.manage` permission | `test_integrations.py`, `test_api.py` |
| Delivery pipeline | Every gate needs the accountable role (BA/PO for requirements and stories, QA lead for test cases, technical lead for test deployment, QA for manual sign-off, PO for acceptance, developer/technical lead for change requests, release manager for production); approvals bound to artifact or source SHA-256; deployment commands defined only by `integrations.manage` users, never by agents; production never automatic | `test_pipeline.py` |
| Voice input | Audio processed on the server with a local model only (Hugging Face hub forced offline, `local_files_only`); audio never stored; only length/language/model audited, not the text; size and length limits; `Permissions-Policy: microphone=(self)` | `test_voice.py` |
| Production support assistant | Answers only from approved documentation (public vs staff sets), never source code or configuration; docs redacted and quoted as data with an instruction to ignore embedded instructions; secret-looking text redacted from answers. Widget: hashed channel token, origin allow-list (CORS), per-IP rate limit, no AAI session or cookies, text-only rendering in a shadow root | `test_support.py` |
| Database connections | Read queries: single SELECT/WITH statement, data-changing and file/command/sleep functions refused; read-only sessions where the engine supports it (PostgreSQL, MySQL, Oracle, SQLite); statement timeout and row limit; secret-looking and configured columns masked; production = schema only by default and never writable; writes only with `allow_write` on dev/test and audited (denials too) | `test_database.py` (incl. real PostgreSQL) |
| Exposure on network | Binds 127.0.0.1 by default; server mode documented behind TLS reverse proxy | config |
| A command takes the whole computer | Memory and processor limits, lower priority, time limit; Windows job object, watched group on Linux (2.0.0) | `test_limits.py` |
| Nobody knows what an agent did | Record of every change and command with agent, project, files, result, time and approval, refused ones too (2.0.0) | `test_mcp_gateway.py` |
| A connected program (MCP) does more than wanted | One project, level, end date, hashed token, same policy as agents, no tool for approval, deployment or settings; keys and password files refused (2.0.0) | `test_mcp_gateway.py` |
| A changed offline package | SHA-256 for each file, Ed25519 signature, unsigned packages refused once a key is trusted; malware findings never installed (2.0.0) | `test_app_packages.py` |
| Supply chain | Pinned versions, binary-only wheels, SHA-256 manifest of every packaged file, SBOM | build output |

## 2. Scan results

- **bandit**: 0 high. 5 medium reviewed as false positives: 4 × B608 (SQL strings built only from constant
  `?` placeholders or fixed clauses; values are bound parameters) and 1 × B104 (a comparison with `"0.0.0.0"`
  when building a browser URL, not a bind). 12 low: subprocess usage with argv lists (`shell=False`, incl. the admin-defined deployment command) and
  `try/except/pass` around keyring and browser cleanup. Full output: `verification/bandit.txt`.
- **pip-audit** on pinned runtime requirements: no known vulnerabilities (`verification/pip-audit.txt`).
- Dependency note: `opentelemetry-api` is pulled in by FastAPI/Starlette. It is the API package only (no SDK,
  no exporter) and makes no network calls; it is listed in the SBOM.

## 3. Residual risks (see KNOWN_LIMITATIONS.md)

1. No OS-level sandbox for agent commands; allowlisted build tools can run project scripts. Mitigation: run AAI
   under a dedicated low-privilege account or VM for untrusted code; sandbox planned (M11).
2. Network blocking for commands is advisory (proxy variables); use firewall rules for hard isolation.
3. No built-in TLS; use a reverse proxy in server mode.
4. The key of a second factor is in the secret store of the server. Who can read that store as the AAI user can make codes.
5. Prompt injection cannot be fully prevented; human approval gates are the final control for important stages
   and production release.

## 4. SkyGuard findings (not reused in AAI)

See [SKYGUARD_ASSESSMENT.md §4](SKYGUARD_ASSESSMENT.md): default `admin/admin` (S-1), loopback "local program"
authentication bypass (S-2, high when network access is enabled), no CSRF token (S-3). SkyGuard was not modified;
fixing them there is recommended.
