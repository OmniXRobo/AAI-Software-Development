"""Where a project is and what every agent does, for the Commander screen and for answers. Everything here is read from the
tasks, stages, approvals, deployments and events that the factory recorded. Nothing is estimated or made up."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ..orchestrator.live import task_view
from ..security.redaction import redact_text
from ..storage.db import loads

# The phases that a person sees -> steps of the delivery, and kinds of task outside a delivery.
PHASES: list[tuple[str, str, str, tuple[str, ...], tuple[str, ...]]] = [
    ("analysis", "Requirement Analysis", "تحليل المتطلبات", ("requirements", "user_stories"), ("requirements", "business_rules", "planning")),
    ("review", "Requirement Review", "مراجعة المتطلبات", ("approve_requirements", "approve_stories", "tfs_stories", "test_design", "approve_tests", "tfs_tests", "tfs_test_plan"), ()),
    ("architecture", "Architecture", "المعمارية", ("technology", "engineering_model"), ("architecture", "technology")),
    ("design", "UI/UX", "تصميم الواجهة", ("ui_ux", "approve_design"), ("ui_ux",)),
    ("development", "Development", "التطوير", ("development",), ("development",)),
    ("integration", "Integration", "التكامل", ("verify_app", "code_review"), ("build", "review")),
    ("testing", "Testing", "الاختبار", ("security_scan", "system_test", "performance", "manual_testing", "po_acceptance"), ("testing", "security")),
    ("fixing", "Defect Fixing", "إصلاح العيوب", (), ()),
    ("deployment", "Deployment", "النشر", ("approve_test_deploy", "deploy_test", "approve_production", "deploy_production"), ("deployment",)),
    ("documentation", "Documentation", "التوثيق", ("user_manual", "publish_manual", "support_handover"), ("documentation", "support")),
]
ACTIVE = ("running", "pause_requested", "cancel_requested")
OPEN = ("queued", "waiting_approval", "paused", *ACTIVE)
BAD = ("failed", "blocked", "rejected")
TEST_STAGES = ("testing", "security")
FIXERS = ("debugging_self_healing", "technical_recovery")
RAN = ("run_command", "security_scan", "browser_open", "browser_click", "browser_snapshot")
VERDICT = re.compile(r"\bRESULT\s*:\s*\**\s*(PASSED|FAILED)", re.I)
DEFECT = re.compile(r"^\s*[-*]?\s*DEFECT\s*:\s*(.+)$", re.I | re.M)


def verdict(db: Any, task: dict[str, Any]) -> tuple[str, str, list[str]]:
    """("passed" | "failed" | "unproven", what proves it, the defects) of a finished test task. Words alone prove nothing:
    a test counts as passed only when commands or a browser really ran in the task."""
    result = task["result"] if isinstance(task.get("result"), dict) else loads(task.get("result"), None) or {}
    text = str(result.get("summary") or "")
    checks = result.get("verification") or []
    found = [d["title"] for d in db.query("SELECT title FROM defects WHERE task_id=? AND status IN ('open','in_progress') ORDER BY id", (task["id"],))]
    found += [d for d in (x.strip()[:300] for x in DEFECT.findall(text)) if d not in found and d.casefold() not in ("none", "-", "no")]
    ran = db.one("SELECT COUNT(*) AS n FROM task_events WHERE task_id=? AND kind='action' AND (" + " OR ".join(["data LIKE ?"] * len(RAN)) + ")",
                 (task["id"], *[f'%"tool": "{x}"%' for x in RAN]))["n"]
    parts = [f"{sum(bool(c.get('ok')) for c in checks)} of {len(checks)} AAI checks passed"] if checks else []
    parts += [f"{ran} test {'action' if ran == 1 else 'actions'} by the agent"] if ran else []
    said = VERDICT.search(text)
    if found or (said and said.group(1).upper() == "FAILED") or any(not c.get("ok") for c in checks):
        return "failed", ", ".join(parts), found or [text[:300] or "The checks did not pass."]
    if (checks or ran) and (said or checks):
        return "passed", ", ".join(parts), []
    return "unproven", ", ".join(parts), []


class Status:
    def __init__(self, f: Any) -> None:
        self.f, self.db = f, f.db

    def pipeline(self, pid: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT id FROM pipelines WHERE project_id=? ORDER BY CASE WHEN status IN ('completed','cancelled') THEN 1 ELSE 0 END, id DESC LIMIT 1", (pid,))
        return self.f.pipelines.get(row["id"]) if row else None

    def name(self, agent: str) -> str:
        return str(self.f.catalog.agents.get(agent, {}).get("name") or agent.replace("_", " "))

    def phases(self, pid: int, p: dict[str, Any] | None, tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        stages = {s["key"]: s for s in (p or {}).get("stages") or []}
        for key, en, ar, keys, kinds in PHASES:
            steps = [{"kind": "stage", "key": k, "title": stages[k]["title"], "status": stages[k]["status"], "message": redact_text(str(stages[k]["message"] or ""))[:600],
                      "started_at": stages[k]["started_at"], "finished_at": stages[k]["finished_at"], "task_id": stages[k]["task_id"]} for k in keys if k in stages]
            own = [t for t in tasks if (t["agent_id"] in FIXERS or bool(t["fixes"])) == (key == "fixing") and (key == "fixing" or t["stage"] in kinds)
                   and (key == "fixing" or not any(s["task_id"] == t["id"] for s in stages.values()))]
            steps += [{"kind": "task", "key": f"task-{t['id']}", "title": t["title"], "status": t["status"], "message": redact_text(str(t["error"] or ""))[:600],
                       "started_at": t["started_at"], "finished_at": t["finished_at"], "task_id": t["id"], "agent": self.name(t["agent_id"])} for t in own]
            states = [s["status"] for s in steps]
            state = ("none" if not steps else "failed" if any(x in BAD for x in states) else "waiting" if "waiting" in states or "waiting_approval" in states
                     else "running" if any(x in ACTIVE for x in states) else "paused" if "paused" in states
                     else "done" if all(x in ("succeeded", "skipped", "cancelled") for x in states)
                     else "running" if any(x in ("succeeded", "queued") for x in states) else "pending")
            out.append({"key": key, "title": en, "title_ar": ar, "state": state, "steps": steps[-60:]})
        return out

    def agents(self, pid: int, tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """One entry for every agent that has or had work here, with its newest or running task in front."""
        now = datetime.now(timezone.utc)
        by: dict[str, list[dict[str, Any]]] = {}
        for t in tasks:
            by.setdefault(t["agent_id"], []).append(t)
        out = []
        for aid, mine in by.items():
            t = next((x for x in mine if x["status"] in ACTIVE), None) or next((x for x in mine if x["status"] in OPEN), None) or mine[-1]
            view = task_view(self.db, t, now) if t["status"] in ACTIVE else None
            last = self.db.one("SELECT ts FROM task_events WHERE task_id=? ORDER BY id DESC LIMIT 1", (t["id"],))
            full = self.f.orchestrator.task(t["id"])
            result = full.get("result") or {}
            check = verdict(self.db, full)[0] if t["status"] == "succeeded" and t["stage"] in TEST_STAGES else None
            note = self.db.one("SELECT sender, body, created_at FROM commander_agent_messages WHERE task_id=? ORDER BY id DESC LIMIT 1", (t["id"],))
            out.append({"agent": aid, "name": self.name(aid), "role": self.f.catalog.agents.get(aid, {}).get("stage", ""), "task_id": t["id"], "task": t["title"], "status": t["status"],
                        "started_at": t["started_at"], "last_activity": last["ts"] if last else t["created_at"], "attempt": t["attempts"], "model": full.get("model_used"),
                        "depends_on": full.get("depends_on") or [], "doing": {k: view[k] for k in ("doing", "tool", "phase", "target", "step", "run_seconds") if k in view} if view else None,
                        "completed": sum(x["status"] == "succeeded" for x in mine), "failed": sum(x["status"] in BAD for x in mine), "open": sum(x["status"] in OPEN for x in mine),
                        "blocker": redact_text(str(full.get("error") or ""))[:800] if t["status"] in (*BAD, "paused") else "", "check": check,
                        "summary": redact_text(str(result.get("summary") or ""))[:1200], "message": {**note, "body": note["body"][:500]} if note else None})
        rank = {s: i for i, s in enumerate((*ACTIVE, "waiting_approval", "queued", "paused", *BAD))}
        return sorted(out, key=lambda a: (rank.get(a["status"], 20), -(a["task_id"])))

    def tests(self, pid: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT id FROM tasks WHERE project_id=? AND stage IN ('testing','security') AND agent_id NOT IN ('test_case_generation','demo_data') AND status IN ('succeeded','failed')"
                          " ORDER BY finished_at DESC, id DESC LIMIT 1", (pid,))
        if not row:
            return None
        t = self.f.orchestrator.task(row["id"])
        state, proof, found = verdict(self.db, t) if t["status"] == "succeeded" else ("failed", "", [str(t["error"] or "")[:300]])
        return {"task_id": t["id"], "agent": self.name(t["agent_id"]), "title": t["title"], "state": state, "evidence": proof, "defects": [redact_text(x) for x in found], "at": t["finished_at"]}

    def build(self, pid: int) -> dict[str, Any] | None:
        for r in self.db.query("SELECT id, title, status, result, finished_at FROM tasks WHERE project_id=? AND result LIKE '%\"verification\"%' ORDER BY finished_at DESC, id DESC LIMIT 20", (pid,)):
            checks = (loads(r["result"], {}) or {}).get("verification") or []
            if checks:
                return {"task_id": r["id"], "title": r["title"], "state": "passed" if all(c.get("ok") for c in checks) else "failed", "at": r["finished_at"],
                        "commands": [{"command": redact_text(" ".join(map(str, c.get("argv") or [])))[:200], "ok": bool(c.get("ok"))} for c in checks]}
        return None

    def waiting(self, pid: int, p: dict[str, Any] | None) -> list[dict[str, Any]]:
        """What only a person can do now."""
        out = [{"kind": "approval", "id": a["id"], "title": a["title"], "stage": a["stage"], "who": self.f.approvals.approvers(a)}
               for a in self.f.approvals.list(status="pending", project_id=pid, limit=30)]
        for s in (p or {}).get("stages") or []:
            if s["status"] == "waiting" and s["type"] in ("question", "confirmation"):
                out.append({"kind": s["type"], "id": p["id"], "title": s["title"], "stage": s["key"], "who": s.get("confirm_roles") or ["administrator", "product_owner", "project_manager", "technical_lead"]})  # type: ignore[index]
        return out

    def project(self, pid: int) -> dict[str, Any]:
        """Panel D and B of the screen in one answer."""
        project = self.f.orchestrator.project(pid)
        p = self.pipeline(pid)
        tasks = self.db.query("SELECT id, project_id, title, agent_id, stage, status, error, attempts, started_at, finished_at, created_at, model_used, instructions LIKE '%FAILURES TO FIX FROM LATER STAGES%' AS fixes FROM tasks WHERE project_id=? ORDER BY id", (pid,))
        counts = {"completed": sum(t["status"] == "succeeded" for t in tasks), "pending": sum(t["status"] in OPEN for t in tasks), "failed": sum(t["status"] in ("failed", "rejected") for t in tasks),
                  "blocked": sum(t["status"] == "blocked" for t in tasks), "cancelled": sum(t["status"] == "cancelled" for t in tasks)}
        phases = self.phases(pid, p, tasks)
        now = next((x for x in phases if x["state"] in ("failed", "waiting", "running", "paused")), None) or next((x for x in phases if x["state"] == "pending"), None)
        progress = self.f.pipelines.progress(p["id"]) if p else None
        total = len([t for t in tasks if t["status"] != "cancelled"])
        team = self.f.teams.of_project(pid) if project["execution_mode"] == "team" else None
        releases = self.f.commander.releases.list(pid, 10)
        return {"project": {"id": pid, "name": project["name"], "automation_mode": project["automation_mode"]}, "autopilot": self.f.approvals.autopilot.state(pid),
                "phase": {"key": now["key"], "title": now["title"], "title_ar": now["title_ar"], "state": now["state"]} if now else None,
                # a delivery counts its weighted steps; single tasks outside one count themselves
                "percent": progress["percent"] if progress else (int(100 * counts["completed"] / total) if total else 0), "percent_of": "delivery" if progress else "tasks",
                "delivery": {"id": p["id"], "status": p["status"], "title": p["title"], "paused": (p["context"].get("paused") or None)} if p else None,
                "team": {"id": team["id"], "status": team["status"]} if team else None, "tasks": counts, "phases": phases, "agents": self.agents(pid, tasks),
                "waiting": self.waiting(pid, p), "tests": self.tests(pid), "build": self.build(pid), "deploy_hold": self.f.commander.releases.held(pid),
                "releases": [{k: r.get(k) for k in ("id", "environment", "kind", "status", "requested_by", "created_at", "finished_at")}
                             | {k: redact_text(str(r["result"].get(k) or ""))[:600] for k in ("url", "health", "why")} for r in releases]}

    def failure(self, pid: int) -> dict[str, Any] | None:
        """The newest thing that failed and is still failed."""
        p = self.pipeline(pid)
        stage = next((s for s in reversed((p or {}).get("stages") or []) if s["status"] in ("failed", "blocked")), None)
        t = self.db.one("SELECT id, title, agent_id, error, finished_at FROM tasks WHERE project_id=? AND status IN ('failed','blocked') ORDER BY CASE status WHEN 'failed' THEN 0 ELSE 1 END, finished_at DESC, id DESC LIMIT 1", (pid,))
        r = next((x for x in self.f.commander.releases.list(pid, 1) if x["status"] in ("failed", "rejected")), None)
        found = []
        if stage:
            found.append((stage["finished_at"] or "", {"kind": "stage", "pipeline_id": p["id"], "key": stage["key"], "where": stage["title"], "why": stage["message"] or "", "task_id": stage["task_id"]}))  # type: ignore[index]
        if t:
            found.append((t["finished_at"] or "", {"kind": "task", "task_id": t["id"], "where": f"#{t['id']} {t['title']} ({self.name(t['agent_id'])})", "why": t["error"] or ""}))
        if r:
            found.append((r["finished_at"] or "", {"kind": "release", "id": r["id"], "where": f"{r['kind']} {r['environment']}", "why": r["result"].get("why") or f"{r['result'].get('health')}\n{r['result'].get('output') or ''}"}))
        return max(found, key=lambda x: x[0])[1] if found else None
