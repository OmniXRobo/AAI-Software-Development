# Management, quality, enterprise and platform modules (V1.0 completion)

This guide covers the modules added to complete V1.0. Each section names the menu entry, who can use it, and what
it does and does not do. Statuses and evidence are in [TRACEABILITY_MATRIX.md](TRACEABILITY_MATRIX.md).

## Management AI Command Center (Management → Command Center)

Permission `management.view` (product owner, project manager, technical lead, release manager, QA lead,
administrator). Ask questions in English or Arabic, typed or spoken: "Which project has the most blockers?",
"What is waiting for my approval?", "How is the Transport project doing?". Known questions are answered from the
database (tasks, approvals, blockers, defects, security findings, tests, deployments, model health) with links to
the records. Other questions go to the local model with those facts only; when no model is running the answer says
so. Answers cover only the projects the user can see. History is kept per user.

## Agent Performance Scorecard (Management → Scorecard)

Measured per agent and per project from recorded tasks: completed, failed, first-time success, retries, verification
passes, review verdicts, average duration, tokens, tests run. No value is estimated. Recommendations (for example
"use a stronger model for this agent") come from those measures only.

## Reports (Quality → Reports)

Kinds: management, project status, scorecard, security, defects, tests, map. Formats: HTML, PDF (rendered by the
installed Edge or Chromium), CSV (UTF-8 with BOM for Excel), Excel (right-to-left sheets for Arabic, bar charts).
Languages: English, Arabic, or both. Schedules (daily, weekly or monthly at a set time) can e-mail the
report to AAI users who have `management.view` and access to every project in the report. Files are kept for
`reports.keep_days` and checked against their SHA-256 when downloaded. Settings: `reports.organization`,
`reports.logo` (PDF and HTML), `reports.footer`.

## Security Testing (Quality → Security Testing)

Scans the project workspace with built-in rules (SQL injection by concatenation, hard-coded secrets, weak hashing,
disabled TLS checks, command injection, unsafe deserialisation and others, each with its CWE), plus bandit
(Python), semgrep (with local `.semgrep` rules only) and `dotnet list package --vulnerable` when those tools are
installed. Findings keep their triage decision across scans (by fingerprint) and are marked fixed when they
disappear. Triage (accepted risk, false positive) needs `security.triage` and a reason. A finding can become a
defect.

## Defects (Quality → Defects)

Register with severity, source, steps and status flow (open → in progress → fixed → verified → closed, or
rejected). "Fixed" is set only from the fix task's real result and "verified" only by a person. "Create fix task" queues the Debugging and Self-Healing agent with the defect details; when that task
succeeds and its verification passes, the defect moves to fixed. Agents can log and list defects with the
`defect_log` and `defect_list` tools.

## Testing, Performance Testing, Deployments

Read views over recorded test runs, load-test results and deployments per project, with links to the evidence.
They show only what was executed.

## Source Control (Delivery → Source Control)

For the project workspace (Git): status, branches, history, remotes, diffs, commit, create and switch branch,
revert. Branches `main`, `master`, `develop` and `release/*` are protected: changes reach them only through a merge
request, which creates an approval bound to the exact commit; the merge runs after approval and is aborted and
reported on conflict. Push uses the remote's own credentials (Git credential manager). Nothing runs while an agent
task is writing in the workspace.

## CI/CD (Delivery → CI/CD)

Jenkins, TFS / Azure DevOps Server builds and TeamCity connections: list allowed jobs, trigger a build (when the
connection allows it), read status and logs.

## Enterprise Application Catalogue (Delivery → Applications)

One record per application (owner, department, technology, databases, environments, criticality, status), synced
from projects, with measured fields (screens, business rules, data matrix fields, open defects) and dependencies
between applications. A dependency marked verified needs evidence (a document, an interface contract, a test).

## Enterprise Knowledge Graph (Delivery → Knowledge Graph)

Built from the code index, business rules, data matrix and catalogue: files, symbols, screens, fields, rules and
applications, with edges. Verified edges (from parsed code and records) are solid; inferred edges are dashed.
Search a node, open its neighbourhood, and ask for the impact of a change. Agents use the same analysis through the
`graph_impact` tool.

## Enterprise sign-in

Settings `auth.ldap` (Active Directory or LDAP, TLS required, service account password stored with
`aai secret-set auth.ldap.bind_password`) and `auth.oidc` (Keycloak, AD FS, any OpenID Connect provider, with PKCE;
client secret stored with `aai secret-set auth.oidc.client_secret`). Directory groups map to AAI roles and projects;
a user with no mapped group cannot sign in. Local accounts keep working. See [SECURITY_REPORT.md](SECURITY_REPORT.md).

## Offline Maps and GIS (Quality → Maps)

Import GeoJSON layers (points, lines, polygons; WGS84; up to 25 MB) and raster MBTiles base maps (up to 2 GB). Every
layer needs a source and licence attribution, shown on the map. Nothing is fetched from the internet. Trip features
change status only through recorded events (planned → approved → in progress → arrived, or cancelled), with who and
when; AAI never invents positions.

## Patch and Version Management (Administration → Versions)

Patches are files named `AAI_Software_Factory_Patch_NNN.zip`, numbered in order, with a published SHA-256. Upload
verifies the checksum, every file's checksum, the allowed folders (`aai/`, `installer/scripts/`, `docs/`), the version
range and that the Python files compile. Apply and roll back with AAI stopped:

```bat
runtime\venv\Scripts\python.exe -m aai --home home stop
runtime\venv\Scripts\python.exe -m aai --home home patch apply 1
runtime\venv\Scripts\python.exe -m aai --home home launch
```

Apply takes a data backup and a backup of every replaced file; `patch rollback 1` restores them.

## Transport demonstration and acceptance test

See [TRANSPORT_DEMO.md](TRANSPORT_DEMO.md) and [WINDOWS_ACCEPTANCE_TEST.md](WINDOWS_ACCEPTANCE_TEST.md).
