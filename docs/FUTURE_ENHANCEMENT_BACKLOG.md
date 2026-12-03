# Future Enhancement Backlog

Ordered roughly by value. Milestone references are from IMPLEMENTATION_PLAN.md.

## Must do before calling V1.0 complete
1. Run and fix the Windows offline install on a clean Windows 10/11 PC (per-user, no admin).
2. Verify the gateway and an end-to-end coding task with a real local model (Ollama + Qwen2.5-Coder 14B/32B);
   record quality and speed in TEST_RESULTS.md.
3. Native-speaker review of Arabic UI strings.

## Enterprise adapters (unlock the 9 remaining unavailable agents)
4. TFS: test plans, test results and two-way sync; NTLM sign-in (work item read/create/comment done).
5. Browser automation: visual comparison, OCR, iframe-aware snapshots (explore/record/replay done).
6. Database connections: SQL Server, DB2, Oracle, PostgreSQL; read-only by default (M9).
7. JMeter load testing (M7), Red Hat Fuse / ActiveMQ (M9), CI server and deployment targets (M9), SMTP (M10).
8. Business function registry and production chatbot runtime (M13).

## Platform
9. OS-level sandbox for agent commands (Windows AppContainer or a dedicated low-privilege account per run).
10. Firewall-level network isolation for agent commands.
11. PostgreSQL storage for team server mode; LDAP/Active Directory sign-in; MFA.
12. Windows service wrapper for 24/7 server mode.
13. Scheduler notifications and calendar-style (cron) schedules (interval scheduling done).
14. Signed patch packages with automatic backup, migration and rollback (M12).
15. Managed start/stop of llama-server/Ollama models; model benchmarking agent with recorded results (M4).

## Product features
16. Development Workspace: chat with agents, file browser, diff accept/reject (M6).
17. Voice Command Center in English and Arabic — reuse SkyGuard `voice/` (M8).
18. PDF reports and e-mail approvals (M10).
19. Compiler-grade code intelligence (Roslyn, JavaParser, PHP-Parser) for exact call graphs and impact.
20. Semantic business-rule conflict detection and rule→code→test traceability.
21. Automatic data-matrix extraction from legacy screens.
22. Offline maps/GIS (M13).
23. Metrics export and log shipping for operations teams.
