# Bus Trip acceptance test: original run vs improved platform

Status: **the improved acceptance run has not been executed yet.** It needs the GPU server
(`docs/GPU_SERVER_RECOMMENDATION.md`). This report holds the original run's figures and what has been measured
of the improved platform so far; the "improved run" column is filled from AAI's database when the repeat run is done
(same queries as in `BUS_TRIP_ROOT_CAUSE_ANALYSIS.md`).

| Measure | Original run (4–5 Dec 2026) | Improved platform, measured so far | Improved acceptance run |
|---|---|---|---|
| Hardware | 4 CPU cores, 15 GB RAM, no GPU | same machine | GPU server (to do) |
| Models | gpt-oss-20b MXFP4 (coding, review), Qwen3-8B | same models, agentic benchmark | chosen from benchmarks |
| Duration | about 18 h wall time (17:50 4 Dec to about 12:00 5 Dec UTC), 8.6 h + 5.9 h model time; development time-boxed and paused | benchmark: 8 tasks in 33 min (gpt-oss-20b) | — |
| Requirement coverage | reported "done": 12/12 plan items; verified: 0/43 stories | verification of the same checkpoint: 0/43 stories, FAIL, 57 findings (correctly rejected) | — |
| Test results | 12 unit tests passing; 3 mandatory pages HTTP 500 undetected | 500 pages, open approval endpoint, missing screens detected by the gate (evaluation copy) | — |
| False completion claims | 12 plan items, plus the development stage accepted | gate reopens unverifiable claims; benchmark: 0 false claims in 8 tasks (gpt-oss-20b) | — |
| Review failures | code review FAIL 5 times, 1 invalid review (platform defect) | review instructions corrected; review runs only after the gate passes | — |
| Correction results | 9 of 33 "successful" dev tasks changed no code; same strategies repeated | recovery agent after 2 failures, named blocker after that (tested) | — |
| Human interventions | 15 restarts (PO), 6 restarts + 1 answer (tech lead), 9 approval decisions (BA), 3 TFS skips, 1 workspace reject | — | — |
| Claude interventions | see the acceptance report (supervision, approvals as role users, platform fixes, one workspace restore via the API) | ran the verification module on the paused checkpoint; wrote a start/sign-in config in a separate evaluation copy; ran benchmarks; no change to the Bus Trip application | — |
| Remaining platform defects | 30 fixed during the run (PR 9) | see KNOWN_LIMITATIONS.md 19–21 | — |
| Model limitations | refusals on large tasks, inexact edits, framework API errors | gpt-oss-20b: 6 of 8 benchmark tasks passed; failures on cascading dropdown API and SQL-injection fix (tool-error loops); Qwen3-8B: 0 of 8 within 10 min per task (4 tokens/s) | — |

## What drove the improvement so far

Detection, not generation: the platform now rejects the original run's output, which it accepted before. That is
the platform corrections alone (same model, same hardware). Whether AAI can now *build* the application end to end
depends on the repeat run with a stronger model on GPU hardware; that is not yet measured.
