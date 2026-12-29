"""A person approves a redesign draft: it becomes the design of the project, and the delivery goes on with it.

Until 2.3.0 a draft could only be looked at. Now its pages, its document and its descriptions take the place of the current design (which
stays in docs/aai/design_history). The delivery then skips the step that designs the screens. When stories have come since that no screen
of the draft serves, that step makes only the missing screens (see harness/screen_batches.py)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ..approvals.engine import ApprovalError
from ..harness import design_master, screen_batches
from ..storage.db import dumps, loads, now_iso
from ..storage.files import write_whole
from .artifacts import ARTIFACTS, MOCKUP_NAME, design_problems

DOCUMENT = ARTIFACTS["ui_ux_design"]


def ready(ws: Path, draft: str) -> bool:
    """Whether the draft has what a delivery needs. Drafts of older versions, and drafts of pages that AAI did not describe, have not."""
    folder = ws / "docs/aai/design_drafts" / draft
    return all(f.is_file() and f.resolve().is_relative_to(ws.resolve()) for f in (folder / Path(screen_batches.SPECS).name, folder / "UI_UX_DESIGN.md"))


def current(ws: Path) -> dict[str, Any] | None:
    """Who approved which draft, when the current design is one."""
    mark = screen_batches._design(ws).get("approved")
    return mark if isinstance(mark, dict) else None


def waiting(engine: Any, project_id: int) -> list[dict[str, Any]]:
    """The designs whose first screen waits for a person: [{"task", "screen"}]."""
    rows = engine.db.query("SELECT t.id, c.state FROM tasks t JOIN checkpoints c ON c.task_id=t.id WHERE t.project_id=? AND t.agent_id='ui_ux_design' AND t.status='paused'", (project_id,))
    return [{"task": r["id"], "screen": state["master"]["screen"]} for r in rows if design_master.waits(state := loads(r["state"], {}))]


def decide_master(engine: Any, project_id: int, task_id: int, user: Any, changes: str = "") -> dict[str, Any]:
    """The first screen of a design: approve it, so that all the others are made like it, or say what to change on it."""
    from .engine import PipelineError
    if not set(user.roles) & engine.DESIGN_ROLES:
        raise PipelineError("Only UI/UX designers, product owners, business analysts or administrators can decide about a design.")
    changes = changes.strip()[:4000]
    with engine._lock:
        if task_id not in [w["task"] for w in waiting(engine, project_id)]:
            raise PipelineError(f"The first screen of design #{task_id} does not wait for a decision. Load the page again.")
        if any(p["status"] == "paused" and task_id in [s["task_id"] for s in engine.get(p["id"])["stages"]] for p in engine.list(project_id)):
            raise PipelineError("The delivery is paused. Resume it first.")
        row = engine.db.one("SELECT state FROM checkpoints WHERE task_id=?", (task_id,))
        state = loads(row["state"])
        if changes:
            state["master"]["changes"].append({"by": user.username, "at": now_iso(), "text": changes})
        else:
            state["master"]["approved"] = {"by": user.username, "at": now_iso()}
        engine.db.execute("UPDATE checkpoints SET state=?, updated_at=? WHERE task_id=?", (dumps(state), now_iso(), task_id))
        engine.db.execute("UPDATE tasks SET error=NULL WHERE id=? AND status='paused'", (task_id,))
        engine.audit.record(actor=user.username, action="design.master_changes" if changes else "design.master_approved", project_id=project_id, target=f"task:{task_id}",
                            details={"screen": state["master"]["screen"], "chars": len(changes)})
    engine.orch.resume_paused(task_id, user.username)
    return {"task": task_id, "screen": state["master"]["screen"], "approved": not changes}


def approve(engine: Any, project_id: int, draft: int, user: Any) -> dict[str, Any]:
    """Make the draft the design of the project. Returns what the delivery does now."""
    from .engine import PipelineError
    if not set(user.roles) & engine.DESIGN_ROLES:
        raise PipelineError("Only UI/UX designers, product owners, business analysts or administrators can approve a design draft.")
    task = engine.db.one("SELECT status FROM tasks WHERE id=? AND project_id=? AND agent_id='ui_ux_design'", (draft, project_id))
    if not task or task["status"] != "succeeded":
        raise PipelineError(f"Draft #{draft} is not finished.")
    ws = engine.orch.workspace(project_id)
    if not ready(ws, str(draft)):
        raise PipelineError(f"Draft #{draft} was made by an older version of AAI or from pages that AAI did not describe. Create a new draft and approve that one.")
    folder = ws / "docs/aai/design_drafts" / str(draft)
    # Stories that came after the draft are no fault of it: the delivery makes their screens.
    if problems := [x for x in design_problems(folder) if not x.startswith("Design traceability missing story")]:
        raise PipelineError(f"Draft #{draft} does not pass the checks: " + "; ".join(problems[:5]))
    with engine._lock:  # the delivery must not start the design between its restart and the new files
        p = next((x for x in engine.list(project_id) if x["status"] not in ("completed", "cancelled")), None)
        p = engine.get(p["id"]) if p else None
        if p and not any(s["key"] == "ui_ux" for s in p["stages"]):
            p = None
        if p and next((s["status"] for s in p["stages"] if s["key"] == "development"), "pending") not in ("pending", "blocked"):
            raise PipelineError("Development has started on the approved design: raise a change request instead.")
        paused = bool(p) and p["status"] == "paused"
        if p:
            engine._restart(p["id"], "ui_ux", actor=user.username, reason=f"design draft #{draft} approved")
        mark = {"draft": draft, "by": user.username, "at": now_iso()}
        _take(ws, folder, mark)
        missing = screen_batches.uncovered(ws)
        if p:
            ctx = engine.get(p["id"])["context"]
            ctx["loaded"] = {**(ctx.get("loaded") or {}), "ui_ux_design": {**mark, "name": f"redesign draft #{draft}", "sha": hashlib.sha256((ws / DOCUMENT).read_bytes()).hexdigest()}}
            # What was asked for or went wrong before belongs to the design that this one replaces.
            ctx["fix_notes"] = [n for n in ctx.get("fix_notes") or [] if n.get("stage") not in ("ui_ux", "approve_design")]
            ctx.setdefault("design_feedback_before", []).extend(ctx.pop("design_feedback", None) or [])
            (ctx.get("recovery") or {}).pop("ui_ux", None)
            engine._save_ctx(p["id"], ctx, "paused" if paused else "running")
        engine.audit.record(actor=user.username, action="design.draft_approved", project_id=project_id, target=f"task:{draft}",
                            details={"pipeline": p["id"] if p else None, "stories_without_screen": missing[:200]})
    out: dict[str, Any] = {"draft": draft, "pipeline": p["id"] if p else None, "missing": missing, "signed": False, "note": ""}
    if p and not paused:
        engine.advance(p["id"])
        if not missing:
            out.update(_sign(engine, p["id"], draft, user))
    return out


def _sign(engine: Any, pid: int, draft: int, user: Any) -> dict[str, Any]:
    """The person has just approved this very design: the approval step does not ask again, when the person may decide it."""
    stage = next(s for s in engine.get(pid)["stages"] if s["key"] == "approve_design")
    if stage["status"] == "waiting" and stage["approval_id"]:
        a = engine.approvals.get(stage["approval_id"])
        try:
            if a["status"] == "pending":
                engine.approvals.decide(a["id"], user, "approve", artifact_sha=a["artifact_hash"], comment=f"Design draft #{draft} approved in the design studio")
        except ApprovalError as e:
            return {"note": str(e)}
        engine.advance(pid)
        stage = next(s for s in engine.get(pid)["stages"] if s["key"] == "approve_design")
    if stage["status"] == "succeeded":
        engine._set_stage(stage["id"], "succeeded", message=f"Design draft #{draft} approved by {user.username} in the design studio.")
    return {"signed": stage["status"] == "succeeded"}


def _take(ws: Path, folder: Path, mark: dict[str, Any]) -> None:
    """The files of the draft take the place of the current design; every replaced file stays in the design history."""
    docs, history = ws / "docs/aai", ws / "docs/aai/design_history/current"

    def keep(f: Path, kind: str, name: str) -> None:
        text = f.read_text(encoding="utf-8", errors="replace")
        write_whole(history / kind / name / f"{hashlib.sha256(text.encode()).hexdigest()}.txt", text)
    pages = {f.name: f.read_text(encoding="utf-8") for f in sorted((folder / "mockups").glob("*.html")) if MOCKUP_NAME.fullmatch(f.stem)}
    data = json.loads((folder / Path(screen_batches.SPECS).name).read_text(encoding="utf-8"))
    stories = {str(s["id"]) for s in screen_batches._stories(ws)}
    for s in data["screens"]:  # a screen whose stories are gone was still approved: it stays as one that a person asked for
        s["stories"] = [i for i in s["stories"] if str(i) in stories]
    for f in sorted((docs / "mockups").glob("*.html")):
        if pages.get(f.name) != f.read_text(encoding="utf-8", errors="replace"):
            keep(f, "mockup", f.stem)
        if f.name not in pages:
            f.unlink()
    for rel, kind in ((DOCUMENT, "ui_ux_design"), (screen_batches.SPECS, "design_screens")):
        if (ws / rel).is_file():
            keep(ws / rel, kind, "design")
    for name, html in pages.items():
        write_whole(docs / "mockups" / name, html)
    write_whole(ws / DOCUMENT, (folder / "UI_UX_DESIGN.md").read_text(encoding="utf-8"))
    write_whole(ws / screen_batches.SPECS, json.dumps({**data, "approved": mark}, ensure_ascii=False, indent=1) + "\n")
