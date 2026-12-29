"""Agent chat in the Development Workspace: one agent or a group, per-project conversation history.

* Questions are answered from the agent's recorded execution history (the same facts as the stand-up), with the
  evidence listed. Free-form questions go to the local model with those facts as the only context.
* Instructions ("Development Agent, stop working on the reporting module and investigate the driver eligibility
  defect") are turned into a plan by the Master Orchestrator: the local model proposes it, or a rule-based parser
  when no model is available. The plan is validated against the real tasks and agents and shown to the person; it
  is executed only when an authorised person confirms it. Pausing never cuts an agent off mid-step: the harness
  stops at the next step boundary and keeps a checkpoint; deployment and release tasks are never paused from chat.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..security.rbac import has_permission
from ..storage.db import Database, dumps, loads, now_iso

PAUSE_RX = re.compile(r"\b(stop|pause|halt|hold|put .* on hold)\b|أوقف|توقف", re.I)
WORK_RX = re.compile(r"\b(investigate|look into|work on|fix|analy[sz]e|check|implement|review)\b(.*)$|(?:تحقق|اعمل على|أصلح|حلل)(.*)$",
                     re.I)
SAFE_PAUSE_STAGES_EXCLUDED = {"deployment", "production_release"}
STOP = {"the", "a", "an", "on", "of", "and", "to", "working", "work", "module", "temporarily", "please", "for", "in"}


class ChatError(ValueError):
    pass


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[\w؀-ۿ]{3,}", s.lower()) if w not in STOP}


class AgentChat:
    def __init__(self, db: Database, *, orchestrator: Any, identities: Any, meetings: Any, gateway: Any,
                 audit: Any) -> None:
        self.db, self.orch, self.ids, self.meetings, self.gateway, self.audit = (db, orchestrator, identities,
                                                                                meetings, gateway, audit)

    # --- conversations -------------------------------------------------------------------------
    def create(self, pid: int, *, title: str, participants: list[str], actor: str) -> int:
        self.orch.project(pid)
        bad = [a for a in participants if a not in self.ids.catalog.agents]
        if bad:
            raise ChatError(f"Unknown agent(s): {', '.join(bad)}")
        now = now_iso()
        cur = self.db.execute("INSERT INTO ws_conversations (project_id, title, participants, created_by, created_at,"
                              " updated_at) VALUES (?,?,?,?,?,?)",
                              (pid, (title or "Conversation").strip()[:200], dumps(participants), actor, now, now))
        return int(cur.lastrowid)

    def conversations(self, pid: int) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM ws_conversations WHERE project_id=? ORDER BY updated_at DESC", (pid,))
        for r in rows:
            r["participants"] = loads(r["participants"], [])
        return rows

    def get(self, cid: int) -> dict[str, Any]:
        c = self.db.one("SELECT * FROM ws_conversations WHERE id=?", (cid,))
        if not c:
            raise ChatError("Conversation not found")
        c["participants"] = loads(c["participants"], [])
        c["messages"] = self.db.query("SELECT * FROM ws_messages WHERE conversation_id=? ORDER BY id", (cid,))
        for m in c["messages"]:
            m["plan"] = loads(m["plan"], None) if m["plan"] else None
            m["evidence"] = loads(m["evidence"], [])
            m["author_name"] = self.ids.name(m["author"]) if m["author_type"] == "agent" else m["author"]
        return c

    def _msg(self, cid: int, author_type: str, author: str, text: str, *, target: str = "",
             plan: dict[str, Any] | None = None, status: str = "posted", evidence: list[str] | None = None) -> int:
        cur = self.db.execute("INSERT INTO ws_messages (conversation_id, author_type, author, target, text, plan, status,"
                              " evidence, ts) VALUES (?,?,?,?,?,?,?,?,?)",
                              (cid, author_type, author, target, text[:8000], dumps(plan) if plan else None, status,
                               dumps(evidence or []), now_iso()))
        self.db.execute("UPDATE ws_conversations SET updated_at=? WHERE id=?", (now_iso(), cid))
        return int(cur.lastrowid)

    # --- posting -----------------------------------------------------------------------------------
    def post(self, cid: int, *, actor: str, text: str, target: str) -> dict[str, Any]:
        c = self.get(cid)
        text = text.strip()
        if not text:
            raise ChatError("Message is empty")
        targets = c["participants"] if target == "all" else [target]
        for a in targets:
            if a not in self.ids.catalog.agents:
                raise ChatError(f"Unknown agent '{a}'")
        if not targets:
            raise ChatError("This conversation has no agents; add one or choose an agent")
        self._msg(cid, "human", actor, text, target=target)
        lang = "ar" if re.search(r"[؀-ۿ]", text) else "en"
        if PAUSE_RX.search(text) or WORK_RX.search(text) and re.search(r"\b(instead|now|first|priority)\b|بدلاً", text, re.I):
            plan = self.plan(c["project_id"], text, targets)
            self._msg(cid, "agent", "master_orchestrator", plan["summary"], target=target, plan=plan,
                      status="proposed" if plan["steps"] else "posted")
        else:
            for a in targets:
                pseudo = {"project_id": c["project_id"], "summary": {"facts": {}}, "period_start": None,
                          "period_end": now_iso()}
                answer, ev = self.meetings._answer(pseudo, a, text, lang)
                self._msg(cid, "agent", a, answer, target=target, evidence=ev)
        return self.get(cid)

    # --- instructions -> plan --------------------------------------------------------------------
    def _open_tasks(self, pid: int, agent: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT id, title, status, stage, priority FROM tasks WHERE project_id=? AND agent_id=? AND"
                             " status IN ('running','queued','waiting_approval') ORDER BY id", (pid, agent))

    def _llm_plan(self, pid: int, text: str, targets: list[str]) -> dict[str, Any] | None:
        from ..llm.types import ChatMessage, ChatRequest
        tasks = {a: self._open_tasks(pid, a) for a in targets}
        sysmsg = ("You are the Master Orchestrator. Turn the developer's instruction into a JSON plan with keys "
                  "'summary' and 'steps'. Allowed steps: {\"action\":\"pause\",\"task_id\":N} for a task listed below; "
                  "{\"action\":\"create_task\",\"agent_id\":ID,\"title\":T,\"instructions\":I,\"priority\":1-9}. Use only "
                  "agent ids and task ids listed. If the instruction is unclear, return no steps and ask in 'summary'.\n"
                  f"AGENTS AND THEIR OPEN TASKS: {json.dumps(tasks)}")
        try:
            resp = self.gateway.chat("master_orchestrator", ChatRequest(
                [ChatMessage("system", sysmsg), ChatMessage("user", text)], json_mode=True, temperature=0.0,
                max_tokens=600))
            data = json.loads(resp.content or "{}")
            if not isinstance(data, dict) or "steps" not in data:  # not a plan: use the rule parser instead
                return None
            return {"summary": str(data.get("summary", ""))[:1000], "steps": list(data.get("steps") or []),
                    "planner": "local model"}
        except Exception:
            return None

    def _rule_plan(self, pid: int, text: str, targets: list[str]) -> dict[str, Any]:
        agent = targets[0]
        steps: list[dict[str, Any]] = []
        m = WORK_RX.search(text)
        new_work = ((m.group(2) if m and m.group(2) is not None else (m.group(4) if m else "")) or "").strip(" .")
        verb = (m.group(1) or "").lower() if m and m.group(1) else "investigate"
        stop_part = text[:m.start()] if m else text
        if PAUSE_RX.search(text):
            open_tasks = [t for t in self._open_tasks(pid, agent) if t["status"] in ("running", "queued")]
            want = _words(stop_part) - _words(self.ids.name(agent)) - {"stop", "pause", "halt", "agent", "development"}
            scored = sorted(((len(want & _words(t["title"])), t) for t in open_tasks), key=lambda x: -x[0])
            if scored and scored[0][0] > 0:
                steps.append({"action": "pause", "task_id": scored[0][1]["id"]})
            elif len([t for t in open_tasks if t["status"] == "running"]) == 1:
                steps.append({"action": "pause", "task_id": next(t["id"] for t in open_tasks if t["status"] == "running")})
        if new_work:
            title = f"{verb.capitalize()} {new_work}"[:200]
            steps.append({"action": "create_task", "agent_id": agent, "title": title, "priority": 1,
                          "instructions": f"Requested in the Development Workspace chat:\n{text}"})
        return {"summary": "", "steps": steps, "planner": "rules (no local model available)"}

    def plan(self, pid: int, text: str, targets: list[str]) -> dict[str, Any]:
        plan = self._llm_plan(pid, text, targets) or self._rule_plan(pid, text, targets)
        valid, notes = [], []
        for s in plan["steps"][:6]:
            a = s.get("action") if isinstance(s, dict) else None
            if a == "pause":
                t = self.db.one("SELECT id, project_id, title, status, stage, agent_id FROM tasks WHERE id=?",
                                (int(s.get("task_id") or 0),))
                if not t or t["project_id"] != pid:
                    notes.append(f"ignored: task {s.get('task_id')} is not in this project")
                elif t["stage"] in SAFE_PAUSE_STAGES_EXCLUDED:
                    notes.append(f"task #{t['id']} is a {t['stage']} task and is not paused from chat")
                elif t["status"] not in ("running", "queued"):
                    notes.append(f"task #{t['id']} is {t['status']}; nothing to pause")
                else:
                    valid.append({"action": "pause", "task_id": t["id"], "title": t["title"], "status": t["status"],
                                  "agent_id": t["agent_id"]})
            elif a == "create_task":
                ag = str(s.get("agent_id", ""))
                if ag not in self.ids.catalog.agents:
                    notes.append(f"ignored: unknown agent {ag}")
                    continue
                pr = min(9, max(1, int(s.get("priority") or 1)))
                valid.append({"action": "create_task", "agent_id": ag, "title": str(s.get("title", ""))[:200] or "Task",
                              "instructions": str(s.get("instructions", ""))[:8000], "priority": pr})
            else:
                notes.append(f"ignored step {a!r}")
        lines = []
        for s in valid:
            if s["action"] == "pause":
                lines.append(f"Pause task #{s['task_id']} '{s['title']}' ({s['status']}). A running agent stops at its"
                             " next safe step and keeps a checkpoint; resume it later from Agent Workflow.")
            else:
                lines.append(f"Create task for {self.ids.name(s['agent_id'])}: '{s['title']}' with priority"
                             f" {s['priority']} (1 is highest).")
        summary = plan.get("summary") or ""
        if not valid:
            summary = summary or ("I could not turn this into a safe plan. Name the task to pause and the new work, or"
                                  " use the task form.")
        text_out = (summary + "\n" if summary else "") + "\n".join(f"{i + 1}. {line}" for i, line in enumerate(lines))
        if notes:
            text_out += "\nNotes: " + "; ".join(notes)
        if valid:
            text_out += "\nConfirm to apply this plan."
        return {"summary": text_out.strip(), "steps": valid, "planner": plan.get("planner", "rules")}

    def confirm(self, message_id: int, *, actor: str, roles: list[str], accept: bool) -> dict[str, Any]:
        m = self.db.one("SELECT * FROM ws_messages WHERE id=?", (message_id,))
        if not m or m["status"] != "proposed" or "steps" not in loads(m["plan"], {}):
            raise ChatError("No pending plan in this message")
        c = self.get(m["conversation_id"])
        if not accept:
            self.db.execute("UPDATE ws_messages SET status='declined' WHERE id=?", (message_id,))
            self._msg(c["id"], "agent", "master_orchestrator", f"Plan declined by {actor}; nothing was changed.")
            return self.get(c["id"])
        plan = loads(m["plan"], {})
        for s in plan["steps"]:
            perm = "task.control" if s["action"] == "pause" else "task.create"
            if not has_permission(roles, perm):
                raise PermissionError(f"Permission '{perm}' is required for this plan")
        results = []
        for s in plan["steps"]:
            try:
                if s["action"] == "pause":
                    new = self.orch.control(s["task_id"], "pause", actor)
                    results.append(f"Task #{s['task_id']}: {new}")
                else:
                    tid = self.orch.create_task(project_id=c["project_id"], title=s["title"], agent_id=s["agent_id"],
                                                instructions=s["instructions"], priority=s["priority"],
                                                created_by=actor)
                    results.append(f"Task #{tid} created for {self.ids.name(s['agent_id'])}")
            except Exception as e:  # report what happened step by step
                results.append(f"{s['action']} failed: {e}")
        self.db.execute("UPDATE ws_messages SET status='applied' WHERE id=?", (message_id,))
        self._msg(c["id"], "agent", "master_orchestrator", "Applied: " + "; ".join(results),
                  evidence=[f"task:{n}" for n in re.findall(r"Task #(\d+)", " ".join(results))])
        self.audit.record(actor=actor, action="workspace.chat.plan", project_id=c["project_id"],
                          target=f"ws_message:{message_id}", details={"results": results})
        return self.get(c["id"])
