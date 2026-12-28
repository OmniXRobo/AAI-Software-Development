# Delivery flow: from a spoken requirement to production support

This is the flow the product owner described on 2026-12-04, and how AAI Software Development implements it. Each step
says what the user does, what AAI does, and how far it is verified. The traceability rows are in
[TRACEABILITY_MATRIX.md](TRACEABILITY_MATRIX.md), Part C.

The user manual is written in English and Arabic and comes with a narrated video in each language.

## The pipeline (Delivery Pipeline page)

| # | Stage | Who acts | What happens |
|---|---|---|---|
| 1 | Requirements | User (voice or text), requirements agent | The request (spoken in English or Arabic, or typed) becomes `docs/aai/REQUIREMENTS.md`. |
| 2 | Approve the requirements | Business analyst | Approval is bound to the SHA-256 of the document; a later change invalidates it. |
| 3 | Epics, features and user stories | Requirements agent | `docs/aai/user_stories.json`: every story has an epic, a feature, "as a / I want / so that" and acceptance criteria. The model first lists short criteria; AAI then asks for the detail of one story at a time, so each criterion is an item (`AC 01`, `AC 02` ...) with a title and a full description (starting situation, action, exact result, what is refused). A description that is missing, too short, repeated or only repeats the title is sent back; stories still open after 3 tries fail the row by name, and Retry continues with only those. |
| 4 | Approve the stories | Business analyst | |
| 5 | Create them in TFS | AAI (no model) | Epic → Feature → User Story, each linked to its parent (Hierarchy links), then each acceptance criterion as a child item of its story when the project has an "Acceptance Criteria" work item type (found by name; `criteria_type` on the TFS connection names another type, `none` turns it off). The story's own Acceptance Criteria field lists them as well, and is the only place when there is no such type (the row says so). Ids are recorded; a retry never creates duplicates. |
| 6a | Test plan, test cases and test data | Test design agent, **in parallel with 6b** | `docs/aai/test_cases.json` (steps, expected results, test data, type). Every test case names the acceptance criterion it checks (`criterion_id`), and every criterion must have a test case. |
| 6a | Approve, create in TFS | QA lead, AAI | Test cases with a "Tested By" link to their acceptance criterion (to the story when TFS has no item for it); a test plan with a suite per feature and a requirement-based suite per story. |
| 6b | Screen mock-ups | UI/UX agent, **in parallel with 6a** | One self-contained HTML mock-up per screen (`docs/aai/mockups/<screen>.html`) in the organisation's theme (Settings → `design`: organisation, colours, font, logo, style notes). Scripts, external resources and event handlers are refused, so a mock-up is safe to preview. The model describes one screen at a time and AAI writes an English page, an Arabic page (`<screen>-ar.html`) and the design document from it. |
| 6b | Approve the design, or ask for a redesign | UI/UX designer or product owner | Not happy: type or speak the change, and/or upload your own mock-up images (PNG, JPEG, WebP, GIF; up to 5). The UI/UX agent redesigns and the design comes back for review. Uploaded images are described to the agent only when a vision-capable local model is configured; otherwise AAI says so and the agent works from the text. |
| 7 | Technology | Developer | Choose .NET, Java, PHP, Node.js, Python or a custom stack. Then a detail form for that technology: framework, version, data access, build tool; and for every technology: architecture, coding style, database (SQL Server, Oracle, PostgreSQL, MySQL, IBM DB2, SQLite), integrations (REST/OpenAPI, SOAP, Red Hat Fuse / Camel, ActiveMQ / JMS, Kafka, transactional outbox, file exchange), sign-in, test types. The developer can paste the APIs to integrate (URLs, OpenAPI/WSDL locations, queue names) and anything else. |
| 7b | Rules, data model and workflows | Analyst, technical lead | Waits while there are unapproved drafts, then writes the approved models, scripts and code to `docs/aai/model/`. Without models it passes. See [DATA_MODEL_AND_WORKFLOWS.md](DATA_MODEL_AND_WORKFLOWS.md). |
| 8 | Build the application | Development agent | Reads the requirements, approved stories, test cases, test data and mock-ups; writes a task plan (`docs/aai/dev_plan.json`) and ticks it off; writes the code; runs the chosen build and test commands and fixes until they pass. The stage succeeds only when the commands really pass. Pages get `data-help-id` so F1 opens the right manual section. |
| 9 | Code review, security scan | Review agent, AAI | Critical and high security findings send the work back to development with the findings. |
| 10 | Approve deployment to the test server | Release manager | The agent says it is done; nothing is deployed without this approval. |
| 11 | Deploy to test, system tests, performance | AAI, test agent | Python Playwright scripts in `tests/e2e/` (functional, end-to-end UI, security cases), screenshots in `docs/aai/screenshots/`, API tests, then the load test. Failures go back to development with the details (up to 3 cycles, then a human decides). |
| 12 | Manual testing, product owner demo | Testers, product owner | The product owner accepts or raises a change request in words or by voice. A change request goes to impact analysis, the developer approves it, and the cycle runs again. |
| 13 | User manual and videos | Documentation agent, AAI | The agent writes `docs/aai/USER_MANUAL.md` (English) and `docs/aai/USER_MANUAL.ar.md` (Arabic) with the same section ids and the end-to-end screenshots. AAI publishes `help/index.html` (choose English or العربية), `help/en/` and `help/ar/` (text, photos, PDF and a narrated video with subtitles), and the F1 script `help/f1-help.js`. See "User manual videos" below. |
| 14 | Approve production, deploy, support | Release manager, AAI | Production deployment always needs approval. The support assistant answers from the approved documentation, now including the user manual. |

