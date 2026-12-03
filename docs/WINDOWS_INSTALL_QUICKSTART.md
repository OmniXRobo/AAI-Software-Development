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
5. Wait for the 16 steps. At step 12 type a user name and a strong password (12+ characters, letters, digits and
   a symbol) for the first administrator. There is no default account.
6. The dashboard opens in the browser at `http://127.0.0.1:8790`. Sign in.
7. Go to **Technology** to see which development tools were found, and to **LLM** to point AAI at Ollama
   (`http://127.0.0.1:11434`) and press **Test**.

AAI is installed in `%USERPROFILE%\AAI_Software_Factory`. Use the desktop shortcut or `START_AAI.cmd` to start it,
and `STOP_AAI.cmd` to stop it. Closing the browser does not stop running agents.
