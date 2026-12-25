# Enterprise gap analysis

Baseline: version 1.5.0, commit `b5049e5`, 25 December 2026, 816 tests passed before the work began. Compared with the 25 sections of the enterprise specification of the same day, by reading the program, its
database, its interfaces and its installer, and by running it. The last column says where the work ended in 2.0.0.

Status before: **Implemented** works and is enough · **Partial** incomplete · **Basic** too simple · **Missing** · **Broken** · **Duplicate** · **Blocked** by something outside.
Result: **Complete** · **Partly** (the text says what is missing) · **Not done**.

| § | Capability | Before | Required action | Result in 2.0.0 |
|---|---|---|---|---|
| 3 | Idea to requirements, stories, criteria, questions | Implemented | Keep, verify | Complete |
| 3 | Complete application without depending on a strong model | Missing | Generators from a blueprint | Complete for the standard technologies |
| 3 | Build, tests, repair, test server, manuals, package | Implemented | Keep; use the new quality gate | Complete |
| 4 | Local providers, discovery, routes, fallback, health | Implemented | Keep, verify | Complete |
| 4 | Loading and unloading of models | Missing | Unload before a change | Partly: Ollama only; LM Studio and llama.cpp manage memory themselves |
| 4 | Hardware limits documented | Partial | Add 16 GB and 32 GB | Complete |
| 5 | The twelve agents and the orchestrator | Implemented (53 agents) | Map, do not add doubles | Complete |
| 5 | Personas and journeys as separate results | Basic | Personas in the blueprint | Partly: personas are data; journeys are part of the stories and the design |
| 6 | Automatic lifecycle, approvals only where needed | Implemented | Keep | Complete |
| 6 | Repair record with ten facts, five repairs | Basic | Structured record | Complete |
| 6 | Five result states | Partial | One vocabulary | Complete |
| 7 | Blueprint with schema, versions, comparison, impact, rollback | Missing (parts in rules, data model, workflow) | Bring together | Complete |
| 8 | Technology selection with reasons and checks | Partial | Twelve fields, checks before generation, confirmation of a change | Complete |
| 8 | Laravel, Spring Boot, ASP.NET Core | Missing as generators | Three back ends, one contract | Complete |
| 8 | Angular, Vue, pages from the server | Missing | Generators | **Not done**: shown as not generated |
| 8 | SQL Server, MySQL for generated applications | Missing | Adapters with conformance | **Not done**: shown as not generated. SQL Server's licence needs your acceptance |
| 9A | Workflow engine | Partial (model, code for three languages) | Run it in every generated application | Complete |
| 9B | Authorization to field, record and unit | Partial | Run it in every generated application | Complete |
| 9C | Rules engine | Implemented | Add PHP and C# execution | Complete |
| 9D | Dependent lists | Basic | Several levels, clearing, cycles, server check | Complete |
| 9E | Data tables | Basic | Server side, saved views, export | Complete |
| 9F | Organization, notices, reports, dashboards, import and export, audit, languages | Partial | In every generated application | Complete |
| 9F | Document versions | Missing | Files with versions | Complete: the same name makes the next version, earlier ones stay |
| 9F | Multi-tenancy (optional) | Missing | Decide | **Not done**: companies are separated by organization level inside one database |
| 10 | Visual designer | Missing | Build it on the blueprint | Complete |
| 11 | Incremental generation, conflicts, checkpoints | Missing for whole applications | Checksums for every file | Complete |
| 12 | Browser tests for generated applications | Basic | Real Playwright tests with accessibility | Complete; no video |
| 12 | JMeter | Basic (plans had to be brought) | Four plans, graphs, history | Complete; half-hour endurance not run to its end |
| 12 | Code coverage | Partial | Where the tools give it | Partly: coverage of requirements; no line coverage of generated code |
| 13 | Restricted execution | Partial | Memory and processor limits | Partly: no sandbox of the operating system |
| 13 | MCP gateway | Missing | Restricted, behind the policy | Complete |
| 13 | Complete record of actions | Partial (events in several places) | One table | Complete |
| 14 | Offline packages | Partial (tools only) | Packages, look-up, licences, signature, proof | Complete; PostgreSQL, browsers and models are carried by hand |
| 15 | Support with code, logs and line numbers | Basic (documents only) | Engineering mode | Complete |
| 16 | Dashboard and workspaces | Implemented in 1.5.0 | Add missing facts, keep the menu | Complete |
| 17 | HRMS, procurement, visa CRM in three technologies | Missing | Nine combinations | Complete |
| 18 | Installer | Implemented | Keep | Kept; two help lines and one command added to `RUNTIME_MANAGER.cmd` |
| 21 | Backup, recovery, versions | Implemented | Keep, verify | Complete |
| 23 | 25 documents | Partial | Write, compare with the program | Complete |

## Broken

| Found | Corrected |
|---|---|
| 40 known serious weaknesses in the libraries of Spring Boot 3.5.16, without free corrections | Generated applications use Spring Boot 4.2.1; 0 known weaknesses |

## Duplicates

| Found | Decision |
|---|---|
| Rules in Python, JavaScript and Java code beside generated applications | One definition; for generated applications there is no second copy of the code |
| Two traceability documents from 1.0 | Kept as history. The present one is [IMPLEMENTATION_TRACEABILITY.md](IMPLEMENTATION_TRACEABILITY.md) |
| Two Java starting points (agents: 3.5.16, generator: 4.2.1) | Kept on purpose: your offline Maven store holds 3.5.16 and deliveries may be running with it |

## Conflicts in the specification, and how they were solved

* "No approval after every ordinary phase" and the existing approvals by role: Full Auto Mode goes on by itself, semi-automatic mode asks where the administrator wants it.
* The suggested folder structure and "do not reorganize": the structure stayed.
* A large agent team and 16 GB of memory: agents work one after another; the standard technologies do not need a model for code.

## Effect on database, dependencies, installer

One migration (24) with two new tables. No new Python package. The installer kept its technology, steps, options and paths; its source before the change is commit `b5049e5` and is delivered as a separate ZIP.
