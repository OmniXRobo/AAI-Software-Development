# Data model and workflows

Since 1.4.0 the tables and the workflows of an application are models that a person approves, not sentences in a document. Both
have versions like the business rules: draft, approved, superseded, retired, rejected. Pages: Data Model and Workflows, in the
group "Analysis & design". "Let an agent propose it" writes a first draft from the requirements; nothing counts before a person
approves it.

| | Data model | Workflow |
|---|---|---|
| Approved by | Technical lead or database engineer | Business analyst or product owner |
| Not by | Whoever wrote this version | Whoever wrote this version |
| One project has | One model | One for each record that has states |
| Program | `aai/engineering/datamodel.py` | `aai/engineering/workflow.py`, `workflow_runtime.py`, `workflow_code.py` |

## Data model: what AAI makes from it

- Drawing, data dictionary, validation matrix, matrix of who may create, read, change and delete, and advice (for example an index that is missing).
- The script for a new database and for the change from the approved version, with checks before the change, what would be lost,
  and the way back. A field that was renamed on the page keeps its data.
- Before AAI shows a script, it runs the SQLite form of it in memory.

| Database | Scripts written | Run by AAI's tests on a real server |
|---|---|---|
| SQLite | Yes | Yes |
| PostgreSQL | Yes | Yes, versions 16 and 18 |
| MySQL | Yes | Yes, version 8.0 |
| SQL Server | Yes | New databases: yes, version 2022. Changes of an existing one: **no** |
| Oracle | Yes | **No** |
| Db2 | Yes | **No** |

The scripts for the last three say so in their first lines. Try them on a copy first. For SQL Server the scripts of three new databases ran on a real server through
the generated applications, by hand and not in the automatic tests; Oracle and Db2 were left out because no server was available.

AAI does not run a script on your database. It is a file that a person or the delivery pipeline uses.

## Workflow: what AAI makes from it

- Drawing, table of transitions, and which states cannot be reached.
- Who may do what, conditions, approvals one after another, side by side or only under a condition, several approvers for one
  step, rejection, cancelling, opening again, delegation, escalation after a time, and a history of every step.
- A trial on the page: play a record through the workflow with different people, and let days pass. Nothing is saved.
- Test cases for each transition, and program code with these tests in Python, JavaScript and Java. The code decides; the
  application has to save the state in the same transaction as the record.

The records of a workflow live in the application that is delivered, not in AAI.

## In the delivery pipeline

The stage "Use the approved business rules, data model and workflows" comes after the technology choice and before the development.

- Unapproved drafts (rules only if they have logic): the pipeline waits and names them. In the "Fully automated" mode it does not wait; it uses what is
  approved and says how many drafts it left out.
- Approved models: AAI writes the documents, the scripts and the code to `docs/aai/model/` and tells the development to build from them.
- A change that is approved before the development starts is taken over.
- Nothing there: the development works from the requirements, stories and design as before.
- The generated code comes for Java, Python and Node.js. For .NET and PHP the development gets the documents and scripts only.

## In generated applications (2.0.0)

Laravel, Spring Boot and ASP.NET Core applications contain the whole model and run it on the server ([CODE_GENERATORS.md](CODE_GENERATORS.md)). For them AAI checks from outside that the finished application follows the model.
For applications that an agent writes, AAI runs their tests but does not compare them with every transition.

These words mean different things, and the applications keep them apart:

| Word | What happens |
|---|---|
| Return for correction | The record goes back to an earlier state and can be submitted again |
| Reject | An approver refuses; the record goes to the state that `reject_to` names |
| Cancel | Somebody who may do it ends the process with a reason. The record stays |
| Reverse | A posted record is never changed or deleted. A second record with opposite amounts is made and linked |
| Rollback | A database step failed: nothing of this one request is saved |

Every action names the version of the record it saw; an older one is refused (409). The same request sent twice acts once. Reminders and time limits run in the regular job of the application.
