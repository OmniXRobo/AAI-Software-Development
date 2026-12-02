# AAI Software Factory — Recommended Enterprise AI Architecture (Version 1.0)

Provided by the product owner on 2026-12-02 as the target architecture. Kept here as a
requirement source. The right-hand column of `docs/ARCHITECTURE.md` §"Layer mapping" shows
which parts the current build implements; `docs/IMPLEMENTATION_STATUS.md` is authoritative
for status.

Proprietary Autonomous Agentic AI Software Development Platform —
Fully Offline | Multi-Agent | Multi-User | Multi-Technology | Enterprise Grade

## 1. Requirements and Application Understanding Layer
English and Arabic voice requirements; text-based requirements; intelligent prompt engineering;
fresh requirements analysis; reverse engineering from existing applications, source code, TFS,
databases, screenshots and documents; legacy application modernization advisory; epics, features
and user stories; acceptance criteria; Business Rules Catalogue; Dynamic Data Matrix; Roles and
Permission Matrix; enterprise architecture; UI/UX design.

## 2. AAI Master Orchestrator — Proprietary Python-Based Agent Harness
Autonomous planning and execution; multi-agent coordination; harness engineering; context
engineering; persistent project memory; enterprise application knowledge; intelligent task
decomposition; parallel agent execution; tool management; dependency analysis; human approval
management; automatic debugging and self-healing; checkpoints and recovery; continuous execution;
resource management; intelligent scheduling.

## 3. Universal Offline LLM Gateway
Models: Qwen Coder, Qwen Reasoning, GLM, DeepSeek, other compatible offline LLMs, future models.
Engines: Ollama, vLLM, llama.cpp, compatible local AI endpoints.
Features: intelligent model routing, model benchmarking, model switching, automatic fallback, GPU
resource management, local embeddings, local vector search, persistent context, no mandatory cloud
AI dependency, no paid cloud token consumption. Changing the LLM must not require rewriting the agents.

## 4. Autonomous Multi-Technology Development Layer
- Java: latest stable and previous versions, supported LTS and legacy; Spring Boot, Spring Framework, Jakarta EE, Maven, Gradle.
- Microsoft .NET: latest stable and previous, LTS and legacy; C#, ASP.NET Core, ASP.NET MVC, .NET Framework, Entity Framework.
- PHP: latest stable and previous; Laravel, Symfony, CodeIgniter, Moodle, Totara, existing custom frameworks.
- Additional: Python, JavaScript, TypeScript, Angular, React, Vue, Node.js, CA Plex (subject to available toolchains), other approved technologies.

All generated source code must be human-readable, independently compilable, debuggable, auditable
and maintainable without AI assistance.

## 5. Enterprise Database and Integration Layer
- Databases: Microsoft SQL Server, IBM DB2, PostgreSQL, MySQL, MariaDB, Oracle where supported.
- Integration: REST, SOAP, Red Hat Fuse, Apache Camel, ActiveMQ, message brokers, ESBs, CA Plex synchronization, database views, stored procedures, scheduled integration jobs, event-based synchronization, data reconciliation.
- Development infrastructure: TFS, Azure DevOps Server, TeamCity, Git, TFVC, approved internal CI/CD, automatic source versioning, automatic build and compilation, automatic test server deployment.

Maintain separate application databases and authoritative data ownership. Support integration
between existing, new and modernized applications.

## 6. Enterprise Business Application Engine
Applications with 2,300+ interconnected screens: complex business rules, dynamic cascading
dropdowns, data matrices, master data management, cross-application dependencies, multiple
databases, multi-level approval workflows, additional authentication codes, role/screen/field/
record/group/location-based access, historical data management, legacy data migration, offline maps
and GIS, PDF and Excel reporting, Arabic and English interfaces.
Example: Origin → Destination → Route → Group → Bus → Eligible Driver. All relationships,
permissions and business rules validated at the backend.

## 7. SkyGuard QA Testing Technology
Reuse and enhance SkyGuard QA Enterprise components: test case generation, Playwright automation,
functional, UI, API, database, integration, business rule, data matrix, permission and regression
testing; cross-application data comparison; screenshot comparison; Arabic and English testing;
security testing, vulnerability scanning, fuzz testing; performance and load testing; automatic TFS
defect creation, defect correction and retesting; PDF test reports. Every testable web component
must have a stable, unique identifier for Playwright.

## 8. Enterprise Security and Quality Gates
Secure authentication; Keycloak integration; role-based and data-level authorization; project
isolation; agent sandboxing; prompt injection protection; source-code security scanning; dependency
vulnerability scanning; static and dynamic security testing; secret management; audit logs;
independent code review; human code maintainability verification; SBOM; backup and rollback
verification; business continuity protection. All mandatory gates must pass before production release.

## 9. Human Release Approval
Requirements, architecture, technology, modernization, business rule, user acceptance, security
acceptance and production release approvals. Fully Automatic and Semi-Automatic modes. Production
deployment always requires authorized human approval.

## 10. Enterprise Production Applications
Develop, deploy, maintain and support approved applications: modifications, defect correction, new
applications, integration applications, legacy modernization (20+ year old apps, large historical
databases), transport, driver, fleet, maintenance, supply, spare parts, warehouse, procurement, offline
maps, dashboards, reporting. Include embedded offline AI chatbot, English/Arabic voice commands, AI
Application Operations Agent, contextual help, automatic user manuals, production support, support
tickets, continuous improvement, controlled production updates.

## 11. AAI Enterprise Management Dashboard
Enterprise Dashboard, Live AI Agent Workflow, Project Management, Requirements, Business Rules, Data
Matrix, Reverse Engineering, Modernization, Development Workspace, Technology Manager, Database
Manager, Integration Manager, TFS / TeamCity / Azure DevOps configuration, Automated / Security /
Performance Testing, Reports, Offline Maps, Voice Command Center, Local LLM Manager, GPU Control
Center, User Management, Roles and Permissions, Approval Management, Email Configuration, Scheduler,
Service Management, System Health, Audit Logs, Backup and Restore, Version Management, Settings.
Display actual agent activity, progress, errors, completed and pending tasks and required approvals.

## 12. Infrastructure and Installation
- Initial: local development PC, complete offline installation, automatic prerequisite detection and configuration, application-local runtime, desktop shortcut, Edge and Chrome, intelligent service startup/shutdown, scheduled background execution, no elevated privileges.
- Future: central application server, dedicated NVIDIA GPU servers, multiple local LLMs, multiple workers, centralized knowledge, ~200 registered employees, ~80 concurrent browser users, multiple teams and projects, 24/7 agent execution, internal browser access.

## 13. Final Initial Delivery
AAI Software Factory 1.0 — `AAI_Software_Factory_V1.0_Master_Installer.zip`, one complete standalone
offline master installer, not a patch. Numbered patches only after V1.0 is installed and tested.

## 14. Objective
A proprietary, fully offline, enterprise autonomous AI software development platform targeting the
experience of Claude Code, Codex and Cursor, covering the full lifecycle from requirements to
production support; scalable, secure, modular, maintainable, LLM-interchangeable. All capabilities
validated by implementation and testing; anything unavailable or unverified clearly documented.
