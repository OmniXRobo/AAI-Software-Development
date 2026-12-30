# AAI Software Factory 2.6.5 (code patch-059)

The code review of an application that AAI made works, and agents that write code cannot change what people approved. It contains everything of [2.6.4](RELEASE_NOTES_V2.6.4.md).

## What was wrong

* **The code review read no code.** For an application made from a blueprint, the local model was left alone with a list of hundreds of files. It answered that the requirements are missing, which was not so, and the verdict was FAIL. The delivery went back to the development each time, although all checks of the application had passed.
* **An agent replaced the approved requirements.** The agent that had to repair that finding had nothing to repair. It wrote the complaint over `docs/aai/REQUIREMENTS.md`. In a fully automated project the changed document was then approved again automatically.

## What is new

* **AAI leads the review.** Files that are exactly as AAI wrote them are not given to the model: AAI has built, started and tested the application they make. The model judges, one file at a time, the source files that people or agents wrote or changed. The report says how many files no model judged. Without a passed verification the review does not pass.
* **Approved documents are safe.** Agents that write, repair, review or test code can read the requirements, the user stories, the test cases and the design, and cannot change them.
* **A replaced document comes back.** When such an agent replaced one of these documents earlier, AAI puts the text back from a checkpoint, after it has made another checkpoint. A document that a person changed in AAI stays as it is.
* **A delivery that stopped at such a review goes on by itself.** What agents changed since that review goes to the folder `.aai\earlier_application` of the project, the application is written again, checked and reviewed. This happens once for each delivery, and not for a delivery with change requests.

## Limits

* The model judges only changed files. The review is no second opinion about the files of AAI itself, and the report says so.
* Only the four documents above are protected. A command that an agent runs can still change files of the project folder.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards. Step 7 can take a few minutes.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
