# AI Stand-Up Meetings, Blockers and Agent Identities

Status: implemented and verified in this build (2026-12-03), except where marked. Completion prompt sections
8–19.

## What it does

The **AI Scrum Master** (agent `scrum_master`, shown as "Adam" when the example team is applied) runs
stand-ups for a project. Every statement an agent makes comes from the recorded execution history in the AAI
database:

- tasks;
- task events: file writes and edits, verification commands and their exit status, tool blocks, model errors, crashes;
- TFS work item ids returned by TFS;
- approvals;
- live blockers.

Nothing is generated from a prompt, so an agent cannot report progress that did not happen. Each statement lists
its evidence, for example `task:12` or `blocker:3`.

| Question | Source of the answer |
|---|---|
| 1. What did you complete since the last stand-up? | Tasks that succeeded in the period, whether they were verified, files written or edited, verification runs passed/failed, TFS ids |
| 2. What are you working on now? | Running, paused or waiting-for-approval tasks and their last action |
| 3. What problems did you hit? | Failed verifications, failed or blocked tasks, model errors, crashes, tool calls blocked by policy |
| 4. What was fixed? | A verification that failed and then passed again in the same task |
| 5. Who are you waiting for? | Open blockers on this agent's tasks, with the responsible role or agent and the hours waited |
| 6. What next, and how long? | Queued tasks by priority. A duration is given only as a historical p25–p75 range when there are at least 3 finished tasks for that agent; otherwise it says "not enough history" |

## Meeting flow

1. **Prepare.** The blockers are re-derived from live state. The previous stand-up is found by its
   `period_end` timestamp, and the period runs from then until now. The first meeting is stated as a baseline.
   Participants are the agents with activity or open work in the period. The facts are frozen into the meeting,
   so the minutes can be reproduced later.
2. **Agenda.**
   - Scrum Master opening.
   - One item per agent (6 answers).
   - Agent-to-agent turns, generated only from real `depends_on` edges between tasks of different agents. Each
     edge is spoken once, so the meeting cannot loop.
   - Closing summary.
3. **Controlled turn-taking.** Nothing advances by itself. The manager can use Next turn, Skip, Select (let an
   agent speak next), Mute/Unmute, Pause/Resume and End.
4. **Follow-up questions.** Questions go to one agent or all of them. Keyword intents in English and Arabic
   (done, working, problem, fixed, waiting, next, how long, tests, files) are answered from the facts in every
   meeting language. Other questions go to the local model with the facts JSON as the only context. If no model
   is available, the agent says so and does not guess.
5. **Manager instructions.** These are permission-checked, executed and audited:

   | Instruction | Permission needed | Notes |
   |---|---|---|
   | prioritize | `task.control` | Only for waiting work |
   | retry / pause / resume | `task.control` | |
   | assign | `task.create` | Creates a real task |
   | remind | none | Sends an in-app notification |
   | action_item | none | |
   | change_request | `project.write` | Major changes go through a change request: impact analysis, then approval |

6. **Minutes.**
   - Draft, then approved.
   - Export as HTML (English, Arabic RTL or bilingual), PDF (rendered by the installed Edge, which handles
     Arabic) and CSV of action items.
   - After approval, action items are published to TFS. An item that references `#id` gets a comment on that
     existing work item; any other item becomes a new Task. Only ids returned by TFS are stored.
7. **Meeting memory.** Compared with the previous stand-up: tasks completed since then, new blockers, resolved
   blockers with evidence, agents still waiting on the same blocker, blockers open across 3 or more meetings,
   and the previous action items.
8. **Asynchronous report.** The whole agenda is written without a live session.

## Blocker Management

Blockers are derived from:

- tasks waiting for approval, which wait on the approver roles;
- queued tasks with an unfinished dependency, which wait on the agent that owns the dependency;
- tasks blocked by a failed dependency;
- pipeline stages waiting for an approval, answer or sign-off, or blocked or needing attention;
- change requests waiting for approval;
- repeated model failures.

When the condition disappears, the blocker is resolved with evidence, for example
"Task #3 is now succeeded (2026-12-03T04:22)".

- Managers can record manual blockers. Manual blockers are resolved only with a written resolution.
- Dependency chains are followed to the root blocker, and cycles are reported.
- Escalation to project managers happens after 24 h and to administrators after 72 h (configurable as
  `standup.escalation_hours`), with in-app notifications.
- The sync runs every scheduler poll (30 s).

## Schedules

You set the time (HH:MM), the time zone (an IANA name such as `Asia/Dubai`, or `+04:00`), the working days,
the language, the recipient roles, the reminder minutes and whether to produce an automatic report.

- At the due time the stand-up is **prepared** and the recipients are notified. Nothing is spoken and no
  microphone is opened.
- If nobody starts it within 60 minutes, it becomes an asynchronous report.
- The `tzdata` package is bundled, because Windows has no IANA time zone database.

## Agent Identity Manager

- The fields you can edit are display name (unique), role title, department, specialization, icon, avatar
  (PNG/JPEG up to about 150 KB), gender, language, speaking rate, speaking style and preferences.
- The internal agent id, tools and permissions cannot be changed here.
- Identities are stored separately, so renaming never touches history.
- Every identity is shown with an **AI** badge.
- "Apply the example team" sets Adam, Sarah, Omar, Layla, Alex, Sophia, Ahmed, Noor, Zaid and Maryam.

## Spoken replies (partial)

- "Read replies aloud" uses only the Windows voices installed on the PC, through the browser speech engine.
  Voices must report `localService`, which means offline.
- For male and female voices it prefers known Windows voice names: David or Mark for male and Zira for female
  in English, Naayf for male and Hoda for female in Arabic.
- If no offline voice exists for a language, the page says so.
- Arabic needs the Windows Arabic speech language pack.
- **Not verified on Windows 11 yet.** The container has no voices. A bundled neural TTS engine (Piper) is
  planned as the next step.

## Permissions

- `standup.run`: prepare and run meetings, instruct, record action items and blockers, approve minutes,
  publish to TFS. Granted to project managers, technical leads, product owners and QA leads.
- `agents.manage`: edit identities. Granted to project managers and technical leads.
- Viewing needs `project.read` and assignment to the project.

## Verification

- `tests/test_standup.py`: 6 tests. They run real tasks (one verification failure followed by a fix), queued
  dependencies, the meeting flow, controls, questions with no model available, permission refusals, minutes in
  Arabic, TFS publishing against the TFS REST test double, meeting memory, blocker resolution evidence,
  escalation, schedules and the API.
- Browser screenshots: `docs/verification/ui_standup_room.png`, `ui_standup_arabic.png`,
  `ui_standup_minutes.png`, `ui_blockers.png`, `ui_agent_identities.png` and `ui_standup_overview.png`.
- Sample Arabic PDF minutes: `docs/verification/standup_minutes_ar_sample.pdf`.

## Not verified here

- Real TFS server.
- Real local LLM answers to free-form questions.
- Windows 11 voices.
- PDF through Edge on Windows. Here it was rendered by Chromium.
