# AAI Software Factory 2.4.1 (code patch-051)

Every page is aligned, and pasted prompts can be read. It contains everything of [2.4.0](RELEASE_NOTES_V2.4.0.md).

## Pasted prompts

* A prompt with headings, lists, tables and code is shown that way, not as one block. This is used for the description of a project, the instructions and result of a task, the request of a delivery, approvals and documents.
* A long description starts folded. **Show all** opens it and **Copy text** copies it exactly as it was pasted.
* HTML inside a prompt is never run. It is shown as text.

## All pages

* Fields, buttons and labels beside each other stand on one line, and parts below each other have the same distance.
* Numbers in tables stand under their headings.
* The list of agents has six columns instead of all details in one row. A click on a row opens the details.
* Fields that had no label have one: sprints, support channels and voice settings.
* On a telephone the top bar fits, and "Working now" is no longer squeezed.

## Errors that were found on the way

* The Reports page showed the introduction and one title of another page.
* The Application Designer showed the word "null" on one tab.
* The Knowledge Graph used colours that did not follow light and dark.

## What was tested

67 page views in six forms: English and Arabic, light and dark, from 390 to 1920 pixels wide. A new check in `tools/ui_check.py` measures the alignment and fails the tests when a page gets out of line. Dialogs were checked too.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
