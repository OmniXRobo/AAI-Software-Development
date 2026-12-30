# AAI Software Factory 2.6.2 (code patch-056)

A computer without internet can build the ASP.NET Core applications that AAI makes. It contains everything of [2.6.1](RELEASE_NOTES_V2.6.1.md).

## What was wrong

* AAI made the application, but the npm packages of its user interface and some NuGet packages of its server part were in none of the offline packages. The build stopped with `ENOTCACHED` or `NU1101`.
* AAI took that for a fault of the code and gave it to the development agent. The agent cannot bring packages. It emptied the npm cache and wrote files that do not belong to the application.
* "Icons in the menu" and "enterprise" or "premium" pages were not understood as wishes for a new design, so no draft was made.

## What is new

* **The packages come with the upgrade.** `APPLY_PATCH.cmd` checks 225 packages against their SHA-256 and puts them into `development_tools\caches` (step 7). They fit applications with PostgreSQL, SQLite or Microsoft SQL Server, with and without PDF.
* **Missing packages are looked for before the build.** AAI names what is missing and which file brings it, starts no agent, and goes on by itself in the Fully automated mode when the packages are there.
* **A delivery that had this problem repairs itself once.** What the agents changed since then goes to the folder `.aai\earlier_application` of the project, with a checkpoint before it, and the application is written again as it was made. Files of people stay.
* **No agent can delete the packages** of the computer (`npm cache clean`, `dotnet nuget locals --clear` and similar).
* **Applications that an agent builds on Windows start.** They were built with the settings for Linux and stopped with "The time zone ID was not found".
* **Smaller upgrade package:** it holds the files once and no longer once for every patch number.
* **Redesign:** the wishes "icons in the menu" and "premium" (also "enterprise", "professional") are done. Far fewer menu entries have the plain folder icon.

## What was tested

* The packages alone, without internet: applications with PostgreSQL/SQLite and with SQL Server were built and their own tests passed. The workflow `app-packages` does it on Windows with the .NET package of AAI, without administrator rights and with the network closed for `dotnet.exe` and `node.exe`.
* All 225 packages were looked up in the vulnerability database OSV on 29 December 2026: nothing was found.
* A delivery with files that agents had changed, deleted and added goes back to the generated application, and a file of a person stays.

## Limits

* The packages are for ASP.NET Core applications. Laravel and Spring Boot applications need a package made with `runtime_bundle stage --apps` (docs/OFFLINE_DEPENDENCIES.md).
* A package that a person or an agent adds to an application is not in it.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works; the packages stay. Press Ctrl+F5 once afterwards. The installer is larger than before (about 320 MB), and step 7 can take a few minutes.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
