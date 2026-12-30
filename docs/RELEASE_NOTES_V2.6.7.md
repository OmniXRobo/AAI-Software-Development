# AAI Software Factory 2.6.7 (code patch-061)

A new application shows its pages at once. It contains everything of [2.6.6](RELEASE_NOTES_V2.6.6.md).

## What was wrong

After the test deployment, a person signs in as `admin`. This account manages people and settings, and in many applications it has no business page. So the first look at an application with a hundred pages showed one empty page, and nothing said why. With many modules, the menu across the top also took five lines.

## What is new

* **A trial person with every role.** After "Use this PC as the test server", AAI adds the person `tester` to an application that it made. The message of the step says how to sign in. The person exists only on this test server, which only this PC can reach. A person of that name who is there already stays as they are.
* **A hint for the administrator.** An administrator without a role reads on the first page how other people get their pages, with a button to People and units.
* **One line for a long menu.** With many modules, the menu across the top shows the first ones, and **All pages** opens the others in columns. A long list in the menu scrolls, and the menu closes after a choice.
* **The browser checks open every page.** They did this only for the administrator. Now a person with every role opens each page of the menu too.

## Limits

* The trial person comes with the next test deployment. The hint and the menu come when AAI writes the application again: press **Retry** at the step "Build the application". An application that is finished is not changed by itself.
* An application in which people are limited to certain records, such as certain cities, gets no trial person, because no record exists yet to choose. The report of the deployment says so.
* The verification of an application with a hundred pages takes a few minutes longer.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards. Step 7 can take a few minutes.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
