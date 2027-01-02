# Known limitations

## Version 2.10.0: from one prompt with a local model

* Days of people (`person_days`) exist only in applications with the ASP.NET Core back end. Every calendar day counts, also weekends and public holidays, and a year is the calendar year.
* It was tried with Qwen3.6-35B-A3B (2 bit) on a computer with four processor cores and no graphics card, with one application of medium size. Requirements, stories, screens, test cases and design took about an hour there. Larger requests were not tried with a local model yet.
* The system test judges a test case by the automated checks of its story. It does not execute the steps of each test case.
* A supervisor whose records are limited to the own department sees nothing when the account belongs to a company or a branch. Give the person a department.

## Version 2.9.0: pages for daily work

* One page for a record with its lines, work lists, the map, the comparison, the library and the limit of requests exist only in applications with the ASP.NET Core back end.
* The map shows the last station that was recorded. It is no live position. Roads, distances and durations need a routing service, and map pictures a map service, that you connect; without them there is a drawing with straight lines.
* Without a speech service of your own the falcon uses the browser. Chrome and Edge send the sound to a service of their maker, and Firefox cannot listen.
* The falcon understands usual sentences with fixed rules. A language model is optional and only sorts words; the server decides every right and rule.
* The application reads and writes with ADO.NET. Entity Framework Core classes, configuration and migrations are a project of their own beside it, for reports, interfaces and further development.
* AAI matches stories with the blueprint by their words. It can ask an agent for something that is there already: write the answer at the acceptance criterion and approve it.
* A short answer of 429 means more requests in a minute than `REQUESTS_PER_MINUTE` allows. Raise it when a program with one account sends many records.

## Version 2.8.0: AAI Commander

* A PDF or picture that you attach goes to the agents. Commander does not read its content.
* A rollback brings back the program files of an application. Changes of its database stay.
* A step that runs is never cut off. "Stop" takes effect after the current step of an agent, which can take minutes with a slow model.
* Without a language model Commander understands the usual requests with fixed rules, in English and Arabic, and says so. Unusual ones get a question.
* The quality of speech recognition depends on the installed Whisper model. The small one makes mistakes in Arabic and in names: read the text before you send it.
* The titles of tasks and steps are in English also when the page is in Arabic.
* A conversation belongs to the person who began it. Other people of the project see the instructions, the messages of the agents and the state, not the conversation.

## Version 2.6.12: safety checks

* These checks exist only in applications with the ASP.NET Core back end, and only where the documents describe the tables: a check of the experience needs the number of months at the type of vehicle and the first day of driving at the driver.
* When the documents name no number, AAI takes one: 9 hours of driving in 24 hours, 10 working hours in a day, 144 in 21 days, 11 hours of rest, a break of 60 minutes after 5 hours. An administrator changes them on the page **Settings**. They are no legal advice: compare them with the law that applies to you.
* Shorter working hours in Ramadan, and the driving time of two drivers who share one trip, are not worked out.
* A limit of a vehicle, such as "not at night", is not compared with the trip by itself. The application asks a person to compare it and to tick that it fits.
* Equipment is checked by its state and its last day. Whether every required item is there cannot be seen when the equipment does not name the item.
* A long break does not move the later times of a trip.
* Licences, permits and vehicle papers from before wait for the check by a second person. Until then no trip with them can be submitted or started.

## Version 2.6.11: demo data

* It fills only applications that AAI generated from a blueprint, and only on the test server of this PC. It never writes to production.
* It uses the first password of the test administrator. If you changed that password, the agent stops with a message.
* It fills empty tables only. There is no button that takes the demo records out again. For an empty application, restart the PC, delete the folder `.aai_deploy/test/data` of the project and deploy it to the test server again.
* The records are made up. Names, telephone numbers, plates and document numbers belong to nobody.
* Tables of a trade that AAI does not know get general entries, unless the local model gives better ones. Look through the lists before you show them.

## Version 2.6.9

* Both computers need 2.6.9 or later. A file from a newer version than the one on the other computer is refused with a message.
* The project is copied, not kept in step. Go on with it on one computer only, because work from two computers cannot be joined.
* Not in the file: accounts, passwords of connections, downloaded libraries and build results. The models of the other computer do the work there, so results can differ.
* If numbers of the project are in use on the other computer, all its numbers are raised by the same amount, for example task 12 becomes task 1012. Links go on working. Numbers inside written texts stay as they were.
* The test application does not run after the import until you deploy it there. Data of a database server outside the project, such as SQL Server, is not in the file. The data that AAI's own test server keeps is.
* A file that another program has locked is named on the page and is missing in the ZIP. Stop the application and create the file again.

