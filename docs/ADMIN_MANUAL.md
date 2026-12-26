# Administrator manual

Install: [INSTALLATION_GUIDE.md](INSTALLATION_GUIDE.md). Without the internet: [OFFLINE_DEPLOYMENT.md](OFFLINE_DEPLOYMENT.md). Team server: [ENTERPRISE_SERVER_MODE.md](ENTERPRISE_SERVER_MODE.md).

## People

**Users** and **Roles**. Give each person only the roles for their work and access to their projects. An administrator is not automatically an approver of business steps. You need at least two people
for a production release: whoever started a delivery cannot approve it. Stand-ins have an end date.

## Models

Page **LLM**. AAI speaks to Ollama, LM Studio (`http://127.0.0.1:1234/v1`), llama.cpp and other servers with the same interface. Its page finds running servers and lists the
models they offer. Add the endpoint, test it, and assign models under **Agent models**. The first model of a route is used; the next ones when it fails. Measure your own model under **Benchmarks** before you rely on it.

### What a computer can do

Sizes are estimates for 4-bit models (about 0.6 GB for each billion parameters, plus the context). Only the row with 15 GB and no graphics card was measured by us.

| Computer | Model that fits | What to expect |
|---|---|---|
| 16 GB, no graphics card | 7 to 8 billion parameters, 8k to 16k context | One agent at a time. Text, analysis and small changes. Applications come from the generators, not from the model |
| 16 GB, larger model | gpt-oss-20b (about 12 GB): measured 7.9 tokens/s, about 3.5 minutes for each step | Works, but fills the memory. Close everything else |
| 32 GB with a 16 GB graphics card | 14 to 24 billion parameters | Useful for code written by agents |
| Server | See [GPU_SERVER_RECOMMENDATION.md](GPU_SERVER_RECOMMENDATION.md) | Several agents at once |

On a computer with 20 GB or less AAI

* sends one request at a time to a local model server,
* asks Ollama to let go of the model it used before when an agent needs another one (`one_model_at_a_time` at the endpoint changes this). LM Studio and llama.cpp manage memory themselves: load
  one model there,
* limits builds to three quarters of the memory and leaves a processor free.

Do not run a build of Spring Boot and a 12 GB model at the same moment on 16 GB. Use the same model for all agents if changing takes long.

## Settings that matter

| Setting | Meaning |
|---|---|
| `workers.count` | Tasks at the same time. 1 on a 16 GB computer |
| `approvals.mode` | Semi-automatic: people approve the steps in `gated_stages`. Fully automatic: AAI goes on by itself, except for production |
| `pipeline.max_fix_cycles` | Repairs before a person is asked, 5 |
| `harness.command_timeout_seconds`, `command_memory_mb`, `command_processors` | Limits for commands |
| `harness.allowed_executables` | Programs that agents may start |
| `llm.allowed_hosts` | The only addresses models are called at |
| `backups` | Automatic backup |

## Regular work

* Daily: **Dashboard** and **Health**. Weekly: **Audit** with **Executed actions**, open defects, free disk space.
* Monthly: a restore on another computer; new offline packages with a new look-up of weaknesses; end dates of connected programs.
* `aai verify-audit` proves that nobody changed the audit log.

Pause everything at once: **Pause all agents** at the top of the page.
