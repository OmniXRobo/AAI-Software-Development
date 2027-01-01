# AAI Commander: how it works

Commander is a layer on top of the factory. It has no agents, no scheduler and no deployment of its own: it uses the orchestrator, the delivery pipeline, the AI teams, the approvals, the model gateway and the voice services that were there before.

```
microphone -> dictation -> text field (the person checks it) -> Send
  message -> planner (language model; fixed rules when none answers) -> checked plan
          -> project instructions (22 sections, versions)  -> order with steps
  order   -> confirmation where it is needed -> pipeline | tasks | team | releases
  watch   -> results, retries, defect rounds, approvals, proof -> answer -> voice
```

## Parts (`aai/commander/`)

| File | Task |
|---|---|
| `engine.py` | Conversations, messages, the background worker, recovery after a restart, status answers |
| `planner.py` | What a message asks for. Every plan, also one of a model, is checked: known actions, known agents, tests after changes. "Do not deploy" always wins |
| `brief.py` | The project instructions: sorts the words into sections, keeps facts, compares versions, writes the master instruction |
| `orders.py` | Carries the steps out through the existing services, with the rights of the person |
| `watch.py` | Follows the work: 2 retries, 3 defect rounds, then a person decides |
| `releases.py` | Deployments and rollbacks that a person asks for, and the hold |
| `status.py` | The state from tasks, steps, approvals, deployments and events. `verdict()` decides if a test has proof |
| `files.py`, `library.py`, `providers.py` | Attachments, Help and Learning Centre, services page |

`aai/voice/online.py` is the optional online speech service. The interface is in `aai/web/routes_commander.py`, the screens in `commander.js` and `library.js`.

## Routing

A request names the work, not the agent. The planner chooses the specialists and their order: for example UI/UX design, then front end, then functional tests. A specialist that is not available is named and replaced by the nearest one that is. Code is never changed without a test task behind it. Projects with an AI team get a task for the team.

## What needs a person

| Step | Assisted | Full automation |
|---|---|---|
| Questions, status, pause, hold | no | no |
| New project, changes, tests that change code | confirm | no |
| Cancel work, roll back, production | confirm | confirm |
| Production release | another person approves | another person approves |

Commander never deletes projects or data. Everything runs with the rights of the person who asks, checked again when the step is carried out. Questions about rights, decisions and releases are in the audit log.

## Data (database version 26)

`commander_conversations`, `commander_messages`, `commander_briefs` (every version with its changes), `commander_orders`, `commander_agent_messages`, `commander_releases`, `library_items`. All but the library belong to the export of a project. In the project folder: `docs/aai/commander/PROJECT_INSTRUCTIONS.md` and the attached files.

## Settings

| Setting | Meaning |
|---|---|
| `llm.routes.commander` | Models for Commander; empty: as the other agents |
| `commander.voice_en`, `voice_ar`, `rate`, `speak_replies` | Spoken answers |
| `commander.think_seconds` | 90. After this time without an answer of the model, fixed rules read the message |
| `speech_online.*` | Online speech, off by default. The key is the secret `voice.online.api_key` |
| `library.folder`, `library.download` | Folder of your organisation, and whether files may be downloaded |

A file `<name>.json` beside a document in the library folder may give `title`, `description`, `language`, `module`, `version`, `pages` and `download`.

AAI's own manuals and videos are made by `tools/build_library.py` from `docs/library/source`.