## Version 2.6.0

* The AI team was tested with members that follow a script, and one developer and one reviewer through the real agent loop with a scripted model server. It was not yet run with a real local model, and not on Windows.
* How many members work at the same time depends on the workers and on the places of the model. With one place the team works in turns and takes longer than a single agent, because it also plans, reviews and tests. Use a team for larger projects.
* A team needs Git on the AAI computer. Without it the choice is not available.
* The project folder shows the result of the team only after the merge into the main branch. Until then look at the page Code integration.
* Files that were changed in the project folder and not committed can hold up the last merge. The page says so.
* The project manager PM-01 follows fixed rules. It does not judge whether a requirement is sensible, and it cannot estimate days.
* In the mode "Fully automated" nobody reads the documents, and the merge into the main branch is approved automatically too.
* A performance tester needs a connected test server. Without one its task waits.
* Reasons and messages that AAI or a member wrote are shown in English on the Arabic pages.
* The work of a team ends with the merge into the main branch. Test server and production release belong to a delivery: hand the finished project over to a single agent and start one. That delivery goes through its own steps from the beginning.
* A single agent and a team never work on a project at the same time.

## Version 2.5.1

* AAI reads the design from the requirements when they hold tables that name each table with its columns and types (at least 5 tables and 20 columns). Other documents are designed by the local model as before.
* Steps that the documents give to "the system" are done by a person in the application. The design names each of them.
* Names of tables and fields are in the language of the documents. Arabic names that the documents do not give stay in the other language until a person writes them on the Blueprint page.
* When more than 40 stories need something that the generator does not make, AAI finishes the application first and lists these stories in the plan as "left for a person". Ask for them with change requests.

## Version 2.5.0

* The assistant that changes code was tested with a scripted model, not with a real local model. How good its changes are depends on the model. A change that does not fit the file is refused, and nothing is written without your yes.
* Before a proposal is shown, AAI compiles a copy of the project. The assistant does not run the tests; use **Run all tests** after you accept.
* The debuggers for .NET (netcoredbg 3.2.0) and PHP (Xdebug 3.5.3, PHP 8.0 to 8.5, 64-bit) come with AAI for Windows. On Linux they must be installed. The debugger of .NET does not see values of optimised (Release) code, so AAI builds Debug for it.
* **Format** knows HTML, CSS, JavaScript, TypeScript, JSON, XML, Java, PHP and C#. Python, SQL, Visual Basic and templates that mix two languages (Blade, Razor, JSP) are not formatted.
* Debugging Node.js applications is not possible. The new parts were not yet run on Windows.

## Version 2.4.1

* Formatted text knows headings, lists, check lists, tables, code, quotes, bold, italic and links. Pictures and HTML inside a pasted text are shown as text.
* The alignment was measured in Chromium and Firefox. WebKit and Microsoft Edge run the same check on GitHub.
* On a telephone, wide tables are scrolled sideways inside their card.

## Version 2.4.0

* Share with Claude was tested against a stand-in for GitHub that keeps real git objects, not with a real private repository. The first real send happens on your computer.
* Passwords are found by their form, by the name of their field, and by comparison with the ones AAI stores. One that stands in an ordinary sentence or in a picture can stay. Look at the file ("Save as one file") before you switch sharing on.
* GitHub keeps earlier versions. What was sent once stays in the history of the repository until you delete the repository.
* Only github.com, not a GitHub server of your own. The model's single calls are not shared, because AAI does not record for which project they were made; the times of the tasks are.
* It is one direction. Claude sees the copy and cannot start, approve or change anything in AAI.

## Version 2.3.1

* A new design and a redesign wait for a person after the first screen, also in the mode "Fully automated". Without a decision the delivery stays there. `"harness": {"design_master_first": false}` in the settings switches this off. With fewer than three screens to make there is no first screen.
* The screens after the first one are described in a short form: fields, columns, buttons and two messages. Hints below the fields and roles that the stories do not name are missing. What the stories name and a screen does not show is listed at the top of the design document.
* A redesign draft made before 2.3.1 cannot be approved, because AAI did not keep its descriptions. Create a new draft.
* The local model translates. Qwen3 4B wrote most words well and a few wrongly. Read the Arabic pages before you approve them; ask for another word with a wish.
* The PDF holds pictures of the screens, so its text cannot be searched. It needs Microsoft Edge or Chrome on the AAI computer.

