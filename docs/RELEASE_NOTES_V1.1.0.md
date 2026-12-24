# AAI Software Factory 1.1.0 (23 December 2026)

One upgrade of the existing system, for every 1.0.26 installation with any of its patches. Nothing has to be set up
again: projects, pipelines, sign-offs, users, settings and connections stay. The code version is `patch-036`.

What was tested and what could not be tested is in [ACCEPTANCE_REPORT_V1.1.0.md](ACCEPTANCE_REPORT_V1.1.0.md).

## Interface

* The menu is grouped by work and can be folded. Ctrl+K opens a search that goes to any page or project.
* The dashboard starts with "Needs you": approvals, questions and failed stages that wait for a person.
* Every table can be searched and sorted and shows 25 rows at a time. Tables, forms, dialogs, messages, empty pages,
  loading and errors look and work the same on every page. A page that fails to load says why and offers to try again.
* The pipeline shows its stages as one track with the next step in words. Approvals are split into waiting and decided.
* The code editor warns before unsaved changes are lost and saves with Ctrl+S.
* Complete Arabic, right to left, in light and dark. Every page passes the automatic WCAG 2.1 A and AA rules.

## Development

* **PHP, Node.js and .NET applications can now pass AAI's verification.** Their tests were never run before, so their
  stories stayed "partial" for ever. "This PC as the test server" and the system test work for them too.
* **Starters.** Choose "Plain PHP", "Web pages without packages" (Node.js), "ASP.NET Core ... (works offline)" or FastAPI,
  and development starts from a small working application with sign-in, roles, an SQL database, a page and tests. It needs
  no internet. Java keeps its own foundation.
* **AAI names the error.** It checks the syntax of a file when an agent writes it, names broken files before the first
  step, and puts the first real error of a build, with file and line, on top.
* A small model no longer copies AAI's own note about an old file into the file. An answer that only repeats itself is
  stopped, and the finished part is kept.
* An unchanged file is not read again, passed checks are reused until a file changes, and a solution that failed is not
  tried again. Simple work can go to a light model and hard work to a strong one (Local LLM Manager).

## Speed

The dashboard, agents, projects and scorecard pages answer 4 to 390 times faster on a large database, and the task list
sends less than 1 % of the data it sent. With 8 people at the same time AAI answers 108 requests a second instead of 6. See
the report.

## Safety and reliability

* A stopped or timed-out command ends with every program it started. .NET builds leave no build servers behind.
* Stopping a task or using the kill switch reaches a running command within about a second.
* A backup is restored completely or not at all. The database is copied before its structure changes.
* On PostgreSQL no task could be started. That is fixed.
* A user could test a database connection of a project they have no access to. That is closed.
* The size of requests is limited, and so are failed sign-ins from one address.

## Installing and undoing

See `README.txt` in the installer. The upgrade takes a backup first. Undoing it puts the earlier program files back and
keeps your data, with the work done since.

## For administrators

* New settings, all with safe defaults: `server.max_request_mb`, `server.login_failures_per_address`,
  `backups` (one automatic backup a day), and `llm.tiers` (light and strong models).
* The database gets two tables (`command_results`, `solution_memory`) and indexes. Nothing is removed or renamed.
* No address of the API was removed. `/api/tasks?view=list`, `/api/approvals?limit=`, `/api/system/backups` and
  `/api/system/database` are new.
