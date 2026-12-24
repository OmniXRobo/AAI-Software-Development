# AAI Software Factory 1.2.0 (24 December 2026)

For version 1.1.0 and every 1.0.26 installation. Projects, pipelines, sign-offs, users, settings and connections stay. The code
version is `patch-037`. What was tested is in [ACCEPTANCE_REPORT_V1.2.0.md](ACCEPTANCE_REPORT_V1.2.0.md).

## One project for all pages

* Every page that shows project data has the same project list at the top. AAI remembers your choice for the other pages and
  the next visit, and each page shows only that project. "All projects" shows everything.

## What runs now

* The dashboard, projects, pipeline, workflow and workspace pages show each running task with its run time, what it is doing at
  this moment (for example "is writing src/.../Order.java"), its last steps, and how many stages each project has finished.

## Fully automated mode

* A project has three modes: "Ask at every step", "Ask at stage approvals only" and the new **"Fully automated (no approvals)"**.
  Change it on the project or pipeline page. An administrator, product owner, project manager or technical lead can switch it on.
* AAI then goes through requirements, stories, tests, design, technology, development, the test server and the manual
  sign-offs by itself. Every automatic approval is marked as automatic, with who allowed it. Nobody's name is used as a decision.
* **The production release still asks**, unless a release manager also ticks "Also release to production without asking".
* Failed builds, tests and security checks still stop the work.

## TFS / Azure DevOps

* AAI asks the project which work item types it has and uses those. A project with only Epic, Issue and Task (the "Basic"
  process) now works: a feature or a story becomes an Issue under its Epic. You can also choose the types in the connection.
* A TFS row that was skipped has a new button, **Create in TFS now**.
* A story breakdown that is too thin for the request is sent back once and then flagged for you.

## Edit, compile, run and debug

* **Pause agents and edit** stops the agents of the project at once, also in the middle of a model's answer, until you press
  "Resume the agents".
* Agents and AAI do not overwrite your changes without reading them first. If a file changed after you opened it, AAI asks
  instead of saving over it. You can create and delete files.
* **Run and debug** in the workspace: compile, run all tests or one, start the application, with live output. For Java and
  Python you can stop at a line, see the values and go on line by line.
* "Ask an agent to fix this" gives an error to the development agent.

## Stand-up meeting

* The agents say in everyday words what was done yesterday, what happens today, which problems there were, and what help they
  need from you. English and Arabic, also spoken and in the minutes.
* Instructions are chosen by name instead of by number. The voice panel no longer covers the question and instruction boxes and
  starts in the language of the meeting.

## Corrected

* An agent that asked for an agent that does not exist now gets the list of the real ones (task #91 on your PC).
* An agent that kept reading the same files is told to write its document or finish (#94).
* A finished development plan stayed at 92 %, because an entry about the task itself was counted as open work.
