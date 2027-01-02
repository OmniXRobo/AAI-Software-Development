"""The generators inside a delivery: from the technology that was chosen to the finished application.

The step "Use the approved rules, data model and workflows" also makes the blueprint, and the development writes the application from
it without a language model. The development agent then builds only what the blueprint does not hold. When there is no approved blueprint
the agent writes the whole application as before, with the same technology, and the delivery says so."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import generators
from ..engineering import blueprint
from ..generators import output, stacks
from ..harness import build_packages, driven_review, prereq_gate
from ..storage.db import now_iso
from . import blueprints, safety_checks
from .artifacts import APPROVED, ARTIFACTS

log = logging.getLogger(__name__)
STACK_OF = {"php": "laravel", "java": "spring", "dotnet": "aspnet"}
# What a generated application is. Another choice needs the development agent.
FITS: dict[str, dict[str, tuple[str, ...]]] = {
    "version": {"laravel": ("PHP 8.3",), "spring": ("Java 17 (LTS)", "Java 21 (LTS)"), "aspnet": (".NET 10 (LTS)", ".NET 8 (LTS)")},
    "build_tool": {"spring": ("Maven",)},
    "data_access": {"spring": ("JDBC templates",), "aspnet": ("ADO.NET",)},
    "architecture": dict.fromkeys(stacks.STACKS, ("Layered (controllers, services, repositories)", "Modular monolith (one module per business area)")),
    "database": dict.fromkeys(stacks.STACKS, ("PostgreSQL", "SQLite (demonstration only)")) | {"aspnet": ("PostgreSQL", "Microsoft SQL Server", "SQLite (demonstration only)")},
    "authentication": dict.fromkeys(stacks.STACKS, ("Application accounts (hashed passwords)",)),
}
OWN_INTEGRATION = ("REST API with OpenAPI documentation", "No external integration", "File exchange (CSV / XML)")  # CSV is in every table

# Why an application could not be generated although nothing was wrong with it: a limit of an earlier version of AAI.
OLD_LIMIT = re.compile(r"must have \d+ to \d+ entries|The model is too large")
ASIDE = ".aai/earlier_application"  # what the development agent had begun by hand

INSTRUCTIONS = (
    "The application exists already: AAI made it from the approved blueprint (.aai/blueprint.json) with {technology_label}, and it builds, starts and has tests."
    " Your work is only what it does not do yet. Do not write it again and do not start another project.\n\nWHERE THINGS ARE: README.md and docs/ describe it; backend/ is"
    " the server, frontend/ the React client, docs/openapi.json every address, docs/ACCESS.md every permission. Tables, forms, fields, permissions, rules, workflows, reports,"
    " search, export, import, attachments, notifications, audit and the user pages come from the blueprint and work for every table.\n\nWHERE YOUR CODE GOES: {own}. New files"
    " beside them are yours too. AAI keeps your changes of generated files, but then no longer updates those files, so change them only when nothing else works. Keep every"
    " permission on the server, use bound SQL parameters, no address outside this computer, no secret in the code. The database steps in backend/ belong to the generator: a new"
    " table or field belongs in the blueprint, so name it in your summary instead of making it.\n\nCHOICES:\n{technology_details}\nNOTES: {technology_notes}\n\nRead the files"
    " first. Add tests for what you add and name the story in them. The task only succeeds when these commands pass: {verify_text}.{change_text}{fix_text}")


def label(stack: str) -> str:
    s = stacks.STACKS[stack]
    return f"Made by AAI from the approved blueprint: {s.framework}, React + TypeScript"


def chosen(option: str, details: dict[str, Any]) -> str | None:
    stack = STACK_OF.get(option)
    return stack if stack and details.get("framework") == label(stack) else None


def conflicts(stack: str, details: dict[str, Any]) -> list[str]:
    """Choices that an application made by AAI cannot fulfil. They are named instead of being ignored."""
    out = []
    for key, by_stack in FITS.items():
        value = details.get(key)
        if value and stack in by_stack and value not in by_stack[stack]:
            out.append(f"{key.replace('_', ' ')} '{value}' (possible: {', '.join(by_stack[stack])})")
    return out


def choice_of(stack: str, details: dict[str, Any]) -> dict[str, str]:
    asked = str(details.get("database") or "")
    kind = "sqlite" if asked.startswith("SQLite") else "sqlserver" if stack == "aspnet" and asked == "Microsoft SQL Server" else stacks.STANDARD["database"]
    return {**stacks.STANDARD, "framework": stack, "database": kind}


def _sums(of: Path | bytes) -> set[str]:
    """The checksums of a document: of its bytes, and of its text with the line ends of every system."""
    try:
        data = of if isinstance(of, bytes) else of.read_bytes()
    except OSError:
        return set()
    return {hashlib.sha256(d).hexdigest() for d in (data, data.replace(b"\r\n", b"\n"))}


class Generation:
    """The part of the PipelineEngine that works with the blueprint and the generators."""

    def _generator(self, p: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
        """The back end and the approved blueprint of this delivery, or None when the agent writes the application."""
        stack = blueprints.technology(p.get("context") or {})
        if stack is None:
            return None
        found = next((m for m in self.orch.knowledge.models.in_effect(p["project_id"], "blueprint") if m["item_key"] == blueprints.KEY), None)
        return (stack, found) if found else None

    def _without_generator(self, p: dict[str, Any], default: list[list[str]], reason: str) -> None:
        tech = p["context"]["technology"]
        tech.update(generator=None, not_generated=reason, verify=default)
        self._save_ctx(p["id"], p["context"])
        self.audit.record(actor="pipeline", actor_type="system", action="pipeline.without_generator", project_id=p["project_id"], target=f"pipeline:{p['id']}",
                          details={"reason": reason[:500]})

    def _packages_absent(self, p: dict[str, Any], stage: dict[str, Any], commands: list[list[str]]) -> bool:
        """The step waits for programs or packages that are not on this computer. No agent is asked, and no try is counted."""
        tools = self._tools(p, commands)
        if tools["missing"]:
            self._block_on_prerequisites(p, stage, tools["missing"], prereq_gate.guidance(tools["missing"], tools["auto_install"]))
        return bool(tools["missing"])

    def _blamed_on_code(self) -> None:
        """Up to 2.6.1 a package that was missing on the computer went to the agents as a fault of the code. They could not repair it, but they
        changed the generated application. Once for each delivery: what they changed goes aside, and the application is written again.
        The same when an earlier version of AAI wrote the application and its checks found something: this version may write it better."""
        for r in self.db.query("SELECT id FROM pipelines WHERE status IN ('running','needs_attention') AND (context LIKE '%ENOTCACHED%' OR context LIKE '%NU1101%' OR context LIKE '%\"verify_app\"%' OR context LIKE '%\"code_review\"%')"):
            try:
                with self._lock:
                    p = self.get(r["id"])
                    stage = next((s for s in p["stages"] if s["key"] == "development"), None)
                    checked = {s["status"] for s in p["stages"] if s["key"] in ("verify_app", "code_review")}
                    if stage and (stage["status"] not in ("succeeded", "skipped") or checked & {"blocked", "failed"}) and (p["status"] == "running" or self._autopilot(p)):
                        self._written_again(p, stage)
            except Exception:  # noqa: BLE001 - never stop the loop
                log.exception("The application of delivery %s could not be written again", r["id"])

    def _written_again(self, p: dict[str, Any], stage: dict[str, Any]) -> str:
        """``no``, ``waits`` (the agent stops first) or ``back``."""
        ctx = p["context"]
        found = self._open_notes(p)
        notes = [n for n in found if n.get("stage") == "verify_app"]
        # Up to 2.6.4 a model was left alone with the review. It read no code and answered that the requirements are missing.
        unread = [] if ctx.get("change_requests") or ctx.get("review_again") or not driven_review.enabled() else [
            n for n in found if n.get("stage") == "code_review" and not any(m in str(n.get("detail")) for m in driven_review.OURS)]
        if not (notes or unread) or not self._generator(p):
            return "no"
        ws, store, point = self._workspace(p), self.orch.services.get("checkpoints"), None
        older = int((output.record(ws) or {}).get("generator") or generators.VERSION) < generators.VERSION and not ctx.get("change_requests")
        blamed = notes if older else [n for n in notes if build_packages.said_missing(n.get("detail"))]
        if ctx.get("written_again") and not older:
            blamed = []
        if not blamed and (not unread or (output.record(ws) or {}).get("stack") not in stacks.STACKS):
            return "no"
        why = "The packages of the application were missing on this computer, which no agent can repair."
        if not blamed:
            why = "The code review of an earlier version of AAI did not read the code."
        elif older:
            why = "An earlier version of AAI wrote the application, and this version writes it better."
        # Also the earlier tasks of this delivery that a person retried: they would write into the new application.
        earlier = [{**stage, "task_id": t["id"]} for t in self._builders(p) if t["status"] not in ("succeeded", "failed", "cancelled")]
        if not all([self._agent_stopped(p, s, why) for s in [stage, *earlier]]):
            return "waits"
        if store is not None:
            point = store.create(p["project_id"], label="Before the application is written again", actor="pipeline")
        blamed = [*blamed, *unread]
        since = min(str(n.get("at") or "") for n in blamed)
        moved = self._undo_changes(ws, [t["id"] for t in self._builders(p)], since)
        ctx["written_again"] = {"at": now_iso(), "checkpoint": point, "set_aside": moved}
        ctx["write_again"] = True
        if unread:
            ctx["review_again"] = now_iso()  # once for each delivery
        ctx["fix_notes"] = [n for n in ctx.get("fix_notes") or [] if n not in blamed]
        for key in ("fix_tasks", "repairs", "recovery", "set_aside", "last_evidence", "stuck_cycles"):
            ctx.pop(key, None)
        (ctx.get("prefer_model") or {}).pop("development", None)
        ctx["fix_cycles"] = 0
        self._save_ctx(p["id"], ctx)
        self.audit.record(actor="pipeline", actor_type="system", action="pipeline.written_again", project_id=p["project_id"], target=f"pipeline:{p['id']}", details=ctx["written_again"])
        self._restart(p["id"], "development", actor="AAI", reason=f"{why} The application is written again.")
        return "back"

    def _documents_back(self) -> None:
        """Up to 2.6.4 an agent that wrote code could replace a document that people approved: a model without a repair for a finding
        wrote its complaint over the requirements. The text that the step had finished with comes back from a checkpoint."""
        for r in self.db.query("SELECT id, project_id FROM pipelines WHERE status IN ('running','waiting','needs_attention') ORDER BY id"):
            try:
                last = self.db.one("SELECT MAX(id) AS id FROM tasks WHERE project_id=?", (r["project_id"],))["id"]
                if self._documents_seen.get(r["id"]) != last:
                    with self._lock:
                        self._put_back(self.get(r["id"]))
                    self._documents_seen[r["id"]] = last
            except Exception:  # noqa: BLE001 - never stop the loop
                log.exception("The documents of delivery %s could not be checked", r["id"])

    def _put_back(self, p: dict[str, Any]) -> list[str]:
        ws, store = self._workspace(p), self.orch.services.get("checkpoints")
        if store is None:
            return []
        wrong: dict[str, set[str]] = {}
        for s in p["stages"]:
            ev = s["evidence"] or {}
            rel = ev.get("artifact")
            if s["status"] != "succeeded" or s["type"] == "approval" or rel not in APPROVED:
                continue
            right = {str(x) for x in (ev.get("artifact_sha256"), (ev.get("loaded") or {}).get("sha")) if x}
            if right and not (_sums(ws / rel) & right):
                wrong[rel] = right
        by_agents = set(self._touched(ws, [t["id"] for t in self._builders(p)])) if wrong else set()
        back: dict[str, bytes] = {}
        for rel, right in wrong.items():
            # A person who changed it afterwards keeps the change; it is approved again before the delivery goes on.
            if rel not in by_agents or self.db.one("SELECT id FROM audit WHERE project_id=? AND target=? AND actor_type='user' AND action IN ('workspace.save','workspace.delete') LIMIT 1", (p["project_id"], rel)):
                continue
            tried: set[str] = set()
            for c in self.db.query("SELECT manifest FROM ws_checkpoints WHERE project_id=? ORDER BY id DESC", (p["project_id"],)):
                sha = json.loads(c["manifest"]).get(rel)
                if not sha or sha in tried:
                    continue
                tried.add(sha)
                try:
                    data = store.content(p["project_id"], sha)
                except ValueError:  # this checkpoint is not complete
                    continue
                if _sums(data) & right:
                    back[rel] = data
                    break
        if back:
            point = store.create(p["project_id"], label="Before the approved documents are put back", actor="pipeline")
            for rel, data in back.items():
                store.put(p["project_id"], rel, data)
            self.audit.record(actor="pipeline", actor_type="system", action="pipeline.documents_back", project_id=p["project_id"], target=f"pipeline:{p['id']}",
                              details={"files": sorted(back), "checkpoint": point})
        return sorted(back)

    def _builders(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        """The tasks of this delivery that wrote code."""
        return self.db.query("SELECT id, status FROM tasks WHERE project_id=? AND created_by=? AND agent_id IN ('autonomous_coding','technical_recovery') ORDER BY id",
                             (p["project_id"], f"pipeline:{p['id']}"))

    def _agent_stopped(self, p: dict[str, Any], stage: dict[str, Any], why: str) -> bool:
        """Ends the agent of this step. False while it does its last step, so that no file is in use."""
        if not stage.get("task_id"):
            return True
        state = self.orch.task(stage["task_id"])["status"]
        if state in ("queued", "running", "paused", "pause_requested", "waiting_approval"):
            self.orch.control(stage["task_id"], "cancel", f"pipeline:{p['id']}")
            state = self.orch.task(stage["task_id"])["status"]
        if state == "cancel_requested":
            self._set_stage(stage["id"], "running", message=f"{why} Task #{stage['task_id']} stops first.")
            return False
        return True

    def _touched(self, ws: Path, tasks: list[int], since: str = "") -> list[str]:
        """The files that these tasks wrote, changed or deleted (from a time on), inside the project folder."""
        out: dict[str, None] = {}
        for tid in tasks:
            for e in self.orch.events(tid):
                data = e.get("data") or {}
                if e["kind"] != "action" or str(e["ts"]) < since or data.get("tool") not in ("write_file", "edit_file", "delete_file", "save_artifact"):
                    continue
                args = data.get("args") or {}
                name = ARTIFACTS.get(str(args.get("kind")), "") if data["tool"] == "save_artifact" else str(args.get("path") or "")
                path = Path(os.path.normpath(name.replace("\\", "/")))
                if name and "{" not in name and not path.is_absolute() and ".." not in path.parts and ".git" not in path.parts:
                    out[path.as_posix()] = None
        return list(out)

    def _undo_changes(self, ws: Path, tasks: list[int], since: str = "") -> list[str]:
        """The files of these tasks go to a folder of their own, and the generator writes its own files anew. Documents stay."""
        known, moved = output.record(ws) or {"files": {}}, []
        place = ws / ASIDE / datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        names = [n for n in self._touched(ws, tasks, since) if not n.startswith("docs/aai/")]
        # "npm install" makes a second file and a folder beside a package.json.
        names += [f"{n.removesuffix('package.json')}{x}" for n in names if Path(n).name == "package.json" and n not in known["files"] for x in ("package-lock.json", "node_modules")]
        for name in names:
            path = ws / name
            if name in known["files"] and path.is_file() and output.checksum(path.read_bytes()) == known["files"][name]:
                continue  # as AAI wrote it
            if path.exists():
                try:
                    (place / name).parent.mkdir(parents=True, exist_ok=True)
                    path.rename(place / name)
                    moved.append(name)
                except OSError:  # in use by another program: it stays
                    continue
            output.forget(ws, name)
        return moved

    def _take_new(self, ws: Path, tasks: list[int]) -> list[str]:
        """An agent had written a file of the same name before the application was generated: the generated one takes its place."""
        took, place = [], ws / ASIDE / datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        for name in self._touched(ws, tasks):
            new = ws / f"{name}.aai-new"
            if new.is_file():
                (place / name).parent.mkdir(parents=True, exist_ok=True)
                if (ws / name).is_file():
                    (ws / name).replace(place / name)
                new.replace(ws / name)
                took.append(name)
        return took

    def _old_limits(self) -> None:
        """Deliveries that an earlier version could not generate go back to the design. One that stopped goes on by itself only in Full Auto."""
        for r in self.db.query("SELECT id FROM pipelines WHERE status IN ('running','needs_attention') AND context LIKE '%\"not_generated\"%'"):
            try:
                with self._lock:
                    p = self.get(r["id"])
                    stage = next((s for s in p["stages"] if s["key"] == "development"), None)
                    if stage and stage["status"] not in ("succeeded", "skipped") and (p["status"] == "running" or self._autopilot(p)):
                        self._generator_again(p, stage)
            except Exception:
                log.exception("Delivery %s could not go back to the generator", r["id"])

    def _generator_again(self, p: dict[str, Any], stage: dict[str, Any]) -> str:
        """An earlier version of AAI refused a large project, so an agent began to write the application by hand. This version can make
        it: the delivery goes back to the design once. ``no``, ``waits`` (the agent stops first) or ``back``."""
        tech = p["context"].get("technology") or {}
        stack = chosen(str(tech.get("id")), tech.get("details") or {})
        if tech.get("generator") or not stack or not OLD_LIMIT.search(str(tech.get("not_generated") or "")) or p["context"].get("generator_again"):
            return "no"
        own = [t["id"] for t in self._builders(p)]
        if not self._agent_stopped(p, stage, "This version of AAI can make the application of this project, so the design is made."):
            return "waits"
        ws, store, point = self._workspace(p), self.orch.services.get("checkpoints"), None
        if store is not None:
            point = store.create(p["project_id"], label="Before the application is generated", actor="pipeline")
        moved = self._set_aside(ws, own)
        why = tech.pop("not_generated")
        tech.update(generator=stack, verify=stacks.commands(stack), label=f"{stacks.STACKS[stack].language}, {stacks.STACKS[stack].framework}, React + TypeScript")
        p["context"]["generator_again"] = {"at": now_iso(), "because": why, "checkpoint": point, "set_aside": moved}
        for key in ("items", "fix_notes", "false_claims", "set_aside", "recovery"):
            p["context"].pop(key, None)  # about the code that was written by hand
        (p["context"].get("prefer_model") or {}).pop("development", None)
        p["context"]["fix_cycles"] = 0
        self._save_ctx(p["id"], p["context"])
        self.audit.record(actor="pipeline", actor_type="system", action="pipeline.generator_again", project_id=p["project_id"], target=f"pipeline:{p['id']}", details=p["context"]["generator_again"])
        self._restart(p["id"], "engineering_model", actor="AAI", reason=f"This version of AAI can make the application. An earlier one could not: {why[:200]}")
        return "back"

    def _safer_again(self) -> None:
        """This version of AAI knows safety checks that the application of a delivery does not have. In Full Auto the delivery goes back
        to the design once, and the application is written, tested and put on the test server with them."""
        for r in self.db.query("SELECT id, project_id FROM pipelines WHERE status IN ('running','waiting','needs_attention') AND context LIKE '%\"generated\"%' ORDER BY id"):
            try:
                rows = blueprints.versions(self.orch.knowledge, r["project_id"])
                if not rows or rows[0]["status"] != "approved" or self._safe_seen.get(r["id"]) == (looked := (rows[0]["id"], now_iso()[:13])):
                    continue
                with self._lock:
                    p = self.get(r["id"])
                    if not self._autopilot(p) or blueprints.technology(p["context"]) != "aspnet" or next((s["status"] for s in p["stages"] if s["key"] == "development"), "") != "succeeded":
                        continue
                    if self.db.one("SELECT COUNT(*) AS n FROM tasks WHERE project_id=? AND agent_id='demo_data' AND status IN ('queued','running')", (r["project_id"],))["n"]:
                        continue  # the application is being filled: it is changed afterwards
                    made = safety_checks.complete(self.orch.knowledge.models.get(rows[0]["id"])["body"])[1]
                    self._safe_seen[r["id"]] = looked  # it takes some seconds, so once an hour is enough
                    had = set((p["context"].get("safer") or {}).get("keys") or [])
                    if not {k for k, _, _ in made} - had:
                        continue
                    self._restart(p["id"], "engineering_model", actor="AAI", reason=f"This version of AAI knows {len(made)} safety checks that the application does not have. It is made again with them.")
                    ctx = self.get(p["id"])["context"]
                    ctx["safer"] = {"at": now_iso(), "keys": sorted(had | {k for k, _, _ in made}), "added": [note for _, _, note in made]}
                    self._save_ctx(p["id"], ctx)
                    self.audit.record(actor="pipeline", actor_type="system", action="pipeline.safer_again", project_id=p["project_id"], target=f"pipeline:{p['id']}", details=ctx["safer"])
            except Exception:  # noqa: BLE001 - never stop the loop
                log.exception("The safety checks of delivery %s could not be completed", r["id"])

    def _set_aside(self, ws: Path, tasks: list[int]) -> list[str]:
        """The folders and files that the development agent began by hand go to a folder of their own; nothing is deleted. Only what its
        tasks wrote or named in a command counts, never the documents."""
        words = ""
        for tid in tasks:
            for e in self.orch.events(tid):
                if e["kind"] in ("action", "observation") and (e.get("data") or {}).get("tool") in ("write_file", "edit_file", "run_command"):
                    words += "\n" + json.dumps(e["data"].get("args") or {}, ensure_ascii=False)
        moved, place = [], ws / ASIDE / datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        for path in sorted(ws.iterdir()):
            if path.name.startswith(".") or path.name == "docs" or path.is_symlink() or not re.search(rf"(?<![\w.-]){re.escape(path.name)}(?![\w-])", words):
                continue
            try:
                place.mkdir(parents=True, exist_ok=True)
                path.rename(place / path.name)
                moved.append(path.name)
            except OSError:  # in use by another program: it stays, and the generated application is written beside it
                continue
        plan = ws / "docs/aai/dev_plan.json"
        if plan.is_file():
            place.mkdir(parents=True, exist_ok=True)
            plan.replace(place / plan.name)
        return moved

    def _blueprint_state(self, p: dict[str, Any], stack: str, auto: dict[str, Any] | None) -> tuple[str, str, dict[str, Any] | None]:
        """``ready`` with the version, ``waiting`` for a person, or ``impossible``; and why."""
        k, pid = self.orch.knowledge, p["project_id"]
        details = (p["context"].get("technology") or {}).get("details") or {}
        got = blueprints.compose(k, self._workspace(p), self.orch.project(pid), stack)
        body = got["body"]
        wrong = got["problems"]
        if body is not None:
            wanted = choice_of(stack, details)
            body["stack"] = {**wanted, **{x: v for x, v in (body.get("stack") or {}).items() if x == "deployment" or x == "orm" and wanted["database"] == "sqlserver"}}
            wrong = wrong or stacks.problems(body["stack"])
        if wrong:
            return "impossible", " ".join(wrong[:4]), None
        rows = k.models.versions(pid, "blueprint", blueprints.KEY)
        last = k.models.get(rows[0]["id"]) if rows else None
        if last is None or json.dumps(last["body"], sort_keys=True) != json.dumps(body, sort_keys=True):
            last = k.models.get(k.models.save(pid, "blueprint", blueprints.KEY, str(body["project"]["name"]), body, by="AAI", source=blueprints.source(got["taken"])))
        note = f" Left out, because it does not fit to the tables: {'; '.join(got['left_out'][:4])}." if got["left_out"] else ""
        if last["status"] == "draft" and auto and self.approvals.autopilot.covers(pid, "architecture"):
            try:
                k.models.decide(last["id"], "approved", by="autopilot", comment=f"Approved automatically: Fully automated mode, allowed by {auto['by']}. No person reviewed it.")
            except ValueError as e:
                return "impossible", str(e), None
            self.approvals.autopilot.record(pid, "model.approved_automatically", f"blueprint:{blueprints.KEY}", {"allowed_by": auto["by"]})
            last = k.models.get(last["id"])
        if last["status"] != "approved":
            open_ = sum(1 for part in blueprint.STATEMENTS for s in body.get(part, []) if s.get("origin") == "ai" and s.get("status", "proposed") == "proposed")
            what = "Change and approve" if last["status"] == "rejected" else "Approve"
            return "waiting", f"{what} the blueprint, version {last['version']} (Blueprint page), then the application is made from it. It holds {open_} assumptions of AAI to look at.{note}", last
        return "ready", note, last

    def _generate(self, p: dict[str, Any], stage: dict[str, Any], stack: str, version: dict[str, Any]) -> bool | None:
        """Write the application. None: the development agent goes on with what is left."""
        ws, body, ctx = self._workspace(p), version["body"], p["context"]
        was, made, point = output.record(ws), None, None
        again = ctx.pop("write_again", None)
        if again or was is None or was.get("blueprint") != blueprint.digest(body) or was.get("stack") != stack or was.get("generator") != generators.VERSION:
            store = self.orch.services.get("checkpoints")
            if store is not None:
                point = store.create(p["project_id"], label=f"Before generating blueprint version {version['version']}", actor="pipeline")
            try:
                made = generators.into(ws, body, stack)
            except generators.GeneratorError as e:
                self._set_stage(stage["id"], "blocked", evidence={**(stage["evidence"] or {}), "blocked_on": "decision"},
                                message=f"{e} Look at the comparison on the Blueprint page and generate there, then retry this step.")
                return False
            if again or was is None:
                took = self._take_new(ws, [t["id"] for t in self._builders(p)])
                made["files"]["kept"] = [n for n in made["files"]["kept"] if n not in took]
            self.audit.record(actor="pipeline", actor_type="system", action="blueprint.generate", project_id=p["project_id"], target=f"pipeline:{p['id']}",
                              details={"version": version["version"], "stack": stack, "checkpoint": point, **{k: len(v) for k, v in made["files"].items()}})
        files = sorted((output.record(ws) or {})["files"])
        blueprints.write_plan(ws, body, stack, files, [x for x in ((ctx.get("technology") or {}).get("details") or {}).get("integration") or [] if x not in OWN_INTEGRATION])
        facts = {"stack": stack, "framework": stacks.STACKS[stack].framework, "blueprint": version["version"], "files": len(files), "checkpoint": point,
                 "kept": (made or {}).get("files", {}).get("kept", [])[:20]}
        if self._packages_absent(p, {**stage, "evidence": {**(stage["evidence"] or {}), "generated": facts}}, self._verify(p, {"verify": "technology"})):
            return False
        items = self._plan_items(p)
        todo = [i for i in items if i.get("status") not in ("done", "later")]
        later = [i for i in items if i.get("status") == "later"]
        facts["later"] = len(later)
        notes = [n for n in self._open_notes(p) if n.get("stage") not in ("development", None)]
        if todo or notes or ctx.get("change_requests"):
            ctx["generated"] = facts
            return None
        ctx["generated"] = facts
        self._save_ctx(p["id"], ctx)
        self._set_stage(stage["id"], "succeeded", evidence={"generated": facts},
                        message=f"AAI made the application from blueprint version {version['version']}: {len(files)} files, {facts['framework']}. "
                                + (f"{len(later)} stories may need more than the blueprint holds. They are in the plan as \"left for a person\": when the application is built, ask for what is missing"
                                   " with a change request." if later else "Every story is answered by the blueprint, so no agent had to write code.") + " The next step builds, starts and checks it.")
        return True

    def _model_with_generator(self, p: dict[str, Any], stage: dict[str, Any], stack: str, auto: dict[str, Any] | None, default: list[list[str]]) -> tuple[bool, str]:
        """(may the delivery go on, note). Without a person nothing waits: the agent then writes the application."""
        state, why, version = self._blueprint_state(p, stack, auto)
        if state == "ready":
            return True, f" The application is made from blueprint version {version['version']}.{why}"
        if auto:
            self._without_generator(p, default, why)
            return True, f" The application cannot be made from a blueprint: {why} The development agent writes it, with the same technology."
        message = why if state == "waiting" else f"There is no blueprint to make the application from yet: {why} Correct it on the Data Model, Workflows or Blueprint page. AAI looks again by itself."
        if (stage["status"], stage["message"]) != ("waiting", message[:2000]):
            self._set_stage(stage["id"], "waiting", message=message)
        return False, ""


def model_technology(ctx: dict[str, Any]) -> str:
    """Generated applications hold the code of rules and workflows already, so there is no second copy in the documents."""
    tech = ctx.get("technology") or {}
    return "" if blueprints.technology(ctx) else str(tech.get("id") or "")
