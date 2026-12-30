# Security guide

Results of scans and the list of controls: [SECURITY_REPORT.md](SECURITY_REPORT.md). Access rights: [AUTHORIZATION.md](AUTHORIZATION.md).

## 1. What needs a person

Production release, changes to databases outside development and test, deletion of user data, secrets, connections to other systems, network access beyond the
permitted hosts, roles and security settings, and going back to an older backup. Full Auto Mode does not change this. A person who started a delivery cannot approve its
production release.

## 2. What an agent may do

Every action goes through one tool registry and one policy (`aai/harness/policy.py`):

* Files: only in the folder of the project; no absolute paths, no `..`, no links that lead out, nothing in `.git`.
* Programs: only from the list in Settings (`harness.allowed_executables`), started without a shell, with a time limit.
* Memory and processors: `command_memory_mb` and `command_processors`. 0 means three quarters of the memory and all processors but one. Windows refuses memory beyond the
  limit; on Linux AAI ends the command. Commands run with lower priority.
* Network: proxy variables lead to a closed address and package managers work offline. **This is a barrier, not a wall**: a program that ignores the variables can
  still open a connection. For untrusted code run AAI under its own Windows account with a firewall rule, or in a virtual machine.
* Secrets: never in the text for a model; removed from output and records.
* Before changes there is a checkpoint, so every change can be undone.

There is no sandbox of the operating system. AAI limits what is started, not what a permitted program does inside its own rights.

## 3. The record of actions

Page **Audit**, card **Executed actions**; API `GET /api/actions`. Each line has the agent, person or connected program, the action, the command, the project, changed files, the result,
the time and the approval. Refused requests are there too. The separate audit log is a chain of checksums: `aai verify-audit` finds later changes.

## 4. Connecting programs through MCP

An editor or another program can use AAI's tools for one project. Page **Integration**, card for connected programs: name, level and end date (at most 90 days).

| Level | Permits |
|---|---|
| read | List, read and search files, impact, differences, approved models |
| write | Also change files |
| run | Also start permitted programs |

The address is `/mcp` on AAI's address, with the token that is shown once. The gateway is not the security boundary: the same policy applies as for agents.
Files for keys and passwords are refused. Nothing on the list can approve, deploy, delete a project or change a setting. "Pause all agents" stops connected programs too. It supports
[MCP revision 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/changelog) and the older ones that begin with `initialize`.

## 5. Share with Claude

This is the only part of AAI that sends project content to the internet by itself. It is off until a person with the permission for connections (`integrations.manage`) switches it on for one project.

* It calls only `https://api.github.com`, for the one repository that was named. Before every send, and again before the commit, GitHub is asked whether the repository is private. A public one gets nothing.
* The key is kept in the secret store, never shown again, never in a message or the audit log, and used only for the repository it was given for. Switching off deletes it.
* Not sent: other projects, users, connections, support conversations, database contents, files for keys and passwords, CSV, Office and PDF files, and links that lead out of the project folder.
* Stored passwords and everything `aai/security/redaction.py` recognises are replaced. This is a filter, not a guarantee.
* Switching on, switching off, saving the file, each send with changes and each new error are in the audit log.
* To forbid it, block `api.github.com` for AAI's account in the firewall, or do not give anyone the permission.

### Export and import of a project

* Making and downloading the file needs `integrations.manage` for the project. Importing needs `system.control`. Export, download and import are in the audit log.
* The file is not encrypted, and nothing in it is replaced. A password that somebody wrote into a file of the project or a conversation is in it. Accounts, passwords of connections, access keys and tokens of support channels are not.
* An import does not trust the file. Every content is compared with its SHA-256, names that lead out of the project are refused, only known tables and columns are written, and all of it happens in one transaction. A problem leaves nothing behind.
  The checksums find damage. They do not prove who made the file, so import only files that you know.
* Nothing starts by itself afterwards: deliveries and tasks are paused, connections and schedules are off, and "Fully automated" is off. Git settings and hooks are never taken over.
* Records of the audit log keep their time and person, are marked with the checksum of the file, and are chained again on this computer. People without an account here get one that is switched off and cannot be used to sign in.

## 6. Offline packages

Checksums for every file, a signature (Ed25519), and refusal of unsigned packages once you trust a key. [OFFLINE_DEPLOYMENT.md](OFFLINE_DEPLOYMENT.md).

## 7. Generated applications

Default deny on the server; password hashing of the framework; lock after wrong passwords; HttpOnly session cookies; parameterised database access; version check on each
change; change record that cannot be changed through the application. Generated code contains no passwords; the first one comes from an environment variable and is used once. **HTTPS is your part.**

## 8. Hardening checklist

- [ ] AAI runs under its own account without administrator rights.
- [ ] Second factor for administrators and release managers (`security.second_factor_roles`).
- [ ] In a team: HTTPS in front of AAI ([ENTERPRISE_SERVER_MODE.md](ENTERPRISE_SERVER_MODE.md)).
- [ ] `llm.allowed_hosts` lists only your model servers.
- [ ] Firewall blocks AAI's account from the internet.
- [ ] A trusted key for offline packages.
- [ ] Backups on another disk, and one restore tried.
