# QA and automation

## Results

Every check ends as **passed**, **failed**, **blocked** (something is missing on this computer), **not executed** or **not applicable**. Only a check that ran can be
passed. A blocked check names what is missing.

## What runs for a generated application

`aai/quality/generated.py` works on a copy, never in the project itself:

1. Build the server and the front end.
2. Unit tests: limits of every rule, every role in every state (PHPUnit, JUnit or xUnit; Vitest for the front end).
3. Start with an empty database, black-box checks of the API: functions, refusals, data integrity, workflows.
4. Browser tests with Playwright.
5. Secret and weakness scan of the source, dependency check.
6. A short load with JMeter.

For an application that an agent wrote, `aai/quality/evidence.py` builds it and runs the project's own tests.

## Playwright

* Browser: installed Edge or Chrome. Nothing is downloaded. The version of Playwright is fixed in the front end's `package-lock.json`.
* Tests: `frontend/e2e/app.spec.ts`, configuration `frontend/playwright.config.ts`. The administrator adds a unit and a person with every role; every page of the
  menu is opened in English and Arabic and checked with accessibility rules; a record is created, found, changed and still there after a reload; the
  menu works at telephone width. Dependent lists, files, exports and approvals are checked at the API, not in the browser.
* Evidence: a trace (with pictures of each step) of every failed test. Videos are not recorded.
* By hand: start the application, then `npm --prefix frontend run e2e`.
* AAI's own browser tools for agents work with the same browsers; the page **Testing** shows the runs, page **Defects** the findings.

## JMeter

See [PERFORMANCE_TESTING.md](PERFORMANCE_TESTING.md).

## Repair

A failed check goes back to development. At most five repair cycles (`pipeline.max_fix_cycles`). The delivery page shows ten facts for each repair: failure, requirement and
test, cause, files, patch, review, place, failed check again, regression tests, outcome. A fact that does not exist is missing, never guessed.

## AAI's own tests

`python -m pytest -q` (about ten minutes). With PostgreSQL: set `AAI_TEST_POSTGRES`. Real generated applications: `AAI_REAL_APPS=1`. All pages with
accessibility rules: `tools/ui_check.py`. Installer: `tools/installer_check.py`.
