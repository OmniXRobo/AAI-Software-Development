# AAI Software Factory 2.0.0 (code patch-043)

AAI now writes complete business applications itself, from a blueprint that you see, change and approve. It contains everything of [1.5.0](RELEASE_NOTES_V1.5.0.md).

## What changes for you

* **Complete applications without depending on the model.** Laravel, Spring Boot or ASP.NET Core with React, PostgreSQL or SQLite. Sign-in, roles, workflows with approvals, delegation and reversal, rules, dependent lists,
  tables with filters and export, reports, dashboard, files, change record, English and Arabic, tests, load tests and documents. The model still writes the requirements and what is special.
* **Application Designer.** Tables, forms, menu, workflows, rules, roles, reports: drag and drop or keyboard, preview, comparison of versions, impact of a change, undo. Three examples: HRMS, procurement, visa CRM.
* **Your changes stay.** AAI writes only files that changed. A file you edited is never overwritten; the new version is put beside it.
* **You choose the technology.** AAI recommends with reasons, checks what is missing on this computer and never changes your choice silently.
* **Load tests with graphs**: load, stress, spike, endurance with JMeter, on the page Performance and the dashboard.
* **Repairs you can follow**: what failed, why, what was changed, what ran again. At most five.
* **Support that knows the code**: answers for engineers name file and line, from code, logs, defects and decisions.
* **A record of every action** of agents and connected programs: command, files, result, time, approval.
* **Other programs may use AAI's tools (MCP)**, restricted to one project, a level and an end date.
* **Offline packages** for generated applications: collected, looked up for known weaknesses, licences listed, signed, and proved by a build without the network.
* **Easier on a 16 GB computer**: with Ollama one model in memory at a time; commands of agents have memory and processor limits.
* **Corrected**: starting a delivery at the moment the background runner looks could fail or put a step in the wrong place.
* **Manuals** for users, administrators and developers, and guides for security, offline installation and recovery.

**A person still approves the production release.** Nothing connects to the internet by itself.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The installer works as before. The database gets two new tables; `ROLLBACK_PATCH.cmd` works. A command that needs more than three quarters of the memory now stops with a message: `command_memory_mb` in Settings changes this.

## What does not work yet

* Angular, Vue, pages made by the server, SQL Server and MySQL are **not** generated. AAI shows this at the choice.
* No real local model was used in our tests. No sandbox of the operating system. The whole list: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

What was tested, with figures: [TEST_EXECUTION_REPORT.md](TEST_EXECUTION_REPORT.md). Requirement by requirement: [IMPLEMENTATION_TRACEABILITY.md](IMPLEMENTATION_TRACEABILITY.md).
