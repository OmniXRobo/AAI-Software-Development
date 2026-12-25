"""API of the engineering model (aai/engineering): business rules that run, data models and workflows."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any, Callable

from fastapi import Depends, FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from ..engineering import datamodel, rule_code, rules, workflow, workflow_code, workflow_runtime
from ..engineering import rule_runtime as rt
from ..engineering.store import APPROVAL_STAGE, KINDS
from ..knowledge.engine import logic_of
from ..pipeline import requirements_check
from ..quality.evidence import EVIDENCE_JSON
from ..security.rbac import STAGE_APPROVERS, has_permission
from . import routes_blueprint


class TryIn(BaseModel):
    data: dict[str, Any] = {}
    trigger: str = ""
    roles: list[str] = []
    today: str = ""
    drafts: bool = False


class LogicIn(BaseModel):
    logic: dict[str, Any]


class ModelIn(BaseModel):
    kind: str
    key: str = "main"
    name: str = ""
    source: str = ""
    body: dict[str, Any]
    expected: str | None = None  # the newest version the person has seen; "" for none. Without it nothing is compared.


class DecideIn(BaseModel):
    status: str
    comment: str = ""


class StepIn(BaseModel):
    """One step of a trial. Nothing is saved: the page sends the whole record each time."""

    record: dict[str, Any] | None = None
    action: str = ""
    actor: str = "me"
    roles: list[str] = []
    data: dict[str, Any] = {}
    comment: str = ""
    to: str = ""
    hours: int = Field(0, ge=0, le=100_000)  # time that passes before the step


def described(kind: str, body: dict[str, Any]) -> dict[str, Any]:
    """Everything AAI derives from a model, or what is wrong with it."""
    wrong = KINDS[kind](body)
    if wrong:
        return {"problems": wrong}
    if kind == "blueprint":
        return {"problems": [], **routes_blueprint.documents(body)}
    if kind == "data_model":
        return {"problems": [], "advice": datamodel.advice(body), "dictionary": datamodel.dictionary(body), "access": datamodel.access_matrix(body),
                "validation": datamodel.validation_matrix(body), "diagram": datamodel.diagram(body), "proof": datamodel.prove(body),
                "dialects": [{"id": d, "name": n, "executed": d in datamodel.EXECUTED} for d, n in datamodel.DIALECTS.items()]}
    return {"problems": [], "matrix": workflow.matrix(body), "diagram": workflow.diagram(body), "roles": workflow.roles_of(body),
            **workflow.coverage(body)}


def packed(files: dict[str, str], name: str) -> Response:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        for file, text in files.items():
            z.writestr(file, text)
    return Response(data.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})


def with_checks(rule: dict[str, Any]) -> dict[str, Any]:
    """A rule for the page: its logic in words and what still prevents it from running."""
    logic = logic_of(rule)
    wrong = rules.problems(logic) if logic is not None else []
    return {**rule, "logic": logic, "problems": wrong, "condition": rules.describe(logic["when"]) if logic and not wrong else ""}


def register(app: FastAPI, f: Any, *, need: Callable[[str], Any], check_project: Callable[..., None]) -> None:
    def runnable(ctx: Any, pid: int, drafts: bool = False) -> dict[str, dict[str, Any]]:
        check_project(ctx, pid)
        return f.knowledge.runnable_rules(pid, drafts=drafts)

    @app.post("/api/rules/check")
    def check(body: LogicIn, _ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        """What is wrong with the logic, or its condition in words and its test cases. Nothing is saved."""
        wrong = rules.problems(body.logic)
        return {"problems": wrong} if wrong else {"problems": [], "condition": rules.describe(body.logic["when"]),
                                                   **rules.cases_for("rule", body.logic)}

    @app.get("/api/projects/{pid}/rules/contradictions")
    def contradictions(pid: int, ctx: Any = Depends(need("project.read"))) -> list[dict[str, Any]]:
        return rules.conflicts({k: r["logic"] for k, r in runnable(ctx, pid, drafts=True).items()})

    @app.post("/api/projects/{pid}/rules/try")
    def try_rules(pid: int, body: TryIn, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        found = runnable(ctx, pid, body.drafts)
        try:
            return rules.decide({k: r["logic"] for k, r in found.items()}, body.data, trigger=body.trigger, roles=body.roles,
                                today=body.today or None)
        except ValueError as e:  # RuleError, or a day that is no date
            raise HTTPException(409, str(e) if isinstance(e, rules.RuleError) else "The day must be a date such as 2026-12-31.") from None

    @app.get("/api/projects/{pid}/rules/code")
    def code(pid: int, language: str, ctx: Any = Depends(need("project.read"))) -> Response:
        """The approved rules as program code with tests, in a ZIP file."""
        found = runnable(ctx, pid)
        if language not in rule_code.LANGUAGES:
            raise HTTPException(400, f"The language must be one of {', '.join(rule_code.LANGUAGES)}.")
        if not found:
            raise HTTPException(409, "There is no approved rule with logic yet.")
        try:
            files = rule_code.generate(found, language)
        except rules.RuleError as e:
            raise HTTPException(409, str(e)) from None
        f.audit.record(actor=ctx.user.username, action="rules.code", project_id=pid,
                       details={"language": language, "rules": {k: r["version"] for k, r in found.items()}})
        return packed(files, f"business_rules_{language}")

    @app.get("/api/projects/{pid}/requirements")
    def requirements(pid: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        """What the user stories leave open, and how far each story has come, from the project's own files."""
        check_project(ctx, pid)
        ws = Path(f.orchestrator.workspace(pid))

        def load(name: str) -> Any:
            try:
                return json.loads((ws / name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
        stories, cases, evidence = load("docs/aai/user_stories.json"), load("docs/aai/test_cases.json"), load(EVIDENCE_JSON)
        every = f.knowledge.rules(pid, all_versions=True)
        status = {r["rule_key"]: "draft" for r in every} | {r["rule_key"]: "approved" for r in every if r["status"] == "approved"}
        return {"stories": len(stories) if isinstance(stories, list) else 0, "findings": requirements_check.check(stories, cases, status),
                "trace": requirements_check.trace(stories, cases, load("docs/aai/dev_plan.json"),
                                                  [p.stem for p in (ws / "docs/aai/mockups").glob("*.html")], evidence if isinstance(evidence, dict) else {})}

    # --- data models and workflows ---------------------------------------------------------------------------------
    def model(ctx: Any, model_id: int) -> dict[str, Any]:
        m = f.models.get(model_id)
        if m is None:
            raise HTTPException(404, "Not found.")
        check_project(ctx, m["project_id"])
        return m

    def ready(m: dict[str, Any]) -> dict[str, Any]:
        if KINDS[m["kind"]](m["body"]):
            raise HTTPException(409, "This version still has problems. Correct them first.")
        return m

    def kind_of(kind: str) -> str:
        if kind not in KINDS:
            raise HTTPException(404, "There is no such kind of model.")
        return kind

    @app.get("/api/projects/{pid}/models/{kind}")
    def models(pid: int, kind: str, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        check_project(ctx, pid)
        return {"versions": f.models.versions(pid, kind_of(kind)),
                "may_decide": bool(set(ctx.user.roles) & STAGE_APPROVERS[APPROVAL_STAGE[kind]])}

    @app.post("/api/projects/{pid}/models")
    def save_model(pid: int, body: ModelIn, ctx: Any = Depends(need("project.write"))) -> dict[str, Any]:
        check_project(ctx, pid)
        before = f.models.versions(pid, body.kind, body.key) if body.kind == "blueprint" else []
        if body.kind == "blueprint" and body.expected is not None and body.expected != (f"{before[0]['id']} {before[0]['updated_at']}" if before else ""):
            who = ", ".join(e for e in before[0]["editors"] if e != ctx.user.username) if before else ""
            raise HTTPException(409, f"Another version was saved in the meantime{f' ({who})' if who else ''}. Open it before you save yours.")
        try:  # a blueprint keeps the note which approved parts it holds, so that they do not replace what was changed since
            mid = f.models.save(pid, body.kind, body.key, body.name, body.body, by=ctx.user.username, source=body.source or (before[0]["source"] if before else ""))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        f.audit.record(actor=ctx.user.username, action="model.save", project_id=pid, target=f"{body.kind}:{body.key}", details={"id": mid})
        return {"id": mid}

    @app.post("/api/projects/{pid}/models/{kind}/propose")
    def propose(pid: int, kind: str, ctx: Any = Depends(need("task.create"))) -> dict[str, Any]:
        """An analysis agent writes the first draft from the requirements and stories. A person still approves it."""
        check_project(ctx, pid)
        if kind == "blueprint":
            raise HTTPException(400, "Compose the blueprint from the approved parts instead.")
        tool = {"data_model": "propose_data_model", "workflow": "propose_workflow"}[kind_of(kind)]
        what = {"data_model": "the data model of the application: every table with its fields, links, limits, unique combinations and access by"
                              " role", "workflow": "the workflow of each main record of the application: states, transitions, roles, conditions"
                              " and approvals, one workflow at a time"}[kind]
        tid = f.orchestrator.create_task(
            project_id=pid, title={"data_model": "Propose the data model", "workflow": "Propose the workflows"}[kind],
            agent_id={"data_model": "data_matrix", "workflow": "business_rules_discovery"}[kind], created_by=ctx.user.username,
            instructions=f"Read docs/aai/REQUIREMENTS.md and docs/aai/user_stories.json if they exist, and the existing code. Write {what}. Use"
                         f" only what the documents say; name what they leave open in your summary. Save it with {tool}, correct what AAI"
                         " refuses, then call finish.")
        return {"task_id": tid}

    @app.post("/api/models/check")
    def check_model(body: ModelIn, _ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        """The documents of a model that is not saved yet."""
        return described(kind_of(body.kind), body.body)

    @app.get("/api/models/{model_id}")
    def read_model(model_id: int, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        m = model(ctx, model_id)
        return {**m, "documents": described(m["kind"], m["body"])}

    @app.post("/api/models/{model_id}/status")
    def decide_model(model_id: int, body: DecideIn, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        m = model(ctx, model_id)
        decides = body.status in ("approved", "retired")
        approvers = STAGE_APPROVERS[APPROVAL_STAGE[m["kind"]]]
        if decides and not set(ctx.user.roles) & approvers:
            raise HTTPException(403, f"Only these roles approve or retire it: {', '.join(sorted(approvers))}.")
        if not decides and not has_permission(ctx.user.roles, "project.write"):
            raise HTTPException(403, "Permission 'project.write' required.")
        try:
            f.models.decide(model_id, body.status, by=ctx.user.username, comment=body.comment, separate="business_rules" in f.approvals.separated)
        except ValueError as e:
            raise HTTPException(409, str(e)) from None
        f.audit.record(actor=ctx.user.username, action="model.status", project_id=m["project_id"], target=f"{m['kind']}:{m['item_key']}",
                       details={"version": m["version"], "status": body.status, "comment": body.comment[:500]})
        return {"ok": True}

    @app.get("/api/models/{model_id}/script")
    def script(model_id: int, dialect: str, before: int | None = None, ctx: Any = Depends(need("project.read"))) -> Response:
        """The database scripts as a ZIP: for a new database, or from the version ``before`` to this one with the way back."""
        m = ready(model(ctx, model_id))
        if m["kind"] != "data_model" or dialect not in datamodel.DIALECTS:
            raise HTTPException(400, f"Choose a data model and one of {', '.join(datamodel.DIALECTS)}.")
        name, body = f"{m['item_key']}_v{m['version']}", m["body"]
        if before is None:
            files = {"create.sql": datamodel.script(datamodel.create(body, dialect), dialect, f"New database for {name}"),
                     "drop.sql": datamodel.script(datamodel.drop(body, dialect), dialect, f"Removes ALL tables and data of {name}")}
        else:
            old = ready(model(ctx, before))
            if (old["project_id"], old["kind"], old["item_key"]) != (m["project_id"], m["kind"], m["item_key"]):
                raise HTTPException(400, "Choose another version of the same model.")
            plan, back = datamodel.migration(old["body"], body, dialect), datamodel.undo(old["body"], body, dialect)
            if plan["blocked"]:
                raise HTTPException(409, " ".join(plan["blocked"]))
            title = f"{m['item_key']} from version {old['version']} to {m['version']}"
            notes = [f"{title} ({datamodel.DIALECTS[dialect]})", "", "1. Make a backup and try all steps on a copy.",
                     "2. Run 1_check.sql. Every number must be 0; otherwise correct the records first.", "3. Run 2_change.sql.", "",
                     "This data is gone afterwards and only in the backup:", *(f"- {x}" for x in plan["loses"] or ["nothing"]), ""]
            files = {"1_check.sql": datamodel.script([f"-- {c['why']}\n{c['sql']}" for c in plan["checks"]] or ["SELECT 0"], dialect, f"Checks before {title}"),
                     "2_change.sql": datamodel.script(plan["statements"] or ["SELECT 0"], dialect, title)}
            if back["blocked"]:
                notes += ["There is no script back; use the backup:", *(f"- {x}" for x in back["blocked"])]
            else:
                files["3_undo.sql"] = datamodel.script(back["statements"] or ["SELECT 0"], dialect, f"Back: {title}")
                notes.append("3_undo.sql goes back to the old structure. Removed fields come back empty.")
            files["README.txt"] = "\n".join(notes) + "\n"
        f.audit.record(actor=ctx.user.username, action="model.script", project_id=m["project_id"], target=f"{m['kind']}:{name}",
                       details={"dialect": dialect, "before": before})
        return packed(files, f"{name}_{dialect}")

    @app.get("/api/models/{model_id}/code")
    def flow_code(model_id: int, language: str, ctx: Any = Depends(need("project.read"))) -> Response:
        """An approved workflow as program code with tests, together with the approved business rules."""
        m = model(ctx, model_id)
        if m["kind"] != "workflow" or language not in rule_code.LANGUAGES:
            raise HTTPException(400, f"Choose a workflow and one of {', '.join(rule_code.LANGUAGES)}.")
        if m["status"] != "approved":
            raise HTTPException(409, "Only an approved workflow becomes program code.")
        try:
            files = workflow_code.generate(m["body"], language, f.knowledge.runnable_rules(m["project_id"]))
        except rules.RuleError as e:
            raise HTTPException(409, str(e)) from None
        f.audit.record(actor=ctx.user.username, action="model.code", project_id=m["project_id"], target=f"workflow:{m['item_key']}",
                       details={"version": m["version"], "language": language})
        return packed(files, f"workflow_{m['item_key']}_{language}")

    @app.post("/api/models/{model_id}/step")
    def step(model_id: int, body: StepIn, ctx: Any = Depends(need("project.read"))) -> dict[str, Any]:
        """Try a workflow. Nothing is saved; a refusal is an answer, not an error."""
        m = ready(model(ctx, model_id))
        if m["kind"] != "workflow":
            raise HTTPException(400, "Only a workflow can be tried.")
        run, start = workflow.runner(m["body"]), "2026-01-01T08:00:00"
        try:
            record = body.record or run.start(body.actor, start)
            now = rt.shift("datetime", rt.canonical("datetime", record["history"][-1]["at"]), "1", str(body.hours * 60)) or start
            if body.hours:
                record = run.tick(record, now)
            if body.action:
                record = run.act(record, body.action, body.actor, body.roles, body.data, body.comment, now, body.to)
        except workflow_runtime.Refused as e:
            return {"record": record, "refused": e.code, "reason": workflow.REASONS[e.code]}
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            raise HTTPException(400, "The record of the trial is not valid. Start again.") from None
        return {"record": record, "refused": "", "reason": ""}
