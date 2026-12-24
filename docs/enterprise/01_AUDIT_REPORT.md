# Phase 1: audit report and verified baseline

Audited version: AAI 1.2.0 (`main`, commit `769b931`, code version `patch-037`), on 24 December 2026.
Every defect marked **reproduced** was triggered in the running program, not only read in the code.

## 1. Conclusion

AAI is a working platform with a good technical core: a persistent task queue, evidence-based verification, hash-bound
approvals and a tested upgrade path. It should be transformed, not rewritten.

Three things stop it from being an enterprise software factory today:

1. **The engineering knowledge is text, not data.** The pipeline goes from user stories to code. There is no step for
   business rules, data model or workflow, and what AAI stores about them cannot be checked, executed or tested.
2. **Some controls can be passed.** One person can start a delivery and approve its production release.
3. **It is not proven that a real local model can deliver a complete application with it.** The Bus Trip run in December
   was not accepted. This is the largest risk, and only the pilot can answer it.

## 2. Verified baseline

Measured in the build environment (Linux, 4 processors, no graphics card, Python 3.12).

| Check | Result |
|---|---|
| Whole test suite, SQLite | 651 passed, 0 failed, 7 skipped, 125 seconds |
| Whole test suite, AAI's data in PostgreSQL 16 | 650 passed, 0 failed, 8 skipped, 128 seconds |
| Every page in Chromium, English and Arabic | 102 page views, 0 problems |
| Hostile requests to the API routes | 0 problems; 13 routes left out because they start long work or end the session |
| Known vulnerable packages (`pip-audit`) | none |
| Static security scan (`bandit`) | 0 high, 26 medium, 96 low |
| Windows tests of this commit | run by the automatic tests on GitHub, see pull request 49 |

The skipped tests need .NET, real voice models, Windows, or the other of the two databases. They are **not executed**, not passed.

All model answers in these tests are **scripted**. No test in the suite uses a real model.

### Speed (60 projects, 3,000 tasks, 60,000 events)

| | Median | 95 % less than |
|---|---:|---:|
| Dashboard | 7.2 ms | 14.2 ms |
| Project list | 3.9 ms | 5.2 ms |
| Task list, all fields | 36 ms | 43 ms |
| Approvals | 17 ms | 75 ms |
| Audit page | 175 ms | 225 ms |
| Model monitor | 220 ms | 226 ms |
| Scorecard | 604 ms | 724 ms |
| 8 people at once | 115 answers a second | 186 ms |

This is the reference for "before and after" in Phase 8.

## 3. Size of the system

| | |
|---|---|
| Program | 2,400 Python functions in 24 packages, about 540 KB of browser code without a framework |
| API | 259 routes |
| Database | 63 tables, 19 migrations, SQLite or PostgreSQL |
| Agents | 53 definitions that share 8 profiles and one engine |
| Tests | 635 test functions in 83 files |

## 4. What works, what is partial, what is missing

**Verified** means a test in the suite passes. It does not mean that a real model or a real external system was used.

