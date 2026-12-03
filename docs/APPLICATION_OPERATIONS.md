# Production chatbot and application operations agents

Status: implemented and tested on the Linux build host (2026-12-03): the chatbot tools against the real support
assistant with a scripted model; business functions against an HTTP test double and real commands. Not yet run
on Windows 11 or against a real delivered application.

## Production Chatbot Agent

Looks after the support assistant of a delivered application (the assistant itself answers only from the
project's approved documentation). Always available. Tools:

| Tool | What it does |
|---|---|
| `support_search_docs` | Searches the approved documentation (staff or public set) |
| `support_unanswered` | Recent user questions the assistant could not answer |
| `support_tickets`, `support_create_ticket` | Lists and opens support tickets (a ticket can become a change request) |
| `support_draft_guide` | Writes a draft guide to `docs/support_drafts/`. Drafts are **not** used by the assistant; a person reviews a draft and moves it to `docs/support/` to publish it |

## AI Application Operations Agent and business functions

The agent may run only the operations an administrator or technical lead registered for the project, on the
Integration Manager page under **Business functions**. Available once one function is registered.

```json
{"name": "resend_monthly_report", "description": "Re-send the monthly fleet report", "risk": "change",
 "kind": "http", "connection": "fleet-app", "method": "POST", "path": "/api/reports/monthly/{month}/resend",
 "auth": "bearer", "params": {"month": {"type": "string", "pattern": "2[0-9]{3}-[01][0-9]", "required": true}}}
```

- **kind `http`**: the base URL comes from a `web_app` or `deploy_target` connection; `auth` uses that
  connection's stored secret (`bearer`, or `basic` with its user name). Parameters fill the path (URL-encoded) and
  the query (GET/DELETE) or JSON body.
- **kind `command`**: an argv list run in the project workspace without a shell; a parameter must be a whole
  argument (`"{area}"`) and can never be the program.
- Parameters are checked against `type`, `pattern`, `enum` and `max_length`; unknown or missing parameters are
  refused.
- **`risk: read`** (GET only) runs directly. **`risk: change`** first creates an approval (stage `operations`,
  approvers: product owner, technical lead or release manager). It runs only when called again with that approval
  number, only with exactly the approved parameters, only after someone other than the requester approved, and
  only once.
- Every call is recorded (recent calls on the panel) and audited; output is redacted.
