# Development Workspace

Status: implemented and verified in Chromium against the real server and orchestrator, with a scripted model test
double (2026-12-03). Not yet run on Windows 11 or with a real local model.

The Development Workspace page (menu **Development Workspace**) is where a developer works on one project's files
next to the agents that change them.

| Area | What it does | Where |
|---|---|---|
| File explorer | All workspace files, grouped by folder; refreshes every 10 s. Build folders (`bin`, `obj`, `target`, `node_modules`, caches) are hidden | left |
| Search | Text (plain or regex), file names (wildcards) and symbols (from the project index) | left |
| Editor | Syntax colouring for Python, Java, C#, PHP, JavaScript/TypeScript, SQL, HTML/XML, CSS and shell; Save creates a checkpoint first | centre |
| Outline and dependencies | Symbols of the open file; what it imports (resolved to project files) and which files import it. "Index project now" builds the index when it is missing | centre |
| Agent chat | Conversations per project with one agent or a group; text or voice input; history kept and resumable | right |
| Changes | Compare the workspace with any checkpoint; side-by-side blocks; accept all, reject all, reject one file, keep selected blocks, revert the workspace | bottom |
| Terminal | Build, test and debug commands from the allowed executable list, run in the workspace without a shell | bottom |
| Tasks | Checklist of the project's tasks with status, links to each task's execution log and changes, and the new-task form | bottom |
| Execution log | Every recorded step of a task: actions, tool output, verification commands and results, errors | bottom |
| Project context | Project details, index size and the requirement, story, test and decision documents in `docs/` | bottom |

## Checkpoints

A checkpoint records every file of the workspace (path and SHA-256) and keeps each file's content once in
`<AAI home>/checkpoints/project-N/objects`. One is taken automatically:

- before every agent task starts ("Before task #N …"), so the agent's changes can be reviewed and undone;
- before a person saves a file in the editor;
- before any accept-selected, reject or revert, so the state being replaced can be restored too.

"Keep selected blocks" rebuilds the file from the checkpoint, applying only the ticked change blocks.

## Safety rules

- Every path goes through the same policy as agents: inside the workspace only, no symlink escapes, `.git`
  protected.
- Saving, reviewing changes and running commands are refused while an agent task of the project is running or
  stopping, so code is never edited by two writers at once. The page shows which task is running.
- Commands use the executable allow-list from the harness settings, as an argument list, never through a shell.
- Every save and command is recorded in the audit log.

## Talking to agents while they work

Example: *"Development Agent, stop working on the reporting module temporarily and investigate the driver
eligibility defect."*

1. A message that asks an agent to stop, pause or switch work goes to the **Master Orchestrator**, not straight to
   the agent.
2. The orchestrator builds a plan. With a local model it asks the model for a JSON plan; without one (or when the
   model's answer is not a plan) it uses a rule parser that matches the task to pause by the words in the
   message. The plan says which planner was used.
3. Each step is checked: the task must belong to the project and be running or queued; deployment and
   production-release tasks are never paused from chat; new tasks must name a known agent.
4. Nothing happens until a person with task control or task creation rights presses **Confirm**. A running task
   then stops at its next safe step boundary and keeps its checkpoint, and the new task is queued with priority 1.
   The reply lists the task ids as evidence.

Questions that are not instructions are answered by each addressed agent from its recorded task history (the
same grounded answers as in stand-ups); free-form answers need a local model and say so when none is available.

## Permissions

| Action | Permission |
|---|---|
| Browse, search, read files, view checkpoints, changes, conversations | `project.read` |
| Save files, run commands, accept/reject/revert, create checkpoints | `project.write` |
| Start conversations, send messages, confirm a plan | `task.create` (confirming a pause also accepts `task.control`) |
| Index the project | `knowledge.index` |

## Verification

`tests/test_workspace.py` (5 tests) and the browser run in `docs/TEST_RESULTS.md` §10. Screenshots:
`docs/verification/ui_workspace_*.png`.

## Not built yet

- A real debugger (breakpoints, stepping). Debug output comes from commands run in the terminal.
- A graphical dependency graph; dependencies are shown as lists.
- Live streaming of terminal output; output appears when the command ends (time limit from the harness settings).
- Merging an agent's change with a person's concurrent edit: edits are refused while the agent runs instead.