## Version 2.3.0

* The detailed design in pieces works for ASP.NET Core only. The other generators do not know bookings, limits, alerts, dashboards and the assistant.
* It is a draft of a small model. In our trials with gpt-oss-20b some tables said nearly the same, some links were missing, and a field was sometimes required that should be optional. Read the tables, the roles of every step
  and the assumptions on the Blueprint page before you approve. In the autopilot mode nobody reads them.
* The fixed rules find what follows from names and sentences that they know: a period and a vehicle, an expiry date, "at least three days before". Unusual wording is not found. English texts work best.
* It takes time: without a graphics card about two minutes for a table. A design of 30 tables took more than an hour on four processor cores. A model of 20 billion parameters needs about 12 GB of free memory.
* The computer needs memory for the model and for the build at the same time. With 16 GB we saw the system stop the model during a build; AAI pauses the task and goes on when the model answers again.
* What the design cannot say is still written by the agents or by a person: maps, GPS, links to other systems, special calculations and special pages.

## Version 2.2.2

* The local model translates the words that one language lacks. Qwen3 4B translated a test list of 25 words, most of them well, but a few words wrongly (a name of a district became another word). Read the Arabic pages before you approve them. Correct a word with a wish, for example "the Arabic for Depot is المستودع".
* Codes, dates and numbers are the same on both pages. The purpose of a screen and the hints below its fields are only on the English page.
* Pages that AAI did not describe itself (older projects, pages loaded from files) are redesigned the older way: one page with both languages and a switch, one model call for each screen.

## Version 2.2.1

* A redesign draft can change colours, theme, menu, spacing, corners, text size, titles, labels, new fields and buttons, the order of fields and the kind of screen. It cannot remove a field, move single parts freely, or use a logo or picture. Such wishes are listed under "Not changed".
* The local model reads the request. This was tried with Qwen3 4B without a graphics card: 6 to 42 seconds for a request, most wishes right, in English and Arabic. A small model can misread a wish; "Changed" and "Not changed" show what it understood.
* A new draft starts from the approved screens, not from the draft before it. The earlier wishes are filled in again.

## Version 2.2.0

* `install-test-server.ps1` is for a test with ASP.NET Core and SQL Server. It needs 3 GB of free memory, or 2 GB with `-SqlMemoryMB 1024`; give this again with an update. HTTPS and access from other computers are set up by a person.
* Dashboards, alerts, defects, the manual, rights of roles that administrators change, and the assistant are generated only with ASP.NET Core and are written in the blueprint. The Application Designer has no form for them. They were tested on SQLite and SQL Server 2022, not on PostgreSQL.
* The assistant works without a language model from fixed words. With one, it was tried by hand only (Qwen 3.5 9B without a graphics card: right in English and Arabic, 35 to 40 seconds for a sentence). The first analysis of a defect by that model ran out of time, so the fixed rules answered.

* SQL Server is generated only with ASP.NET Core, and was tested with SQL Server 2022 on Linux and .NET 10. Windows sign-in to SQL Server is written but was not tested.
* Settings, authentication codes, checks in other tables, steps that move the record above, own number formats, list reports and PDF files are generated only with ASP.NET Core and are written in the blueprint, not in the Application Designer. When a field is renamed there, paths such as `trip.vehicle` do not follow; the check of the blueprint names them.
* The offline .NET package does not hold the libraries for PDF files (SkiaSharp, HarfBuzz) yet.
* Limiting people to chosen records (`data_limits`) is generated only with ASP.NET Core and is written in the blueprint, not in the Application Designer. A substitute gets the roles of the other person, not the data limits. Names of records outside the limits can still be read where a visible record refers to them.
* Refusing overlapping bookings (`bookings` in the blueprint) is generated only with ASP.NET Core. The Application Designer has no form for it yet; it is written in the blueprint. It was tested on SQLite and SQL Server 2022, not on PostgreSQL.
* The packages for builds without internet that come with the upgrade (from 2.6.2) are those of generated ASP.NET Core applications. Laravel and Spring Boot need a package made on a connected
  computer, and a package that somebody adds to an application is in none of them. The offline .NET package still holds the .NET 8 SDK.
