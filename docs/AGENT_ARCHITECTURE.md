# Agent Architecture

## 1. Logical agents over one harness

The 50 agents of spec §19 are declarative definitions in `aai/agents/catalog.py`: id, name, lifecycle stage,
capability profile, required adapters (`needs`), model route (`model_purpose`), limits and version.
Administrators can override instructions, tools, model route and limits in `<AAI_HOME>/config/agents.json`.

| Profile | Tools | Writes files | Used by (examples) |
|---|---|---|---|
| orchestrator | read tools + `delegate` | no | Master Orchestrator |
| analyst | read tools + `propose_business_rule` | no | Requirements, Reverse Engineering, Business Rules Discovery, Data Matrix |
| designer | read/write + `run_command` + `git_diff` | yes | UI/UX Design, Architecture artifacts |
| developer | read/write + `run_command` + `git_diff` | yes | Frontend, Backend, Database, Autonomous Coding, Debugging |
| reviewer | read tools + `run_command` + `git_diff` | **no** | Code Review, Security review |
| tester | read/write + `run_command` | yes | Test Case Generation, Regression, API/Integration testing |
| operator | read tools | no | Health, support, reporting of real state |

Read tools: `list_files`, `read_file`, `search_code`, `record_decision`, `finish`.

**Availability.** 38 agents need no adapter. Legacy Discovery and Playwright Automation (`browser_automation`)
and TFS Management (`tfs`) become available when an enabled connection of that kind is configured; they get the
adapter's tools and extra instructions automatically. 9 agents still need unbuilt adapters:
`database_connections` (Database Testing, Data Reconciliation, Data Migration), `load_tools`, `ci_server`,
`deployment_targets`, `chatbot_runtime`, `business_function_registry`, `smtp`. The orchestrator refuses to run
unavailable agents and says why.

## 2. The loop (`aai/harness/loop.py`)

1. Build the prompt: agent instructions + safety rules + task + project context (from the knowledge engine).
2. Ask the model (via the gateway route of the agent) for one action: `{"thought","tool","args"}`, or a native
   tool call when the model supports it. Small-model output is parsed leniently (`json_repair`).
3. Validate arguments against the tool schema, check the policy engine, run the tool.
4. Append the result as **untrusted** content (wrapped and redacted).
5. Persist an event and a checkpoint after every step.
6. On `finish`: run the task's verification commands. Any non-zero exit rejects the finish and feeds the output
   back to the agent. Only a passing verification ends the task as `succeeded`.

Safeguards: max steps; repeated identical actions → forced strategy change, then failure; consecutive tool
errors bound; verification failure bound; context compression; model errors fail the task honestly.

## 3. Policy engine (`aai/harness/policy.py`)

- Paths are relative to the project workspace; absolute paths, `..` escapes and symlink escapes are refused.
- `.git` internals cannot be written.
- Commands are argv lists only; shells (`cmd`, `powershell`, `bash`, `sh` …) are refused; the executable must be
  on the allowlist (`harness.allowed_executables`).
- Commands run with a minimal environment, `stdin` closed, a timeout, and `HTTP(S)_PROXY` pointed at a dead
  local port so well-behaved tools cannot reach the network.
- Read-only agents get no write or command tools at all.

## 4. Orchestration (`aai/orchestrator/engine.py`)

- Tasks persist in SQLite with statuses `queued → running → succeeded | failed | cancelled | blocked |
  rejected`, plus `waiting_approval`, `paused`, `pause_requested`, `cancel_requested`.
- Dependencies form a DAG; a failed dependency blocks dependents.
- One writing agent per project at a time; read-only agents run in parallel.
- Worker threads in the service process; closing the browser does not affect them.
- On restart, interrupted tasks are recovered from their last checkpoint.
- Kill switch stops claiming new work and pauses running tasks at their next step (they keep their checkpoints
  and can be resumed when the switch is turned off).

## 5. Independent review

Coding agents are never their own reviewers: the reviewer profile is read-only, and approvals cannot be decided
by the user who requested them. Stage approvals require the accountable role (STAGE_APPROVERS); production
release always requires a human `release_manager` approval.

## 6. Prompt-injection posture

Everything read from repositories, documents and tools is wrapped as data with an explicit instruction that it
cannot change the task or rules. Even if a model is persuaded, the policy engine limits what it can do, and
gated stages require human approval. This reduces but does not eliminate risk (see KNOWN_LIMITATIONS.md §5–6).
