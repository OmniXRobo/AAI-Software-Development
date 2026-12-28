# AAI Software Factory 2.3.0 (code patch-048)

AAI designs a large application itself, with the local model and without the internet. It contains everything of [2.2.2](RELEASE_NOTES_V2.2.2.md).

## What was wrong

For a large request AAI wrote the requirements and stories, but its detailed design stopped there. It asked the local model for the whole data model in one answer, which no small model can write. Nothing wrote the
other parts of the blueprint that its ASP.NET Core generator can use: no double bookings, valid papers, data limits, alerts, dashboards, reports, assistant, manual. A person or a cloud model had to write them by hand.

## What changes for you

* **The detailed design is written in pieces.** For a request with four or more epics, AAI asks the local model for the tables of one epic, the fields of one table, the steps of one workflow. Each answer is checked and saved.
  A stopped task goes on where it was.
* **Expert rules complete the design.** What follows from the tables and the request is added by fixed rules, without a model, and each addition is checked. See [APPLICATION_BLUEPRINT.md](APPLICATION_BLUEPRINT.md).
* **Nothing is assumed silently.** Every addition, and every table that the model could not design, stands on the Blueprint page as an assumption that you can approve or reject.
* **Requirements keep every operation of your request.** What the model leaves out three times is taken over in your words. A list of values, such as roles, no longer becomes one function for each value.
* **"C# with React and TypeScript" means ASP.NET Core.** In the Fully automated mode AAI took PHP for such a request. A request that names SQL Server also gets SQL Server.
* **PDF, Excel, charts, calendars and an assistant are no open points any more** when the blueprint has them, so no agent writes them a second time.
* **A long task waits for the model.** When the local model stops or starts again during requirements, stories, tests, screens or the design, the task pauses and goes on by itself. Before, the delivery failed.
* **Retry brings the delivery back.** After Retry of half-written requirements the delivery could stay on "needs attention" although the work was done.
* **An application on SQLite follows a change of its tables.** Generated .NET and Java applications did not start after such a change on SQLite, which AAI also uses for its own checks. PostgreSQL and SQL Server were not affected.
* **The upgrade package is built only with types of changes that AAI accepts.**

## Tested

With gpt-oss-20b in llama.cpp on four processor cores, without a graphics card and without the internet: a request with 24 areas became requirements (65 minutes) and a design of 37 tables with one main workflow of 11 states.
The generated ASP.NET Core application was built, passed its 21 tests, and 46 steps of real work were right: one record from its first to its last state, and every refusal that the request asks for, such as a double
booking, an expired paper, a missing qualification, an approval by the maker and a wrong code. The design was then repeated from the same requirements: 38 tables. It showed three more weak places, which fixed rules now correct
(a licence that must fit to the kind of the work, statistics as fields, and a planner who keeps the papers against which the plan is checked); after that its application also passed all 46 steps. Compared with a design that a large cloud model wrote for the same request, it has the same roles and the same main workflow, but
fewer small workflows, alerts and checks.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards. A delivery that already has a data model or a blueprint keeps it.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
