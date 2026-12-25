# Mandatory improvements: audit, plan and result (1.5.0)

Asked on 24 December 2026: a premium interface on every screen, a sign-in that lasts, Full Auto Mode, and a delivery that reaches its end.

## What the audit found

| Subject | Finding | Cause in the code |
|---|---|---|
| Sign-in | A person was signed out 8 hours after signing in, also while working | The end of a session was fixed at the sign-in |
| Sign-in | The page was lost when a session ended | Every refused request led to the sign-in screen |
| Approvals | The fully automated mode still waited | Data model, workflows and rules had to be written and approved by a person |
| Stops | One failed step stopped the whole delivery | A step was tried twice in the same way, and everything waited for the first open step |
| Stops | A PC without a test server never got past "Deploy to test" | A deployment target had to be set up by hand |
| End | "Completed" did not say what was proven | There was no check at the end |
| Screens | Ten coloured boxes on the dashboard; progress of a delivery only on its own page | Pages grew one at a time |
| Screens | The workspace showed one file at a time; Git, problems and traceability were elsewhere | As above |

## What was built

| Subject | Result | Modules | Tests |
|---|---|---|---|
| Sign-in | A session is renewed while it is used. "Stay signed in on this device" lasts 30 days from the last use and at most 90. The token is replaced every day; a copied old token ends the session. When a session ends, the password is asked on top of the page and nothing is lost. People see and end their sessions | `aai/security/sessions.py`, `auth.py`, `web/static/session.js`, `account.js` | `test_sessions.py`, `test_ui_session.py` |
| Full Auto | A failed step is tried again, then from a new start with the reason, then with another model. What still fails is set aside with its reason, and everything independent goes on. AAI looks again every ten minutes | `aai/pipeline/full_auto.py`, `llm/gateway.py` | `test_autopilot.py` |
| Full Auto | Agents write data model, workflows and rules; this PC can be the test server | `full_auto.py`, `integrations/local_deploy.py` | `test_autopilot.py` |
| End | Twelve checks with evidence; six verdicts; an installation package with SHA-256 | `aai/pipeline/delivery_report.py` | `test_autopilot.py` |
| Control | Pause, Resume, Cancel; progress, retries, recovery history, estimate from measured times only | `pipeline/engine.py`, `web/static/delivery.js` | `test_autopilot.py`, `test_ui_browser.py` |
| Dashboard | Command centre: deliveries, what waits for a person, agents at work, quality, health, 14-day trend | `aai/management/overview.py`, `web/static/command_centre.js` | `test_ui_browser.py` |
| Workspace | Folders, several open files, assistant, agents, structure, run and tests, problems, terminal, changes, Git, traceability | `aai/workspace/diagnostics.py`, `web/static/workspace.js`, `workspace_panels.js` | `test_workspace_diagnostics.py`, `test_ui_browser.py` |
| Every screen | One set of colours, sizes and parts; dark menu, flat panels, one strip for key figures, tabs, dense tables | `web/static/app.css` | `tools/ui_check.py` |

## Rules that stay

* A person approves the production release. The person who started a delivery cannot be that person, unless an administrator changes the setting.
* A failed build, test, review or security scan is never overridden. Nothing goes to production with one.
* Every automatic approval and every recovery step is in the audit log, with the name of the person who allowed the mode.
* A percentage of 100 needs every step finished. "Completed" needs every check done; otherwise the report says what is missing.
