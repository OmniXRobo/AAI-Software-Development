# AAI Software Factory 2.10.0 (code patch-070)

From one prompt to a tested application with a local model, offline. It contains everything of [2.9.0](RELEASE_NOTES_V2.9.0.md).

It was tried with one prompt (leave requests of drivers) and Qwen3.6-35B-A3B on a computer without a graphics card. AAI went from the prompt to the installed application with its manual, and stopped before production. Where an agent could not do its work, the agent was corrected.

## What is new in AAI

* **Agents finish with a small model.** Requirements, stories, test cases and the design are asked for in shorter parts. Only what is missing is asked again, answers of a llama.cpp server come without indentation, and an agent that writes its finished document a second time is done.
* **Nothing is lost between the agents.** The design gets the rules and tables that the requirements hold in one chapter. Modules become epics.
* **The right technology.** A request with limits, balances or overlaps gets the back end whose generator can check other records.
* **A step that starts again** stops the earlier agents of that step. When AAI itself is newer than the application, the application is written again; what a person changed stays.
* **The design follows the prompt.** It adds no limits that nobody asked for, and supervisors see their own department.

## What is new in applications that AAI generates (ASP.NET Core and React)

* **Days of people.** `person_days`: no day twice, a limit of days in a year for each kind, days that come back after a refusal, and a report with used, allowed and left days. The first page shows each person the own days.
* **Manual.** It explains these limits, and which steps the person who made a record may not take, in English and Arabic.
* **Delivered tests.** They prove the limits of days. The browser test works for records without a typed title and for roles that see only their department.

The blueprint part: [APPLICATION_BLUEPRINT.md](APPLICATION_BLUEPRINT.md). Limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## Compatibility

Blueprints of earlier versions work without a change. Applications change only when AAI generates them again. The database of AAI stays at version 26.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. No patch in between is needed. `ROLLBACK_PATCH.cmd` brings the earlier program back, and your data stays. Press Ctrl+F5 once afterwards.
