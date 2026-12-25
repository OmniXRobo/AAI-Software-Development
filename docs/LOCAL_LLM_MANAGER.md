# Local LLM Manager and model benchmarking

Status: implemented and tested on the Linux build host with a **fake llama.cpp server** and a **scripted
OpenAI-compatible test double** (2026-12-03). Not yet run on Windows 11, with a real llama.cpp / Ollama / vLLM
server, or with a real model. No benchmark result in this repository describes a real model.

Menu: **Local LLM Manager** (`#/llm`). Viewing needs `dashboard.view`; every change needs `llm.manage`.

## What it does

| Tab | What it shows or does |
|---|---|
| Overview | CPU, RAM, GPU and VRAM (NVIDIA through `nvidia-smi`); every endpoint with its management type, health, models, requests in flight and waiting, concurrency limit and latency; per-model statistics for the last 24 hours (calls, error rate, tokens per second, average latency, average and peak context use); locally managed processes with RAM and VRAM. Refreshes every 10 s |
| Models | Inference engines found on this PC (llama.cpp server, Ollama, vLLM) with version and path; models served by each endpoint (Ollama sizes, quantisation, family); GGUF files in `home\models\gguf` and any extra `llm.model_dirs`, with architecture, size label, quantisation and context length read from the file header; registered models; register a model; import an approved offline model |
| Model processes | Model servers AAI starts on this PC. Add or change one (engine, port, model file, context, threads, GPU layers, parallel requests, extra arguments, start with AAI), then start, stop, restart and read its log |
| Agent models | Model and two fallbacks for each of the 50 agents and for the default chain, with the benchmark recommendation and an Apply button. Changing a model never changes an agent |
| Benchmarks | Run the suite on chosen models and categories; runs list; matrix of scores per category plus measures and peak resources; every task result with its evidence |
| Configuration | Raw JSON of endpoints, models, routes and managed processes; test a route |

## Local processes versus shared servers

- A **locally managed** process is one AAI started: `llama-server` with `-m <file> --host 127.0.0.1 --port N`, or
  `ollama serve` with `OLLAMA_HOST=127.0.0.1:N` and `OLLAMA_MODELS=home\models\ollama`. It runs without a shell,
  binds to 127.0.0.1 only, and writes to `home\logs\llm-<id>.log`. Its endpoint is marked `managed_by`.
- Any other endpoint is **shared** (an enterprise inference server, or an Ollama someone else started). AAI only
  calls and monitors it. It cannot be started, stopped or taken over from AAI.
- AAI stops a process only if it started it **and** the operating system still reports the same process id
  with the same start time. A reused process id never makes AAI stop another program.
- A start is refused if the port is already in use. Processes marked "Start with AAI" start when the service
  starts and stop when it stops. Starts, stops, imports, registrations and route changes are written to the
  audit log.

## Importing an approved offline model

Give the path of a GGUF file (for example from the approved model share) and its SHA-256 from the approved list.
AAI computes the checksum, refuses the file if it does not match, copies it to `home\models\gguf`, reads its
header and records the import. Optionally it also runs `ollama create` so Ollama can serve it. Nothing is
downloaded.

## Benchmark suite

20 tasks in 18 categories: requirements, business rules, Arabic, English, Java, C#, PHP, SQL, legacy (VB6),
code modification, debugging, tool calling, test generation, security, database, integration, large context
and autonomous. Each answer is checked on this PC:

| Check | How |
|---|---|
| Python code | Extracted from the answer and run against hidden pytest tests |
| Java, C#, PHP | Compiled and run against a hidden check when `javac`/`java`, `dotnet` or `php` is installed; otherwise the task is **skipped** and counts neither as pass nor fail |
| SQL | Run on a small SQLite fixture; result rows compared; data-changing statements score 0 |
| JSON answers and tool calls | Parsed and compared field by field; an invalid call counts against tool reliability |
| Generated tests | Run against the correct code and against deliberately broken versions (mutants); the score is the share of mutants caught |
| Debugging | If the first fix fails, the model sees the failure once; a later success scores lower and counts as recovered |
| Large context | A fact hidden deep in a long document must be found |
| Security | Known vulnerable lines must be identified; risky patterns in generated code are counted |

Measures per model: score per category, overall, tokens per second, average latency, valid JSON and tool calls,
compile rate, test pass rate, risky code patterns, error recovery, skipped tasks, and peak RAM, model process RAM
and VRAM during the run.

## Recommendations

Each agent's profile and stage map to the categories that matter for it (a developer agent: Java, C#, PHP, code
modification, debugging and so on). The recommended model is the one with the highest average score over those
categories in the latest completed run; when scores are equal the faster one wins. Parameter count is never used.
An agent gets no recommendation if less than 60 % of its categories were measured. Applying a recommendation only
changes the route table.

## One model in memory (2.0.0)

On a computer with 20 GB of memory or less AAI asks Ollama to unload the model it used before, when an agent needs another one. The setting `one_model_at_a_time` of an endpoint (true or false) decides otherwise.
It never unloads a model that AAI did not use, and it cannot do this for LM Studio and llama.cpp: load one model there. Tested with a stand-in for Ollama, not with a real one.

## Honest limits

- The suite is small (20 tasks). It ranks models for these tasks; it is not a general quality score.
- Results on the build host come from a scripted test double and say nothing about any real model.
- vLLM is detected but AAI does not start it on Windows (vLLM has no native Windows build).
- GPU figures need an NVIDIA GPU with `nvidia-smi`; other GPUs show as "not detected".
- Queue figures count requests inside this AAI service only, not other users of a shared server.
