# AAI Software Factory V1.0 — Analysis and Recommendations

Status: initial analysis, written before implementation (spec §2). Date: 2026-12-02.

This document answers the 25 analysis points of the master prompt. It is deliberately
honest about scope: the master prompt describes several years of work for a large
team. V1.0 therefore has to be a *working core* on which every other capability is
an adapter, agent definition or workflow, not a set of screens that pretend to work.

---

## 1. Requirement analysis (summary)

The master prompt (104 sections, ~4,800 lines) asks for six kinds of thing:

| Layer | Examples from the spec | V1.0 approach |
|---|---|---|
| **Platform core** | Agent harness, LLM gateway, orchestrator, knowledge engine, approvals, security, audit, scheduler, recovery | Build first, fully, with tests. Everything else depends on it. |
| **Engineering engines** | Requirements, reverse engineering, business rules, data matrix, code review, build/self-heal, QA | Agents + tools on top of the core. Each engine = agent definition + registered tools + persisted artifacts. |
| **Enterprise adapters** | TFS/Azure DevOps, TeamCity, DB2, SQL Server, Fuse, ActiveMQ, Keycloak, SMTP | Adapter interfaces + configuration + connection test. Marked **unverified** until tested against the real systems (spec §100). |
| **Technology profiles** | Java, .NET, PHP, legacy, CA Plex | Technology adapter framework: detect toolchain, build, test commands. Real compilation only where the toolchain is installed. |
| **UI** | Dashboard, Agent Workflow, 40+ menu pages, settings | One offline web app (no CDN), EN/AR, RTL/LTR, light/dark. Pages show real data from the API or an honest "not configured" state. |
| **Delivery** | Offline master installer, SBOM, security report, docs | Installer builder producing `AAI_Software_Factory_V1.0_Master_Installer.zip` with a wheelhouse and checksums. |

Key observation: the spec's hardest requirements are not UI features, they are
**invariants** — no faked results, no LLM-claimed success, no bypassed approvals,
tools permission-controlled, knowledge independent of the model, offline only.
Those invariants are enforced in code in the core (harness verification, policy
engine, approval engine, audit hash chain), not by prompts.

## 2–5. SkyGuard QA Enterprise analysis and reuse

**Blocker:** the SkyGuard QA Enterprise source is not in this repository
(the repository was empty at start). The candidate repository
`OmniXRobo/ai-agentic-test-agent-enterprise` exists in the owner's account; the
owner has been asked to confirm whether it is SkyGuard QA before it is read.
Until then:

- No SkyGuard code has been reused, assessed or copied.
- The component reuse matrix (`docs/COMPONENT_REUSE_MATRIX.md`) lists every
  component named in spec §5 with status `pending source`.
- AAI is built as a standalone application (own ports, data directory, config,
  identifiers), so it never requires or modifies SkyGuard (spec §5).

## 6. Architectural weaknesses to avoid (from the spec's own risk profile)

1. **One process per logical agent.** 50 agents as 50 services would be unmanageable.
   → 50 *logical* agents are declarative definitions executed by one harness (spec §19 allows this).
2. **LLM as source of truth.** → All knowledge persisted in the AAI database, independent of the model.
3. **Prompt-only security.** → Deterministic policy engine on every tool call.
4. **Trusting the model's "done".** → Task completion requires verification commands whose real exit code is checked.
5. **Infinite retry loops.** → Bounded iterations, repeated-action detection, strategy-change prompt, then escalate.
6. **Browser-close coupling.** → Work runs in the server process; UI is just a client; heartbeats decide idle shutdown.

## 7. Security vulnerabilities typical of this class of system (and controls)

| Risk | Control in V1.0 |
|---|---|
| Prompt injection via repo files, TFS items, web pages | Tool output wrapped and labelled as untrusted data; policy engine is independent of model output; dangerous tools require approval |
| Path traversal / arbitrary file access | Every file tool resolves paths and refuses anything outside the task workspace (symlink-safe) |
| Command injection | No shell; argv lists only; executable allowlist per agent; timeout; output cap |
| Network exfiltration | Agents have no network tool by default; LLM endpoints restricted to configured hosts (`allowed_llm_hosts`) |
| Secret leakage into prompts/logs | Redaction filter on prompts, tool output and audit records |
| Credential storage | PBKDF2-SHA256 (600k iterations) password hashing; no default credentials — first admin is created at install time |
| Session theft | Random 256-bit opaque session tokens, server-side, expiring, HttpOnly SameSite=Strict cookie |
| Audit tampering | Append-only audit table with SHA-256 hash chain; `verify` endpoint detects edits |
| Approval bypass | Approvals bound to artifact hash; any change invalidates; production deploy tool hard-requires an approval record |

## 8. Missing requirements identified

