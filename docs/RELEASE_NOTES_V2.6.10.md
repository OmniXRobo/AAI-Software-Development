# AAI Software Factory 2.6.10 (code patch-064)

AAI writes the user manual of an application that it made itself. It contains everything of [2.6.9](RELEASE_NOTES_V2.6.9.md).

## What was wrong

For an application made from a blueprint, the local model had to write the user manual in English and Arabic. The manual of an application with many pages does not fit in the answer of a small model. Each attempt took a quarter of an hour and ended with nothing, and because one task runs at a time, the system test waited behind it.

## What is new

* **AAI writes both manuals.** The manual has one part for each group of the menu. It names the pages, the fields that are needed, who may add and read records, the steps with their roles, the reports, what each role does, and the common questions. No model is used, so it describes only what the application has.
* **A manual that is stuck is taken over.** When an agent is still writing such a manual, its task ends and AAI writes the manual. A project on autopilot also tries a manual once more that failed under an earlier version. In other projects press **Retry** at the step.
* **The support runbook** after the release is written the same way: monitoring, common incidents, installation, settings, backup and return.

## Limits

* The names are the ones on the screens. A page or field without an Arabic name in the blueprint has its English name in the Arabic manual too.
* The manual has no pictures of the pages.
* The narrated video of a large manual takes a while to make.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards. Step 7 can take a few minutes.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
