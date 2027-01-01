# AAI Software Factory 2.8.0 (code patch-068)

AAI Commander: speak or type a whole request, and the factory does the rest. It contains everything of [2.6.12](RELEASE_NOTES_V2.6.12.md) and the pages for daily work that were added to generated ASP.NET Core applications since.

## What is new

* **AAI Commander**, the falcon at the top of every page. You say or write what you want in English or Arabic, of any length. Spoken words appear in the field first; you check them and press Send. Commander answers in a few sentences and writes the full project instructions, 22 sections, beside the conversation. Prices, numbers, addresses and names stay as you gave them.
* **It leads the real agents.** New projects run through the delivery that you know. Other requests become tasks of the specialists they need, in the right order, with tests at the end. Failed work goes back with the reason, defects are corrected and tested again. A test without a run that proves it is never called passed.
* **Interrupt at any time.** "Stop the current UI changes. Use a blue and white theme instead." "Do not deploy yet. First run all security tests." Running steps end safely, the change is recorded with the old words, and only the affected work is done again.
* **Two modes.** Assisted asks before it starts work. Full automation goes on by itself. Production releases, rollbacks and everything that cannot be undone are confirmed in both, and another person approves production.
* **The state from real data.** Agents with their task, time, result and problem, ten phases, the messages between Commander and the agents, last build, test and deployment. Work goes on when the page is closed.
* **Help and Learning Centre.** F1 opens the PDF manual at the page you are on, F2 the training videos. AAI brings a manual and three videos in English and in Arabic. Manuals and videos of your projects appear by themselves, for the people of the project.
* **Commander services** (administrators). Language model, speech recognition and voices on one page, with a real test of each. Engines on this computer come first. An online speech service is used only after an administrator switches it on and approves its address; its key is never shown again.

How it is built: [AAI_COMMANDER.md](AAI_COMMANDER.md).

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. No patch in between is needed. The database goes to version 26: seven tables are added, nothing is changed or removed. `ROLLBACK_PATCH.cmd` brings the earlier program back, and your data stays. Press Ctrl+F5 once afterwards.

Speech needs the same models as before ([VOICE_CONFIGURATION_GUIDE.md](VOICE_CONFIGURATION_GUIDE.md)). Without them everything works by typing. The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
