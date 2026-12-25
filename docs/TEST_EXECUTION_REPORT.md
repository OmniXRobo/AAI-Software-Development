# Test execution report, version 2.0.0

25 December 2026. Build computer: Linux, 4 processors, 15 GB of memory, no graphics card, Python 3.12, PHP 8.3, Java 21 with Maven 3.9, .NET SDK 10.0.116, Node.js 22, Apache JMeter 5.6.3, PostgreSQL 16.
Windows: automatic checks of GitHub on Windows Server (latest). **Passed** means it ran and was right. What did not run is listed as not executed.

## AAI itself

| Check | Result |
|---|---|
| All tests on SQLite, with the browser tests in Chromium | 920 passed, 0 failed, 25 not executed (9 are the real applications below, the others need servers or systems that are not here) |
| Tests on PostgreSQL 16, without browser and voice tests | 826 passed, 0 failed, 15 not executed. 10 of them failed in the first run because the test command had a password in the wrong place; they passed when repeated correctly |
| Hostile requests to every address | 573 requests, no problem |
| Every page in English and Arabic, light and dark, computer and telephone width, with accessibility rules (WCAG 2 A and AA) | 528 page views, no problem |
| Known weaknesses of the Python packages (pip-audit) | None |
| Static security analysis (bandit) | No high finding. 31 medium ones in constructed SQL with fixed names and bound values, reading of own test results, and the debugger; none is in a file that is new in 2.0.0 |
| Windows, Linux, Firefox, WebKit, Edge, MySQL in GitHub's checks | All passed on 25 December: Linux with SQLite and Chromium 921 tests, Linux with PostgreSQL and MySQL 928, Windows Server 909; every page also in Firefox, WebKit and Edge |

During the work the suite found three failures: a delivery without data was not handled, an import in the wrong place, and a test that used the real JMeter by mistake. GitHub's computers found two more: time zones in ASP.NET Core applications on Windows, and a decimal number in C# rules that newer .NET versions write differently. A later Windows run of the installer check found a mistake that is older than 2.0.0: when the background runner looked at the
moment a delivery was started, the start could fail or a step could be added twice. It explains the open point of the 1.5.0 notes. The new test `test_pipeline_start.py` fails with the old program and passes now. All are corrected.

## Generated applications

Each one is generated, built, its own tests run, started with an empty database and checked from outside.

| | Laravel 13 | Spring Boot 4.2 | ASP.NET Core 10 |
|---|---|---|---|
| HRMS | 28 checks passed | 28 checks passed | 28 checks passed |
| Procurement | 22 checks passed | 22 checks passed | 22 checks passed |
| Visa CRM | 19 checks passed | 19 checks passed | 19 checks passed |

* On Linux with PostgreSQL 16 (all nine after the last change of a library) and SQLite. On Windows Server with SQLite: all nine passed, in GitHub's checks.
* The first Windows run found a real mistake: ASP.NET Core applications could not save records with a date rule, because time zones were unknown there. Corrected, and an unknown time zone now stops the start.
* Complete quality gate, visa CRM with Laravel: 27 passed, 1 not executed. It has the browser tests, secret scan, dependency check and JMeter (290 requests, 95 % within 16 ms, no error).
* Load, stress and spike plans: no failed request. **Endurance: 30 seconds instead of half an hour.**
* ASP.NET Core 8: **not executed** (only the SDK for 10 was here).

## A whole delivery

From the idea to the test server with a generated application, for real except the language model, whose answers were prepared: 8 tests passed. The production release waited for a person, as it must.
**With a real local model: not executed.**

## Offline

| Check | Result |
|---|---|
| Package for all three technologies | 416 packages, look-up passed, no known weakness, signed |
| Applications built and tested from the collected stores, network closed | Laravel, Spring Boot, ASP.NET Core passed |
| The same after installing the signed package in an empty folder | Passed for all three |
| Downloads of PHP for Windows, Composer and .NET from their publishers | **Not executed**: hosts not reachable from here. The program was tested with stand-ins |

## Installer

| Check | Linux | Windows Server |
|---|---|---|
| New installation, start, sign-in, stop | Passed | Passed |
| Backup and restore | Passed | Passed |
| Uninstall: program removed, data unchanged | There is no uninstaller for Linux | Passed |
| Upgrade from 1.2.0, 1.4.1 and 1.5.0, undo, upgrade again; projects, deliveries, users and settings kept | Passed | Passed, from 1.0.26, 1.1.0, 1.2.0, 1.3.0, 1.3.1 and 1.5.0 |
| Windows 10 and Windows 11 | | **Not executed** |

## Run it yourself

[QA_AND_AUTOMATION.md](QA_AND_AUTOMATION.md#aais-own-tests) has the commands. `ACCEPTANCE_TEST_AAI.cmd` checks your own computer.
