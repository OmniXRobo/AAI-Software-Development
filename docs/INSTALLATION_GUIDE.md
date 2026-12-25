# Installation Guide — AAI Software Factory

Package: `AAI_Software_Factory_V1.0_Master_Installer.zip` (+ `.zip.sha256`; the file name has stayed the same since 1.0). No internet and no administrator
rights are needed. You have AAI already? Use the upgrade: [UPGRADE_AND_RECOVERY.md](UPGRADE_AND_RECOVERY.md).

> Status: installation, start, backup, restore, upgrade and undo run automatically on Windows Server and Linux for every
> release. Windows 10 and 11 themselves are not part of that check.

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
6. Unattended install (no one at the console): set the password in the `AAI_ADMIN_PASSWORD` environment variable
   and run `INSTALL_AAI.cmd -AdminUser <name> -NoLaunch`. Without `-AdminUser` and without a console the installer
   stops with a message instead of waiting.

If step 14 reports that the service stopped, the installer now shows the exit code and the last lines of
`home\logs\service.log`. Exit code 0xC0000005 means a native crash, usually an old Microsoft Visual C++ runtime:
install the Microsoft Visual C++ 2015-2022 Redistributable (x64) 14.40 or later, then run `START_AAI.cmd`. The
first start can take a few minutes while antivirus software scans the new files; AAI waits up to 3 minutes
(`AAI_START_TIMEOUT` seconds to change it). For llama.cpp's `llama-server.exe` on such a PC, copy the
`msvcp140*.dll`, `vcruntime140*.dll` and `concrt140.dll` files from `runtime\python` next to it.

Data (database, configuration, workspaces, backups, logs) lives in the `home` folder inside the install folder
(`AAI_HOME`).

### Daily use

| Script (in the install folder) | Purpose |
|---|---|
| `START_AAI.cmd` / desktop shortcut | Start the service in the background and open the browser |
| `STOP_AAI.cmd` | Stop the service (running tasks are checkpointed and resume on next start) |
| `RESTART_AAI.cmd`, `STATUS_AAI.cmd` | Restart / show status |
| `VALIDATE_AAI.cmd` | Re-run prerequisite detection, verify the audit chain and show service health |
| `ACCEPTANCE_TEST_AAI.cmd` | Windows 11 offline acceptance test; see [WINDOWS_ACCEPTANCE_TEST.md](WINDOWS_ACCEPTANCE_TEST.md) |
| `BACKUP_AAI.cmd` / `RESTORE_AAI.cmd` | Checksummed backup / restore (secrets are not included) |
| `UNINSTALL_AAI.cmd` | Remove the program, runtime and desktop shortcut; data in `home` is kept unless you run `UNINSTALL_AAI.cmd /all` (`/quiet` skips the final pause) |

Closing the browser does not stop agents.

## Linux

```
unzip AAI_Software_Factory_V1.0_Master_Installer.zip
cd AAI_Software_Factory
./install.sh            # interactive; for unattended installs set AAI_ADMIN_USER and AAI_ADMIN_PASSWORD
```

Needs Python 3.12 (`python3.12`, glibc 2.28 or later, e.g. RHEL 8+, Ubuntu 20.04+). The installer finds
`python3.12` itself, or set `PYTHON=/path/to/python3.12`.

## After installing: connect a local model

1. Put `llama-server.exe` (llama.cpp) or Ollama from your approved offline share on this PC, and copy approved
   GGUF model files, or import them in **Local LLM Manager → Models → Import approved offline model** with the
   SHA-256 from the approved list.
2. In **Local LLM Manager → Model processes** add a process (engine, port, model file), tick *Start with AAI*
   and press **Start**. AAI creates the endpoint for it. For a shared or enterprise server, add the endpoint in
   **Configuration** instead (remote hosts must be added to *allowed hosts*).
3. Register the model (**Models → Register model**), then choose it as the default in **Agent models**.
4. Optional: run **Benchmarks** on your models and apply the recommended model per agent.
   See [LOCAL_LLM_MANAGER.md](LOCAL_LLM_MANAGER.md).

## Optional: connect TFS and legacy web applications

Open **Integration Manager** (administrators, technical leads, integration engineers):

- **TFS**: kind `tfs`, collection URL (e.g. `https://tfs.local/tfs/DefaultCollection`), project, and a personal
  access token with *Work Items (read)*, plus *write* only if agents should create work items (then tick
  `allow_write`). Press **Test**.
- **Legacy web application**: kind `web_app`, start URL, environment (production connections are read-only),
  browser (auto uses Edge, then Chrome), the test user name and password. Press **Test**: it opens the page in the
  real browser and shows the HTTP status and page title.
- **E-mail (SMTP)**: kind `smtp`, the mail server, security (`starttls` on 587 or `ssl` on 465), the service
  account and its password, the sender address, the internal domains mail may go to, and the address people use to
  open AAI (for links). Press **Test** (it signs in but sends nothing), then **Send test e-mail**. Set each user's
  e-mail address on the **Users** page. See [EMAIL_AND_APPROVALS.md](EMAIL_AND_APPROVALS.md).

Passwords and tokens are stored in Windows Credential Manager, never in the configuration file.

## Optional: voice (offline dictation and conversation)

The speech engines (faster-whisper, sherpa-onnx, Piper) are installed with AAI. Models and voices are separate
files, copied in once. Details: [VOICE_CONFIGURATION_GUIDE.md](VOICE_CONFIGURATION_GUIDE.md).

