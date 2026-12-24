# Phase 2: target architecture

## 1. The central decision

**Between the approved stories and the code, AAI gets an engineering model:** requirements, business rules, data model,
workflows and access rights as checked, versioned and approved records with fixed formats.

```
Business idea
   |  model writes, AAI checks, a person approves
Requirements and stories ---- business rules ---- data model ---- workflows ---- access matrix
   |                    \________________  engineering model  ________________/
   |                                   |
   |                 AAI generates without a language model
   |        schema and migrations, validation, rule tests, workflow tests, access tests
   |                                   |
Design --> Development --> Verification against the model --> Approval --> Deployment
```

Why this decision:

* The local model is the weakest part. Everything that can be derived from a checked record is derived by the program, so the
  model has less to invent and its mistakes are found earlier.
* Rules, states and rights become testable. A test that comes from a rule fails when the code breaks the rule.
* Traceability becomes a query instead of a search in texts.

## 2. What stays, what changes

| Part | Decision | Reason |
|---|---|---|
| FastAPI service, SQLite and PostgreSQL, offline installers | Keep | Work, tested on Windows and Linux |
| Browser interface without a framework | Keep | Offline, fast, accessible; a rewrite would add risk and no function |
| Agent loop, policy engine, verification gate | Keep, split later | They hold many corrections found on the real PC |
| Task queue in the database, one writer for each project | Keep, make starting atomic | Parallel writing in one folder would create the conflicts it should solve |
| Agent catalogue | Refactor | Contracts and groups; the old names stay valid |
| Approval engine | Extend | Segregation of duties, delegation, escalation, order |
| Business rules, data matrix | Replace step by step | New formats; old records are read and migrated |
| Pipeline | Extend | New stages for the engineering model; running pipelines keep their old stages |
| Requirements | Extend | Items in the database, documents become views of them |

No new service, no message broker and no new runtime dependency is needed.

## 3. Layers

A module may use its own layer and the layers below it, never one above.

| Layer | Packages | Responsibility |
|---|---|---|
| 5 Entry | `web`, `cli`, `acceptance` | HTTP, pages, commands. No business logic |
| 4 Composition | `app` | Builds the parts and connects them |
| 3 Delivery | `pipeline`, `orchestrator`, `workspace`, `standup`, `support`, `management`, `reports`, `voice` | Order of work, tasks, people |
| 2 Engines | `harness`, `quality`, `knowledge`, `integrations`, `operations`, `enterprise`, `agents` | Run agents, verify, index, connect |
| 1 Domain | **`engineering`** (new), `approvals` | Requirements, rules, data model, workflow, access: formats, checks, generators |
| 0 Base | `storage`, `security`, `config`, `llm` adapters, `proc` | Database, identity, secrets, model access |

`tests/test_architecture.py` reads the imports and fails when a new one breaks this order. Today's 19-module circle is listed
there as known debt; the list can only become shorter.

## 4. Modules and their interfaces

| Module | Input | Output | Interface |
|---|---|---|---|
| Requirements engine | Request, documents, agent drafts | Requirement items, findings (missing, ambiguous, double, contradictory), trace links | `engineering.requirements` |
| Business rules engine | Rule records | Decision for given data with the reason; test cases; conflicts | `engineering.rules` |
| Data modelling engine | Entities, fields, relationships | Findings, dictionary, matrices, diagram, schema for each database, migration with undo | `engineering.datamodel` |
| Workflow engine | States, transitions, roles, approvals | Findings, transition matrix, diagram, checked and recorded transitions | `engineering.workflow` |
| Approval engine | Request, policy, people | Decision, history | `approvals` |
| Orchestration | Tasks, contracts, dependencies | Task states, hand-overs, events | `orchestrator` |
| Agents | Contract and task | Declared deliverables and a hand-over | `agents.contracts` |
| Development engine | Engineering model, stories, code index | Code, build and test evidence | `harness`, `workspace` |
| Testing engine | Engineering model, stories, application | Results in six states, reports | `quality` |
| Deployment engine | Approved release | Deployment, health, undo | `integrations.deploy` |
| Documentation engine | Engineering model, screenshots | Manuals, API and database documents | `pipeline.manual*` |
| Model gateway | Purpose and size of the work | Answer, usage | `llm` |
| Logging and monitoring | Events, audit | Health, scorecard, command centre | `security.audit`, `management` |

Engines never import each other's inner parts. They are connected in `app` and speak through these interfaces and the
database.

## 5. Agents and orchestration

Every agent has a contract: group, responsibility, inputs, deliverables, permissions, approval rules, retry rules and whom it
may call. The orchestrator enforces it:

* **Before:** the agent is available, its dependencies have succeeded, and it receives their hand-overs.
* **During:** only its tools; delegation has a depth limit and a number limit, and never goes to an orchestrator.
* **After:** a task whose contract asks for a deliverable fails when there is none.
* **Starting:** one database statement gives a task to exactly one worker. A project's folder has one writer at a time, recorded
  in the database.

Conflicts are avoided, not repaired: read-only agents work in parallel, writers of one project take turns, and a person's edits
are never overwritten unread (already in 1.2.0). Separate Git work areas for parallel writers were considered and postponed,
because merging needs a stronger model than the target PCs have.

## 6. Data

As built in 1.4.0, simpler than first planned: rules keep their table `business_rules` and carry their logic in it. Data models and
workflows share one table, `eng_models`, with one row for each version. Requirements stay files of the project, and the traceability
is worked out from them when somebody looks. `own_roles`, `second_factors` and `stand_ins` hold what their names say. The
records of a workflow live in the delivered application, so AAI has no tables for them. All tables are added, none changed or
removed. Phase 3 needed no new table: a row in `system_state` guards the start of tasks, and who is involved in a delivery is
looked up when somebody decides.

## 7. Security and approvals

* Segregation of duties is a rule of the approval engine, so no screen or address of the API can go around it: whoever started
  a delivery, or changed its code by hand, does not approve its production release.
* Agents have no way to decide an approval. This stays so.
* Approved documents are compared with their approved checksum before each deployment. A changed document goes back for approval.
* Roles become records with permissions. The present 15 roles stay as built-in roles.
* Second factor with a time-based code works offline. LDAP and OpenID Connect stay.
* Agents' build tools run under a separate low-privilege account in server mode (optional on a PC).

## 8. Models and hardware

The gateway stays. Work is given to a light or a strong model by size and by earlier failures (exists since 1.1.0). New: each
pipeline stage says which strength it needs, and AAI warns before a delivery starts when the strongest model is known to be too
weak, using its own benchmark on that PC.

## 9. Integrations

Everything external stays optional and is reported as unavailable without a connection. Internet or credentials are needed for
Azure DevOps cloud, OpenID Connect outside the company, and e-mail. All other functions work offline.
