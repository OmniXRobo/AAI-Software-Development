"""Bounded, read-only development progress from actual plan, checkpoint and events."""
from __future__ import annotations
import json
from pathlib import Path

PLAN_PATH = "docs/aai/dev_plan.json"
MAX_PLAN = 8 * 1024 * 1024
MAX_ITEMS = 5000  # a large project has an item for every table and every story with an open point

import re

META_ID = re.compile(r"^(?:task|item|step|stage)[-_ ]?#?\d+$", re.I)


def meta_item(item: dict) -> bool:
    """A plan entry about the task itself, not a module or screen: found on the intranet PC (#27), the model added
    'task-27 · Build the application (plan, compile, test, fix until green)' to the plan and left it in progress."""
    title = str(item.get("title") or "").strip().lower()
    return bool(META_ID.match(str(item.get("id") or "").strip())) or title.startswith("build the application")


def read_plan(workspace: Path) -> tuple[list[dict], str]:
    root = Path(workspace).resolve()
    try:
        p = (root / PLAN_PATH).resolve()
        if not p.is_relative_to(root):
            return [], "unavailable"
        with p.open("rb") as f:
            data = f.read(MAX_PLAN + 1)
        if len(data) > MAX_PLAN:
            return [], "too_large"
        items = json.loads(data)
        if not isinstance(items, list) or not items or len(items) > MAX_ITEMS:
            return [], "invalid"
        seen = set()
        result = []
        for item in items:
            if (not isinstance(item, dict) or not isinstance(item.get("id"), str)
                or not item["id"].strip() or item["id"] in seen
                or not isinstance(item.get("title"), str) or not item["title"].strip()
                or item.get("status") not in ("todo", "doing", "done", "blocked", "later")):
                return [], "invalid"
            seen.add(item["id"])
            result.append({"id": item["id"][:100], "title": item["title"][:250], "status": item["status"]})
        return result, "available"
    except FileNotFoundError:
        return [], "missing"
    except (OSError, ValueError, UnicodeError, TypeError):
        return [], "unavailable"

def _data(row):
    if not row:
        return {}
    value = row.get("data", {})
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}

def _latest(db, tid, kinds, after=0):
    placeholders = ",".join("?" for _ in kinds)
    return db.one(f"SELECT id, ts, kind, data FROM task_events WHERE task_id=? AND id>? AND kind IN ({placeholders}) ORDER BY id DESC LIMIT 1",
                  (tid, after, *kinds))

def snapshot(db, workspace: Path, task: dict) -> dict:
    tid = task["id"]
    start = _latest(db, tid, ("started", "resumed", "recovered"))
    after = start["id"] if start else 0
    phase = _latest(db, tid, ("development_phase", "action", "observation", "verification", "build_preflight",
                              "development_performance", "failed", "succeeded", "invalid_reply", "strategy_change", "llm_error"), after)
    preflight = _latest(db, tid, ("build_preflight",), after)
    perf = _latest(db, tid, ("development_performance",))
    verification = _latest(db, tid, ("verification",), after)
    action = _latest(db, tid, ("action",), after)
    written = _data(_latest(db, tid, ("development_source_write",)))
    structured = _data(_latest(db, tid, ("structured_source_progress",)))
    cp = db.one("SELECT step, updated_at FROM checkpoints WHERE task_id=?", (tid,)) or {}
    items, plan_status = read_plan(workspace)
    # An entry about the task itself is no work item: with it, a finished plan stayed at 92 % (#85, intranet PC).
    items = [i for i in items if not meta_item(i)]
    counts = {s: sum(i["status"] == s for i in items) for s in ("done", "doing", "todo", "blocked", "later")}
    phase_data, act = _data(phase), _data(action)
    actual = phase_data.get("phase") if phase and phase["kind"] == "development_phase" else phase["kind"] if phase else "waiting"
    args = act.get("args", {})
    args = args if isinstance(args, dict) else {}
    # Never return full prompts, tool arguments, source, or raw command output.
    target = str(args.get("path") or args.get("kind") or args.get("name") or "")[:180]
    metrics = _data(perf)
    tests = _data(verification).get("results", [])
    verified = bool(tests) and all(isinstance(t, dict) and t.get("ok") is True for t in tests)
    status = task["status"]
    mode = _data(preflight).get("mode")
    return {"task_id": tid, "project_id": task["project_id"], "status": status, "mode": mode,
            "plan_status": plan_status, "plan": items, "counts": counts, "total": len(items),
            "percent": round(100 * counts["done"] / len(items)) if items else None,
            "phase": actual, "action": str(act.get("tool", ""))[:60], "target": target,
            "last_event_at": phase.get("ts") if phase else None, "checkpoint": cp,
            "step": phase_data.get("step", metrics.get("step", cp.get("step", 0))) if phase else cp.get("step", 0),
            "step_limit": phase_data.get("step_limit", metrics.get("step_limit")),
            "metrics": {k: metrics.get(k) for k in ("calls", "prompt_tokens", "completion_tokens", "model_seconds", "tool_seconds")},
            "source_writes": {"count": written.get("count", 0), "last_paths": written.get("last_paths", [])},
            "structured_files": {"processed": structured.get("processed", 0), "total": structured.get("total")},
            "verification": "passed" if verified and status == "succeeded" and mode != "source-only" else
                            "unverified" if mode == "source-only" or not tests else "failed" if not verified else "pending",
            "error": str(task.get("error") or "")[:300]}

class WorkspaceFingerprint:
    """Reuse full-workspace hash only between read-only steps; invalidate on mutation."""
    def __init__(self, workspace, compute):
        self.workspace, self.compute = workspace, compute
        self.valid = False
        self.value = None

    def get(self):
        if not self.valid:
            self.value = self.compute(self.workspace)
            self.valid = True
        return self.value

    def invalidate(self):
        self.valid = False

def plan_context(workspace):
    items, status = read_plan(workspace)
    if status != "available":
        return ""
    # Compact authoritative checklist, no entire source or huge plan in repeated model requests.
    lines = [f"{i['status']} {i['id']}: {i['title']}" for i in items]
    return "\nCurrent saved project development plan (agent-reported, not build evidence):\n" + "\n".join(lines)[:2400]
