# Development Workspace

Status: implemented and verified in Chromium against the real server and orchestrator, with a scripted model test
double (2026-12-03). Not yet run on Windows 11 or with a real local model.

The Development Workspace page (menu **Development Workspace**) is where a developer works on one project's files
next to the agents that change them.

| Area | What it does | Where |
|---|---|---|
| File explorer | All workspace files in folders that open and close; refreshes every 5 s. ✎ marks files a person changed. New file and Delete file. Build folders (`bin`, `obj`, `target`, `node_modules`, caches) are hidden | left |
| Search | Text (plain or regex), file names (wildcards) and symbols (from the project index) | left |
| Editor | Colours for all usual languages, find and replace (Ctrl+F), go to a line (Ctrl+G), fold blocks, matching brackets, completion of words, undo; mistakes are underlined. Save (Ctrl+S) creates a checkpoint first. **Format** puts the code in order | centre |
| Open files | Several files in tabs; a dot marks text that is not saved; it stays when you visit another page | centre |
| Structure (outline and dependencies) | Symbols of the open file; what it imports (resolved to project files) and which files import it. "Index project now" builds the index when it is missing | right |
| Assistant | **Fix or change code**: write what is wrong, and it proposes a change to the files. **Talk to the agents**: conversations with one agent or a group. Text or voice; history kept | right |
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

## Formatting

* **Format** arranges HTML, CSS, JavaScript, TypeScript, JSON, XML, Java, PHP and C#. It changes only the layout. Ctrl+Z takes it back, and the file changes only when you save.
* A file whose lines are squeezed together is shown in order when it opens. A line above the text says so, and **Show it as it is stored** shows the original.
* When the code has a mistake, it is not formatted, and the message names the line.

## The assistant changes code

1. Open the file, choose **Fix or change code**, and write what is wrong or what you want. Below the field stands what the assistant sees: the open file, the selected lines and the error of the last run (untick it to leave it out).
2. The local model proposes changes. AAI applies them to a copy of the project and compiles it. When that fails, the model gets the error and tries again, twice at most.
3. The proposal shows each file with the old and the new lines, and says whether it compiled. **Accept the change** writes it, after a checkpoint. **Refuse** changes nothing. **Take it back** restores the files as long as nobody changed them since.

After a failed run, **Fix it with the assistant** fills in the request. For larger work, hand it to the development agent as a task.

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

F5 goes on, F10 goes to the next line, F11 goes into the call and Shift+F11 out of it.

| Language | Compile and test | Debugger |
|---|---|---|
| Java | Maven or Gradle | `jdb`, part of every JDK |
| .NET | `dotnet build`, `dotnet test` | netcoredbg 3.2.0, comes with AAI for Windows |
| PHP | `php -l`, PHPUnit | Xdebug 3.5.3, comes with AAI for Windows and PHP 8.0 to 8.5 (64-bit) |
| Python | `compileall`, pytest | part of AAI |

Both work without internet and change no setting of PHP or .NET. The upgrade puts them into `development_tools\debuggers` of the AAI folder, and a newer version can be put there by hand:
the unpacked folder `netcoredbg`, or the file `php_xdebug-….dll`. When no debugger fits, the page says which one is missing; compiling, testing and starting work without it.
The application may be in a folder of the project, such as `backend`.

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

- Breakpoints for Node.js. Its tests and applications run with live output.
- A graphical dependency graph; dependencies are shown as lists.
- Live output in the Terminal tab (Run and debug has it); output appears when the command ends (time limit from the harness settings).
- Merging an agent's change with a person's concurrent edit: edits are refused while the agent runs instead.
