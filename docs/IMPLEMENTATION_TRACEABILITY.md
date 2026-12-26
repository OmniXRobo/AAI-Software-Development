# Implementation traceability, version 2.0.0

Each row: where it was, what was there (see [ENTERPRISE_GAP_ANALYSIS.md](ENTERPRISE_GAP_ANALYSIS.md) for the words), what was changed, where it is, which test, and the result. Figures are in
[TEST_EXECUTION_REPORT.md](TEST_EXECUTION_REPORT.md). **P** passed · **PL** passed with a limit that is named · **NE** not executed · **NI** not implemented. Results with a language model come from a simulated
one: **no real local model was used for this release**.

| Requirement | Existing module | Status before | Change | Final place | Test | Result |
|---|---|---|---|---|---|---|
| 3.1–3.6 Idea, questions, BRD and SRS, stories, criteria | `aai/pipeline` | Implemented | None | `aai/pipeline/engine.py`, `aai/pipeline/requirements_package.py`, `aai/pipeline/requirements_check.py` | `test_pipeline.py` | P, simulated model |
| 3.7–3.9 Architecture, database, screens | `aai/engineering`, `aai/pipeline` | Implemented | Composed into one blueprint | `aai/pipeline/blueprints.py` | `test_blueprint_api.py` | P |
| 3.10–3.11 Source code and build | `aai/orchestrator` | Partial | Generators | `aai/generators` | `test_generators.py` | P |
| 3.12–3.15 Tests, security, load | `aai/quality` | Partial | One quality gate | `aai/quality/generated.py` | `test_generators.py`, `test_loadtest.py` | P |
| 3.16–3.18 Causes, repair, repeat | `aai/pipeline/recovery.py` | Basic | Record with ten facts | `aai/pipeline/repairs.py` | `test_ui_performance.py`, `test_pipeline.py` | P |
| 3.19–3.21 Package, offline check, manuals | `aai/pipeline/delivery_report.py` | Implemented | Documents of generated applications | `aai/generators/extras.py` | `test_generators.py`, `test_autopilot.py` | P |
| 3.22, 15 Support with code, logs, lines | `aai/support` | Basic | Engineering mode | `aai/support/engineering.py` | `test_support_engineering.py` | P |
| 4 Providers, discovery, routes, fallback | `aai/llm` | Implemented | None | `aai/llm/gateway.py`, `aai/llm/manager.py` | `test_gateway.py`, `test_llm_manager.py` | P, servers simulated |
| 4 One model in memory | none | Missing | Unloading | `aai/llm/adapters.py` | `test_model_memory.py` | PL: Ollama only, simulated |
| 4 No internet at runtime | `aai/harness/policy.py` | Implemented | None | same | `test_harness.py` | P |
| 5 Twelve agents and orchestrator | `aai/agents` | Implemented | Mapped, document from the program | `aai/agents/catalog.py`, `tools/agent_document.py` | `test_documents.py`, `test_orchestrator.py` | P |
| 6 Automatic lifecycle, pause, resume, rollback | `aai/pipeline/full_auto.py` | Implemented | Generators inside it | `aai/pipeline/generation.py` | `test_autopilot.py` | P, simulated model |
| 6 A person approves production | `aai/approvals` | Implemented | None | same | `test_enterprise_core.py`, `test_autopilot.py` | P |
| 7 Blueprint, schema, versions, comparison, impact | rules, data model, workflow | Partial | New | `aai/engineering/blueprint.py`, `aai/engineering/blueprint_schema.json` | `test_blueprint.py`, `test_blueprint_api.py` | P |
| 7 Suggestions and approved requirements apart | `aai/pipeline` | Partial | Origin and status | `aai/engineering/blueprint.py` | `test_blueprint.py` | P |
| 8 Selection, reasons, checks, confirmation | `aai/pipeline` | Partial | Twelve fields | `aai/generators/stacks.py` | `test_blueprint_api.py`, `test_generators.py` | P |
| 8 Laravel, Spring Boot, ASP.NET Core; React; PostgreSQL, SQLite | none | Missing | New | `aai/generators` | `test_generators.py` | P |
| 8 Angular, Vue, server pages, SQL Server, MySQL for generated applications | none | Missing | None; shown as not generated | `aai/generators/stacks.py` | `test_generators.py` (refused) | **NI** |
| 9A Workflows | `aai/engineering/workflow.py` | Partial | In every generated application | `aai/generators` | `test_generators.py`, `test_workflow_engine.py` | P |
| 9B Authorization | `aai/engineering` | Partial | Same | `aai/generators` | `test_generators.py` | P |
| 9C Rules | `aai/engineering/rules.py` | Implemented | PHP and C# | `aai/generators` | `test_rules_engine.py`, `test_generators.py` | P |
| 9D Dependent lists | none | Basic | Same | `aai/generators/conformance.py` | `test_generators.py` | P |
| 9E Tables, saved views, export | none | Basic | Same | `aai/generators/react` | `test_generators.py` | P; very large tables not measured |
| 9F Companies, notices, reports, import, file versions, languages | none | Partial | Same | `aai/generators` | `test_generators.py` | P |
| 9F Multi-tenancy (optional) | none | Missing | None | | | **NI** |
| 10 Visual designer | none | Missing | New | `aai/web/static/designer*.js`, `aai/engineering/blueprint_edit.py`, `screen_layout.py`, `form_review.py`, `aai/generators/preview` | `test_ui_designer.py`, `test_blueprint_edit.py`, `test_ui_preview.py`, `test_form_review.py` | P |
| 11 Incremental, conflicts, checkpoints | `aai/workspace` | Partial | Checksums | `aai/generators/output.py` | `test_generators.py` | P |
| 12 Playwright | `aai/quality/system_test.py` | Basic | Tests in each application | `aai/generators/react/e2e/app.spec.ts` | quality gate | P; no video |
| 12 JMeter: load, stress, spike | `aai/integrations/loadtest.py` | Basic | Plans, graphs, history | `aai/quality/performance.py` | `test_ui_performance.py`, `test_loadtest.py` | P |
| 12 JMeter: endurance for half an hour | same | Basic | Plan | same | by hand | PL: 30 seconds only |
| 13 Files, programs, network, time | `aai/harness/policy.py` | Implemented | None | same | `test_harness.py` | P; the network barrier is not a firewall |
| 13 Memory and processors | none | Missing | New | `aai/limits.py` | `test_limits.py` | P |
| 13 Sandbox of the operating system | none | Missing | None; own Windows account recommended | `docs/SECURITY_GUIDE.md` | | **NI** |
| 13 MCP gateway | none | Missing | New | `aai/integrations/gateway.py`, `aai/web/routes_gateway.py` | `test_mcp_gateway.py` | P; external programs not tried |
| 13 Record of actions | task events | Partial | One table | `aai/harness/action_log.py` | `test_mcp_gateway.py` | P |
| 14 Packages, manifest, checksums, look-up, licences, signature | `aai/harness/runtime_bundle.py` | Partial | Packages of applications | `aai/harness/app_packages.py`, `aai/security/ed25519.py` | `test_app_packages.py`, `test_runtime_bundle.py` | P; downloads of PHP, Composer and .NET from their publishers simulated |
| 14 PostgreSQL, browsers, models in the package | detection | Partial | Documented | `docs/OFFLINE_DEPLOYMENT.md` | | **NI**, by hand |
| 16 Dashboard and pages | `aai/web/static/command_centre.js` | Implemented | Load test, record of actions, packages | `aai/web/static` | `test_ui_browser.py`, `tools/ui_check.py` | P |
| 17 Nine combinations | none | Missing | New | `aai/generators/references.py` | `test_generators.py` | P |
| 18 Installer kept | `installer` | Implemented | `new-key` and two help lines | `installer/scripts/RUNTIME_MANAGER.cmd` | `tools/installer_check.py` | P; Windows 10 and 11 themselves NE |
| 19 Structure and layers | `aai` | Implemented | Kept | [ENTERPRISE_ARCHITECTURE.md](ENTERPRISE_ARCHITECTURE.md) | `test_architecture.py` | P |
| 21 Backup, recovery, migrations | `aai/backup.py`, `aai/storage/db.py` | Implemented | Migration 24 | same | `tools/installer_check.py`, `test_orchestrator.py` | P |

