# AAI Software Factory 1.4.1 (code patch-041)

"Design the screens" now works with a small local model and many stories. It contains everything of [1.4.0](RELEASE_NOTES_V1.4.0.md).

## What was wrong

Task #104 on the intranet PC: all 33 stories of Driver Management went to the model as one task. It saved pages without content again
and again, replaced the design document with each screen, invented stories and a sign-in with a password, and was stopped.

## What changes for you

* **One screen at a time.** AAI takes the screens from the stories (their `screen` field) or lets the model group a few stories at a
  time. The model then describes one screen: fields, table, buttons, messages. AAI checks each answer and asks again when something
  is missing. It gives the model the story numbers, so the model cannot invent stories.
* **AAI writes the pages**, in your organisation's colours, each in English and in Arabic from right to left, with the same controls.
  The links between the mock-ups work in the preview.
* **The design document** lists every screen with its stories, and every story with its screen. Points to check stand at the top: labels
  without Arabic, data that the stories name but the screen does not show, fields that no story names, and incomplete answers.
* **Pause, Retry and a restart** continue with the screens that are missing. If a screen cannot be described, the others are kept and
  the message names it.
* **A change request** touches only the screens it concerns, can add a screen, and can set colours, font, button size and place,
  density and the place of the navigation. What AAI's pages cannot show is named in the document instead of being dropped.
* Mock-ups left over from an unfinished attempt move to `docs/aai/design_history`. Nothing is deleted.

**A delivery that stopped at this stage continues with Retry.** This holds for a small number of stories too: every delivery is
designed this way now. The design studio's own redesign works as before.

Also: a cancelled delivery continues when its task is retried in the same millisecond.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later, also directly without 1.4.0. The database does not change.

## What was tested (24 December 2026, Linux)

| Check | Result |
|---|---|
| All tests on SQLite | 795 passed, 0 failed, 15 not executed (they need servers or tools that were not running) |
| The 33 driver stories, scripted answers | 20 screens in 24 questions; the longest is about 10,000 characters, which fits a window of 8192 tokens |

Not tested: a real local model, so the quality of the descriptions and the time they take are unknown.
