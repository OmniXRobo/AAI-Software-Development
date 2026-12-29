"""What a person can do with a team: pause, resume, cancel, change members and tasks, decide merges, accept risks.

Every one of these is written to the audit log with the person's name."""

from __future__ import annotations

from datetime import date
from typing import Any

from ..security.rbac import PIPELINE_DECIDERS
from ..storage.db import now_iso
from . import plan, roles
from .records import FINISHED
from .roles import TeamError
from .setup import Setup
from .talk import Talk
from .work import OPEN, WORK

KIND_OF = {"developer": "develop", "tester": "test", "qa_automation": "automation"}
AREA_OF = {"developer": "development", "tester": "testing", "qa_automation": "testing", "performance_tester": "testing", "business_analyst": "requirements",
           "solution_architect": "architecture", "ui_ux_designer": "ux", "devops_engineer": "deployment", "technical_writer": "documentation"}


class Control(Setup, Talk):
    def _done(self, team: dict[str, Any], user: Any, action: str, target: str, **details: Any) -> None:
        self.log(team["project_id"], action, target, by=user.username, **details)
        self._wake.set()

    # --- the whole team ------------------------------------------------------------
    def control(self, team_id: int, action: str, user: Any) -> dict[str, Any]:
        """pause, resume, cancel, reopen, or hand_over: a single agent goes on with the finished project, for example to deploy it."""
        self._decider(user)
        with self._lock:
            team = self.team(team_id)
            now, pid, runs = team["status"], team["project_id"], self._open_runs(team_id)
            allowed = {"pause": ("running",), "resume": ("paused",), "cancel": ("starting", "running", "paused"), "reopen": ("cancelled", "completed"), "hand_over": ("completed",)}
            if now not in allowed.get(action, ()) or action == "hand_over" and team["context"].get("handed_over"):
                raise TeamError(f"A team that is {now} cannot do this: {action}")
            if action == "pause":
                self._stop_runs(runs, "pause", user.username)
                self._set("teams", team_id, status="paused", message=f"Paused by {user.username}")
            elif action == "resume":
                held = {m["id"] for m in self.members(team_id) if m["status"] == "paused"}
                self._set("teams", team_id, status="running", message="")
                self._stop_runs([r for r in runs if r["member_id"] not in held], "resume", user.username)
            elif action == "cancel":
                self._stop_runs(runs, "cancel", user.username)
                for t in self.tasks(team_id):
                    if t["status"] not in FINISHED:
                        t["data"]["before_cancel"] = t["status"]
                        self._set("team_tasks", t["id"], data=t["data"])
                        self._status(t, "cancelled", reason=f"The team was cancelled by {user.username}", by=user.username)
                self._set("teams", team_id, status="cancelled", finished_at=now_iso(),
                          message=f"Cancelled by {user.username}. The branches and records stay; a single agent can work here now.")
                self.db.execute("UPDATE projects SET execution_mode='single' WHERE id=?", (pid,))
            elif action == "hand_over":
                self._set("teams", team_id, context={**team["context"], "handed_over": now_iso()}, message=f"Handed over by {user.username}: a single agent can work here now. The records of the team stay.")
                self.db.execute("UPDATE projects SET execution_mode='single' WHERE id=?", (pid,))
            else:
                self._reopen(team, runs, user)
            self._done(team, user, f"team.{action}", f"team:{team_id}", before=now, after=self.team(team_id)["status"])
        return self.team(team_id)

    def _reopen(self, team: dict[str, Any], runs: list[dict[str, Any]], user: Any) -> None:
        if self.begun(team["project_id"])["running"]:
            raise TeamError("A single agent works on this project now. End its delivery first.")
        if any((self.db.one("SELECT status FROM tasks WHERE id=?", (r["task_id"],)) or {}).get("status") in ("running", "cancel_requested") for r in runs):
            raise TeamError("The agents are still stopping. Try again in a moment.")
        for r in runs:
            self._set("team_task_runs", r["id"], status="cancelled", finished_at=now_iso())
        for t in self.tasks(team["id"], "AND status='cancelled'"):
            if t["data"].pop("before_cancel", None):
                self._set("team_tasks", t["id"], data=t["data"])
                self._restart(team, t, user, "The team was reopened. Go on with this task.")
        ctx = {k: v for k, v in team["context"].items() if k not in ("approval", "scanned", "untested", "asked_untested", "handed_over")}
        self._set("teams", team["id"], status="running" if team["started_at"] else "starting", message="", finished_at=None, context=ctx)
        self.db.execute("UPDATE projects SET execution_mode='team' WHERE id=?", (team["project_id"],))

    def change_settings(self, team_id: int, data: dict[str, Any], user: Any) -> dict[str, Any]:
        self._decider(user)
        team = self.team(team_id)
        new = {**team["settings"], **self._settings(data)}
        self._set("teams", team_id, settings=new)
        self._done(team, user, "team.settings", f"team:{team_id}", before=team["settings"], after=new)
        return self.team(team_id)

    def accept_untested(self, team_id: int, reason: str, user: Any) -> None:
        self._decider(user)
        team = self.team(team_id)
        if len(reason.strip()) < 10:
            raise TeamError("Write why this is acceptable (at least 10 characters).")
        with self._lock:
            team = self.team(team_id)
            team["context"]["untested"] = {"by": user.username, "at": now_iso(), "reason": reason.strip()[:1000]}
            self._keep(team)
        self._done(team, user, "team.untested_accepted", f"team:{team_id}", reason=reason[:500])

    # --- members -------------------------------------------------------------------
    def control_member(self, member_id: int, action: str, user: Any) -> dict[str, Any]:
        """pause, resume, cancel (its work goes to others) or remove one member."""
        self._decider(user)
        with self._lock:
            m = self.member(member_id)
            if not m:
                raise LookupError("There is no such member.")
            team, runs = self.team(m["team_id"]), self._open_runs(m["team_id"], member_id=member_id)
            allowed = {"pause": ("active",), "resume": ("paused", "cancelled"), "cancel": ("active", "paused"), "remove": ("active", "paused", "cancelled")}
            if m["status"] not in allowed.get(action, ()):
                raise TeamError(f"A member who is {m['status']} cannot do this: {action}")
            if action == "remove" and (why := roles.missing_roles(self.db, [x for x in self.members(m["team_id"]) if x["id"] != member_id])):
                raise TeamError(" ".join(why))
            if action in ("pause", "resume"):
                if team["status"] != "paused" or action == "pause":
                    self._stop_runs(runs, action, user.username)
            else:
                self._stop_runs(runs, "cancel", user.username, f"{m['code']} stopped working on this. Go on from what is on the branch.")
            self._set("team_members", member_id, status={"pause": "paused", "resume": "active", "cancel": "cancelled", "remove": "removed"}[action],
                      removed_at=now_iso() if action == "remove" else None)
            self._done(team, user, f"team.member_{action}", f"team_member:{member_id}", member=m["code"], before=m["status"])
        return self.member(member_id)  # type: ignore[return-value]

    def add_member(self, team_id: int, data: dict[str, Any], user: Any) -> dict[str, Any]:
        self._decider(user)
        with self._lock:
            team = self.team(team_id)
            used = {m["code"] for m in self.members(team_id, removed=True)}
            if not data.get("code"):
                prefix = roles.catalog(self.db).get(str(data.get("role")), {}).get("prefix", "X")
                data = {**data, "code": next(c for c in (f"{prefix}-{i:02d}" for i in range(1, 1000)) if c not in used)}
            m = roles.clean_members(self.db, [data])[0]
            if m["code"] in used:
                raise TeamError(f"The member ID {m['code']} is or was used in this team.")
            if len(self.members(team_id)) >= roles.MAX_MEMBERS:
                raise TeamError(f"A team has at most {roles.MAX_MEMBERS} members.")
            mid = self._insert_member(self.db, team_id, m)
            self._done(team, user, "team.member_add", f"team_member:{mid}", member=m["code"], role=m["role"])
            self._complete_roles(team)
        return self.member(mid)  # type: ignore[return-value]

    def change_member(self, member_id: int, data: dict[str, Any], user: Any) -> dict[str, Any]:
        """Name, specialization, skills, responsibilities, modules, or the role."""
        self._decider(user)
        with self._lock:
            m = self.member(member_id)
            if not m or m["status"] == "removed":
                raise LookupError("There is no such member.")
            given = {k: v for k, v in data.items() if v is not None}
            if given.get("role", m["role"]) != m["role"]:  # what was not given comes from the new role
                m = {**m, "specialization": "", "skills": [], "responsibilities": "", "old_role": m["role"]}
            new = roles.clean_members(self.db, [{**m, **given, "code": m["code"]}])[0]
            if "old_role" in m:
                if self._open_runs(m["team_id"], member_id=member_id):
                    raise TeamError("The member is working. Wait until it has finished before you change the role.")
                rest = [{**x, "role": new["role"]} if x["id"] == member_id else x for x in self.members(m["team_id"])]
                if why := roles.missing_roles(self.db, rest):
                    raise TeamError(" ".join(why))
                self.db.execute("UPDATE team_tasks SET member_id=NULL WHERE member_id=? AND status NOT IN ('completed','cancelled')", (member_id,))
            self._set("team_members", member_id, **{k: new[k] for k in ("name", "role", "specialization", "skills", "responsibilities", "modules")})
            team = self.team(m["team_id"])
            self._done(team, user, "team.member_change", f"team_member:{member_id}", member=m["code"], before=m.get("old_role", m["role"]), after=new["role"])
            self._complete_roles(team)
        return self.member(member_id)  # type: ignore[return-value]

    # --- tasks ---------------------------------------------------------------------
    def change_task(self, task_id: int, data: dict[str, Any], user: Any) -> dict[str, Any]:
        """Owner, priority or due date."""
        self._decider(user)
        with self._lock:
            t = self.task(task_id)
            team, target = self.team(t["team_id"]), f"team_task:{task_id}"
            if t["status"] in FINISHED:
                raise TeamError("This task is finished.")
            if data.get("priority") is not None and not 1 <= int(data["priority"]) <= 5:
                raise TeamError("The priority is between 1 (first) and 5.")
            due = str(data["due_at"])[:10] if data.get("due_at") else ""
            if due:
                try:
                    date.fromisoformat(due)
                except ValueError:
                    raise TeamError("The due date is a day like 2027-01-31.") from None
            if data.get("member_id") is not None and data["member_id"] != t["member_id"]:
                self._reassign(team, t, int(data["member_id"]), user)
            if data.get("priority") is not None:
                self._set("team_tasks", task_id, priority=int(data["priority"]))
                self._done(team, user, "team.priority", target, task=t["code"], before=t["priority"], after=int(data["priority"]))
            if data.get("due_at") is not None:
                self._set("team_tasks", task_id, due_at=due or None)
                self._done(team, user, "team.due", target, task=t["code"], before=t["due_at"], after=due)
        return self.task(task_id)

    def _reassign(self, team: dict[str, Any], t: dict[str, Any], member_id: int, user: Any) -> None:
        m, before = self.member(member_id), self.code(t["member_id"]) or "Nobody"
        if not m or m["team_id"] != t["team_id"] or m["status"] != "active":
            raise TeamError("Choose an active member of this team.")
        if m["base"] != t["role"]:
            raise TeamError(f"This task needs a {roles.ROLES[t['role']]['name']}. {m['code']} is a {m['role_name']}.")
        runs = [r for r in self._open_runs(t["team_id"], task_id=t["id"]) if r["kind"] in WORK]
        self._set("team_tasks", t["id"], member_id=m["id"], rounds=0)
        t.update(member_id=m["id"], rounds=0)
        self._stop_runs(runs, "cancel", user.username, f"{before} worked on this before you. Go on from what is on the branch.")
        if not runs and t["status"] == "failed":
            self._restart(team, t, user, f"{before} worked on this before you. Go on from what is on the branch.")
        self._done(team, user, "team.reassign", f"team_task:{t['id']}", task=t["code"], before=before, after=m["code"])

    def _restart(self, team: dict[str, Any], t: dict[str, Any], user: Any, note: str) -> None:
        """Begin again with new attempts, from what is on the branch."""
        self._set("team_tasks", t["id"], rounds=0, completed_at=None)
        t.update(rounds=0, completed_at=None)
        self.db.execute("UPDATE team_messages SET status='handled', handled_at=? WHERE team_task_id=? AND kind='blocker' AND status='open'", (now_iso(), t["id"]))
        repo, merge = self.repo(team), self.merge_of(t["id"])
        if not t["branch"] or not repo.exists(t["branch"]):
            return self._status(t, "backlog", by=user.username)
        if merge and merge["status"] == "needs_checks":  # only the PC was not ready
            self._set("team_merges", merge["id"], status="open", updated_at=now_iso())
            return self._status(t, "pending_review", by=user.username, review_status="checks")
        before = (t["data"].get("next") or {}).get("note") or t["blocked_reason"] or ""
        self._send_back(t, "resolve" if repo.merging(repo.open(t["branch"])) else "rework", "\n".join(x for x in (note, before) if x), by=user.username)
        return None

    def control_task(self, task_id: int, action: str, user: Any, note: str = "") -> dict[str, Any]:
        """retry (with a note) or cancel one task."""
        self._decider(user)
        with self._lock:
            t = self.task(task_id)
            team, runs = self.team(t["team_id"]), self._open_runs(t["team_id"], task_id=task_id)
            if action == "retry" and t["status"] in ("failed", "blocked", "cancelled"):
                if runs:
                    raise TeamError("The agent of this task is still stopping. Try again in a moment.")
                merge = self.merge_of(task_id)
                if merge and merge["status"] in ("waiting_defects", "needs_person"):
                    raise TeamError("This task waits for a decision on the Defects or Code integration page.")
                self._restart(team, t, user, note or "Go on with this task.")
            elif action == "cancel" and t["status"] not in FINISHED:
                self._cancel_task(t, runs, user, note)
            else:
                raise TeamError(f"A task that is {t['status'].replace('_', ' ')} cannot do this: {action}")
            self._done(team, user, f"team.task_{action}", f"team_task:{task_id}", task=t["code"], note=note[:300])
        return self.task(task_id)

    def _cancel_task(self, t: dict[str, Any], runs: list[dict[str, Any]], user: Any, note: str) -> None:
        self._stop_runs(runs, "cancel", user.username)
        merge = self.merge_of(t["id"])
        if merge and merge["status"] not in ("merged", "closed"):
            self._set("team_merges", merge["id"], status="closed", updated_at=now_iso())
        self._status(t, "cancelled", reason=f"Cancelled by {user.username}. {note}".strip(), by=user.username, completed_at=now_iso())

    def add_task(self, team_id: int, data: dict[str, Any], user: Any, *, parent: dict[str, Any] | None = None) -> dict[str, Any]:
        """A task a person adds: work for a developer, a tester, or a document of another role."""
        self._decider(user)
        parent = parent or {}
        with self._lock:
            team = self.team(team_id)
            title = " ".join(str(data.get("title") or "").split())
            base = roles.catalog(self.db).get(str(data.get("role") or "developer"), {}).get("base")
            if len(title) < 5 or not base:
                raise TeamError("Give the task a title (at least 5 characters) and a role of the team.")
            if team["status"] not in ("running", "paused"):
                raise TeamError("The team is not working. Start it first.")
            if not any(m["base"] == base for m in self.members(team_id)):
                raise TeamError(f"The team has no {roles.ROLES[base]['name']}.")
            have = {t["id"]: t for t in self.tasks(team_id)}
            deps = [int(x) for x in data.get("depends_on") or []]
            if any(d not in have for d in deps):
                raise TeamError("A task it depends on is not in this team.")
            m = self.member(int(data["member_id"])) if data.get("member_id") else None
            if data.get("member_id") and (not m or m["team_id"] != team_id or m["base"] != base):
                raise TeamError("The member does not have this role.")
            n, kind = len(have) + 1, KIND_OF.get(base, "document")
            slug = f"{plan.slug(title, 26)}-{n}"
            doc = f"docs/team/{slug}.md"
            tid = self._store(team, [plan.Spec(
                f"own:{slug}", kind, parent.get("area") or AREA_OF[base], title[:300], base,
                str(data.get("deliverable") or ("Source code with unit tests" if kind == "develop" else "Tests and a result" if kind in KIND_OF.values() else doc)),
                str(data.get("description") or title)[:8000], epic=str(data.get("epic") or parent.get("epic") or ""),
                module=str(data.get("module") or parent.get("module") or ""), skill=parent.get("skill", ""), weight=max(1, min(8, int(data.get("weight") or 2))),
                priority=max(1, min(5, int(data.get("priority") or 3))), criteria=roles.texts(data.get("criteria")) or parent.get("criteria", []),
                stories=parent.get("stories", []), deps=[have[d]["data"]["ref"] for d in deps], member=m["code"] if m else "",
                start_condition="The tasks it depends on are finished" if deps else "At once",
                data={"slug": slug, **({"document": doc, "topic": "own"} if kind == "document" else {})})], by=user.username)[0]
            if parent:
                self._set("team_tasks", tid, parent_id=parent["id"])
            self._wake.set()
        return self.task(tid)

    def split_task(self, task_id: int, parts: list[dict[str, Any]], user: Any) -> list[dict[str, Any]]:
        """Replace a task that is not accepted yet by smaller ones. What waited for it waits for all of them."""
        self._decider(user)
        with self._lock:
            t = self.task(task_id)
            if t["kind"] not in ("develop", "test", "automation") or t["status"] in FINISHED | {"pending_review", "approved"}:
                raise TeamError("Only development and test tasks that are not finished or in review can be split.")
            if not 2 <= len(parts) <= 10 or any(len(str(p.get("title") or "").strip()) < 5 for p in parts):
                raise TeamError("Split a task into 2 to 10 parts, each with a title of at least 5 characters.")
            before = self.deps(t["team_id"]).get(task_id, [])
            made = [self.add_task(t["team_id"], {**p, "role": t["role"], "depends_on": before, "priority": t["priority"]}, user, parent=t) for p in parts]
            for r in self.db.query("SELECT task_id FROM team_task_deps WHERE depends_on=?", (task_id,)):
                for m in made:
                    self.db.execute("INSERT INTO team_task_deps (task_id, depends_on) VALUES (?,?) ON CONFLICT DO NOTHING", (r["task_id"], m["id"]))
            self.control_task(task_id, "cancel", user, "Split into " + ", ".join(m["code"] for m in made))
        return made

    # --- merges and defects ----------------------------------------------------------
    def decide_merge(self, merge_id: int, decision: str, comment: str, user: Any) -> dict[str, Any]:
        """A person reviews a merge request instead of the member."""
        if not set(user.roles) & (PIPELINE_DECIDERS | {"developer"}):
            raise PermissionError("Only technical leads, developers or project managers can review a merge.")
        if decision not in ("approve", "changes") or decision == "changes" and len(comment.strip()) < 5:
            raise TeamError("Approve it, or ask for changes and say what must change.")
        with self._lock:
            m = self.merge(merge_id)
            team, t = self.team(m["team_id"]), self.task(m["team_task_id"])
            if t["data"].get("gate") or m["status"] == "waiting_approval":
                raise TeamError("This one is approved on the Approvals page.")
            if m["status"] not in ("review", "needs_person"):
                raise TeamError(f"A merge request that is {m['status'].replace('_', ' ')} cannot be reviewed.")
            runs = self.db.query(f"SELECT * FROM team_task_runs WHERE merge_id=? AND kind='review' AND status IN {OPEN}", (merge_id,))  # nosec B608 - fixed text
            if t["status"] == "blocked":
                self._status(t, "pending_review", by=user.username)
            self._decide(team, t, m, decision, comment, user.username)
            self._stop_runs(runs, "cancel", user.username)
            self._wake.set()
        return self.merge(merge_id)

    def accept_risk(self, defect_id: int, reason: str, user: Any) -> dict[str, Any]:
        """A person accepts a defect as a documented risk: it no longer blocks the completion."""
        self._decider(user)
        with self._lock:
            d = self.defects.get(defect_id)
            team = self.of_project(d["project_id"])
            if not team or len(reason.strip()) < 10:
                raise TeamError("Write why the risk is acceptable (at least 10 characters).")
            if d["status"] in ("closed", "rejected") or d["accepted_at"]:
                raise TeamError("This defect is already settled.")
            self._set("defects", defect_id, status="open", accepted_by=user.username, accepted_reason=reason.strip()[:2000], accepted_at=now_iso())
            self._end_correction(team, defect_id, user, "The risk was accepted")
            source = self.task(d["team_task_id"]) if d["team_task_id"] else None
            if source and source["status"] == "blocked" and not self._defects_of(source["id"]):
                if d["source"] == "test":  # its tests fail, so they stay on their branch
                    self._set("team_merges", self.merge_of(source["id"])["id"], status="closed", updated_at=now_iso())  # type: ignore[index]
                    self._status(source, "completed", completed_at=now_iso(), review_status="risk accepted", by=user.username)
                else:
                    self._test_again(source, "checks")
            self._done(team, user, "team.risk_accepted", f"defect:{defect_id}", severity=d["severity"], title=d["title"], reason=reason[:500])
        return self.defects.get(defect_id)

    def _end_correction(self, team: dict[str, Any], defect_id: int, user: Any, why: str) -> None:
        for t in self.tasks(team["id"], "AND defect_id=? AND status NOT IN ('completed','cancelled')", (defect_id,)):
            self._cancel_task(t, self._open_runs(team["id"], task_id=t["id"]), user, why)

    def person_defect(self, defect_id: int, status: str, note: str, user: Any) -> dict[str, Any]:
        """A person verifies, closes, rejects or reopens a defect of a team project."""
        with self._lock:
            d = self.defects.get(defect_id)
            team = self.of_project(d["project_id"])
            if team and d["status"] == "in_progress" and status in ("rejected", "open"):
                if status == "rejected" and len(note.strip()) < 10:
                    raise TeamError("Give the reason for rejecting (at least 10 characters)")
                self._end_correction(team, defect_id, user, "A person decided about the defect")
                self._set("defects", defect_id, status="open")
                if status == "open":
                    self._done(team, user, "team.defect", f"defect:{defect_id}", before="in_progress", after="open", title=d["title"], note=note[:400])
                    return self.defects.get(defect_id)
            out = self.defects.set_status(defect_id, status, user.username, note)
            source = self.task(d["team_task_id"]) if team and d["team_task_id"] else None
            if source and source["status"] == "blocked" and status in ("rejected", "closed", "verified") and not self._defects_of(source["id"]):
                if status == "rejected" and d["source"] == "test":
                    source["data"].update(asked=False, disputes=0)
                    self._set("team_tasks", source["id"], data=source["data"], rounds=0)
                    source["rounds"] = 0
                    self._attempt_failed(team, source, f"{user.username} decided that this is no defect: {note}. Correct the test.")
                else:
                    self._test_again(source, "checks")
            self._wake.set()
        return out
