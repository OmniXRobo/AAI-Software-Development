"""Messages between the members, the project manager and the person who owns the project. Answers become decisions of the
project, so that the next member reads them and nobody asks twice."""

from __future__ import annotations

from typing import Any

from ..security.redaction import redact_text
from ..storage.db import now_iso
from . import brief, plan, tools
from .roles import OWNER, PM, TeamError
from .testing import Testing

TECHNICAL = ("api", "endpoint", "table", "column", "database", "architecture", "folder", "class", "contract", "token")


class Talk(Testing):
    def _send(self, team: dict[str, Any], sender: str, recipient: str, kind: str, body: str, team_task_id: int | None = None,
              reply_to: int | None = None) -> dict[str, Any]:
        body = redact_text(body).strip()[:4000]
        cur = self.db.execute("INSERT INTO team_messages (team_id, team_task_id, sender, recipient, kind, body, reply_to, created_at) VALUES (?,?,?,?,?,?,?,?)",
                              (team["id"], team_task_id, sender, recipient, kind, body, reply_to, now_iso()))
        mid = int(cur.lastrowid)
        self.log(team["project_id"], "team.message", f"team_message:{mid}", by=sender, to=recipient, kind=kind, text=body[:200])
        return self.db.one("SELECT * FROM team_messages WHERE id=?", (mid,))  # type: ignore[return-value]

    def agent_message(self, run: dict[str, Any], kind: str, to: str, text: str) -> dict[str, Any]:
        """A member writes. Questions go to a member who can answer, or to the person who owns the project."""
        if kind not in tools.KINDS or len(text.strip()) < 3:
            raise TeamError(f"The kind is one of {', '.join(tools.KINDS)}, and the text says what it is about.")
        with self._lock:
            team, me = self.team(run["team_id"]), self.code(run["member_id"]) or "AAI-REVIEW"
            if self.db.one("SELECT COUNT(*) AS n FROM team_messages WHERE team_task_id=? AND sender=?", (run["team_task_id"], me))["n"] >= 40:
                raise TeamError("You have written enough messages for this task. Finish it.")
            if kind == "answer":
                q = self.db.one("SELECT * FROM team_messages WHERE id=?", (run["message_id"],)) if run["message_id"] else None
                if not q or q["status"] != "open":
                    raise TeamError("There is no open question to answer in this task.")
                return self._reply(team, q, me, text)
            codes = {m["code"] for m in self.members(team["id"]) if m["status"] == "active"} - {me}
            to = to.strip().upper()
            if to not in codes and to != OWNER:
                to = self._expert(team, me, text) if kind in ("question", "blocker") else "ALL" if kind in ("interface_change", "deliverable") else PM
            m = self._send(team, me, to, kind, text, run["team_task_id"])
            if kind == "blocker":
                self._set("team_task_runs", run["id"], result={"blocker": m["id"]})
            if kind == "interface_change":
                self._interface(team, run, m)
            if to == OWNER and kind != "interface_change":
                self.tell(team, f"{me} asks you: {text[:120]}", text, page="team-messages")
            return m

    def _expert(self, team: dict[str, Any], me: str, text: str) -> str:
        """Who can answer: technical questions go to the architect, the rest to the business analyst; else to the owner."""
        words = set(text.lower().replace("/", " ").replace(".", " ").replace("?", " ").split())
        order = ("solution_architect", "business_analyst") if words & set(TECHNICAL) else ("business_analyst", "solution_architect")
        people = [m for m in self.members(team["id"]) if m["status"] == "active" and m["code"] != me]
        return next((m["code"] for base in order for m in people if m["base"] == base), OWNER)

    def _interface(self, team: dict[str, Any], run: dict[str, Any], message: dict[str, Any]) -> None:
        """A change of a contract is decided by the architect, before anybody builds on it."""
        architect = any(m["base"] == "solution_architect" and m["status"] == "active" for m in self.members(team["id"]))
        if not architect or not self.repo(team).text(team["integration_branch"], plan.CONTRACTS):
            self._set("team_messages", message["id"], recipient=OWNER)
            return self.tell(team, f"{message['sender']} wants to change an interface", message["body"], page="team-messages")
        self._set("team_messages", message["id"], status="handled", handled_at=now_iso())
        task = self.task(run["team_task_id"])
        self._store(team, [plan.Spec(f"interface:{message['id']}", "interface", "architecture", f"Decide on the interface change of {message['sender']}",
                                     "solution_architect", plan.CONTRACTS, message["body"], epic=task["epic"], module=task["module"], weight=1, priority=1,
                                     criteria=["The decision and its reason are written down"], start_condition="At once",
                                     data={"document": plan.CONTRACTS, "slug": f"interface-{message['id']}"})])
        return None

    def _reply(self, team: dict[str, Any], question: dict[str, Any], who: str, text: str) -> dict[str, Any]:
        m = self._send(team, who, question["sender"], "answer", text, question["team_task_id"], question["id"])
        self._set("team_messages", question["id"], status="answered", handled_at=now_iso())
        self._decide_and_remember(team, f"{question['sender']} asked: {question['body'][:200]}", m["body"], who)
        task = self.task(question["team_task_id"]) if question["team_task_id"] else None
        if question["kind"] == "blocker" and task and task["status"] == "blocked":
            self._send_back(task, "rework", f"You asked: {question['body']}\nAnswer of {who}: {text}\nGo on with your task.")
        return m

    def _answers(self, team: dict[str, Any]) -> None:
        """Questions to a member: it reads the project and answers. Questions to the owner wait for the owner."""
        for q in self.db.query("SELECT * FROM team_messages WHERE team_id=? AND kind IN ('question','blocker') AND status='open' AND recipient<>? ORDER BY id",
                               (team["id"], OWNER)):
            runs = self.db.query("SELECT status FROM team_task_runs WHERE message_id=?", (q["id"],))
            if any(r["status"] in ("queued", "running", "paused") for r in runs):
                continue
            who = next((m for m in self.members(team["id"]) if m["code"] == q["recipient"] and m["status"] == "active"), None)
            if len(runs) >= 2 or not who:
                self._set("team_messages", q["id"], recipient=OWNER)
                self.tell(team, f"{q['sender']} asks: {q['body'][:120]}", q["body"], page="team-messages")
            elif who["id"] in {m["id"] for m in self._free(team["id"])}:
                self._run(team, self.task(q["team_task_id"]), who, "answer", team["integration_branch"],
                          brief.answer(q, f"{who['name']} ({who['code']}), {who['role_name']}"), "code_review", message_id=q["id"])

    def _answer_ended(self, team: dict[str, Any], _task: dict[str, Any], run: dict[str, Any], agent: dict[str, Any]) -> None:
        q = self.db.one("SELECT * FROM team_messages WHERE id=?", (run["message_id"],))
        summary = str((agent["result"] or {}).get("summary") or "")
        if q and q["status"] == "open" and agent["status"] == "succeeded" and len(summary) > 20:  # it answered in its last words
            self._reply(team, q, self.code(run["member_id"]) or PM, summary)

    def owner_answer(self, message_id: int, text: str, user: Any) -> dict[str, Any]:
        """A person answers a question, also one that was put to a member."""
        self._decider(user)
        with self._lock:
            q = self.db.one("SELECT * FROM team_messages WHERE id=?", (message_id,))
            if not q or q["status"] != "open" or q["kind"] not in ("question", "blocker", "interface_change"):
                raise TeamError("This message does not wait for an answer.")
            if len(text.strip()) < 2:
                raise TeamError("Write the answer.")
            runs = [r for r in self._open_runs(q["team_id"]) if r["message_id"] == message_id]
            m = self._reply(self.team(q["team_id"]), q, user.username, text)
            self._stop_runs(runs, "cancel", user.username)
        self._wake.set()
        return m

    def note(self, team_id: int, to: str, text: str, user: Any) -> dict[str, Any]:
        """A person writes to one member, or to all: they read it with their next task."""
        self._decider(user)
        team, to = self.team(team_id), to.strip().upper() or "ALL"
        if to != "ALL" and to not in {m["code"] for m in self.members(team_id)}:
            raise TeamError("There is no such member.")
        if len(text.strip()) < 3:
            raise TeamError("Write the message.")
        return self._send(team, user.username, to, "note", text)
