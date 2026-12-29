# AAI Software Factory 2.5.1 (code patch-053)

Very large projects can be built. It contains everything of [2.5.0](RELEASE_NOTES_V2.5.0.md).

## What was wrong

A project with more than 5,000 acceptance criteria reached a fixed limit. AAI could not make its application and gave the whole work to one agent, which could not finish it. Agents also could not read a file of stories that was larger than 2 MB.

## What is new

* **No limit at 5,000.** Projects with up to 50,000 acceptance criteria are generated.
* **The design comes from your documents.** When the requirements describe the tables, the changes of status, the roles and the permissions, AAI reads them with fixed rules, in seconds and without the local model. What it leaves out or has to assume is listed on the Blueprint page.
* **Resources of a planned record are checked.** A person or vehicle of a record with a planned time is not used twice at one time, must be active, needs valid papers and may not be absent.
* **A stopped delivery goes on.** After the upgrade a delivery that met the old limit goes back to the design by itself. Requirements, stories, tests and screens stay. The agent's unfinished files are moved to `.aai/earlier_application`; nothing is deleted.
* **Many open stories do not hold up the application.** When more than 40 stories need more than the generator makes, the application is finished first. The plan lists these stories as "left for a person".
* The empty example of the Blueprint page (one table "Item") is no longer taken for a design.
* **Share with Claude** also sends documents up to 8 MB, and it hides the folder name of a person in the output of tools.

## What was tested

A project with 641 stories and 5,011 acceptance criteria: design in 18 seconds, application generated, built with .NET 8, started, and checked with AAI's own verification, including the browser checks in English and Arabic. This ran on Linux with SQLite. **Not tested yet: this project on a Windows PC with Microsoft SQL Server or PostgreSQL.**

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