* A reasoning model in Ollama writes its thoughts first, which can use up the whole answer. Set `"thinking": false` on the model in `config/aai.json`; the page for models has no field for it yet.

Stated plainly so nobody relies on something that has not been proven. Brought up to date for version 2.0.0
(25 December 2026).

## Version 2.0.0

* No real local model was used in the tests of this release. How good the requirements, texts and own code of your model are is unknown until the pilot.
* Generated: Laravel, Spring Boot, ASP.NET Core; React; PostgreSQL and SQLite. **Not generated**: Angular, Vue, pages made by the server, SQL Server, MySQL, Oracle, Db2. An agent can write such applications; that depends on the model.
* What the blueprint cannot express (for example a special calculation or a connection to another system) is not generated. An agent or a person writes it in the places for own code.
* A deliberate connection to outside systems in the blueprint is a note for people, not finished code.
* No multi-tenancy: companies share a database and are separated by organization level.
* There is no sandbox of the operating system, and the network barrier for commands is not a firewall. Run untrusted code under an own Windows account or in a virtual machine.
* On Linux the memory limit is looked at once a second; a very quick program can exceed it for a moment.
* AAI unloads models only in Ollama, and this was tested with a stand-in.
* Browser tests of generated applications check the main ways, not every form; every table, rule and permission is checked at the API. No video. No line coverage.
* The endurance plan ran for 30 seconds, not for half an hour. Very large tables were not measured.
* Downloads of PHP for Windows, Composer and .NET from their publishers were tested with stand-ins; the publishers' hosts were not reachable from the build computer. Preparing the package on a real Windows computer has not been done.
* .NET 8 applications are generated by the same templates as .NET 10; only .NET 10 was built.
* The agents' own Java starting point still uses Spring Boot 3.5.16, because existing offline stores hold it. That line has known weaknesses without free corrections. New Java applications should come from the generator (4.2.1).
* The gateway for connected programs was tested with its own client, not with a finished editor.

## Version 1.5.0

* Full Auto Mode was tested with scripted model answers. How often it reaches the end with a real local model is unmeasured. It does
  not make a weak model stronger: what the model cannot write after all attempts is set aside and named in the report.
* "Another model" is tried only when a second model is installed and answers.
* Full Auto Mode stops for the production release, for a decision a person rejected, and for missing tools or servers. This is intended.
* The estimate counts only steps that were measured on this installation. Before the first finished delivery there is none.
* A rule, data model or workflow that agents wrote was approved automatically. The report lists every such approval as not reviewed by a person.
* The local test server runs the application on the AAI PC. It is not a separate machine and says nothing about a real server.
* The problems panel finds syntax mistakes in Python, JSON and XML files. For other languages it shows the errors of the last compile and test run.
* The editor has no automatic completion. Files left unsaved stay only while the browser tab is open.
* "Stay signed in" is as safe as the Windows account of the PC. On a shared PC leave it off.
* The new Arabic texts were written without a native speaker. The new screens were checked in Chromium, not yet in Edge on Windows.

## Version 1.4.1

* Designing screens in small groups was tested with the 33 real driver stories and scripted answers, not with a real local model.
  Quality and duration on the target PC are unmeasured: 20 screens need about 24 model answers. At the pace of task #104 (one to two
  minutes for a short page) that is one to three hours.
* The model describes fields, tables, buttons and messages, and AAI draws the page. A layout outside form, list, details, approval
  and analytics is not possible this way. A change request can change and add screens and set the look, not remove a screen or place one field freely.
* "The stories name data that the screen does not show" is found by comparing words, so it can miss a field or name one too many.
* Arabic labels come from the model. AAI checks that they are Arabic, not that they are right.

## Version 1.4.0

* Database scripts for SQL Server, Oracle and Db2 were written from their documentation and never run on a real server.
* AAI does not check yet that a finished application follows the approved data model, rules and workflows.
* The check of the stories works with fixed rules and lists of words. It finds the same sentence with another number, but not
  two sentences that contradict each other in different words. No finding does not mean that the stories are right.
* A data model is approved as a whole, not table by table. A stand-in cannot decide rules, data models and workflows.
* Code from rules and workflows comes in Python, JavaScript and Java only.
* The new Arabic texts were written without a native speaker. Findings and mistakes in models are in English.

## Version 1.3.1