## Release gates

| Gate | State |
|---|---|
| Critical requirements traceable; workflow, authorization, data and functional checks pass | Met |
| No known critical regression; no open critical or high security finding | Met, within what was tested |
| Reproducible build | Met for generated code: the same blueprint gives the same bytes. Installer ZIPs hold dates and are not identical |
| Restoring a backup shown | Met (installer check) |
| Offline installation shown | Met on Linux without a network; on Windows with the packages that are inside the installer |
| Manuals | Met |
| A real local model on a 16 GB Windows computer | **Not met.** It needs your computer |

## The 25 documents

1 and 2 [architecture and diagrams](ENTERPRISE_ARCHITECTURE.md) · 3 modules, same page · 4 [agents](AGENT_SPECIFICATIONS.md) · 5 [blueprint](APPLICATION_BLUEPRINT.md) · 6 [technology](TECHNOLOGY_SELECTION.md) ·
7 [generators](CODE_GENERATORS.md) · 8 [workflows](DATA_MODEL_AND_WORKFLOWS.md) · 9 [authorization](AUTHORIZATION.md) · 10 [rules](BUSINESS_RULES_ENGINE.md) · 11 and 13 [QA and Playwright](QA_AND_AUTOMATION.md) ·
12 [JMeter](PERFORMANCE_TESTING.md) · 14 [offline packages](OFFLINE_DEPENDENCIES.md) · 15 [Windows installation](INSTALLATION_GUIDE.md) · 16 [offline deployment](OFFLINE_DEPLOYMENT.md) · 17 [administrator](ADMIN_MANUAL.md) ·
18 [user](USER_MANUAL.md) · 19 [developer](DEVELOPER_GUIDE.md) · 20 [security](SECURITY_GUIDE.md) · 21 [troubleshooting](TROUBLESHOOTING.md) · 22 [upgrade and recovery](UPGRADE_AND_RECOVERY.md) ·
23 [release notes](RELEASE_NOTES_V2.0.0.md) · 24 this page · 25 [test report](TEST_EXECUTION_REPORT.md)
