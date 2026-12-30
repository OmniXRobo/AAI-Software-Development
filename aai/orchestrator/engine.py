"""Master Orchestrator and workflow engine (spec sections 18, 20, 89, 91).

* Persistent task queue with priorities and dependencies (DAG) in the database.
* Worker threads run tasks in the server process, so work continues when browsers close.
* Approval-gated stages wait in ``waiting_approval``; the worker is released and takes other
  tasks; the task is re-queued automatically once the approval is granted.
* Write-capable tasks of the same project are serialised (one writer per workspace) so
  concurrent agents cannot corrupt the same files; read-only tasks run in parallel.
* Heartbeats, per-step checkpoints, bounded retries; on restart, tasks that were running are
  re-queued and resume from their checkpoint.
* Global kill switch pauses all agents immediately.
* Several AAI servers can share one database: a task is started in one transaction by one of them, and a server takes over
  another server's task only when its heartbeat has stopped.
* The contract of the agent decides what a successful task needs (``agents.contracts``).
"""

from __future__ import annotations

import re
import shutil
import socket
import threading
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from ..agents.catalog import AgentCatalog
from ..agents.contracts import DELIVERY, gave_up, missing_deliverable
from ..approvals.engine import ApprovalEngine, artifact_hash
from ..harness import design_master
from ..harness.action_log import ActionLog
from ..harness.loop import AgentRunner
from ..harness.build_recovery import reset_for_retry
from ..harness.policy import Policy
from ..harness.result_cache import ResultCache
from ..harness.solution_memory import SolutionMemory
from ..harness.tools import ToolContext, ToolRegistry
from ..knowledge.engine import KnowledgeEngine
from ..limits import Limits
from ..llm.gateway import preferring
from ..llm.stop import Stopped, stopping
from ..pipeline.artifacts import approved_documents
from ..security.audit import AuditLog
from ..storage.db import Database, dumps, loads, now_iso

STATUSES = ("queued", "waiting_approval", "running", "paused", "succeeded", "failed", "cancelled", "blocked",
            "rejected")
FINAL = {"succeeded", "failed", "cancelled", "rejected", "blocked"}


# The facts of a project from the wizard, with the names the agents read.
PROFILE = {"type": "Type of application", "domain": "Business domain", "stack": "Technology stack", "database": "Database",
           "complexity": "Expected complexity", "priority": "Priority"}


class OrchestratorError(Exception):
    pass


# Failures of work done in saved batches: another attempt would start over, so a person's Retry continues instead.
RESUMABLE = ("Model unavailable", "QA design incomplete", "Acceptance criteria incomplete", "Requirements incomplete")


HEARTBEAT_SECONDS = 30  # how often a running task says that it is alive
STALE_MINUTES = 15      # another server's task without a heartbeat for this long is taken over
WORKER_NAME = re.compile(r"^(?P<host>.+)-w\d+$")


class _TaskHooks:
    def __init__(self, orch: "Orchestrator", task_id: int, worker: str | None = None) -> None:
        self.orch, self.task_id, self.worker = orch, task_id, worker
        self._beat = 0.0

    def emit(self, kind: str, data: dict[str, Any]) -> None:
        self.orch.add_event(self.task_id, kind, data)

    def checkpoint(self, step: int, state: dict[str, Any]) -> None:
        self.orch.db.execute("INSERT INTO checkpoints (task_id, step, state, updated_at) VALUES (?,?,?,?) ON CONFLICT"
                             "(task_id) DO UPDATE SET step=excluded.step, state=excluded.state, updated_at="
                             "excluded.updated_at", (self.task_id, step, dumps(state), now_iso()))
        self.orch.db.execute("UPDATE tasks SET heartbeat_at=? WHERE id=?", (now_iso(), self.task_id))

    def finish_check(self) -> str | None:
        for check in self.orch.finish_checks:
            reason = check(self.task_id)
            if reason:
                return reason
        return None

    def control(self) -> str | None:
        if self.orch.kill_switch():
            return "pause"
        row = self.orch.db.one("SELECT status, worker FROM tasks WHERE id=?", (self.task_id,))
        if row and self.worker and row["worker"] != self.worker:
            return "cancel"  # another server took the task over: this one must not go on writing
        if row and time.monotonic() - self._beat > HEARTBEAT_SECONDS:
            # Asked about once a second, also during a long model call or build.
            self._beat = time.monotonic()
            self.orch.db.execute("UPDATE tasks SET heartbeat_at=? WHERE id=?", (now_iso(), self.task_id))
        return {"cancel_requested": "cancel", "pause_requested": "pause"}.get(row["status"]) if row else "cancel"


