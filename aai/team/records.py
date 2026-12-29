"""What the team engine reads and writes: teams, members, tasks, merge requests, messages, and the history of all of them."""

from __future__ import annotations

import threading
from typing import Any

from ..security.rbac import PIPELINE_DECIDERS
from ..security.redaction import redact_text
from ..storage.db import Database, dumps, loads, now_iso
from . import brief, plan, roles
from .repo import TeamRepo
from .roles import PM

FINISHED = {"completed", "cancelled"}
STATUSES = ("backlog", "ready", "assigned", "in_progress", "blocked", "pending_review", "changes_requested", "approved",
            "completed", "failed", "cancelled")
MOCKUPS = "docs/aai/mockups/"
SETTINGS = {"max_rounds": 4, "owner_merges": False, "rebalance": True, "notify": "important"}
UNRESOLVED = ("open", "in_progress", "fixed")
REVIEWER = "AAI-REVIEW"  # the review agent, when the team has nobody who did not write the work


class Records:
    db: Database
    orch: Any
    audit: Any
    notifier: Any
    gitservice: Any
    pipelines: Any
    approvals: Any
    defects: Any
    security_scan: Any
    inline: bool
    _lock: Any
    _stop: threading.Event
    _wake: threading.Event
    _checking: threading.Semaphore
    _live: set[int]

    # --- teams and members ------------------------------------------------------
    def team(self, team_id: int) -> dict[str, Any]:
        t = self.db.one("SELECT * FROM teams WHERE id=?", (team_id,))
        if not t:
            raise LookupError("There is no such team.")
        t["settings"] = {**SETTINGS, **loads(t["settings"], {})}
        t["context"] = loads(t["context"], {})
        return t

    def of_project(self, project_id: int) -> dict[str, Any] | None:
        r = self.db.one("SELECT id FROM teams WHERE project_id=?", (project_id,))
        return self.team(r["id"]) if r else None

    def members(self, team_id: int, *, removed: bool = False) -> list[dict[str, Any]]:
        known = roles.catalog(self.db)
        rows = self.db.query("SELECT * FROM team_members WHERE team_id=? ORDER BY id", (team_id,))
        for m in rows:
            m["skills"], m["modules"] = loads(m["skills"], []), loads(m["modules"], [])
            role = known.get(m["role"]) or {"base": m["role"], "name": m["role"]}
            m["base"], m["role_name"] = role["base"], role["name"]
        return [m for m in rows if removed or m["status"] != "removed"]

    def member(self, member_id: int | None) -> dict[str, Any] | None:
        r = self.db.one("SELECT team_id FROM team_members WHERE id=?", (member_id,)) if member_id else None
        return next((m for m in self.members(r["team_id"], removed=True) if m["id"] == member_id), None) if r else None

    def code(self, member_id: int | None) -> str | None:
        r = self.db.one("SELECT code FROM team_members WHERE id=?", (member_id,)) if member_id else None
        return r["code"] if r else None

    def _insert_member(self, db: Any, team_id: int, m: dict[str, Any]) -> int:
        cur = db.execute("INSERT INTO team_members (team_id, code, name, role, specialization, skills, responsibilities, modules,"
                         " created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                         (team_id, m["code"], m["name"], m["role"], m["specialization"], dumps(m["skills"]), m["responsibilities"],
                          dumps(m["modules"]), now_iso()))
        return int(cur.lastrowid)

    def repo(self, team: dict[str, Any]) -> TeamRepo:
        root = self.orch.workspace(team["project_id"])
        return TeamRepo(root, root.with_name(root.name + ".team"))

    # --- tasks --------------------------------------------------------------------
    @staticmethod
    def _task(t: dict[str, Any] | None) -> dict[str, Any]:
        if not t:
            raise LookupError("There is no such task.")
        for k in ("criteria", "stories"):
            t[k] = loads(t[k], [])
        t["data"] = loads(t["data"], {})
        return t

    def task(self, tid: int) -> dict[str, Any]:
        return self._task(self.db.one("SELECT * FROM team_tasks WHERE id=?", (tid,)))

    def tasks(self, team_id: int, where: str = "", params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        """``where``: a fixed piece of SQL from this package, never text from outside."""
        return [self._task(t) for t in self.db.query(
            "SELECT * FROM team_tasks WHERE team_id=? " + where + " ORDER BY priority, id", (team_id, *params))]  # nosec B608

    def deps(self, team_id: int) -> dict[int, list[int]]:
        out: dict[int, list[int]] = {}
        for r in self.db.query("SELECT d.* FROM team_task_deps d JOIN team_tasks t ON t.id=d.task_id WHERE t.team_id=?", (team_id,)):
            out.setdefault(r["task_id"], []).append(r["depends_on"])
        return out

    def _store(self, team: dict[str, Any], specs: list[plan.Spec], *, by: str = PM) -> list[int]:
        """Write planned tasks, with owners and dependencies. A task that is there already is never made twice."""
        tid, pid = team["id"], team["project_id"]
        refs = {t["data"].get("ref"): t["id"] for t in self.tasks(tid)}
        members = self.members(tid)
        ids = {m["code"]: m["id"] for m in members}
        specs = [s for s in specs if s.ref not in refs]
        plan.distribute(members, specs, self._load(tid))
        new = []
        with self.db.transaction() as tx:
            n = tx.one("SELECT COUNT(*) AS n FROM team_tasks WHERE team_id=?", (tid,))["n"]
            for s in specs:
                n, now = n + 1, now_iso()
                cur = tx.execute(
                    "INSERT INTO team_tasks (team_id, project_id, code, kind, area, epic, module, title, description, role, skill,"
                    " member_id, priority, weight, start_condition, deliverable, criteria, stories, data, status, review_status,"
                    " created_by, created_at, completed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (tid, pid, f"T-{n:03d}", s.kind, s.area, s.epic[:200], s.module[:200], s.title[:300], s.description, s.role,
                     s.skill, ids.get(s.member), s.priority, s.weight, s.start_condition, s.deliverable, dumps(s.criteria),
                     dumps(s.stories), dumps({**s.data, "ref": s.ref}), "completed" if s.done else "backlog",
                     "taken over" if s.done else "", by, now, now if s.done else None))
                refs[s.ref] = int(cur.lastrowid)
                new.append(refs[s.ref])
            for s in specs:
                for d in s.deps:
                    if d in refs:
                        tx.execute("INSERT INTO team_task_deps (task_id, depends_on) VALUES (?,?) ON CONFLICT DO NOTHING",
                                   (refs[s.ref], refs[d]))
        for t in (self.task(x) for x in new):
            self.log(pid, "team.task_create", f"team_task:{t['id']}", by=by, task=t["code"], title=t["title"],
                     member=self.code(t["member_id"]), after=t["status"])
        return new

    def _load(self, team_id: int) -> dict[str, float]:
        """Open work (weight) of each member."""
        return {r["code"]: float(r["w"] or 0) for r in self.db.query(
            "SELECT m.code, SUM(t.weight) AS w FROM team_members m JOIN team_tasks t ON t.member_id=m.id WHERE m.team_id=? AND"
            " t.status NOT IN ('completed','cancelled') GROUP BY m.code", (team_id,))}

    def board_text(self, team_id: int, limit: int = 60) -> str:
        rows = [t for t in self.tasks(team_id) if t["status"] not in FINISHED][:limit]
        return "\n".join(f"{t['code']} {t['title'][:90]} | {self.code(t['member_id']) or '-'} | {t['status']}" for t in rows) or \
            "All tasks are finished."

    # --- merge requests -------------------------------------------------------------
    def merge(self, mid: int) -> dict[str, Any]:
        m = self.db.one("SELECT * FROM team_merges WHERE id=?", (mid,))
        if not m:
            raise LookupError("There is no such merge request.")
        m["files"], m["conflicts"] = loads(m["files"], []), loads(m["conflicts"], [])
        return m

    def merge_of(self, task_id: int) -> dict[str, Any] | None:
        r = self.db.one("SELECT id FROM team_merges WHERE team_task_id=? ORDER BY id DESC LIMIT 1", (task_id,))
        return self.merge(r["id"]) if r else None

    def documents(self, merge_id: int) -> dict[str, Any]:
        """What a person approves in a merge request: the documents on the branch, or the change."""
        m = self.merge(merge_id)
        repo, ref, out = self.repo(self.team(m["team_id"])), m["head_sha"] or m["source"], []
        for f in m["files"][:40]:
            if f.startswith("docs/") and f.endswith((".md", ".json")) and (text := repo.text(ref, f)) is not None:
                out.append({"path": f, "content": text[:50000], "truncated": len(text) > 50000})
        screens = [f[len(MOCKUPS):-5] for f in m["files"] if f.startswith(MOCKUPS) and f.endswith(".html")]
        return {"documents": out, "mockups": screens, "diff": "" if out else repo.diff(m["base_sha"] or m["target"], ref, 60000), "files": m["files"]}

    def mockup(self, merge_id: int, name: str) -> str | None:
        """One screen of the design on its branch, before it is approved."""
        m, path = self.merge(merge_id), f"{MOCKUPS}{name}.html"
        return self.repo(self.team(m["team_id"])).text(m["head_sha"] or m["source"], path) if path in m["files"] else None

    # --- changes, always with their history --------------------------------------------
    def _set(self, table: str, rid: int, **cols: Any) -> None:
        cols = {k: dumps(v) if isinstance(v, (dict, list)) else v for k, v in cols.items()}
        self.db.execute(f"UPDATE {table} SET {', '.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), rid))  # nosec B608 - fixed names

    def _status(self, task: dict[str, Any], status: str, *, reason: str = "", by: str = PM, **cols: Any) -> None:
        """Every change of a status goes through here, so that the history is complete."""
        old = task["status"]
        if old == status and (task.get("blocked_reason") or "") == reason and not cols:
            return
        self._set("team_tasks", task["id"], status=status, blocked_reason=reason[:2000], **cols)
        task.update(status=status, blocked_reason=reason, **cols)
        if old != status:
            self.log(task["project_id"], "team.task_status", f"team_task:{task['id']}", by=by, task=task["code"], title=task["title"],
                     member=self.code(task["member_id"]), before=old, after=status, branch=task.get("branch"), reason=reason[:500])

    def log(self, project_id: int, action: str, target: str, *, by: str = PM, result: str = "ok", **details: Any) -> None:
        """The audit log is also the activity feed of the team."""
        agent = by in (PM, REVIEWER) or bool(self.db.one(
            "SELECT m.id FROM team_members m JOIN teams t ON t.id=m.team_id WHERE t.project_id=? AND m.code=?", (project_id, by)))
        self.audit.record(actor=f"member:{by}" if agent else by, actor_type="agent" if agent else "user", action=action,
                          project_id=project_id, target=target, result=result,
                          details={k: v for k, v in details.items() if v not in (None, "", [])})

    def tell(self, team: dict[str, Any], title: str, body: str = "", *, important: bool = True, page: str = "team") -> None:
        """A notification for the person who started the team."""
        if important or team["settings"]["notify"] == "all":
            self.notifier.send(recipient_type="user", recipient=team["created_by"], kind="team", title=redact_text(title)[:300],
                               body=redact_text(body)[:2000], project_id=team["project_id"], link=f"#/{page}", dedupe_hours=1)

    def _note(self, team: dict[str, Any], text: str) -> None:
        """What the whole team waits for, shown at the top of its pages."""
        if team["message"] != text:
            self._set("teams", team["id"], message=text[:2000])
            team["message"] = text

    def _keep(self, team: dict[str, Any]) -> None:
        self._set("teams", team["id"], context=team["context"])

    def _decide_and_remember(self, team: dict[str, Any], title: str, body: str, author: str) -> None:
        self.db.execute("INSERT INTO decisions (project_id, ts, title, body, author) VALUES (?,?,?,?,?)",
                        (team["project_id"], now_iso(), title[:300], body[:4000], author))

    @staticmethod
    def _decider(user: Any) -> None:
        if not set(user.roles) & PIPELINE_DECIDERS:
            raise PermissionError("Only administrators, product owners, project managers or technical leads can manage a team.")

    # --- what is missing in the documents of a task ----------------------------------------
    def _work_problem(self, team: dict[str, Any], task: dict[str, Any]) -> str | None:
        ws = self.repo(team).open(task["branch"] or team["integration_branch"])
        if task["data"].get("artifact"):
            return brief.document_problem(task["data"]["artifact"], ws)
        doc = task["data"].get("document")
        if doc and (not (ws / doc).is_file() or len((ws / doc).read_text(encoding="utf-8", errors="replace").strip()) < 200):
            return f"{doc} is missing or almost empty. Save it with team_document."
        return None

