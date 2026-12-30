# AAI Software Factory 2.6.9 (code patch-063)

A complete project moves to another computer as one ZIP file. It contains everything of [2.6.7](RELEASE_NOTES_V2.6.7.md).

## What is new

* **Export.** The page **Delivery > Export and import** saves a project from A to Z in one file: prompts, requirements, stories, rules, data model, screens, test cases and results, code, documents, deliveries, tasks, approvals, conversations, defects, history, earlier versions of files, Git branches, and the data entered in the test application.
* **Import.** The same page on another computer checks the file, shows what is in it, and adds the project as a new one. Projects that are there do not change. If something is wrong with the file, nothing is added.
* **Going on with the work.** Nothing starts by itself. **Resume** continues a delivery at the step where it was. The page lists what to do on the new computer, such as entering the passwords of connections.
* **Readable without AAI.** The ZIP holds the project folder as it is, and `PROMPTS.md` with everything that people asked for.

How to do it: [user manual](USER_MANUAL.md), part 6a. What is protected and how: [security guide](SECURITY_GUIDE.md).

## Limits

* Both computers need 2.6.9 or later. A file from a newer version than the one on the other computer is refused with a message.
* The project is copied, not kept in step. Go on with it on one computer only, because work from two computers cannot be joined.
* Not in the file: accounts, passwords of connections, downloaded libraries and build results. The models of the other computer do the work there, so results can differ.
* If numbers of the project are in use on the other computer, all its numbers are raised by the same amount, for example task 12 becomes task 1012. Links go on working. Numbers inside written texts stay as they were.
* The test application does not run after the import until you deploy it there. Data of a database server outside the project, such as SQL Server, is not in the file. The data that AAI's own test server keeps is.
* A file that another program has locked is named on the page and is missing in the ZIP. Stop the application and create the file again.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later, on both computers. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards. Step 7 can take a few minutes.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
