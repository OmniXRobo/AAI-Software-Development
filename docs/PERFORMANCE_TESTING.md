# Performance and load testing

Status (2.0.0): real Apache JMeter 5.6.3 ran on the Linux build host against generated applications: load, stress and spike complete, endurance only
shortened to 30 seconds. The built-in engine ran against a real local HTTP server. k6 was only tried with a stand-in program.

## Where load tests run

1. **Page Performance** and the pipeline for generated applications: JMeter with the plans of the application (below).
2. **Delivery pipeline** for other applications: the performance stage uses the built-in engine and fails the stage (back to development) if p95 latency or the error rate is above the limit.
3. **Performance and Load Testing Agent**: available once at least one **non-production** target exists, that is
   a `deploy_target` or `web_app` connection with environment development, test or uat.

## JMeter plans of generated applications

Every generated application has four real plans in `tests/load`. They sign in, read lists, search and open records.

| Plan | Load | Question |
|---|---|---|
| `load.jmx` | 10 people, 60 seconds (`-Jthreads`, `-Jseconds`) | Is it quick on a usual day? |
| `stress.jmx` | Ten more people every 30 seconds, up to 50 | Where does it become slow? |
| `spike.jmx` | 5 people, after 40 seconds 45 more for half a minute | Does it recover from a crowd? |
| `endurance.jmx` | 10 people for about half an hour | Does something grow? |

AAI makes the account `load-test` with roles that may read, runs the plan against the **test server**, and shows requests, 50 % and 95 % times, throughput and errors as graphs over time, by
address and as a table. The JTL file with every single request can be downloaded. With JMeter missing the result is *blocked*. The quality gate runs a short `load.jmx`
as well. Measured on the build host: visa CRM with Laravel, 290 requests, 95 % within 16 ms, no error.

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