| Area | Verified | Partial | Missing |
|---|---|---|---|
| Agents and orchestration | Queue, dependencies, pause, resume, retry, crash recovery, kill switch, one writer for each project | Delegation without limits; roles differ mostly by a paragraph of instructions | Contracts, hand-over between agents, checked results of non-coding agents |
| Requirements | Requirement document, epics, features, stories, detailed acceptance criteria, test case for each criterion, thin-breakdown warning | Ambiguity, duplicates and contradictions are not checked | Preconditions, main, alternative and exception flows, objective, data, rules and dependencies in a story; use cases; non-functional requirements as items |
| Business rules | Versions, drafts by agents, approval by an analyst or product owner | A rule is a name, a text and free JSON | Conditions that run, test cases from rules, effective dates, priority, dependencies, a screen to write rules |
| Data modelling | Parent fields and loading order of a screen | Free JSON for each field, no history, no approval | Entities, relationships, dictionary, diagram, schema, CRUD and access matrices, migrations |
| Workflow | Approvals of AAI's own pipeline | | Workflows for the applications AAI builds: states, transitions, roles, matrix, diagram |
| Sign-in | Password policy, lockout, sessions, CSRF, LDAP and OpenID Connect (test doubles) | Password reset only by an administrator | MFA, end of a session after inactivity |
| Authorisation | Roles, projects, record and field policies | Roles are fixed in the program; organisation level is a department text | Own roles, organisation administrator, solution architect, test manager and approver roles |
| Approvals | Single, several people, several roles, hash of the document, history | A rejection without a comment is possible | Delegation, escalation, time limit, conditional and ordered approval, segregation of duties in the pipeline |
| Development engine | Index, search, impact, edit, build, diagnosis, checkpoints, debugger, Git; starters for Python, PHP, Node.js, .NET; Java foundation | Code understanding uses patterns, not a compiler | Relationships between entities in the generated Java foundation |
| Testing | Unit, API, access for each role, browser pages, load, security scan, evidence for each story | One result for the whole suite in PHP, Node.js and .NET | Workflow, rule and approval tests made from the model; accessibility and cross-browser tests of the delivered applications |
| Self-repair | Bounded fix cycles, recovery agent, solution memory | Repairs are spread over tasks, defects and events | One repair record with error, cause, fix, tests and result |
| Interface | 49 pages, English and Arabic, light and dark, accessibility rules | Business rules and data matrix are read-only lists | Command centre for the project life cycle |
| Operations | Windows and Linux installers, upgrade, undo, backup, restore, health | HTTPS only through a reverse proxy | Release approval with segregation of duties |
| Documents | 56 documents | Two traceability matrices and several reports describe old versions | Manuals for each role |

## 5. Findings

Severity: **critical** = a mandatory control or the data can be lost; **high** = wrong result or a main capability missing;
**medium** = limited effect; **low** = tidiness. Phase = where it is corrected.

### Defects

| ID | Severity | Finding | Business impact | Evidence | Phase |
|---|---|---|---|---|---|
| D-01 | Critical | The person who starts a delivery can approve all of its stages, also the production release. Pipeline approvals carry the name `pipeline:1`, so the check "not your own request" never applies. | No segregation of duties | Reproduced: status 200, "approved" | 3 |
| D-02 | Critical | A developer can set an approved business rule back to draft and change it in place. The approved text is lost, although the documents say that an approved rule is never changed. | An approved rule can change without a trace of its content | Reproduced: version 1 changed from "max 100" to "max 999" | 3 |
| D-03 | High | Documents that were approved can be changed afterwards, and the pipeline goes on with the changed text. | Development and tests may not match what was approved | Reproduced: requirements replaced after approval, stories continued | 3 |
| D-04 | High | An agent can delegate to itself or to another orchestrator without end. | A weak model can fill the queue and block the PC | Reproduced: 25 tasks, 25 levels deep, stopped only by the test | 3 |
| D-05 | High | A design or documentation agent can finish without having produced anything, and the task is reported as succeeded. | False progress | Reproduced: "I designed everything", no file | 3 |
| D-06 | High | Two AAI servers on one database can start the same task, and the start of one server puts the running tasks of the other back in the queue. | Two agents write the same files in server mode | Reproduced: 54 of 150 tasks started twice | 3 |
| D-07 | High | When a new draft of an approved rule exists, the agents no longer get the approved version. | Development ignores a valid rule | Code: `build_context` reads only the newest version | 3 |
| D-08 | Medium | Rules and matrix rows accept any content, for example a field of type "unicorn" whose parent does not exist. Saving replaces the row without history. | Wrong data reaches development | Reproduced | 3 and 4 |
| D-09 | Medium | An analyst can approve a rule that they wrote. | No second pair of eyes | Reproduced | 3 |
| D-10 | Medium | A rejection needs no reason. | The next attempt repeats the mistake | Code: `comment` is optional | 3 |
| D-11 | Medium | An agent gets no result of the tasks it depends on. | Agents work without knowing what the previous one did | Code: `execute` adds only search results | 3 |