* Requirements written epic by epic were tested with scripted answers, not with a real local model. Quality and duration on the
  target PC are unmeasured; a request with 38 epics needs several hundred model answers.
* Operations without a story are found by comparing words, so the list can miss one or name one too many.
* Template text is recognised by its form ("[Description of ...]", "TBD", "User Story 1"). Vague but real sentences are not refused.
* The reasons given by the check of a file with requirements are in English.

## Version 1.3.0

* Segregation of duties knows who started a delivery and who changed files in AAI's workspace. It cannot know about changes made
  outside AAI, for example with another editor in the project folder. The approval of the release still covers the exact files.
* Two AAI servers on one database need different computer names. On SQLite they must be on the same computer.
* The new Arabic texts were written without a native speaker. Inputs and results of the agent contracts are in English.

## Version 1.2.0

* **Fully automated mode is only as good as the model.** Nobody reads the requirements, stories, tests and design before they
  are used. AAI checks their form and sends a thin breakdown back, but it cannot know what you meant. Failed builds, tests
  and security checks still stop the work.
* Before 2.5.0 the debugger stopped at lines in Java and Python only. Lines inside a nested Java class cannot be chosen. Java test
  debugging was tried with Maven 3.9 and Surefire 3.2, on Linux.
* Runs from the workspace use a copy of the project and end when AAI stops. An application or debugger that nobody looks at
  for four hours is stopped.
* A step of an agent that is paused while its model writes is repeated after "Resume the agents".
* The new Arabic texts were written without a native speaker.
* The TFS types "Epic, Issue, Task" were tested with a test double that answers like Azure DevOps, not with a real server.

## Version 1.1.0

* **Not measured here:** the user's own PC, a graphics card, models larger than 3 billion parameters, a real TFS, Active
  Directory, Exchange or SQL Server, and real microphones and loudspeakers. None of them exists in the build environment.
* **A very small model still cannot finish most programming tasks alone.** The figures for a 3 billion parameter model
  are in the acceptance report. AAI stops wrong work from being accepted; it cannot make a weak model write good code.
* **No operating system sandbox.** A build tool that an agent may run can still execute scripts of the project, with the
  rights of the Windows user who runs AAI. This cannot be closed safely within the present design: it needs a separate
  low-privilege account, a virtual machine or a container. See item 5.
* Tests of PHP, Node.js and .NET applications count as one result for the whole suite. AAI cannot yet say which single
  test file passed there, as it does for Python.
* A Java application on "This PC as the test server" uses a database in memory, so its test data is gone after a new
  deployment.
* The history of agent steps grows with use. AAI does not delete it by itself, because it is evidence.
* Requests with a foreign `Host` header are answered. The sign-in cookie belongs to the real address, so this gives no
  access. In server mode the reverse proxy should accept only the real name.
* The new Arabic texts were written without a native speaker and need a reading by one.

## Not verified
1. **The enterprise acceptance test has NOT passed.** The first real run (Bus Trip, gpt-oss-20b and Qwen3-8B on a
   4-core CPU machine without GPU) was not accepted: see `docs/verification/BUS_TRIP_ROOT_CAUSE_ANALYSIS.md`.
   The platform corrections are in this build; the repeat run needs the GPU server
   (`docs/GPU_SERVER_RECOMMENDATION.md`). Agent quality with stronger models is unmeasured until then.
2. The program and its test suite run on Windows Server in the automatic tests, and version 1.0.26 runs on a user's
   Windows PC. The full installer and the upgrade are installed and tested there too. Windows Credential Manager and a
   double-click on the `.cmd` files are not part of the automatic tests.
3. Prerequisite detection of installed programs (registry, `Program Files`, `vswhere`) was not tested on a PC that has
   all of them.
4. Arabic UI strings were written by the developer and need review by a native speaker.

## By design in this build
5. **No OS-level sandbox.** Agent commands are restricted by the policy engine (argv only, executable
   allowlist, workspace confinement, minimal environment, proxy blackhole) but they run as the AAI user.
   An allowlisted build tool (e.g. `mvn`, `npm`) can still execute project-defined scripts. For untrusted
   repositories run AAI under a dedicated low-privilege Windows account or VM. A container/AppContainer sandbox
   is in the backlog.
6. Network blocking for agent commands is best-effort (proxy variables point to a dead port); a program that
   ignores proxy settings can still open sockets. Use Windows Firewall rules for hard isolation.
