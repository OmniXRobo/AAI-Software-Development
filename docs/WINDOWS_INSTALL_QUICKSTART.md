# Windows Install — Quick Start

Full details: [INSTALLATION_GUIDE.md](INSTALLATION_GUIDE.md). Status: the Windows package is built but has not yet
been run on a real Windows PC; please keep `%TEMP%\AAI_install.log` if anything fails.

## What you need first

| Needed | Why | Notes |
|---|---|---|
| Windows 10 or 11, 64-bit | Runs AAI | Normal user account is enough, no admin rights |
| Microsoft Edge or Google Chrome | Opens the dashboard | Edge is already on Windows |
| ~1 GB free disk | AAI + data | More for projects and models |
| **Ollama** (or another local model server) + a coding model, e.g. `qwen2.5-coder:14b` | Agents need a model to do any work | Not included in the package; install from your approved offline share |
| Git for Windows | Workspaces and diffs | Recommended |
| JDK / Maven, .NET SDK, PHP / Composer, Node.js | Only for projects in those technologies | AAI detects them; installs nothing itself |

Python is **not** needed: the package contains its own Python runtime.

## Steps

1. Copy `AAI_Software_Factory_V1.0_Master_Installer.zip` to the PC.
2. Optional check: `certutil -hashfile AAI_Software_Factory_V1.0_Master_Installer.zip SHA256` and compare with the
   `.sha256` file.
3. Right-click the zip → **Extract All**.
4. Open the extracted `AAI_Software_Factory` folder and double-click **`INSTALL_AAI.cmd`**.
5. Wait for the 16 steps. At step 12 type a user name and a strong password for the first administrator: at
   least 12 characters, mixing three of lower case, upper case, digits and symbols. There is no default account.
6. The dashboard opens in the browser at `http://127.0.0.1:8790`. Sign in.
7. Go to **Technology** to see which development tools were found, and to **LLM** to point AAI at Ollama
   (`http://127.0.0.1:11434`) and press **Test**.

AAI is installed in `%USERPROFILE%\AAI_Software_Factory`. Use the desktop shortcut or `START_AAI.cmd` to start it,
and `STOP_AAI.cmd` to stop it. Closing the browser does not stop running agents.

## If something goes wrong

| What you see | What to do |
|---|---|
| Step 14: "The service stopped during start-up (exit code ... 0xC0000005)" | Install the Microsoft Visual C++ 2015-2022 Redistributable (x64), then double-click `START_AAI.cmd` |
| Step 14: "did not become healthy within the time limit" | Double-click `START_AAI.cmd` again (the first start can be slow while antivirus scans new files); if it fails, send `home\logs\service.log` |
| "Port 8790 ... is already in use" (another program, for example a SkyGuard service, uses the port) | Packages from 2026-12-03 move AAI to the next free port by themselves and say which. With an older package: change `"port": 8790` in `home\config\aai.json` to `8791`, then run `START_AAI.cmd` |
| Edge or Chrome "not found" (packages before 2026-12-03) | Detection bug, fixed; AAI still starts |
| Voice input or spoken replies "cannot be loaded" | Usually the same old C++ runtime; the message says so |
