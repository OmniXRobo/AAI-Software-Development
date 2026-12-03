"""Recurring agent tasks (spec: scheduling; IMPLEMENTATION_PLAN M5).

A schedule stores a task template and an interval. ``tick()`` creates a normal orchestrator task for
every due schedule, so scheduled work goes through the same approval gates, policy engine and
verification as any other task. Rules:

* No overlap: if the task created by the previous run is still active, the run is skipped and recorded.
* No catch-up storm: after downtime a due schedule runs once, then the next run is ``now + interval``.
* The kill switch suspends all schedules.
* Every run and skip is written to the audit log.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from ..storage.db import Database, dumps, loads, now_iso
from .engine import Orchestrator, OrchestratorError

ACTIVE = ("queued", "waiting_approval", "running", "paused", "pause_requested", "cancel_requested")
MIN_INTERVAL = 5
TEMPLATE_KEYS = {"title", "agent_id", "instructions", "stage", "priority", "verify_commands", "max_attempts"}


def _parse(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class Scheduler:
    def __init__(self, db: Database, orchestrator: Orchestrator, audit: Any) -> None:
        self.db, self.orch, self.audit = db, orchestrator, audit
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.extra_ticks: list[Any] = []  # other periodic jobs (blocker sync, stand-up schedules)

    # --- management -------------------------------------------------------------
    def create(self, *, project_id: int, name: str, interval_minutes: int, template: dict[str, Any],
               created_by: str, first_run_at: str | None = None) -> int:
        if interval_minutes < MIN_INTERVAL:
            raise OrchestratorError(f"Interval must be at least {MIN_INTERVAL} minutes")
        unknown = set(template) - TEMPLATE_KEYS
        if unknown:
            raise OrchestratorError(f"Unknown template fields: {', '.join(sorted(unknown))}")
        if not template.get("title") or not template.get("agent_id"):
            raise OrchestratorError("Template needs a title and an agent_id")
        self.orch.project(project_id)
        if template["agent_id"] not in self.orch.catalog.agents:
            raise OrchestratorError(f"Unknown agent '{template['agent_id']}'")
        for cmd in template.get("verify_commands") or []:
            if not isinstance(cmd, list) or not all(isinstance(c, str) for c in cmd):
                raise OrchestratorError("verify_commands must be a list of argv lists")
        first = first_run_at or now_iso()
        _parse(first)
        cur = self.db.execute(
            "INSERT INTO schedules (project_id, name, interval_minutes, task_template, enabled, next_run_at,"
            " created_by, created_at) VALUES (?,?,?,?,1,?,?,?)",
            (project_id, name, interval_minutes, dumps(template), first, created_by, now_iso()))
        sid = int(cur.lastrowid)
        self.audit.record(actor=created_by, action="schedule.create", project_id=project_id,
                          details={"schedule_id": sid, "name": name, "interval_minutes": interval_minutes})
        return sid

    def get(self, sid: int) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM schedules WHERE id=?", (sid,))
        if not row:
            raise OrchestratorError(f"Schedule #{sid} not found")
        row["task_template"] = loads(row["task_template"], {})
        row["enabled"] = bool(row["enabled"])
        if row.get("last_task_id"):
            t = self.db.one("SELECT status FROM tasks WHERE id=?", (row["last_task_id"],))
            row["last_task_status"] = t["status"] if t else None
        return row

    def list(self, project_id: int | None = None) -> list[dict[str, Any]]:
        sql = "SELECT id FROM schedules" + (" WHERE project_id=?" if project_id else "") + " ORDER BY id"
        return [self.get(r["id"]) for r in self.db.query(sql, (project_id,) if project_id else ())]

    def set_enabled(self, sid: int, enabled: bool, actor: str) -> None:
        s = self.get(sid)
        self.db.execute("UPDATE schedules SET enabled=? WHERE id=?", (1 if enabled else 0, sid))
        self.audit.record(actor=actor, action="schedule.enable" if enabled else "schedule.disable",
                          project_id=s["project_id"], details={"schedule_id": sid})

    def delete(self, sid: int, actor: str) -> None:
        s = self.get(sid)
        self.db.execute("DELETE FROM schedules WHERE id=?", (sid,))
        self.audit.record(actor=actor, action="schedule.delete", project_id=s["project_id"],
                          details={"schedule_id": sid})

    # --- execution --------------------------------------------------------------
    def tick(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Create tasks for due schedules. Returns what happened for each due schedule."""
        if self.orch.kill_switch():
            return []
        now = now or datetime.now(timezone.utc)
        out = []
        for row in self.db.query("SELECT id FROM schedules WHERE enabled=1"):
            s = self.get(row["id"])
            if _parse(s["next_run_at"]) > now:
                continue
            next_run = (now + timedelta(minutes=int(s["interval_minutes"]))).isoformat()
            if s.get("last_task_status") in ACTIVE:
                self.db.execute("UPDATE schedules SET next_run_at=? WHERE id=?", (next_run, s["id"]))
                self.audit.record(actor="scheduler", actor_type="system", action="schedule.skipped",
                                  project_id=s["project_id"],
                                  details={"schedule_id": s["id"], "reason": "previous run still active",
                                           "task_id": s["last_task_id"]})
                out.append({"schedule_id": s["id"], "skipped": "previous run still active"})
                continue
            tpl = dict(s["task_template"])
            try:
                tid = self.orch.create_task(project_id=s["project_id"], created_by=s["created_by"],
                                            title=f"{tpl.pop('title')} (scheduled)", **tpl)
            except OrchestratorError as e:
                self.db.execute("UPDATE schedules SET next_run_at=? WHERE id=?", (next_run, s["id"]))
                self.audit.record(actor="scheduler", actor_type="system", action="schedule.failed",
                                  project_id=s["project_id"], details={"schedule_id": s["id"], "error": str(e)})
                out.append({"schedule_id": s["id"], "error": str(e)})
                continue
            self.db.execute("UPDATE schedules SET next_run_at=?, last_run_at=?, last_task_id=? WHERE id=?",
                            (next_run, now.isoformat(), tid, s["id"]))
            self.audit.record(actor="scheduler", actor_type="system", action="schedule.run",
                              project_id=s["project_id"], details={"schedule_id": s["id"], "task_id": tid})
            out.append({"schedule_id": s["id"], "task_id": tid})
        return out

    def start(self, poll_seconds: float = 30.0) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()

        def loop() -> None:
            while not self._stop.is_set():
                for fn in [self.tick, *self.extra_ticks]:
                    try:
                        fn()
                    except Exception:  # keep the scheduler alive; failures are audited per schedule
                        import traceback
                        traceback.print_exc()
                self._stop.wait(poll_seconds)

        self._thread = threading.Thread(target=loop, name="scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(5)
