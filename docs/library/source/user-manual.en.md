# AAI Software Factory: user manual

AAI turns your words into tested software. You describe what you want, AI agents do the work, and you decide at the points that matter. Everything on the screens is real: a test that did not run is never shown as passed.

## Start {#login dashboard command reports scorecard}

1. Open AAI in your browser and sign in with the account that your administrator gave you.
2. The menu is at the side. You see only the pages that your role allows.
3. The language button at the top changes between English and Arabic. The half circle changes between light and dark.
4. Press **Ctrl+K** and type a word to go to any page, project or task.
5. Press **F1** to open this manual at the page that you are on. Press **F2** for the training videos.

## Talk to AAI Commander {#commander}

AAI Commander is the falcon at the top of every page. It is the only page you need: it understands a request, writes the project instructions, gives the work to the right agents, follows them, and tells you the result.

![AAI Commander with a conversation and the agents at work](commander.png)

### Start a new project

1. Click the falcon, then **New conversation**.
2. Type your whole request, or press the microphone and speak. Say who uses the application, what they do, which rules apply, the prices, names and contact details, and how it should look.
3. Read the text, correct it and press **Send**. Enter sends too, Shift and Enter starts a new line.
4. Commander answers in a few sentences. The full instructions are in the tab **Project instructions**.
5. Press **Start Project**. Commander creates the project and starts the delivery.

Nothing of what you said is shortened. Prices, telephone numbers, addresses and names are checked and stay exactly as you gave them.

### What you can ask for

| You want | Say for example |
|---|---|
| A change | Use a blue and white theme. Add a page for invoices. Remove the newsletter. |
| A better database | The reports are slow. Improve the database. |
| A correction | The login does not work. Fix it. |
| Tests | Test the complete project. Run the security tests. |
| A release | Deploy the latest version. Roll back the last deployment. |
| Documents | Write the PDF manual. Make the training video. |
| An answer | Show the project status. What is the developer doing? Explain the latest failure. |

If a request can mean two things, Commander asks one short question instead of guessing.

### Two ways to work

* **Assisted**: Commander shows what it will do and waits for your yes.
* **Full automation**: Commander plans, builds, tests and corrects without asking. It still asks before a production release, a rollback and everything that cannot be undone.

### Attach files

**Attach files** adds text, Word, Excel, PDF and pictures. The text of text, Word and Excel files is read and becomes part of your request. PDF files and pictures are given to the agents in the project folder.

## Speak instead of typing {#voice}

1. Press the microphone. A red ring and a timer show that AAI is recording. Speak as long as you need, in English or Arabic.
2. Press **Stop**. The text appears in the field. Nothing is sent yet.
3. Read and correct the text, then press **Send**.

Switch on **Read answers aloud** to hear the answers. **Stop speaking** ends it at once, and **Read aloud** under an answer plays it again. When no voice service is installed, the page says so and everything works by typing.

## Project instructions {#brief}

The tab **Project instructions** has 22 sections, from the objective to the expected deliverables. Press **Edit**, change the lines, and save. Every change makes a new version. **What changed** shows the old words, the new words, who changed them and why. Nothing that was agreed disappears silently.

![The project instructions with their versions](commander-brief.png)

Lines that begin with *AAI standard, not said by you* were added by AAI because you said nothing about the matter. Change them if they are wrong.

## Follow the work {#activity}

* The upper part shows the phase, the progress, the number of finished, open, failed and blocked tasks, and the last build, test and deployment.
* **Agents** lists every agent: what it does now, since when, its result and its problem. **Open task and log** shows every step.
* **Timeline** shows the ten phases from requirement analysis to documentation. Open a phase to see its steps.
* **Agent messages** is the record of what Commander told the agents and what they answered.

![The timeline of a project](commander-phases.png)

The work goes on when you close the page or the browser. When you come back, everything is there.

## Change, stop and continue {#control}

You can speak at any moment, also while agents work.

* *Stop the current UI changes. Use a blue and white theme instead.* Commander lets the agents finish the step they are in, records the changed requirement, stops only the work that it touches, starts it again with the new instruction and tests the result.
* *Do not deploy yet. First run all security tests.* Deployments are held until you allow them again.
* *Pause everything*, *continue*, *cancel the task of the tester*, *try the failed task again*.

