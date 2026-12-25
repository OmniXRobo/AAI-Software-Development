"""What happened to each failure that a check sent back: ten facts, each taken from what AAI recorded itself.

1 failure, 2 failing requirement and test, 3 cause, 4 affected files, 5 patch, 6 review of the patch, 7 where it was applied,
8 the failed check again, 9 the regression tests, 10 the outcome. A fact that does not exist yet is missing, never guessed; the
cause is the words of the agent and marked as such."""

from __future__ import annotations

import re
from typing import Any, Callable

from ..storage.db import now_iso

ITEM = re.compile(r"\b(?:US|TC|AC|BR|REQ|NFR|SEC)[- ]?\d+(?:[.-]\d+)*\b")
TEST = re.compile(r"\b(?:test_\w+|[\w/.-]+\.(?:spec|test)\.tsx?|\w+Tests?(?:\.\w+)?(?=[:. (]))")
REGRESSION = "verify_app"  # builds and tests the whole application again
OPEN, REPAIRED, AGAIN, STOPPED = "open", "repaired", "failed_again", "stopped"
MAX_KEPT = 60


def begin(ctx: dict[str, Any], stage: str, detail: str, limit: int) -> dict[str, Any]:
    """A check failed. An open repair of the same check did not work."""
    have = ctx.setdefault("repairs", [])
    for r in have:
        if r["outcome"] == OPEN:
            if r["stage"] == stage:
                r.update(outcome=AGAIN, checked_again="failed", ended=now_iso())
            elif r.get("files"):
                r["interrupted_by"] = stage
    names = list(dict.fromkeys(ITEM.findall(detail)))[:20]
    record = {"n": (have[-1]["n"] if have else 0) + 1, "iteration": ctx.get("fix_cycles", 0), "limit": limit, "stage": stage, "started": now_iso(), "failure": detail[:2000],
              "requirements": [x for x in names if not x.startswith("TC")], "tests": [x for x in names if x.startswith("TC")] + list(dict.fromkeys(TEST.findall(detail)))[:10],
              "outcome": OPEN, "tasks": []}
    have.append(record)
    del have[:-MAX_KEPT]
    return record


def stop(ctx: dict[str, Any], stage: str, detail: str, limit: int) -> None:
    """The limit is reached: nobody works on this failure any more."""
    begin(ctx, stage, detail, limit).update(outcome=STOPPED, ended=now_iso(), iteration=limit)


def patched(ctx: dict[str, Any], attempt: dict[str, Any], change: dict[str, Any]) -> None:
    """A task of the development ended: what it says and what it really changed."""
    for r in ctx.get("repairs") or []:
        if r["outcome"] == OPEN and attempt["task"] not in r["tasks"]:
            r["tasks"].append(attempt["task"])
            r["cause"] = {"text": attempt["summary"][:600], "said_by": attempt["agent"] or "agent"}
            r["files"] = sorted({*r.get("files", []), *change["files"]})[:60]
            r["patch"] = {"checkpoint": change["checkpoint"], "added": change["added"], "removed": change["removed"], "example": change["example"]}
            r["applied"] = {"where": "project workspace", "status": attempt["status"], "own_check": attempt["verification"][-300:]}


def stage_ended(ctx: dict[str, Any], stage: str, status: str, message: str) -> bool:
    """A stage passed. True when a record changed."""
    changed = False
    for r in ctx.get("repairs") or []:
        if r["outcome"] != OPEN or status != "succeeded":
            continue
        if stage == "code_review":
            r["review"], changed = message[:300], True
        if stage == REGRESSION:
            r["regression"], changed = "passed", True
        if stage == r["stage"]:
            r["checked_again"], changed = "passed", True
        if r.get("checked_again") == "passed" and r.get("regression") == "passed":
            r.update(outcome=REPAIRED, ended=now_iso())
    return changed


def change_of(checkpoints: Any, task_id: int) -> dict[str, Any]:
    """The difference between the checkpoint before a task and the files now."""
    none = {"checkpoint": None, "files": [], "added": 0, "removed": 0, "example": ""}
    if checkpoints is None:
        return none
    try:
        before = checkpoints.for_task(task_id)
        if before is None:
            return none
        rows, added, removed, example = checkpoints.changes(before["id"]), 0, 0, ""
        for row in rows[:60]:
            for line in checkpoints.file_diff(before["id"], row["path"]).get("unified", "").splitlines():
                added += line.startswith("+") and not line.startswith("+++")
                removed += line.startswith("-") and not line.startswith("---")
                if len(example) < 3000:
                    example += line[:200] + "\n"
        return {"checkpoint": before["id"], "files": [r["path"] for r in rows], "added": added, "removed": removed, "example": example}
    except (ValueError, OSError, KeyError):
        return none


def markdown(records: list[dict[str, Any]], name_of: Callable[[str], str] = str) -> str:
    """The records as a section of a report."""
    if not records:
        return "No check failed, so nothing had to be repaired.\n"
    out = []
    for r in records:
        files = ", ".join(r.get("files", [])[:12]) or "none"
        patch = r.get("patch") or {}
        rows = [("Failure", r["failure"].splitlines()[0][:300] if r["failure"] else ""), ("Requirement", ", ".join(r["requirements"]) or "not named in the failure"),
                ("Test", ", ".join(r["tests"]) or name_of(r["stage"])), ("Cause", f"{r['cause']['text']} (words of {r['cause']['said_by']})" if r.get("cause") else "not known"),
                ("Files changed", files), ("Patch", f"+{patch['added']} −{patch['removed']} lines, checkpoint {patch['checkpoint']}" if patch.get("checkpoint") else "none"),
                ("Review", r.get("review", "not reached")), ("Applied", f"{r['applied']['where']}, task {r['applied']['status']}" if r.get("applied") else "no"),
                ("The check again", r.get("checked_again", "not executed")), ("Regression", r.get("regression", "not executed")), ("Outcome", r["outcome"].replace("_", " "))]
        cells = "".join("| {} | {} |\n".format(a, str(b).replace("|", "\\|").replace("\n", " ")) for a, b in rows)
        out.append(f"### Repair {r['n']}: {name_of(r['stage'])} (attempt {r['iteration']} of {r['limit']})\n\n| Step | Result |\n|---|---|\n{cells}")
    return "\n".join(out)
