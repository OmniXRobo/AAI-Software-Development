# AAI Software Factory 1.4.0 (code patch-040)

Second step of the enterprise transformation: business engineering. Rules, tables and workflows are now models that AAI checks,
tries and turns into scripts, code and tests. A person approves them.

## Business rules that run

Give a rule logic on the Business Rules page and AAI derives test cases, finds contradictions, decides example data and writes
the rule as Python, JavaScript or Java with tests. [More](BUSINESS_RULES_ENGINE.md)

## Data model and workflows

Two new pages. The data model gives drawing, dictionary, access matrix and scripts for six databases, also for a change with the
way back. The workflow gives drawing, transitions, approvals with delegation and escalation, a trial, and code with tests. Scripts for SQL
Server, Oracle and Db2 have never run on a real server, and say so. [More](DATA_MODEL_AND_WORKFLOWS.md)

## Requirements

The Requirements page names what is missing, unclear, double or contradictory in the user stories, by fixed rules without a
model. A table shows each story from design to test result. "Not executed" stays there until AAI has run a test. New stories
also state objective, preconditions, flows, data, rules and dependencies; a circle of dependencies is refused.

## Delivery pipeline

A new stage before the development waits for unapproved drafts and gives the approved models to the development. **A delivery
whose development has not started yet gets this stage too.** Finished developments are not touched.

## People and approvals

* **Second factor.** Click your name at the top. Any authenticator app works, without a network. You get eight recovery codes.
  An administrator can require it for roles (setting `security.second_factor_roles`) and reset it for a person.
  If no administrator can sign in: `aai reset-second-factor NAME` on the server. Single sign-on is not asked: the
  identity provider checks there.
* **Stand-ins.** On the Approvals page, name a person who decides for you until a day. The record names both. A stand-in cannot
  approve what you must not approve and cannot pass it on. Rules, data models and workflows are not handed over.
* **Roles of your own** on the Roles page: which permissions, and which stages they approve. Managing users, settings and the
  system stay with the administrator.
* Clicking your name also lets you change your password.

## Also in this version

Everything of [1.3.1](RELEASE_NOTES_V1.3.1.md): requirements from a file, large requests worked through epic by epic, template text refused.
From the corrections after 1.3.0: a blocked build names the package that holds the missing tool, and an offline .NET 8 package
can be built (`tools/make_dotnet_bundle.py`).

## Upgrade

As before: `APPLY_PATCH.cmd`, from 1.0.26 or later. AAI copies its data first. The database gets four new tables and one new column;
nothing is removed. After `ROLLBACK_PATCH.cmd` the earlier version works with the same data, but does not know second factors,
stand-ins and your own roles.

## What was tested (24 December 2026, Linux)

| Check | 1.3.0 | 1.4.0 |
|---|---|---|
| All tests on SQLite, with database scripts on PostgreSQL 16 and MySQL 8.0 | 674 passed, 0 failed, 7 not executed | 780 passed, 2 failed, 6 not executed. Both were corrected and passed when run again |
| All tests on PostgreSQL 16, after the corrections | 671 passed, 0 failed, 9 not executed | 780 passed, 0 failed, 8 not executed |
| Pages opened in English and Arabic | 102, 0 problems | 106, 0 problems |
| Attack check | 0 problems, 13 routes left out | 0 problems in 518 requests, 14 routes left out |
| Code security scan (bandit) | 0 high, 26 medium, 96 low | 0 high, 31 medium, 97 low |
| Dashboard, median | 9.5 ms | 10.5 ms |
| Agent scorecard, median | 610 ms | 630 ms |
| 8 users at once | 105 requests per second | 100 requests per second |

The two failures: a test called a function with a shortened pipeline record, and a second deployment on this PC found its port still in use for
a moment after the first one was stopped. The second one could also happen to you; AAI now waits for the port. The new findings of
the scan are SQL texts made from names that AAI has checked before, and the choice of examples for tests. Both versions were
measured once, one after the other on the same machine, so small differences mean nothing.

These figures are from before 1.3.1 was joined in. With 1.3.1, all tests on SQLite: 790 passed, 1 failed, 10 not executed. The failure was a
test that expected the older wording of a message; it was corrected and passes.

Windows, and the upgrade from 1.0.26, 1.1.0, 1.2.0, 1.3.0 and 1.3.1 with its undo, are tested by the automatic tests of the pull request.

## Not in this version

* AAI does not check yet that the finished application follows the approved model (Phase 5).
* No C# or PHP code from rules and workflows.
* An approval with conditions. A person rejects with a reason or approves.
* No QR code for the authenticator app: the key is typed in.
* .NET 8 left Microsoft's support in November 2026. The .NET starting point moves to a supported version in Phase 5.
* No real model was used in the tests. Answers of models are scripted. The new Arabic texts were not read by a native speaker.
