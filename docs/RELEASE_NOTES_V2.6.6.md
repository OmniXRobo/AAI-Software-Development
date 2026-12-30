# AAI Software Factory 2.6.6 (code patch-060)

The test deployment of an ASP.NET Core application on the same Windows PC works. It contains everything of [2.6.5](RELEASE_NOTES_V2.6.5.md).

## What was wrong

"Use this PC as the test server" builds the application once more before it starts it. That build got only a few settings of Windows. The folder of the installed programs was not among them, and NuGet stopped with `Value cannot be null. (Parameter 'path1')`. npm could also look in another folder than usual for its packages. The checks before it had passed, because they build with the full list. The tests of AAI started the applications without this step, so they did not show the fault.

## What is new

* **The build of a deployment gets the folders of Windows that it needs.** Passwords, keys and the other settings of AAI are still not passed on. This also holds for a deployment command of your own.
* **A failed test deployment is tried once more after an upgrade.** A project on autopilot does it by itself. In other projects press **Retry** at the step.
* **AAI is tested with it.** On Windows and on Linux an application is made, built, started as the test server and asked whether it is healthy.

## Limits

* Without Apache JMeter on the PC, the performance test uses the simple load test of AAI instead of the JMeter plans.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards. Step 7 can take a few minutes.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
