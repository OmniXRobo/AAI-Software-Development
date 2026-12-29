# Java, Maven, Node.js and .NET on the intranet PC without administrator rights

## The problem

AAI's coding agent must compile and test the code it writes (for Bus Trip: Java 17, Maven, Angular). The intranet
PC has none of these tools, and their normal installers (`.msi` / `.exe`) ask for administrator rights.

## The solution in one paragraph

The JDK, Maven, Node.js, Gradle and the .NET SDK are also published by their makers as plain ZIP files. A ZIP is
just a folder of files: unpacking it into a folder that belongs to you (inside your user profile) needs **no
administrator right**, writes nothing to the registry and changes no system settings. AAI then puts those folders
at the front of `PATH`, and sets `JAVA_HOME`, **only for the build commands it starts itself**. Nothing else on the
PC sees them, and removing them is deleting a folder. Because the intranet PC has no internet, the ZIPs are
downloaded once on a PC that is allowed to download (the "staging PC"), checked, and carried over with a manifest
that the intranet PC re-checks.

```
 Staging PC (internet)                         Intranet PC (offline, normal user)
 ─────────────────────                         ───────────────────────────────────
 RUNTIME_MANAGER.cmd stage D:\Bundle ...  ──►  copy D:\Bundle (USB / share)
  • downloads official ZIPs only               RUNTIME_MANAGER.cmd verify-bundle D:\Bundle
  • checks each against its publisher's        RUNTIME_MANAGER.cmd install-bundle D:\Bundle
    checksum (SHA-256 / SHA-512)                • re-checks every SHA-256
  • optional: fills an offline Maven            • unpacks into ...\AAI_Software_Factory\development_tools
    repository for your project                 • AAI's agents now find java, javac, mvn, node, npm
  • writes TRANSFER_MANIFEST.json
```

## A ready bundle for Windows (made on 11 December 2026)

`AAI_Portable_Runtime_Windows_x64.zip` (about 312 MB) in the project files, with its `.sha256` file beside it. It holds:

