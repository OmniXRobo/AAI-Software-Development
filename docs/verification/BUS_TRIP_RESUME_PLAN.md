# Bus Trip project: preserved state and resume plan

The Bus Trip project (project #1, pipeline #1) is **paused, not cancelled**. Nothing was deleted.

## Preserved state (5 December 2026)

| Item | State | Reuse |
|---|---|---|
| Requirements (`docs/aai/REQUIREMENTS.md`) | approved by the business analyst (SHA-256 bound approval) | reuse as approved |
| Epics, features, 43 user stories | approved | reuse |
| Test plan, test cases, test data | approved by the QA lead | reuse |
| UI/UX design and 10 mock-ups | approved | reuse |
| Technology choice (Python, FastAPI) | answered by the technical lead | reuse |
| Development plan (12 items "done") | **not verified**: no item lists its files; 0 of 43 stories traceable | reopened automatically on resume |
| Code (~475 lines, 12 tests passing) | kept in the workspace and its checkpoints; 3 pages HTTP 500, open approval endpoint | kept; rebuilt item by item where the gate fails |
| Development task #71 | paused at its checkpoint | superseded when development is retried |
| Verification on the paused checkpoint | FAIL, 57 findings (`docs/aai/evidence/VERIFICATION_REPORT.md` in the workspace) | the baseline for the comparison |
| Pipeline history, approvals, audit chain, LLM usage, task events | in the AAI database | kept |

## Resume on the GPU server

1. Back up on the current machine: `BACKUP_AAI.cmd` (or `python -m aai backup`), copy the backup and restore it
   on the new server with `RESTORE_AAI.cmd`. Install V1.0 with the corrections (this build).
2. Register the models chosen from the benchmarks and set `llm.routes` (coding, `code_review`,
   `technical_recovery`). Do not change the pipeline's approved artifacts.
3. Start AAI. The pipeline gains the `verify_app` stage automatically (recorded in the audit as
   `pipeline.stages_added`).
4. A technical lead or product owner retries the **development** stage. On restart AAI:
   * revalidates the plan: the 12 unverifiable "done" items are reopened (approved documents are not regenerated);
   * copies the security foundation kit into the workspace;
   * builds the items one by one in dependency order with per-item context;
   * then runs `verify_app`, which starts the application, opens every page and tests every permission.
5. Code review, security scan and the rest of the lifecycle follow only when the verification passes.
6. The comparison report (`docs/verification/COMPARISON_REPORT.md`) is completed from the new run's database.
