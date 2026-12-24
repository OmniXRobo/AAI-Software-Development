# AAI Software Factory 1.3.0 (code patch-038)

First step of the enterprise transformation: the core. The audit, the target architecture, the roadmap and the acceptance
criteria are in [docs/enterprise](enterprise/01_AUDIT_REPORT.md). There is no new page in this version; it closes the control
gaps the audit found, before new functions are built on them.

## What changes for you

* **Another person approves the production release.** Whoever starts a delivery, or changes its files by hand, cannot approve its
  release. If you work alone, add a second account with the role Release manager for the person who decides. The pipeline says so
  when nobody can approve. An administrator can change the rule in the settings (`approvals.separation_of_duties`); the change
  is in the audit log.
* **AAI never releases to production by itself.** The option "Also release to production without asking" of 1.2.0 is gone. Where
  it was on, AAI asks again, and the audit log says so. An automatic approval that was not used yet no longer counts. The same
  goes for business functions that change live data. Everything else in the "Fully automated" mode stays as it was.
* **A rejection needs a reason.** The next attempt works from it.
* **An approved document that changes goes back to its approver.** AAI checks this before development and before each deployment.
  A delivery that is already running may therefore ask once more for a document that was changed since.

## Business rules

* An approved rule cannot be set back to draft and changed. A change makes a new version, the approved version stays in effect
  until the new one is approved, and then it is marked as superseded.
* The people who wrote a version cannot approve it. Only a business analyst or product owner can approve or retire a rule.
* The page shows who decided and when, and has buttons to reject and retire.
* Agents always get the rules in effect. Rules that do not fit into the model's memory are named instead of dropped.

## Agents

* Each of the 53 agents belongs to one of 20 groups and has a contract: responsibility, input, result, permissions, approval,
  retries and whom it may call. The Agents page shows it.
* An agent that must produce a file fails when it did not. Until now it was reported as succeeded.
* A task receives the summary, files and decisions of the tasks it depends on.
* Delegation has limits: 3 levels, 25 sub-tasks for each task, 60 for each piece of work (`harness.delegation`), and never to
  another orchestrator. Sub-tasks can wait for each other.

## Several AAI servers on one database

* A task is started by one server only, and only one agent at a time writes in a project, also across servers.
* A restarted server leaves the running tasks of other servers alone. It takes them over after 15 minutes without a sign of life.

## Upgrade

As before: `APPLY_PATCH.cmd`. AAI makes a copy of its data first. The database gets four new columns and one index, and nothing
is removed. `ROLLBACK_PATCH.cmd` goes back. After going back, 1.2.0 works with the same data; it shows superseded rules as
"superseded" and does not know the new checks.

## Not in this version

* Executable business rules, data model, workflow engine, own roles and second factor: Phase 4.
* The input and result texts of the agent contracts are in English also on the Arabic page.
* No real model was used in the tests. Answers of models are scripted.
