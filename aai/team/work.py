"""Who works on what: start the runs of the agents, limit what each one may touch, and take over what they made."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .. import kits, starters
from ..orchestrator.engine import FINAL, OrchestratorError
from ..pipeline.artifacts import ARTIFACTS
from ..pipeline.recovery import attempt_history, recovery_brief
from ..security.redaction import redact_text
from ..storage.db import loads, now_iso
from . import brief, plan, roles, tools
from .records import FINISHED, REVIEWER, Records
from .repo import RepoError, TeamRepo
from .roles import PM

WORK = ("work", "rework", "resolve")
TITLES = {"rework": "Correct: ", "resolve": "Resolve conflict: ", "review": "Review: ", "answer": "Answer a question: ", "retest": "Retest: "}
OPEN = "('queued','running','paused')"
AGENTS = {"requirements": "business_requirements", "stories": "business_requirements", "ux": "ui_ux_design", "test_design": "test_case_generation",
          "manual": "documentation", "interface": "enterprise_architecture", "database": "database_development"}
BRANCHES = {"fix": "fix", "test": "test", "automation": "test", "foundation": "feature", "database": "feature", "develop": "feature", "devops": "feature"}


class Work(Records):
    technology: Callable[[int], dict[str, Any]]
    _send: Callable[..., dict[str, Any]]
    _review_ended: Callable[..., None]
    _answer_ended: Callable[..., None]
    _retest_ended: Callable[..., None]
    _disputed: Callable[..., None]
    _defects_of: Callable[..., list[dict[str, Any]]]

    # --- runs ----------------------------------------------------------------------
    def _open_runs(self, team_id: int, *, member_id: int | None = None, task_id: int | None = None) -> list[dict[str, Any]]:
        rows = self.db.query(f"SELECT * FROM team_task_runs WHERE team_id=? AND status IN {OPEN} ORDER BY id", (team_id,))  # nosec B608 - fixed text
        return [r for r in rows if member_id in (None, r["member_id"]) and task_id in (None, r["team_task_id"])]

    def _free(self, team_id: int) -> list[dict[str, Any]]:
        busy = {r["member_id"] for r in self._open_runs(team_id)}
        return [m for m in self.members(team_id) if m["status"] == "active" and m["id"] not in busy]

    def _run(self, team: dict[str, Any], task: dict[str, Any], member: dict[str, Any] | None, kind: str, branch: str, text: str, agent: str, *,
             verify: list[list[str]] | None = None, merge_id: int | None = None, message_id: int | None = None) -> int:
        """One run of an agent for a member. The run is stored first: a worker that takes the task at once finds it."""
        cur = self.db.execute("INSERT INTO team_task_runs (team_id, team_task_id, member_id, kind, merge_id, message_id, created_at) VALUES"
                              " (?,?,?,?,?,?,?)", (team["id"], task["id"], member["id"] if member else None, kind, merge_id, message_id, now_iso()))
        rid, who = int(cur.lastrowid), member["code"] if member else REVIEWER
        tid = self.orch.create_task(project_id=team["project_id"], title=f"[{who}] {task['code']} {TITLES.get(kind, '')}{task['title']}"[:300],
                                    agent_id=agent, instructions=text, verify_commands=verify or [], created_by=f"team:{team['id']}",
                                    requires_approval=False, max_attempts=1, priority=max(1, task["priority"] - (kind != "work")),
                                    worktree=f"{branch}#{rid}")
        self._set("team_task_runs", rid, task_id=tid)
        if member:
            self._set("team_members", member["id"], last_activity_at=now_iso())
        self.log(team["project_id"], "team.assign", f"team_task:{task['id']}", task=task["code"], title=task["title"], member=who, work=kind,
                 branch=branch, agent_task=tid)
        return rid

    def _stop_runs(self, runs: list[dict[str, Any]], action: str, by: str, note: str = "") -> None:
        """pause, resume or cancel the agents behind these runs. ``note``: the task goes on with somebody else, who reads it.
        A cancelled run ends in ``_sync_runs``, when its agent has really stopped: nobody else enters its folder before."""
        for r in runs:
            if note:
                self._set("team_task_runs", r["id"], result={"handed_over": note})
            if not r["task_id"]:
                continue
            try:
                if action == "resume":
                    self.orch.resume_paused(r["task_id"], by)
                else:
                    self.orch.control(r["task_id"], action, by)
            except OrchestratorError:
                if action == "pause":
                    self.orch.keep_paused(r["task_id"])

    def _run_of(self, agent_task: int) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM team_task_runs WHERE task_id=?", (agent_task,))

    def _role(self, member: dict[str, Any] | None) -> dict[str, Any]:
        return roles.ROLES[member["base"]] if member else roles.ROLES["developer"]

    def _locked(self, team: dict[str, Any], task: dict[str, Any]) -> set[str]:
        """The files of the testers: developers do not change them."""
        if task["kind"] not in plan.CODE_KINDS:
            return set()
        return set(team["context"].get("tester_files") or []) | set(task["data"].get("locked") or [])

    def profile(self, agent_task: dict[str, Any]) -> dict[str, Any]:
        """The folder, tools and limits of an agent task that belongs to a team; asked by the orchestrator."""
        branch, _, rid = str(agent_task["worktree"]).rpartition("#")
        run = self.db.one("SELECT * FROM team_task_runs WHERE id=?", (int(rid) if rid.isdigit() else 0,))
        if not run:
            return {}
        team, task, member = self.team(run["team_id"]), self.task(run["team_task_id"]), self.member(run["member_id"])
        reading, repo = run["kind"] not in WORK, self.repo(team)
        folder = repo.snapshot(rid, branch) if reading else repo.open(branch)
        extra = set(tools.NAMES) | ({"team_review"} if run["kind"] in ("review", "retest") else set())
        artifact, doc = task["data"].get("artifact"), task["data"].get("document")
        may: set[str] = {"review_report"} if reading else {artifact} if artifact else set()
        if not reading:
            may |= {"ui_ux_design": {"mockup"}, "user_manual": {"user_manual_ar"}}.get(artifact or "", set())
            if task["kind"] in plan.CODE_KINDS:
                may = {"dev_plan", "run_config", "access_matrix"}
            if doc:
                extra.add("team_document")
        member_code = member["code"] if member else ""
        inbox = self.db.query("SELECT * FROM team_messages WHERE team_id=? AND recipient IN (?, 'ALL') AND kind NOT IN ('question','blocker')"
                              " AND status='open' ORDER BY id", (team["id"], member_code))
        for m in inbox:
            if m["recipient"] != "ALL":
                self._set("team_messages", m["id"], status="delivered", handled_at=now_iso())
        decisions = self.db.query("SELECT title, body FROM decisions WHERE project_id=? ORDER BY id DESC LIMIT 8", (team["project_id"],))[::-1]
        return {"workspace": folder, "tools": extra,
                "without": {"security_scan", "delegate"} | ({"write_file", "edit_file", "delete_file"} if reading else set()),
                "guard": _only_reads if reading else brief.writable(self._role(member)["writes"], task=task, locked=self._locked(team, task)),
                "services": {"team": {"engine": self, "run": run, "document": None if reading else doc}, "allowed_artifacts": may},
                "context": brief.context(folder, decisions, inbox, "" if reading else self.board_text(team["id"], limit=14))}

    def _finish_check(self, agent_task: int) -> str | None:
        """Asked when an agent calls finish: is the document there and complete, or the verdict given?"""
        run = self._run_of(agent_task)
        if not run:
            return None
        if run["kind"] in ("review", "retest"):
            return None if loads(run["result"], {}).get("verdict") else "You have not given your verdict. Call team_review."
        if run["kind"] == "answer":
            q = self.db.one("SELECT status FROM team_messages WHERE id=?", (run["message_id"],))
            return "You have not sent the answer. Call team_message with kind 'answer'." if q and q["status"] == "open" else None
        if loads(run["result"], {}).get("blocker"):
            return None
        return self._work_problem(self.team(run["team_id"]), self.task(run["team_task_id"]))

    def _sync_runs(self, team: dict[str, Any]) -> None:
        for run in self._open_runs(team["id"]):
            agent = self.db.one("SELECT id, status FROM tasks WHERE id=?", (run["task_id"],)) if run["task_id"] else None
            if agent is None:  # AAI stopped between the two records
                self._set("team_task_runs", run["id"], status="cancelled", finished_at=now_iso())
                continue
            task = self.task(run["team_task_id"])
            if agent["status"] not in FINAL:
                state = {"queued": "queued", "paused": "paused", "pause_requested": "paused"}.get(agent["status"], "running")
                if run["status"] != state:
                    self._set("team_task_runs", run["id"], status=state)
                if state == "running":
                    if run["kind"] in WORK and task["status"] == "assigned":
                        self._status(task, "in_progress", by=self.code(run["member_id"]) or PM, started_at=task["started_at"] or now_iso())
                    last = self.db.one("SELECT ts FROM task_events WHERE task_id=? ORDER BY id DESC LIMIT 1", (agent["id"],))
                    if last and run["member_id"]:
                        self._set("team_members", run["member_id"], last_activity_at=last["ts"])
                continue
            self._set("team_task_runs", run["id"], status=agent["status"], finished_at=now_iso())
            if run["kind"] not in WORK:
                self.repo(team).drop(str(run["id"]))
            if task["status"] in FINISHED and run["kind"] in (*WORK, "review"):
                continue
            {"review": self._review_ended, "answer": self._answer_ended, "retest": self._retest_ended}.get(run["kind"], self._work_ended)(
                team, task, self.db.one("SELECT * FROM team_task_runs WHERE id=?", (run["id"],)), self.orch.task(agent["id"]))

    # --- the end of a piece of work ---------------------------------------------------
    def _work_ended(self, team: dict[str, Any], task: dict[str, Any], run: dict[str, Any], agent: dict[str, Any]) -> None:
        member = self.member(run["member_id"])
        who = member["code"] if member else PM
        if agent["status"] == "cancelled":
            if note := loads(run["result"], {}).get("handed_over"):  # a person gave the task to somebody else, or stopped the member
                return self._send_back(task, "rework" if task["branch"] and repo_has_work(self.repo(team), task, team) else "work", note)
            return self._status(task, "blocked", reason="The agent's task was cancelled by a person. Retry it, or give it to another member.", by=who)
        if agent["status"] == "blocked":
            self.tell(team, f"{task['code']} waits: a tool is missing on this PC", agent["error"] or "")
            return self._status(task, "blocked", reason=(agent["error"] or "The agent could not start.")[:1500], by=who)
        if asked := loads(run["result"], {}).get("blocker"):
            m = self.db.one("SELECT * FROM team_messages WHERE id=?", (asked,))
            if m["status"] == "open":
                return self._status(task, "blocked", reason=f"Waits for an answer of {m['recipient']}: {m['body'][:300]}", by=who)
            answer = self.db.one("SELECT body FROM team_messages WHERE reply_to=? ORDER BY id DESC LIMIT 1", (asked,))
            return self._send_back(task, "rework", f"You asked: {m['body']}\nAnswer: {(answer or {}).get('body', '')}\nGo on with your task.")
        repo = self.repo(team)
        folder = repo.open(task["branch"])
        if agent["status"] != "succeeded":
            return self._attempt_failed(team, task, agent["error"] or "The agent did not finish its work.", "resolve" if repo.merging(folder) else "rework")
        if problem := self._work_problem(team, task):
            return self._attempt_failed(team, task, problem)
        if repo.merging(folder) and (left := repo.marked(task["branch"], (self.merge_of(task["id"]) or {}).get("conflicts") or [])):
            return self._attempt_failed(team, task, f"Conflict markers are still in: {', '.join(left)}.", "resolve")
        self._commit(team, task, repo, member, who, agent)
        dispute = self.db.one("SELECT * FROM team_messages WHERE team_task_id=? AND kind='dispute' AND status='open' ORDER BY id DESC LIMIT 1", (task["id"],))
        if dispute and task["kind"] == "fix":
            return self._disputed(team, task, dispute)
        if not repo.changed(team["integration_branch"], task["branch"]):
            self._link_defects(task)
            if task["kind"] not in plan.TEST_KINDS or not self._defects_of(task["id"]):  # defects without a new test are a result too
                return self._attempt_failed(team, task, "Nothing was changed in the project. The task needs the files named in it.")
        self._set("team_tasks", task["id"], worked_at=now_iso())
        merge, now = self.merge_of(task["id"]), now_iso()
        if merge and merge["status"] not in ("merged", "closed"):
            self._set("team_merges", merge["id"], status="open", member_id=run["member_id"], verdict="", review_notes="", updated_at=now)
        else:
            cur = self.db.execute("INSERT INTO team_merges (team_id, team_task_id, member_id, source, target, status, created_at, updated_at)"
                                  " VALUES (?,?,?,?,?,?,?,?)", (team["id"], task["id"], run["member_id"], task["branch"], team["integration_branch"],
                                                                "open", now, now))
            self.log(team["project_id"], "team.merge_request", f"team_merge:{cur.lastrowid}", by=who, task=task["code"], title=task["title"],
                     branch=task["branch"], target_branch=team["integration_branch"])
        self._status(task, "pending_review", by=who, review_status="checks")
        return None

    def _commit(self, team: dict[str, Any], task: dict[str, Any], repo: TeamRepo, member: dict[str, Any] | None, who: str, agent: dict[str, Any]) -> None:
        """AAI commits, under the member's name, only the files this member may change."""
        summary = redact_text(str((agent["result"] or {}).get("summary") or "")).strip()[:1500]
        guard = brief.writable(self._role(member)["writes"], task=task, locked=self._locked(team, task))
        sha, back = repo.commit(task["branch"], f"{task['code']} {task['title']}\n\n{summary}\n\nMember: {who}\nAgent task: #{agent['id']}", who,
                                allowed=lambda p: guard(p) is None, platform=(brief.PLAN_FILE,))
        if back:
            self.log(team["project_id"], "team.scope", f"team_task:{task['id']}", by=who, result="refused", task=task["code"], files=back[:30])
            self._send(team, PM, who, "note", f"These files are not yours to change, so they were put back: {', '.join(back[:20])}", task["id"])
        if sha:
            self.log(team["project_id"], "team.commit", f"team_task:{task['id']}", by=who, task=task["code"], branch=task["branch"], commit=sha[:12])

    def _link_defects(self, task: dict[str, Any]) -> None:
        """The defects a tester logged in the runs of this task belong to it."""
        for d in self.db.query("SELECT d.id, r.member_id FROM defects d JOIN team_task_runs r ON r.task_id=d.task_id WHERE r.team_task_id=? AND"
                               " d.team_task_id IS NULL", (task["id"],)):
            self._set("defects", d["id"], team_task_id=task["id"], reporter_id=d["member_id"], story_id=", ".join(task["stories"][:5]) or None)

    def _attempt_failed(self, team: dict[str, Any], task: dict[str, Any], why: str, kind: str = "rework") -> None:
        """Another attempt with the reason, until the attempts are used up. Then a person decides; other work goes on."""
        task["rounds"] += 1
        self._set("team_tasks", task["id"], rounds=task["rounds"])
        merge = self.merge_of(task["id"])
        if merge and merge["status"] not in ("merged", "closed"):
            self._set("team_merges", merge["id"], status="conflict" if kind == "resolve" else "changes_requested", updated_at=now_iso())
        if task["rounds"] < team["settings"]["max_rounds"]:
            return self._send_back(task, kind, why)
        task["data"]["next"] = {"kind": kind, "note": redact_text(why)[:8000]}  # for the person who retries it
        self._set("team_tasks", task["id"], data=task["data"])
        other = next((m["code"] for m in self.members(team["id"]) if m["id"] != task["member_id"] and m["status"] == "active" and plan.fits(
            m, role=task["role"], skill_=task["skill"])), None)
        advice = f"give it to {other}" if other else "split it into smaller tasks"
        self._status(task, "failed", reason=f"{redact_text(why)[:1200]}\nStopped after {task['rounds']} attempts. Suggestion: {advice}, or retry it with a note.")
        self.tell(team, f"{task['code']} {task['title']}: {self.code(task['member_id']) or 'nobody'} could not finish it", task["blocked_reason"], page="team-board")
        return None

    def _send_back(self, task: dict[str, Any], kind: str, why: str, by: str = PM) -> None:
        task["data"]["next"] = {"kind": kind, "note": redact_text(why)[:8000]}
        self._set("team_tasks", task["id"], data=task["data"])
        self._status(task, "changes_requested", review_status="changes requested", by=by)

    # --- giving out work --------------------------------------------------------------
    def _ready(self, team: dict[str, Any]) -> None:
        state, deps = {t["id"]: t for t in self.tasks(team["id"])}, self.deps(team["id"])
        for t in state.values():
            if t["status"] == "backlog" and all(state[d]["status"] in FINISHED for d in deps.get(t["id"], [])):
                self._status(t, "ready")
            if t["kind"] == "performance" and t["status"] in ("ready", "blocked") and not t["worked_at"]:
                ok, _missing = self.orch.catalog.availability("performance_load_testing")
                reason = "Speed is measured on a test server only. Add a connection of the kind deploy_target for test, or cancel this task."
                if not ok:
                    self._status(t, "blocked", reason=reason)
                elif t["blocked_reason"] == reason:
                    self._status(t, "ready")

    def _owner(self, team: dict[str, Any], task: dict[str, Any], free: list[dict[str, Any]]) -> dict[str, Any] | None:
        """The member who starts this task now, or None when it must wait."""
        if mine := next((m for m in free if m["id"] == task["member_id"]), None):
            return mine
        current = self.member(task["member_id"])
        gone = current is None or current["status"] in ("cancelled", "removed")
        if not gone and (task["status"] == "changes_requested" or not team["settings"]["rebalance"]):
            return None  # its author corrects it
        able = [m for m in free if plan.fits(m, role=task["role"], skill_=task["skill"])]
        if gone:
            able = able or [m for m in free if m["base"] == task["role"]]
        else:  # only members who have nothing of their own to start take over from a busy or paused one
            waiting = {t["member_id"] for t in self.tasks(team["id"], "AND status IN ('ready','changes_requested')")}
            able = [m for m in able if m["id"] not in waiting]
        if not able:
            return None
        spec = plan.Spec("", task["kind"], task["area"], task["title"], task["role"], "", epic=task["epic"], module=task["module"], skill=task["skill"],
                         data=task["data"])
        load = self._load(team["id"])
        failed = {r["member_id"]: r["n"] for r in self.db.query("SELECT member_id, COUNT(*) AS n FROM team_task_runs WHERE team_id=? AND status='failed'"
                                                                " GROUP BY member_id", (team["id"],))}
        best = min(able, key=lambda m: plan.score(m, spec, load.get(m["code"], 0), failed.get(m["id"], 0)))
        why = "it had no owner" if current is None else f"{current['code']} is {'busy' if current['status'] == 'active' else current['status']}"
        self.log(team["project_id"], "team.reassign", f"team_task:{task['id']}", task=task["code"], before=current["code"] if current else None,
                 after=best["code"], reason=why)
        self._set("team_tasks", task["id"], member_id=best["id"])
        task["member_id"] = best["id"]
        return best

    def _dispatch(self, team: dict[str, Any]) -> None:
        """Start work: corrections first, then ready tasks by priority; one task at a time for each member."""
        for task in sorted(self.tasks(team["id"], "AND status IN ('ready','changes_requested')"),
                           key=lambda t: (t["status"] != "changes_requested", t["kind"] != "fix", t["priority"], t["id"])):
            free = self._free(team["id"])
            if not free:
                return
            if member := self._owner(team, task, free):
                try:
                    self._begin_work(team, task, member)
                except (RepoError, OSError) as e:
                    self._status(task, "blocked", reason=f"The branch of this task could not be made ready: {e}")
                    self.tell(team, f"{task['code']}: the branch could not be made ready", str(e))

    def _agent_for(self, task: dict[str, Any], member: dict[str, Any], tech: dict[str, Any]) -> str:
        if task["kind"] == "document" and task["area"] == "architecture":
            return "enterprise_architecture"
        if task["kind"] == "develop" and task["skill"] == "frontend" and tech["id"] != "java":
            return "frontend_development"
        if task["kind"] == "automation" and self.orch.catalog.availability("playwright_automation")[0]:
            return "playwright_automation"
        return AGENTS.get(task["kind"]) or roles.ROLES[member["base"]]["agent"]

    def _begin_work(self, team: dict[str, Any], task: dict[str, Any], member: dict[str, Any]) -> None:
        repo, pid, main = self.repo(team), team["project_id"], team["integration_branch"]
        data = task["data"]
        if not task["branch"]:
            name = plan.slug(str(data.get("slug") or data.get("ref") or task["title"]), 30)
            task["branch"] = f"{BRANCHES.get(task['kind'], 'docs')}/{task['code'].lower()}-{name}"
            self._set("team_tasks", task["id"], branch=task["branch"])
        fresh = not repo.exists(task["branch"])
        folder, tech = repo.open(task["branch"], main), self.technology(pid)
        nxt = data.pop("next", None) or {"kind": "work", "note": ""}
        if fresh:
            self.log(pid, "team.branch", f"team_task:{task['id']}", by=member["code"], task=task["code"], branch=task["branch"])
            if (tests := data.get("tests_from")) and repo.exists(tests):  # the failing tests come along, so the developer sees them fail
                repo.bring_in(task["branch"], tests, PM)
                data["locked"] = repo.changed(main, tests)
            if task["kind"] == "foundation":
                self._starter(team, task, repo, folder, tech)
        elif not repo.merging(folder) and not repo.dirty(folder) and repo.contains(main, task["branch"]):
            repo.bring_in(task["branch"], main, member["code"])  # nothing of its own yet: start from the newest
        self._set("team_tasks", task["id"], data=data)
        role, agent = roles.catalog(self.db)[member["role"]], self._agent_for(task, member, tech)
        text = brief.instructions(task, member, role, request=team["request"], tech=tech, ws=folder, note=nxt["note"], kind=nxt["kind"])
        if task["kind"] in plan.CODE_KINDS and task["rounds"] >= 2:
            agent = "technical_recovery"  # another strategy, with the facts of the attempts before
            before = [r["task_id"] for r in self.db.query("SELECT task_id FROM team_task_runs WHERE team_task_id=? AND kind IN ('work','rework','resolve')"
                                                          " AND task_id IS NOT NULL ORDER BY id DESC LIMIT 3", (task["id"],))][::-1]
            text += "\n\n" + recovery_brief([attempt_history(self.orch.events(x), self.orch.task(x)) for x in before],
                                            f"{task['code']} is still not accepted", nxt["note"][:1500])
        self._run(team, task, member, nxt["kind"], task["branch"], text, agent, verify=self._verify(team, task) if task["kind"] not in plan.TEST_KINDS else [])
        self._status(task, "assigned", review_status="")
        self.tell(team, f"{task['code']} {task['title']} is assigned to {member['code']}", important=False)

    def _verify(self, team: dict[str, Any], task: dict[str, Any]) -> list[list[str]]:
        """The build and tests that must pass for this task; nothing for a document."""
        return self.technology(team["project_id"])["verify"] if task["kind"] in plan.CODE_KINDS | plan.TEST_KINDS | {"devops"} else []

    def _starter(self, team: dict[str, Any], task: dict[str, Any], repo: TeamRepo, folder: Path, tech: dict[str, Any]) -> None:
        """What AAI gives every new application: a small working one for the language, or the build file for Java."""
        made = starters.install(folder, tech["id"]) if starters.fits(tech) else []
        if tech["id"] == "java":
            from ..harness import maven_pom
            made = ["pom.xml"] if maven_pom.scaffold(folder, self.orch.project(team["project_id"])["name"]) else []
        kits.install(folder, tech["id"])
        if repo.dirty(folder):
            sha, _back = repo.commit(task["branch"], "Starting point of the application, from AAI", PM)
            self.log(team["project_id"], "team.commit", f"team_task:{task['id']}", task=task["code"], branch=task["branch"], commit=(sha or "")[:12], files=len(made))


def repo_has_work(repo: TeamRepo, task: dict[str, Any], team: dict[str, Any]) -> bool:
    return repo.exists(task["branch"]) and (repo.dirty(repo.open(task["branch"])) or bool(repo.changed(team["integration_branch"], task["branch"])))


def _only_reads(path: str) -> str | None:
    return None if path == ARTIFACTS["review_report"] else "This work only reads. Send what you found with your team tools."
