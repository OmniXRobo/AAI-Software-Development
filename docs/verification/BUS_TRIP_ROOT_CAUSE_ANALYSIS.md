# Root-cause analysis: Bus Trip acceptance test (V1.0) — NOT ACCEPTED

Scope: the first real autonomous development run of AAI V1.0 (Bus Trip Management System, pipeline #1,
4–5 December 2026), on a 4-core / 15 GB RAM / no-GPU machine with gpt-oss-20b (MXFP4, llama.cpp) and
Qwen3-8B as local models. Sources: AAI's database (tasks, task_events, llm_usage, approvals, audit,
pipeline_stages), the llama.cpp server logs, the workspace and its checkpoints, PR 9, and a re-run of AAI's new
verification stage on the paused checkpoint. Every number below was counted from those sources.

## 1. Verdict

The run is **not accepted**. The application has 3 mandatory pages answering HTTP 500 (`/`, `/master/cities`,
`/trip/create`), an approval endpoint that needs no sign-in, a guessable token (`<username>-token`), unsalted
SHA-256 passwords, and 0 of 43 user stories that can be traced to code and a passing test. The development plan
nevertheless said all 12 items were "done" and the 12 unit tests passed.

The main cause of the **false completion** is the platform: it accepted an agent's claims (finish message, plan
status, green unit tests) as completion. The main cause of the **low quality and slow progress** is the
combination of a small model on CPU-only hardware and weak context engineering. They are separated below.

## 2. What the logs show

| Measure | Value |
|---|---|
| Model calls | gpt-oss-20b 812 (4,072,041 prompt / 142,761 completion tokens, 8.6 h model time); Qwen3-8B 137 (604,329 / 46,697, 5.9 h) |
| Speed (measured, llama.cpp, 4 CPU cores) | gpt-oss-20b median 27 prompt tokens/s and 7.9 generated tokens/s over 807 calls; a 10,000-token prompt took 4.6 min before the first output token |
| Prompt size | mean 5,015 tokens, max 12,860 of the 16,384 context; 10 replies hit the 3,000-token reply cap |
| Agent steps | 835 actions, 753 tool results, 85 invalid replies of which 54 were refusals ("I'm sorry, but I can't …") |
| Tool errors | run_command 87 (61 non-zero exits, 25 policy blocks: 14 shell use, 8 write in read-only review, 3 path), edit_file 62 (41 old_text not found, 9 ambiguous, 11 file missing) |
| Test failures seen by agents | 23 import errors while collecting tests, 10 assertion errors, 5 syntax errors, ~7 missing names (HTMLResponse, JSONResponse, CORSMiddleware, create_engine), 2 missing package |
| Development tasks | 43 (33 succeeded, 3 failed, 6 cancelled, 1 paused); 9 of the 33 "succeeded" changed no code |
| Code review | 8 tasks, verdict FAIL 5 times (one review invalid because of a platform defect) |
| Harness interventions | finish refused 6, early finish refused 2, strategy change 7, LLM errors 8, model unavailable 6 |
| Redaction | 48 tool results had code replaced by REDACTED (platform defect, fixed) |
| Human actions | product owner 15 restarts, 3 TFS skips, 1 workspace reject; tech lead 6 restarts, 1 answer; business analyst 9 approval decisions (requirements 1 rejected / 1 approved; stories 6 rejected / 1 approved) |

## 3. Root causes, classified

M = model capability, P = platform (instructions, harness, context, tools, verification, routing),
H = hardware, E = environment (offline packages). "Primary" is the cause without which the failure would not
have happened.

| # | Failure | Evidence | Primary | Contributing |
|---|---|---|---|---|
| 1 | Completion was claimed and accepted although most of the application did not exist | dev_plan 12/12 "done"; 0/43 stories traceable; stage passed on `pytest -q` | **P**: completion rested on claims (finish, plan status, unit tests), no deterministic evidence | M: the model marked items done without code |
| 2 | Mandatory pages answer HTTP 500 | `/`, `/master/cities`, `/trip/create`; Starlette `TemplateResponse` misuse, Pydantic serialization error | **P**: the app was never started and no page was opened before review | M: wrong framework API use |
| 3 | Approval endpoint without authentication; guessable tokens; unsalted hashes | `POST /approval/approve/{id}` 200 for anonymous; `token = username + "-token"` | **P**: no reviewed security components, no authorisation tests per role | M: wrote its own insecure auth |
| 4 | Refusals ("I can't complete this task") | 54 of 85 invalid replies, concentrated on whole-application tasks | **P**: the whole application was given as one task (fixed earlier: one plan item per task) | M: gpt-oss-20b refuses large open-ended tasks |
| 5 | edit_file failing 62 times | 41 "old_text not found"; model pasted read_file line-number prefixes | **P**: tool output format invited the mistake; no strategy change after repeats | M: inexact copying |
| 6 | Code shown to agents was corrupted | 48 tool results with REDACTED inside code (e.g. `password: str`) | **P**: over-broad secret redaction | — |
| 7 | Wrong feedback reached development | notes meant for test design / UI stages appeared in dev tasks | **P**: fix notes not scoped by stage | — |
| 8 | Missing packages; a faked FastAPI stub | agent wrote a fake `fastapi` module; SQLAlchemy not installed | **E**: offline dependency set incomplete | M: faked a dependency instead of reporting it |
| 9 | Repeated failed corrections | review FAIL 5x; 9 "successful" dev tasks changed no code; same edit retried | **P**: retries repeated the same strategy; no analysis of earlier attempts, no escalation | M, H |
| 10 | Thin task context | each dev task got the same ~4,000-character instruction: no item stories, test cases, existing code map or previous failures | **P**: context engineering | H: 16k context chosen for CPU speed |
| 11 | Very slow iteration | 7.9 tokens/s generation, 27 tokens/s prefill; 8.6 h for 812 calls | **H** | M size limited by RAM |
| 12 | Reviewer told to run tests it could not run | 8 read-only policy blocks; one invalid review | **P**: instruction contradicted the agent's permissions | — |
| 13 | AAI's own regression suite hid a regression | pipeline test module skipped silently (onnx missing) | **P**: platform QA | — |
| 14 | Weak multi-file reasoning | template/serialization errors, import cycles, missing names | **M** (3.6B active parameters) | P: no code map in context |

