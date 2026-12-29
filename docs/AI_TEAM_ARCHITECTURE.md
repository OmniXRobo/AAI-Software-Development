# AI development team: architecture

Since 2.6.0 a project is developed in one of two ways. The person chooses when the project is created.

| Mode | What happens | Stored as |
|---|---|---|
| Single AI agent (default) | The delivery with its steps, as before | `projects.execution_mode = 'single'` |
| AI development team | Members with separate roles work on branches of their own; a project manager assigns, checks and merges | `projects.execution_mode = 'team'` |

How to use it is in the [user manual](USER_MANUAL.md), section 8. Limits are in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## What was reused

The team is a layer above parts that AAI already had. It has no second agent runtime, queue, approval or defect list.

| Need | Existing part |
|---|---|
| Run an agent with tools, model and limits | `aai/harness`, `aai/orchestrator` (every piece of work is a task in the normal queue) |
| Approvals of a person, bound to the content | `aai/approvals` |
| Defects | table `defects`, with new columns for the team |
| Audit | table `audit`, actions that start with `team.` |
| Security scan, project index, notifications, starters | the same services as a delivery |

## Modules in `aai/team`

| File | Job |
|---|---|
| `roles.py` | Built-in roles, own roles, check of the members |
| `setup.py` | Preview, creation, change over from a single agent, first tasks |
| `plan.py` | Calculates tasks, dependencies, owners and parallel steps. No model, no database |
| `engine.py` | The project manager PM-01: the loop, completion, merge into the main branch |
| `work.py` | Chooses who works, starts agents, limits what they may touch, takes over the result |
| `integration.py` | Builds and tests, review, approval, merge into the integration branch |
| `testing.py` | Result of the testers, defects, correction and retest |
| `talk.py`, `tools.py` | Messages, questions, decisions, and the tools of the members |
| `control.py` | What a person can do: pause, reassign, split, accept a risk |
| `repo.py` | Git: branches, working folders, merges |
| `records.py`, `views.py` | Reading and writing records; the numbers of the pages |

PM-01 is a set of rules, not a language model. A small local model can therefore not lose the thread of a project, and the same records always lead to the same step. The members do the thinking and writing.

## Life of a task

`backlog` → `ready` → `assigned` → `in_progress` → `pending_review` → `approved` → `completed`

Side states: `changes_requested` (the author corrects it), `blocked` (waits for a correction or a person, the reason is shown), `failed` (its attempts are used up), `cancelled`.

1. A task becomes ready when every task it needs is finished. Development tasks exist only after the user stories were approved, and wait for the architecture and the API contracts.
2. PM-01 gives it to its owner. If the owner is busy, a free member with the same role and skill may take it (setting "Give waiting tasks to a free member").
3. The member works in a folder of its own. AAI commits the result with the member as author.
4. AAI brings in the newest integration branch. A conflict goes back to the author.
5. AAI itself runs build and tests. What an agent reports never counts.
6. A member who did not write it reviews it. If the team has nobody else, the review agent of AAI does it. Documents of the analysis, architecture, design and test cases need the approval of a person instead. When the person set the project to "Fully automated", AAI records these approvals itself, the last merge into the main branch included, and marks them as automatic.
7. The change is merged. If somebody else was merged meanwhile, steps 4 and 5 run again.

A task that is not accepted goes back with the reason. After the number of attempts in the settings (4) it is marked failed and a person is asked; other work goes on.

## Git

| Branch | Content |
|---|---|
| one for each task, such as `feature/…`, `fix/…`, `docs/…` | The work of one member, in its own Git worktree |
| `integration` | Accepted work of everybody |
| `main` (or the branch the project already uses) | Changes only at the end, after a person approved exactly that commit |

The end needs all of this: every task finished, no unsettled defect, a security scan without critical or high findings, a last build and test of the whole result, independent tests (or a person who accepts that there are none), and the approval. Nothing is pushed, no history is rewritten and no branch is deleted.

## Defects

A tester reports a defect. PM-01 gives it to a developer as a correction with the failing test on the branch. The developer cannot change that test. The defect closes only when AAI ran the test again and it passes, or, without a test, when a tester who did not correct it confirms it. An unsettled defect of any severity stops the completion until a person accepts the risk with a reason; critical ones are named first. Name, time and reason are stored.

## Security

* A member writes only where its role allows: documents, code, tests or deployment files. The guard is checked at every write and again at the commit. What lies outside is taken back and recorded.
* Reviewers and members who answer questions work on a copy they can only read.
* A member works in the folder of its own branch, with the same rules of the harness for commands and paths as a single agent. Its Git folder is not a place it can write to, and it gets no tool to delegate work.
* Messages, results and outputs are cleaned of passwords and keys before they are stored.
* Every address of the API checks the right and the project of the person.
* Questions of members and texts of files are data. They cannot approve, merge or change settings.

| Right | Allows |
|---|---|
| `project.read` | See the pages |
| `task.create`, and one of the roles administrator, product owner, project manager or technical lead | Create and change the team, its members, tasks, messages and risks |
| `approval.decide`, and one of these roles or developer | Review a merge |

## Database (migration 25)

It only adds. New tables: `teams`, `team_roles`, `team_members`, `team_tasks`, `team_task_deps`, `team_task_runs`, `team_messages`, `team_merges`, `team_checks`, `team_snapshots`. New columns: the mode and profile of a project, and on `defects` the task, assignee, reporter and accepted risk. It runs on SQLite and PostgreSQL.

`team_task_runs` connects a team task to the real agent task, so every status on a page leads to the steps of an agent. `team_snapshots` holds one line each time a number changed; the trend charts draw only these.

## API

All addresses are in `aai/web/routes_team.py`.

| Address | Use |
|---|---|
| `GET/POST /api/team/roles`, `POST /api/team/draft`, `/preview` | Roles, suggested members, the plan before anything is stored |
| `GET/POST /api/projects/{id}/team` | Dashboard; create |
| `…/team/control`, `/settings`, `/accept-untested` | Pause, resume, cancel, reopen; settings |
| `…/team/manager`, `/board`, `/code`, `/defects`, `/messages`, `/activity`, `/report` | The pages and the progress report |
| `…/team/members`, `/api/team/members/{id}` | Add, change, pause, remove |
| `…/team/tasks`, `/api/team/tasks/{id}`, `/control`, `/split` | Add, reassign, retry, cancel, split |
| `/api/team/merges/{id}`, `/decide`, `/mockups/{name}`, `/api/team/checks/{id}` | Changes, review, output of a check |
| `/api/team/defects/{id}/accept-risk`, `/api/team/messages/{id}/answer` | Risk, answer |

## Screens

`team_wizard.js` (new project, change over), `team.js` (dashboard, project manager, task board, code integration, defects, messages and decisions, activity), `team_details.js` (task, member, merge request), `team_words.js` (Arabic), `team.css`.

## Tests

| File | What it proves |
|---|---|
| `tests/test_team_engine.py` | Whole projects with real Git, builds and tests; conflicts, defects, restart, change over |
| `tests/test_team_model.py` | One member through the real agent loop, with a scripted model server |
| `tests/test_team_api.py` | Rights, projects of other people, validation |
| `tests/test_ui_team.py` | Wizard and pages in Chromium, both languages |

Run them with `python -m pytest tests -k team`.
