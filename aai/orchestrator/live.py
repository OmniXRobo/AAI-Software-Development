"""What the agents are doing right now, for the screens: every active task with its run time, its current activity and
its last actions, and how far each project is. Read from the task events; nothing is estimated."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..storage.db import loads

ACTIVE = ("running", "pause_requested", "cancel_requested")
TARGETS = ("path", "kind", "name", "query", "pattern", "title", "url")
# Phases an agent reports by itself. Anything after them, until the next event, is that phase.
PHASES = {"system_test": "testing", "build_preflight": "preparing", "criteria_batch": "criteria", "requirements_batch": "requirements",
          "qa_batch": "test_cases",
          "design_screen_started": "designing", "review_file": "reviewing", "demo_data": "demo_data"}


def _seconds(since: str | None, now: datetime) -> int:
    if not since:
        return 0
    try:
        return max(0, int((now - datetime.fromisoformat(since)).total_seconds()))
    except ValueError:
        return 0


def _target(args: Any) -> str:
    """The file, command or search of an action, shortened. Never file contents or other arguments."""
    if not isinstance(args, dict):
        return ""
    argv = args.get("argv")
    if argv:
        return (" ".join(map(str, argv)) if isinstance(argv, list) else str(argv))[:160]
    return next((str(args[k])[:160] for k in TARGETS if args.get(k)), "")


def _activity(event: dict[str, Any] | None) -> dict[str, Any]:
    if event is None:
        return {"doing": "starting", "target": ""}
    kind, data = event["kind"], loads(event["data"], {}) or {}
    if kind == "action":
        return {"doing": "tool", "tool": str(data.get("tool") or "")[:60], "target": _target(data.get("args"))}
    if kind in PHASES:
        where = data.get("story") or data.get("url") or data.get("file") or data.get("path") or data.get("screen") or data.get("table") or ""
        of = f"{data['batch']}/{data['total']}" if data.get("batch") and data.get("total") else ""
        return {"doing": PHASES[kind], "target": " ".join(x for x in (str(where)[:160], of) if x)}
    if kind == "development_phase" and data.get("phase") not in (None, "model_wait"):
        return {"doing": "phase", "phase": str(data["phase"])[:40], "target": str(data.get("path") or "")[:160]}
    if kind in ("started", "resumed"):
        return {"doing": "starting", "target": ""}
    return {"doing": "thinking", "target": ""}  # the local model is writing the next step


def task_view(db: Any, task: dict[str, Any], now: datetime) -> dict[str, Any]:
    tid = task["id"]
    started = db.one("SELECT id, ts FROM task_events WHERE task_id=? AND kind='started' ORDER BY id DESC LIMIT 1", (tid,))
    after = started["id"] if started else 0
    last = db.one("SELECT ts, kind, data FROM task_events WHERE task_id=? AND id>=? ORDER BY id DESC LIMIT 1", (tid, after))
    recent = db.query("SELECT ts, kind, data FROM task_events WHERE task_id=? AND id>? AND kind='action'"
                      " ORDER BY id DESC LIMIT 5", (tid, after))
    cp = db.one("SELECT step FROM checkpoints WHERE task_id=?", (tid,))
    runs_since = started["ts"] if started else task["started_at"]
    return {"id": tid, "project_id": task["project_id"], "title": task["title"], "agent_id": task["agent_id"],
            "stage": task["stage"], "status": task["status"], "model": task.get("model_used"),
            "attempt": task["attempts"], "run_seconds": _seconds(runs_since, now), **_activity(last),
            "activity_seconds": _seconds(last["ts"] if last else runs_since, now), "step": (cp or {}).get("step") or 0,
            "recent": [{"at": r["ts"], "tool": (d := loads(r["data"], {}) or {}).get("tool"), "target": _target(d.get("args"))}
                       for r in recent]}


def snapshot(db: Any, projects: list[dict[str, Any]], holds: dict[int, dict[str, Any]] | None = None) -> dict[str, Any]:
    """``projects``: the ones this person may see (id, name)."""
    now = datetime.now(timezone.utc)
    ids = [p["id"] for p in projects]
    if not ids:
        return {"tasks": [], "projects": []}
    marks = ",".join("?" * len(ids))
    active = db.query(f"SELECT id, project_id, title, agent_id, stage, status, attempts, started_at, model_used FROM tasks"
                      f" WHERE status IN ({','.join('?' * len(ACTIVE))}) AND project_id IN ({marks}) ORDER BY id",
                      (*ACTIVE, *ids))
    tasks = [task_view(db, t, now) for t in active]
    counts: dict[int, dict[str, int]] = {}
    for r in db.query(f"SELECT project_id, status, COUNT(*) AS n FROM tasks WHERE project_id IN ({marks})"
                      " GROUP BY project_id, status", ids):
        counts.setdefault(r["project_id"], {})[r["status"]] = r["n"]
    newest: dict[int, dict[str, Any]] = {}
    for r in db.query(f"SELECT id, project_id, title, status FROM pipelines WHERE project_id IN ({marks}) ORDER BY id", ids):
        if newest.get(r["project_id"], {}).get("status") in (None, "completed", "cancelled") \
                or r["status"] not in ("completed", "cancelled"):
            newest[r["project_id"]] = r
    rows = []
    for p in projects:
        pipe = newest.get(p["id"])
        if pipe:
            stages = db.query("SELECT seq, title, status FROM pipeline_stages WHERE pipeline_id=? ORDER BY seq", (pipe["id"],))
            now_at = next((s for s in stages if s["status"] not in ("succeeded", "skipped")), None)
            pipe = {**pipe, "done": sum(s["status"] in ("succeeded", "skipped") for s in stages), "total": len(stages),
                    "current": now_at}
        rows.append({"id": p["id"], "name": p["name"], "automation_mode": p.get("automation_mode"), "pipeline": pipe,
                     "tasks": counts.get(p["id"], {}), "hold": (holds or {}).get(p["id"])})
    return {"tasks": tasks, "projects": rows}