1. **Data residency of embeddings** — embeddings of confidential code are as sensitive as the code; they must inherit project permissions (implemented: embeddings stored per project).
2. **Model licence register** — open-weight model licences (Qwen, DeepSeek, GLM, Llama) differ; the SBOM must cover models, not just packages.
3. **Evaluation set ownership** — model benchmarking needs an organisation-owned task set; a starter set is provided, but it must be extended with real tasks.
4. **Concurrency limits per GPU** — inference concurrency must be configured separately from web concurrency (implemented: per-endpoint semaphore).
5. **Kill switch** — a global "pause all agents" control for incident response (implemented in orchestrator API).
6. **Data classification** — projects need a classification level that drives which models/endpoints may see them (recommended for V1.1).
7. **Retention policy for agent transcripts** — transcripts may contain personal data from source/DB samples.

## 9. Additional enterprise features recommended

- Global agent kill switch (implemented).
- Dry-run mode for every write tool (planned).
- Cost/latency budget per task in tokens and wall-clock (implemented as limits).
- Reproducible task replays from stored transcripts (transcripts stored; replay UI planned).
- Golden-task regression suite for agents, run whenever a model or agent prompt changes (benchmark runner implemented, task set starter only).

## 10. Recommended technical architecture

```
Browser (EN/AR, offline assets)
   │  HTTPS (internal)
FastAPI application server ── auth, RBAC, audit, settings, REST API, static UI
   │
   ├── Orchestrator ── task DAG, priorities, approvals wait/resume, kill switch
   │      └── Worker pool (threads now; separate worker processes/hosts in server mode)
   │             └── Agent Harness ── loop, tools, policy, verification, checkpoints
   │                    ├── Tool registry (fs, search, patch, command, git, knowledge, build/test)
   │                    └── LLM Gateway ── router, fallback, retries, queues, usage
   │                           └── Adapters: Ollama | OpenAI-compatible (vLLM, llama.cpp, LM Studio, TGI)
   ├── Knowledge Engine ── code index (symbols, FTS5), embeddings, rules catalogue, data matrix, decisions
   └── Storage ── SQLite (local PC mode) → PostgreSQL (server mode) via a storage layer
```

Local PC mode and server mode run the *same* code. What changes is configuration:
database URL, model endpoints, worker count, bind address.

## 11. Python frameworks

| Need | Choice | Why |
|---|---|---|
| Web/API | FastAPI + Uvicorn | Mature, typed, async, OpenAPI; MIT/BSD |
| Validation | Pydantic v2 | Structured LLM output validation; MIT |
| HTTP to model servers | httpx | Streaming, timeouts; BSD |
| Storage (local) | SQLite (stdlib) with FTS5 | Zero-install, WAL mode, adequate for single-host |
| Storage (server) | PostgreSQL + pgvector | Concurrency for 80 users, vector search; planned adapter |
| Testing | pytest | Standard |
| Browser automation (QA engine) | Playwright for Python, driving *installed* Edge/Chrome (`channel="msedge"`) | Spec §63; no Chromium download needed |

Deliberately **not** used: LangChain/LangGraph/CrewAI/AutoGen as the core. The spec
requires a proprietary, independently maintainable harness (§4), and these
frameworks change APIs frequently. Small, well-documented own code is easier to audit.

## 12. Offline LLM recommendations

Choose by measured benchmark (§15), not by size. Starting candidates:

| Role | Local PC (≈16–24 GB VRAM) | GPU server (≥80 GB VRAM) |
|---|---|---|
| Coding agent | Qwen2.5-Coder 14B/32B (Q4/Q5), Qwen3-Coder 30B-A3B | Qwen3-Coder 480B-A35B (multi-GPU) or 30B at FP8, GLM-4.x coding models |
| Reasoning / planning / review | Qwen3 14B/32B, DeepSeek-R1 distills | DeepSeek-V3.x / R1, GLM-4.5/4.6, Qwen3 235B-A22B |
| Arabic requirements | Qwen3 (good Arabic), Jais (Arabic-focused) — benchmark both | same |
| Embeddings | nomic-embed-text, bge-m3 (multilingual incl. Arabic) | bge-m3 |
| Serving | Ollama (local, simplest) | vLLM (throughput, batching, tool calling) |

Exact model versions and licences must be re-verified at download time on the
internet-connected build machine and recorded in the model SBOM.

## 13. Agent harness architecture

- **Declarative agents**: each agent = id, role, instructions, allowed tools, model route, limits, version.
- **Protocol**: native tool calling when the adapter reports support, otherwise a strict JSON action protocol that any instruct model can follow. Both are validated with Pydantic; invalid output gets a bounded repair retry.
- **Loop**: observe → think → act (one tool call) → observe result → … until `finish`.
- **Finish is a claim, not a fact**: `finish` triggers the task's verification commands (build/test/lint). Only an exit code of 0 marks success. Failure output is fed back.
- **Anti-loop**: identical (tool, args) repeated N times, or N consecutive tool errors → inject "change strategy" instruction; then fail with diagnostics.
- **Checkpoints**: after every step the transcript and state are persisted; a crashed task resumes from its last checkpoint.
- **Subagents**: a `delegate` tool lets an agent create child tasks in the orchestrator rather than recursing in-process.

