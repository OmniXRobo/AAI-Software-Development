# Development Workspace

Status: implemented and verified in Chromium against the real server and orchestrator, with a scripted model test
double (2026-12-03). Not yet run on Windows 11 or with a real local model.

The Development Workspace page (menu **Development Workspace**) is where a developer works on one project's files
next to the agents that change them.

| Area | What it does | Where |
|---|---|---|
| File explorer | All workspace files in folders that open and close; refreshes every 5 s. ✎ marks files a person changed. New file and Delete file. Build folders (`bin`, `obj`, `target`, `node_modules`, caches) are hidden | left |
| Search | Text (plain or regex), file names (wildcards) and symbols (from the project index) | left |
| Editor | Syntax colouring for Python, Java, C#, PHP, JavaScript/TypeScript, SQL, HTML/XML, CSS and shell; Save creates a checkpoint first | centre |
| Open files | Several files in tabs; a dot marks text that is not saved; it stays when you visit another page | centre |
| Structure (outline and dependencies) | Symbols of the open file; what it imports (resolved to project files) and which files import it. "Index project now" builds the index when it is missing | right |
| Assistant | Conversations per project with one agent or a group; text or voice input; history kept and resumable | right |
| Agents | What the agents of this project do now, and how far the development is | right |
| Run and debug | Compile, run all tests or one, start the application, and debug: stop at a line, see values, go line by line, ask the value of an expression. See below | bottom |
| Changes | Compare the workspace with any checkpoint; side-by-side blocks; accept all, reject all, reject one file, keep selected blocks, revert the workspace | bottom |
| Problems | Syntax mistakes (Python, JSON, XML), errors of the last compile and test run, open security findings; a click opens the line | bottom |
| Git | Uncommitted changes, their text, commit, history | bottom |
| Traceability | Each story with its code, tests, test result and state | bottom |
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
  stopping, so code is never edited by two writers at once. The page shows which task is running, and **Pause agents and
  edit** stops the project's agents, also in the middle of a model's answer. No task of the project starts until **Resume the
  agents**. The tasks then go on where they were.
- If somebody else changed the file after you opened it, AAI does not save over it. You choose which text stays.
- A file you changed is protected: AAI's own generators leave it alone, and an agent must read your version before it may
  change it. "Let AAI manage this file again" ends that.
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

## Run and debug

1. Open **Run and debug** below the editor and press **Compile**, **Run all tests** or **Start the application**. The output
   appears while it runs. A place such as `Order.java:12` in the output opens the file at that line.
2. To stop at a line, click its number in the editor (or press F9 on the line) and choose a **Debug** button. When the program
   reaches the line, the page shows the values there and how the program got there. Go on with *Next line*, *Into the
   call*, *Out of the call* or *Continue*, or write an expression to see its value.
3. After a failure, **Ask an agent to fix this** creates a task for the development agent with the error and the output.

Everything runs in a copy of the saved files, so it works while an agent is busy and leaves nothing behind. The commands
follow the project's technology and `docs/aai/run.json`, and pass the same allow-list as the agents' commands.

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

- Breakpoints for .NET, PHP and Node.js. Their tests and applications run with live output.
- A graphical dependency graph; dependencies are shown as lists.
- Live output in the Terminal tab (Run and debug has it); output appears when the command ends (time limit from the harness settings).
- Merging an agent's change with a person's concurrent edit: edits are refused while the agent runs instead.
