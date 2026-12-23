# Scaffold-then-fill for Java / Spring Boot plan items

Since V1.0.26 fix v10, AAI builds each development plan item of a Spring Boot project itself, from fixed
templates. The local model gets only two small, checked questions. Before this, the coding agent ran an open-ended
tool loop, and with a small local model it rarely produced code that compiled (task #39 on the intranet PC saved one
source file in 110 steps).

## What happens for one plan item

1. The kind of screen comes from the item id: `-create`, `-list`, `-details`, `-edit`, `-delete`, or a status change
   such as `-approve`, `-reject`, `-submit` or `-close`. The entity name comes from the rest of the id (`trip-details`
   gives `Trip`).
2. **Model, question 1** (skipped when an earlier item already created the entity): the entity's fields, returned as
   JSON. Names must be Java identifiers, and types must be one of String, Long, Integer, Boolean, BigDecimal,
   LocalDate or LocalDateTime. If no usable reply comes back, the keys of the test data are used instead.
3. **AAI writes** the entity (JPA), its repository, the item's service and REST controller (`/api/<entity>s`), and unit
   tests for both (JUnit 5 + Mockito, with no Spring context, so they run offline). All of it compiles as written.
   It also writes the `@SpringBootApplication` class if there is none, and adds missing starters (web, data-jpa,
   test, H2) to pom.xml.
4. **Clean-up:** the model's earlier files that do not compile, classes with the same name in another package, and
   earlier tests that fail are moved to `docs/aai/quarantine/task-<n>/`. They are kept there, not deleted. Files of
   items already marked done are never moved.
5. **Model, question 2:** business-rule checks from the item's acceptance criteria, as `if (...) { problems.add("..."); }`
   statements on the entity's getters. They go into the marked region of the service's `check` method, and are kept
   only if the project still compiles and its tests pass.
6. The task's verification (`mvn verify`) runs. If it passes, the item is saved as done with its files and tests. If
   it fails, the coding agent continues from the real Maven output.

## Whole-app tasks and Retry (fix v11)

