"""API of the application blueprint: compose, compare, technology, generate and verify. The versions themselves have the same addresses as the
other models (routes_engineering.py): save, check, read, approve."""

from __future__ import annotations

import json
import logging
import shutil
import threading
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import Depends, FastAPI, HTTPException, Response
from pydantic import BaseModel

from .. import generators
from ..engineering import blueprint, blueprint_edit, form_review, schema_check
from ..engineering.store import APPROVAL_STAGE
from ..generators import output, preview as live, references, stacks
from ..harness import portable_runtime
from ..pipeline import blueprints, form_advice
from ..quality import evidence
from ..security.rbac import STAGE_APPROVERS

log = logging.getLogger(__name__)
KIND, KEY = "blueprint", blueprint.KEY


class ExampleIn(BaseModel):
    name: str


class EditIn(BaseModel):
    body: dict[str, Any]
    kind: Literal["entity", "field", "role"]
    name: str
    entity: str = ""
    to: str | None = None  # the new name; without it the item is removed


class DraftIn(BaseModel):
    body: dict[str, Any]


class ReviewIn(BaseModel):
    body: dict[str, Any]
    entity: str
    model: bool = False  # ask the local model for better texts too


class AcceptIn(BaseModel):
    body: dict[str, Any]
    changes: list[dict[str, Any]]


class GenerateIn(BaseModel):
    accept_loss: bool = False
    change_stack: bool = False


def documents(body: dict[str, Any]) -> dict[str, Any]:
    """What follows from a blueprint without problems, for the page."""
    return {"advice": blueprint.advice(body), "derived": blueprint.derived(body), "digest": blueprint.digest(body), "technology": stacks.described({**stacks.STANDARD, **(body.get("stack") or {})}),
            "unconfirmed": [{"part": part, "id": s["id"], "text": s["text"], "origin": s.get("origin", "user")} for part in blueprint.STATEMENTS for s in body.get(part, []) if s.get("status", "proposed") == "proposed"]}


def installed() -> set[str]:
    """The build programs on this computer, with AAI's portable runtime."""
    try:
        path = portable_runtime.environment(evidence._env())[0].get("PATH")
    except (OSError, ValueError):
        path = None
    return {tool for s in stacks.STACKS.values() for tool in s.tools if shutil.which(tool, path=path)}


