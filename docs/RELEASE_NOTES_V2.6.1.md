# AAI Software Factory 2.6.1 (code patch-055)

Long details of a project can be read. It contains everything of [2.6.0](RELEASE_NOTES_V2.6.0.md).

## What was wrong

On the page Projects, the framework and the technologies of a project stood in one of six narrow columns. A long sentence there had two letters on each line and ran down the whole page.

## What is new

* The name of the technology stays in the row of short facts. The framework, the technologies used and its folder have lines of their own, as wide as the card.
* Records with names and values (tasks, approvals, dialogs) put the value below the name when the place is narrow, instead of squeezing it.
* The alignment check finds words that are broken because a place is too narrow. Its sample project now has such long details.

## What was tested

75 page views in six forms: English and Arabic, light and dark, from 390 to 1920 pixels wide, and the dialogs and opened sections.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
