# Enterprise architecture of AAI Software Factory 2.0.0

The older documents [ARCHITECTURE.md](ARCHITECTURE.md) (first version) and [enterprise/02](enterprise/02_TARGET_ARCHITECTURE.md) (reasons for the layers) stay valid as
background. This page describes the program as it is.

## 1. System

```mermaid
flowchart TB
  P[People: browser, English and Arabic] --> W[Web and API: aai/web]
  M[Programs that speak MCP] --> G[Tool gateway: POST /mcp]
  W --> O[Orchestrator: queue, dependencies, limits, recovery]
  W --> L[Delivery pipeline: 20 and more stages]
  L --> O
  L --> BP[Blueprint: versions, checks, impact]
  BP --> GEN[Generators: Laravel, Spring Boot, ASP.NET Core, React]
  O --> H[Agent loop]
  H --> T[Tool registry]
  G --> T
  T --> PO[Policy: files, programs, network, time, memory]
  PO --> WS[(Project folders, checkpoints, Git)]
  H --> LLM[LLM gateway: routes, fallback, one model at a time]
  LLM --> LM[Ollama, LM Studio, llama.cpp, vLLM on this computer or network]
  GEN --> WS
  L --> Q[Quality gate: build, tests, browser, JMeter, scans]
  Q --> WS
  W --> DB[(SQLite or PostgreSQL)]
  O --> DB
  T --> REC[(Record of actions, audit chain)]
```

Everything runs on one computer or server. There is no service outside.

## 2. From the idea to the installation

```mermaid
flowchart LR
  I[Idea] --> R[Requirements and stories] --> V[Validation] --> D[Architecture and technology] --> B[Blueprint: rules, data, workflows, access]
  B --> U[Screens] --> C[Application written] --> T[Build and tests] --> S[Security and load] --> TD[Test server] --> A[Acceptance] --> X[Person approves] --> PR[Production]
  T -- "fails, at most 5 times" --> F[Repair with a record] --> T
  S -- fails --> F
```

## 3. Two ways to an application

* **Generated.** Laravel, Spring Boot or ASP.NET Core with React and PostgreSQL or SQLite, from the approved blueprint. No language model writes this code. What
  the blueprint cannot express is added by an agent in the places for own code.
* **Written by agents.** Every other technology. The local model writes the code, AAI builds and tests it. Quality depends on the model.

## 4. Layers

A module uses its own layer and lower ones. `tests/test_architecture.py` enforces it and names the old exceptions.

| Layer | Modules |
|---|---|
| Entry | `web`, `cli`, `acceptance` |
| Composition | `app` |
| Processes | `pipeline`, `orchestrator`, `workspace`, `standup`, `support`, `management`, `reports`, `voice`, `maps`, `patches`, `notify`, `backup`, `demo` |
| Capabilities | `harness`, `quality`, `knowledge`, `integrations`, `operations`, `enterprise`, `agents` |
| Models of the business | `engineering`, `generators`, `approvals` |
| Foundation | `config`, `storage`, `security`, `limits`, `proc`, `llm`, `browsers`, `prereq`, `starters`, `kits` |

## 5. Modules

| Module | Task | Document |
|---|---|---|
| `agents` | 53 agents: instructions, tools, contracts | [AGENT_SPECIFICATIONS.md](AGENT_SPECIFICATIONS.md) |
| `orchestrator` | Queue, dependencies, one writer in each project, pause, retry, recovery after a stop | [AGENT_ARCHITECTURE.md](AGENT_ARCHITECTURE.md) |
| `harness` | Agent loop, tools, policy, record of actions, offline packages | [SECURITY_GUIDE.md](SECURITY_GUIDE.md), [OFFLINE_DEPENDENCIES.md](OFFLINE_DEPENDENCIES.md) |
| `llm` | Providers, discovery, routes, fallback, memory, benchmark | [LOCAL_LLM_MANAGER.md](LOCAL_LLM_MANAGER.md) |
| `engineering` | Blueprint, rules, data model, workflows | [APPLICATION_BLUEPRINT.md](APPLICATION_BLUEPRINT.md) |
| `generators` | Complete applications | [CODE_GENERATORS.md](CODE_GENERATORS.md) |
| `pipeline` | Stages of a delivery, Full Auto Mode, repairs, reports, manuals | [DELIVERY_FLOW.md](DELIVERY_FLOW.md) |
| `quality` | Quality gate, evidence, load tests, scans | [QA_AND_AUTOMATION.md](QA_AND_AUTOMATION.md) |
| `integrations` | Git, TFS, Jenkins, browsers, databases, load tests, deployment, tool gateway | [INTEGRATION_ARCHITECTURE.md](INTEGRATION_ARCHITECTURE.md) |
| `support` | Answers from documents, code and records | [APPLICATION_OPERATIONS.md](APPLICATION_OPERATIONS.md) |
| `knowledge` | Index of code and documents, rules, decisions | [ARCHITECTURE.md](ARCHITECTURE.md) |
| `security`, `approvals` | Accounts, roles, audit, secrets, approvals | [AUTHORIZATION.md](AUTHORIZATION.md) |
| `workspace` | Files, checkpoints, review, run and debug | [DEVELOPMENT_WORKSPACE.md](DEVELOPMENT_WORKSPACE.md) |
| `storage`, `backup`, `patches` | Database, 24 numbered migrations, backup, upgrade | [UPGRADE_AND_RECOVERY.md](UPGRADE_AND_RECOVERY.md) |

## 6. Decisions of 2.0.0

1. **Generators instead of model-written code** for the standard technologies: a 16 GB computer cannot run a model that writes a whole application reliably.
2. **One contract for three back ends**: one user interface and one set of checks prove all nine combinations.
3. **The folder structure stays.** The structure in the specification is named there as a reference; moving files would have broken upgrades without a gain.
4. **The policy is the security boundary**, not the MCP gateway. Agents, connected programs and people in the workspace go through the same one.
5. **A signed package for offline computers**, instead of a package server that somebody has to run.
