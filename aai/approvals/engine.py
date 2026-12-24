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
* Segregation of duties: in the stages of the setting ``approvals.separation_of_duties``, a person who started the work
  or changed it by hand cannot approve it (``conflict``). The parts of AAI that request approvals say who these people
  are (``involved``); a request made in the name of a pipeline therefore does not hide the person behind it.
* A rejection needs a reason: the next attempt works from it.
* Stand-ins: a person can name somebody who decides for them until a day, in some or all stages. The stand-in decides with
  the role of the absent person, and the record names both. A stand-in cannot pass the task on, cannot approve what the
  absent person must not approve, and the two of them count as one person where several must approve.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any

from ..security.auth import User
from ..security.rbac import STAGE_APPROVERS, can_access_project, can_approve_stage, has_permission
from .autopilot import PERSON_ONLY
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
        # callables (approval) -> {user name: what the person did}: the people behind a request
        self.involved: list[Any] = []
        self.separated: set[str] = {"production_release", "business_rules"}  # settings "approvals.separation_of_duties"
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
        row["decisions"] = self.db.query("SELECT username, role, decision, comment, artifact_hash, ts, on_behalf_of FROM"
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

    def conflict(self, approval: dict[str, Any], username: str) -> str | None:
        """Why this person must not approve the request, or None."""
        name = username.casefold()
        if str(approval["requested_by"]).casefold() == name:
            return "You cannot approve your own request."
        if approval["stage"] not in self.separated:
            return None
        people = {who.casefold(): why for ask in self.involved for who, why in ask(approval).items()}
        if name not in people:
            return None
        return (f"You cannot approve this: you {people[name]}. Another person with the role"
                f" {' or '.join(sorted(STAGE_APPROVERS.get(approval['stage'], set()))).replace('_', ' ')} must decide"
                " (segregation of duties).")

    def approvers(self, approval: dict[str, Any]) -> list[str]:
        """The active people who may approve this request."""
        out = []
        for u in self.db.query("SELECT username, roles, projects FROM users WHERE active=1 ORDER BY username"):
            roles, projects = loads(u["roles"], []), loads(u["projects"], [])
            if not can_access_project(roles, projects, approval["project_id"]) or self.conflict(approval, u["username"]):
                continue
            if can_approve_stage(roles, approval["stage"]) or self._principals(approval, u["username"]):
                out.append(u["username"])
        return out

    # --- stand-ins ----------------------------------------------------------------------------
    def stand_ins(self, *, username: str | None = None) -> list[dict[str, Any]]:
        """Stand-ins that count now or later; ``username``: only the ones this person gave or received."""
        rows = self.db.query("SELECT * FROM stand_ins WHERE ended_at IS NULL AND ends_at>? ORDER BY starts_at, id", (now_iso(),))
        return [{**r, "stages": loads(r["stages"], [])} for r in rows if username is None or username in (r["principal"], r["stand_in"])]

    def name_stand_in(self, principal: User, stand_in: str, *, starts_at: str, ends_at: str, stages: list[str] | None = None,
                      reason: str = "") -> int:
        mine = sorted(s for s in STAGE_APPROVERS if can_approve_stage(principal.roles, s))
        wanted = sorted(set(stages or mine))
        if not wanted or set(wanted) - set(mine):
            raise ApprovalError("You can only hand over stages that you may approve yourself.")
        other = self.db.one("SELECT username, roles FROM users WHERE username=? AND active=1", (stand_in,))
        if not other or other["username"] == principal.username:
            raise ApprovalError("Choose another active person.")
        if not has_permission(loads(other["roles"], []), "approval.decide"):
            raise ApprovalError(f"{stand_in} has no role that may decide approvals.")
        try:
            start, end = (datetime.fromisoformat(x) for x in (starts_at, ends_at))
            start, end = (x if x.tzinfo else x.replace(tzinfo=timezone.utc) for x in (start, end))
        except ValueError:
            raise ApprovalError("Give the first and the last moment as dates.") from None
        if not start < end or end < datetime.now(timezone.utc) or end - start > timedelta(days=90):
            raise ApprovalError("The end must be in the future, after the start, and at most 90 days after it.")
        cur = self.db.execute("INSERT INTO stand_ins (principal, stand_in, stages, starts_at, ends_at, reason, created_at) VALUES (?,?,?,?,?,?,?)",
                              (principal.username, other["username"], dumps(wanted), start.astimezone(timezone.utc).isoformat(timespec="milliseconds"),
                               end.astimezone(timezone.utc).isoformat(timespec="milliseconds"), reason.strip()[:500], now_iso()))
        return int(cur.lastrowid)

    def end_stand_in(self, stand_in_id: int, user: User) -> None:
        row = self.db.one("SELECT * FROM stand_ins WHERE id=? AND ended_at IS NULL", (stand_in_id,))
        if not row or not (user.username in (row["principal"], row["stand_in"]) or has_permission(user.roles, "users.manage")):
            raise LookupError("There is no such stand-in.")
        self.db.execute("UPDATE stand_ins SET ended_at=? WHERE id=?", (now_iso(), stand_in_id))

    def _principals(self, approval: dict[str, Any], username: str) -> list[tuple[str, list[str]]]:
        """The absent people this person may decide for, with the roles they lend: only what the absent person could do now."""
        out, now = [], now_iso()
        for s in self.stand_ins(username=username):
            if s["stand_in"] != username or s["starts_at"] > now or approval["stage"] not in s["stages"]:
                continue
            u = self.db.one("SELECT roles, projects FROM users WHERE username=? AND active=1", (s["principal"],))
            roles = can_approve_stage(loads(u["roles"], []), approval["stage"]) if u else []
            if roles and can_access_project(loads(u["roles"], []), loads(u["projects"], []), approval["project_id"]) \
                    and not self.conflict(approval, s["principal"]):
                out.append((s["principal"], roles))
        return out

    def decide(self, approval_id: int, user: User, decision: str, *, artifact_sha: str, comment: str = "") -> str:
        if decision not in ("approve", "reject"):
            raise ApprovalError("Decision must be approve or reject")
        a = self.get(approval_id)
        if a["status"] != "pending":
            raise ApprovalError(f"Approval is already {a['status']}.")
        if artifact_sha != a["artifact_hash"]:
            raise ApprovalError("The artifact changed since approval was requested; review the current version.")
        policy = a["policy"]

        def usable(roles: list[str]) -> list[str]:
            return [r for r in roles if policy.get("type") != "roles" or r in policy.get("roles", [])]
        roles, behalf = usable(can_approve_stage(user.roles, a["stage"])), None
        if not roles:  # with an own role a person decides for themselves
            spoken = {x for d in a["decisions"] for x in (d["username"], d["on_behalf_of"])}
            for principal, lent in self._principals(a, user.username):
                if usable(lent) and principal not in spoken:
                    roles, behalf = usable(lent), principal
                    break
        if not roles:
            raise ApprovalError(f"You are not an authorised approver for stage '{a['stage']}'.")
        if decision == "reject" and not comment.strip():
            raise ApprovalError("Write the reason for the rejection in the comment: the next attempt works from it.")
        conflict = self.conflict(a, user.username)
        if conflict and (decision == "approve" or a["requested_by"] == user.username):
            raise ApprovalError(conflict)
        if any(d["username"] == user.username for d in a["decisions"]):
            raise ApprovalError("You have already decided on this approval.")
        if any(d["on_behalf_of"] == user.username for d in a["decisions"]):
            raise ApprovalError("Your stand-in has already decided on this approval.")
        role = next((r for r in roles if r not in {d["role"] for d in a["decisions"]}), roles[0])
        self.db.execute("INSERT INTO approval_decisions (approval_id, user_id, username, role, decision, comment,"
                        " artifact_hash, ts, on_behalf_of) VALUES (?,?,?,?,?,?,?,?,?)",
                        (approval_id, user.id, user.username, role, decision, comment, artifact_sha, now_iso(), behalf))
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

    @staticmethod
    def without_a_person(approval: dict[str, Any]) -> bool:
        """An automatic approval of 1.2.0 for something only a person may approve: it no longer counts."""
        return bool(approval["automatic"]) and approval["stage"] in PERSON_ONLY

    def require_approved(self, approval_id: int | None, current_sha: str, stage: str) -> None:
        """Hard gate used before irreversible actions (e.g. production deployment)."""
        if approval_id is None:
            raise ApprovalError(f"Stage '{stage}' requires a human approval.")
        a = self.get(approval_id)
        if a["stage"] != stage or a["status"] != "approved" or a["artifact_hash"] != current_sha:
            raise ApprovalError(f"No valid approval for '{stage}' on this exact artifact.")
        if self.without_a_person(a):
            raise ApprovalError(f"Stage '{stage}' must be approved by a person; this approval was made automatically.")
