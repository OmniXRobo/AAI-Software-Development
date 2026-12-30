# AAI Software Factory 2.6.3 (code patch-057)

npm works again on a computer where an agent had changed its settings. It contains everything of [2.6.2](RELEASE_NOTES_V2.6.2.md), also the packages for builds without internet.

## What was wrong

* An agent that could not get a missing package ran `npm config set cache null`. That is a setting of the whole Windows account. After it npm did not start any more, and the delivery stopped with "npm (probe_failed)".
* The packages of 2.6.2 alone did not help such a computer, because npm stops before it looks for them.

## What is new

* **AAI starts npm without the settings file of the account when that file names no real folder for the cache.** The file itself is not changed.
* **No agent can change the settings of npm, pnpm, Yarn, NuGet or Composer for the account** (`npm config set`, `dotnet nuget add source`, `composer config --global` and similar). Reading them is allowed.
* `npm --prefix frontend cache clean` is refused like `npm cache clean`.

## What was tested

* The fault was made on purpose, and npm failed as on the computer where it was found. With this version npm starts, and an application is built and tested without internet on Windows (workflow `app-packages`).

## Limits

* npm outside AAI, in a command window, still reads the wrong setting. `npm` cannot repair it itself: delete the line `cache=null` from the file `.npmrc` in your user folder.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later, also over 2.6.2. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards. Step 7 can take a few minutes.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
