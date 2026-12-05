# GPU server recommendation for AAI V1.0 (offline, on-premises)

Target: about 200 employees, about 80 concurrent browser users, several projects and agents running 24/7,
offline English/Arabic voice, large repositories and an enterprise portfolio of about 2,300 screens.

**Measured** values come from this repository's runs. **Estimated** values are calculations from published
specifications and must be confirmed on the delivered server with AAI's own benchmarks
(`python -m aai.llm.agentic_bench` and the Model Benchmarking page) before the acceptance test is repeated.
Prices are market observations from public sources in 2026, not quotes.

## 1. What was measured on the test machine (4 CPU cores, 15 GB RAM, no GPU)

| Model | Prompt processing | Generation | Source |
|---|---|---|---|
| gpt-oss-20b MXFP4, llama.cpp, 16k context | median 27 tokens/s | median 7.9 tokens/s | 807 calls, llama.cpp server log |

A typical agent step (5,000-token prompt, 180-token reply) took about 3.5 minutes; the run needed 8.6 hours for
812 model calls. This is the hardware limit behind the slow iteration in the Bus Trip run. Agentic benchmark
results for the local models are in `docs/verification/benchmarks/`.

## 2. Sizing principles

* **80 browser users do not need 80 models.** Browser users mostly read dashboards, approve and edit; AAI's web
  server serves them from CPU. Model work comes from agents and from chat/voice requests, and all of it goes
  through one shared, scheduled inference service (vLLM or llama.cpp server with continuous batching). AAI's
  gateway queues requests per endpoint (`max_concurrency`) and routes each agent role to a model.
* Size for **concurrent agent sessions**, not users: for this organisation, 8–12 active agent tasks during the
  day (several projects in development, review and test at once) and fewer at night, plus interactive chat and
  voice peaks.
* Use **two model classes**: a fast coding model for the many development/test steps, and a stronger reasoning
  model for review, recovery, architecture and requirements. The largest model is not used for everything:
  routing is decided per role from the benchmark results.
* Keep long prompts cheap: prefix caching and 64k–128k context for large repositories; AAI's context packs keep
  most steps under 16k tokens.
* Voice (speech recognition and synthesis, English and Arabic) and embeddings run on a small share of one GPU.

## 3. Candidate open-weight models (check licence and the approved offline share before use)

| Model | Size (total / active) | Licence | Role in AAI | Fits on |
|---|---|---|---|---|
| gpt-oss-120b | 117B / 5.1B | Apache 2.0 | coding agents, tool use | one 80–96 GB GPU (MXFP4) |
| Qwen3-Coder-Next | 80B / 3B | Apache 2.0 | coding agents | one 96 GB GPU (FP8) |
| Qwen3.x 27B dense / Qwen 3.6 35B-A3B | 27–35B | Apache 2.0 | reviewer, analyst, Arabic text | part of one GPU (FP8) |
| GLM-5.3-Flash | 320B / 18B | MIT | review, recovery, architecture | 2× 96 GB (FP4) or 2× 141 GB (FP8) |
| DeepSeek V4 Flash | 284B / 13B | MIT | review, recovery | 2× 96 GB (FP4) |
| GLM-5.2 / DeepSeek V4 Pro | 744B / 40B; 1.6T / 49B | MIT | strongest offline option | 8× 141 GB or 8× B200 |
| gpt-oss-20b, Qwen3-8B (tested here) | 21B / 3.6B; 8B | Apache 2.0 | small helpers only | — |

Published SWE-bench scores for these models are mostly vendor-reported; AAI does not route on them. It routes on
its own benchmark results.

## 4. Three tiers

### Minimum (pilot: 1–2 projects in development, 3–5 concurrent agent tasks)

