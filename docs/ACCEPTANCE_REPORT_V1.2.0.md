# Acceptance report, version 1.2.0

What was run for this version. The report of [version 1.1.0](ACCEPTANCE_REPORT_V1.1.0.md) stays valid for everything else.
@@RESULTS@@
## What was not tested

* Your own PC, its projects and its models. AAI cannot be reached there from the build environment.
* A real Azure DevOps or TFS server. The work item types were tested with a test double that answers like one, for
  projects with Epic, Issue and Task and for projects with the full set.
* A complete fully automated delivery with a real model. The pipeline ran through all stages with scripted model answers.
* The debugger on Windows with a Maven project (Python and plain Java debugging run in the Windows tests).
* Real microphones, and the Arabic texts by a native speaker.
