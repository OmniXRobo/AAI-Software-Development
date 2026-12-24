# Acceptance report, version 1.2.0

What was run for this version. The report of [version 1.1.0](ACCEPTANCE_REPORT_V1.1.0.md) stays valid for everything else.

| Test | Result |
|---|---|
| Whole suite on Linux (unit, integration, API, database, browser) | 652 passed, 0 failed, 6 skipped |
| Whole suite on Windows Server | 640 passed, 1 failed, 17 skipped. The failed one showed a file name with `\\` instead of `/` in an error text; it is corrected in this version |
| Whole suite with AAI's data in PostgreSQL | 651 passed, 0 failed, 7 skipped |
| Every page in Chromium, English and Arabic, light and dark, desktop and tablet, with the accessibility rules WCAG 2.1 A and AA | 408 page views, 0 problems |
| Every page in Edge (Windows), Firefox and WebKit | 102 page views in each, 0 problems |
| Hostile requests on Windows and Linux | 0 problems |
| New installation, backup, restore on Windows and Linux | Passed |
| Upgrade of 1.1.0 and of 1.0.26, second run, undo, upgrade again, on Windows and Linux | Passed, content as before each time |
| Java debugging of a test with Maven 3.9 and Surefire 3.2, on Linux | Stops at the line, shows values, goes on |

## What was not tested

* Your own PC, its projects and its models. AAI cannot be reached there from the build environment.
* A real Azure DevOps or TFS server. The work item types were tested with a test double that answers like one, for
  projects with Epic, Issue and Task and for projects with the full set.
* A complete fully automated delivery with a real model. The pipeline ran through all stages with scripted model answers.
* The debugger on Windows with a Maven project (Python and plain Java debugging run in the Windows tests).
* Real microphones, and the Arabic texts by a native speaker.
