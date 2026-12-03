"""Blocker Management Engine.

Blockers are derived from the real state of the system on every sync (nothing is typed in by an agent):

* a task waiting for a human approval            -> waiting on the approver roles
* a queued task whose dependency has not finished -> waiting on the agent that owns the dependency
* a task blocked because a dependency failed      -> needs a human decision (retry or cancel)
* a delivery-pipeline stage waiting for a person  -> approval / question / sign-off roles
* a pipeline stage blocked or needing attention   -> missing connection, failed deploy, too many fix cycles
* a change request waiting for approval           -> developer / technical lead
* the local model failing repeatedly              -> infrastructure

Each blocker has a stable ``source_key``; when its condition disappears it is marked resolved with the evidence of
what changed. Managers can also record manual blockers. Dependency chains are followed to the root blocker, cycles
are detected, and unresolved blockers are escalated by a configurable policy.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from ..security.rbac import CONFIRMERS, PIPELINE_DECIDERS, STAGE_APPROVERS
from ..storage.db import Database, loads, now_iso

SEVERITIES = ("low", "medium", "high", "critical")


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    d = datetime.fromisoformat(ts)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def hours_since(ts: str | None, now: datetime | None = None) -> float:
    d = _parse(ts)
    if not d:
        return 0.0
    return max(0.0, ((now or datetime.now(timezone.utc)) - d).total_seconds() / 3600)


class BlockerEngine:
    def __init__(self, db: Database, *, orchestrator: Any, audit: Any, notifier: Any, identities: Any,
                 cfg: dict[str, Any] | None = None) -> None:
        self.db, self.orch, self.audit, self.notifier, self.ids = db, orchestrator, audit, notifier, identities
        cfg = cfg or {}
        self.escalation_hours = [float(h) for h in cfg.get("escalation_hours", [24, 72])]

    # --- derivation ---------------------------------------------------------------------------
    def _derive(self, project_id: int | None) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        where, params = ("AND project_id=?", (project_id,)) if project_id else ("", ())

        def add(key: str, **kw: Any) -> None:
            found[key] = kw

        for t in self.db.query(f"SELECT * FROM tasks WHERE status IN ('waiting_approval','queued','blocked') {where}",  # nosec B608
                               params):
            if t["status"] == "waiting_approval" and t["approval_id"]:
                roles = sorted(STAGE_APPROVERS.get(t["stage"], {"technical_lead"}))
                add(f"task:{t['id']}:approval:{t['approval_id']}", project_id=t["project_id"], task_id=t["id"],
                    agent_id=t["agent_id"], kind="approval", waiting_on_type="role", waiting_on=",".join(roles),
                    blocking_ref=f"approval:{t['approval_id']}",
                    description=f"Task #{t['id']} '{t['title']}' is waiting for approval #{t['approval_id']}"
                                f" ({t['stage']}).",
                    required_action=f"A {' or '.join(roles)} must approve or reject approval #{t['approval_id']}.",
                    severity="high" if t["stage"] == "production_release" else "medium")
            elif t["status"] == "queued":
                for dep in loads(t["depends_on"], []):
                    d = self.db.one("SELECT id, agent_id, status, title FROM tasks WHERE id=?", (dep,))
                    if d and d["status"] != "succeeded":
                        add(f"task:{t['id']}:dep:{dep}", project_id=t["project_id"], task_id=t["id"],
                            agent_id=t["agent_id"], kind="agent_dependency", waiting_on_type="agent",
                            waiting_on=d["agent_id"], blocking_ref=f"task:{dep}",
                            description=f"Task #{t['id']} '{t['title']}' waits for task #{dep} '{d['title']}'"
                                        f" ({d['status']}).",
                            required_action=f"Task #{dep} must finish successfully.", severity="medium")
            elif t["status"] == "blocked":
                add(f"task:{t['id']}:blocked", project_id=t["project_id"], task_id=t["id"], agent_id=t["agent_id"],
                    kind="failed_dependency", waiting_on_type="role", waiting_on="technical_lead,project_manager",
                    blocking_ref=None, description=f"Task #{t['id']} '{t['title']}' is blocked: {t['error'] or ''}",
                    required_action="Retry the failed dependency or cancel this task.", severity="high")

        pwhere = "AND p.project_id=?" if project_id else ""
        for s in self.db.query("SELECT s.*, p.project_id, p.title AS ptitle, p.template FROM pipeline_stages s JOIN"  # nosec B608
                               " pipelines p ON p.id = s.pipeline_id WHERE p.status NOT IN ('completed','cancelled')"
                               f" AND s.status IN ('waiting','blocked','needs_attention') {pwhere}", params):
            agent = self._stage_agent(s)
            base = dict(project_id=s["project_id"], task_id=s["task_id"], agent_id=agent)
            if s["status"] == "waiting" and s["type"] == "approval":
                appr = self.db.one("SELECT stage FROM approvals WHERE id=?", (s["approval_id"],)) if s["approval_id"] else None
                roles = sorted(STAGE_APPROVERS.get(appr["stage"] if appr else "", {"technical_lead"}))
                add(f"stage:{s['id']}:approval", **base, kind="approval", waiting_on_type="role",
                    waiting_on=",".join(roles), blocking_ref=f"approval:{s['approval_id']}",
                    description=f"Pipeline #{s['pipeline_id']} stage '{s['title']}' is waiting for approval"
                                f" #{s['approval_id']}.",
                    required_action=f"A {' or '.join(roles)} must decide approval #{s['approval_id']}.",
                    severity="high" if "production" in s["key"] else "medium")
            elif s["status"] == "waiting" and s["type"] == "question":
                add(f"stage:{s['id']}:question", **base, kind="decision", waiting_on_type="role",
                    waiting_on=",".join(sorted(PIPELINE_DECIDERS)), blocking_ref=f"pipeline:{s['pipeline_id']}",
                    description=f"Pipeline #{s['pipeline_id']} is waiting for an answer: {s['title']}.",
                    required_action="Answer the question on the Delivery Pipeline page.", severity="medium")
            elif s["status"] == "waiting" and s["type"] == "confirmation":
                roles = sorted(CONFIRMERS.get("po_acceptance" if "po" in s["key"] else "manual_testing", set()))
                add(f"stage:{s['id']}:confirm", **base, kind="sign_off", waiting_on_type="role",
                    waiting_on=",".join(roles), blocking_ref=f"pipeline:{s['pipeline_id']}",
                    description=f"Pipeline #{s['pipeline_id']} is waiting for sign-off: {s['title']}.",
                    required_action=f"A {' or '.join(roles)} must confirm or reject.", severity="medium")
            elif s["status"] in ("blocked", "needs_attention"):
                add(f"stage:{s['id']}:{s['status']}", **base, kind="infrastructure" if s["status"] == "blocked"
                    else "needs_attention", waiting_on_type="role", waiting_on="technical_lead,administrator",
                    blocking_ref=f"pipeline:{s['pipeline_id']}",
                    description=f"Pipeline #{s['pipeline_id']} stage '{s['title']}': {s['message'] or s['status']}",
                    required_action="Fix the cause, then retry the stage (or skip it with a reason where allowed).",
                    severity="high")

        cwhere = "AND project_id=?" if project_id else ""
        for cr in self.db.query(f"SELECT * FROM change_requests WHERE status='awaiting_approval' {cwhere}", params):  # nosec B608
            add(f"cr:{cr['id']}:approval", project_id=cr["project_id"], task_id=cr["impact_task_id"],
                agent_id="change_impact", kind="approval", waiting_on_type="role", waiting_on="developer,technical_lead",
                blocking_ref=f"approval:{cr['approval_id']}",
                description=f"Change request CR-{cr['id']} '{cr['title']}' is waiting for developer approval.",
                required_action=f"A developer or technical lead must decide approval #{cr['approval_id']}.",
                severity="medium")

        recent = self.db.query("SELECT ok, ts, error FROM llm_usage ORDER BY id DESC LIMIT 5")
        if len(recent) == 5 and not any(r["ok"] for r in recent) and hours_since(recent[0]["ts"]) < 1:
            add("system:llm", project_id=None, task_id=None, agent_id=None, kind="llm", waiting_on_type="infrastructure",
                waiting_on="local LLM", blocking_ref=None,
                description=f"The last 5 model calls failed: {(recent[0]['error'] or '')[:200]}",
                required_action="Start or fix the local model server (Local LLM Manager).", severity="critical")
        return found

    def _stage_agent(self, s: dict[str, Any]) -> str | None:
        from ..pipeline.engine import TEMPLATES
        stages = TEMPLATES.get(s["template"], [])
        keys = [d["key"] for d in stages]
        if s["key"] not in keys:
            return None
        for d in stages[keys.index(s["key"]):]:
            if d.get("agent"):
                return d["agent"]
        return None

    # --- sync -------------------------------------------------------------------------------------
    def sync(self, project_id: int | None = None) -> dict[str, int]:
        found = self._derive(project_id)
        now = now_iso()
        opened = resolved = 0
        where, params = ("AND project_id=?", (project_id,)) if project_id else ("", ())
        open_rows = {r["source_key"]: r for r in self.db.query(
            f"SELECT * FROM blockers WHERE status='open' AND manual=0 {where}", params)}  # nosec B608
        for key, b in found.items():
            if key in open_rows:
                self.db.execute("UPDATE blockers SET description=?, waiting_on=?, required_action=? WHERE id=?",
                                (b["description"], b["waiting_on"], b["required_action"], open_rows[key]["id"]))
                continue
            existing = self.db.one("SELECT id FROM blockers WHERE source_key=?", (key,))
            if existing:  # came back after being resolved
                self.db.execute("UPDATE blockers SET status='open', resolved_at=NULL, resolution_evidence=NULL,"
                                " created_at=?, escalation_level=0, description=? WHERE id=?",
                                (now, b["description"], existing["id"]))
                bid = existing["id"]
            else:
                sprint = self._sprint(b["project_id"])
                cur = self.db.execute(
                    "INSERT INTO blockers (source_key, project_id, sprint_id, task_id, agent_id, kind, waiting_on_type,"
                    " waiting_on, blocking_ref, description, severity, required_action, created_at) VALUES"
                    " (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (key, b["project_id"], sprint, b["task_id"], b["agent_id"], b["kind"], b["waiting_on_type"],
                     b["waiting_on"], b["blocking_ref"], b["description"], b["severity"], b["required_action"], now))
                bid = int(cur.lastrowid)
            opened += 1
            self._notify(bid, b, level=0)
        for key, row in open_rows.items():
            if key not in found:
                self.db.execute("UPDATE blockers SET status='resolved', resolved_at=?, resolution_evidence=? WHERE id=?",
                                (now, self._evidence(row), row["id"]))
                resolved += 1
        escalated = self._escalate(project_id)
        return {"open": len(found), "new": opened, "resolved": resolved, "escalated": escalated}

    def _sprint(self, project_id: int | None) -> int | None:
        if not project_id:
            return None
        row = self.db.one("SELECT id FROM sprints WHERE project_id=? AND status='active' ORDER BY id DESC LIMIT 1",
                          (project_id,))
        return row["id"] if row else None

    def _evidence(self, row: dict[str, Any]) -> str:
        ref = row.get("blocking_ref") or ""
        if ref.startswith("approval:") and ref[9:].isdigit():
            a = self.db.one("SELECT status FROM approvals WHERE id=?", (int(ref[9:]),))
            d = self.db.one("SELECT username, decision, ts FROM approval_decisions WHERE approval_id=? ORDER BY id DESC"
                            " LIMIT 1", (int(ref[9:]),))
            if a and d:
                return f"Approval #{ref[9:]} {a['status']} ({d['decision']} by {d['username']} at {d['ts'][:16]})"
            if a:
                return f"Approval #{ref[9:]} is now {a['status']}"
        if ref.startswith("task:") and ref[5:].isdigit():
            t = self.db.one("SELECT status, finished_at FROM tasks WHERE id=?", (int(ref[5:]),))
            if t:
                return f"Task #{ref[5:]} is now {t['status']}" + (f" ({t['finished_at'][:16]})" if t["finished_at"] else "")
        if row.get("task_id"):
            t = self.db.one("SELECT status FROM tasks WHERE id=?", (row["task_id"],))
            if t:
                return f"Condition no longer present; task #{row['task_id']} is {t['status']}"
        return "Condition no longer present"

    def _recipients(self, b: dict[str, Any]) -> list[tuple[str, str]]:
        if b["waiting_on_type"] == "role":
            return [("role", r) for r in b["waiting_on"].split(",") if r]
        if b["waiting_on_type"] == "infrastructure":
            return [("role", "administrator")]
        return [("role", "project_manager")] if b.get("kind") == "failed_dependency" else []

    def _notify(self, bid: int, b: dict[str, Any], level: int) -> None:
        recips = self._recipients(b)
        if level >= 1:
            recips += [("role", "project_manager")]
        if level >= 2:
            recips += [("role", "administrator")]
        title = ("Escalated: " if level else "Blocker: ") + b["description"][:200]
        for rtype, r in dict.fromkeys(recips):
            self.notifier.send(recipient_type=rtype, recipient=r, kind="blocker", title=title,
                               body=b.get("required_action", ""), project_id=b.get("project_id"),
                               link="#/blockers", dedupe_hours=12)
        self.db.execute("UPDATE blockers SET last_notified_at=? WHERE id=?", (now_iso(), bid))

    def _escalate(self, project_id: int | None) -> int:
        n = 0
        where, params = ("AND project_id=?", (project_id,)) if project_id else ("", ())
        for b in self.db.query(f"SELECT * FROM blockers WHERE status='open' {where}", params):  # nosec B608
            waited = hours_since(b["created_at"])
            level = sum(1 for h in self.escalation_hours if waited >= h)
            if level > b["escalation_level"]:
                self.db.execute("UPDATE blockers SET escalation_level=? WHERE id=?", (level, b["id"]))
                self._notify(b["id"], b, level)
                self.audit.record(actor="system", actor_type="system", action="blocker.escalate",
                                  project_id=b["project_id"], target=f"blocker:{b['id']}",
                                  details={"level": level, "waited_hours": round(waited, 1)})
                n += 1
        return n

    # --- manual blockers --------------------------------------------------------------------------
    def create_manual(self, *, project_id: int, description: str, waiting_on_type: str, waiting_on: str,
                      severity: str, user: str, agent_id: str | None = None, task_id: int | None = None,
                      required_action: str = "", tfs_id: int | None = None) -> int:
        if severity not in SEVERITIES:
            raise ValueError(f"severity must be one of {SEVERITIES}")
        if waiting_on_type not in ("role", "user", "agent", "external", "infrastructure"):
            raise ValueError("waiting_on_type must be role, user, agent, external or infrastructure")
        if not description.strip() or not waiting_on.strip():
            raise ValueError("Description and 'waiting on' are required")
        now = now_iso()
        cur = self.db.execute(
            "INSERT INTO blockers (source_key, project_id, sprint_id, task_id, agent_id, kind, waiting_on_type,"
            " waiting_on, description, severity, required_action, tfs_id, created_at, manual, created_by) VALUES"
            " (?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
            (f"manual:{now}:{user}", project_id, self._sprint(project_id), task_id, agent_id, "manual", waiting_on_type,
             waiting_on.strip(), description.strip()[:2000], severity, required_action[:1000], tfs_id, now, user))
        bid = int(cur.lastrowid)
        self.audit.record(actor=user, action="blocker.create", project_id=project_id, target=f"blocker:{bid}")
        return bid

    def resolve_manual(self, bid: int, *, user: str, evidence: str) -> None:
        b = self.db.one("SELECT * FROM blockers WHERE id=?", (bid,))
        if not b:
            raise ValueError("Blocker not found")
        if not b["manual"]:
            raise ValueError("System blockers resolve automatically when their condition is gone")
        if not evidence.strip():
            raise ValueError("Describe how it was resolved")
        self.db.execute("UPDATE blockers SET status='resolved', resolved_at=?, resolution_evidence=? WHERE id=?",
                        (now_iso(), f"{evidence.strip()[:1000]} (by {user})", bid))
        self.audit.record(actor=user, action="blocker.resolve", project_id=b["project_id"], target=f"blocker:{bid}")

    # --- queries ----------------------------------------------------------------------------------
    def list(self, project_id: int | None = None, *, status: str | None = "open") -> list[dict[str, Any]]:
        sql, params = "SELECT * FROM blockers WHERE 1=1", []
        if project_id:
            sql += " AND project_id=?"
            params.append(project_id)
        if status:
            sql += " AND status=?"
            params.append(status)
        rows = self.db.query(sql + " ORDER BY id DESC LIMIT 500", params)
        for r in rows:
            r["waiting_hours"] = round(hours_since(r["created_at"], _parse(r["resolved_at"]) if r["resolved_at"] else None), 1)
            r["agent_name"] = self.ids.name(r["agent_id"]) if r["agent_id"] else None
            r["waiting_on_name"] = self.ids.name(r["waiting_on"]) if r["waiting_on_type"] == "agent" else r["waiting_on"]
        return rows

    def chain(self, blocker_id: int) -> dict[str, Any]:
        """Follow 'waiting on task X' links to the root blocker; report cycles instead of looping."""
        b = self.db.one("SELECT * FROM blockers WHERE id=?", (blocker_id,))
        if not b:
            raise ValueError("Blocker not found")
        path, seen = [b], {b["id"]}
        cycle = False
        while path[-1]["blocking_ref"] and path[-1]["blocking_ref"].startswith("task:"):
            tid = int(path[-1]["blocking_ref"][5:])
            nxt = self.db.one("SELECT * FROM blockers WHERE task_id=? AND status='open' ORDER BY"
                              " CASE kind WHEN 'agent_dependency' THEN 1 ELSE 0 END, id LIMIT 1", (tid,))
            if not nxt:
                break
            if nxt["id"] in seen:
                cycle = True
                break
            seen.add(nxt["id"])
            path.append(nxt)
        return {"path": [{"id": p["id"], "task_id": p["task_id"], "agent_id": p["agent_id"],
                          "agent_name": self.ids.name(p["agent_id"]) if p["agent_id"] else None, "kind": p["kind"],
                          "waiting_on": p["waiting_on"], "description": p["description"]} for p in path],
                "root": {"id": path[-1]["id"], "description": path[-1]["description"],
                         "waiting_on_type": path[-1]["waiting_on_type"], "waiting_on": path[-1]["waiting_on"],
                         "required_action": path[-1]["required_action"]},
                "cycle": cycle}

    def stale(self, project_id: int, meetings: int = 3) -> list[dict[str, Any]]:
        """Blockers that stayed open across the last N meetings of the project."""
        rows = self.db.query("SELECT started_at FROM meetings WHERE project_id=? AND started_at IS NOT NULL ORDER BY id"
                             " DESC LIMIT ?", (project_id, meetings))
        if len(rows) < meetings:
            return []
        oldest = rows[-1]["started_at"]
        return [b for b in self.list(project_id) if b["created_at"] <= oldest]


def dumps_list(v: Any) -> str:
    return json.dumps(v)
