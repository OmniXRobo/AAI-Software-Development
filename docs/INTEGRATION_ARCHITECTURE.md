# Integration Architecture

## Principle

Every external system is reached through an **adapter** registered with the harness as tools. Adapters run
under the policy engine and per-project permissions, use credentials from the secret store (never settings),
and report real results only. An agent that `needs` an adapter is unavailable until the adapter is built and
configured: `Factory.adapter_status()` reports an adapter available only when its code is usable **and** an
enabled connection of that kind exists. Connections are managed on the Integration Manager page (permission
`integrations.manage`: administrators, technical leads, integration engineers).

## Status

| Adapter | Status | Plan |
|---|---|---|
| Local LLM servers (Ollama, vLLM, llama.cpp, LM Studio) | Built (test-double verified) | M2 exit: real model run |
| Local build/test tools (Maven, Gradle, dotnet, MSBuild, npm, PHP, pytest) | Available as allowlisted commands through `run_command` | First-class tools in M9 |
| Git | Workspaces are plain copies; `git_diff` tool | Branch/commit/PR adapter M9 |
| TFS / Azure DevOps Server | **Built**: WIQL query, read, create work item, comment; PAT; writes only with `allow_write`; tested against a REST test double | Test plans/results sync; NTLM auth |
| Browser automation (Playwright with installed Edge/Chrome) | **Built and tested with real Chromium**: explore, screenshot, record, export replayable script | Visual comparison, OCR |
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

## Browser automation adapter (`aai/integrations/browser.py`)

Connection kind `web_app`: `base_url`, `environment` (development/test/uat/production), `browser`
(auto → Edge, then Chrome, then Playwright's own Chromium; or a fixed channel / `executable_path`), `username`,
optional `allowed_hosts`; the password is stored in the secret store.

| Tool | Mode | Notes |
|---|---|---|
| `browser_open`, `browser_snapshot` | read | Snapshot lists interactive elements with stable selectors (data-testid → id → name → text), headings and visible text |
| `browser_click`, `browser_fill`, `browser_select` | external | Refused on connections with `allow_interaction: false` (default for production) |
| `browser_fill_secret` | external | Fills the stored username/password; the value is never shown to the model or written to events |
| `browser_screenshot` | read | Saved to `.aai/screens/task-<id>/` in the workspace |
| `browser_export_script` | write | Writes the actions really performed as a Playwright Python script; password read from `AAI_<CONNECTION>_PASSWORD` |

Every request to a host outside the connection's host and `allowed_hosts` is aborted, so a page cannot make the
agent send data elsewhere. One browser per task, closed when the task ends.

## TFS adapter (`aai/integrations/tfs.py`)

Connection kind `tfs`: `collection_url` (e.g. `https://tfs.local/tfs/DefaultCollection`), `project`,
`api_version` (default 5.0 = TFS 2018 Update 2 / Azure DevOps Server 2019+), `allow_write`, `verify_tls`,
`ca_bundle`; the personal access token is stored in the secret store. Tools: `tfs_query_work_items` (WIQL),
`tfs_get_work_items`, `tfs_create_work_item`, `tfs_add_comment`. Writes are audited with the id TFS returns.
