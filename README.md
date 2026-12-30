# AAI Software Factory

Offline, multi-agent enterprise software factory. Python agents do the work; locally hosted LLMs
(Ollama, vLLM, llama.cpp or any OpenAI-compatible local server) provide the intelligence.

**Version 2.6.10.** What is new, and what was tested, is in the [release notes](docs/RELEASE_NOTES_V2.6.10.md) and the [test report](docs/TEST_EXECUTION_REPORT.md).
[User manual](docs/USER_MANUAL.md), [administrator manual](docs/ADMIN_MANUAL.md), [developer guide](docs/DEVELOPER_GUIDE.md), [architecture](docs/ENTERPRISE_ARCHITECTURE.md), [requirement by requirement](docs/IMPLEMENTATION_TRACEABILITY.md). What is implemented and verified, and what is not yet, is tracked honestly in [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md)
and [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md); requirement by requirement in the
[traceability matrix](docs/TRACEABILITY_MATRIX.md).

## What works in this build

- **Universal LLM Gateway** — Ollama and OpenAI-compatible adapters, per-purpose routing, fallback chains,
  retries, per-endpoint concurrency queues, capability checks, usage accounting, approved-host allowlist.
  Switching Qwen → GLM → DeepSeek is a configuration change.
- **Agent Harness** — tool registry with JSON-schema validation, deterministic security policy (workspace
  confinement, executable allowlist, no shell, minimal environment), one-action-per-step loop, untrusted-data
  wrapping, secret redaction, loop detection with forced strategy change, bounded retries, checkpoints and
  resume. A task succeeds **only** when its verification commands really exit 0.
- **Master Orchestrator** — persistent task DAG, priorities, worker threads in the server (work continues when
  browsers close), approval-gated stages that release the worker and resume automatically, one writer per
  workspace, crash recovery, global kill switch.
- **Application generators** — a complete application (Laravel, Spring Boot or ASP.NET Core with React) from an approved
  blueprint, without a language model, checked from outside with one set of tests.
- **54 logical agents** as declarative definitions (instructions, tools, model route, limits, version) with
  admin overrides; agents that need an enterprise adapter not yet built are reported unavailable instead of faked.
- **Knowledge engine** — incremental code indexing (Python/Java/C#/PHP/JS/TS/SQL symbols), FTS5 search
  including Arabic, camelCase-aware, reverse references, impact analysis, versioned business rules,
  data-matrix cascades with cycle detection, decisions log, budgeted context building.
- **Security** — PBKDF2 accounts with no default credentials, lockout, server-side sessions, CSRF, CSP,
  role- and project-level authorization, stage-specific human approvals bound to artifact hashes,
  tamper-evident audit log.
- **Web dashboard** — English/Arabic, RTL/LTR, light/dark, live Agent Workflow with execution evidence
  (diffs, real command output), approvals, projects, rules, data matrix, agents, LLM manager, technology/prerequisites,
  GPU, users, roles, audit, settings, health, backup. Modules not yet built are labelled *planned*.
- **Offline voice** — one Universal Voice Orchestrator shared by every agent: 🎤 dictation (long, incremental,
  editable, recoverable) and 〰 real-time conversation (turn detection, barge-in, sentence-by-sentence speech,
  spoken progress from real task events, confirmed and permission-checked voice commands) in English and Arabic,
  with faster-whisper / sherpa-onnx Whisper, Piper and Silero VAD. Open acceptance tests are listed in
  [docs/VOICE_TEST_RESULTS.md](docs/VOICE_TEST_RESULTS.md).
- **Installer** — builder for `AAI_Software_Factory_V1.0_Master_Installer.zip` with pinned wheels, optional bundled
  portable Python, SHA-256 manifest, SBOM; per-user Windows install (no admin), desktop shortcut, service scripts.

## Quick start (development)

```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest -q
export AAI_HOME=./aai_home
python -m aai init
python -m aai create-admin
python -m aai launch            # starts the service and opens the browser at http://127.0.0.1:8790
```

Configure model endpoints in **Local LLM Manager** (or `aai_home/config/aai.json`). Default: Ollama at
`http://127.0.0.1:11434` with `qwen2.5-coder:14b`.

## Build the offline installer

```bash
python installer/build_installer.py --target win_amd64 --python-version 3.12 \
    --runtime-nupkg python.3.12.10.nupkg      # optional portable runtime
```

## Documentation

See [docs/](docs/): analysis and recommendations, architecture, implementation plan and status, SkyGuard QA
assessment and reuse matrix, security report, installation guide ([Windows quick start](docs/WINDOWS_INSTALL_QUICKSTART.md)), known limitations, the [end-to-end delivery flow analysis](docs/END_TO_END_FLOW_ANALYSIS.md), the
[management, quality and platform modules](docs/MANAGEMENT_QUALITY_PLATFORM.md), the
[transport demonstration](docs/TRANSPORT_DEMO.md), the [Windows 11 acceptance test](docs/WINDOWS_ACCEPTANCE_TEST.md),
the [delivery flow](docs/DELIVERY_FLOW.md), [enterprise server mode](docs/ENTERPRISE_SERVER_MODE.md) and the
offline voice system ([architecture](docs/VOICE_ARCHITECTURE.md), [Universal Voice Orchestrator](docs/UNIVERSAL_VOICE_ORCHESTRATOR.md),
[test results](docs/VOICE_TEST_RESULTS.md), [voice traceability](docs/REQUIREMENTS_TRACEABILITY_MATRIX.md)).
