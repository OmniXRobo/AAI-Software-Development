# AAI Software Factory 2.2.1 (code patch-046)

"Create a redesign draft" now asks what you want to change. It contains everything of [2.2.0](RELEASE_NOTES_V2.2.0.md).

## What was wrong

The page **UI/UX Design** asked only "Create a separate redesign draft?". Every draft got the same fixed instruction, so a second draft looked like the first one.

## What changes for you

* **AAI asks first.** Write or dictate the changes, in English or Arabic, and choose all screens or only the one that you are looking at.
* **The draft has the changes:** colours, light or dark, position of the menu, spacing, corners, text size, titles, labels, new fields and buttons, the order of fields, another kind of screen.
* **AAI says what it did.** Above the draft: what you asked, "Changed" and "Not changed" with the reason. The same is in the design document.
* **The next draft remembers.** Your earlier wishes are filled in, so you add to them.
* When the local model cannot read the request, the draft fails with that reason, and the page shows it.
* **Redesign without changes** works as before.

The approved files stay as they are. New fields and buttons are only in the draft; raise a change request to build them.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
