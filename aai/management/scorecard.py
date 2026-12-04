"""Agent Performance Scorecard: measured from task records, task events and model usage.

Nothing here counts lines of code. Quality is judged by verified outcomes (verification commands that really ran
and passed), weighted by task complexity, and every measure says when it could not be measured.

Complexity of a task (1 to 5) comes from what the task really required: number of agent steps, number of
verification commands, and whether files were changed and verified.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime
from typing import Any

from ..storage.db import Database

TEST_RX = re.compile(r"(pytest|unittest|\btests?\b|\btests?[_/\\.]|_tests?\b|phpunit|junit|surefire|vstest|jest|mocha|playwright)", re.I)
BUILD_RX = re.compile(r"(javac|\bmvn\b|maven|gradle|msbuild|dotnet|\bbuild\b|compile|tsc|php -l|py_compile)", re.I)


def _dt(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


def _secs(a: str | None, b: str | None) -> float | None:
    x, y = _dt(a), _dt(b)
    return (y - x).total_seconds() if x and y else None


def _avg(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 1) if xs else None


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 3) if d else None


class Scorecard:
    def __init__(self, db: Database, catalog: Any) -> None:
        self.db, self.catalog = db, catalog

    def _task_rows(self, project_ids: list[int] | None, since: str | None) -> list[dict[str, Any]]:
        sql, params = "SELECT * FROM tasks WHERE 1=1", []
        if project_ids is not None:
            if not project_ids:
                return []
            sql += f" AND project_id IN ({','.join('?' * len(project_ids))})"
            params += project_ids
        if since:
            sql += " AND created_at >= ?"
            params.append(since)
        return self.db.query(sql, params)

    def _events(self, task_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
        out: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for i in range(0, len(task_ids), 500):
            chunk = task_ids[i:i + 500]
            for e in self.db.query(f"SELECT task_id, kind, data FROM task_events WHERE task_id IN ({','.join('?' * len(chunk))})"  # nosec B608
                                   " ORDER BY id", chunk):
                out[e["task_id"]].append({"kind": e["kind"], "data": json.loads(e["data"] or "{}")})
        return out

    @staticmethod
    def task_measures(task: dict[str, Any], events: list[dict[str, Any]]) -> dict[str, Any]:
        steps = sum(1 for e in events if e["kind"] == "action")
        verifs = [e["data"].get("results", []) for e in events if e["kind"] == "verification"]
        cmds = [r for v in verifs for r in v]
        tests = [r for r in cmds if TEST_RX.search(" ".join(r.get("argv", [])))]
        builds = [r for r in cmds if BUILD_RX.search(" ".join(r.get("argv", []))) and r not in tests]
        obs = [e["data"] for e in events if e["kind"] == "observation"]
        changed = any(o.get("tool") in ("write_file", "edit_file") and o.get("ok") for o in obs)
        verified = task["status"] == "succeeded" and bool(verifs) and all(r.get("ok") for r in verifs[-1]) \
            and bool(verifs[-1])
        complexity = 1 + min(2, steps // 10) + (1 if len(verifs[-1] if verifs else []) >= 2 else 0) + \
            (1 if changed and verified else 0)
        return {
            "steps": steps, "complexity": min(5, complexity), "verified": verified,
            "verification_runs": len(verifs), "first_verification_ok": bool(verifs) and all(r.get("ok") for r in verifs[0]),
            "fixed_after_failed_verification": len(verifs) > 1 and verified,
            "tests_run": len(tests), "tests_ok": sum(1 for r in tests if r.get("ok")),
            "builds_run": len(builds), "builds_ok": sum(1 for r in builds if r.get("ok")),
            "tool_errors": sum(1 for o in obs if not o.get("ok")),
            "blocked_calls": sum(1 for o in obs if (o.get("data") or {}).get("blocked")),
            "invalid_replies": sum(1 for e in events if e["kind"] == "invalid_reply"),
            "llm_errors": sum(1 for e in events if e["kind"] == "llm_error"),
            "strategy_changes": sum(1 for e in events if e["kind"] == "strategy_change"),
            "retries": sum(1 for e in events if e["kind"] == "retry_scheduled"),
            "changed_files": changed,
            "run_seconds": _secs(task["started_at"], task["finished_at"]),
            "wait_seconds": _secs(task["created_at"], task["started_at"]),
        }

    def compute(self, *, project_ids: list[int] | None = None, since: str | None = None,
                group: str = "agent") -> list[dict[str, Any]]:
        tasks = self._task_rows(project_ids, since)
        events = self._events([t["id"] for t in tasks])
        names = {a["id"]: a["name"] for a in self.catalog.list()}
        buckets: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = defaultdict(list)
        for t in tasks:
            key = t["agent_id"] if group == "agent" else (t["model_used"] or "(no model call)")
            buckets[key].append((t, self.task_measures(t, events.get(t["id"], []))))
        tokens = self._tokens(since) if group == "agent" else self._tokens_by_model(since)
        out = []
        for key, items in buckets.items():
            done = [(t, m) for t, m in items if t["status"] in ("succeeded", "failed", "cancelled")]
            ok = [(t, m) for t, m in items if t["status"] == "succeeded"]
            ver = [(t, m) for t, m in items if m["verified"]]
            failed = [(t, m) for t, m in items if t["status"] == "failed"]
            reopened = [(t, m) for t, m in items if t["attempts"] > 1 or m["retries"]]
            tests_run = sum(m["tests_run"] for _, m in items)
            builds_run = sum(m["builds_run"] for _, m in items)
            weight_done = sum(m["complexity"] for _, m in done)
            weight_ver = sum(m["complexity"] for _, m in ver)
            row = {
                "key": key, "name": names.get(key, key), "assigned": len(items), "completed": len(ok),
                "verified_successful": len(ver), "failed": len(failed), "reopened": len(reopened),
                "open": len(items) - len(done),
                "build_success": _rate(sum(m["builds_ok"] for _, m in items), builds_run),
                "builds_run": builds_run,
                "test_success": _rate(sum(m["tests_ok"] for _, m in items), tests_run), "tests_run": tests_run,
                "first_time_right": _rate(sum(1 for _, m in done if m["first_verification_ok"]),
                                          sum(1 for _, m in done if m["verification_runs"])),
                "defects_corrected": sum(1 for _, m in items if m["fixed_after_failed_verification"]),
                "avg_run_seconds": _avg([m["run_seconds"] for _, m in done if m["run_seconds"] is not None]),
                "avg_wait_seconds": _avg([m["wait_seconds"] for _, m in items if m["wait_seconds"] is not None]),
                "retry_frequency": _rate(sum(m["retries"] + m["strategy_changes"] for _, m in items), len(items)),
                "tool_error_rate": _rate(sum(m["tool_errors"] for _, m in items), sum(m["steps"] for _, m in items)),
                "invalid_replies": sum(m["invalid_replies"] for _, m in items),
                "blocked_calls": sum(m["blocked_calls"] for _, m in items),
                "llm_errors": sum(m["llm_errors"] for _, m in items),
                "avg_complexity": _avg([m["complexity"] for _, m in items]),
                "tokens": tokens.get(key),
                # quality-weighted: share of finished work (by complexity) that was verified
                "quality_score": _rate(weight_ver, weight_done),
                "not_measured": ["defects introduced (needs defect records linked to tasks)",
                                 "review findings and maintainability per agent (from code review reports)",
                                 "requirement coverage (see the traceability matrix)",
                                 "GPU per task (the GPU is shared; only totals are monitored)"],
            }
            if group == "agent":
                row["recommendations"] = self.recommend(row)
            out.append(row)
        out.sort(key=lambda r: (-(r["quality_score"] or 0), -r["assigned"]))
        return out

    def _tokens(self, since: str | None) -> dict[str, int]:
        rows = self.db.query("SELECT purpose, SUM(prompt_tokens + completion_tokens) AS n FROM llm_usage"
                             + (" WHERE ts >= ?" if since else "") + " GROUP BY purpose", (since,) if since else ())
        return {r["purpose"]: int(r["n"] or 0) for r in rows}

    def _tokens_by_model(self, since: str | None) -> dict[str, int]:
        rows = self.db.query("SELECT model_id, SUM(prompt_tokens + completion_tokens) AS n FROM llm_usage"
                             + (" WHERE ts >= ?" if since else "") + " GROUP BY model_id", (since,) if since else ())
        return {r["model_id"]: int(r["n"] or 0) for r in rows}

    @staticmethod
    def recommend(r: dict[str, Any]) -> list[dict[str, str]]:
        out = []
        n = r["assigned"]
        if n < 3:
            return [{"area": "data", "text": "Fewer than 3 tasks: not enough evidence for recommendations yet."}]
        if r["invalid_replies"] >= max(3, n):
            out.append({"area": "model selection", "text": f"{r['invalid_replies']} replies were not valid actions."
                        " Choose a model with better tool-call reliability (Local LLM Manager → Benchmarks)."})
        if r["llm_errors"]:
            out.append({"area": "model selection", "text": f"{r['llm_errors']} model call errors. Check the endpoint"
                        " health and add a fallback model for this agent."})
        if r["first_time_right"] is not None and r["first_time_right"] < 0.5:
            out.append({"area": "testing strategy", "text": "Less than half of the finished tasks passed"
                        " verification the first time. Ask the agent to run the tests itself before finish, and"
                        " give precise verification commands."})
        if r["test_success"] is None and r["completed"]:
            out.append({"area": "testing strategy", "text": "No test commands were run for this agent's tasks."
                        " Add test commands to its tasks so success is verified."})
        if r["retry_frequency"] and r["retry_frequency"] > 0.5:
            out.append({"area": "execution strategy", "text": "Frequent retries or repeated actions. Split tasks"
                        " into smaller steps or raise the step budget only after checking the logs."})
        if r["blocked_calls"]:
            out.append({"area": "tool configuration", "text": f"{r['blocked_calls']} tool calls were blocked by"
                        " policy. Check whether the agent's instructions ask for tools it does not have; the"
                        " policy itself is changed only by an administrator."})
        if r["tool_error_rate"] and r["tool_error_rate"] > 0.3:
            out.append({"area": "context retrieval", "text": "Many tool errors (wrong paths or arguments). Index"
                        " the project and include the relevant files in the task instructions."})
        if r["avg_wait_seconds"] and r["avg_wait_seconds"] > 1800:
            out.append({"area": "execution strategy", "text": "Tasks wait more than 30 minutes before starting."
                        " Add workers or another model endpoint, or lower other tasks' priority."})
        if r["failed"] > r["completed"]:
            out.append({"area": "agent instructions", "text": "More failures than successes. Review the failed"
                        " tasks' logs and make the agent's instructions more specific for this kind of work."})
        return out or [{"area": "none", "text": "No problems detected in the recorded tasks."}]
