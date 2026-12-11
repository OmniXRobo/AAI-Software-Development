# Architecture — AAI Software Development V1.0

Target architecture: [RECOMMENDED_ARCHITECTURE.md](RECOMMENDED_ARCHITECTURE.md) (product owner, 14 sections).
This document describes what is **built** and maps each target layer to its implementation.

## 1. Runtime view

```
 Browser (offline SPA, EN/AR)  ──HTTPS via reverse proxy (server mode) / HTTP 127.0.0.1 (PC mode)──┐
                                                                                                  │
 ┌──────────────────────────── AAI service process (uvicorn + FastAPI) ─────────────────────────────┴──┐
 │ Web API  ── auth/RBAC/CSRF ── audit (hash chain)                                                    │
 │    │                                                                                                │
 │ Orchestrator ── persistent queue (SQLite) ── worker threads ── approvals gate ── kill switch        │
 │    │                                                                                                │
 │ Agent Harness (one loop, 50 logical agents) ── Tool registry ── Policy engine ── Verification gate  │
 │    │                 │                                                                              │
 │ LLM Gateway ──routes/fallback/limits──> Ollama │ vLLM │ llama.cpp │ LM Studio (on-prem endpoints)    │
 │ Knowledge engine (code index, FTS5, symbols, rules, data matrix, decisions)                         │
 └─────────────────────────────────────────────────────────────────────────────────────────────────────┘
        │ project workspaces (copies), checkpoints, backups, logs under AAI_HOME
```

Agents run inside the service process on worker threads, never in the browser, so closing the browser does not
stop work. The optional idle monitor (PC mode only; off by default, `server.idle_shutdown_minutes: 0`)
stops the service only when there are no running/queued tasks, no
enabled schedules, no active sessions and no heartbeat for the configured minutes.

## 2. Code layout

| Package | Responsibility |
|---|---|
| `aai/storage` | SQLite access, WAL, migrations, transactions, online backup |
| `aai/security` | users/sessions/passwords, RBAC + stage approvers, audit chain, redaction, secrets |
| `aai/llm` | gateway, adapters (Ollama, OpenAI-compatible), JSON repair |
| `aai/harness` | agent loop, tools, policy engine |
| `aai/agents` | catalog of 50 logical agents (declarative, overridable by `config/agents.json`) |
| `aai/orchestrator` | projects, tasks, DAG, workers, control, recovery, scheduler |
| `aai/integrations` | connection registry, browser automation adapter, TFS adapter |
| `aai/approvals` | hash-bound approvals and stage gating |
| `aai/knowledge` | indexer, search, impact, context, business rules, data matrix, decisions |
| `aai/prereq` | detection of existing tools, GPU and resources |
| `aai/web` | REST API, security headers, static SPA, idle monitor |
| `aai/cli.py` | service and admin commands |
| `aai/app.py` | composition root (`Factory`) |
| `installer/` | offline package builder and Windows/Linux install & service scripts |

## 3. Mapping to the Recommended Enterprise Architecture

| Target layer (RECOMMENDED_ARCHITECTURE.md) | Built in V1.0 dev | Still to come |
|---|---|---|
| 1. Presentation (dashboard, workflow, approvals, EN/AR) | SPA with dashboard, projects, Agent Workflow, approvals, rules, matrix, agents, LLM, GPU, technology, health, backup, users, roles, audit, settings | Workspace chat, voice, maps, reports, QA pages |
| 2. API & security gateway | FastAPI, sessions, CSRF, CSP, RBAC, project access, audit | LDAP/AD, TLS built-in (use reverse proxy) |
| 3. Orchestration | Persistent queue, DAG, workers, approvals gates, pause/resume/cancel/retry, kill switch, recovery, interval scheduler | Multi-node workers |
| 4. Agent layer (50 agents) | Catalog + shared harness; 38 need no adapter, 3 unlocked by browser/TFS connections, 9 flagged unavailable | Adapters that unlock the 9 |
| 5. Agent harness & tool policy | Tool registry, policy engine, verification gate, loop/stall detection, checkpoints | OS sandbox (AppContainer/container) |
| 6. LLM gateway & local models | Routes, fallback, limits, capability checks, health, usage | Managed model start/stop, benchmarking runs |
| 7. Knowledge & context | Incremental index, FTS5, symbols, impact, context builder, embeddings hook | Compiler-grade parsers, cross-repo graph |
| 8. Business rules & data matrix | Versioned rules, approval by BA/PO, duplicate detection; matrix with cascade ordering and cycle detection | Rule execution/validation against data, UI editors for complex rules |
| 9. Enterprise integration adapters | Connection registry; browser automation (Playwright + Edge/Chrome); TFS work items | Git PR, DB2/SQL Server/Oracle, Fuse/ActiveMQ, SMTP |
| 10. QA engine | Generic test-running via harness (pytest/npm/mvn/dotnet test) | Playwright, JMeter, comparison, OCR (SkyGuard reuse) |
| 11. Storage | SQLite WAL, backup/restore | PostgreSQL for server mode |
| 12. Observability & audit | Task events, audit chain, health, usage | Metrics export, log shipping |
| 13. Deployment | Per-user offline installer, service scripts, launch/stop | Windows service wrapper, patch installer |
| 14. Governance | Human approval for gated stages and production release; no default credentials | E-mail approvals |

## 4. Key design decisions

1. **One harness, many logical agents.** Specialisation is data (instructions, tools, model route, limits) so it
   can be tuned without code changes and every agent gets the same security controls.
2. **Evidence over claims.** A coding task succeeds only when its verification commands exit 0; all agent
   activity shown in the UI comes from persisted task events.
3. **Approvals bound to content.** An approval records the SHA-256 of the artifact; changing the artifact
   invalidates it.
4. **Local-first, server-ready.** SQLite + per-user install for a PC; same code behind a reverse proxy for a team
   server (`deployment_mode: enterprise_server` disables idle shutdown).
5. **Untrusted inputs.** Repository files, documents and tool output are wrapped as untrusted data and redacted
   before reaching a model; the model's requests go through the policy engine.

## 5. Updates (designed, not built)

Patches will be signed zip packages containing wheels and a manifest; `aai update` verifies checksums and
signature, takes an automatic backup, runs migrations, and can roll back by restoring the backup and previous
wheel set. Tracked as M12.
