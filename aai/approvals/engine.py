"""Human approval engine (spec sections 32, 73, 76).

* An approval is bound to the SHA-256 of the artifact it approves. A decision made against a
  different hash is refused, and ``invalidate_if_changed`` voids an approval when the artifact
  changes afterwards.
* Only human users with a role listed for the stage in ``rbac.STAGE_APPROVERS`` can decide.
  There is no API for agents to decide, and the requester cannot approve their own request.
* Policies: ``any`` (first authorised approver), ``count`` (N distinct approvers) and
  ``roles`` (one approval from each listed role - sequential/parallel multi-level approval).
  Any rejection rejects.
* ``production_release`` always requires an approval; this is enforced again by the deployment
  gate (``require_approved``), not only by configuration.
"""

from __future__ import annotations

import hashlib
from typing import Any

from ..security.auth import User
from ..security.rbac import can_approve_stage
from ..storage.db import Database, dumps, loads, now_iso


class ApprovalError(Exception):
    pass


def artifact_hash(content: str | bytes) -> str:
    data = content.encode("utf-8") if isinstance(content, str) else content
    return hashlib.sha256(data).hexdigest()


class ApprovalEngine:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.autopilot: Any = None  # approvals.autopilot.Autopilot, set by the Factory
        self.listeners: list[Any] = []  # called with the new approval id (e-mail to approvers)

    def request(self, *, project_id: int, stage: str, title: str, artifact_ref: str, artifact_sha: str,
                requested_by: str, task_id: int | None = None, policy: dict[str, Any] | None = None) -> int:
        policy = policy or {"type": "any"}
        if policy.get("type") not in ("any", "count", "roles"):
            raise ApprovalError("Unknown approval policy")
        existing = self.db.one("SELECT id FROM approvals WHERE project_id=? AND stage=? AND artifact_hash=? AND"
                               " status='pending' AND COALESCE(task_id,-1)=COALESCE(?,-1)",
                               (project_id, stage, artifact_sha, task_id))
        if existing:  # idempotent: retries never create duplicates
            return existing["id"]
        cur = self.db.execute("INSERT INTO approvals (project_id, task_id, stage, title, artifact_ref, artifact_hash,"
                              " policy, status, requested_by, requested_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (project_id, task_id, stage, title, artifact_ref, artifact_sha, dumps(policy),
                               "pending", requested_by, now_iso()))
        aid = int(cur.lastrowid)
        if self.approve_automatically(aid):
            return aid
        for fn in self.listeners:
            try:
                fn(aid)
            except Exception:  # nosec B110 - notification failure must never block the request; it is logged
                pass
        return aid

    def approve_automatically(self, approval_id: int) -> bool:
        """In a project in the "Fully automated" mode, approve a pending request without a person. The record says so:
        no entry is made in the decisions, which are only people's."""
        a = self.get(approval_id)
        grant = self.autopilot.covers(a["project_id"], a["stage"]) if self.autopilot and a["status"] == "pending" else None
        if not grant or a["decisions"]:  # a person has started to decide: leave it to people
            return False
        self.db.execute("UPDATE approvals SET status='approved', decided_at=?, policy=? WHERE id=? AND status='pending'",
                        (now_iso(), dumps({**a["policy"], "automatic": grant}), approval_id))
        self.autopilot.record(a["project_id"], "approval.automatic", f"approval:{approval_id}",
                              {"stage": a["stage"], "title": a["title"], "sha": a["artifact_hash"],
                               "allowed_by": grant["by"]})
        return True

    def approve_waiting(self, project_id: int) -> int:
        """The mode was switched on while requests were waiting."""
        return sum(self.approve_automatically(a["id"]) for a in self.list(status="pending", project_id=project_id))

    def get(self, approval_id: int) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM approvals WHERE id=?", (approval_id,))
        if not row:
            raise ApprovalError("Approval not found")
        row["policy"] = loads(row["policy"], {})
        row["automatic"] = row["policy"].get("automatic")
        row["decisions"] = self.db.query("SELECT username, role, decision, comment, artifact_hash, ts FROM"
                                         " approval_decisions WHERE approval_id=? ORDER BY id", (approval_id,))
        return row

    def list(self, *, status: str | None = None, project_id: int | None = None,
             limit: int | None = None) -> list[dict[str, Any]]:
        sql, params = "SELECT * FROM approvals WHERE 1=1", []
        if status:
            sql += " AND status=?"
            params.append(status)
        if project_id:
            sql += " AND project_id=?"
            params.append(project_id)
        sql += " ORDER BY id DESC"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        rows = self.db.query(sql, params)
        for r in rows:
            r["policy"] = loads(r["policy"], {})
            r["automatic"] = r["policy"].get("automatic")
        return rows

    def decide(self, approval_id: int, user: User, decision: str, *, artifact_sha: str, comment: str = "") -> str:
        if decision not in ("approve", "reject"):
            raise ApprovalError("Decision must be approve or reject")
        a = self.get(approval_id)
        if a["status"] != "pending":
            raise ApprovalError(f"Approval is already {a['status']}.")
        if artifact_sha != a["artifact_hash"]:
            raise ApprovalError("The artifact changed since approval was requested; review the current version.")
        roles = can_approve_stage(user.roles, a["stage"])
        policy = a["policy"]
        if policy.get("type") == "roles":
            roles = [r for r in roles if r in policy.get("roles", [])]
        if not roles:
            raise ApprovalError(f"You are not an authorised approver for stage '{a['stage']}'.")
        if a["requested_by"] == user.username:
            raise ApprovalError("You cannot approve your own request.")
        if any(d["username"] == user.username for d in a["decisions"]):
            raise ApprovalError("You have already decided on this approval.")
        role = next((r for r in roles if r not in {d["role"] for d in a["decisions"]}), roles[0])
        self.db.execute("INSERT INTO approval_decisions (approval_id, user_id, username, role, decision, comment,"
                        " artifact_hash, ts) VALUES (?,?,?,?,?,?,?,?)",
                        (approval_id, user.id, user.username, role, decision, comment, artifact_sha, now_iso()))
        return self._evaluate(approval_id)

    def _evaluate(self, approval_id: int) -> str:
        a = self.get(approval_id)
        decisions = a["decisions"]
        policy = a["policy"]
        status = "pending"
        if any(d["decision"] == "reject" for d in decisions):
            status = "rejected"
        else:
            approvals = [d for d in decisions if d["decision"] == "approve"]
            if policy.get("type") == "any" and approvals:
                status = "approved"
            elif policy.get("type") == "count" and len(approvals) >= int(policy.get("count", 1)):
                status = "approved"
            elif policy.get("type") == "roles" and set(policy.get("roles", [])) <= {d["role"] for d in approvals}:
                status = "approved"
        if status != "pending":
            self.db.execute("UPDATE approvals SET status=?, decided_at=? WHERE id=?", (status, now_iso(), approval_id))
        return status

    def invalidate_if_changed(self, approval_id: int, current_sha: str) -> bool:
        a = self.get(approval_id)
        if a["artifact_hash"] != current_sha and a["status"] in ("pending", "approved"):
            self.db.execute("UPDATE approvals SET status='invalidated', decided_at=? WHERE id=?",
                            (now_iso(), approval_id))
            return True
        return False

    def require_approved(self, approval_id: int | None, current_sha: str, stage: str) -> None:
        """Hard gate used before irreversible actions (e.g. production deployment)."""
        if approval_id is None:
            raise ApprovalError(f"Stage '{stage}' requires a human approval.")
        a = self.get(approval_id)
        if a["stage"] != stage or a["status"] != "approved" or a["artifact_hash"] != current_sha:
            raise ApprovalError(f"No valid approval for '{stage}' on this exact artifact.")
