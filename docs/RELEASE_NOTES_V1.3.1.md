# AAI Software Factory 1.3.1 (code patch-039)

Corrects what went wrong in task #100 ("create user stories and acceptance criteria") on the intranet PC: a request with 38 epics
ended as "Succeeded" with two stories that held only template text. It contains everything of 1.3.0.

## What was wrong

* The whole request went to the local model as one task. It lost its way after a few steps.
* AAI accepted "[Description of Business Rule 1]" as requirements and "[Title of User Story 1 ...]" as a user story.
* The agent said "The task cannot be completed", and AAI showed the task as succeeded.
* The template stories could not be replaced: AAI protected them like real work.
* A rule about AAI's own documents was proposed as a rule of the business.

## What changes for you

* **Load requirements from a file.** On the page Delivery, "Load requirements from a file" takes one ZIP with requirements that were
  written outside AAI. AAI checks it, shows what will change, and loads it when you agree. A running delivery starts again at the
  requirements; its code is kept. The documents then wait for approval as always. The next ZIP adds to the first one, and an entry
  with the same number replaces the earlier version.
* **Large requests are worked through epic by epic.** When a request names four or more epics or modules, AAI keeps the list and asks
  the model for one piece at a time: the requirements of one epic, the stories for at most four operations, the detail of one story,
  its acceptance criteria. Each piece is checked and saved. Pause, Retry and a restart of the PC continue where it stopped.
* **Template text is refused** in requirements, user stories, test cases and business rules. Real entries take the place of the
  templates an older version accepted.
* **A task that did not do its work is not shown as succeeded.** This also goes for an agent that says so itself.
* **Earlier versions are kept.** Before requirements, stories or test cases are replaced, AAI puts a copy into `docs/aai/history`.

## The file with requirements

Files count by name in any folder and are joined in the order of their paths: `requirements.md`, `user_stories.json`,
`test_cases.json`, `business_rules.json`. Other `.md` and `.csv` files are kept in `docs/aai/requirements`. A README is ignored.
AAI refuses the file, and names each reason, when a number is used twice, a story has no detailed acceptance criteria, a criterion
of a loaded story has no test case, a link leads nowhere, or an entry is a template. Business rules arrive as drafts; the person
who loads them cannot approve them.

## Upgrade

As before: `APPLY_PATCH.cmd`. The database does not change. `ROLLBACK_PATCH.cmd` goes back. From this
version on, the installer refuses to put an older version over a newer one.

## What was tested (24 December 2026, Linux)

* All tests on SQLite: 691 passed, 0 failed, 6 not executed (1.3.0: 674 passed).
* New tests: the file with requirements in a running and in a new delivery, in a real browser, with wrong files and with paths that
  try to leave the folder; a request with 13 epics from task to saved stories, with a piece that fails and is continued.
* Windows, and the upgrade with its undo, are tested by the automatic tests of the pull request.

## Not in this version

* No real model was used in the tests. How good the texts of your local model are, and how long it needs, is not measured. A request
  with 38 epics needs several hundred answers of the model, so expect many hours.
* AAI finds operations without a story by comparing words. It names them for you to check; it is not a proof.
* The reasons and warnings of the file check are in English also on the Arabic page.
