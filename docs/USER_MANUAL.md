# User manual

Every page is there in English and Arabic; the language switch is at the top. Ctrl+K finds a page.

## AAI Commander: speak or type the whole request

Press the falcon at the top of any page. Press the microphone and speak, or type. Read the text that appears, correct it and press Send. Commander writes the project instructions beside the conversation; change them if you want, then press **Start Project**. It leads the agents, has defects corrected and tells you the real result. You can interrupt at any time: "Stop the current UI changes. Use a blue and white theme instead."

**F1** opens the illustrated PDF manual at the page you are on, **F2** the training videos. The technical side is in [AAI_COMMANDER.md](AAI_COMMANDER.md).

## 1. From an idea to an application

1. **Projects**, New project. Name it and choose who develops it: a single AI agent, described here, or an [AI team](#8-ai-team).
2. **Delivery**, start one and write what the application should do: who uses it, what they do, what must never happen. A few honest sentences are better than a long list.
3. AAI writes requirements, stories and acceptance criteria. Read them. What AAI assumed is marked as a suggestion until you approve it.
4. **Technology.** AAI recommends and gives reasons; you choose. Laravel, Spring Boot and ASP.NET Core with React are made by generators. Other choices are written by the model.
5. AAI goes on by itself through design, development, tests, security, load test and the test server. In semi-automatic mode it asks at the steps your administrator chose.
6. Try the application on the test server and accept it, or write what should change.
7. The production release waits for a person who did not start the delivery.

**Pause, Resume, Cancel** are on the delivery page, with the progress and everything that was repaired.

## 2. Application Designer

Here you see and change the whole application before it is written: tables and fields, relationships, dependent lists, forms, menu, dashboard and reports, workflows, rules, roles and permissions, messages.

* Drag fields and sections with the mouse, or move them with the keyboard. Ctrl+Z takes a step back.
* Mistakes are listed with a link to the place.
* **Preview** shows form and table. **Compare** shows what changed since another version. **Impact** shows what a change touches.
* **Save** makes a draft. After approval, **Generate** writes only what changed. Files that you changed yourself stay as they are.

Three examples to learn from: HRMS, procurement, visa CRM.

## 3. Quality

* **Testing**: what ran, with evidence. *Blocked* means something is missing on this computer. *Not executed* is never counted as passed.
* **Performance**: load, stress, spike and endurance test on the test server, with graphs and files to download.
* **Security** and **Defects**: findings and their state.

## 4. Support

Ask about a finished application. The answer names its sources. With **Engineering** switched on (for people of the project) AAI also looks in code, logs, defects and decisions and names file and line; you can
paste an error message. AAI says what it found and proposes a correction. A correction only happens when a task or change request is started and tested.

## 5. Workspace

Files, editor with **Format** and **Find**, an assistant that changes code after your yes, run and debug for Java, .NET, PHP and Python, checkpoints, comparison and Git: [DEVELOPMENT_WORKSPACE.md](DEVELOPMENT_WORKSPACE.md).

## 6. Share with Claude

Page **Connections > Share with Claude**. For one project, AAI keeps a copy of the history and the application in a private GitHub repository of yours. Claude reads it there, so you do not need to send
screenshots. The page has the three steps for GitHub. Changes are sent every 10 minutes (5, 10, 30 or 60) until you switch it off. **Save as one file** gives the same content as a ZIP, without internet.

More: [troubleshooting](TROUBLESHOOTING.md) · [delivery in detail](DELIVERY_FLOW.md)

## 6a. Export and import

Page **Delivery > Export and import**. It moves a complete project to another computer that has AAI, without internet. Both computers need version 2.6.9 or later.

1. Pause the delivery, or wait until no agent works on the project. Choose the project and press **Create export file**, then **Download**.
2. Copy the ZIP file to the other computer. Do not unpack it. It holds the whole project, so keep it private.
3. There, sign in as an administrator, open the same page, choose the file, press **Check the file** and then **Import the project**.
4. The page lists what to do next: continue the delivery, enter the passwords of connections again, and deploy the test application on this computer.

In the file: prompts, requirements, stories, rules, data model, screens, test cases and results, code, documents, deliveries, tasks, approvals, conversations, defects, history, earlier versions of files, Git branches, and
the data entered in the test application. Not in it: accounts, passwords of connections, access keys, downloaded libraries and build results. You can also open the ZIP and read it: `READ_ME.txt` says where to find what.

## 6b. Demo data

An administrator can fill an application that AAI generated with demo data, for a presentation or a trial.

1. Deploy the application to the test server of this PC.
2. Open **Delivery Pipeline** and go to the step **Deploy to the test server**.
3. Press **Fill with demo data** and confirm. The page shows the table that the agent is filling.
4. Open the application and sign in as `tester` to see all pages.

The agent fills the empty tables: lists, master data and transactions. Tables that have records stay as they are. **Records in each table** shows what was made.

## 7. Long texts

A pasted description, the instructions and result of a task, and the documents of a project are shown with their headings, lists, tables and code. On the page of a project, a long description starts folded: **Show all**
opens it, **Copy text** copies it exactly as it was pasted. An English text reads from the left also when AAI is in Arabic. On the page Agents, a click on a row shows everything about that agent.

## 8. AI team

A project can be developed by a team instead of one agent. Business analyst, architect, designer, developers and testers each have their own tasks and their own branch. The AI project manager PM-01 plans, assigns,
checks and merges. A single agent stays the usual choice and needs the least memory.

### Set up a team

1. **Projects**, New project. Describe what the application must do and choose the programming language.
2. Choose **Multi-agent development team**.
3. **Team size**: how many members each role has. 0 leaves a role out. A business analyst and a developer are needed. **Add your own role** makes a role that works like one of the built-in ones.
4. **Team members**: open a member to change ID, name, specialization, skills and the modules it owns.
5. **Review**: tasks, who gets them, and what can run side by side. If you already know the modules, write them there and the plan shows the development tasks too. Go back and change what you like. Nothing is stored before **Create**.

The page says how many members this PC runs at the same time. With one, the team works in turns: you get separate roles and independent tests, not more speed.

**A project that already exists:** open it and choose **Set up an AI team**. AAI asks first. A running delivery is stopped; approved documents, code, tasks and history stay, and the team goes on from them.

### What you do while the team works

* **Approve.** Requirements, user stories, architecture, design with its screens, and test cases wait for you on the page **Approvals**. Development starts after the stories, the architecture and the API contracts are approved.
* **Answer.** A member that does not know something asks. You find the question under **Messages and decisions**. The answer is kept as a decision, so nobody asks twice.
* **Decide at the end.** The finished work goes to the main branch when you approve it. Until then the project folder shows the state before the team.

* **Deploy.** When the team is finished, choose **Hand over to a single agent** on the dashboard of the team and start a delivery for the test server and the release. The records of the team stay.

**Project manager** lists everything that waits for you.

### The pages

| Page | What you see and do |
|---|---|
| Team dashboard | Members and what they do now, finished work, tests, defects, charts. Pause, continue or cancel the team; progress report |
| Project manager | Decisions that wait for you, plan and dependencies, conflicts, failed builds, workload |
| Task board | All tasks by status. Add one, or open it to give it to somebody else, change priority and date, split, retry or cancel |
| Code integration | Merge requests with changed lines, review, builds and tests |
| Team defects | Who found it, who corrects it, the retest. Accept a risk with a reason |
| Messages and decisions | Questions, answers, notes to one member or to everyone |
| Activity | Who did what and when |

Click a member to see its tasks, commits, reviews and messages. There you can also pause it or remove it from the team; its open tasks go to others.

Finished work counts only tasks that are completed. A task that is still worked on counts nothing.

### When something does not go on

| You see | Do this |
|---|---|
| A task is *failed* | It was tried four times. Open it, read why, and retry it with a note, split it, or give it to another member |
| A task is *blocked* | The reason is on the task: a question to you, a defect that is corrected first, or a program that is missing on this PC |
| Defects block the completion | Wait for the correction and the retest, or accept the risk with a reason |
| Nobody tests independently | Add a tester, or accept the result without independent tests |
| The team waits for the person who edits the code | End the editing in the Development Workspace |

How it works inside: [AI_TEAM_ARCHITECTURE.md](AI_TEAM_ARCHITECTURE.md).