- A development task that names no item (the stage's first "Build the application" task, or one retried on its own)
  scaffolds every open item in plan order, dependencies first: items not done (todo, doing, blocked) and items marked
  done whose files AAI cannot verify.
- Retry on a failed Development stage with blocked items reopens them and starts the stage afresh, so each item
  gets its own task (done claims are revalidated first).
- Plan entries about the task itself, such as `task-27 · Build the application ...`, are ignored and dropped.
- A whole-app task cannot finish while plan items are still open, even when its stage had already failed.

## Epics without a plan item (fix v12)

When every plan item is done but the user stories have more epics than the plan has items, AAI adds a create and
a list item (with the epic's stories) for each epic no item covers, and builds them like the others. An epic whose
entity is already built (for example "Trip Management" when trip items exist) is not added again.

## Application foundation and app verification (fix v14)

The app verification (`verify_app`) starts the application, signs in as a test user of each role, checks the access
rules, opens each approved screen and reads the test results. A scaffolded app had none of that, and Java test
results were never read, so every story was reported as "tests not run". AAI now writes the foundation itself
(`aai/harness/java_app.py`), after each scaffolded item and again just before the app verification:

- `config/SecurityConfig.java`: form sign-in at `/login`, access rules per endpoint from the item's stories (admin
  always allowed), and one test account per story role (`<role>.test`, password `Test-<role>-2026!`). The test
  accounts exist only when the app runs with `AAI_TEST_USERS=true`, which only the verification sets. A
  SecurityConfig written by someone else is kept.
- `static/index.html` and `static/screens/<screen>.html`: a page per approved mock-up, with its `data-help-id`.
- `docs/aai/access_matrix.json` and `docs/aai/run.json` (build with `mvn package`, start `target/app.jar`, an
  in-memory H2 database whatever `application.properties` names). AAI always rewrites run.json for these apps, and
  the model may not change it.
- Java test results come from `mvn test` and the Surefire reports, per test class.
- A run.json `login.form` must be true or false, and true needs `username_field` and `password_field`.
- A whole-app recovery task on a scaffolded app whose build and tests already pass writes the foundation and ends
  (found on the PC: #57 spent its steps inventing a run.json). A cancelled recovery task resumed by Retry does
  the same.

## Browser check without Playwright's Chromium (fix v15)

The app verification opens every page in a browser. When Playwright's own Chromium is not installed (an offline PC
cannot download it), AAI uses Microsoft Edge, which every Windows 10/11 PC has, or Google Chrome. Set the variable
`AAI_BROWSER` to the path of a Chromium-based browser to choose one.

## Favicon (fix v16)

Edge asks every site for `/favicon.ico` by itself, and the 404 failed the browser check on the PC. The foundation
now serves a small icon, a favicon 404 is never counted as an application error, and a failed resource in a
browser finding names its URL.

## Business rules and the code review (fix v17)

On the PC every AAI:RULES block was empty while story coverage said 100 %. The valid sample sets Boolean flags such
as `isDuplicate` to true, so the model's checks failed the tests and were removed. Rules across records, such as
duplicate bookings or scheduling conflicts, could not be written at all. The code review (#59) never finished,
because the model was left to explore hundreds of drafts, caches and quarantined copies.

- `aai/harness/java_rules.py`: the model answers with single-record checks plus `unique` and `no_overlap`, and AAI
  writes the Java and a test for each. Rules go into the create (or update) service of the story's entity, starting
  with `// AAI rules for <story ids>`. The sample is retried with false flags before checks are dropped.
- A story whose acceptance criteria state a rule ("prevent", "duplicate", "conflict", "overlap", "at most", ...)
  that no such block implements is reported as partial by the app verification and as a high issue by the review.
  A whole-app development task writes the missing rules first.
- `aai/harness/driven_review.py`: for scaffolded apps the review is driven by AAI. Fixed checks run first (rule gaps,
  passwords in configuration). Then each source file is shown to the model with line numbers, one at a time, with
  a fixed JSON answer format. AAI writes docs/aai/CODE_REVIEW.md, verdict FAIL on any high issue, and lists the
  files the model could not review. If more than a quarter could not be reviewed, the task fails rather than
  passing. `AAI_DRIVEN_REVIEW=all` uses it for every project, and `0` turns it off.
- Listings leave out design drafts, design caches, quarantine, backups and build output. `read_file` on a missing
  path names the same file elsewhere in the project.
- A person's Retry on a pipeline row starts the automatic fix cycles afresh.

## Test server on this PC and the system test (fix v18)

- On a blocked or failed "Deploy to the test server" row, an administrator can press "Use this PC as the test
  server". AAI defines the project's test target (`aai/integrations/local_deploy.py`). It builds the jar, copies it
  to `.aai_deploy/test/`, stops only the copy it started itself, and starts the new one on
  http://127.0.0.1:18080 (this PC only) with the test accounts and the in-memory H2 database. Data is not kept
  between deployments. It waits for /login, then the pipeline's health check and load test run. "/" answers 302
  (to sign-in) without a session, which counts as up.
- The system test stage ("Automated functional, UI (Playwright), API and security tests on the test server") is
  run by AAI for scaffolded apps (`aai/quality/system_test.py`). The app verification's checks run against the
  deployed URL (evidence under docs/aai/evidence/test_server/), and TEST_REPORT.md gives each test case its story's
  result. The report states that test-case steps were not executed one by one; manual testing covers them.
- A different server: define a deploy_target on the Integration page instead, and that one is used.

## Turning it off

Set the environment variable `AAI_SCAFFOLD=0` before starting AAI. Without the scaffold, the agent loop builds Spring
Boot items as before.

## What it does not do yet

- The screen pages are the approved mock-ups served as static pages; they are not wired to the REST API.
- Gradle projects, Jakarta EE, and stacks other than Java are not covered.
- An item that is not one of the kinds above is treated as a details screen.

## Working screens and UTF-8 (fix v19)

Found on the intranet PC with the app on the test server: every screen was the approved mock-up copied as a static
page. The Arabic text was garbled because no charset was declared, the forms saved nothing, and screens with no
backend looked the same as built ones. AAI now generates the screens from the code it scaffolded (aai/harness/java_ui.py):

- **One page per approved screen.** The screen's entity comes from its id, the same way as for plan items. The page
  has a form that saves, a list of saved records, edit, delete, status actions, or lookup by number, depending on the
  endpoints that exist. When the server refuses a save, its reasons are shown, because scaffolded controllers now
  answer 400 with `{"problems": ...}`. Controllers from earlier versions are upgraded in place.
- **Screens with no endpoint** are marked "Not built yet" (`data-aai-built="false"`). The app verification and the
  system test report each one as a major finding, which does not block.
- **Shared layout.** There is a header, navigation with the mock-ups' titles, a home page of screen cards with no
  API list, and English (the default) or Arabic with a switch. The Arabic names come from the `-ar` mock-ups. The
  approved mock-ups stay in `docs/aai/mockups` (from v34 the app has no copies of them and no link to them).
- **UTF-8.** Every page declares `<meta charset="utf-8">`. application.properties gets
  `server.servlet.encoding.charset=UTF-8` and `force=true`. The verification fails a page whose text is UTF-8 read
  as another encoding.
- **CSRF.** The generated security keeps CSRF tokens off and sets the session cookie to `SameSite=Strict`, so another
  site cannot send requests with the user's session. The pages call the API from the same origin.
- **The form is really submitted.** `window.aaiSelfTest()` fills the form with sample values, saves through the page,
  and looks for the record in the list. The app verification and the system test run it in the browser, then confirm
  the record through the API. If the sample record is refused by a business rule, that is reported as major. If the
  save fails or the record is missing, that blocks.
- **Getting the new screens onto the test server.** "Use this PC as the test server" writes AAI's current screens
  before it builds. After a deployment, row 18 offers "Deploy again on this PC", which redeploys and runs the system
  test and the stages after it again.

## Testers' defects are worked on and reported back (fix v20)

Found on the intranet PC: a tester rejected the manual-testing sign-off with a defect note. Development restarted
with a whole-app task, its build passed, and AAI wrote the foundation and ended the task without reading the note.
The same app then came back for sign-off.

- Each rejected sign-off records a defect in the pipeline (`defects` in its context), numbered, with the tester and
  the note. A rejection made before this version is picked up from its note.
- A whole-app task with testers' defects still writes the foundation and screens. It then gives the defects to the
  model to fix in the code, instead of ending.
- When development succeeds, each open defect is marked "code changed in task #N" or "NOT FIXED, task #N changed no
  code". The next manual-testing sign-off lists every earlier defect with that result, so the testers can check
  each one.
- Signing off clears the testers' notes, so later development tasks no longer get them.

## AAI's own files, empty writes and old findings (fix v21)

Found on the intranet PC (#64): after a tester rejected the sign-off, the development task spent its steps changing
SecurityConfig.java from `{noop}` test passwords to an encoder. Its writes changed nothing, or only a line ending.
SecurityConfig.java is written by AAI and rewritten at every verification. The finding came from an earlier code
review that had already passed, but the restart had set the review back to pending, so its old note was sent again.

- **Old findings.** A stage's findings are not sent to development again once that stage has passed after them
  (`PipelineEngine._open_notes`). New notes carry their time. For older notes, the last restart's record decides.
- **AAI's own files.** write_file and edit_file refuse the files AAI writes (security, test users, screens and their
  shared files), with a message that says why. The code review does not give these files to the model.
- **Test passwords** in AAI's SecurityConfig are BCrypt hashes (a `PasswordEncoder` bean), not `{noop}`.
- **Empty writes.** A write or edit that changes nothing but spaces, tabs or line endings is reported as "Nothing
  changed". It does not reset the no-progress stop, and it does not count as "code changed" for a tester's defect.

## Repairing a scaffold the model broke, and keeping a passing build (fix v23)

Found on the intranet PC (#64): a development task started with a passing build. In 70 steps the model rewrote the
scaffolded TripApprovalCreateController so it no longer compiled, and added TripService, a TripValidationService
that always returns true, and two tests beside the scaffold. It also tried 7 times to edit SecurityConfig.java
after being refused. Retry on the task page resumed the old task at step 30, with out-of-date instructions.

- **Repair** (`java_restore.restore`). A development or recovery task on a scaffolded app whose build fails first
  puts every scaffolded file back from AAI's template for its plan item. Services keep their AAI:RULES block, and
  service tests keep the rule tests. Extra Java classes go to `docs/aai/quarantine/task-<id>-restore/`. Files of done
  plan items, the application class, and other code's endpoints, entities and configuration stay. If the build
  needs a moved class, every moved class goes back. The task's summary and the model's first message say what was
  restored.
- **A passing build stays passing.** When a task starts with a passing build, AAI copies src/ and pom.xml to
  `.aai_green/task-<id>/`. If the task ends with a failing build, AAI puts that copy back, keeps the attempt in
  `docs/aai/quarantine/task-<id>/attempt/`, and ends the task with "NOT FIXED". That does not count as code changed
  for a tester's defect.
- **What the model may change.** In a scaffolded app the model edits services (the business rules) and tests. It
  does not edit the controller, entity and repository templates, and it adds no new application classes. Those
  writes are refused with a message saying where the change belongs. After 4 refused attempts to change AAI's
  files, the task stops (and the build is checked as above).
- **Retry.** Retry on a whole-app development task, on its row or on its task page, starts a new task with the
  current instructions instead of resuming the old one.

## Repairing pom.xml, stopping instead of guessing, and Retry from anywhere (fix v24)

Found on the intranet PC (#64, after v23): pom.xml had gained maven-surefire-plugin and maven-failsafe-plugin
3.0.0-M5. The offline Maven repository does not hold them, so `mvn -o -q verify` failed before compiling, the v23
restore had nothing to put back, and the broken build went to the model, which failed at step 76. Retry then resumed
the old #64 at step 70: the task page's Retry went through the orchestrator, which did not ask the pipeline.

- **pom.xml repair** (`java_restore.fix_pom`, `maven_pom.drop_plugins`, `maven_pom.rebuild`). When the build output
  shows a pom.xml problem (a plugin or dependency that can't be resolved offline, invalid XML, a missing version, a
  wrong Spring Boot parent or Java version), AAI first removes the plugins and dependencies it can't use and corrects
  versions. spring-boot-maven-plugin only loses its version, which the parent manages. If that is not enough, AAI
  rebuilds pom.xml from its Spring Boot 3.5.16 template, keeping the groupId, artifactId and the dependencies the
  parent manages. If a rebuild doesn't help either, the previous pom.xml goes back. Each change leaves a copy in
  `docs/aai/backups/`, and the jar stays `target/app.jar`.
- **Then the full restore** (fix v23) runs, and a scaffolded service whose AAI:RULES block no longer compiles gets an
  empty block (the old file is kept in quarantine; the rules are written again from the stories).
- **pom.xml is AAI's.** In a scaffolded Java app the model can't change pom.xml, in development and recovery tasks.
- **Recovery tasks** get the same limits and put-back as development tasks (both are build agents).
- **Stop instead of guessing.** If AAI's own repair can't get a passing build, a whole-app task stops at once with
  "AAI stopped this task without giving the broken build to the model", and the end of the build output.
- **Retry from anywhere.** Retry of a pipeline's whole-app development task, on the row or on the task page, and for
  a task first started before v23, starts a new task with the current instructions. An item task still resumes.

Checked with real offline Maven on a scaffolded copy: #64's combined damage (the 3.0.0-M5 plugins, the broken
controller, four extra classes), an unknown dependency and one without a version, invalid XML, parent 2.7.99 with
Java 1.8, compiler plugin 3.99 with a repository, spring-boot-maven-plugin 9.9.9 without finalName, and broken code
in a business-rule block. All built and passed after AAI's repair, with target/app.jar.

## A whole-app task with a passing build finishes by itself (fix v25)

Found on the intranet PC (#68, after v24): v24's repair gave the task a passing build, and all 11 plan items were
done. The model's finish at step 1 was refused, because no tool had been used yet. An old code-review finding about
SecurityConfig.java (a file AAI writes) kept the task open. The model then spent its steps on version checks,
duplicate decisions and refused edits to that file.

- **Findings about AAI's own files.** When every file the sent-back findings name is one AAI writes itself
  (SecurityConfig, screens), a whole-app task with a passing build writes the foundation and ends as succeeded
  without the model. The summary names those files. The pipeline's "you changed no code" check doesn't refuse
  such a finish either. Findings that name a file the model may change, or name no file, still go to the model.
- **A correct finish is accepted.** A whole-app task that starts from a passing build (and has no tester defect)
  may finish at step 1. Its finish still runs the build check.
- **Sooner stops on the passing build.** Such a task ends after 10 steps without a code change (it was 25). In any
  build task, 3 refused edits to AAI's files end it (it was 4). Both stops run the build: if it passes, the task
  succeeds; if the model broke it, AAI puts back the passing copy and reports NOT FIXED.
- **Tester defects are unchanged.** With a "[manual_testing]" defect the model must look first, gets the usual 25
  steps, and the defect is marked code changed or NOT FIXED at the next sign-off.

## The application starts as well as builds (fix v26)

Found on the intranet PC: after v24 rebuilt pom.xml from AAI's template, row 14 (Platform verification) failed with
"The application exited with code 1 while starting", after 3 fix cycles. In the template, H2 was test-only. The
tests passed, but run.json starts target/app.jar on H2, and the jar had no H2 driver ("Cannot load driver class:
org.h2.Driver"). The row showed only the exit code, and the model could not change pom.xml anyway.

- **H2 is in the jar.** The template uses scope runtime. `java_app.ensure_pom` moves H2 out of test or provided
  scope, and adds spring-boot-starter-web, -data-jpa and -validation when they are missing. Without the web
  starter, the jar builds and its tests pass, but the application exits at once. ensure_pom runs at the start of
  every development or recovery task on a scaffolded app, after each pom.xml repair, and before each platform
  verification.
- **The real cause is shown.** When the application stops or doesn't answer while starting, the finding (the row,
  the report and the fix cycle) carries the cause from docs/aai/evidence/server.log: Spring Boot's "APPLICATION
  FAILED TO START" description, or the last "Caused by:" line.

Checked with real offline Maven: the 8 damaged copies (fix v24) were repaired, and each one's target/app.jar was
started with run.json's settings. All 8 started; before this fix, 4 of them stopped.

## The form test meets the business rules (fix v27)

Found on the intranet PC: platform verification failed on /screens/trip-recording.html. The form test set every
Boolean to false, and the rule "Trip must be approved" refused that record, correctly. AAI's own refused request
was then counted again as a blocking browser error, and three fix cycles were spent on a rule that was right.

- **Valid values.** For each field a business rule reads, the form test uses the value of the record that the
  service's own tests call valid (`sample()` in the create service test). That includes Booleans such as
  "approved". Its marker goes only into text fields that no rule reads. Other fields are filled as before.
- **A real refusal still fails, with its cause.** If the form refuses that valid record, the finding is blocking:
  "a record the service's own tests call valid". If the valid record needs a status the form cannot set (a new
  record starts as DRAFT), the finding says that no user can save a record through the screen. If AAI cannot tell
  which values the rules accept, the refusal is reported but doesn't block.
- **No double count.** The failed request of AAI's own form test is judged by the form check only, not also as a
  browser error on the page.
- The system test (row 19) runs the same checks, so it gets the same fix. The load test (row 20) only reads pages.

Checked with a real browser and offline Maven on a copy whose TripApproval rule needs approved = true. Before this
fix, it produced exactly the PC's findings (a blocking browser error plus the form refusal). Now the record is saved
and the gate passes. A copy whose valid record needs status APPROVED fails with the "no user can save" finding.

## No console windows on Windows (fix v27)

Found on the intranet PC: a black cmd.exe window kept blinking over the browser while AAI worked. The AAI service
runs detached, without a console, so Windows opened a new console window for every console program it started
(Maven through mvn.cmd, java, git, the test server). `aai/winproc.py`, loaded with the aai package, gives every
process AAI starts the CREATE_NO_WINDOW flag, unless the caller set its own flags (the launcher's detached start
keeps its own). Output capture, timeouts and stopping are unchanged.

## Screens in AAI's enterprise design (fix v28)

Found on the intranet PC: the user expected the built application to look like the UI/UX Design page's draft #26
(an enterprise redesign draft, which was never approved). The test server still showed a page deployed before v19,
and the v19 screens used a plain layout of their own.

- The generated screens now use the draft's design system:
  - a dark side menu with an icon for each screen, and a "Not built yet" tag on screens that aren't built;
  - a top bar with the English/Arabic switch and Sign out, and breadcrumbs that show whether the screen is built;
  - white cards on a light background, with the draft's colours.
- A screen with a list shows a selected-record panel, a search box, a status filter, and the table of real saved
  records with View and action buttons. Its form is a two-column card. A details-only screen finds a record by
  number and shows it in the selected-record panel.
- A screen that isn't built keeps the same layout, with a "Not built yet" banner and a link to its approved design.
- The verification reads the parts of each built page in the browser (by data-testid) and reports, without
  blocking, a part its approved mock-up has that the page lacks: navigation, a table, a search box, a status filter,
  a selected-record panel or a form.
- No approval step is needed for the look. It comes from AAI's screen template, not from which design is approved.
  The "Approved design" link on each screen still shows the approved mock-up from docs/aai/mockups/.

## One language at a time, the app's name, and real approvals (fix v29)

Found on the intranet PC: in English the menu, home cards and titles were Arabic (the approved mock-ups are
Arabic only), in Arabic the field labels, table headings, statuses and the app name ("Application") were English,
and nothing could approve a trip: Trip Approval records all stayed DRAFT.

- Every name has an English and an Arabic form (`aai/harness/app_words.py`), offline: the project's
  `docs/aai/translations.json` (`{"app": {"en": ..., "ar": ...}, "terms": {"Trip Id": "رقم الرحلة"}}`), the
  English/Arabic pairs of its design drafts, AAI's glossary, then word-by-word composition. An Arabic-only mock-up
  title gives the Arabic name; the English name then comes from the screen id. Statuses (DRAFT, APPROVED, ...) and
  action buttons are shown by name in the page's language.
- The app is named from `translations.json`, the requirements' title or project line, or the Maven project name.
- The app verification reports, as a major finding, every screen with a name that has no Arabic form ("language").
- An approval screen (its id says approval or authorization, or its mock-up has Approve and Reject buttons) gets
  `POST <api>/{id}/approve` and `/reject` (`aai/harness/java_approval.py`). Only a pending record can be decided
  (409 otherwise). Only the roles whose stories speak of approving, and admin, may decide; with no such story, admin
  alone. The buttons are on the record's row and in the selected-record panel.
- An entity with an approved flag and a key the approval entity has too (approved + tripId) gets the flag from the
  approvals when a record is created (`ApprovalLink`); the form shows it as "filled from the approval".
- The form self-test approves the saved record on an approval screen, and gives a record that needs an approval
  one first. A failing Approve is a blocking finding.
- The saved records show when a screen opens (v28 loaded them only after a save).

## The user manual and the support runbook are written by AAI (fix v30)

Found on the intranet PC (#88, "Write the user manual"):
- the model sent its own shortened history ("[955 chars; read the saved file if needed]") as the Arabic manual three
  times and looped on list_files;
- on its second attempt it wrote docs/aai/user_manual.md, which on Windows is USER_MANUAL.md, so the 151-line manual
  became 40 lines about one screen;
- both versions described things the application does not have ("maximum 10 trips", a "Number of Seats" field,
  archiving and rescheduling);
- its search for data-help-id answered with AAI's saved copy in .aai_green.

Now, for a scaffolded Spring Boot application:
- rows "Write the user manual" and "Production support runbook" are written by AAI from the application
  (`aai/pipeline/manual_writer.py`), with no model;
- the manual has one section per approved screen (anchor = data-help-id), with the screen's names, fields, buttons,
  search and filter, the business rules' own messages, the screen's messages, the roles allowed (access_matrix.json)
  and steps, in English and Arabic; a screen that is not built says so; the screenshots are the verification's;
- the runbook lists the technology, how to start and stop, the configuration (secrets not shown), the API and its
  roles, monitoring, common incidents and the last verification's findings;
- for any other application the documentation agent writes them as before;
- every agent: searches and listings leave out .aai_green, .aai_deploy and other AAI folders, and a write to a name
  that differs only in capital letters from an existing file is refused.

## v31: narrated videos are a warning; the voice engine's crash names its cause

Found on the intranet PC (row 24): the help site and both PDFs (62 sections each) were published, but the row failed
because Piper crashed while loading (0xC0000005) in both languages, and the message always blamed an old Microsoft
Visual C++ runtime and told the user to install the Redistributable, which needs an administrator.

Now:
- a missing video is a warning on "Publish the user manual"; a missing help site or PDF still fails it
  (`pipeline.manual_video.fail_without_video: true` restores the old stop);
- the native-library check (`aai/native_probe.py`) imports numpy, onnxruntime, piper.espeakbridge and piper one by
  one in a child process that first reports whether the processor offers AVX2 and which msvcp140.dll it loaded; a
  crash names the library that crashed and the cause: no AVX2, a runtime older than 14.40 (with its path and
  version), or neither (the library itself, for example a damaged or blocked file);
- a failed check is repeated after 30 seconds, and at once when the row is retried, so no restart is needed;
- the patch installer copies AAI's own C++ runtime 14.51 into runtime\python when a file there is missing or older
  (`aai/prereq/vc_runtime.py`). Windows loads that copy before System32's, so no administrator and no
  Redistributable are needed; the messages now say so.

## v33: the trip lifecycle screens (cancel, reschedule, archive, history, statistics, notifications)

Found on the intranet PC: Trip Archiving, Trip Cancellation Rescheduling, Trip History, Trip Notifications and Trip
Statistics stayed "Not built yet". They are actions on a trip or views over trips, not record types, so no plan item
made anything for them.

Now `aai/harness/java_lifecycle.py` builds them for a scaffolded app whose record types share a key (tripId, in two
record types at least). Every record with the same tripId is the same real trip, whichever screen saved it; a trip
with a recording record is finished. The rules are the ones the user chose on 23 December 2026:
- only an admin cancels, reschedules or archives (SecurityConfig and access_matrix.json); every role sees the screens;
- cancelling and rescheduling need a reason; a finished, cancelled or archived trip cannot be cancelled or rescheduled;
- a new date must pass the business rules of a new record (the create services' `check`), otherwise nothing
  changes; the trip's approvals go back to Pending, so it cannot be recorded until approved again;
- only a finished or cancelled trip can be archived; nothing is deleted; a cancelled or archived trip takes no new
  records on any screen;
- history: every create, approve, reject, cancel, reschedule and archive, with who, when, before and after;
- notifications are inside the application only: a user sees what others did to the trips they created, an admin
  sees every change made by others;
- statistics: per status, and per month of the trip date with approved, rejected, cancelled and rescheduled.

AAI also writes stories US-LC1 to US-LC5 with detailed acceptance criteria and test cases TC-LC*-* (v32 format), a
done plan item `<subject>-lifecycle`, and a JPA test that names them. These stories are not sent to Azure DevOps.
The files carry the application foundation's mark, so the model cannot edit them and AAI rewrites them.

## v34: no "Approved design" link in the app

The user asked for the "Approved design" link (Arabic: التصميم المعتمد) at the bottom of every page to be removed.
The pages no longer show it, and the app no longer ships copies of the mock-ups under `/screens/design/`: a
redeploy deletes the copies earlier versions wrote. The approved mock-ups stay in `docs/aai/mockups`, where the
design check of the app verification, the manual and the UI/UX pages read them. A screen that is not built says so,
and that its approved design is kept with the project's documents.
