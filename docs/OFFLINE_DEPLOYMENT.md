# Offline deployment

For a computer or network without the internet. Three parts travel on an approved medium: AAI's installer, the package with development tools, and a model.

## 1. On a computer with the internet

```
RUNTIME_MANAGER.cmd new-key C:\keys\office
RUNTIME_MANAGER.cmd stage D:\carry --os windows --apps laravel,spring,aspnet --sign C:\keys\office --allow-network
```

`stage` downloads exact versions with everything they need, compares checksums, looks every package up in the OSV database, lists licences in `PACKAGES.csv`,
builds the reference applications **without** the network from what it collected, and signs the manifest. It stops when the proof build fails.
Read `PACKAGES.csv` before you carry it over: AAI lists licences, a person accepts them. Details: [OFFLINE_DEPENDENCIES.md](OFFLINE_DEPENDENCIES.md).

Not in this package: PostgreSQL, Edge or Chrome, and models. Carry their official installers and files with their checksums. PostgreSQL is not needed for
trials (SQLite).

## 2. Carry

Medium, malware scan and approval as your organisation prescribes. Keep the private key on the first computer; only `office.pub` travels, by another way.

## 3. On the computer without the internet

1. Install AAI ([INSTALLATION_GUIDE.md](INSTALLATION_GUIDE.md)).
2. Copy `office.pub` to `development_tools\trusted_keys\` in AAI's folder. From then on AAI refuses packages without this signature.
3. `RUNTIME_MANAGER.cmd verify-bundle E:\carry`, then `RUNTIME_MANAGER.cmd install-bundle E:\carry`. No administrator rights are needed.
4. Page **Technology**, card **Offline packages**: what was installed, signature, checks.
5. Connect the model ([LOCAL_LLM_MANAGER.md](LOCAL_LLM_MANAGER.md)).

A package with a known serious weakness or an open licence question is refused until a person installs it with `--accept "reason"`; the reason is recorded. A file with
a malware finding or a wrong checksum is never installed.

## 4. Proof

Unplug the network. Create a project, open the Application Designer, take the HRMS example, approve, generate, verify. The build must pass.
AAI and its commands never download anything by themselves: package managers run in offline mode, and other traffic of commands goes to a closed proxy address.

## 5. Delivering an application

A delivery ends with a package for the target server: program, database steps, settings example, `docs/DEPLOYMENT.md`, backup scripts. The target needs PHP, Java or
the .NET runtime, a web server with HTTPS and PostgreSQL. The first production release always waits for a person who did not start the delivery.
