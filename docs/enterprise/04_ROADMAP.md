# Implementation roadmap

Each phase ends with: the whole test suite, a list of changed files and open defects, updated documents and one pull request as a
stable checkpoint. A phase does not end with an open critical defect. One version number for each release, no loose patches.

| Phase | Content | Done when |
|---|---|---|
| 1 Audit | Audit report, baseline | Delivered with this document |
| 2 Architecture | Architecture, agent plan, roadmap, risks, acceptance criteria | Delivered with this document |
| 3 Core and agents | Segregation of duties, protected approvals and rules, atomic task start, contracts, delegation limits, hand-overs, layer test | D-01 to D-07 and D-09 to D-11 closed, each with a test that failed before |
| 4 Business engineering | Engineering model: requirements, rules, data model, workflow, access; new pipeline stages; own roles, second factor, delegation and escalation of approvals; screens to edit all of it | A rule, a data model and a workflow go from draft to approval to generated tests; the schema is created on real SQLite and PostgreSQL |
| Early pilot run | The pilot on the owner's PC up to approved design | Shows early whether the model is strong enough |
| 5 Development engine | Development works from the engineering model; relationships in the Java foundation; import circle removed; agent loop split by strategy | The verification gate checks code against the model |
| 6 Testing | Tests from rules, workflow and access; six result states; repair records; accessibility and more browsers for delivered applications | No test is reported as passed without evidence |
| 7 Interface | Project command centre, editors, design system | Every page passes accessibility rules in both languages |
| 8 Speed and operations | P-01, model calls, release approval, low-privilege account | Figures before and after with the same tool |
| 9 Documents | Manuals for each role, API and database documents | Written from the program as it is |
| 10 Pilot and acceptance | Complete pilot on the target PC | See the acceptance criteria |

## Risks

| Risk | Probability | Effect | Answer |
|---|---|---|---|
| The local model is too weak for a complete application | High | The pilot fails | Generate from the engineering model; early pilot run; state the minimum model honestly |
| Changes disturb deliveries that are running on the PC | Medium | Loss of work | Running pipelines keep their stages; additive database changes; automatic copy before an upgrade; tested undo |
| Segregation of duties blocks a person who works alone | High | Production release waits | Clear message; a second release manager account, or an administrator changes the setting. The change is in the audit log |
| Two threads change the same program | Medium | Conflicts | 1.2.0 corrections stay in their own thread; this work starts from `main` |
| Too much at once | Medium | No usable version | One pull request for each phase, each one usable |
| Windows behaves differently | Medium | Installation fails | Automatic tests and installers on Windows with each pull request |

## Migration

* Database: only new tables and columns. An older AAI still works on the data after an undo.
* Rules and matrix rows: read as they are; converted into the new format as drafts, and the original stays.
* Agents: names, model routes and administrators' settings stay valid.
* Pipelines: existing ones keep the stages they were created with. New ones get the new stages.
* Undo: `ROLLBACK_PATCH.cmd` as today, and the backup of the upgrade.

## State

| Phase | State | Version |
|---|---|---|
| 1 and 2 | Done, 24 December 2026 | |
| 3 | Done, 24 December 2026. D-01 to D-07, D-09 to D-11 and S-05 are closed, each with a test in `tests/test_enterprise_core.py` or `tests/test_autopilot.py`. Open: A-03 (the circle of imports) is frozen by `tests/test_architecture.py` and removed in Phase 5 | 1.3.0 |
| 4 | Done, 24 December 2026. A rule, a data model and a workflow go from draft to approval to generated tests; the schema and its changes run on real SQLite, PostgreSQL and MySQL. Left for later: approval with conditions | 1.4.0 |
| 5, first part | Done early, 24 December 2026: the design stage works screen by screen, because one task for 33 stories did not finish | 1.4.1 |
| Mandatory improvements | Done, 24 December 2026: lasting sign-in, Full Auto Mode, completion report, command centre, workspace, one design. See [06](06_AUTONOMY_SESSIONS_AND_SCREENS.md). Covers most of phase 7 | 1.5.0 |
| Early pilot run | Next. Needs the owner's PC with its model | |
| 5 | After the pilot run. Also: move the .NET starting point from .NET 8, which is out of support since November 2026 | |