Work that fails is sent back twice with the reason. If it still fails, Commander tells you what is wrong and what you can decide. Defects found by a tester go to a developer, and the tests run again.

## Approvals {#approvals}

The page **Approvals** shows what waits for a person. Open an entry, read what was made, and approve it or send it back with a reason. Work that you asked for in production must be approved by another person.

![The approvals that wait](approvals.png)

## Projects and delivery {#projects pipeline workflow}

**Projects** lists your projects. The page of a project shows its description, technology and tasks. **Delivery Pipeline** shows each step from the request to the user manual, with its documents and decisions. **Agent Workflow** shows every task as a card; open one to see its instructions, its steps, and to pause, continue or cancel it.

![The delivery of a project](pipeline.png)

## Deployment and going back {#deployments cicd}

A deployment goes through build, tests and the test server. Production needs the approval of a person who did not ask for it. After every deployment AAI checks that the application answers. *Roll back the last deployment* brings the files of the earlier version back. AAI does not change the data of your application when it rolls back.

## Design the application {#requirements blueprint architecture uiux rules datamodel flows matrix masterdata applications reverse modernization graph maps}

**Requirements** has the documents and user stories. In the **Application Designer** you see and change tables, screens, menus, workflows and rules before code is written. **UI/UX Studio**, **Architecture**, **Business rules**, **Data model** and **Workflows** show their part of the design.

![The Application Designer](blueprint.png)

## Workspace, versions and transfer {#workspace sourcecontrol transfer share tfs integration database}

**Development Workspace** opens the files of a project, with an editor, an assistant, run and debug. **Source Control** shows branches and commits. **Export and import** moves a complete project to another computer without internet. The pages under **Connections** link AAI with GitHub, TFS and databases.

## AI team {#team team-manager team-board team-code team-defects team-messages team-activity agents}

A project can have a team: analyst, architect, designer, developers and testers, led by an AI project manager. Choose it when you create a project. Commander gives work to the members of the team, and the team pages show their tasks, branches, defects and messages.

## Quality {#testing defects security performance support}

**Testing** shows what ran and the evidence. *Blocked* means that something is missing on this computer. *Not executed* is never counted as passed. **Defects**, **Security** and **Performance** show findings and measurements. **Support** answers questions about a finished application.

## Meetings and messages {#standup blockers identities notifications}

**AI stand-up** lets the agents report aloud what they did. **Blockers** lists what stops the work. **Notifications** has the messages for you.

## Services and administration {#commander-services llm gpu scheduler health backup technology versions users roles audit settings help}

These pages are for administrators.

* **Commander services** shows whether the language model, speech recognition and spoken answers work, with a test for each. Choose the model, the languages and the voices there. Engines on this computer come first. An online speech service is used only after an administrator enters its address and key and approves it. The key is kept in the secret store and never shown again.
* **Local LLM Manager** installs and chooses language models.
* **Users** and **Roles** decide who may do what.
* **Backup and updates** saves everything and installs updates. **Health** shows what does not work. **Audit** has every important action.

![The services of AAI Commander](services.png)

## Help and Learning Centre {#library}

Manuals, training videos and documents of AAI and of your projects are in one list, in English and Arabic. Filter by kind and language or search for a word. When AAI publishes the manual and the video of a project, they appear here for the people of that project.

![The Help and Learning Centre](library.png)

Administrators see the storage folder and can add their own PDF files, videos and documents.

## When something does not work {#trouble}

| You see | Do this |
|---|---|
| The microphone is grey | Allow the microphone for this page in the browser, or ask the administrator to install speech recognition. Typing always works. |
| The falcon is red | Open the conversation. The last answer names the problem and your choices. |
| Commander waits for you | Press the button in the conversation, or open the link under *Waits for a person*. |
| No language model answers | Ask the administrator to open **Commander services** and press **Test**. Your message is kept. |
| A test is *not proven* | The agent reported success without running a test. Commander has it run again. |
