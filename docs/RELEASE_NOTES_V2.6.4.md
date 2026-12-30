# AAI Software Factory 2.6.4 (code patch-058)

Applications with the menu across the top pass their browser checks. It contains everything of [2.6.3](RELEASE_NOTES_V2.6.3.md).

## What was wrong

* A design can put the menu across the top. Its pages are then behind the name of their group. The browser checks that AAI writes looked for the page "People and units" without opening the group. The first check failed, and three others with it, because they need the person that the first one creates. The application itself was right.
* AAI gave these findings to the development agent, although the files with the mistake came from AAI.

## What is new

* **The browser checks open the group first.** They fit the menu at the side and the menu across the top.
* **A delivery that waits with findings about an application of an earlier version repairs itself.** This version writes the application again. Tasks of this delivery that still run or wait, also earlier ones that a person retried, are cancelled first. What agents changed since the findings goes to the folder `.aai\earlier_application` of the project, with a checkpoint before it. Files of people stay. A delivery with change requests is left as it is.

## What was tested

* The four failures were repeated with a blueprint of 176 tables and the menu across the top, and with this version the build, the own tests, the checks from outside and all browser checks of that application passed.
* The browser checks of a generated ASP.NET Core application now run in the tests of AAI, on Windows and Linux, with both places of the menu.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards. Step 7 can take a few minutes.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
