# AAI Software Factory 2.3.1 (code patch-049)

You approve one screen, and AAI makes all the others like it. A design can be approved where you look at it. It contains everything of [2.3.0](RELEASE_NOTES_V2.3.0.md).

## What was wrong

* The step "Design the screens" stopped with "Duplicate data-testid: create-file-language", because a screen had a field named Language and every page has a link with that name. Retry failed again.
* A redesign draft could be looked at, but there was no way to approve it.
* Some English pages had a French or an Arabic title, because the local model had put them there.
* The design agent worked for hours on 33 screens before anybody could see one. Each screen was a long answer with every label in two languages, and one missing Arabic word meant the whole answer again.

## What changes for you

* **One screen first.** A new design and a redesign make one screen, in English and Arabic, and wait. The delivery shows the button **Look at the first screen**. On the page UI/UX Design choose **Approve and make all screens**, or write what should change and look at it again. This is also so in the mode "Fully automated".
* **All others in bulk.** The approved screen is the master: its colours, layout and words are used for all. The local model describes up to four screens in one short answer, and AAI translates each word once for all screens. What does not come this way is made one at a time, as before.
* **Approve this design.** A finished redesign draft has this button. Its screens become the design of the project and the delivery goes on with them. If stories have no screen in the draft, AAI makes only those. The design from before stays in the history.
* **Download all screens as PDF**, for the approved design or the chosen draft: one page for each screen, English and then Arabic.
* **Retry finishes a design that stopped on the field Language**, with the screens that are described already.
* English pages are English: titles, hints and purposes in another language are translated.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
