# End-to-End Delivery Flow — Analysis (product owner request, 2026-12-03)

> Update 2026-12-04: the product owner's extended flow (epics and features in TFS, parallel test and UI/UX design,
> mock-up redesign loop, technology detail form, F1 manual and PDF) is implemented; see
> [DELIVERY_FLOW.md](DELIVERY_FLOW.md) and Part C of the [traceability matrix](TRACEABILITY_MATRIX.md).

## 1. The flow as requested

1. On an offline PC, the user **speaks** a request ("create transport software with these requirements").
2. AAI turns it into a **complete requirements prompt/specification**.
3. Agents split it into **user stories with acceptance criteria** → pushed to **TFS**.
4. After **approval**, agents write **test cases and test data** → pushed to **TFS** automatically.
5. An agent **asks the user which technology** to use (e.g. .NET + chosen UI style).
6. **UI/UX and development agents work together**; they continuously **compile → debug → fix → test**.
7. AAI **asks for deployment to the test server**; after approval it deploys.
8. On the test server it runs **automated functional, UI and performance tests**. Failures go back to the fix loop;
   passes produce a **result report**.
9. **Human testers** can test manually and **confirm**.
10. The **product owner** reviews; issues become a **change request (CR)** written as a prompt.
11. The CR returns to the **development agent** for **impact analysis**; a **human developer approves**; agents
    re-implement and **retest everything**.
12. The final product is **deployed to production** (with approval).
13. Production gets **support** including an **AI chat** for the delivered application.

Goal: build enterprise-level websites and applications end to end from AAI Software Factory.

## 2. Assessment

The request matches spec sections 19 (agents), 21–28 (lifecycle and approvals), 45 (TFS), 60–70 (QA), 80–86
(deployment, support, chatbot) and voice (spec Voice Command Center). It is realistic **if** every step either
produces verifiable evidence or stops at a human gate. Three principles follow:

- **Deterministic plumbing, AI for content.** Pushing stories/test cases to TFS, deploying and running test
  suites are done by AAI code (repeatable, audited). Agents write the content (stories, tests, code, fixes).
- **One pipeline per project**, made of stages with explicit gates. A stage never "passes" without evidence
  (approved artifact hash, TFS ids returned, build/test exit codes, deployment command result, test report).
- **Humans decide** technology, approvals, manual test confirmation, PO acceptance, CR approval and production
  release. Production deployment can never be automatic.

## 3. Step-by-step gap analysis

| # | Step | Before this work | Needed | Plan |
|---|---|---|---|---|
| 1 | Voice input, offline, EN/AR | Not built (now built, see section 5) | Offline speech-to-text (faster-whisper or Vosk models) | M8. Models (100 MB–1.5 GB) must be brought in from the approved share; text input works meanwhile |
| 2 | Prompt → full specification | Business Requirements agent exists (generic) | Structured requirements artifact + approval | **Pipeline stage `requirements`** |
| 3 | User stories + AC → TFS | TFS adapter can create work items | Structured stories artifact, approval, deterministic TFS push with parent links | **Stages `user_stories` + `tfs_sync_stories`** |
| 4 | Test cases + test data → TFS | Not built | Structured test-case artifact (steps, expected results, data), TFS Test Case items with steps | **Stages `test_design` + `tfs_sync_tests`** |
| 5 | Ask technology | Not built | Human question stage with options, answer stored on the project | **Stage type `question`** |
| 6 | UI/UX + dev, compile/debug/fix loop | Harness with verification gate exists | Stage that runs designer then developer with the project's build/test commands as verification | **Stages `ui_ux`, `development`** |
| 7 | Deploy to test server after approval | Not built | Deployment target connection (admin-defined command or folder copy), approval gate | **Deployment adapter + stage `deploy_test`** |
| 8 | Automated functional/UI/performance tests, fix on failure | Browser adapter exists; no perf | Test-run stage executing suites against the deployed URL; built-in HTTP load test; failures create fix tasks | **Stage `system_test`** + load test tool; JMeter later |
| 9 | Manual test confirmation | Not built | Human confirmation stage | **Stage type `confirmation`** |
| 10 | PO review; issues → CR | Not built | PO acceptance stage; CR intake with prompt | **Stage `po_acceptance`, CR API** |
| 11 | CR: impact analysis → dev approval → re-implement → retest | Impact analysis tool exists | CR workflow linking to pipeline restart from development | **CR flow** |
| 12 | Production deploy | Not built | Release-manager approval, production deployment target | **Stage `deploy_production`** (always human-approved) |
| 13 | Production support + AI chat for the app | Not built (now built, see section 5) | Support agent + chatbot runtime embedded in delivered app | Later (M13); support agent available now |

## 4. What this iteration delivers

- Lifecycle **pipeline engine** with stage types: `agent`, `approval`, `question`, `confirmation`, `tfs_sync`,
  `deploy`; persisted state, evidence per stage, audit, restart from a stage (for CRs and failures).
- Default **"New enterprise application"** pipeline implementing steps 2–12.
- Structured **artifacts** written by agents (`requirements.md`, `user_stories.json`, `test_cases.json`) and
  validated before approval.
- **TFS push** of stories (with acceptance criteria) and test cases (with steps and test data).
- **Deployment target** connections (test / production) and a deploy stage that records the real command output.
- **Change requests** that run impact analysis, wait for developer approval, then restart development and all
  tests.
- Built-in **HTTP load test** tool for basic performance evidence.
- Dashboard **Pipeline** page.

Not in this iteration (stated, not faked): JMeter (M7), real Windows/TFS/LLM verification (needs the target
environment).

## 5. Follow-up iteration (2026-12-03): steps 1 and 13 closed

- **Step 1, voice:** a Speak button on the request box (and on change requests and the support chat) records in the
  browser and transcribes offline on the AAI server with faster-whisper (English, Arabic or auto-detect). The text
  lands in the box so the person can correct it before starting. A Whisper model folder must be copied onto the
  PC once; recognition quality was not verified here because no model could be downloaded.
- **Step 13, production support and AI chat:** a support assistant answers questions about the delivered
  application from its approved documentation only, with sources, and says when it does not know. Staff use it
  in AAI; end users get it through a one-line help widget in the delivered application. Unanswered questions
  become tickets, and a ticket can be sent back into the pipeline as a change request (step 10 loop).
- **Database connections** (SQL Server, Oracle, PostgreSQL, MySQL, SQLite) let the database testing,
  reconciliation and migration agents read schemas and data safely; production databases are schema-only.
