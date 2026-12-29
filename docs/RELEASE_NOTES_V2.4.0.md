# AAI Software Factory 2.4.0 (code patch-050)

Claude can look at a project without screenshots. It contains everything of [2.3.0](RELEASE_NOTES_V2.3.0.md).

## Share with Claude

AAI answers only on its own computer, so Claude cannot call it. Now AAI sends instead. On the page **Connections > Share with Claude** you switch sharing on for one project, and AAI keeps a copy of it in a private GitHub repository of yours.

* **What is in it:** delivery steps, every task with what happened in it, errors, times, approvals, decisions, rules, defects, conversations with agents, documents, screens and generated code. `history/problems.json` lists what failed or is blocked.
* **Always up to date:** changes are sent every 10 minutes, or 5, 30 or 60. When nothing changed, nothing is sent.
* **Safe by default:** off until you switch it on; only the project you choose; only a repository that is private at that moment; passwords and keys that AAI recognises are replaced; data, Office and PDF files stay here.
* **One direction:** nobody reaches your computer through it, and nothing written on GitHub comes back into AAI.
* **Without internet:** "Save as one file" gives the same content as a ZIP.

## What was tested

Sending, changes, removals, two projects in one repository, a public repository, wrong and missing keys, no internet and switching off, against a stand-in for GitHub. The page in a real browser, in English and Arabic. Not tested: a real private repository.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