1. On a computer with internet access, get a speech-recognition model:
   - sherpa-onnx Whisper (CPU): `sherpa-onnx-whisper-turbo.tar.bz2` or `sherpa-onnx-whisper-small.tar.bz2` from the
     k2-fsa/sherpa-onnx GitHub release `asr-models`; extract into
     `%USERPROFILE%\AAI_Software_Factory\home\models\sherpa-whisper\whisper-turbo\`; or
   - faster-whisper (CPU or GPU): `Systran/faster-whisper-small` or `Systran/faster-whisper-large-v3`
     into `home\models\whisper\<name>\` (must contain `model.bin`, `config.json`, `tokenizer.json`).
2. Voices: Piper voices from `rhasspy/piper-voices` (`<voice>.onnx` + `<voice>.onnx.json`, about 60 MB each), e.g.
   `en_US-lessac-medium` (female), `en_US-ryan-medium` (male, non-commercial licence), `ar_JO-kareem-medium`
   (Arabic, male), into `home\models\piper\`.
3. Voice activity detection: `silero_vad.onnx` (from the `silero-vad` package) into `home\models\vad\`.
4. Alternatively build one zip on the internet machine and import it offline: Voice page → *Import offline voice
   package*, or `aai voice-import voice_pack.zip` (every file is checked against its SHA-256 first).
5. Open **Voice** in the dashboard (Voice Command Center): engines and voices show "ready". Choose the microphone and
   speaker, test them, then try 🎤 (dictation) and 〰 (conversation). The microphone works on
   `http://127.0.0.1:8790`; from other computers it needs HTTPS (team server mode).
6. Measure this PC: `aai voice-benchmark --audio-dir <your recordings>` (see VOICE_MODEL_BENCHMARKS.md), then set
   `voice.sherpa_model` / `voice.model` to the chosen model.
7. In **Agent Identity Manager**, pick a voice per agent, or leave it empty: AAI then chooses a voice of the
   agent's language and gender. Without Piper voices, the browser uses the Windows voices installed on the PC
   (Settings > Time & language > Speech; add the Arabic speech pack for Arabic).

## Optional: database connections

Open **Database Manager** (administrators, technical leads, integration engineers). Choose the engine (SQL Server,
Oracle, PostgreSQL, MySQL/MariaDB or SQLite), host, database and a **read-only login**, then press **Test**.
Production connections show agents the schema only unless you set `allow_data_read`; writes are possible only
on development or test databases with `allow_write` ticked. No database client software needs to be installed.

## Optional: AI support for delivered applications

Open **Production Support**, pick the project, and ask questions to check the answers. To give end users the
help widget, create a channel with the delivered application's address (for example
`https://transport.company.local`) and paste the one-line snippet into the application's pages. Users' browsers
must reach the AAI server, so this needs team server mode with HTTPS. Extra guides for users can be put in the
project's `docs/support/` folder.

## Optional: run the end-to-end Delivery Pipeline

The **Delivery Pipeline** page (under Overview) takes one written request through requirements, user stories,
TFS sync, test design, technology choice, UI/UX and development, code review, test deployment, automated and
performance tests, manual testing, product-owner acceptance, production deployment and support handover.
Before starting one, set up:

1. **A local model** (see above). Every agent stage needs it.
2. **TFS** connection with `allow_write` ticked, so stories and test cases are created. Without it the TFS stages
   stop and wait; an administrator, product owner, project manager or technical lead can skip them with a written reason, which is recorded.
3. Two **deploy_target** connections: one with environment `test`, one with `production`. Each holds the deploy
   command (as an argument list), the application URL and a health path.
4. **Users for each gate**: a product owner or business analyst (requirements and stories), a QA lead (test
   cases), a technical lead, project manager or product owner (technology question, skip/retry), a technical lead,
   project manager or release manager (test deployment), a QA engineer or QA lead (manual testing), a product
   owner (acceptance) and a release manager (production). The person who started a step cannot approve it.

A rejected acceptance becomes a **change request**: write it as a prompt, an agent does the impact analysis, a
developer or technical lead approves it, and development, tests and deployment run again. Production deployment
always waits for a human approval. See [END_TO_END_FLOW_ANALYSIS.md](END_TO_END_FLOW_ANALYSIS.md) for what is
built and what is not yet.

## Team server mode (optional)

In `AAI_HOME/config/aai.json` set `"deployment_mode": "enterprise_server"` and, under `"server"`, `"tls": true`
(marks the session cookie Secure). Keep `"host": "127.0.0.1"` and publish AAI through IIS or nginx with TLS on
the same machine; bind to another interface only if the proxy runs elsewhere. Create user accounts with roles
from the **Users** page. Server mode was not tested in this build.

## Command line

`aai init | create-admin | serve | launch | stop | status | prereq | index | backup | restore | verify-audit`
(run with the installed runtime: `%USERPROFILE%\AAI_Software_Factory\runtime\venv\Scripts\aai.exe`).

## Upgrade and undo

Unpack the upgrade installer and double-click `APPLY_PATCH.cmd` (Linux: `bash apply.sh /path/to/AAI`). It checks its own
files and the database, takes a backup, installs, starts AAI and says SUCCESS or FAILED. `ROLLBACK_PATCH.cmd` (Linux:
`rollback.sh`) puts the earlier program files back and keeps the data.