Requirements, stories and test cases that were written outside AAI can be loaded from one ZIP ("Load requirements from a file" on the
Delivery page, `aai/pipeline/requirements_package.py`): rows 1 to 3 and the test design then take them instead of asking an agent, and
the approvals stay. A request (or a requirements document) that names four or more epics is worked through epic by epic
(`aai/harness/requirements_batches.py`).

## Full Auto Mode

Chosen in the project ("Approvals", "Fully automated"). AAI approves the stages itself and records each approval. A step that fails is
tried again, then started anew with the reason, then given to another model; after that it is set aside and independent steps go on
(`aai/pipeline/full_auto.py`). Agents propose the data model, workflows and rules of row 7b; for a large application one task writes the whole blueprint in pieces ([APPLICATION_BLUEPRINT.md](APPLICATION_BLUEPRINT.md)). The production release always waits for a
person. Pause, Resume, Cancel, progress and the completion report are on the Delivery Pipeline page, for every mode.

## What development starts from

When the technology is chosen, AAI puts a small working application into an empty project before the agent starts, so
the agent changes working code instead of inventing a structure. It has sign-in, the roles editor and viewer, one
business object with create, read, update and delete, an SQL database, a page, tests, and `docs/aai/run.json` with
`docs/aai/access_matrix.json`, which AAI uses to start and check the application. Nothing is downloaded.

| Technology | Choice on the form | Needs on the PC | Tests |
|---|---|---|---|
| Python | FastAPI | Python that comes with AAI | pytest |
| PHP | Plain PHP (works offline) | PHP 8 with SQLite | `php tests/run.php` |
| Node.js | Web pages without packages (works offline) | Node.js 22 | `node --test` |
| .NET | ASP.NET Core Web API + web pages (works offline) | .NET SDK 8 | its own test program |
| Java | Spring Boot | JDK 17 and Maven | JUnit; see [JAVA_SCAFFOLD.md](JAVA_SCAFFOLD.md) |

The code is in `aai/starters/` (Java: `aai/pipeline/java_scaffold.py`). A project that already has source files is never
touched. AAI then runs the tests, starts the application and checks every role itself, in every one of these languages.

## The two-pane view

The pipeline page shows the stages with their state on one side, and "Progress, screens and manual" on the other:
the development plan with ticks (✔ done, ▶ in progress, ○ to do), the mock-ups previewed in a sandboxed frame,
screenshots taken by the end-to-end tests, and links to the help site and PDF once they exist.

## Adding F1 help to the application

The development agent is told to do this; for an existing application:

```html
<body data-help-id="trip-create">
  ...
  <script src="help/f1-help.js" data-help-base="help/"></script>
</body>
```

F1 opens the manual at the section of the focused element's `data-help-id`, or of the page, in the language the
user chose last. The first time, it opens the language choice (English or العربية); the choice keeps the section.
`data-help-lang="ar"` on the script tag makes Arabic the default before the user has chosen.

## User manual videos

For each language AAI makes one video, offline:

1. One slide per manual section: the section title and its screenshot (or its key points), in the organisation's
   colours, right to left for Arabic. The slides are drawn by the installed Edge or Chromium.
2. The offline Piper voice of the language reads the section. Each sentence group becomes a subtitle line with its
   real timing (`manual.vtt`).
3. The bundled FFmpeg encodes `manual.mp4` (H.264 and AAC, which Edge plays without internet). If that encoder is
   missing, `manual.webm` (VP9 and Opus) is made instead.

The help page shows the video at the top, and a "▶ Play this part" link under each section that jumps the video to
that section. The language is remembered: the next F1 opens the manual directly in the language chosen last.

Needed on the PC: the English and Arabic Piper voices in `models/piper` (for example `en_US-lessac-medium` and
`ar_JO-kareem-medium`, each `.onnx` with its `.onnx.json`). Since v31 a missing video is a warning: the stage
succeeds when the help site and the PDFs of both languages are published, and names the language and the cause of
each missing video. A missing help site or PDF still fails the stage. To make the release wait for both videos, set
`"pipeline": {"manual_video": {"fail_without_video": true}}` in `config/aai.json` (`required` is no longer read). `rate` (default 1.0) changes the speaking
speed.

## What is verified, and what is not

- Verified here with the scripted model double: the whole stage order, parallel design and test tracks, artifact
  validation, the design redesign loop with image uploads, technology details, failed reviews/tests/security scans
  going back to development, change requests, manual publishing with a real Chromium PDF, the screens API and the
  mock-up preview security headers. The pipeline page was checked in a real browser.
- TFS is verified against a REST test double that checks the parent/child links, not against a real TFS server.
- Not verified: a run with a real local model (quality of stories, mock-ups, code and manuals), a real test server,
  and applications of 300 to 700 pages. These need the target PC or server and are listed as awaiting external
  verification.

## User story, acceptance criteria, test cases (v32)

The pipeline page and the approval pages show the hierarchy: story, its criteria with their descriptions, and under each
criterion its test cases, with TFS ids and a list of criteria that have no test case. Stories and test cases made before
v32 are shown the same way (their criteria have a title only) and are not rewritten, in AAI or in TFS.