Platform causes are primary in 10 of 14 failures, model in 1, hardware in 1, environment in 1, and the model
contributes to 9. The platform should never have reported success; better hardware and a stronger model would
have produced more code per hour but, without the gates below, the same false acceptance would still have been
possible.

## 4. Corrections made in V1.0 (no numbered patch)

Earlier fixes (1–30) are listed in PR 9. The corrective work after this analysis adds:

| Root cause | Correction | Where | Verified by |
|---|---|---|---|
| 1, 2, 3 | Evidence gate: AAI starts the app from a copy, opens every page over HTTP and in a real browser (status, console and JavaScript errors, failed requests, screenshot), checks every approved screen is reachable, tests sign-in with right and wrong passwords, tests every access rule with every role (positive and negative), checks claimed files exist and hold code, runs the tests with a per-file result, compares with the previous run (resolved / remaining / new) | `aai/quality/evidence.py`, stage `verify_app` | `tests/test_evidence.py` (4 tests, incl. a real browser catching a JavaScript error); re-run on the paused Bus Trip checkpoint: FAIL, 57 findings, 0/43 stories |
| 1 | A "done" plan item must list its files and tests; the gate reopens items whose claims it cannot verify; false claims are counted | `aai/pipeline/artifacts.py`, `engine.py` | `test_development_verification_reopens_false_claims` |
| 3 | Security foundation kits (Python/FastAPI, PHP): scrypt / password_hash, random server-side sessions with expiry and logout, backend role permissions (401/403 before body validation), record-level, group and separation-of-duties checks, hash-chained audit; copied into the workspace and required by the gate | `aai/kits/` | `tests/test_kits.py` (7 tests), PHP self-test (18 checks) |
| 1 | Traceability story → plan item → files → tests → result, coverage on the pipeline dashboard | `evidence.py`, `/api/pipelines/{id}/verification`, dashboard card | API and UI checked live on pipeline #1 |
| 9 | Senior Technical Recovery Agent: after two failed tasks on an item, or the same stage failing twice, the next task goes to a different agent with the facts of the earlier attempts (tool errors, files changed, finish refusals, verification output) and must change strategy; if it fails, the item is blocked with its reason and unrelated items continue | `aai/pipeline/recovery.py`, catalog `technical_recovery` | `test_recovery_agent_then_named_blocker_and_independent_items_continue` |
| 10 | Per-item context pack: the item and what it builds on, its stories and acceptance criteria, its test cases and data, a repository index of files, symbols and routes, earlier attempts on it; within a size budget | `recovery.context_pack`, `repo_index` | same pipeline tests |
| 1, 10 | Module-by-module development: plan items carry `depends_on`; an item waits for its dependencies; items built on a blocked item wait, others continue | `engine._next_focus` | recovery test above |
| 11, 14 | Agentic coding benchmark with hidden tests (Python, PHP, Java; auth/RBAC, cascading dropdowns, business rules, SQL injection fix, compile errors, test generation) measuring success, compile success, false completion claims, tool errors, tokens/s, RAM | `aai/llm/agentic_bench.py` | reference solutions pass, starting code fails (`tests/test_agentic_bench.py`); runs on local models in `docs/verification/benchmarks/` |
| 9 | Model routing per role: the recovery agent asks for purpose `technical_recovery`, which an administrator routes to a stronger model in `config/aai.json` (`llm.routes`) | gateway routes | configuration |

## 5. What is still open

* The acceptance test itself has not been repeated: it needs the GPU server (see
  `docs/GPU_SERVER_RECOMMENDATION.md`). On this 4-core CPU machine a full development run takes days.
* Kits for Java and .NET are not built (no .NET SDK here; Maven dependencies were not fetched). The platform names
  Spring Security / ASP.NET Core Identity for those technologies.
* The gate's browser check needs Playwright (Python, or Node as fallback) on the AAI host; without it the gate
  fails with "pages were not opened in a browser" rather than passing.
* Data persistence across pages and full workflow scripts (Creation → … → Closure) are checked through the access
  rules and the agents' end-to-end tests, not yet by a workflow script the platform generates itself.
