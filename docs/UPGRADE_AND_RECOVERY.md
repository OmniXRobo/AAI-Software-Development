# Upgrade and recovery

## Upgrade

1. Finish or pause running tasks. 2. Unpack `AAI_V2.6.11_Upgrade_Installer.zip`. 3. Double-click `APPLY_PATCH.cmd` (Linux: `bash apply.sh /path/to/AAI`).
4. Press Ctrl+F5 in the browser.

It is the same tool as before. It checks its files and the database, makes a backup, installs, starts AAI and says SUCCESS or FAILED. Running it again does no harm.

New in the database: migration 25 only adds tables and columns for AI teams, and existing projects stay with a single agent. Before it runs, AAI also keeps a copy of the data file as `aai.db.before-v25`. A delivery that is running keeps the way it began: generators are used from the next delivery on, or when you choose a
generated technology in the Application Designer.

## Back to the earlier version

`ROLLBACK_PATCH.cmd` puts the program files back. Data stays, with the work done since. Tables that the older version does not know are ignored by it. To have the data of before as well, restore the
backup that the upgrade named in step 5.

## When something stops

| What | What AAI does | What you can do |
|---|---|---|
| AAI or the computer stops during a task | Continues from the last saved step at the next start | Nothing |
| Model does not answer | Tries again, then the next model of the route; the delivery waits instead of failing | Start the model server; page **LLM** |
| Build or test fails | Repairs up to five times with a record of each | Read the record on the delivery page; change the text of the task; continue |
| An agent changed the wrong thing | A checkpoint exists from before | **Workspace**, Checkpoints, Restore |
| Generation touched a changed file | Your file stays; the new one is beside it as `.aai-new` | Compare and merge |
| Blueprint change was wrong | Older versions stay | **Application Designer**, Versions, Restore as draft |
| A migration fails at the start | It is undone as a whole and AAI does not start with half a change | Send the log; go back with `ROLLBACK_PATCH.cmd` |
| Database damaged | The upgrade refuses to continue | `RESTORE_AAI.cmd` with the last backup |

## Backup

Automatic each day, seven kept (`backups` in Settings), and with `BACKUP_AAI.cmd`. A backup has the database, settings and agents. Project folders only with the option on the Backup
page. Passwords and keys are never in it; after a move to another computer enter them again.
