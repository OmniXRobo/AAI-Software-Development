# Agent refactoring plan

## Decision

AAI has 53 agents. The master prompt names 20 specialist groups. The 53 stay **callable**, because saved tasks, schedules,
stand-ups, model routes and administrators' settings use their names. Each one gets exactly one group, one owner of each duty,
and a contract that AAI enforces. No agent is added.

| Group | Lead agent | Also in the group |
|---|---|---|
| Business Analysis | Business Requirements | Reverse Engineering, Legacy Application Discovery |
| Requirements Engineering | Product Planning | Change Request and Impact Analysis |
| Solution Architecture | Enterprise Architecture | Technology Selection, Technology Compatibility, Modernization Advisory, Cross-Application Dependency |
| UI/UX Design | UI/UX Design | |
| Database and Data Modelling | Data Matrix and Lookup | Database Development, Data Migration |
| Business Rules | Business Rules Discovery | Business Rules Validation |
| Workflow and Process | Email and Approval | |
| Backend Development | Backend Development | Autonomous Coding, Report Generation |
| Frontend Development | Frontend Development | Offline Map and GIS |
| API and Integration | Enterprise Integration | Data Synchronization, API Testing, Integration Testing, Messaging Integration Testing |
| Code Review | Code Review | Enterprise Quality Assurance |
| Refactoring | Senior Technical Recovery | |
| Debugging | Debugging and Self-Healing | Build and Compilation |
| Security | Security Testing | Enterprise Authorization |
| Testing and QA | Test Case Generation | Database Testing, Data Reconciliation, Regression Testing |
| Automation Testing | Playwright Automation | |
| Performance Engineering | Performance and Load Testing | Model Benchmarking |
| DevOps and Deployment | Deployment | CI/CD, Prerequisite and Dependency, Agent Health and Recovery |
| Documentation | Documentation | Production Support, Production Chatbot, AI Application Operations |
| Project Management | Master Orchestrator | Sprint Planning, AI Scrum Master, TFS Management |

## Contract of every agent

Identity, group, responsibility, inputs, deliverables, permissions (from its tools), approval rule, retry rule, whom it may
call, and how it reports. The contract is shown on the Agents page and returned by `/api/agents`.

## Rules that AAI enforces

1. Only orchestrators delegate, at most 3 levels deep, 25 sub-tasks for each task and 60 for each piece of work. Never to an
   orchestrator.
2. A sub-task can name other sub-tasks it depends on.
3. A task receives the summary, changed files and decisions of the tasks it depends on.
4. An agent whose deliverable is a file fails without a file. A coding agent may finish without a change only when its checks pass.
5. Retries are bounded, and a repeated failure goes to another strategy (exists).

Limits 1 are settings (`harness.delegation`).