def register(app: FastAPI, f: Any, *, need: Callable[[str], Any], check_project: Callable[..., None]) -> None:
    checking: dict[int, dict[str, Any]] = {}
    lock = threading.Lock()

    def workspace(pid: int) -> Path:
        return Path(f.orchestrator.workspace(pid))

    def newest(pid: int, *, approved: bool = False) -> dict[str, Any] | None:
        row = next((v for v in f.models.versions(pid, KIND, KEY) if not approved or v["status"] == "approved"), None)
        return f.models.get(row["id"]) if row else None

    def version(ctx: Any, pid: int, model_id: int) -> dict[str, Any]:
        check_project(ctx, pid)
        m = f.models.get(model_id)
        if m is None or m["project_id"] != pid or m["kind"] != KIND:
            raise HTTPException(404, "There is no such version of the blueprint.")
        return m

    def save(ctx: Any, pid: int, body: dict[str, Any], source: str) -> int:
        try:
            mid = f.models.save(pid, KIND, KEY, str(body["project"]["name"]), body, by=ctx.user.username, source=source)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        f.audit.record(actor=ctx.user.username, action="blueprint.save", project_id=pid, target=f"{KIND}:{KEY}", details={"id": mid, "source": source[:300]})
        return mid

    def approved(pid: int) -> tuple[dict[str, Any], str]:
        m = newest(pid, approved=True)
        if m is None:
            raise HTTPException(409, "There is no approved blueprint yet.")
        stack = {**stacks.STANDARD, **(m["body"].get("stack") or {})}
        if wrong := stacks.problems({k: stack.get(k) for k in stacks.CHOICES}):
            raise HTTPException(409, " ".join(wrong))
        return m, stack["framework"]

    @app.get("/api/projects/{pid}/blueprint")
    def read(pid: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        ws, m = workspace(pid), newest(pid)
        made = output.record(ws)
        try:
            last = json.loads((ws / evidence.EVIDENCE_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            last = None
        effect = newest(pid, approved=True)
        return {"versions": f.models.versions(pid, KIND, KEY), "current": m, "may_decide": bool(set(ctx.user.roles) & STAGE_APPROVERS[APPROVAL_STAGE[KIND]]),
                "examples": [{"id": k, "name": make()["project"]["name"], "summary": make()["project"].get("summary", "")} for k, make in references.REFERENCES.items()],
                "generated": None if made is None else {"stack": made["stack"], "framework": stacks.STACKS[made["stack"]].framework, "files": len(made["files"]), "database_steps": len(made["steps"]),
                                                        "up_to_date": bool(effect) and blueprint.digest(effect["body"]) == made["blueprint"]},
                "verification": {**checking.get(pid, {"running": False}), "last": {k: last.get(k) for k in ("started", "verdict", "seconds", "summary", "results", "load", "coverage", "generator")}
                                 if last and last.get("results") else None}}

    @app.post("/api/projects/{pid}/blueprint/compose")
    def compose(pid: int, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        """A draft from the approved data model, workflows and rules, the user stories, and what the blueprint holds already."""
        check_project(ctx, pid)
        got = blueprints.compose(f.knowledge, workspace(pid), f.orchestrator.project(pid))
        if got["body"] is None:
            raise HTTPException(409, got["problems"][0])
        return {"id": save(ctx, pid, got["body"], blueprints.source(got["taken"])), "left_out": got["left_out"], "problems": got["problems"]}

    @app.post("/api/projects/{pid}/blueprint/example")
    def example(pid: int, body: ExampleIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        if body.name not in references.REFERENCES:
            raise HTTPException(404, "There is no such example.")
        return {"id": save(ctx, pid, references.REFERENCES[body.name](), f"Example {body.name}")}

    @app.get("/api/projects/{pid}/blueprint/{model_id}/compare")
    def compare(pid: int, model_id: int, before: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        """What changed between two versions and what it means for the application and its data."""
        new, old = version(ctx, pid, model_id), version(ctx, pid, before)
        wrong = [f"Version {m['version']}: {p}" for m in (old, new) for p in blueprint.problems(m["body"])[:5]]
        if wrong:
            return {"problems": wrong, "changes": blueprint.differences(old["body"], new["body"])}
        return {"problems": [], **blueprint.impact(old["body"], new["body"])}

    @app.post("/api/projects/{pid}/blueprint/edit")
    def edit(pid: int, body: EditIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        """A table, field or role with another name, or without it, everywhere in a draft. Nothing is saved."""
        check_project(ctx, pid)
        if wrong := schema_check.problems(body.body, blueprint.SCHEMA):
            raise HTTPException(409, "Correct this first: " + " ".join(wrong[:3]))
        try:
            if body.to is None:
                new, also = blueprint_edit.removed(body.body, body.kind, body.name, entity=body.entity)
                return {"body": new, "also": also}
            base = newest(pid, approved=True)
            return {"body": blueprint_edit.renamed(body.body, body.kind, body.name, body.to, entity=body.entity, base=base["body"] if base else None), "also": []}
        except blueprint_edit.EditError as e:
            raise HTTPException(409, str(e)) from None
        except (KeyError, TypeError, AttributeError) as e:  # a part that the schema leaves open, written as something else
            raise HTTPException(409, f"This part of the blueprint is not complete: {e}. Correct it first.") from None

    @app.post("/api/projects/{pid}/blueprint/draft")
    def draft(pid: int, body: DraftIn, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        """The present draft for the live preview. Nothing is saved and nothing is generated."""
        check_project(ctx, pid)
        if wrong := blueprint.problems(body.body):
            return {"problems": wrong[:20]}
        return {"problems": [], **live.draft(body.body, generators.look(body.body))}

    @app.post("/api/projects/{pid}/blueprint/review")
    def review(pid: int, body: ReviewIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        """What is good about one form and what would make it better. Nothing is changed and nothing is saved."""
        check_project(ctx, pid)
        if wrong := blueprint.problems(body.body):
            raise HTTPException(409, "Correct this first: " + " ".join(wrong[:3]))
        if body.entity not in body.body["data_model"]["entities"]:
            raise HTTPException(404, "There is no such table.")
        got = form_review.review(body.body, body.entity)
        asked = form_advice.ask(f.gateway, body.body, body.entity) if body.model else {"state": "off", "note": "", "changes": []}
        have = {c["id"] for c in got["changes"]}
        return {"checks": got["checks"], "changes": got["changes"] + [c for c in asked["changes"] if c["id"] not in have], "model": {"state": asked["state"], "note": asked["note"]}}

    @app.post("/api/projects/{pid}/blueprint/accept")
    def accept(pid: int, body: AcceptIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        """The draft with the proposals that a person chose, each one checked again. Nothing is saved."""
        check_project(ctx, pid)
        if wrong := blueprint.problems(body.body):
            raise HTTPException(409, "Correct this first: " + " ".join(wrong[:3]))
        new, refused = form_review.apply(body.body, body.changes[:200])
        return {"body": new, "refused": refused}

    @app.get("/designer-preview/{name:path}")
    def preview_file(name: str) -> Response:
        """The page of the live preview: always the same files, without any data, so they need no sign-in."""
        data = live.file(name)
        if data is None:
            raise HTTPException(404, "There is no such file.")
        # The page runs in a closed frame, which counts as another origin: it gets no cookie, and its fonts need this.
        return Response(data, media_type=live.TYPES[Path(name).suffix], headers={"Content-Security-Policy": live.CSP, "X-AAI-Preview": "1", "Access-Control-Allow-Origin": "*"})

    @app.post("/api/projects/{pid}/blueprint/{model_id}/restore")
    def restore(pid: int, model_id: int, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        """The content of an earlier version as a new draft. The history stays as it is."""
        m = version(ctx, pid, model_id)
        return {"id": save(ctx, pid, m["body"], f"{m['source'] or ''} (version {m['version']} again)".strip())}

    @app.get("/api/projects/{pid}/blueprint/technology")
    def technology(pid: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        """The possible technologies, what AAI recommends and why, and what is missing on this computer."""
        check_project(ctx, pid)
        m = newest(pid)
        here = installed()
        ok = m is not None and not blueprint.problems(m["body"])
        return {"choices": stacks.CHOICES, "defaults": stacks.DEFAULTS, "standard": stacks.STANDARD, "installed": sorted(here), "chosen": (m["body"].get("stack") if m else None),
                "recommendation": stacks.recommend(m["body"], here) if ok else None,
                "described": {k: stacks.described({**stacks.STANDARD, "framework": k}) for k in stacks.STACKS}, "needs": {k: s.tools for k, s in stacks.STACKS.items()}}

    @app.get("/api/projects/{pid}/blueprint/preview")
    def preview(pid: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        """What the generation would write, keep and remove. Nothing is changed."""
        check_project(ctx, pid)
        m, stack = approved(pid)
        try:
            return {"version": m["version"], "stack": stack, **generators.into(workspace(pid), m["body"], stack, preview=True)}
        except generators.GeneratorError as e:
            raise HTTPException(409, str(e)) from None

    @app.post("/api/projects/{pid}/blueprint/generate")
    def generate(pid: int, body: GenerateIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        """Write the application of the approved blueprint into the project. A checkpoint before it brings everything back."""
        check_project(ctx, pid)
        m, stack = approved(pid)
        if task := f.checkpoints.busy(pid):
            raise HTTPException(409, f"Task #{task} works in this project. Pause it or wait until it has finished.")
        with lock:
            if checking.get(pid, {}).get("running"):
                raise HTTPException(409, "The application is being checked. Wait until it has finished.")
            point = f.checkpoints.create(pid, label=f"Before generating blueprint version {m['version']}", actor=ctx.user.username)
            try:
                made = generators.into(workspace(pid), m["body"], stack, accept_loss=body.accept_loss, change_stack=body.change_stack)
            except generators.GeneratorError as e:
                raise HTTPException(409, str(e)) from None
            blueprints.write_plan(workspace(pid), m["body"], stack, sorted((output.record(workspace(pid)) or {})["files"]))
        f.audit.record(actor=ctx.user.username, action="blueprint.generate", project_id=pid, target=f"{KIND}:{KEY}",
                       details={"version": m["version"], "stack": stack, "checkpoint": point, "accept_loss": body.accept_loss, "change_stack": body.change_stack, **{k: len(v) for k, v in made["files"].items()}})
        return {"checkpoint": point, "version": m["version"], "stack": stack, **made}

    @app.post("/api/projects/{pid}/blueprint/verify")
    def verify(pid: int, ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        """Build, test, start and check the generated application. It runs in the background; the result comes with the blueprint."""
        check_project(ctx, pid)
        ws = workspace(pid)
        if output.record(ws) is None:
            raise HTTPException(409, "Nothing has been generated in this project yet.")
        with lock:
            if any(c.get("running") for c in checking.values()):
                raise HTTPException(409, "An application is being checked already. One at a time keeps this computer usable.")
            checking[pid] = {"running": True, "by": ctx.user.username, "error": ""}

        def work() -> None:
            error = ""
            try:
                got = evidence.run_gate(ws)
                f.audit.record(actor=ctx.user.username, action="blueprint.verify", project_id=pid, target=f"{KIND}:{KEY}", details={"verdict": got["verdict"], **got["summary"]})
            except Exception as e:  # noqa: BLE001 - the page shows it
                log.exception("Verification of project %s failed", pid)
                error = f"{type(e).__name__}: {e}"
            checking[pid] = {"running": False, "error": error}
        threading.Thread(target=work, daemon=True, name=f"verify-{pid}").start()
        return {"started": True}
