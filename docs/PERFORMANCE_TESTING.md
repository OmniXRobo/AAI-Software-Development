# Performance and load testing

Status: implemented and tested on the Linux build host (2026-12-03). The built-in engine was run against a real
local HTTP server; JMeter and k6 were exercised with stand-in executables that write the same result files
(JTL CSV and k6 summary JSON). Not yet run with real JMeter or k6, or on Windows 11.

## Where load tests run

1. **Delivery pipeline**: the performance stage load-tests the application deployed on the test server with the
   built-in engine and fails the stage (back to development) if p95 latency or the error rate is above the limit.
2. **Performance and Load Testing Agent**: available once at least one **non-production** target exists, that is
   a `deploy_target` or `web_app` connection with environment development, test or uat.

## The agent's tools

| Tool | What it does |
|---|---|
| `load_test_targets` | Lists the non-production targets of the project and which engines are installed |
| `load_test_run` | Built-in engine: real HTTP GET load from AAI, round-robin over paths |
| `jmeter_run` | Runs a `.jmx` plan from the workspace with `jmeter -n`; reads the JTL results |
| `k6_run` | Runs a k6 script from the workspace with `--summary-export`; reads the summary |

Every result has the same measures: requests, duration, throughput, p50, p95 and maximum latency, error rate,
sample errors, the thresholds and PASSED/FAILED. Results are saved to `reports/load/` in the workspace and in the
audit log. The agent reports these numbers as measured.

## Safety rules

- Production is never load tested; only targets an administrator configured can be used.
- At most 5,000 requests, 50 concurrent users and 30 minutes per run.
- A JMeter plan must take its host from `${__P(target_host)}` (port, protocol, threads and loops are passed as
  `target_port`, `target_protocol`, `threads`, `loops`); a plan naming another host is refused. A k6 script must
  use `__ENV.TARGET_URL`; a script containing another host is refused.
- Plans and scripts must be files inside the project workspace.

## Installing JMeter or k6 (optional)

Copy Apache JMeter (with a Java runtime) or `k6.exe` from the approved offline share and put `jmeter\bin` or the
k6 folder on `PATH`. Without them the built-in engine is used.
