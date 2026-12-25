# AAI Software Factory 1.5.0 (code patch-042)

A new interface, a sign-in that lasts, and a Full Auto Mode that works around problems and proves what is finished. It contains
everything of [1.4.1](RELEASE_NOTES_V1.4.1.md). Audit, plan and changed modules: [enterprise/06](enterprise/06_AUTONOMY_SESSIONS_AND_SCREENS.md).

## What changes for you

* **You stay signed in.** AAI no longer signs you out while you work or because you were away for a while. With "Stay signed in on this
  device" the sign-in lasts 30 days from the last use, at most 90. When it does end, AAI asks for the password on top of the page and
  your text stays. "My account" lists your devices and ends their sessions. An administrator can set other times.
* **Full Auto Mode finds other ways.** A failed step is tried again, then started anew with the reason of the failure, then with another
  model if one is installed. If it still fails, AAI sets it aside, goes on with everything that does not depend on it, and looks again
  later. Agents also write the data model, workflows and rules. Without a test server, this PC becomes the test server.
* **Pause, Resume and Cancel** on the delivery page, with progress, retries, an estimate and what AAI tried by itself.
* **A completion report** with twelve checks and their evidence. It says completed, completed with gaps, ready for the production
  release, partly completed or cancelled. You can download it, and the installation package of the application.
* **The dashboard is a command centre**: all deliveries, what waits for you, agents at work, quality, system health and the last 14 days.
* **The workspace works like a development tool**: folders, several open files, assistant and agents beside the code, and below it run and
  tests, problems, terminal, changes, Git, tasks and traceability. Text that is not saved survives a visit to another page.
* **Two people can save settings at the same moment.** One of them could get "Permission denied" on Windows, or one change was lost. Now
  both are kept. AAI also tries again for about three seconds when another program, such as a virus scanner, holds the file.
* **One design on every screen**, in English and Arabic, light and dark.

**A person still approves the production release**, also in Full Auto Mode. Failed tests and security checks are never overridden.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later.. The database gets new columns; an undo works. A delivery that
stopped in Full Auto Mode goes on by itself after the upgrade.

If you do not want AAI to use this PC as a test server: Settings, Delivery Pipeline, "Local test server".

## What was tested (24 December 2026, Linux)

| Check | Result |
|---|---|
| All tests on SQLite, with the browser tests in Chromium | 816 passed, 0 failed, 15 not executed (they need servers or tools that were not running) |
| Tests on PostgreSQL 16, without browser and voice tests | 754 passed, 0 failed |
| Database scripts on a real MySQL server | 4 passed |
| Installer on Linux: new installation, upgrade from 1.4.1, undo and upgrade again, with sign-in and data kept | All checks passed |
| Every page in 2 languages, 2 themes and 2 widths, with accessibility rules (WCAG 2 A and AA) | 424 page views, no problem found |

One open point: in the first automatic Windows run, the paused test delivery got the step of version 1.4.0 ("engineering model") directly after
the upgrade from 1.2.0 instead of at Resume. Nothing was lost. Four repeats on Linux and a second Windows run did not show it; the check now
records what AAI did.

Not tested: a real local model. How many deliveries reach their end by themselves on your PC is unknown until the pilot.
