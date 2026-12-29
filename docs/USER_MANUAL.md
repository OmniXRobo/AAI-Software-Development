# User manual

Every page is there in English and Arabic; the language switch is at the top. Ctrl+K finds a page.

## 1. From an idea to an application

1. **Projects**, New project. Name it and choose who works on it.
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

## 7. Long texts

A pasted description, the instructions and result of a task, and the documents of a project are shown with their headings, lists, tables and code. On the page of a project, a long description starts folded: **Show all**
opens it, **Copy text** copies it exactly as it was pasted. An English text reads from the left also when AAI is in Arabic. On the page Agents, a click on a row shows everything about that agent.
