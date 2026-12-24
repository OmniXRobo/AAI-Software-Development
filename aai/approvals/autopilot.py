"""The "Fully automated (no approvals)" mode of a project.

An authorised person switches it on for one project. From then on AAI does not wait for anyone in that project: every
approval request is approved when it is made, sign-offs are recorded and the technology follows the project's language.

* It is off unless a person switches it on, and works only while that person's account is active and still has the role
  that allowed it.
* Production releases and business functions that change live data keep asking, unless a release manager switched that
  on too.
* Every automatic decision is recorded as automatic (never as a person's decision) with the name of the person who
  switched the mode on, in the approval and in the audit log.
* It replaces waiting for people, nothing else: failed builds, tests, reviews and security scans still stop or go back.
"""

from __future__ import annotations

from typing import Any

from ..security.rbac import AUTOPILOT_LIVE_ROLES, PIPELINE_DECIDERS
from ..storage.db import Database, dumps, loads, now_iso

MODE = "autopilot"
LIVE_STAGES = {"production_release", "operations"}  # effects outside the project that cannot be undone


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
        """{"on", "live", "by", "live_by", "at"}: what AAI may decide by itself in this project now."""
        project = self.db.one("SELECT automation_mode FROM projects WHERE id=?", (project_id,))
        if not project or project["automation_mode"] != MODE:
            return {"on": False, "live": False}
        g = self._grant(project_id)
        on = bool(self._roles(g.get("by")) & PIPELINE_DECIDERS)
        live = on and bool(g.get("live_by")) and bool(self._roles(g["live_by"]) & AUTOPILOT_LIVE_ROLES)
        return {"on": on, "live": live, "by": g.get("by"), "live_by": g.get("live_by") if live else None,
                "at": g.get("at")}

    def covers(self, project_id: int, stage: str) -> dict[str, Any] | None:
        """Who allowed AAI to approve this stage by itself, or None: a person must approve."""
        s = self.state(project_id)
        if not s["on"] or (stage in LIVE_STAGES and not s["live"]):
            return None
        return {"by": s["live_by"] if stage in LIVE_STAGES else s["by"], "since": s["at"], "at": now_iso()}

    def set(self, project_id: int, mode: str, *, live: bool, user: Any) -> dict[str, Any]:
        project = self.db.one("SELECT automation_mode FROM projects WHERE id=?", (project_id,))
        if not project:
            raise AutopilotError("Project not found")
        if mode not in (MODE, "fully_automatic", "semi_automatic"):
            raise AutopilotError("Unknown automation mode")
        roles = set(user.roles)
        if not roles & (PIPELINE_DECIDERS | (AUTOPILOT_LIVE_ROLES if mode != MODE else set())):
            raise AutopilotError("Only administrators, product owners, project managers or technical leads can change"
                                 " how a project is approved")
        live = live and mode == MODE
        before = self._grant(project_id)
        live_by = user.username if live else None
        if live and not roles & AUTOPILOT_LIVE_ROLES:
            if not self.state(project_id)["live"]:
                raise AutopilotError("Only a release manager can let AAI release to production without asking")
            live_by = before.get("live_by")  # unchanged: the release manager who allowed it stays responsible
        if mode == MODE:
            self.db.execute("INSERT INTO system_state (key, value, updated_at) VALUES (?,?,?) ON CONFLICT(key)"
                            " DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                            (f"autopilot:{project_id}", dumps({"by": user.username, "live_by": live_by,
                                                               "at": now_iso()}), now_iso()))
        else:
            self.db.execute("DELETE FROM system_state WHERE key=?", (f"autopilot:{project_id}",))
        self.db.execute("UPDATE projects SET automation_mode=? WHERE id=?", (mode, project_id))
        self.audit.record(actor=user.username, action="project.automation_mode", project_id=project_id,
                          target=f"project:{project_id}", details={"from": project["automation_mode"], "to": mode,
                                                                   "production_without_asking": live})
        return self.state(project_id)

    def record(self, project_id: int, action: str, target: str, details: dict[str, Any]) -> None:
        self.audit.record(actor="autopilot", actor_type="system", action=action, project_id=project_id, target=target,
                          details={"automatic": True, **details})
