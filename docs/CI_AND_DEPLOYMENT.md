# CI servers and deployment (CI/CD and Deployment Agents)

Status: implemented and tested on the Linux build host (2026-12-03). Jenkins and TFS builds were tested against
REST test doubles that answer like the real APIs; deployments ran real commands and real health checks against a
local HTTP server. Not yet tested with a real Jenkins, TFS / Azure DevOps Server, IIS, or on Windows 11.

## CI server connection (Integration Manager, kind `ci_server`)

| Field | Jenkins (`type: jenkins`) | TFS / Azure DevOps Server builds (`type: tfs_build`) |
|---|---|---|
| url | `https://jenkins.company.local/` | collection URL, e.g. `https://tfs.company.local/tfs/DefaultCollection` |
| username / Secret | Jenkins user and its API token | Secret = personal access token with *Build (read and execute)* |
| jobs / definitions | The job names agents may use (folders as `folder/job`) | The build definition ids agents may use |
| project | — | TFS project |
| allow_trigger | Off: agents can only read results. On: they may start the listed jobs | same |

**Test** reads the server (Jenkins version node, or the project's build definitions) without starting anything.

## CI/CD Agent tools

`ci_list_jobs` (last result of each allowed job), `ci_trigger_build` (only listed jobs, only with
`allow_trigger`, with parameters; Jenkins CSRF crumbs handled), `ci_build_status`, `ci_build_log` (end of the log,
secrets redacted). Starting a build is audited.

## Deployment Agent tools

Deployment targets are the existing `deploy_target` connections (command run without a shell in the workspace,
then a health check of the target URL).

- `deploy_list_targets`: all targets and their environments.
- `deploy_run`: deploy to a **development, test or UAT** target. Succeeds only when the command exits 0 and the
  health URL answers below HTTP 400. Audited.
- `deploy_health_check`: one read-only health check of any target.

**Production is never deployed by an agent.** `deploy_run` refuses production targets; production deployment runs
only in the delivery pipeline after the release manager approves the exact build.