7. Code intelligence is regex/heuristic based (symbols, references, imports), not compiler-accurate.
   Impact analysis can miss dynamic calls (reflection, DI by name, dynamic SQL).
8. SQLite suits a single PC or a small team server; server mode can use PostgreSQL (item 41).
9. Sign-in through a directory is described in item 40.
10. HTTPS is not built in; server mode must sit behind a TLS reverse proxy (IIS/nginx). Default bind is 127.0.0.1.
11. Every agent's tools are built, but 11 agents need a connection to a real system first (see the Agents page) are listed but unavailable and fail honestly if assigned.
17. The TFS adapter was tested only against a REST test double; it supports personal access tokens, not
    Windows (NTLM/Kerberos) sign-in. Test plans/test results sync is not built yet.
18. Browser automation was verified with Chromium on Linux and on Windows Server. The browser
    snapshot is heuristic (selectors from data-testid/id/name/text) and may miss controls inside iframes or
    canvas-drawn screens.
12. The 50 agents are logical roles over 7 capability profiles; they share one harness. Specialisation comes
    from instructions, tools and models, not separate code bases.
13. Context compression does not summarise: it shortens older observations and then drops the oldest
    exchanges (keeping the task statement and the last six messages); very long tasks can lose detail.
14. `fastapi`/`starlette` pull in `opentelemetry-api` (API only, no exporter, no network). It is listed in the SBOM.

