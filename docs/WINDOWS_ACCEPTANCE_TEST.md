# Windows 11 offline acceptance test

The build environment has no Windows 11, no real local model and no speech models, so none of the checks below
has been run there. This utility runs them on your development PC and writes a report you can send back. A
check is only reported as `passed` when the utility executed it on that PC and it met its criterion.

## What you need

| Item | Where it comes from |
|---|---|
| A Windows 11 PC (64-bit, 16 GB RAM or more; an NVIDIA GPU helps) | your development PC |
| `AAI_Software_Development_V1.0_Master_Installer.zip` and its `.sha256` file | the release share |
| A local model server and a GGUF model (llama.cpp `llama-server`, or Ollama with an imported model) | your approved software share; see [LOCAL_LLM_MANAGER.md](LOCAL_LLM_MANAGER.md) |
| Speech models (optional, for the voice checks): a faster-whisper model folder (for example `small` or `medium`, multilingual) and Piper voices for English and Arabic, one male and one female each | your approved model share; see [VOICE_ARCHITECTURE.md](VOICE_ARCHITECTURE.md) |
| Microsoft Edge (present on Windows 11) and, optionally, Google Chrome | already installed |

## Steps

1. **Verify the package.** In PowerShell, in the folder with the zip:
   ```powershell
   (Get-FileHash .\AAI_Software_Development_V1.0_Master_Installer.zip -Algorithm SHA256).Hash.ToLower()
   Get-Content .\AAI_Software_Development_V1.0_Master_Installer.zip.sha256
   ```
   The two values must match.
2. **Disconnect from the internet.** Turn on airplane mode, or unplug the network cable and turn off Wi-Fi.
   Keep it off until step 9.
3. **Install as a normal user.** Unzip, open the `AAI_Software_Factory` folder and double-click
   `INSTALL_AAI.cmd`. Do not use "Run as administrator". Create the first administrator account when asked.
   The installer puts AAI in `%USERPROFILE%\AAI_Software_Factory` and creates the desktop shortcut.
4. **Start the local model.** Copy the model files onto the PC, then in AAI open **Local LLM Manager**, import or
   register the model and press **Start**. Check that the model shows as running.
5. **Copy the speech models** (optional) into `%USERPROFILE%\AAI_Software_Factory\home\models\whisper` and
   `...\home\models\piper`, then open **Voice** in AAI and check that the models are listed.
6. **Close every AAI browser window**, then open a normal (non-administrator) Command Prompt and run:
   ```bat
   cd %USERPROFILE%\AAI_Software_Factory
   ACCEPTANCE_TEST_AAI.cmd
   ```
   The utility runs 18 checks, in order. It stops and starts the AAI service and opens Edge and Chrome. Some checks
   ask you a question (for example whether you heard a female Arabic voice): answer `y`, `n` or `s` (skip). The
   whole run takes about 15 to 40 minutes, mostly the agent and restart checks, depending on the model's speed.
7. **Optional re-runs.** `ACCEPTANCE_TEST_AAI.cmd --list` lists the checks. `--only inference,agent_execution`
   runs some of them, and `--no-manual` runs without questions (the manual steps are then reported as `skipped`).
8. **Collect the report.** The two files `acceptance-YYYYMMDD-HHMMSS.json` and `.md` are in
   `%USERPROFILE%\AAI_Software_Factory\home\acceptance\`, together with the synthesised voice samples.
9. Reconnect to the network and send the two report files to the development team.

## The checks

| Id | What is executed | Passed when |
|---|---|---|
| `windows11` | reads the Windows build | build 22000 or later |
| `normal_user` | checks the process is not elevated and AAI runs from the user profile | both true |
| `offline` | tries to reach 1.1.1.1, 8.8.8.8, pypi.org and huggingface.co | none is reachable |
| `integrity` | re-hashes the installed files against `MANIFEST.json` | all match |
| `shortcut` | finds `AAI Software Development.lnk` on the desktop, then asks you to double-click it | present, and you confirm it opens AAI |
| `service` | `aai stop`, `aai launch --no-browser`, waits for `/api/health`, `aai stop`, then starts it again for the next checks | starts and stops cleanly |
| `edge`, `chrome` | opens AAI in each browser and asks you to sign in, switch to Arabic and dark theme | you confirm |
| `model_startup` | asks each configured model endpoint for its model list | an endpoint serves all its registered models |
| `inference` | one English and one Arabic prompt to the real model; records time and tokens | both replies are non-empty |
| `agent_execution` | creates an "Acceptance" project and has the Documentation agent write `README.md` | the task succeeds and the file exists |
| `agent_communication` | the Code Review agent reads the first agent's output through a task dependency | the task succeeds and reads `README.md` |
| `standup` | runs a bilingual AI stand-up from the recorded history of those tasks | the meeting ends normally |
| `tts` | synthesises English and Arabic sentences with male and female voices, plays them and asks you | all four voices exist and you confirm |
| `stt` | transcribes the synthesised samples, then asks you to speak English and Arabic into AAI's microphone | both languages transcribed, and you confirm the live test |
| `background` | asks you to start a task, close the browser and check it finished | you confirm |
| `restart_recovery` | queues an agent task, stops and restarts AAI while it runs, waits for it | the task finishes after the restart |
| `backup_restore` | creates a backup, verifies it, restores it into a scratch folder and checks the database | integrity ok and the same project count |

Results `confirmed` and `rejected` are your answers; `not_available` means a prerequisite was missing (for
example no Piper voices); `skipped` means not run. The command exits with code 1 when any check failed or was
rejected.

## After the run

- The acceptance project ("Acceptance <date>") stays in AAI as evidence; delete it from **Projects** when no
  longer needed.
- If a check fails, the report's `detail` and `evidence` fields say what happened. The AAI log is in
  `home\logs\`.
- The development team updates [TRACEABILITY_MATRIX.md](TRACEABILITY_MATRIX.md) from the report; rows move to
  "Verified" only on a `passed` or `confirmed` result.