class Orchestrator:
    def __init__(self, db: Database, *, gateway: Any, registry: ToolRegistry, catalog: AgentCatalog,
                 knowledge: KnowledgeEngine, approvals: ApprovalEngine, audit: AuditLog, workspaces: Path,
                 harness_cfg: dict[str, Any], approvals_cfg: dict[str, Any]) -> None:
        self.db = db
        self.gateway = gateway
        # Callables (task_id) -> reason or None, asked when an agent calls finish (the pipeline registers one).
        self.finish_checks: list[Any] = [self._deliverable_check]
        approvals.involved.append(self.involved)
        # Callables (task, actor) -> new status or None, asked before a task is retried (the pipeline registers one:
        # fix v24, a whole-app development task starts afresh instead of resuming old instructions).
        self.retry_handlers: list[Any] = []
        self.registry = registry
        self.catalog = catalog
        self.knowledge = knowledge
        self.approvals = approvals
        self.audit = audit
        self.workspaces = Path(workspaces)
        self.harness_cfg = harness_cfg
        self.approvals_cfg = approvals_cfg
        self.runner = AgentRunner(gateway, registry)
        self.services: dict[str, Any] = {}  # extra services for tools (connections, audit, ...)
        self._claim_lock = threading.Lock()
        self._stop = threading.Event()
        self._work_ready = threading.Event()
        self.lifecycle_listeners: list[Any] = []
        # Callable (task) -> {"workspace", "tools", "services", "guard", "context"} for a task with its own folder of the
        # project (a member of an AI team works on its own branch); set by aai.team.
        self.worktree_profile: Any = None
        self._threads: list[threading.Thread] = []
        self.worker_prefix = socket.gethostname()

    # --- projects ---------------------------------------------------------------
    def create_project(self, *, name: str, description: str = "", scenario: str = "new_application",
                       technology: dict[str, Any] | None = None, automation_mode: str | None = None,
                       source_path: str | None = None, created_by: str, department: str | None = None) -> int:
        if scenario not in ("maintenance", "integration", "modernization", "new_application"):
            raise OrchestratorError("Unknown scenario")
        mode = automation_mode or self.approvals_cfg.get("mode", "semi_automatic")
        if mode not in ("fully_automatic", "semi_automatic"):
            raise OrchestratorError("Unknown automation mode")
        if self.db.one("SELECT id FROM projects WHERE name=?", (name,)):
            raise OrchestratorError("A project with this name already exists.")
        cur = self.db.execute("INSERT INTO projects (name, description, scenario, technology, automation_mode,"
                              " source_path, created_by, created_at, department) VALUES (?,?,?,?,?,?,?,?,?)",
                              (name, description, scenario, dumps(technology or {}), mode, source_path, created_by,
                               now_iso(), (department or "").strip()[:120] or None))
        pid = int(cur.lastrowid)
        ws = self.workspace(pid)
        if source_path:
            src = Path(source_path).expanduser().resolve()
            if not src.is_dir():
                raise OrchestratorError(f"Source folder not found: {source_path}")
            # Agents work on an isolated copy; the original source is never modified.
            shutil.copytree(src, ws, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".venv", "node_modules"))
        ws.mkdir(parents=True, exist_ok=True)
        self.audit.record(actor=created_by, action="project.create", project_id=pid, target=name,
                          details={"scenario": scenario, "mode": mode})
        return pid

    def workspace(self, project_id: int) -> Path:
        return self.workspaces / f"project-{project_id}"

    def project(self, project_id: int) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM projects WHERE id=?", (project_id,))
        if not row:
            raise OrchestratorError("Project not found")
        row["technology"], row["profile"] = loads(row["technology"], {}), loads(row["profile"], {})
        return row

    def facts(self, project_id: int) -> str:
        """What the person chose for the project in the wizard, as text for the agents. Empty for a project without it."""
        chosen = self.project(project_id)["profile"]
        lines = [f"- {name}: {chosen[key]}" for key, name in PROFILE.items() if chosen.get(key)]
        return "\n\nPROJECT FACTS:\n" + "\n".join(lines) if lines else ""

    def projects(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT p.*, (SELECT COUNT(*) FROM tasks t WHERE t.project_id=p.id) AS tasks,"
                             " (SELECT COUNT(*) FROM tasks t WHERE t.project_id=p.id AND t.status IN"
                             " ('queued','running','waiting_approval','paused')) AS open_tasks FROM projects p"
                             " ORDER BY p.id DESC")
        for r in rows:
            r["technology"], r["profile"] = loads(r["technology"], {}), loads(r["profile"], {})
        return rows

    # --- tasks ------------------------------------------------------------------
    def create_task(self, *, project_id: int, title: str, agent_id: str, instructions: str = "",
                    stage: str | None = None, priority: int = 5, depends_on: list[int] | None = None,
                    verify_commands: list[list[str]] | None = None, created_by: str, parent_id: int | None = None,
                    max_attempts: int = 2, requires_approval: bool | None = None, prefer_model: str | None = None,
                    worktree: str | None = None) -> int:
        project = self.project(project_id)
        if agent_id not in self.catalog.agents:
            raise OrchestratorError(f"Unknown agent '{agent_id}'")
        stage = stage or self.catalog.agents[agent_id]["stage"]
        for dep in depends_on or []:
            if not self.db.one("SELECT id FROM tasks WHERE id=? AND project_id=?", (dep, project_id)):
                raise OrchestratorError(f"Dependency #{dep} not found in this project")
        for cmd in verify_commands or []:
            if not isinstance(cmd, list) or not all(isinstance(c, str) for c in cmd):
                raise OrchestratorError("verify_commands must be a list of argv lists")
        if requires_approval is None:
            gated = set(self.approvals_cfg.get("gated_stages", []))
            requires_approval = stage == "production_release" or (
                project["automation_mode"] == "semi_automatic" and stage in gated)
        status = "waiting_approval" if requires_approval else "queued"
        cur = self.db.execute("INSERT INTO tasks (project_id, parent_id, title, instructions, agent_id, stage, status,"
                              " priority, depends_on, verify_commands, requires_approval, max_attempts, created_by,"
                              " created_at, prefer_model, worktree) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              (project_id, parent_id, title, instructions, agent_id, stage, status, priority,
                               dumps(depends_on or []), dumps(verify_commands or []), int(requires_approval),
                               max_attempts, created_by, now_iso(), prefer_model, worktree))
        tid = int(cur.lastrowid)
        if requires_approval:
            aid = self.approvals.request(project_id=project_id, stage=stage, title=f"Task #{tid}: {title}",
                                         artifact_ref=f"task:{tid}", artifact_sha=self.task_hash(tid),
                                         requested_by=created_by, task_id=tid)
            self.db.execute("UPDATE tasks SET approval_id=? WHERE id=?", (aid, tid))
        self.add_event(tid, "created", {"by": created_by, "status": status, "agent": agent_id})
        if requires_approval and self.approvals.get(aid)["status"] == "approved":
            self.sync_approvals()  # approved by the project's automated mode
        self.audit.record(actor=created_by, actor_type="agent" if created_by == "agent" else "user",
                          action="task.create", project_id=project_id, target=f"task:{tid}",
                          details={"agent": agent_id, "stage": stage, "approval": bool(requires_approval)})
        return tid

    def task_hash(self, task_id: int) -> str:
        t = self.db.one("SELECT title, instructions, agent_id, stage, verify_commands FROM tasks WHERE id=?",
                        (task_id,))
        return artifact_hash(dumps(t))

    def update_task_plan(self, task_id: int, *, instructions: str, actor: str) -> None:
        """Changing an approved/pending plan invalidates its approval and requests a new one."""
        t = self.task(task_id)
        if t["status"] not in ("queued", "waiting_approval", "paused", "failed"):
            raise OrchestratorError("Only tasks that are not running or finished can be changed.")
        self.db.execute("UPDATE tasks SET instructions=? WHERE id=?", (instructions, task_id))
        if t["approval_id"]:
            if self.approvals.invalidate_if_changed(t["approval_id"], self.task_hash(task_id)):
                aid = self.approvals.request(project_id=t["project_id"], stage=t["stage"],
                                             title=f"Task #{task_id}: {t['title']} (changed)",
                                             artifact_ref=f"task:{task_id}", artifact_sha=self.task_hash(task_id),
                                             requested_by=actor, task_id=task_id)
                self.db.execute("UPDATE tasks SET approval_id=?, status='waiting_approval' WHERE id=?", (aid, task_id))
        self.add_event(task_id, "plan_changed", {"by": actor})
        self.audit.record(actor=actor, action="task.update", project_id=t["project_id"], target=f"task:{task_id}")

    def task(self, task_id: int) -> dict[str, Any]:
        t = self.db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        if not t:
            raise OrchestratorError("Task not found")
        for k in ("depends_on", "verify_commands"):
            t[k] = loads(t[k], [])
        t["result"] = loads(t["result"], None)
        return t

    def tasks(self, project_id: int | None = None, status: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
        sql, params = "SELECT * FROM tasks WHERE 1=1", []
        if project_id:
            sql += " AND project_id=?"
            params.append(project_id)
        if status:
            sql += " AND status=?"
            params.append(status)
        rows = self.db.query(sql + " ORDER BY id DESC LIMIT ?", params + [limit])
        for t in rows:
            t["depends_on"] = loads(t["depends_on"], [])
            t["verify_commands"] = loads(t["verify_commands"], [])
            t["result"] = loads(t["result"], None)
        return rows

    LIST_FIELDS = ("id", "project_id", "parent_id", "title", "agent_id", "stage", "status", "priority", "attempts",
                   "max_attempts", "created_by", "created_at", "started_at", "finished_at", "heartbeat_at", "model_used")

    def task_list(self, project_id: int | None = None, status: str | None = None,
                  limit: int = 500) -> list[dict[str, Any]]:
        """Tasks for a list on the screen: without instructions, results and commands (megabytes in a long project),
        with the first 300 characters of the error and whether the result was verified."""
        sql, params = f"SELECT {', '.join(self.LIST_FIELDS)}, SUBSTR(error, 1, 300) AS error," \
                      " CASE WHEN result LIKE '%\"verified\": true%' THEN 1 ELSE 0 END AS verified FROM tasks WHERE 1=1", []
        if project_id:
            sql += " AND project_id=?"
            params.append(project_id)
        if status:
            sql += " AND status=?"
            params.append(status)
        rows = self.db.query(sql + " ORDER BY id DESC LIMIT ?", params + [limit])  # nosec B608 - fixed column names
        for r in rows:
            r["verified"] = bool(r["verified"])
        return rows

    def events(self, task_id: int, after_id: int = 0) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM task_events WHERE task_id=? AND id>? ORDER BY id", (task_id, after_id))
        for r in rows:
            r["data"] = loads(r["data"], {})
        return rows

    def add_event(self, task_id: int, kind: str, data: dict[str, Any]) -> None:
        self.db.execute("INSERT INTO task_events (task_id, ts, kind, data) VALUES (?,?,?,?)",
                        (task_id, now_iso(), kind, dumps(data)))
        if kind in {"created", "succeeded", "failed", "cancelled", "blocked", "retry", "resume", "pause",
                    "approved", "recovered", "retry_scheduled"}:
            self._work_ready.set()
            for listener in list(self.lifecycle_listeners):
                try:
                    listener()
                except Exception:
                    pass  # reconciliation polling remains available

    def control(self, task_id: int, action: str, actor: str) -> str:
        t = self.task(task_id)
        transitions = {
            "cancel": {"queued": "cancelled", "waiting_approval": "cancelled", "paused": "cancelled",
                       "running": "cancel_requested", "failed": "cancelled"},
            "pause": {"queued": "paused", "running": "pause_requested"},
            "resume": {"paused": "queued"},
            "retry": {"failed": "queued", "cancelled": "queued", "blocked": "queued"},
        }
        new = transitions.get(action, {}).get(t["status"])
        if not new:
            raise OrchestratorError(f"Cannot {action} a task that is {t['status']}.")
        if action == "retry":
            for handler in self.retry_handlers:
                handled = handler(t, actor)
                if handled:
                    self.add_event(task_id, "retry", {"by": actor, "handled": handled})
                    return handled
        if action == "retry":
            resume_model = t["status"] == "failed" and (t.get("result") or {}).get("summary") in RESUMABLE
            if t["agent_id"] == "ui_ux_design" and t["status"] == "failed":
                resume_model = True
                cp = self.db.one("SELECT state FROM checkpoints WHERE task_id=?", (task_id,))
                if cp:
                    state = loads(cp["state"])
                    if isinstance(state, dict) and "messages" in state:
                        state.update(action_counts={}, strategy_warnings=0, consecutive_errors=0, verify_failures=0,
                                     retry_origin_step=state.get("step",0))
                        _TaskHooks(self, task_id).checkpoint(state["step"], state)
            if t["agent_id"] == "autonomous_coding" and t["status"] in ("failed", "blocked", "cancelled"):
                cp = self.db.one("SELECT state FROM checkpoints WHERE task_id=?", (task_id,))
                if cp:
                    state = loads(cp["state"])
                    if isinstance(state, dict) and "messages" in state:
                        _TaskHooks(self, task_id).checkpoint(state["step"], reset_for_retry(state))
                        resume_model = True
            self.db.execute("UPDATE tasks SET status='queued', attempts=0, error=NULL, result=NULL, finished_at=NULL WHERE id=?", (task_id,))
            if not resume_model:
                self.db.execute("DELETE FROM checkpoints WHERE task_id=?", (task_id,))
        else:
            self.db.execute("UPDATE tasks SET status=? WHERE id=?", (new, task_id))
        self.add_event(task_id, action, {"by": actor})
        if action in ("resume", "retry"):
            self.release(t["project_id"], actor)  # the agents are wanted again
        self.audit.record(actor=actor, action=f"task.{action}", project_id=t["project_id"], target=f"task:{task_id}")
        return new

    # --- system controls ---------------------------------------------------------
    def kill_switch(self) -> bool:
        row = self.db.one("SELECT value FROM system_state WHERE key='kill_switch'")
        return bool(row and row["value"] == "on")

    def set_kill_switch(self, on: bool, actor: str) -> None:
        self.db.execute("INSERT INTO system_state (key, value, updated_at) VALUES ('kill_switch', ?, ?) ON CONFLICT(key)"
                        " DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                        ("on" if on else "off", now_iso()))
        self.audit.record(actor=actor, action="system.kill_switch", details={"on": on})

    def recover(self) -> int:
        """Called at startup: anything this server left running by a crash/restart is re-queued to resume."""
        return self._requeue(own=True)

    def _requeue(self, *, own: bool) -> int:
        """``own``: the tasks of this server (it has just started, so none of them runs). Always: tasks of other
        servers whose heartbeat has stopped."""
        limit = (datetime.now(timezone.utc) - timedelta(minutes=STALE_MINUTES)).isoformat()
        rows = []
        for r in self.db.query("SELECT id, status, worker, COALESCE(heartbeat_at, started_at, created_at) AS seen FROM"
                               " tasks WHERE status IN ('running','cancel_requested','pause_requested')"):
            host = WORKER_NAME.match(r["worker"] or "")
            elsewhere = bool(host) and host["host"] != self.worker_prefix
            if (r["seen"] < limit) if elsewhere else own:
                rows.append(r)
        for r in rows:
            new = {"running": "queued", "cancel_requested": "cancelled", "pause_requested": "paused"}[r["status"]]
            # A restart is not a failed attempt: the claim that resumes the task adds one again, so take it back
            # (otherwise every service restart uses up one of the task's retries).
            self.db.execute("UPDATE tasks SET status=?, worker=NULL, attempts=MAX(attempts-1, 0) WHERE id=?",
                            (new, r["id"]))
            self.add_event(r["id"], "recovered", {"previous": r["status"], "now": new})
        if rows:
            self.audit.record(actor="system", actor_type="system", action="orchestrator.recover",
                              details={"tasks": [r["id"] for r in rows]})
        return len(rows)

    def sync_approvals(self) -> None:
        for t in self.db.query("SELECT id, approval_id, project_id FROM tasks WHERE status='waiting_approval'"):
            if not t["approval_id"]:
                continue
            a = self.approvals.get(t["approval_id"])
            if a["status"] == "approved":
                if a["artifact_hash"] != self.task_hash(t["id"]):
                    self.approvals.invalidate_if_changed(t["approval_id"], self.task_hash(t["id"]))
                    continue
                self.db.execute("UPDATE tasks SET status='queued' WHERE id=?", (t["id"],))
                self.add_event(t["id"], "approved", {"approval_id": a["id"]})
            elif a["status"] == "rejected":
                self.db.execute("UPDATE tasks SET status='rejected', finished_at=? WHERE id=?", (now_iso(), t["id"]))
                self.add_event(t["id"], "rejected", {"approval_id": a["id"]})

    model_retry_seconds = 120

    def resume_after_model_outage(self) -> int:
        """Re-queue tasks paused because the local model was unreachable, after a short wait. If the model is
        still down they pause again; the checkpoint is kept, so no work is lost and no attempt is used."""
        n = 0
        for t in self.db.query("SELECT id FROM tasks WHERE status='paused' AND error LIKE 'model_unavailable%'"):
            last = self.db.one("SELECT ts FROM task_events WHERE task_id=? AND kind='model_unavailable'"
                               " ORDER BY id DESC LIMIT 1", (t["id"],))
            if last is None:
                continue
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(last["ts"])).total_seconds()
            if age >= self.model_retry_seconds:
                self.db.execute("UPDATE tasks SET status='queued', error=NULL WHERE id=? AND status='paused'",
                                (t["id"],))
                self.add_event(t["id"], "model_retry", {"after_seconds": int(age)})
                n += 1
        return n

    def _block_dependents(self) -> None:
        for t in self.db.query("SELECT id, depends_on FROM tasks WHERE status='queued' AND depends_on<>'[]'"):
            deps = loads(t["depends_on"], [])
            if not deps:
                continue
            bad = self.db.query(f"SELECT id FROM tasks WHERE id IN ({','.join('?' * len(deps))}) AND status IN"
                                " ('failed','cancelled','rejected','blocked')", deps)
            if bad:
                self.db.execute("UPDATE tasks SET status='blocked', error=? WHERE id=?",
                                (f"Dependency failed: {[b['id'] for b in bad]}", t["id"]))
                self.add_event(t["id"], "blocked", {"dependencies": [b["id"] for b in bad]})

    # --- execution ----------------------------------------------------------------
    def claim(self, worker: str) -> dict[str, Any] | None:
        if self.kill_switch():
            return None
        with self._claim_lock:
            self.sync_approvals()
            self._block_dependents()
            self.resume_after_model_outage()
            busy_writers = {(r["project_id"], r["worktree"]) for r in self.db.query(
                "SELECT t.project_id, t.agent_id, t.worktree FROM tasks t WHERE t.status IN ('running','cancel_requested',"
                "'pause_requested')") if not self.catalog.agents.get(r["agent_id"], {}).get("read_only")}
            # Without the instructions: with hundreds of queued tasks they are megabytes, and only one is started.
            held = self.holds()
            queued = self.db.query("SELECT id, project_id, agent_id, created_by, depends_on, worktree FROM tasks"
                                   " WHERE status='queued' ORDER BY priority ASC, id ASC")
            for t in queued:
                if t["project_id"] in held and not t["worktree"]:
                    continue  # a person is editing this project's code
                # Old superseded design tasks may remain queued after a previous
                # pipeline-wide retry. Block only exact duplicates with a currently
                # linked replacement; retain every record and never cancel running work.
                if t["agent_id"] in ("ui_ux_design", "test_case_generation") and t["created_by"].startswith("pipeline:"):
                    t.update(self.db.one("SELECT title, instructions, verify_commands FROM tasks WHERE id=?", (t["id"],)))
                    duplicate = self.db.one(
                        "SELECT other.id FROM pipeline_stages ps JOIN tasks other ON ps.task_id=other.id"
                        " WHERE other.project_id=? AND other.created_by=? AND other.title=? AND other.agent_id=?"
                        " AND other.instructions=? AND other.verify_commands=? AND other.id<>?"
                        " AND other.status IN ('queued','running','paused','waiting_approval','succeeded')"
                        " AND NOT EXISTS (SELECT 1 FROM pipeline_stages own WHERE own.task_id=?)"
                        " ORDER BY other.id DESC LIMIT 1",
                        (t["project_id"], t["created_by"], t["title"], t["agent_id"], t["instructions"],
                         t["verify_commands"], t["id"], t["id"]))
                    if duplicate:
                        self.db.execute("UPDATE tasks SET status='blocked', error=? WHERE id=? AND status='queued'",
                                        (f"Duplicate of linked pipeline task #{duplicate['id']}", t["id"]))
                        self.add_event(t["id"], "blocked", {"duplicate_of": duplicate["id"]})
                        continue
                deps = loads(t["depends_on"], [])
                if deps:
                    done = self.db.one(f"SELECT COUNT(*) AS n FROM tasks WHERE id IN ({','.join('?' * len(deps))})"
                                       " AND status='succeeded'", deps)["n"]
                    if done < len(deps):
                        continue
                writer = not self.catalog.agents.get(t["agent_id"], {}).get("read_only")
                if writer and (t["project_id"], t["worktree"]) in busy_writers:
                    continue
                if self._take(t, worker, writer):
                    return self.task(t["id"])
        return None

    @contextmanager
    def _one_server(self) -> Iterator[None]:
        """A transaction that only one AAI server at a time can be in: starting work, and holding a project."""
        with self.db.transaction():
            self.db.execute("INSERT INTO system_state (key, value, updated_at) VALUES ('claim_lock', '', ?) ON"
                            " CONFLICT(key) DO UPDATE SET updated_at=excluded.updated_at", (now_iso(),))
            yield

    def _take(self, t: dict[str, Any], worker: str, writer: bool) -> bool:
        """Start this task, unless another server did, or started another writer of the same project, meanwhile."""
        with self._one_server():
            if t["project_id"] in self.holds() and not t["worktree"]:
                return False
            if writer and any(not self.catalog.agents.get(r["agent_id"], {}).get("read_only") for r in self.db.query(
                    "SELECT agent_id FROM tasks WHERE project_id=? AND COALESCE(worktree,'')=? AND status IN ('running',"
                    "'cancel_requested','pause_requested')", (t["project_id"], t["worktree"] or ""))):
                return False
            return self.db.execute(
                "UPDATE tasks SET status='running', worker=?, started_at=COALESCE(started_at, ?), heartbeat_at=?,"
                " attempts=MIN(attempts+1,max_attempts) WHERE id=? AND status='queued'",
                (worker, now_iso(), now_iso(), t["id"])).rowcount == 1

    # --- contracts ------------------------------------------------------------------
    def _deliverable_check(self, task_id: int) -> str | None:
        """Asked when an agent calls finish, and again when its task would succeed."""
        t = self.db.one("SELECT agent_id, created_by FROM tasks WHERE id=?", (task_id,))
        if not t or t["created_by"].startswith(DELIVERY):
            return None  # a pipeline checks the document of its stage itself
        done = [loads(r["data"], {}) for r in self.db.query(
            "SELECT data FROM task_events WHERE task_id=? AND kind='observation'", (task_id,))]
        if self.db.one("SELECT id FROM task_events WHERE task_id=? AND kind IN ('design_progress', 'requirements_saved',"
                       " 'criteria_saved')", (task_id,)):
            return None  # written in batches, each saved and checked when it was made
        return missing_deliverable({**self.catalog.agents[t["agent_id"]], "id": t["agent_id"]}, done)

    def handover(self, task: dict[str, Any], limit: int = 5000) -> str:
        """What the tasks before this one did: summary, files and decisions. Without it an agent has to find out, or
        guess, what the previous agent built."""
        parts = []
        if task.get("parent_id"):
            parent = self.db.one("SELECT id, title, instructions FROM tasks WHERE id=?", (task["parent_id"],))
            if parent:
                parts.append(f"THIS IS PART OF TASK #{parent['id']} {parent['title']}: {parent['instructions'][:600]}\n")
        for dep in task.get("depends_on") or []:
            d = self.db.one("SELECT id, title, agent_id, result FROM tasks WHERE id=?", (dep,))
            if not d:
                continue
            result = loads(d["result"], None) or {}
            text = f"RESULT OF TASK #{d['id']} {d['title']} ({d['agent_id']}): {str(result.get('summary') or '')[:900]}\n"
            files = {str((loads(r["data"], {}).get("args") or {}).get("path") or "") for r in self.db.query(
                "SELECT data FROM task_events WHERE task_id=? AND kind='action' AND (data LIKE '%write_file%'"
                " OR data LIKE '%edit_file%')", (dep,))} - {""}
            if files:
                text += f"  Files: {', '.join(sorted(files)[:20])}{' and more' if len(files) > 20 else ''}\n"
            for x in self.db.query("SELECT title, body FROM decisions WHERE author=? ORDER BY id LIMIT 5",
                                   (f"agent:task{dep}",)):
                text += f"  Decision: {x['title']}: {x['body'][:200]}\n"
            parts.append(text)
        return "".join(parts)[:limit]

    def involved(self, approval: dict[str, Any]) -> dict[str, str]:
        """Segregation of duties: the person behind a task, also when an agent created it."""
        tid = approval.get("task_id")
        for _ in range(20):
            t = self.db.one("SELECT parent_id, created_by FROM tasks WHERE id=?", (tid,)) if tid else None
            if not t:
                return {}
            if t["created_by"] != "agent":
                return {t["created_by"]: "started this work"}
            tid = t["parent_id"]
        return {}

    def execute(self, task: dict[str, Any]) -> str:
        tid = task["id"]
        hooks = _TaskHooks(self, tid, task.get("worker"))
        ok, missing = self.catalog.availability(task["agent_id"])
        if not ok:
            return self._finish(task, "failed", error=f"Agent needs adapters that are not configured in this build:"
                                                       f" {missing}. See KNOWN_LIMITATIONS.md.", retry=False)
        agent = self.catalog.spec(task["agent_id"], self.harness_cfg)
        profile: dict[str, Any] = {}
        if task.get("worktree"):
            try:
                profile = self.worktree_profile(task) if self.worktree_profile else {}
            except (OSError, ValueError) as e:
                return self._finish(task, "failed", error=f"The working folder of this task is not usable: {e}", retry=False)
            if not profile:
                return self._finish(task, "failed", error="The working folder of this task is gone.", retry=False)
            agent.tools = (agent.tools | profile["tools"]) - profile["without"]
        policy = Policy(profile.get("workspace") or self.workspace(task["project_id"]), agent.tools,
                        set(self.harness_cfg.get("allowed_executables", [])) - ({"git"} if profile else set()),
                        int(self.harness_cfg.get("command_timeout_seconds", 600)),
                        int(self.harness_cfg.get("max_output_chars", 20000)), read_only=agent.read_only,
                        limits=Limits.of(self.harness_cfg))
        # Cancel and the kill switch stop a running build now, not when it ends. A pause waits for the command.
        policy.guard = profile.get("guard") or approved_documents(agent.id, str(task["created_by"]), policy.workspace)
        policy.interrupted = lambda: self.kill_switch() or hooks.control() == "cancel"
        policy.record = ActionLog(self.db, project_id=task["project_id"], actor=f"agent:{agent.id}", task_id=tid, approval_id=task.get("approval_id"))
        if self.harness_cfg.get("reuse_results", True):
            policy.results = ResultCache(self.db, policy.workspace, task["project_id"], tid, emit=hooks.emit,
                                         hours=float(self.harness_cfg.get("reuse_results_hours", 12)))
        ctx = ToolContext(policy, task_id=tid, project_id=task["project_id"],
                          services={**self.services, "knowledge": self.knowledge, "orchestrator": self,
                                    "solutions": SolutionMemory(self.db),
                                    "cleanups": [], **profile.get("services", {})})
        checkpoint = self.db.one("SELECT state FROM checkpoints WHERE task_id=?", (tid,))
        resume = loads(checkpoint["state"]) if checkpoint else None
        run_task = dict(task)
        if not resume and profile:
            run_task["context"] = profile.get("context", "")
        elif not resume:
            try:
                # The agents search and the context come from the index: bring it up to date first (unchanged files are
                # not read). Embeddings stay with "Index project", which may take long on a local model.
                self.knowledge.index(task["project_id"], policy.workspace, embed=False)
                run_task["context"] = self.knowledge.build_context(task["project_id"],
                                                                   f"{task['title']} {task['instructions']}")
            except Exception as e:  # the work can start without the index; the reason is in the task's events
                run_task["context"] = ""
                hooks.emit("context_failed", {"error": f"{type(e).__name__}: {e}"[:500]})
            before = self.handover(task)
            if before:
                run_task["context"] = before + "\n" + run_task["context"]
        cps = self.services.get("checkpoints")
        if cps is not None and not resume and not profile and not cps.for_task(tid):  # a branch keeps its own history
            try:  # the review baseline for this task's changes (Development Workspace)
                cps.create(task["project_id"], label=f"Before task #{tid} {task['title']}"[:200],
                           actor=f"agent:{agent.id}", task_id=tid)
            except Exception as e:  # a failed snapshot must not stop the work; it is recorded
                hooks.emit("checkpoint_failed", {"error": str(e)})
        hooks.emit("started", {"agent": agent.id, "attempt": task["attempts"], "resume": bool(resume)})
        try:
            with preferring(task.get("prefer_model")), stopping(lambda: hooks.control() in ("cancel", "pause")):
                result = self.runner.run(agent, run_task, ctx, hooks, resume_state=resume)
        except Stopped:  # stopped inside a longer piece of work: it continues from its last checkpoint
            step = self.db.one("SELECT step FROM checkpoints WHERE task_id=?", (tid,))
            return self._stopped(tid, "cancelled" if hooks.control() == "cancel" else "paused", hooks,
                                 step["step"] if step else 0)
        except Exception as e:
            hooks.emit("crash", {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-3000:]})
            return self._finish(task, "failed", error=f"Harness error: {e}", retry=agent.id not in ("autonomous_coding", "ui_ux_design"))
        finally:
            for cleanup in ctx.services.get("cleanups", []):  # e.g. close the task's browser
                try:
                    cleanup()
                except Exception:
                    traceback.print_exc()
        if result.status == "paused" and result.error.startswith("model_unavailable"):
            # Paused until the local model answers again (see resume_after_model_outage); not a used attempt.
            self.db.execute("UPDATE tasks SET status='paused', worker=NULL, error=?, attempts=MAX(attempts-1, 0)"
                            " WHERE id=?", (result.error[:2000], tid))
            hooks.emit("model_unavailable", {"step": result.steps, "error": result.error[:1000]})
            return "paused"
        if result.status == "paused" and result.error.startswith(design_master.WAITS) and hooks.control() != "cancel" and not self._lost(tid, hooks.worker):
            # The person decides about the first screen in the design studio (pipeline/design_approval.py); not a used attempt.
            self.db.execute("UPDATE tasks SET status='paused', worker=NULL, error=?, attempts=MAX(attempts-1, 0) WHERE id=?", (result.error[:2000], tid))
            hooks.emit("design_master", {"screen": result.error.partition(": ")[2]})
            return "paused"
        if result.status in ("paused", "cancelled"):
            return self._stopped(tid, result.status, hooks, result.steps)
        if result.status == "failed" and policy.interrupted():
            # The build was stopped by a person; its "failure" says nothing about the task.
            return self._stopped(tid, "cancelled" if hooks.control() == "cancel" else "paused", hooks, result.steps)
        payload = {"summary": result.summary, "steps": result.steps, "verification": result.verification,
                   "verified": bool(result.verification) and all(v["ok"] for v in result.verification)}
        self.db.execute("UPDATE tasks SET model_used=? WHERE id=?", (result.model_used, tid))
        if result.status == "succeeded":
            missing = self._deliverable_check(tid)
            if missing:
                return self._finish(task, "failed", result=payload, error=f"Nothing was delivered: {missing}",
                                    retry=agent.id != "ui_ux_design")
            undone = None if result.verification or str(task["created_by"]).startswith(DELIVERY) else gave_up(result.summary)
            if undone:
                return self._finish(task, "failed", result=payload, error=f"Not done: {undone}")
            return self._finish(task, "succeeded", result=payload)
        from ..harness.prereq_gate import is_prereq_error
        if is_prereq_error(result.error):
            # Missing build tools: blocked on the PC's environment. Another attempt (or another agent) cannot fix
            # it, so no retry; Retry after RUNTIME_MANAGER.cmd install-bundle.
            return self._finish(task, "blocked", result=payload, error=result.error, retry=False)
        return self._finish(task, "failed", result=payload, error=result.error,
                            retry=agent.id not in ("autonomous_coding", "ui_ux_design") and result.summary not in RESUMABLE)

    def _stopped(self, tid: int, status: str, hooks: _TaskHooks, step: int) -> str:
        """A person paused or cancelled the task. A pause is no failed attempt: the claim that resumes it counts again."""
        if self._lost(tid, hooks.worker):
            return "lost"
        if status == "paused" and hooks.control() is None:
            status = "queued"  # resumed before it had stopped
        self.db.execute("UPDATE tasks SET status=?, worker=NULL, attempts=MAX(attempts-?, 0) WHERE id=?",
                        (status, int(status != "cancelled"), tid))
        hooks.emit("resume" if status == "queued" else status, {"step": step})
        return status

    # --- editing hold: a person edits the code of a project ------------------------
    def holds(self) -> dict[int, dict[str, Any]]:
        """Projects whose agents wait while a person edits: {project: {"by", "at", "tasks"}}."""
        out = {}
        for r in self.db.query("SELECT key, value FROM system_state WHERE key LIKE 'hold:%'"):
            out[int(r["key"].split(":", 1)[1])] = loads(r["value"], {})
        return out

    def hold(self, project_id: int, actor: str) -> dict[str, Any]:
        """Pause the project's agents so that a person can edit safely. No task of the project starts until release."""
        self.project(project_id)
        with self._claim_lock, self._one_server():  # no task can start between the two steps, also on another server
            held = self.holds().get(project_id)
            if held is None:
                held = {"by": actor, "at": now_iso(), "tasks": []}
            running = self.db.query("SELECT id FROM tasks WHERE project_id=? AND status='running' AND worktree IS NULL",
                                    (project_id,))  # a member of an AI team works in its own folder and goes on
            held["tasks"] = sorted({*held["tasks"], *(r["id"] for r in running)})
            self.db.execute("INSERT INTO system_state (key, value, updated_at) VALUES (?,?,?) ON CONFLICT(key)"
                            " DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                            (f"hold:{project_id}", dumps(held), now_iso()))
        for r in running:
            try:
                self.control(r["id"], "pause", actor)
            except OrchestratorError:
                pass  # it ended in the meantime
        self.audit.record(actor=actor, action="workspace.hold", project_id=project_id, target=f"project:{project_id}",
                          details={"paused": held["tasks"]})
        return held

    def resume_paused(self, tid: int, actor: str) -> bool:
        """Let a paused task go on. One that has not stopped yet simply goes on."""
        status = (self.db.one("SELECT status FROM tasks WHERE id=?", (tid,)) or {}).get("status")
        if status not in ("paused", "pause_requested"):
            return False
        self.db.execute("UPDATE tasks SET status=? WHERE id=? AND status=?",
                        ("queued" if status == "paused" else "running", tid, status))
        self.add_event(tid, "resume", {"by": actor})
        self._work_ready.set()
        return True

    def keep_paused(self, tid: int) -> bool:
        """A task that waits for the model server stays paused also when the server answers again."""
        return bool(self.db.execute("UPDATE tasks SET error=NULL WHERE id=? AND status='paused'", (tid,)).rowcount)

    def release(self, project_id: int, actor: str) -> list[int]:
        """The person has finished editing: the tasks the hold paused go on. Tasks paused before it stay paused."""
        held = self.holds().get(project_id)
        if held is None:
            return []
        self.db.execute("DELETE FROM system_state WHERE key=?", (f"hold:{project_id}",))
        resumed = []
        for tid in held.get("tasks", []):
            if self.resume_paused(tid, actor):
                resumed.append(tid)
        self._work_ready.set()
        self.audit.record(actor=actor, action="workspace.release", project_id=project_id,
                          target=f"project:{project_id}", details={"resumed": resumed})
        return resumed

    def _finish(self, task: dict[str, Any], status: str, *, result: dict[str, Any] | None = None,
                error: str | None = None, retry: bool = True) -> str:
        tid = task["id"]
        if self._lost(tid, task.get("worker")):
            return "lost"
        fresh = self.task(tid)
        if status == "failed" and retry and fresh["attempts"] < fresh["max_attempts"]:
            self.db.execute("UPDATE tasks SET status='queued', worker=NULL, error=? WHERE id=?", (error, tid))
            self.db.execute("DELETE FROM checkpoints WHERE task_id=?", (tid,))
            self.add_event(tid, "retry_scheduled", {"error": error, "attempt": fresh["attempts"]})
            return "queued"
        self.db.execute("UPDATE tasks SET status=?, result=?, error=?, finished_at=?, worker=NULL WHERE id=?",
                        (status, dumps(result) if result else None, error, now_iso(), tid))
        self.add_event(tid, status, {"error": error} if error else {})
        self.audit.record(actor=f"agent:{task['agent_id']}", actor_type="agent", action="task.finish",
                          project_id=task["project_id"], target=f"task:{tid}", result=status,
                          details={"error": error})
        return status

    def _lost(self, tid: int, worker: str | None) -> bool:
        """Another server took the task over (this one was silent too long): its result counts, not ours."""
        now = self.db.one("SELECT worker FROM tasks WHERE id=?", (tid,))
        if not worker or not now or now["worker"] == worker:
            return False
        self.add_event(tid, "taken_over", {"from": worker, "by": now["worker"]})
        return True

    def run_once(self, worker: str = "inline") -> str | None:
        task = self.claim(worker)
        return self.execute(task) if task else None

    def run_until_idle(self, max_tasks: int = 100) -> list[str]:
        out = []
        for _ in range(max_tasks):
            r = self.run_once()
            if r is None:
                break
            out.append(r)
        return out

    def start_workers(self, count: int, poll_seconds: float = 1.0) -> None:
        self._stop.clear()
        for i in range(count):
            name = f"{self.worker_prefix}-w{i + 1}"
            th = threading.Thread(target=self._worker_loop, args=(name, poll_seconds), name=name, daemon=True)
            th.start()
            self._threads.append(th)

    def _worker_loop(self, name: str, poll: float) -> None:
        looked = time.monotonic()
        while not self._stop.is_set():
            try:
                if time.monotonic() - looked > 300:  # another server may have stopped for good
                    looked = time.monotonic()
                    self._requeue(own=False)
                task = self.claim(name)
                if task is None:
                    self._work_ready.wait(poll)
                    self._work_ready.clear()
                    continue
                self.execute(task)
            except Exception:  # keep the worker alive; the error is in the task events
                traceback.print_exc()
                self._stop.wait(poll)

    def stop_workers(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._work_ready.set()
        for th in self._threads:
            th.join(timeout)
        self._threads.clear()

    def active_work(self, project_id: int | None = None) -> dict[str, int]:
        rows = self.db.query("SELECT status, COUNT(*) AS n FROM tasks" + (" WHERE project_id=?" if project_id else "")
                             + " GROUP BY status", (project_id,) if project_id else ())
        return {r["status"]: r["n"] for r in rows}

    def busy_task(self, project_id: int) -> int | None:
        """The task currently changing this project's workspace, if any."""
        row = self.db.one("SELECT id FROM tasks WHERE project_id=? AND worktree IS NULL AND status IN ('running',"
                          "'pause_requested','cancel_requested') LIMIT 1", (project_id,))
        return row["id"] if row else None

    def stats(self, project_id: int | None = None) -> dict[str, Any]:
        """The numbers of the dashboard: of one project, or of all."""
        by_status = self.active_work(project_id)
        only, args = (" WHERE id=?", (project_id,)) if project_id else ("", ())
        projects = self.db.query("SELECT scenario, technology, status FROM projects" + only, args)
        waiting = "SELECT COUNT(*) AS n FROM approvals WHERE status='pending'"
        tech: dict[str, int] = {}
        for p in projects:
            lang = (loads(p["technology"], {}) or {}).get("language", "unspecified")
            tech[lang] = tech.get(lang, 0) + 1
        return {
            "projects_total": len(projects),
            "projects_active": sum(1 for p in projects if p["status"] == "active"),
            "projects_by_scenario": {s: sum(1 for p in projects if p["scenario"] == s)
                                     for s in ("maintenance", "integration", "modernization", "new_application")},
            "projects_by_language": tech,
            "tasks_by_status": by_status,
            "agents_running": by_status.get("running", 0),
            "approvals_pending": self.db.one(waiting + (" AND project_id=?" if project_id else ""), args)["n"],
            "approvals_pending_all": self.db.one(waiting)["n"],
            "kill_switch": self.kill_switch(),
        }
