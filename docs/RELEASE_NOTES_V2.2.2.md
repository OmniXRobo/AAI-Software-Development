# AAI Software Factory 2.2.2 (code patch-047)

A redesign keeps the languages apart: the English menu and pages are English, the Arabic menu and pages are Arabic. It contains everything of [2.2.1](RELEASE_NOTES_V2.2.1.md).

## What was wrong

Screens that AAI designed for a delivery have an English page and an Arabic page. The redesign treated the two as different screens and put a second menu with both languages around each of them. So every draft page had two menus, English and Arabic words were mixed, the selected item could not be read, 33 screens were listed as 66, and the local model was asked for every one of them. A wish to separate the languages was listed under "Not changed", and the draft went on for hours.

## What changes for you

* **One menu in one language.** The English menu leads to English pages, the Arabic menu to Arabic pages. The selected item can be read.
* **Missing words are translated:** titles, labels, messages, choices, states and sample names. A word that the local model does not translate is named under "Not changed".
* **Minutes instead of hours.** AAI draws the pages from its own descriptions of the screens. The model is asked only for your wishes and for missing words.
* **"English pages in English, Arabic pages in Arabic" is understood** as a wish and listed under "Changed".
* **The studio shows each screen once,** with a switch English / العربية for the preview and the small pictures.
* **No hours for nothing:** when the model understands none of your wishes, the draft stops at once and says so.

Drafts made earlier stay as they are. Create a new draft to get the corrected pages; your earlier wishes are filled in.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
