"""The approved and draft versions of data models and workflows. The same life as a business rule: an approved version is never
changed, a change makes a new draft, and the approved version stays in effect until the draft is approved."""

from __future__ import annotations

import json
from typing import Any

from ..storage.db import Database, dumps, loads, now_iso
from . import blueprint, datamodel, workflow
from .rules import KEY

KINDS = {"data_model": datamodel.problems, "workflow": workflow.problems, "blueprint": blueprint.problems}
PARTS = ("data_model", "workflow")  # what a blueprint is composed of
# Who approves: the same people as for the pipeline stages with this content (aai/security/rbac.py).
APPROVAL_STAGE = {"data_model": "database_design", "workflow": "business_rules", "blueprint": "architecture"}
STEPS = {"draft": ("approved", "rejected"), "rejected": ("draft",), "approved": ("retired",)}
MAX_SIZE = 20_000_000  # a blueprint holds every story and acceptance criterion: 5,000 of them are 2 MB


class ModelStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def save(self, project_id: int, kind: str, key: str, name: str, body: dict[str, Any], *, by: str, source: str = "") -> int:
        """Drafts may be incomplete; only the approval needs a model without problems."""
        if kind not in KINDS:
            raise ValueError(f"The kind must be one of {', '.join(KINDS)}.")
        if not KEY.fullmatch(key):
            raise ValueError("The key may contain only letters, digits and _ . -")
        text = json.dumps(body, ensure_ascii=False)  # keeps the order of tables and fields, which ``dumps`` sorts
        if len(text) > MAX_SIZE:
            raise ValueError("The model is too large.")
        with self.db.transaction():
            latest = self.db.one("SELECT * FROM eng_models WHERE project_id=? AND kind=? AND item_key=? ORDER BY version DESC LIMIT 1",
                                 (project_id, kind, key))
            if latest and latest["status"] == "draft":
                editors = sorted({*loads(latest["editors"], []), by})
                self.db.execute("UPDATE eng_models SET name=?, body=?, source=?, editors=?, updated_at=? WHERE id=?",
                                (name.strip() or key, text, source, dumps(editors), now_iso(), latest["id"]))
                return int(latest["id"])
            return int(self.db.execute(
                "INSERT INTO eng_models (project_id, kind, item_key, version, name, body, source, status, editors, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,'draft',?,?,?)", (project_id, kind, key, latest["version"] + 1 if latest else 1, name.strip() or key,
                                                           text, source, dumps([by]), now_iso(), now_iso())).lastrowid)

    def get(self, model_id: int) -> dict[str, Any] | None:
        return _row(self.db.one("SELECT * FROM eng_models WHERE id=?", (model_id,)))

    def versions(self, project_id: int, kind: str, key: str | None = None) -> list[dict[str, Any]]:
        """Newest first, without the bodies."""
        rows = self.db.query("SELECT id, project_id, kind, item_key, version, name, source, status, editors, created_at, updated_at, decided_by,"
                             " decided_at, decision_comment FROM eng_models WHERE project_id=? AND kind=?" + (" AND item_key=?" if key else "")
                             + " ORDER BY item_key, version DESC", (project_id, kind, key) if key else (project_id, kind))
        return [{**r, "editors": loads(r["editors"], [])} for r in rows]

    def in_effect(self, project_id: int, kind: str) -> list[dict[str, Any]]:
        return [_row(r) for r in self.db.query("SELECT * FROM eng_models WHERE project_id=? AND kind=? AND status='approved' ORDER BY item_key",
                                               (project_id, kind))]

    def decide(self, model_id: int, status: str, *, by: str, comment: str = "", separate: bool = True) -> dict[str, Any]:
        """``separate``: who wrote the version cannot approve it."""
        with self.db.transaction():
            m = self.get(model_id)
            if m is None:
                raise ValueError("Not found.")
            if status not in STEPS.get(m["status"], ()):
                raise ValueError(f"A version that is {m['status']} cannot become {status}.")
            if status == "rejected" and not comment.strip():
                raise ValueError("Write the reason of the rejection.")
            if status == "approved":
                if separate and by.casefold() in {e.casefold() for e in m["editors"]}:
                    raise ValueError("You wrote this version. Another person must approve it (segregation of duties).")
                wrong = KINDS[m["kind"]](m["body"])
                if not wrong and m["kind"] != "workflow":
                    wrong = datamodel.prove(m["body"] if m["kind"] == "data_model" else m["body"]["data_model"])["problems"]
                if wrong:
                    raise ValueError("It cannot be approved yet: " + " ".join(wrong[:5]))
                self.db.execute("UPDATE eng_models SET status='superseded' WHERE project_id=? AND kind=? AND item_key=? AND status='approved'",
                                (m["project_id"], m["kind"], m["item_key"]))
            self.db.execute("UPDATE eng_models SET status=?, decided_by=?, decided_at=?, decision_comment=? WHERE id=?",
                            (status, by, now_iso(), comment.strip()[:2000] or None, model_id))
            return m

    def context(self, project_id: int, budget: int = 6000) -> str:
        """What an agent must know of the approved models. What does not fit is named, never left out silently."""
        parts, left = [], budget
        for kind in PARTS:
            for m in self.in_effect(project_id, kind):
                text = f"{kind} {m['item_key']} v{m['version']} (approved, build exactly this):\n" + (
                    _model_text(m["body"]) if kind == "data_model" else _flow_text(m["body"]))
                if len(text) > left:
                    text = f"{kind} {m['item_key']} v{m['version']} (approved): too long for here, read it with read_engineering_model\n"
                parts.append(text)
                left -= len(text)
        return "".join(parts)


def _row(r: dict[str, Any] | None) -> dict[str, Any] | None:
    return None if r is None else {**r, "body": loads(r["body"], {}), "editors": loads(r["editors"], [])}


def _model_text(body: dict[str, Any]) -> str:
    out = []
    for r in datamodel.dictionary(body):
        if r["field"] == "id":
            out.append(f"\n- {r['entity']}: id")
        else:
            rules = "; ".join(filter(None, ["required" if r["required"] else "", r["rules"]]))
            out.append(f", {r['field']} {r['type']}" + (f" [{rules}]" if rules else ""))
    return "".join(out).lstrip("\n") + "\n"


def _flow_text(body: dict[str, Any]) -> str:
    out = [f"starts in {body['initial']}"]
    for r in workflow.matrix(body):
        more = "; ".join(f"{k}: {v}" for k, v in (("only if", r["condition"]), ("approvals", r["approvals"]), ("rejected to", r["rejected_to"])) if v)
        out.append(f"- {r['from']} --{r['transition']}--> {r['to']} by {', '.join(r['roles'])}" + (f" ({more})" if more else ""))
    return "\n".join(out) + "\n"
