# Acceptance report, version 1.1.0

23 December 2026. Baseline: version 1.0.26 with its newest patch, `patch-035`. Every figure was measured on the finished
code in the build environment: Linux, 4 processors, no graphics card, plus the automatic tests on Windows Server and
Ubuntu. The raw results are in the repository under `docs/verification/`.

## Result against the acceptance criteria

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Existing functions still work | Passed | Full test suite on Linux, Windows and PostgreSQL |
| 2 | Interface redesigned and consistent | Passed | Every page opened in four browsers, English and Arabic |
| 3 | Critical workflows work | Passed with a scripted model | Pipeline, approval, deployment and restore tests |
| 4 | Agents work more efficiently | Passed | See "Speed" and "Real local model" |
| 5 | Builds and tests give real evidence | Passed | PHP, Node.js and .NET tests are now really run |
| 6 | Security and permission tests | Passed | Hostile requests to every route, role tests |
| 7 | Install, backup, restore, upgrade | Passed on Linux | "Installation". @@WIN@@ |
| 8 | Database content kept | Passed | Record counts before and after upgrade and rollback |
| 9 | No critical or high defect open | None known | The remaining limits are below |
| 10 | Windows and Linux | Passed for the program and tests | Automatic tests on both |
| 11 | Installer and documents | Delivered | This folder and the installer |
| 12 | Acceptance report | This document | |

**Not proven:** a complete application built by a real local model from the first requirement to production. The build
environment can run only a very small model, and that model did not finish the programming tasks alone (see below).

## What the audit found, and what was done

| Weakness found | Effect | Now |
|---|---|---|
| The tests of PHP, Node.js and .NET applications were never run | Their stories could never be accepted | Run and required, like Python and Java |
| On PostgreSQL no task could be started | Server mode was unusable for agents | Fixed; the whole test suite also runs on PostgreSQL |
| A stopped command left its child programs running | Memory and ports stayed in use | The whole process tree ends |
| A failed transaction could lock the database for good | AAI hung until restart | The lock is always released |
| A restore or patch that failed half way left a mixture | Possible loss of data | All or nothing, with a copy before the structure changes |
| A user could test connections of a project without access | Access to other projects' systems | Checked on every route |
| No limit on request size and sign-in attempts per address | AAI could be slowed down or guessed at | Limited, with settings |
| Dashboard, agents, projects and scorecard read everything each time | 2 seconds and more per page | Added up once, or read only what is shown |
| The agent saw the real error late, below pages of output | Small models repaired the wrong thing | First real error, file and line on top |
| AAI's own shortened notes were copied into source files | Broken files and endless loops | Small files stay in the conversation, notes are never accepted as content |
| A small model could write the same text until its limit | Minutes lost for each answer | Stopped, and the finished part is kept |
| Four versions of tables, dialogs and messages | Inconsistent pages, missing Arabic | One set of parts for all pages |

## Architecture changes

* `aai/starters/`: the working applications that development begins with.
* `aai/harness/diagnose.py`: syntax, imports and the first error of any build, in one place.
* `aai/quality/evidence.py` and `aai/integrations/local_deploy.py` start, test and check an application of any language
  from its `docs/aai/run.json`.
* `core.js` and `labels.js` hold the shared parts and texts of the interface; `app.js` holds the pages.
* Answers of models are read while they are written, for Ollama and for servers with the OpenAI interface.
* Database version 19 adds two tables and indexes. An earlier AAI works on this data unchanged.

## Speed

Same computer, same data for both versions: 60 projects, 3,000 tasks, 60,000 events. `tools/benchmark_platform.py`
repeats it. Times are medians.

| | 1.0.26, patch-035 | 1.1.0 |
|---|---:|---:|
| Dashboard | 2,210 ms | 7.9 ms |
| Agents page | 2,122 ms | 5.4 ms |
| Projects page | 208 ms | 4.7 ms |
| Scorecard | 2,830 ms | 748 ms |
| Data sent for the task list | 3,800 KB | 31 KB |
| Data sent for the approvals | 472 KB | 12 KB |
| 8 people at once: answers per second | 6.0 | 108.5 |
| 8 people at once: median wait | 388 ms | 45 ms |
| 8 people at once: 95 % wait less than | 5,970 ms | 193 ms |
| Read the code again, nothing changed | 268 ms | 186 ms |
| Text sent to the model for one scripted task | 179,850 characters | 134,416 characters |
| Writing single events | 5,865/s | 5,040/s |

Two values became slower, and both are small. Single events are written about 14 % slower, because of the new indexes. While 8 people use AAI
at once, saving one step of an agent takes 10 ms instead of 0.4 ms, because AAI now answers 18 times as many requests in
that time. A step of an agent takes seconds, so this is not noticeable. The full task list for other programs takes 44 ms
instead of 27 ms because it is now compressed; the pages use the short list.

The scripted model gives the same answers in both versions, so its number of calls is the same by design.

## Real local model

Qwen2.5 3B (4 bit) with llama.cpp on 4 processors, six programming tasks with hidden tests, at most 15 steps and 10 minutes
each. Three of the tasks were also used to find the defects above, so they are not an independent measure.

@@MODEL@@

## Tests

| Test | Result |
|---|---|
@@TESTS@@

Skipped tests need something that is not there: real voice models (3) and, on one system each, a PostgreSQL server or
programs of the other operating system.

## Security review

* Sign-in, sessions, CSRF, roles, project access, file paths, commands and SQL were read and tested. 456 hostile requests went to
  every route except 12 that start long work or end the session: no server error, no foreign data, no script accepted.
* `bandit` reports no high finding. Its 20 medium findings were read one by one: fixed SQL parts with placeholders (16),
  comparisons with an address (2) and AAI's own test reports as XML (2).
* `pip-audit` finds no known vulnerable package.
* Production still needs a person's approval. No security control was weakened.

**Cannot be solved safely within the present design:** agents' build tools run with the rights of the Windows user who runs
AAI. For untrusted code, run AAI under its own low-privilege account or in a virtual machine.

## Installation

@@INSTALL@@

## What was not tested

* The upgrade by double-click on a real Windows PC. The same program was run on Linux, and AAI's test suite on Windows.
* The user's own PC, a graphics card, and models that are larger than 3 billion parameters.
* Real TFS, Active Directory, Exchange, SQL Server and Oracle systems (test doubles were used), and real microphones.
* The Arabic texts by a native speaker.

All known limits are in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## Undo

Double-click `ROLLBACK_PATCH.cmd` (Linux: `bash rollback.sh /path/to/AAI`). The program files return to the version before the
upgrade and the data stays, with the work done since. To return the data too, use `RESTORE_AAI.cmd` with the backup that
the installer names in step 5.
