AAI SOFTWARE FACTORY - UPGRADE TO VERSION 2.10.0 (code patch-070)
===============================================================

TO INSTALL (Windows): unpack this ZIP anywhere and double-click APPLY_PATCH.cmd.
TO INSTALL (Linux):   unpack it and run  bash apply.sh /path/to/AAI

No administrator rights and no internet are needed. It works on versions 1.1.0 to 2.6.12 and on every 1.0.26 installation,
with or without the later patches.

What it does: finds AAI (%USERPROFILE%\AAI_Software_Factory, or the folder this one is unpacked in, or %AAI_ROOT%),
stops it, checks the files against their SHA-256 and the database for damage, takes a backup of your data, installs,
starts AAI and tells you SUCCESS or FAILED with the reason. Running it again is safe: it only checks.

Finish or stop running agent tasks first if you can. A task that was running starts again after the upgrade.

AFTER INSTALLING: open AAI and press Ctrl+F5 once. Your projects, pipelines, sign-offs, users and settings are kept.
A pipeline continues at the row where it was. An approved document that was changed since is approved again before the next
deployment. Whoever started a delivery cannot approve its production release, and AAI never releases to production
without a person. If you work alone, add a second user with the role Release manager.
NEW IN 2.10.0: AAI makes a whole application from one prompt with a local model such as Qwen, offline: shorter steps for the
model, nothing lost between the agents, and days of people, such as annual leave with a limit in a year. The database of AAI
stays at version 26.
SINCE 2.9.0: pages for daily work in ASP.NET Core applications that AAI generates: one page that creates a record with all its
lines, work lists for each role, a map, plan and reality side by side, a falcon that plans with you in English and Arabic, F1
manual and F2 videos, and Entity Framework Core classes. AAI writes the requirements package from the blueprint. The database of
AAI stays at version 26.
SINCE 2.8.0: AAI Commander, the falcon at the top of every page. Speak or type a whole request in English or Arabic, check the
text, press Send and then Start Project. Commander writes the project instructions, leads the agents, has defects corrected and
tells you the real result. F1 opens the manual at the page you are on, F2 the training videos. Nothing else to install: without
speech models it works by typing. The database goes to version 26: tables are added, nothing is removed.
SINCE 2.6.12: safety checks between people, vehicles, routes and times in ASP.NET Core applications that AAI generated: rest and
working hours, kind of licence, experience, training, defects, equipment, closures, inspections. In Fully automated mode a delivery
whose application lacks them is made again once by itself. A person still approves the production release.
SINCE 2.6.11: the Demo Data Agent. Delivery Pipeline, step "Deploy to the test server", button "Fill with demo data": it fills the
dropdown lists, the listing tables and the transactions of an application that AAI generated. What you entered stays.
SINCE 2.6.10: AAI writes the user manual of an application that it made itself, in English and Arabic. A delivery whose AI model
is still trying to write the manual, or failed at it, goes on by itself.
SINCE 2.6.9: Delivery > Export and import saves a complete project as one ZIP file and adds it to AAI on another computer: prompts,
requirements, screens, code, test cases, tasks, approvals, history and test data. Install this version on both computers.
SINCE 2.6.7: the test server on this PC gets the person "tester" with every role, so you see every page of your application at
once. The administrator reads on the first page how other people get their pages. A long menu across the top fits in one line.
SINCE 2.6.6: "Use this PC as the test server" builds ASP.NET Core applications on Windows. A delivery whose test deployment
failed tries it once more by itself after the upgrade.
SINCE 2.6.5: the code review of an application that AAI made reads the code that people or agents changed, and no longer leaves
the model alone with hundreds of files. Agents that write code cannot change an approved document any more. A document that one
of them replaced comes back from a checkpoint.
SINCE 2.6.4: the browser checks of an application with the menu across the top find its pages. A delivery that stopped at them
writes its application again by itself and goes on.
SINCE 2.6.3: AAI works also when the npm settings of your Windows account name a wrong cache folder, and no agent can change
these settings any more.
SINCE 2.6.2: the npm and NuGet packages of the ASP.NET Core applications that AAI makes are in this package. Step 7 checks and
installs them (a few minutes). A delivery whose build stopped for want of them goes on, and what agents had changed because of
it is undone; those files are kept in the folder .aai\earlier_application of the project.
SINCE 2.6.1: long details about the technology of a project have the full width of the card on the page Projects.
SINCE 2.6.0: a new project can be developed by a team of AI members with separate roles instead of a single agent. The single
agent stays the default, and your existing projects stay as they are.
SINCE 2.5.1: very large projects. AAI makes the application itself also when a project has more than 5,000 acceptance criteria,
and it takes tables, workflows and roles from detailed requirements. A delivery that stopped for this reason goes back to the
design by itself. Files that an agent had begun by hand are kept in the folder .aai\earlier_application of the project.
SINCE 2.5.0: the Development Workspace has a real code editor with a Format button, an assistant that changes code after your
yes, and debugging of PHP and .NET applications.
SINCE 2.4.1: every page is aligned, and long pasted prompts, task results and documents are shown with headings, lists and
tables instead of one block of text.
SINCE 2.4.0: the page Connections > Share with Claude. Switched on by you for one project, it keeps a copy of the history and
the application in your private GitHub repository, so that Claude can look at errors without screenshots. It is off until then.
SINCE 2.3.1: a design makes ONE screen first. Look at it on the page UI/UX Design, change it or approve it, and AAI makes all
the others like it, several at a time. A redesign draft can be approved there, and all its screens can be saved as one PDF.
SINCE 2.3.0: AAI writes the detailed design of a large application itself, with the local model and without internet:
tables, fields, workflows, access, checks, alerts, reports and manual.
SINCE 2.2.2: a redesign keeps the English menu and pages in English and the Arabic menu and pages in Arabic, with one
menu, and takes minutes instead of hours.
SINCE 2.2.1: "Create a redesign draft" on the page UI/UX Design asks which changes you want, makes them, and says what it
could not change.
SINCE 2.2.0: ASP.NET Core applications can use Microsoft SQL Server and have data limits for people, bookings without
overlaps, dashboards, Excel and PDF, defects, a manual that answers questions, and an assistant that never decides.
SINCE 2.1.0: Application Designer, tab Screens. Drag components onto a form, try the real screens with sample data, and
compare proposals for improvement before you accept them. Applications that you generated before stay as they are. When
you generate one of them again, it gets the new look; files that you changed are kept.
SINCE 2.0.0: the page Application Designer. Laravel, Spring Boot and ASP.NET Core applications are written by generators from the
approved blueprint, without a language model. A delivery whose development has not started yet waits when there are unapproved drafts of rules with logic, data models or
workflows. Approve or reject them on their pages.

TO UNDO (Windows): double-click ROLLBACK_PATCH.cmd.
TO UNDO (Linux):   bash rollback.sh /path/to/AAI
The program files go back to the version you had. Your data stays as it is, with the work done since the upgrade.
(An earlier version does not know second factors, stand-ins and roles of your own: it asks for the password only, and a
person who has only such a role can do nothing until you give a built-in one.)
(The C++ runtime files of step 6b stay; they are only newer copies.)
If you want your data as it was before the upgrade too, use RESTORE_AAI.cmd with the backup named in step 5.

What is new, and what was tested: docs\RELEASE_NOTES_V2.10.0.md in your AAI folder.

A log of each run is saved in AAI's home\logs folder (patch_installer_*.log).
