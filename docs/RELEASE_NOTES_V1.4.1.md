# AAI Software Factory 1.4.1 (code patch-041)

"Design the screens" now works for a delivery with many stories. It contains everything of [1.4.0](RELEASE_NOTES_V1.4.0.md).

## What was wrong

The stage gave all stories to the local model as one task and expected every page as HTML and every story in the design document.
With the 33 stories of Driver Management this did not finish in a test.

## What changes for you

* **One screen at a time.** With more than 8 stories AAI takes the screens from the stories (their `screen` field) or lets the model
  group a few stories at a time. The model then describes one screen: fields, table, buttons, messages. AAI checks each answer and
  asks again when something is missing.
* **AAI writes the pages**, in your organisation's colours, each in English and in Arabic from right to left, with the same controls.
  The links between the mock-ups work in the preview.
* **The design document** lists every screen with its stories, and every story with its screen. Points to check stand at the top: labels
  without Arabic, and data that the stories name but the screen does not show.
* **Pause, Retry and a restart** continue with the screens that are missing. If a screen cannot be described, the others are kept and
  the message names it.
* **A change request** touches only the screens it concerns, and can add a screen.
* Mock-ups left over from an unfinished attempt move to `docs/aai/design_history`. Nothing is deleted.

A delivery that stopped at this stage continues with Retry. Up to 8 stories are designed as before.

Also: a cancelled delivery continues when its task is retried in the same millisecond.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later, also directly without 1.4.0. The database does not change.

## What was tested (24 December 2026, Linux)

| Check | Result |
|---|---|
| All tests on SQLite | 794 passed, 0 failed, 15 not executed (they need servers or tools that were not running) |
| The 33 driver stories, scripted answers | 20 screens in 24 questions; the longest is about 10,000 characters, which fits a window of 8192 tokens |

Not tested: a real local model, so the quality of the descriptions and the time they take are unknown.
