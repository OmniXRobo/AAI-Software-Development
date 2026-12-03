# Prerequisites

## Required to run AAI

| Item | Requirement |
|---|---|
| OS | Windows 10/11 x64 (target) or Linux x86_64 with glibc 2.28+ (e.g. RHEL 8+, Ubuntu 20.04+) (verified) |
| Rights | Normal user; no administrator rights needed (per-user install) |
| Python | None on Windows when the package bundles the runtime (default build); Linux needs Python 3.11+ |
| Disk | ~300 MB for AAI; plus space for project workspaces, index (~4 MB per 1,000 source files) and backups |
| Memory | 4 GB for AAI itself; local models need their own memory (see below) |
| Browser | Microsoft Edge or Google Chrome (installed); also used by the browser automation agents |

## Required for AI work (not bundled)

A local model server on the PC or LAN, e.g. **Ollama** with a coding model. Guidance (not yet benchmarked here):

| Model size | GPU memory (4-bit) | Use |
|---|---|---|
| 7B coder | ~6 GB | small edits, analysis |
| 14B coder (default route `qwen2.5-coder:14b`) | ~10–12 GB | general development |
| 32B coder | ~20–24 GB | complex changes, review |

Plus an embedding model (`nomic-embed-text`) if semantic search is wanted. Models are configured on the
**LLM** page; AAI never downloads them.

## Detected automatically and used when a project needs them

The prerequisite manager (`aai prereq`, Technology page) detects existing installations and does not install
anything: Git, Java JDK, Maven, Gradle, .NET SDK, MSBuild, PHP, Composer, Node.js/npm, Python, sqlcmd, DB2 CLP,
Edge, Chrome, Ollama, NVIDIA GPU (driver, memory). Missing tools are reported with the reason they are needed and
the instruction to install them from the organisation's approved offline software share. **Git** is marked as needed for core
operation and **Ollama** for AI work (any OpenAI-compatible server configured on the LLM page also works); the
rest become required when a project selects that technology.
