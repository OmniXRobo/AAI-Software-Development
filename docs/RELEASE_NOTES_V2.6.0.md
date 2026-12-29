# AAI Software Factory 2.6.0 (code patch-054)

A project can now be developed by a team of AI members instead of a single agent. You choose when you create the project. It contains everything of [2.5.1](RELEASE_NOTES_V2.5.1.md) and [2.5.0](RELEASE_NOTES_V2.5.0.md).

## The AI team

* **New project** asks who develops it: a single AI agent, as before, or a team. For a team you choose how many members each role has, change every member, and see the plan before anything is created.
* Nine roles: business analyst, solution architect, UI/UX designer, developer, functional tester, QA automation, performance tester, DevOps and technical writer. You can add roles of your own.
* The AI project manager PM-01 divides the work, starts what can run side by side, gives waiting tasks to free members and reports what waits for you.
* Every task has its own Git branch. AAI builds and tests it, and somebody who did not write it reviews it, before it is merged.
* Testers work independently. Their defects go to a developer, and only a passing retest or the confirmation of another tester closes them. An open defect stops the completion until you accept the risk.
* The main branch changes once, at the end, after a security scan, a last build and test of the whole result, and the approval.
* Eleven new pages and the wizard, in English and Arabic, light and dark. All numbers come from the records of the project.
* An existing project can change over to a team after a question. Its documents, code, tasks and history stay.

Projects with a single agent work as before, and it stays the default.

## Also new

* A new project can hold type, business domain, stack, database, complexity and priority. The first agent reads them.
* The page of an approval shows the changed lines and the screens of a design.

## What was tested

* Whole projects, from the request to the merge into the main branch, with all roles: parallel modules, conflicts, failing builds, defects with retest, a restart in the middle, pause, cancel, change over from a single agent and hand-over back to one. On SQLite and on PostgreSQL 16.
* One developer and one reviewer through the real agent loop, with a scripted model server.
* The wizard and the pages of the team in Chromium: English and Arabic, light and dark, wide and phone width, and the accessibility rules WCAG A and AA with axe-core.
* The complete test suite on Linux: 1131 passed, 39 skipped, 6 failed. Two of the six were tests of 2.5.1 that are corrected since, and one passed when it ran again by itself. The other 3 fail without this version in the same test environment: two need the PHP extension bcmath, and one expects another line number for a mistake in a JSON file.

**Not tested yet: Windows, and a team with a real local model.** The members in the tests follow a script. They use the real tools, Git, builds and tests of AAI, but how well a small model fills the roles is not known.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. Database migration 25 only adds tables and columns. `ROLLBACK_PATCH.cmd` works; the earlier version ignores what it does not know. Press Ctrl+F5 once afterwards.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
