# Troubleshooting

First look: `STATUS_AAI.cmd`, page **Health**, and `home\logs\service.log`. For voice see [VOICE_TROUBLESHOOTING.md](VOICE_TROUBLESHOOTING.md).

| What you see | Cause | What helps |
|---|---|---|
| Page looks old after an upgrade | Browser cache | Ctrl+F5 |
| AAI does not start, exit code 0xC0000005 | Old Visual C++ runtime | Install the Microsoft Visual C++ Redistributable x64, 14.40 or later |
| "No model" or tasks wait | Model server is not running or its host is not permitted | Page **LLM**: Test. Then `llm.allowed_hosts` |
| Answers are very slow | Model does not fit into memory and the disk is used | Smaller model or smaller context; close other programs; see the table in [ADMIN_MANUAL.md](ADMIN_MANUAL.md) |
| "The command reached the memory limit" | A build of an agent wants more than permitted | Fewer parallel workers, or raise `command_memory_mb` |
| Technology page says a tool is missing | Not on this computer | [OFFLINE_DEPENDENCIES.md](OFFLINE_DEPENDENCIES.md) |
| Build fails with "offline" and a package name | The package is not in the store | Prepare a package with it; AAI never downloads it |
| `install-bundle` says "not signed" | A trusted key exists and the package has no valid signature | Sign it, or check who made it |
| Generation is refused | Blueprint has mistakes or is not approved | Application Designer names each one with a link |
| "Somebody saved in the meantime" | Two people edited the blueprint | Load again; your text stays in the window |
| Files with the ending `.aai-new` | You changed a generated file | Compare, take over what you need, delete the `.aai-new` file |
| Verification says "blocked" | Browser, JMeter or a runtime is missing | The line names it. Blocked is not failed and not passed |
| Production release waits | Another person must approve | A second account with the role Release manager |
| Connected program gets 401 | Token ended or wrong | New access on the Integration page |
| Jobs and time limits in a finished application do nothing | Its regular job is not installed | `docs/DEPLOYMENT.md` of the application |

For a report send: version (page **Versions**), the time, `service.log` and `patch_installer_*.log`. Look through them first; passwords are removed automatically, names are not.
