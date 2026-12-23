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
| 4 | Agents work more efficiently | Partly | Less text for the model and faster pages are measured. A better result with a real model is not proven: see "Real local model" |
| 5 | Builds and tests give real evidence | Passed | PHP, Node.js and .NET tests are now really run |
| 6 | Security and permission tests | Passed | Hostile requests to every route, role tests |
| 7 | Install, backup, restore, upgrade | Passed on Windows and Linux | "Installation" |
| 8 | Database content kept | Passed | Record counts before and after upgrade and rollback |
| 9 | No critical or high defect open | None known | The remaining limits are below |
| 10 | Windows and Linux | Passed for the program and tests | Automatic tests and installers on both |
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
| The Windows installer left out a part of Python when it installed into another folder than its own | Installation stopped at step 7 | Fixed, and tested on Windows with every change |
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

Qwen2.5 3B (4 bit) with llama.cpp on 4 processors, six programming tasks with hidden tests, at most 15 steps for each. Three of the tasks were also used to find the defects above, so they are not an independent measure.

| | patch-035 | 1.1.0, first run | 1.1.0, second run |
|---|---:|---:|---:|
| Tasks finished (hidden tests pass) | 0 of 6 | 0 of 6 | 1 of 6 |
| Code compiles at the end | 5 of 6 | 5 of 6 | 5 of 6 |
| Said it was done although it was not | 1 | 1 | 0 |
| Wrong tool calls | 57 % | 25 % | 32 % |
| Model calls | 63 | 69 | 75 |
| Total time | 14 minutes | 34 minutes | 49 minutes |
| Speed of the model during the run | 7.0 tokens/s | 3.9 tokens/s | 5.2 tokens/s |

What this shows, plainly:

* **A model of this size cannot do this work alone, with either version.** One task of six finished in one of two runs. That can
  be chance.
* Wrong tool calls fell by almost half or more. AAI now tells the model where the error is and accepts more ways of writing an edit.
* **The tasks took longer with 1.1.0.** The old version often gave up early after four errors in a row; the new one goes on.
  Other tests ran on the same computer during the first run, and the model itself was slower in both runs, so the times cannot
  be compared exactly.
* Whether a stronger model finishes more tasks was not measured. `python -m aai.llm.agentic_bench` runs the same tasks on any PC.

## Tests

| Test | Result |
|---|---|
| Whole suite on Ubuntu (unit, integration, API, database, browser) | 607 passed, 0 failed, 6 skipped |
| Whole suite on Windows Server 2025 | 596 passed, 0 failed, 17 skipped |
| Whole suite with AAI's data in PostgreSQL | 606 passed, 0 failed, 7 skipped |
| Every page, English and Arabic, in Edge, Firefox and WebKit (Safari's engine) | 102 page views in each, no script error, no server error, no missing text |
| Every page in Chromium with the accessibility rules WCAG 2.1 A and AA, light and dark, desktop and tablet | 204 page views, 0 violations |
| Hostile requests on Windows and Linux | 456 requests, 0 problems |
| Baseline before the upgrade, for comparison | 512 passed, 6 skipped |

Skipped tests need something that is not there: real voice models (3), and on one system each a PostgreSQL server or
programs of the other operating system.

## Security review

* Sign-in, sessions, CSRF, roles, project access, file paths, commands and SQL were read and tested. 456 hostile requests went to
  every route except 12 that start long work or end the session: no server error, no foreign data, no script accepted.
* `bandit` reports no high finding. Its 19 medium findings were read one by one: fixed SQL parts with placeholders (15),
  comparisons with an address (2) and AAI's own test reports as XML (2).
* `pip-audit` finds no known vulnerable package.
* Production still needs a person's approval. No security control was weakened.

**Cannot be solved safely within the present design:** agents' build tools run with the rights of the Windows user who runs
AAI. For untrusted code, run AAI under its own low-privilege account or in a virtual machine.

## Installation

The real packages were installed and used by a program (`tools/installer_check.py`) on Windows Server 2025 and on Linux. It runs
again with every change of the program.

| Step | Checked | Windows | Linux |
|---|---|---|---|
| New installation of 1.1.0, start | Sign-in over HTTP, version, project, page | Passed | Passed |
| Backup, all pipeline stages deleted, restore | Every count as before, sign-in | Passed | Passed |
| Upgrade of an installed 1.0.26 | Version 1.1.0 answers; projects, pipeline, sign-offs, users and files as before | Passed | Passed |
| Upgrade started a second time | Changes nothing | Passed | Passed |
| Undo | Version 1.0.26 answers, content as before | Passed | Passed |
| Upgrade again after the undo | As the first time | Passed | Passed |
| Upgrade from `patch-028` and from `patch-035` | Content as before; undo returns to the same patch | Not run | Passed |
| Damaged package, damaged database | Refused with the reason, nothing changed | Not run | Passed |

The packages carry SHA-256 values for every file and a list of all components (`SBOM.json`). Nothing is downloaded during
the installation.

## What was not tested

* A double-click on `APPLY_PATCH.cmd`. The program that it starts was run on Windows, but not the click itself.
* The user's own PC with its real pipeline, a graphics card, and models that are larger than 3 billion parameters.
* Real TFS, Active Directory, Exchange, SQL Server and Oracle systems (test doubles were used), and real microphones.
* The Arabic texts by a native speaker.

All known limits are in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## Undo

Double-click `ROLLBACK_PATCH.cmd` (Linux: `bash rollback.sh /path/to/AAI`). The program files return to the version before the
upgrade and the data stays, with the work done since. To return the data too, use `RESTORE_AAI.cmd` with the backup that
the installer names in step 5.
