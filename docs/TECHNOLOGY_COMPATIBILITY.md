# Technology Compatibility

What AAI can work with today, and how well it was checked.

| Technology | Indexing & search | Agent edit + build/test via allowlisted tools | Verified here |
|---|---|---|---|
| Java (Maven/Gradle) | Yes (classes, methods, imports) | `mvn`, `gradle`, `java`, `javac` | Indexing (synthetic); no real Maven build |
| C# / .NET (dotnet, MSBuild) | Yes (classes, methods, usings) | `dotnet`, `msbuild` | Indexing (synthetic) |
| PHP (Composer, PHPUnit) | Yes (classes, functions, use) | `php`, `composer`, `phpunit` | Indexing (synthetic) |
| JavaScript / TypeScript (Node) | Yes | `node`, `npm`, `npx` | Indexing |
| Python | Yes | `python`, `pytest`, `pip` | **End-to-end agent task with pytest verification** |
| SQL (SQL Server, DB2, Oracle, PostgreSQL scripts) | Yes (tables, procedures, views, triggers, functions) | No database connection yet | Indexing |
| XML / config / Markdown | Yes (text search) | — | Indexing |
| Go, Rust | Basic text index | `go`, `cargo` | No |

Local LLM servers: Ollama API, and OpenAI-compatible APIs (vLLM, llama.cpp `llama-server`, LM Studio). Verified
against wire-compatible test doubles only.

Web applications for discovery/automation agents: any site Edge/Chrome can open (verified with Chromium
against a local test app). TFS: TFS 2018 Update 2+ / Azure DevOps Server via REST API 5.0 with a personal access
token (verified against a test double only).

Browsers for the dashboard: Chromium-based (Edge, Chrome) verified with Chromium; Firefox expected to work, not
tested.

The allowlist is configurable (`harness.allowed_executables`). Adding a tool there lets agents run it with the
same argv-only, workspace-confined policy.