| Item | Specification |
|---|---|
| GPUs | 2× NVIDIA RTX PRO 6000 Blackwell Server Edition, 96 GB each (192 GB total), passive, PCIe |
| CPU / RAM | 2× 32-core x86 server CPUs, 512 GB ECC RAM |
| Storage | 2× 3.84 TB NVMe (RAID 1) for OS, models and database; 2× 7.68 TB NVMe for workspaces and backups |
| Models | GPU 1: gpt-oss-120b MXFP4 (coding, tool use). GPU 2: Qwen3.x 27B FP8 (review, analysis, Arabic) + embeddings + Whisper-class speech recognition + TTS |
| Throughput (estimated) | coding model ~100–200 tokens/s per sequence, ~1,000+ tokens/s aggregate with 8 sequences; prompt processing in the thousands of tokens/s. About 20–40× the measured CPU speed |
| Power / cooling | ~2.0–2.5 kW under load; front-to-back server airflow, 2U–4U chassis certified for passive 600 W GPUs |
| Expansion | choose a 4- or 8-GPU-capable chassis so tier 2 is an upgrade, not a new server |
| Indicative GPU cost | RTX PRO 6000 Blackwell street prices rose from about USD 8,500 (2025) to USD 13,000–16,000 (2026) per card |

### Recommended (production: 4–6 projects, 8–12 concurrent agent tasks, 80 browser users, voice)

| Item | Specification |
|---|---|
| GPUs | 4× RTX PRO 6000 Blackwell Server Edition, 96 GB (384 GB total) |
| CPU / RAM | 2× 48–64-core CPUs, 1 TB ECC RAM |
| Storage | 2× 3.84 TB NVMe (RAID 1) system; 4× 7.68 TB NVMe (RAID 10) workspaces, indexes, backups; 10/25 GbE |
| Models | GPUs 1–2: GLM-5.3-Flash or DeepSeek V4 Flash at FP4 (review, recovery, architecture, requirements). GPU 3: gpt-oss-120b or Qwen3-Coder-Next (coding and test agents). GPU 4: second coding replica or MIG slices for voice, embeddings, reranker, small helpers |
| Throughput (estimated) | 16–24 concurrent sequences on the coding models; the reasoning model serves review/recovery at lower concurrency |
| Power / cooling | ~3.5–4.5 kW; one 42U rack position with hot/cold aisle; dual PSUs on separate feeds; UPS sized for clean shutdown |
| Expansion | 8-GPU chassis; add 4 more GPUs for a second reasoning-model replica |

### High-performance (many teams, 24/7 parallel programmes, strongest offline models)

| Item | Specification |
|---|---|
| GPUs | 8× NVIDIA H200 NVL 141 GB (1,128 GB HBM) or an 8× B200 HGX system (about 1.5 TB HBM) |
| CPU / RAM | 2× 64-core CPUs, 2 TB ECC RAM |
| Storage | 4× 7.68 TB NVMe system and models; 8× 15.36 TB NVMe data; 100 GbE |
| Models | GLM-5.2 (FP8) or DeepSeek V4 Pro (FP4) as the strongest reviewer/recovery model, plus 2–4 replicas of the coding model, voice and embeddings on the remainder |
| Throughput (estimated) | 40+ concurrent agent sequences |
| Power / cooling | 8× H200 NVL: ~6–8 kW; 8× B200 HGX: ~12–14 kW, which normally needs rack-level liquid or rear-door cooling — check the data centre before ordering |
| Indicative cost | H200 141 GB USD 30,000–40,000 per GPU; 8-GPU H200 servers about USD 320,000–420,000; 8× B200 about USD 400,000–500,000 (2026 market figures) |

## 5. Recommendation

Start with the **Recommended** tier in an 8-GPU-capable chassis. It runs a strong reasoning model for review and
recovery beside a fast coding model and voice, all offline, with headroom for 80 browser users through shared
inference. Before the Bus Trip acceptance test is repeated on it:

1. Load the candidate models from the approved offline share and record their licences in the Technology Manager.
2. Run `python -m aai.llm.agentic_bench` for each candidate (results go to the benchmark report) and the
   single-answer benchmark from the Model Benchmarking page.
3. Set `llm.routes` per role from the measured results (coding agents → best success rate with no false completion
   claims at acceptable speed; `code_review` and `technical_recovery` → best reasoning model).
4. Resume the paused Bus Trip project from its verified checkpoint (see `docs/verification/BUS_TRIP_RESUME_PLAN.md`).

Sources: NVIDIA RTX PRO 6000 Blackwell Server Edition specifications (96 GB GDDR7, 1.6 TB/s, up to 600 W, MIG
up to 4 instances); NVIDIA H200 NVL announcement; 2026 market price reports (TechPowerUp, Wccftech, IntuitionLabs
data-centre GPU price survey); open-weight model comparisons published in 2026 (licences and sizes as reported by
the model publishers).
