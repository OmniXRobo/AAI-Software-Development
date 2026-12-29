# AAI Software Factory 2.5.0 (code patch-052)

The Development Workspace becomes a place to edit, compile and debug code by hand, with an assistant that really changes code. It contains everything of [2.4.1](RELEASE_NOTES_V2.4.1.md).

## Code editor

* A real code editor: colours, find and replace, folding, matching brackets, completion of words, and mistakes underlined in the text.
* **Format** puts HTML, CSS, JavaScript, TypeScript, JSON, XML, Java, PHP and C# in order.
* A file whose lines are squeezed together is shown in order when it opens. The file itself changes only when you save.

## The assistant fixes code

* Until now a request such as "fix the login" was answered with the history of tasks, and no code changed. Now the assistant proposes a change to the files.
* AAI compiles the change in a copy of the project first, and shows the old and the new lines. You accept or refuse it, and you can take it back.
* After a failed run, **Fix it with the assistant** sends the error along.

## Compile and debug

* PHP applications and tests stop at a line and show their values, with Xdebug.
* .NET applications and tests do the same with netcoredbg.
* Both debuggers come with the upgrade for Windows. Nothing has to be downloaded or set up.
* .NET projects build without internet again on a computer whose NuGet has never been online: NuGet asked the internet for known faults, and the build failed.
* Compile, test and debug work for applications in a folder of the project, such as the `backend` folder of applications that AAI generated. Before, AAI took those for Python.
* One .NET test file can be run alone.

## What was tested

Compile and test ran with generated Java, .NET and PHP applications; stopping at a line ran with all three, with the real debuggers. The editor and the assistant were tested in Chromium with a scripted model. All of this ran on Linux. **Not tested yet: a real local model for the code changes, and the workspace on your Windows PC.**

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