| Tool | Version | Origin (checked against the publisher's checksum) |
|---|---|---|
| Eclipse Temurin JDK 17 (LTS) | 17.0.21+9 | github.com/adoptium/temurin17-binaries (`.sha256.txt`) |
| Apache Maven | 3.9.11 | archive.apache.org (`.sha512`) |
| Node.js LTS with npm | 22.24.0 | nodejs.org (`SHASUMS256.txt`) |
| Offline Maven repository | Spring Boot 3.5.16 stack | Maven Central, filled by a real build (see below) |

The offline Maven repository was filled by running `mvn -B verify` on a Spring Boot 3.5.16 project with web, JPA,
validation, security, OAuth2 resource server (OIDC), actuator, SQL Server JDBC, Flyway (with SQL Server), H2 and the
Spring test starters. That is the Bus Trip stack. A second offline build of the same project, run with
`mvn -o` from only this repository, passed (2 tests, jar built). If a generated project adds a library that is not
in this list, Maven offline stops with a clear "missing artifact" message. Then make a new bundle from that project
(see "Making your own bundle").

Not included: the .NET SDK, which has its own package (next section), and Gradle. The staging command downloads Gradle
on your staging PC (`--tools gradle`).

## A ready .NET package for Windows (made on 24 December 2026)

`AAI_Portable_Runtime_DotNet_Windows_x64.zip` (about 490 MB) is a second package. It is installed beside the first one
and changes nothing in it. Unpack it in Downloads, on the Desktop or next to the AAI folder, then press **Retry**.
It needs about 2.5 GB of free disk space while it is installed; the downloaded files can be deleted afterwards.

* **Microsoft .NET SDK 8.0.428** for Windows x64, with the ASP.NET Core and desktop runtimes. It comes from Microsoft's
  own SDK image on mcr.microsoft.com, pinned by its digest.
* **356 NuGet packages** from nuget.org, listed with their SHA-256 in `tools/dotnet_packages.lock`: Entity Framework
  Core 8.0.34 (SQL Server, SQLite, PostgreSQL, in memory), Dapper, JWT, OpenID Connect and Windows sign-in, Identity,
  Swagger, Serilog, FluentValidation, ClosedXML, and the test tools xUnit, NUnit, MSTest, Moq and NSubstitute.
* A project that asks for an older version of one of these gets the newer version that is in the package, with a warning.
  A library that is not in the package cannot be restored without internet. NuGet then names it (NU1101 or NU1102).
* .NET 8 left Microsoft's support on 10 November 2026: it gets no more security updates. AAI's .NET starting point still
  uses it. Projects for .NET 6, .NET 9 or later and .NET Framework cannot be built with this package.

`python tools/make_dotnet_bundle.py --out DIR` makes the same package again on a connected machine. The workflow
`dotnet-bundle` makes it on Windows and builds and tests projects with it, without internet and administrator rights.

## The packages of generated ASP.NET Core applications

`AAI_App_Packages_DotNet_Windows_x64` holds the 225 npm and NuGet packages that an ASP.NET Core application made by AAI needs. It is inside the
upgrade installer from 2.6.2 on, and step 7 installs it. `python tools/make_app_packages.py --out DIR --zip` makes it alone on a connected
machine with Node.js; unpack it in Downloads, and AAI finds it. The NuGet files are listed with their SHA-256 in `tools/app_packages.lock`, the
npm files in `aai/generators/react/package-lock.json`. The workflow `app-packages` builds applications with it on Windows without internet.

## Steps on the intranet PC

1. Copy `AAI_Portable_Runtime_Windows_x64.zip` to the PC. Check that it is intact (PowerShell, no admin needed):
   `(Get-FileHash .\AAI_Portable_Runtime_Windows_x64.zip -Algorithm SHA256).Hash`. It must equal the value in the
   `.sha256` file.
2. Right-click, then Extract All, for example to `D:\AAI_Runtime` (a short path is best, see "Limits").
3. In a normal Command Prompt, go to your AAI folder (`%USERPROFILE%\AAI_Software_Factory`) and run:
   ```
   RUNTIME_MANAGER.cmd verify-bundle D:\AAI_Runtime\AAI_Portable_Runtime_Windows_x64
   RUNTIME_MANAGER.cmd install-bundle D:\AAI_Runtime\AAI_Portable_Runtime_Windows_x64
   ```
   `install-bundle` prints each tool with `"status": "installed"` and a path inside `development_tools`.
4. In AAI, retry the coding task. Its build preflight now finds Java 17, javac and Maven (and checks that Maven
   runs on Java 17). Maven runs offline (`-o`) and uses the transferred repository automatically.

To keep the tools on another drive, set the user environment variable `AAI_TOOLS_DIR` (for example
`D:\AAI\tools`; user variables need no admin) before step 3 and before starting AAI.

## Making your own bundle (staging PC)

On a PC that IT allows to download, with AAI installed (its own Python is used) or any Python 3.9+:

```
RUNTIME_MANAGER.cmd stage D:\Bundle --os windows --tools jdk,maven,node --allow-network
RUNTIME_MANAGER.cmd stage D:\Bundle --os windows --tools jdk,maven,node,dotnet --seed-maven C:\work\bus-trip --allow-network
RUNTIME_MANAGER.cmd stage D:\Bundle --os windows --version jdk=17.0.21+9 --plan
```

* `--allow-network` is required: the command refuses to download without it.
* `--plan` only prints the exact URLs and checksum sources, which you can show IT before downloading.
* `--seed-maven PROJECT` runs that project's real build once and keeps exactly the libraries and plugins it needed.
  `--seed-npm PROJECT` does the same for npm (it needs `package-lock.json`).
* `--seed-with-host-tools` seeds using the staging PC's own JDK/Maven when the bundle is for another OS (Maven and npm
  packages are the same on every OS).
* A download whose checksum does not match the publisher's is deleted and the command stops.
* On a staging PC behind a corporate proxy, Maven needs the proxy in `%USERPROFILE%\.m2\settings.xml` for seeding.

For the on-premises Linux GPU server use `--os linux`: the official `.tar.gz` archives are used and unpacked the
same way (`python -m aai.harness.runtime_bundle install-bundle DIR`).