19. The platform verification stage (`verify_app`) needs the application to provide `docs/aai/run.json` and
    `docs/aai/access_matrix.json`; it opens pages with Playwright (Python, or Node.js as fallback). Without a
    browser it fails instead of passing. It checks pages, sign-in, every access rule with every role, claimed
    files, traceability and tests; it does not yet generate and run a full business-workflow script by itself
    (that remains the system-test agent's job, checked by the test report).
20. The starters give Python, PHP, Node.js and .NET applications sign-in and roles from the first day, and Java has its
    own foundation. An application with another framework uses that framework's own security; the gate's kit check
    applies only where a kit exists.
21. The agentic coding benchmark skips tasks of a language that is not installed (recorded as skipped, never as
    passed).

## Operational
15. Closing the browser does not stop agents. The service keeps running until stopped; the optional idle
    monitor (off by default) stops it only when there is no active work, no session and no recent heartbeat. To stop everything use `STOP_AAI.cmd` or the kill switch.
16. Benchmarks used a synthetic repository (TEST_RESULTS.md); real enterprise code with very large files is
    skipped above the configured size limit (default 1 MB per file).
19. The delivery pipeline was verified end to end with the scripted model test double, a TFS test double and a
    local deployment command. With a real local model, the quality of specifications, code and tests depends on
    the model; the gates (validation, verification commands, verdicts, human approvals) stop bad output from
    passing silently but cannot make a weak model produce a good application.
20. Deployment uses the organisation's own deployment command (e.g. a PowerShell script publishing to IIS);
    AAI does not ship IIS/Tomcat-specific deployers.
21. Stage titles and messages from the server are English only for now.
22. While a deployment or load test is running (minutes), other pipeline actions wait for it to finish.
23. Voice input needs a speech model copied onto the PC: a faster-whisper (CTranslate2) folder in
    `home\models\whisper\` or a sherpa-onnx Whisper folder in `home\models\sherpa-whisper\` (or an offline voice
    package). Models cannot be downloaded offline. English recognition was measured with real recordings and
    sherpa-onnx Whisper (see VOICE_MODEL_BENCHMARKS.md); faster-whisper models could not be fetched in the build
    environment and were not measured. The microphone works on `http://127.0.0.1` and on HTTPS; browsers block it
    on plain HTTP from another computer. Recording uses ScriptProcessorNode, which Chrome/Edge mark deprecated but
    still support.
24. The help widget's channel token is visible to anyone who can open the delivered page. It identifies the
    channel; it is not authentication. Origin checks and the rate limit reduce abuse, and answers come only from
    the public documentation set. Users must be able to reach the AAI server (team server mode with HTTPS);
    the delivered app's Content-Security-Policy must allow the AAI server for script and connect.
25. The support assistant's answer quality depends on the local model and on the documentation written during
    delivery; it retrieves by keywords (no embeddings) and may miss answers phrased very differently.
26. Database connections: SQL Server, Oracle and MySQL code paths were not tested against real servers here
    (SQLite and PostgreSQL were). SQL Server has no read-only session switch, so use a read-only login there.
    SQL Server TLS options and Windows (integrated) authentication are not supported yet. DB2 is not built.
27. AI stand-ups: agent answers to free-form questions need a local model and were verified only with the model
    unavailable (the agent then says so). Spoken replies use installed Windows voices through the browser and
    were not verified on Windows 11; Arabic needs the Windows Arabic speech pack. Action-item publishing was
    verified only against the TFS REST test double. Stand-up minutes PDF uses the installed Edge (verified with
    Chromium here). Meeting turns are generated from execution history; a project with no recorded activity has
    nothing to report.
28. Spoken replies: Piper voices are not bundled (copy voice files into `home/models/piper` or import a voice
    package). Real voices were measured here (en_US-ryan, en_US-lessac, en_US-amy, ar_JO-kareem) but not rated by
    human listeners. The public Piper voices include an Arabic male voice but **no Arabic female voice**; use the
    Windows Arabic voice (unverified) or a custom voice. Piper (piper-tts) is GPL-3.0 licensed and some voices are
    non-commercial (en_US-ryan: CC BY-NC-SA 4.0): legal review before AAI is distributed outside the organisation.
29. Development Workspace: verified in Chromium with a scripted model; not yet on Windows 11 or with a real local
    model. Chat instructions were verified with the rule planner (no model); the local-model planner's quality is
    unknown. There is no graphical dependency graph and no live terminal streaming. Files over
    5 MB are not opened or checkpointed. Edits are refused while an agent task of the project runs (no merging).
30. Windows: the package was tested once on Windows Server 2022 (CPU only, llama.cpp, 1.5B model). The fixes from
    that test (wheels, C++ runtime, browser detection, unattended install, uninstaller) were verified on the Linux
    build host only, not yet re-run on Windows. Not yet tested: Windows 11, Ollama on Windows, 7B+ models, GPU, a
    real microphone, minutes export on Windows. Removing the old C++ runtime problem for llama.cpp needs the DLLs
    copied next to `llama-server.exe` by hand.
31. Local LLM Manager: verified on the Linux build host with a fake llama-server and a scripted test double only.
    Not yet run against a real llama.cpp, Ollama or vLLM, on Windows 11, or with a GPU. vLLM is detected but not
    started by AAI (no native Windows build). GPU figures need NVIDIA `nvidia-smi`. The benchmark suite has 20
    tasks: it ranks models for these tasks only, and no real model's results exist yet. Queue figures count only
    requests from this AAI service.
32. E-mail: tested only against a local SMTP test server without encryption. STARTTLS, SSL, sign-in and a real
    Exchange or other company mail server are not yet tested. Plain-text mail; report attachments up to 15 MB in total. Approval links
    need `public_base_url` and the reader must be able to reach AAI (server mode); approving by replying to the
    e-mail is deliberately not supported.
33. Load testing: the built-in engine sends GET requests only (no sign-in, no POST flows); use a JMeter plan or k6
    script for those. JMeter and k6 were tested with stand-in executables, not the real tools. Load from one PC
    is limited by that PC; it is not a distributed load test.
34. CI and deployment: Jenkins and TFS builds tested only against REST test doubles. GitLab, GitHub Actions and
    TeamCity is supported since 2026-12-04 (REST test double only). Jenkins pipelines that wait for input are not handled. TFS release pipelines
    (classic releases) are not used; deployments run the administrator's own command.
35. Business functions: HTTP calls support no-auth, basic and bearer only (no NTLM/Kerberos, no form sign-in), and
    responses are shown as text. Functions are entered as JSON; there is no guided form yet.
36. Command Center: answers to known questions come from the database; record text (task titles, messages) stays in
    the language it was written in, so Arabic mode can show English record text. Other questions need a local model.
37. Reports: Excel files carry no logo; PDF needs the installed Edge or Chromium. Charts are bar charts only.
38. Security testing of generated applications is static (source rules, bandit, semgrep with local rules, .NET
    vulnerable packages) plus the access check of every role on the running application. There is no full dynamic scan. semgrep and dotnet run only if installed on the PC.
39. Source control: push uses the remote's own credential helper; tested with local repositories only, not against
    TFS Git, Azure DevOps Server or another Git server. TFVC is not supported.
40. Enterprise sign-in was tested against LDAP and OpenID Connect test doubles, not a real Active Directory or
    Keycloak. Directory accounts cannot sign in with a local password. SAML is not supported.
41. Server mode can keep AAI's data in PostgreSQL (verified with PostgreSQL 16), but 80 concurrent users have not
    been load-tested on a server (8 at the same time were, see the acceptance report). Record-level and field-level policies cover tasks, approvals, defects, support tickets, change
    requests and projects; other records (pipelines, files, reports) follow project-level access only. Policies
    filter what the API returns; the database itself has no row-level security.
42. Patches are checked against a SHA-256 published through an approved channel; they are not code-signed. Apply and
    roll back need AAI stopped.
43. Maps use AAI's own renderer (no Leaflet or OpenLayers): points, lines and polygons over raster MBTiles, pan and
    zoom, no editing, no vector tiles, no routing. Positions are never estimated.
44. The transport demonstration is a seed (requirements, rules, data matrix, synthetic data, map layer); the
    application is produced only by a real-model pipeline run, which has not been done.
45. The acceptance utility has not been run on Windows 11. Its manual steps record the tester's answer and are
    reported as `confirmed`/`rejected`, separately from checks the utility executed.
46. ActiveMQ / AMQ (STOMP), Red Hat Fuse / Camel (Jolokia) and IBM DB2 were verified only against test doubles.
    Only STOMP is supported for messaging (no OpenWire, AMQP or MQTT); Jolokia access is read only. DB2 needs the
    `ibm_db` wheel, which exists for Windows only, so DB2 connections are not available on a Linux AAI server.
47. The delivery flow (epics to production, design redesign loop, technology details, F1 manual) was verified with
    the scripted model double and a TFS test double. It has not been run with a real local model, so the quality of
    stories, mock-ups, code and manuals on a real 300 to 700 page application is unmeasured.
48. Uploaded mock-up images reach the UI/UX agent as a description only when a vision-capable local model is
    configured; without one the agent gets the designer's text and the file names, and AAI says so.
49. The help site and PDF are generated from the manual Markdown with a deliberately small converter (headings,
    lists, tables, code, bold/italic, in-page links, screenshots from `docs/aai/screenshots/`).
50. The narrated manual videos (one English, one Arabic) are slides with spoken narration: each slide is a section's
    screenshot (or its key points) and the offline Piper voice reads the section. They are not screen recordings of
    the application being used. A video is made only when the Piper voice of that language is in `models/piper`;
    without it the "Publish the user manual" stage succeeds with a warning that says which voice is missing (set
    `pipeline.manual_video.fail_without_video` to `true` to make it stop instead). Verified with synthetic test voices;
    the sound of the real English and Arabic voices has to be checked on the target PC.

## Voice orchestrator (added 2026-12-05)

51. **No physical microphone, speakers, Windows 11, Edge or GPU were available.** Browser voice checks used
    Chromium on Linux with a fake microphone playing recorded or synthetic WAV files. Every voice acceptance test
    and all six demonstrations that need real hardware are listed as open in VOICE_TEST_RESULTS.md.
52. **Arabic recognition accuracy on real speakers (MSA, Gulf, mixed with English terms) is unmeasured**: no
    Arabic recordings with reference text were available. Only synthetic Arabic speech was recognised.
53. Benchmarks ran on a 4-core cloud container, not the target PC or GPU server. Run `aai voice-benchmark` there.
    80 concurrent voice conversations have not been demonstrated; one CPU cannot serve that many.
54. Recognition is per utterance (the browser detects the end of the turn, then the whole turn is recognised), not
    word-by-word streaming; dictation is recognised in ~20 s pieces. Speech output is streamed sentence by sentence.
    Transport is HTTP with long-polling, not WebSocket/WebRTC.
55. Measured end-to-end latency used a stand-in LLM that answers instantly; with a real local LLM its time to the
    first sentence adds to the 0.5–1.4 s measured.
56. Voice application operations need business functions registered for the project and a local LLM to choose
    the function and fill its parameters; the Bus Trip "create a trip" example was not run with real APIs.
57. In stand-ups, "skip" and "mute" an individual agent by voice are not separate commands; Stop speaking stops the
    current speaker and the manager can ask the next agent by name.
58. The public chatbot widget of generated applications has no voice; generated applications can use the AAI voice
    API with an AAI account. Distributed speech workers (several servers) are not built; one AAI process hosts the
    models.
59. Speaking style (emotion, tone) is not supported by Piper voices.
