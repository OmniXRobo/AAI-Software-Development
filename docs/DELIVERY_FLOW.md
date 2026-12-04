# Delivery flow: from a spoken requirement to production support

This is the flow the product owner described on 2026-12-04, and how AAI Software Factory implements it. Each step
says what the user does, what AAI does, and how far it is verified. The traceability rows are in
[TRACEABILITY_MATRIX.md](TRACEABILITY_MATRIX.md), Part C.

AI videos for the user manual were explicitly deferred and are not part of this version.

## The pipeline (Delivery Pipeline page)

| # | Stage | Who acts | What happens |
|---|---|---|---|
| 1 | Requirements | User (voice or text), requirements agent | The request (spoken in English or Arabic, or typed) becomes `docs/aai/REQUIREMENTS.md`. |
| 2 | Approve the requirements | Business analyst | Approval is bound to the SHA-256 of the document; a later change invalidates it. |
| 3 | Epics, features and user stories | Requirements agent | `docs/aai/user_stories.json`: every story has an epic, a feature, "as a / I want / so that" and acceptance criteria. Validation tells a small model exactly what to fix. |
| 4 | Approve the stories | Business analyst | |
| 5 | Create them in TFS | AAI (no model) | Epic → Feature → User Story, each linked to its parent (Hierarchy links), acceptance criteria in the TFS field. Ids are recorded; a retry never creates duplicates. |
| 6a | Test plan, test cases and test data | Test design agent, **in parallel with 6b** | `docs/aai/test_cases.json` (steps, expected results, test data, type). Every story must have a test case. |
| 6a | Approve, create in TFS | QA lead, AAI | Test cases with "Tested By" links; a test plan with a suite per feature and a requirement-based suite per story. |
| 6b | Screen mock-ups | UI/UX agent, **in parallel with 6a** | One self-contained HTML mock-up per screen (`docs/aai/mockups/<screen>.html`) in the organisation's theme (Settings → `design`: organisation, colours, font, logo, style notes). Scripts, external resources and event handlers are refused, so a mock-up is safe to preview. |
| 6b | Approve the design, or ask for a redesign | UI/UX designer or product owner | Not happy: type or speak the change, and/or upload your own mock-up images (PNG, JPEG, WebP, GIF; up to 5). The UI/UX agent redesigns and the design comes back for review. Uploaded images are described to the agent only when a vision-capable local model is configured; otherwise AAI says so and the agent works from the text. |
| 7 | Technology | Developer | Choose .NET, Java, PHP, Node.js, Python or a custom stack. Then a detail form for that technology: framework, version, data access, build tool; and for every technology: architecture, coding style, database (SQL Server, Oracle, PostgreSQL, MySQL, IBM DB2, SQLite), integrations (REST/OpenAPI, SOAP, Red Hat Fuse / Camel, ActiveMQ / JMS, Kafka, transactional outbox, file exchange), sign-in, test types. The developer can paste the APIs to integrate (URLs, OpenAPI/WSDL locations, queue names) and anything else. |
| 8 | Build the application | Development agent | Reads the requirements, approved stories, test cases, test data and mock-ups; writes a task plan (`docs/aai/dev_plan.json`) and ticks it off; writes the code; runs the chosen build and test commands and fixes until they pass. The stage succeeds only when the commands really pass. Pages get `data-help-id` so F1 opens the right manual section. |
| 9 | Code review, security scan | Review agent, AAI | Critical and high security findings send the work back to development with the findings. |
| 10 | Approve deployment to the test server | Release manager | The agent says it is done; nothing is deployed without this approval. |
| 11 | Deploy to test, system tests, performance | AAI, test agent | Python Playwright scripts in `tests/e2e/` (functional, end-to-end UI, security cases), screenshots in `docs/aai/screenshots/`, API tests, then the load test. Failures go back to development with the details (up to 3 cycles, then a human decides). |
| 12 | Manual testing, product owner demo | Testers, product owner | The product owner accepts or raises a change request in words or by voice. A change request goes to impact analysis, the developer approves it, and the cycle runs again. |
| 13 | User manual | Documentation agent, AAI | `docs/aai/USER_MANUAL.md` is published as an offline help site (`help/index.html`, one anchor per screen) with an F1 script for the application's pages (`help/f1-help.js`) and a PDF (`help/USER_MANUAL.pdf`). |
| 14 | Approve production, deploy, support | Release manager, AAI | Production deployment always needs approval. The support assistant answers from the approved documentation, now including the user manual. |

## The two-pane view

The pipeline page shows the stages with their state on one side, and "Progress, screens and manual" on the other:
the development plan with ticks (✔ done, ▶ in progress, ○ to do), the mock-ups previewed in a sandboxed frame,
screenshots taken by the end-to-end tests, and links to the help site and PDF once they exist.

## Adding F1 help to the application

The development agent is told to do this; for an existing application:

```html
<body data-help-id="trip-create">
  ...
  <script src="help/f1-help.js" data-help-base="help/index.html"></script>
</body>
```

F1 opens the manual at the section of the focused element's `data-help-id`, or of the page.

## What is verified, and what is not

- Verified here with the scripted model double: the whole stage order, parallel design and test tracks, artifact
  validation, the design redesign loop with image uploads, technology details, failed reviews/tests/security scans
  going back to development, change requests, manual publishing with a real Chromium PDF, the screens API and the
  mock-up preview security headers. The pipeline page was checked in a real browser.
- TFS is verified against a REST test double that checks the parent/child links, not against a real TFS server.
- Not verified: a run with a real local model (quality of stories, mock-ups, code and manuals), a real test server,
  and applications of 300 to 700 pages. These need the target PC or server and are listed as awaiting external
  verification.
