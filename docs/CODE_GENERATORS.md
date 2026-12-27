# Code generators

`aai/generators` writes a complete application from an approved blueprint, without a language model. The same blueprint always gives the same files.

## Parts

| File | Task |
|---|---|
| `definition.py` | What the application needs to know, worked out from the blueprint; the same for every language |
| `laravel.py`, `spring.py`, `aspnet.py` + folders | Server part. Same addresses, data and answers in all three |
| `react/` | The one user interface: English and Arabic (right to left), forms, tables, saved views, dashboard, workflow actions, attachments |
| `aai/ui_kit` | The look of the user interface, see [UI_UX_ENGINE.md](UI_UX_ENGINE.md) |
| `extras.py` | OpenAPI description, documents, JMeter plans, backup scripts |
| `output.py` | Writes into the project and protects changes of people |
| `conformance.py` | Black-box checks of a running application |
| `serve.py` | Starts an application for the checks |
| `references.py` | HRMS, procurement, visa CRM |

An application has about 80 to 105 files: server, front end, migrations, rules and workflows with their tests, `docs/`, `docs/openapi.json`,
`scripts/backup.*`, `tests/load/*.jmx`.

## Generating again

`.aai/generator.json` holds the checksum of every generated file.

* As AAI wrote it: replaced, and only when its content is different.
* Changed by a person: stays. The new version is written beside it as `<name>.aai-new` and listed as a conflict.
* Own files, and the places made for own code (`Hooks`): never touched.
* Generation starts with a checkpoint, so it can be undone on the Workspace page. Changes are visible as a Git diff.

## When a back end counts as supported

`BACKENDS` lists only what has passed. For each of the three reference applications: build, unit tests of every rule limit and every role in every workflow
state, start with an empty database, and the black-box checks. They cover sign-in and lock-out, headers, refused access by role, field and organization level, record locks
and stale versions, dependent lists, approvals in sequence and in parallel, delegation, return, rejection, reversal, time limits, repeated requests, files,
reports and the change record.

| | Laravel | Spring Boot | ASP.NET Core |
|---|---|---|---|
| HRMS, 28 checks | passed | passed | passed |
| Procurement, 22 checks | passed | passed | passed |
| Visa CRM, 19 checks | passed | passed | passed |

ASP.NET Core passes the same checks with SQL Server 2022 (`AAI_REAL_DB=sqlsrv`).

Run them yourself: `AAI_REAL_APPS=1 python -m pytest tests/test_generators.py -k running` (about four minutes).

## Adding a back end

1. Templates in a new folder and a module with `files(app)`. Use `definition.py`; do not read the blueprint directly.
2. An entry in `stacks.STACKS` with tools and commands.
3. All three reference applications must pass `conformance.run`. Only then add it to `BACKENDS` and set `ready` in `stacks.CHOICES`.
