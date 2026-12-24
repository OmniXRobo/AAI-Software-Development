"""Stand-up facts: what each agent actually did, read only from the execution history in the database.

Every statement an agent makes in a stand-up is built from these facts. Nothing is generated from a prompt, so an
agent cannot claim a completed task, a passing test or a fixed issue that the records do not show. Each fact carries
the reference (task id, file path, command, TFS id, approval id) that proves it.
"""

from __future__ import annotations

from typing import Any

from ..storage.db import Database, loads

WRITE_TOOLS = {"write_file", "edit_file"}
TFS_WRITE_TOOLS = {"tfs_create_work_item", "tfs_add_comment"}
OPEN_STATUSES = ("queued", "running", "paused", "waiting_approval", "blocked")


def _between(ts: str | None, since: str | None, until: str) -> bool:
    return bool(ts) and (since is None or ts > since) and ts <= until


def _pct(values: list[float], q: float) -> float:
    v = sorted(values)
    i = (len(v) - 1) * q
    lo, hi = int(i), min(int(i) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (i - lo)


class FactCollector:
    def __init__(self, db: Database, blockers: Any | None = None) -> None:
        self.db, self.blockers = db, blockers

    def active_agents(self, project_id: int, since: str | None, until: str) -> list[str]:
        """Agents with a task that changed in the period, or that still has open work."""
        rows = self.db.query("SELECT agent_id, status, created_at, started_at, finished_at FROM tasks WHERE project_id=?",
                             (project_id,))
        out: list[str] = []
        for r in rows:
            touched = any(_between(r[k], since, until) for k in ("created_at", "started_at", "finished_at"))
            if (touched or r["status"] in OPEN_STATUSES) and r["agent_id"] not in out:
                out.append(r["agent_id"])
        return out

    def duration_estimate(self, agent_id: str) -> dict[str, Any]:
        """Historical duration range for this agent's tasks; no estimate without at least three samples."""
        from .blockers import _parse
        rows = self.db.query("SELECT started_at, finished_at FROM tasks WHERE agent_id=? AND status='succeeded'"
                             " AND started_at IS NOT NULL AND finished_at IS NOT NULL ORDER BY id DESC LIMIT 50",
                             (agent_id,))
        mins = []
        for r in rows:
            a, b = _parse(r["started_at"]), _parse(r["finished_at"])
            if a and b:
                mins.append(max(0.0, (b - a).total_seconds() / 60))
        if len(mins) < 3:
            return {"available": False, "samples": len(mins)}
        return {"available": True, "samples": len(mins), "p25_minutes": round(_pct(mins, 0.25), 1),
                "p75_minutes": round(_pct(mins, 0.75), 1)}

    def for_agent(self, project_id: int, agent_id: str, since: str | None, until: str) -> dict[str, Any]:
        tasks = self.db.query("SELECT * FROM tasks WHERE project_id=? AND agent_id=? ORDER BY priority, id",
                              (project_id, agent_id))
        completed, current, problems, fixed, nxt = [], [], [], [], []
        files: list[str] = []
        tests: list[dict[str, Any]] = []
        tfs: list[int] = []
        for t in tasks:
            events = self.db.query("SELECT id, ts, kind, data FROM task_events WHERE task_id=? ORDER BY id", (t["id"],))
            period = [e for e in events if _between(e["ts"], since, until)]
            ref = {"task_id": t["id"], "title": t["title"]}
            last_fail: dict[str, Any] | None = None
            for e in period:
                d = loads(e["data"], {})
                if e["kind"] == "action" and d.get("tool") in WRITE_TOOLS:
                    p = (d.get("args") or {}).get("path")
                    if p and p not in files:
                        files.append(str(p))
                elif e["kind"] == "observation":
                    data = d.get("data") or {}
                    if d.get("tool") in TFS_WRITE_TOOLS and d.get("ok") and data.get("work_item_id"):
                        tfs.append(int(data["work_item_id"]))
                    if data.get("blocked"):
                        problems.append({**ref, "kind": "tool_blocked", "detail": f"{d.get('tool')} was blocked by"
                                         " policy", "ts": e["ts"]})
                elif e["kind"] == "verification":
                    results = d.get("results") or []
                    for r in results:
                        tests.append({**ref, "command": " ".join(r.get("argv") or []), "ok": bool(r.get("ok")),
                                      "ts": e["ts"]})
                    failed = [r for r in results if not r.get("ok")]
                    if failed:
                        last_fail = {"ts": e["ts"], "commands": [" ".join(r.get("argv") or []) for r in failed]}
                        problems.append({**ref, "kind": "verification_failed", "detail": "; ".join(
                            last_fail["commands"]), "ts": e["ts"]})
                    elif results and last_fail:
                        fixed.append({**ref, "problem": "Verification failed: " + "; ".join(last_fail["commands"]),
                                      "failed_at": last_fail["ts"], "fixed_at": e["ts"],
                                      "evidence": "the same verification commands passed afterwards"})
                        last_fail = None
                elif e["kind"] in ("llm_error", "crash", "failed"):
                    problems.append({**ref, "kind": e["kind"], "detail": str(d.get("error", ""))[:300], "ts": e["ts"]})
            if t["status"] == "succeeded" and _between(t["finished_at"], since, until):
                res = loads(t["result"], {}) if t["result"] else {}
                completed.append({**ref, "finished_at": t["finished_at"], "verified": bool(res.get("verified")),
                                  "summary": str(res.get("summary", ""))[:400]})
            elif t["status"] in ("running", "paused", "waiting_approval"):
                last = self.db.one("SELECT ts, kind, data FROM task_events WHERE task_id=? AND kind='action'"
                                   " ORDER BY id DESC LIMIT 1", (t["id"],))
                la = loads(last["data"], {}) if last else {}
                current.append({**ref, "status": t["status"], "started_at": t["started_at"],
                                "last_action": la.get("tool"), "last_action_at": last["ts"] if last else None})
            elif t["status"] == "queued":
                nxt.append({**ref, "priority": t["priority"], "depends_on": loads(t["depends_on"], [])})
            if t["status"] in ("failed", "blocked") and (_between(t["finished_at"], since, until) or t["status"] == "blocked"):
                problems.append({**ref, "kind": "task_" + t["status"], "detail": (t["error"] or "")[:300],
                                 "ts": t["finished_at"]})
        for p in problems:
            p["state"] = self._outcome(project_id, p)
        before = [t for t in tasks if t["status"] == "succeeded" and since and t["finished_at"] and t["finished_at"] <= since]
        last = max(before, key=lambda t: t["finished_at"], default=None)
        waiting = []
        if self.blockers:
            waiting = [b for b in self.blockers.list(project_id) if b["agent_id"] == agent_id]
        return {
            "agent_id": agent_id, "period": {"since": since, "until": until},
            "last_done": {k: last[k] for k in ("title", "finished_at")} | {"task_id": last["id"]} if last else None,
            "completed": completed, "files_changed": files[:50], "tests": tests,
            "tests_passed": sum(1 for t in tests if t["ok"]), "tests_failed": sum(1 for t in tests if not t["ok"]),
            "tfs_items": sorted(set(tfs)), "current": current, "problems": problems, "fixed": fixed,
            "waiting": [{"id": b["id"], "description": b["description"], "waiting_on_type": b["waiting_on_type"],
                         "kind": b["kind"],
                         "waiting_on": b["waiting_on"], "waiting_on_name": b.get("waiting_on_name"),
                         "required_action": b["required_action"], "waiting_hours": b.get("waiting_hours"),
                         "blocking_ref": b["blocking_ref"], "task_id": b["task_id"]} for b in waiting],
            "next": nxt[:5], "estimate": self.duration_estimate(agent_id) if (current or nxt) else None,
        }

    def _outcome(self, project_id: int, problem: dict[str, Any]) -> str:
        """solved | dropped | open: what became of the work a problem belongs to (this task, or a later one for it)."""
        plain = problem["title"].replace("RECOVERY: ", "")
        rows = self.db.query("SELECT id, title, status FROM tasks WHERE project_id=? AND id>=?",
                             (project_id, problem["task_id"]))
        same = [t for t in rows if t["id"] == problem["task_id"] or t["title"].replace("RECOVERY: ", "") == plain]
        if any(t["status"] == "succeeded" for t in same):
            return "solved"
        return "dropped" if same and all(t["status"] == "cancelled" for t in same) else "open"

    def finished_between(self, project_id: int, since: str | None, until: str) -> int:
        sql, params = "SELECT COUNT(*) AS n FROM tasks WHERE project_id=? AND status='succeeded' AND finished_at<=?", [project_id, until]
        if since:
            sql += " AND finished_at>?"
            params.append(since)
        return int((self.db.one(sql, params) or {"n": 0})["n"])

    def dependency_edges(self, project_id: int) -> list[dict[str, Any]]:
        """Real waiting relations between agents in this project (from open blockers on queued tasks)."""
        out = []
        for t in self.db.query("SELECT id, agent_id, title, depends_on FROM tasks WHERE project_id=? AND status='queued'",
                               (project_id,)):
            for dep in loads(t["depends_on"], []):
                d = self.db.one("SELECT id, agent_id, title, status FROM tasks WHERE id=?", (dep,))
                if d and d["status"] != "succeeded" and d["agent_id"] != t["agent_id"]:
                    out.append({"from_agent": t["agent_id"], "to_agent": d["agent_id"], "task_id": t["id"],
                                "task_title": t["title"], "dep_id": d["id"], "dep_title": d["title"],
                                "dep_status": d["status"]})
        return out
