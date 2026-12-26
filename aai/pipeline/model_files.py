"""The approved engineering model as files in the project: documents people can read, and code that AAI derived from it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..engineering import datamodel, rule_code, workflow, workflow_code
from ..engineering.store import PARTS
from ..knowledge.engine import logic_of

FOLDER = "docs/aai/model"
CODE = {"java": "java", "python": "python", "node": "javascript"}  # technology -> language of the generated code
PAGES = {"data_model": "Data Model", "workflow": "Workflows"}


def undecided(knowledge: Any, project_id: int) -> list[str]:
    """Drafts that a person has to approve or reject before they count."""
    out = [f"rule {r['rule_key']} (Business Rules page)" for r in knowledge.rules(project_id) if r["status"] == "draft" and logic_of(r) is not None]
    for kind in PARTS:
        latest: dict[str, dict[str, Any]] = {}
        for m in knowledge.models.versions(project_id, kind):
            latest.setdefault(m["item_key"], m)
        out += [f"{m['name']} ({PAGES[kind]} page)" for m in latest.values() if m["status"] == "draft"]
    return out


def in_effect(knowledge: Any, project_id: int) -> dict[str, int]:
    """Which versions count now, for example {"rule BR-1": 2, "data_model main": 1}."""
    return {f"rule {k}": r["version"] for k, r in knowledge.runnable_rules(project_id).items()} | {
        f"{kind} {m['item_key']}": m["version"] for kind in (*PARTS, "blueprint") for m in knowledge.models.in_effect(project_id, kind)}


def files(knowledge: Any, project_id: int, technology: str) -> dict[str, str]:
    """Path below FOLDER -> content."""
    out: dict[str, str] = {}
    rules = knowledge.runnable_rules(project_id)
    for m in knowledge.models.in_effect(project_id, "data_model"):
        body = m["body"]
        rows = "".join(f"| {r['entity']} | {r['field']} | {r['type']} | {'yes' if r['required'] else ''} | {_cell(r['rules'])} | {_cell(r['description'])} |\n"
                       for r in datamodel.dictionary(body))
        out["DATA_MODEL.md"] = (f"# Data model, version {m['version']}\n\n```mermaid\n{datamodel.diagram(body)}```\n\n"
                                f"| Table | Field | Type | Required | Rules | Description |\n|---|---|---|---|---|---|\n{rows}")
        out["data_model.json"] = json.dumps(body, ensure_ascii=False, indent=1) + "\n"
        for d in datamodel.DIALECTS:
            out[f"schema/{d}.sql"] = datamodel.script(datamodel.create(body, d), d, f"New database, data model version {m['version']}")
    language = CODE.get(technology)
    flows = knowledge.models.in_effect(project_id, "workflow")
    for m in flows:
        rows = "".join(f"| {r['from']} | {r['transition']} | {r['to']} | {', '.join(r['roles'])} | {_cell(r['condition'])} | {_cell(r['approvals'])} |"
                       f" {r['rejected_to']} |\n" for r in workflow.matrix(m["body"]))
        out[f"WORKFLOW_{m['item_key']}.md"] = (f"# Workflow {m['item_key']}, version {m['version']}\n\n```mermaid\n{workflow.diagram(m['body'])}```\n\n"
                                               "| From | Action | To | Roles | Only if | Approvals | Rejected to |\n|---|---|---|---|---|---|---|\n" + rows)
        if language:
            # Each workflow has its own package or folder, so two of them do not share a file name.
            name = "".join(c if c.isalnum() else "_" for c in m["item_key"].lower())
            made = workflow_code.generate(m["body"], language, rules, package=f"com.example.workflow.w_{name}")
            out |= {f"code/workflow_{name}/{f}": text for f, text in made.items()}
    if language and rules and not flows:
        out |= {f"code/{f}": text for f, text in rule_code.generate(rules, language).items()}
    return out


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def write(ws: Path, knowledge: Any, project_id: int, technology: str) -> list[str]:
    """Write the files and remove the ones of an earlier version that are not made any more. Returns the paths."""
    made, folder = files(knowledge, project_id, technology), ws / FOLDER
    manifest = folder / "manifest.json"
    try:
        old = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        old = []
    for name in old:
        path = folder / str(name)
        if name not in made and path.resolve().is_relative_to(folder.resolve()) and path.is_file():
            path.unlink()
    for name, text in made.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    folder.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"versions": in_effect(knowledge, project_id), "files": sorted(made)}, indent=1) + "\n", encoding="utf-8")
    return sorted(f"{FOLDER}/{name}" for name in made)
