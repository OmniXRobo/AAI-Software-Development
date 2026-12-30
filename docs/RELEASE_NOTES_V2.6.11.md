# AAI Software Factory 2.6.11 (code patch-065)

An agent fills an application with demo data. It contains everything of [2.6.10](RELEASE_NOTES_V2.6.10.md).

## What is new

* **Demo Data Agent.** Open **Delivery Pipeline**. At the step **Deploy to the test server** press **Fill with demo data**. The agent fills every empty table of the application: dropdown lists, master data, and transactions with their lines and papers.
* **The records fit together.** People, places, routes, vehicles, dates and amounts agree with each other. Transactions lie in the days around today, and most have gone through their workflow: some are new, some approved, some finished, a few refused or cancelled. Every name has its Arabic form where the table has a field for it.
* **It works as people do.** Four demo people, `demo.officer`, `demo.manager`, `demo.director` and `demo.auditor`, enter and approve the records through the application. So all rules and permissions apply, and every record has its history. They have the first password of the test server.
* **What is there stays.** A table that has records is left as it is. If you stop the agent, press the button again and it goes on where it was.
* **No AI model is needed.** An application with 176 tables gets about 2,400 records in less than a minute on our computers. Only a list that AAI has no words for is put to the local model.
* **A report** below the button shows the records and states of each table, and why a table stayed empty.

It works the same with ASP.NET Core, Laravel and Spring Boot. How to use it: [user manual](USER_MANUAL.md), part 6b.

## Limits

* It fills only applications that AAI generated from a blueprint, and only on the test server of this PC. It never writes to production.
* It uses the first password of the test administrator. If you changed that password, the agent stops with a message.
* It fills empty tables only. There is no button that takes the demo records out again. For an empty application, restart the PC, delete the folder `.aai_deploy/test/data` of the project and deploy it to the test server again.
* The records are made up. Names, telephone numbers, plates and document numbers belong to nobody.
* Tables of a trade that AAI does not know get general entries, unless the local model gives better ones. Look through the lists before you show them.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards. Step 7 can take a few minutes.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
