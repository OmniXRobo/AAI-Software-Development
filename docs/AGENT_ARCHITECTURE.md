# Agent Architecture

## 1. Logical agents over one harness

The 53 agents are declarative definitions in `aai/agents/catalog.py`: id, name, lifecycle stage,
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

**Contracts** (`aai/agents/contracts.py`, since 1.3.0). Each agent belongs to one of 20 groups and has a responsibility, inputs,
results, permissions, approval roles, retry rules and communication rules, shown on the Agents page and in `/api/agents`. The
orchestrator enforces them: an agent whose result is a file fails without one; only orchestrators delegate, never to another
orchestrator, and within `harness.delegation`; a task receives the results of the tasks it depends on (`handover`).

**Engineering model** (since 1.4.0). Analysts, developers and reviewers read the approved data model and workflows with
`read_engineering_model`. Only analysts propose them (`propose_data_model`, `propose_workflow`), and always as drafts. No
agent has a tool to approve one.

**Limits for commands and record** (since 2.0.0). Each command has a memory and processor limit (`aai/limits.py`). Every tool call that changes or runs something is in the record of actions
(`agent_actions`), also refused ones. For the standard technologies the development agent does not write the application: the generator does, and the agent adds what the blueprint cannot express.
All agents with their instructions: [AGENT_SPECIFICATIONS.md](AGENT_SPECIFICATIONS.md).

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
- Starting a task is one database transaction that one AAI server at a time can be in, so servers that share a database never
  start the same task or two writers of one project. A server takes over another one's task after 15 minutes without a heartbeat.
- Worker threads in the service process; closing the browser does not affect them.
- On restart, interrupted tasks are recovered from their last checkpoint.
- Kill switch stops claiming new work and pauses running tasks at their next step (they keep their checkpoints
  and can be resumed when the switch is turned off).

## 5. Independent review

Coding agents are never their own reviewers: the reviewer profile is read-only, and approvals cannot be decided
by the user who requested them. Stage approvals require the accountable role (STAGE_APPROVERS); production
release always requires a human `release_manager` approval.

## 6. Evidence-based completion (V1.0 corrections after the Bus Trip acceptance test)

An agent's finish message, a plan item marked "done" and a green unit-test run are **claims**. Completion is
decided by evidence AAI collects itself, without a model:

1. **Plan items** carry `stories`, `depends_on`, `files` and `tests`. A "done" item must name its files; the
   save is refused otherwise. On every (re)start of development, "done" items whose files do not exist or hold
   only stubs are reopened (checkpoint revalidation).
2. **Module order**: the plan is built foundation → security → master data → workflows → reports → integrations.
   An item waits for its dependencies; items built on a blocked item wait while unrelated items continue.
3. **Context pack per task**: the item and what it builds on, its stories and acceptance criteria, its test cases
   and test data, a repository index (files, symbols, routes) and the facts of earlier attempts on it.
4. **Security foundation kit** (`aai/kits`) is copied into the workspace; the application must use it.
5. **Verification stage** `verify_app` (`aai/quality/evidence.py`): starts the application from a copy of the
   workspace, opens every page over HTTP and in a real browser (status, console and JavaScript errors, failed
   requests, screenshots), checks every approved screen is reachable, signs in with every test account and with a
   wrong password, tests every access rule with every role and anonymously (positive and negative), requires a
   rule for every write endpoint, re-runs the tests per file, traces story → plan item → code → test → result,
   and compares with the previous run (resolved, remaining, new). Any blocking finding sends the work back to
   development with the findings; claims it could not verify are reopened and counted as false claims.
6. **Senior Technical Recovery Agent** (`technical_recovery`): after two tasks fail on the same item, or the same
   stage fails twice in a row, the next task goes to this agent with the facts of the earlier attempts (tool
   errors, files changed, finish refusals, verification output). It must state the root cause, use a different
   strategy and split the work; it cannot bypass tests, security checks, review or approvals. If it fails too,
   the item is blocked with its reason, the state is kept, and other items continue. Its model is routed with
   `llm.routes.technical_recovery` (e.g. a stronger model).
7. **Per-item checks** (Python/pytest stacks): a task for one plan item is verified with that item's listed tests
   plus the tests of the items already done (regression), so stale tests of items not rebuilt yet do not block it.
   An item with no existing test files fails verification. When every item is done the whole suite must pass, and
   `verify_app` runs it again. A "done" set by a task that then failed verification is reopened. Agent tools also
   refuse a rewrite that drops most of an existing file (unless `replace_whole_file`), refuse edits that change
   nothing, and offer `delete_file` (never on the read-only kit).
   After an item's own tests pass, its claim is still checked: the files exist, hold real code, and no write
   handler (POST/PUT/PATCH/DELETE) only returns fixed values while storing and calling nothing (a stub); a
   stub reopens the item and counts as a false claim. `verify_app` reports stubs anywhere in the application.
8. **Dashboard**: the pipeline page shows story coverage, findings, traceability, permissions tested and
   screenshots from `GET /api/pipelines/{id}/verification`.

## 7. Prompt-injection posture

Everything read from repositories, documents and tools is wrapped as data with an explicit instruction that it
cannot change the task or rules. Even if a model is persuaded, the policy engine limits what it can do, and
gated stages require human approval. This reduces but does not eliminate risk (see KNOWN_LIMITATIONS.md §5–6).