## 14. Context engineering

- Never send the whole repository. Build a per-step context from: task statement, pinned project rules, retrieved symbols/files (FTS + optional embeddings), recent transcript, compressed older transcript.
- Token budget per model (from model's `context_window`) with priority-ordered packing.
- Incremental indexing by content hash; deleted files removed.
- Every retrieved item carries source path + content hash + indexed-at time, so stale context is detectable.
- Approved requirement/rule versions take precedence over older ones (version field, `approved` status).

## 15. Persistent project knowledge

Stored in AAI's database, keyed by project, never in the model:
code index, symbols, business rules catalogue (spec §28 fields), data matrix rows
(spec §30 fields), decisions log, task history, test results, approvals.
Switching models changes nothing in this store.

## 16. Scalable database architecture

- Local PC: SQLite WAL, one file per AAI instance under `data/`.
- Server: PostgreSQL for platform data, pgvector for embeddings; storage layer isolates SQL.
- Generated applications' databases (SQL Server, DB2, …) are *never* merged with AAI's own store; access goes through read-only connection profiles by default (spec §33).

## 17. Local PC → GPU server deployment

| Concern | Local PC | Enterprise server |
|---|---|---|
| App server | 127.0.0.1:8765 | 0.0.0.0 behind internal reverse proxy + TLS |
| Inference | Ollama on localhost | vLLM on GPU hosts, multiple endpoints, per-endpoint concurrency |
| Workers | in-process threads | separate worker processes (same code, `aai worker`) |
| DB | SQLite | PostgreSQL |
| Auth | local accounts | Keycloak/OIDC adapter (planned) |

## 18. Offline voice

- STT: faster-whisper (CTranslate2) with `large-v3` (best Arabic) or `medium` for speed; whisper.cpp as a non-Python alternative.
- TTS: Piper (fast, offline, has Arabic voices — verify licence per voice).
- Pending: reuse SkyGuard voice module once source is available.

## 19. Offline maps

MapLibre GL JS (BSD) with locally hosted vector tiles (PMTiles/MBTiles from
OpenStreetMap extracts — ODbL attribution required) or Leaflet (BSD) with local raster tiles.
Recommend MapLibre + PMTiles single-file tiles served by AAI itself.

## 20. Prerequisite detection

Implemented: detect executables on PATH and well-known locations, run them to get
real versions, classify as core/technology/optional, report missing items with
reason and install hint, re-check on demand. GPU via `nvidia-smi`. Ollama/vLLM via
their HTTP endpoints.

## 21. Modernization strategy

Strangler-fig by default: wrap legacy via APIs/integration tables, move one bounded
context at a time, run old and new in parallel with data-comparison reconciliation,
cut over per module with rollback. Never auto-rewrite; modernization plans require approval.

## 22. Performance and scalability

- Separate web concurrency (async FastAPI) from inference concurrency (per-endpoint semaphores and queues).
- Index large repos incrementally, skip vendored/binary/generated folders, cap file size.
- FTS5 for keyword retrieval in milliseconds over hundreds of thousands of files.
- Benchmark harness in `tests/bench_indexer.py` produces measured numbers for TEST_RESULTS.md.

## 23. Technical risks and dependencies

| Risk | Impact | Mitigation |
|---|---|---|
| Local models weaker than frontier cloud models at long agentic tasks | High | Smaller, verified steps; strong verification; model routing; human approval points |
| Spec scope vs. effort | Very high | Core-first milestones; honest status tracking |
| SkyGuard source unavailable | Medium | Ask owner; build fresh where needed |
| Enterprise systems (TFS, TeamCity, DB2, Fuse) unavailable to developers | High | Adapters + contract tests; mark unverified |
| CA Plex tooling proprietary | High | Analysis of exported artifacts only; no claimed generation |
| GPU hardware not yet purchased | Medium | Benchmark on available hardware, recommend from measurements |

## 24. Implementation roadmap

See `docs/IMPLEMENTATION_PLAN.md` (milestones M0–M12) and live status in
`docs/IMPLEMENTATION_STATUS.md`.

## 25. Acceptance criteria (measurable)

1. `pytest` suite passes on a clean install with internet disabled.
2. Gateway: switching the configured model for an agent requires a config change only; covered by test.
3. Harness: a task is marked succeeded only when its verification command exits 0; covered by test with a failing build that is then corrected.
4. Policy: file access outside workspace, non-allowlisted executables and shell metacharacter injection are refused; covered by tests.
5. Approvals: a task in an approval-gated stage pauses, other tasks continue, and it resumes after approval; modifying the artifact invalidates the approval; covered by tests.
6. Audit: tampering with any audit row is detected by chain verification; covered by test.
7. Recovery: tasks marked running at crash time are requeued on restart; covered by test.
8. Installer: builder produces the zip with a manifest whose SHA-256 checksums verify; installs into a fresh folder without network using the bundled wheelhouse.
9. Indexer: measured throughput on a synthetic repository of ≥10,000 files recorded in TEST_RESULTS.md.