### Architecture and technical debt

| ID | Severity | Finding | Phase |
|---|---|---|---|
| A-01 | High | Requirements, stories and tests are files; rules and matrix are free JSON; nothing connects them in the database. Traceability is worked out again from text each time. | 4 |
| A-02 | High | The pipeline has no stage for rules, data, workflow or access. The development agent invents them. | 4 |
| A-03 | Medium | 19 modules of `harness`, `pipeline` and `quality` import each other in a circle, hidden by imports inside functions. | 3 (stopped), 5 (removed) |
| A-04 | Medium | Very long functions: `create_app` 1,623 lines, the agent loop 507, the verification gate 304. Special cases are chosen by the agent's name inside the loop. | 5 |
| A-05 | Medium | 53 agents with overlapping duties: three for technology choice, seven for tests, two for business rules. | 3 |
| A-06 | Low | 20 places ignore an error without a record. | 3 to 8, when touched |
| A-07 | Low | Several documents describe versions 1.0.x. | 9 |

### Security

| ID | Severity | Finding | Phase |
|---|---|---|---|
| S-01 | High | Build tools of the agents run with the rights of the user who runs AAI. A known limit; a full answer needs a separate account, a container or a virtual machine. | 8 |
| S-02 | Medium | No second factor at sign-in. | 4 |
| S-03 | Medium | A session lasts 8 hours, also without activity. | 4 |
| S-04 | Medium | Roles cannot be configured. | 4 |
| S-05 | High | In the fully automated mode of 1.2.0 a release manager can switch on that production is released without a person. | 3 (owner's decision of 24 December 2026: a person approves production) |

### Performance

| ID | Severity | Finding | Phase |
|---|---|---|---|
| P-01 | Medium | The scorecard (604 ms), model monitor (220 ms) and audit page (175 ms) work everything out at every request. | 8 |
| P-02 | High | The time of a delivery is the time of the model: 8 to 27 tokens a second on a PC without a graphics card (Bus Trip run). Fewer and smaller model calls matter more than anything in the program. | 5 and 8 |

### Not proven

| ID | Severity | Statement |
|---|---|---|
| N-01 | High | No complete application was built by a real model from requirement to production. |
| N-02 | High | gpt-oss-20b solved 6 of 8 small programming tasks (recorded result of an earlier version); a 3 billion parameter model solved at most 1 of 6. A strong model is a condition for the pilot. |
| N-03 | Medium | TFS, Active Directory, SQL Server, Oracle, MySQL, DB2, Exchange and ActiveMQ were tested only with test doubles. Compatibility is not claimed. |

## 6. Duplicated or unnecessary parts

* Agents with the same duty: see the [agent plan](03_AGENT_REFACTORING_PLAN.md).
* `TRACEABILITY_MATRIX.md` and `REQUIREMENTS_TRACEABILITY_MATRIX.md`, and `ARCHITECTURE.md` and
  `RECOMMENDED_ARCHITECTURE.md`: one of each is enough. They are merged in Phase 9.
* `consolidated_patch.json`, `merge_history.json` and `source_sha256.json` in the main folder belong to the old patch
  series. They stay until the upgrade path from 1.0.26 is retired.

No working function is removed.

## 7. Recommended improvements, in order

1. Close the control gaps D-01 to D-11.
2. Make requirements, rules, data, workflow and access one checked and versioned **engineering model**, and add it to the pipeline.
3. Generate from that model what does not need a language model: schema, validation, rule tests, workflow tests, access tests.
   A small local model then has less to invent.
4. Run the pilot early on the real PC with the real model, not only at the end.
