# AAI Software Development V1.0.26 (11 December 2026)

The first release after the V1.0.25 consolidation. It is delivered two ways; use **one** of them:

| File | Use it when |
|---|---|
| `AAI_Software_Factory_Patch_001.zip` + `.sha256` | You already run V1.0.25 and want to keep everything as it is. Updates 44 application files only. |
| `AAI_Software_Development_V1.0.26_Installer.zip` + `.sha256` | A fresh PC, or a full reinstall/upgrade. Offline, no administrator rights, own Python 3.12.10 included. |

## What changed since V1.0.25

* **Fixes to the V1.0.25 code**:
  * Model calls could fail with "no such table". This is now a proper database migration.
  * The administrator's retry setting is honoured again.
  * Ollama is no longer reloaded on almost every call.
  * Rolling back a patch that has database changes no longer corrupts the open database. This was found while testing this release.
* **Bus Trip platform fixes (PR 9)**:
  * Completion needs evidence.
  * Development builds the plan one item at a time and calls in the recovery agent when an item is stuck.
  * A model outage pauses the task instead of failing it.
  * Agent tools are safer, and there are security foundation kits.
* **No-admin portable runtime**: Java, Maven, Node, Gradle and .NET from official ZIPs, through transfer bundles with checksums. See `PORTABLE_RUNTIME_NO_ADMIN.md`.

## Applying the patch (existing V1.0.25)

1. `STOP_AAI.cmd`
2. Check the checksum: `(Get-FileHash .\AAI_Software_Factory_Patch_001.zip -Algorithm SHA256).Hash` must equal the
   `.sha256` file.
3. From the AAI folder:
   `runtime\venv\Scripts\python.exe -m aai --home home patch upload C:\path\AAI_Software_Factory_Patch_001.zip --sha256 <checksum>`
   then `... patch apply <id printed by upload>`. A data backup and a copy of every replaced file are taken first.
4. Copy the new `RUNTIME_MANAGER.cmd` (delivered beside the patch) over the one in the AAI folder. The patch only
   updates the application, and the new file adds `stage`, `verify-bundle` and `install-bundle`.
5. `START_AAI.cmd`. The UI and `/api/health` report 1.0.26.
6. Undo if needed: `STOP_AAI.cmd`, then `... patch rollback <id>`. This restores the files and the data backup.

If `patch upload` reports "Patches are applied in order: the next one is 00N", this PC has a different patch
history. Send that message and a matching patch will be built.

Note on dependencies: the patch cannot add Python packages. V1.0.26 pins `opentelemetry-api==1.45.3`, because 1.46
makes FastAPI answer every request with HTTP 500. If AAI answers HTTP 500 after the patch, use the installer.

## Installing (fresh or upgrade)

Extract the ZIP and run `INSTALL_AAI.cmd` as a normal user. An existing `home` folder (projects, accounts, settings,
TFS records) is kept, and an old Python environment is moved aside, not deleted.

## What was actually tested, and what was not

Tested here (Linux build environment):

* Full suite: 324 passed, 7 skipped, plus the UI script and render checks.
* **Patch**: on a simulated V1.0.25 installation with an existing project and task, the patch:
  * uploaded with the checksum and was verified;
  * applied (44 files, data backup taken);
  * started with version 1.0.26 in the API and the UI page loading, the project and task kept, and the new
    migration present;
  * rolled back to 1.0.25 with the data restored and the database integrity check "ok";
  * applied again.
* **Installer**:
  * every one of its 1,489 files matches `MANIFEST.json`;
  * the application wheel is 1.0.26;
  * all 32 pinned dependencies have Windows wheels;
  * an offline install plan for Windows/Python 3.12 resolves 66 packages from the included wheels alone;
  * the NuGet Python package matches NuGet's published SHA-512;
  * no databases, settings or credentials are inside.

Not tested: running `INSTALL_AAI.cmd` on Windows (fresh and upgrade over V1.0.25), the patch on the real
intranet PC, the Linux server installer, live local-model generation, Angular builds and live TFS.

## Rebuilt 11 December 2026 (evening), after the first Windows install

The first installer stopped at step 6 with "An existing AAI process may be running (PID ...)". The cause was an
old pid file. `aai stop` ends the server process outright, so the server never deleted that file, and Windows later
gave the same process id to another program. The rebuilt installer works like this:

* If the id belongs to this AAI (its own Python), it stops AAI and continues.
* If the id belongs to any other program, it leaves that program alone, removes the old file and continues.

`aai stop` / `STOP_AAI.cmd` now makes the same check before ending anything, and it removes the file afterwards.
The patch and installer above were rebuilt with this fix. They have new checksums.

## Rebuilt 12 December 2026, after the second Windows install

The installer then stopped at step 7 with "Expected exactly one AAI application wheel". The cause: the installer
copies its `wheels` folder over the existing install folder and never removed files, so the
`aai_software_factory` wheel from an earlier install stayed next to the new one, and step 7 counted two.

* Step 6 now mirrors `wheels\` from the package, which removes wheels left by earlier versions. `wheels\` only
  holds installer files; projects, approvals, TFS settings and databases live in `home\` and are not touched.
* Step 7 picks the wheel whose version matches `MANIFEST.json`, removes any older application wheel, and if none
  fits, names the wheels it found.

Checked here: the step 7 logic ran in PowerShell 7.4.6 against four folders (old + new wheel, one wheel, none,
only old wheels) with the expected result each time; `install.ps1` parses with no errors; the full suite gave
325 passed, 7 skipped; the rebuilt package has 1489 files that all match `MANIFEST.json`, holds one application
wheel (1.0.26), and resolves 66 packages offline. The upgrade patch is unchanged.
Not tested: running the installer on Windows (robocopy `/MIR` is a Windows command and could not run here).
