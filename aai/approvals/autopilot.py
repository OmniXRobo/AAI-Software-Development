"""The "Fully automated (no approvals)" mode of a project.

An authorised person switches it on for one project. From then on AAI does not wait for anyone in that project: every
approval request is approved when it is made, sign-offs are recorded and the technology follows the project's language.

* It is off unless a person switches it on, and works only while that person's account is active and still has the role
  that allowed it.
* A person always approves production releases and business functions that change live data (owner's decision of
  24 December 2026). The option of 1.2.0 to skip that too no longer exists; where it was on, it has no effect
  (``end_live_permission``).
* Every automatic decision is recorded as automatic (never as a person's decision) with the name of the person who
  switched the mode on, in the approval and in the audit log.
* It replaces waiting for people, nothing else: failed builds, tests, reviews and security scans still stop or go back.
"""

from __future__ import annotations

from typing import Any

from ..security.rbac import PIPELINE_DECIDERS, STAGE_APPROVERS
from ..storage.db import Database, dumps, loads, now_iso

MODE = "autopilot"
PERSON_ONLY = frozenset({"production_release", "operations"})  # effects outside the project that cannot be undone


class AutopilotError(ValueError):
    pass


class Autopilot:
    def __init__(self, db: Database, audit: Any) -> None:
        self.db = db
        self.audit = audit

    def _grant(self, project_id: int) -> dict[str, Any]:
        row = self.db.one("SELECT value FROM system_state WHERE key=?", (f"autopilot:{project_id}",))
        return loads(row["value"], {}) if row else {}

    def _roles(self, username: str | None) -> set[str]:
        row = self.db.one("SELECT roles FROM users WHERE username=? AND active=1", (username or "",))
        return set(loads(row["roles"], [])) if row else set()

    def state(self, project_id: int) -> dict[str, Any]:
        """{"on", "by", "at"}: may AAI decide by itself in this project now, and who allowed it."""
        project = self.db.one("SELECT automation_mode FROM projects WHERE id=?", (project_id,))
        if not project or project["automation_mode"] != MODE:
            return {"on": False}
        g = self._grant(project_id)
        on = bool(self._roles(g.get("by")) & PIPELINE_DECIDERS)
        return {"on": on, "by": g.get("by"), "at": g.get("at")}

    def covers(self, project_id: int, stage: str) -> dict[str, Any] | None:
        """Who allowed AAI to approve this stage by itself, or None: a person must approve."""
        if stage in PERSON_ONLY:
            return None
        s = self.state(project_id)
        return {"by": s["by"], "since": s["at"], "at": now_iso()} if s["on"] else None

    def end_live_permission(self) -> int:
        """At start: projects where 1.2.0 was allowed to release without asking now ask. Recorded for each project."""
        n = 0
        for r in self.db.query("SELECT key, value FROM system_state WHERE key LIKE 'autopilot:%'"):
            grant = loads(r["value"], {})
            if not grant.pop("live_by", None):
                continue
            self.db.execute("UPDATE system_state SET value=?, updated_at=? WHERE key=?", (dumps(grant), now_iso(), r["key"]))
            pid = int(r["key"].split(":", 1)[1])
            self.record(pid, "project.production_asks_again", f"project:{pid}",
                        {"reason": "a person approves every production release"})
            n += 1
        return n

    def set(self, project_id: int, mode: str, *, user: Any) -> dict[str, Any]:
        project = self.db.one("SELECT automation_mode FROM projects WHERE id=?", (project_id,))
        if not project:
            raise AutopilotError("Project not found")
        if mode not in (MODE, "fully_automatic", "semi_automatic"):
            raise AutopilotError("Unknown automation mode")
        roles = set(user.roles)
        if not roles & (PIPELINE_DECIDERS | (STAGE_APPROVERS["production_release"] if mode != MODE else set())):
            raise AutopilotError("Only administrators, product owners, project managers or technical leads can change"
                                 " how a project is approved")
        if mode == MODE:
            self.db.execute("INSERT INTO system_state (key, value, updated_at) VALUES (?,?,?) ON CONFLICT(key)"
                            " DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                            (f"autopilot:{project_id}", dumps({"by": user.username, "at": now_iso()}), now_iso()))
        else:
            self.db.execute("DELETE FROM system_state WHERE key=?", (f"autopilot:{project_id}",))
        self.db.execute("UPDATE projects SET automation_mode=? WHERE id=?", (mode, project_id))
        self.audit.record(actor=user.username, action="project.automation_mode", project_id=project_id,
                          target=f"project:{project_id}", details={"from": project["automation_mode"], "to": mode})
        return self.state(project_id)

    def record(self, project_id: int, action: str, target: str, details: dict[str, Any]) -> None:
        self.audit.record(actor="autopilot", actor_type="system", action=action, project_id=project_id, target=target,
                          details={"automatic": True, **details})
