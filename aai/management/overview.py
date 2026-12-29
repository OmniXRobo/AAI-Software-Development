"""The command centre: what every delivery is doing, what waits for a person, quality, releases and the state of AAI.

One request gives the whole dashboard. Everything is read from records (steps, evidence, scans, defects, usage); what has
not happened yet is empty and is never estimated."""

from __future__ import annotations

import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..pipeline.delivery_report import progress
from ..storage.db import Database, loads

SHOWN = 12          # deliveries on the dashboard; the newest and the running ones first
DAYS = 14
MODEL_CHECK_SECONDS = 30


class Overview:
    def __init__(self, db: Database, *, gateway: Any, orchestrator: Any, pipelines: Any, home: Path) -> None:
        self.db, self.gateway, self.orch, self.pipelines, self.home = db, gateway, orchestrator, pipelines, home
        self._models: list[dict[str, Any]] | None = None
        self._checked = 0.0
        self._checking = threading.Lock()

    # ------------------------------------------------------------------ deliveries
    def deliveries(self, projects: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Every project with its delivery: the open one, or else the latest that was finished. Open deliveries come first."""
        teams = [self._team(p) for p in projects if p.get("execution_mode") == "team"][:SHOWN]
        projects = [p for p in projects if p.get("execution_mode") != "team"]
        known = {p["id"]: p for p in projects}
        latest: dict[int, dict[str, Any]] = {}
        for r in self.db.query("SELECT id, project_id, status FROM pipelines WHERE status<>'cancelled' ORDER BY"
                               " CASE WHEN status='completed' THEN 1 ELSE 0 END, id DESC"):
            if r["project_id"] in known:
                latest.setdefault(r["project_id"], r)
        rows = [self._delivery(known[r["project_id"]], self.pipelines.get(r["id"])) for r in list(latest.values())[:SHOWN]]
        rows = teams + rows
        return rows + [{"project_id": p["id"], "project": p["name"], "id": None} for p in projects if p["id"] not in latest][:max(0, SHOWN - len(rows))]

    def _team(self, project: dict[str, Any]) -> dict[str, Any]:
        """A project of an AI team: how much of its planned work is finished, from its own tasks."""
        team = self.db.one("SELECT id, status FROM teams WHERE project_id=?", (project["id"],)) or {"id": 0, "status": "setup"}
        n = self.db.one("SELECT COALESCE(SUM(weight),0) AS planned, COALESCE(SUM(CASE WHEN status='completed' THEN weight ELSE 0 END),0) AS done, COUNT(*) AS tasks,"
                        " COALESCE(SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END),0) AS finished,"
                        " COALESCE(SUM(CASE WHEN status IN ('blocked','failed') THEN 1 ELSE 0 END),0) AS stuck FROM team_tasks WHERE team_id=? AND status<>'cancelled'", (team["id"],))
        return {"project_id": project["id"], "project": project["name"], "id": None, "team": True, "status": team["status"],
                "percent": int(100 * n["done"] / n["planned"]) if n["planned"] else 0, "tasks": n["tasks"], "finished": n["finished"], "stuck": n["stuck"]}

    def _delivery(self, project: dict[str, Any], p: dict[str, Any]) -> dict[str, Any]:
        pr = progress(self.db, p, self.orch.workspace(project["id"]))
        st = {s["key"]: s for s in p["stages"]}
        ev = {k: (s["evidence"] or {}) for k, s in st.items() if s["status"] == "succeeded"}
        verdict = "passed" if "system_test" in ev else "failed" if st.get("system_test", {}).get("status") == "failed" else None
        at = next((s for s in p["stages"] if s["status"] in ("running", "waiting", "failed", "blocked")),
                  next((s for s in p["stages"] if s["status"] == "pending"), None))
        return {"project_id": project["id"], "project": project["name"], "id": p["id"], "status": p["status"],
                "automatic": project.get("automation_mode") == "autopilot", "percent": pr["percent"], "estimate": pr["estimate"],
                "steps": [{"title": s["title"], "state": pr["states"][s["key"]]} for s in p["stages"]],
                "at": {"title": at["title"], "state": pr["states"][at["key"]], "since": at["started_at"]} if at else None,
                "set_aside": len(pr["set_aside"]), "retries": pr["retries"], "parts": pr["parts"],
                "coverage": ev.get("verify_app", {}).get("coverage"), "tests": verdict,
                "p95_ms": ev.get("performance", {}).get("p95_ms"), "deployed": p["context"].get("deployments") or {},
                "updated_at": p["updated_at"]}

    # ------------------------------------------------------------------ quality
    def quality(self, ids: list[int]) -> dict[str, Any]:
        if not ids:
            return {"defects": {}, "security": {}, "scanned": 0}
        marks = ",".join("?" * len(ids))
        defects = {r["severity"]: r["n"] for r in self.db.query(
            f"SELECT severity, COUNT(*) AS n FROM defects WHERE project_id IN ({marks}) AND status NOT IN"  # nosec B608
            " ('closed','rejected','verified') GROUP BY severity", ids)}
        scans = self.db.query(f"SELECT summary FROM security_scans WHERE id IN (SELECT MAX(id) FROM security_scans WHERE"  # nosec B608
                              f" project_id IN ({marks}) AND status='completed' GROUP BY project_id)", ids)
        found: dict[str, int] = {}
        for s in scans:
            for severity, n in ((loads(s["summary"], {}) or {}).get("open") or {}).items():
                found[severity] = found.get(severity, 0) + int(n)
        return {"defects": defects, "security": found, "scanned": len(scans)}

    # ------------------------------------------------------------------ trends
    def trend(self, ids: list[int]) -> list[dict[str, Any]]:
        """Finished and failed tasks for each of the last fourteen days (UTC)."""
        today = datetime.now(timezone.utc).date()
        days = [(today - timedelta(days=n)).isoformat() for n in range(DAYS - 1, -1, -1)]
        got = {d: {"day": d, "succeeded": 0, "failed": 0} for d in days}
        if ids:
            for r in self.db.query("SELECT SUBSTR(finished_at, 1, 10) AS day, status, COUNT(*) AS n FROM tasks WHERE project_id IN"  # nosec B608
                                   f" ({','.join('?' * len(ids))}) AND finished_at>=? AND status IN ('succeeded','failed')"
                                   " GROUP BY SUBSTR(finished_at, 1, 10), status", (*ids, days[0])):
                if r["day"] in got:
                    got[r["day"]][r["status"]] = r["n"]
        return list(got.values())

    # ------------------------------------------------------------------ AAI itself
    def _refresh(self) -> None:
        try:
            self._models = [{"name": e["endpoint"], "ok": bool(e.get("ok")) and not e.get("missing_models"),
                             "note": str(e.get("error") or ", ".join(e.get("missing_models") or []) or ", ".join(e["registered_models"]))[:200]}
                            for e in self.gateway.health()]
            self._checked = time.monotonic()
        finally:
            self._checking.release()

    def models(self) -> list[dict[str, Any]] | None:
        """The model servers, checked in the background so that a server that is off does not hold up the screen."""
        if (self._models is None or time.monotonic() - self._checked > MODEL_CHECK_SECONDS) and self._checking.acquire(blocking=False):
            threading.Thread(target=self._refresh, name="aai-model-check", daemon=True).start()
        return self._models

    def system(self) -> dict[str, Any]:
        disk = shutil.disk_usage(self.home)
        since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        use = self.db.one("SELECT COUNT(*) AS calls, COALESCE(SUM(CASE WHEN ok=1 THEN 0 ELSE 1 END),0) AS failed,"
                          " AVG(CASE WHEN ok=1 THEN latency_ms END) AS ms, COALESCE(SUM(completion_tokens),0) AS tokens,"
                          " COALESCE(SUM(CASE WHEN ok=1 THEN latency_ms ELSE 0 END),0) AS total_ms FROM llm_usage WHERE ts>=?", (since,))
        return {"models": self.models(), "paused": self.orch.kill_switch(), "workers": len(self.orch._threads),
                "disk_free_percent": round(100 * disk.free / disk.total), "disk_free_gb": round(disk.free / 1e9, 1),
                "model_day": {"calls": use["calls"], "failed": int(use["failed"]), "tokens": int(use["tokens"]),
                              "seconds": round(float(use["ms"]) / 1000, 1) if use["ms"] else None,
                              "tokens_per_second": round(1000 * int(use["tokens"]) / int(use["total_ms"]), 1) if use["total_ms"] else None}}

    def view(self, projects: list[dict[str, Any]]) -> dict[str, Any]:
        ids = [p["id"] for p in projects]
        return {"projects": len(projects), "deliveries": self.deliveries(projects), "quality": self.quality(ids),
                "trend": self.trend(ids), "system": self.system()}
