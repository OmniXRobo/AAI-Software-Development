# Integration Architecture

## Principle

Every external system is reached through an **adapter** registered with the harness as tools. Adapters run
under the policy engine and per-project permissions, use credentials from the secret store (never settings),
and report real results only. An agent that `needs` an adapter is unavailable until the adapter is built and
configured (`IMPLEMENTED_ADAPTERS` in `aai/agents/catalog.py` is empty in this build).

## Status

| Adapter | Status | Plan |
|---|---|---|
| Local LLM servers (Ollama, vLLM, llama.cpp, LM Studio) | Built (test-double verified) | M2 exit: real model run |
| Local build/test tools (Maven, Gradle, dotnet, MSBuild, npm, PHP, pytest) | Available as allowlisted commands through `run_command` | First-class tools in M9 |
| Git | Workspaces are plain copies; `git_diff` tool | Branch/commit/PR adapter M9 |
| TFS / Azure DevOps Server | Not built | M7, reuse SkyGuard `tfs/` (Online + Server, PAT in keyring) |
| Browser automation (Playwright with installed Edge/Chrome) | Not built | M7, reuse SkyGuard `automation/` |
| Databases (SQL Server, DB2, Oracle, PostgreSQL) | Not built | M9; read-only connections by default, write only with approval |
| Red Hat Fuse / ActiveMQ | Not built | M9, reuse SkyGuard `fusetest/`, `amqtest/` |
| JMeter | Not built | M7 |
| SMTP / Outlook | Not built | M10 |
| CI server, deployment targets | Not built | M9; production deployment always requires release-manager approval |

## Rules for every adapter

1. Credentials in Windows Credential Manager / secret store; never logged (redaction).
2. Host allowlist per adapter; no internet by default.
3. Read operations allowed per project role; writes need explicit permission, and production writes need an
   approval.
4. All calls produce task events with real request/response summaries (redacted).
5. If the system is unreachable, the task fails with that reason; no simulated success.