## What AAI checks and refuses

* Every archive's SHA-256 before unpacking. A changed file, a changed manifest or an extra file stops the install.
* Archive safety: no absolute paths, no `..`, no Windows device names, no links that point outside the tool folder,
  no hard links, size and file-count limits.
* An existing tool folder is never overwritten (move it away yourself to replace a version).
* No download ever happens on the intranet PC. Build commands get `npm_config_offline=true`, Maven `-o`, a discard
  proxy, and the .NET telemetry switched off.
* The build preflight still requires Java 17 or newer for `java`, `javac` and the JVM Maven runs on, and keeps the
  task blocked, with the reason, while anything is missing.

## When a build tool is missing (Patch 002)

A missing or too old Java, Maven or Node is the PC's environment, not a problem in the code, and no agent can fix it:
agents may not install, download or unpack tools. Since Patch 002:

* **Found automatically.** Unpack the package named in the message inside the AAI folder, next to it, or in
  Downloads or Desktop. Before a build task starts, AAI looks there for a folder whose name contains
  `Portable_Runtime` (up to three folders deep, as Windows "Extract All" nests it) that holds `TRANSFER_MANIFEST.json`.
  It checks every SHA-256 against the manifest, then unpacks into `development_tools`, exactly like `install-bundle`.
  A bundle that fails the check is not used, and the reason is shown. `AAI_RUNTIME_BUNDLE` can point at a bundle
  folder somewhere else. To see the result at once, run
  `runtime\venv\Scripts\python.exe -m aai.harness.prereq_gate` (the patch installer runs it for you).
* **No build command named?** When a task's verification names no build tool, the project's own files decide:
  `pom.xml` needs Java and Maven, `build.gradle` Gradle, `package.json` Node and npm, `*.csproj` .NET.
* **Blocked, not failed.** If a tool is still missing, the development stage stops as *blocked on prerequisites*.
  It shows what is missing and the `RUNTIME_MANAGER.cmd` steps. No coding task, recovery agent or automatic retry
  is started for it. Press **Retry** on the stage after the tools are in place. The stage continues with the plan
  as it is, and nothing is rebuilt. Items that were blocked, or handed to the recovery agent, only because tools were
  missing (also by AAI before this fix) are reopened, and the normal coding agent builds them.
* **The recovery agent has the same check** as the coding agent. A task that finds a build tool missing while it
  runs, or tries to install tools twice (`sudo`, `apt-get`, `wget`, `curl`, `tar`, `7z`, ...), ends as blocked with
  the same guidance. It does not use up its attempts.
* **No fake archives.** `write_file` refuses archive and binary names (`.tar.gz`, `.zip`, `.jar`, `.exe`, ...),
  because a text file under such a name is never the real thing. It also refuses `.sh`, `.cmd`, `.bat` and `.ps1`
  scripts that download, install or unpack a toolchain.

## Limits, said plainly

* **Company application control.** If IT blocks programs from running in user folders (AppLocker, WDAC, Defender
  attack-surface rules), a portable `java.exe` is blocked too. AAI does not work around that. The options are: ask IT
  to allow `...\AAI_Software_Factory\development_tools`, ask IT to install the tools, or use source-only mode with an
  approved build server (the code is generated and stays marked UNVERIFIED until that server builds and tests it).
* **Windows path length.** Some files inside Node.js and the Maven repository have paths of 130 to 150 characters.
  With a very long user name, the full path can approach Windows' 260-character limit. If unpacking fails with a
  path error, set `AAI_TOOLS_DIR` to a short folder such as `D:\AAI\tools`.
* **Tested where.** The download, checksum and offline-build steps were run for real in the Linux build environment
  (log in `docs/verification/portable_runtime/`). The Windows archives were downloaded and verified, and their
  layout checked file by file, but unpacking and running them on Windows has not been tested yet. Your first
  `install-bundle` on the intranet PC is that test. Please send its output.
* Licences: Temurin is GPLv2 with Classpath Exception, Maven Apache-2.0, Node.js MIT. The manifest records each one.
