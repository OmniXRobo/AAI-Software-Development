# AAI Software Factory 2.9.0 (code patch-069)

Pages for daily work in generated ASP.NET Core applications, tried out with a complete trip management system. It contains everything of [2.8.0](RELEASE_NOTES_V2.8.0.md).

## What is new in applications that AAI generates (ASP.NET Core and React)

* **One page for a whole record.** `compose`: sections, lines under lines, facts of what was chosen, checks while people type, and a review that names every problem before anything is sent.
* **Work lists.** `desks`: each role sees what waits for it, with the values it needs and the buttons it may use. Lines can be recorded there, such as a departure at a tower.
* **Map and comparison.** `map`: stations, stops and legs, with or without a map service. `compare`: plan, tower and recording side by side, never mixed.
* **A falcon that plans.** The assistant creates records with several lines in English and Arabic, by voice or typing, asks for what is missing, names the reason when something is not possible and offers what is free. It never approves.
* **F1 and F2.** `library`: PDF manual and videos at the page where the person is, with chapters, subtitles and a second video format.
* **Entity Framework Core.** Typed classes, configuration and migrations for SQL Server beside the application (`orm: efcore`).
* **Security.** A limit for the number of requests of a session and of refused sign-ins of an address; the kind of browser and system of a sign-in.
* **Look.** A premium theme, menus that fold, columns for days and months, a review panel whose buttons stay in view, and corrections for right-to-left pages.

## What is new in AAI

* **Requirements package.** AAI writes 19 documents from the blueprint, the stories and the tests: requirements, roles, rules, workflow, data dictionary, dependencies, validation, API, screens, test cases and traceability.
* **Answered criteria.** An acceptance criterion with an approved `answer` in the blueprint is no open point. Maps and videos that the blueprint holds are known. Before, AAI asked an agent to build them again.
* **Check of every record.** AAI's own check knows values that another table moves into a record. Before, it called a correct application faulty.

The full list of blueprint parts: [APPLICATION_BLUEPRINT.md](APPLICATION_BLUEPRINT.md). Limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## Compatibility

Blueprints of earlier versions work without a change; all new parts are optional. Applications change only when AAI generates them again. The database of AAI stays at version 26.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. No patch in between is needed. `ROLLBACK_PATCH.cmd` brings the earlier program back, and your data stays. Press Ctrl+F5 once afterwards.
