# Installation Guide — AAI Software Factory V1.0

Package: `AAI_Software_Factory_V1.0_Master_Installer.zip` (+ `.zip.sha256`). No internet and no administrator
rights are needed.

> Status: the Linux install was verified offline. The Windows install was built but has **not yet been run on
> Windows**; report any problem with the log file named below.

## Windows 10/11

1. Check the package: `certutil -hashfile AAI_Software_Factory_V1.0_Master_Installer.zip SHA256` and compare with
   the `.sha256` file.
2. Extract the zip anywhere (e.g. Downloads).
3. Open the extracted `AAI_Software_Factory` folder and double-click **`INSTALL_AAI.cmd`**.
4. The installer runs 16 steps: OS, disk, memory, package integrity (MANIFEST.json), Python runtime, copy to
   `%USERPROFILE%\AAI_Software_Factory`, application environment from the bundled wheels, configuration
   and storage, prerequisite detection, local services, **first administrator** (you choose the user name and a
   strong password; there is no default account), desktop shortcut, startup validation, install record, open
   the dashboard.
5. Log: `%TEMP%\AAI_install.log`. To install elsewhere run
   `powershell -ExecutionPolicy Bypass -File install.ps1 -InstallDir D:\AAI_Software_Factory`.

Data (database, configuration, workspaces, backups, logs) lives in the `home` folder inside the install folder
(`AAI_HOME`).

### Daily use

| Script (in the install folder) | Purpose |
|---|---|
| `START_AAI.cmd` / desktop shortcut | Start the service in the background and open the browser |
| `STOP_AAI.cmd` | Stop the service (running tasks are checkpointed and resume on next start) |
| `RESTART_AAI.cmd`, `STATUS_AAI.cmd` | Restart / show status |
| `VALIDATE_AAI.cmd` | Re-run prerequisite detection, verify the audit chain and show service health |
| `BACKUP_AAI.cmd` / `RESTORE_AAI.cmd` | Checksummed backup / restore (secrets are not included) |
| `UNINSTALL_AAI.cmd` | Remove the program; data in `home` is kept unless you run `UNINSTALL_AAI.cmd /all` |

Closing the browser does not stop agents.

## Linux

```
unzip AAI_Software_Factory_V1.0_Master_Installer.zip
cd AAI_Software_Factory
./install.sh            # interactive; for unattended installs set AAI_ADMIN_USER and AAI_ADMIN_PASSWORD
```

## After installing: connect a local model

1. Install a model server from your approved offline share (e.g. Ollama) and import a coding model.
2. In the dashboard open **LLM**, set the endpoint (default `http://127.0.0.1:11434`, kind `ollama`), the model
   names and routes, then **Test**. Remote hosts must be added to *allowed hosts* explicitly.

## Optional: connect TFS and legacy web applications

Open **Integration Manager** (administrators, technical leads, integration engineers):

- **TFS**: kind `tfs`, collection URL (e.g. `https://tfs.local/tfs/DefaultCollection`), project, and a personal
  access token with *Work Items (read)*, plus *write* only if agents should create work items (then tick
  `allow_write`). Press **Test**.
- **Legacy web application**: kind `web_app`, start URL, environment (production connections are read-only),
  browser (auto uses Edge, then Chrome), the test user name and password. Press **Test**: it opens the page in the
  real browser and shows the HTTP status and page title.

Passwords and tokens are stored in Windows Credential Manager, never in the configuration file.

## Team server mode (optional)

In `AAI_HOME/config/aai.json` set `"deployment_mode": "enterprise_server"` and, under `"server"`, `"tls": true`
(marks the session cookie Secure). Keep `"host": "127.0.0.1"` and publish AAI through IIS or nginx with TLS on
the same machine; bind to another interface only if the proxy runs elsewhere. Create user accounts with roles
from the **Users** page. Server mode was not tested in this build.

## Command line

`aai init | create-admin | serve | launch | stop | status | prereq | index | backup | restore | verify-audit`
(run with the installed runtime: `%USERPROFILE%\AAI_Software_Factory\runtime\venv\Scripts\aai.exe`).
