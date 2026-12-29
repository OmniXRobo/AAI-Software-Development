"""Start a team: the choices, the preview before anything is stored, the change over from a single agent, the first tasks."""

from __future__ import annotations

import json
from typing import Any

from .. import starters
from ..integrations.git import git_available
from ..storage.db import dumps, now_iso
from . import brief, plan, roles
from .records import SETTINGS, Records
from .repo import RepoError
from .roles import PM, TeamError

NOBODY = (
    ("tester", "nobody tests independently. A person must accept that before the result reaches the main branch."),
    ("solution_architect", "there is no architecture document and no API contract. The first developer sets the structure."),
    ("ui_ux_designer", "there are no mock-ups. Developers design the screens."),
    ("technical_writer", "no user manual is written."),
    ("devops_engineer", "no deployment scripts are written."))


class Setup(Records):
    workers: Any  # () -> how many agent tasks may run at once

    def technology(self, project_id: int) -> dict[str, Any]:
        """The technology of the project, with its build and test commands."""
        from ..pipeline.engine import TECH_OPTIONS, _default_verify
        tech = json.loads(json.dumps(self.orch.project(project_id)["technology"] or {}))
        ids = {o["id"]: o for o in TECH_OPTIONS}
        if tech.get("id") not in ids:
            tech["id"] = next((o["id"] for o in TECH_OPTIONS if str(tech.get("language") or "").lower() in (o["id"], o["language"])), "")
        if not tech["id"]:
            return {**tech, "verify": []}
        tech.setdefault("label", ids[tech["id"]]["label"])
        details = tech.setdefault("details", {})
        tech["verify"] = tech.get("verify") or self.pipelines.verify_commands(project_id)
        if not tech["verify"] and tech["id"] in starters.STARTERS and not details.get("framework"):
            tech["verify"], details["framework"] = starters.STARTERS[tech["id"]]  # the choice that builds without the internet
        tech["verify"] = tech["verify"] or _default_verify(tech["id"])
        return tech

    def readiness(self) -> dict[str, Any]:
        """Can a team work here, and how much of it really runs at the same time?"""
        why = [] if git_available() else ["Git is not installed on this PC. A team needs Git for its branches."]
        ends = self.orch.gateway.queue_status() if hasattr(self.orch.gateway, "queue_status") else {}
        slots = max([int(e.get("configured_max_concurrency") or 1) for e in ends.values()] or [1])
        workers = max(1, int(self.workers()))
        return {"available": not why, "reasons": why, "workers": workers, "model_slots": slots, "really_parallel": min(workers, slots)}

    def preview(self, members: list[dict[str, Any]], *, modules: list[str] | None = None, language: str = "") -> dict[str, Any]:
        """What the team would do, before anything is stored: tasks, owners, order, and what can run side by side."""
        known = roles.catalog(self.db)
        members = [{**m, "base": known[m["role"]]["base"]} for m in roles.clean_members(self.db, members)]
        specs = plan.initial(members)
        named = list(dict.fromkeys(m.strip() for m in modules or [] if m.strip()))[:40]
        if named and any(m["base"] == "developer" for m in members):
            pretend = [{"id": f"M{i + 1}", "epic": m, "feature": "", "title": m, "acceptance_criteria": []} for i, m in enumerate(named)]
            specs += plan.development(members, pretend, language=language, known={s.ref for s in specs})
        load, steps = plan.distribute(members, specs), plan.waves(specs)
        rows = [{"ref": s.ref, "title": s.title, "area": s.area, "role": s.role, "member": s.member, "deps": s.deps,
                 "deliverable": s.deliverable, "weight": s.weight, "step": steps[s.ref], "module": s.module,
                 "approval": s.data.get("gate", "")} for s in sorted(specs, key=lambda s: steps[s.ref])]
        have = {m["base"] for m in members}
        by_step = [[r for r in rows if r["step"] == n] for n in sorted(set(steps.values()))]
        return {"tasks": rows, "load": load, "steps": len(by_step), "with_modules": bool(named),
                "notes": [{"role": b, "text": f"No {roles.ROLES[b]['name']}: {t}"} for b, t in NOBODY if b not in have],
                "problems": roles.missing_roles(self.db, members),
                "ownership": {m["code"]: sorted({r["module"] for r in rows if r["member"] == m["code"] and r["module"]} | set(m["modules"]))
                              for m in members},
                "side_by_side": max([len({r["member"] for r in step}) for step in by_step] or [0]), **self.readiness()}

    def begun(self, project_id: int) -> dict[str, Any]:
        """The work a single agent did in this project; a change over needs a person's confirmation then."""
        p = self.db.one("SELECT id, status, request FROM pipelines WHERE project_id=? ORDER BY id DESC LIMIT 1", (project_id,))
        n = self.db.one("SELECT COUNT(*) AS n FROM tasks WHERE project_id=?", (project_id,))["n"]
        return {"delivery": p, "running": bool(p) and p["status"] not in ("completed", "cancelled"), "tasks": n, "begun": bool(p or n)}

    def create(self, project_id: int, members: list[dict[str, Any]], *, user: Any, request: str = "",
               settings: dict[str, Any] | None = None, confirmed: bool = False, language: str = "") -> dict[str, Any]:
        """Set up a team for a project and start it. A project that already has work is changed over only when a person
        confirmed it: its documents, finished items, tasks and history stay."""
        self._decider(user)
        project = self.orch.project(project_id)
        if self.of_project(project_id):
            raise TeamError("This project already has a team.")
        if why := self.readiness()["reasons"]:
            raise TeamError(" ".join(why))
        clean = roles.clean_members(self.db, members)
        if wrong := roles.missing_roles(self.db, clean):
            raise TeamError(" ".join(wrong))
        before = self.begun(project_id)
        if before["begun"] and not confirmed:
            raise TeamError("This project already has work of a single agent. Confirm that it changes over to a team: what is"
                            " finished stays.")
        if language.strip() and not self.technology(project_id)["id"]:
            self.db.execute("UPDATE projects SET technology=? WHERE id=?", (dumps({**project["technology"], "language": language.strip()}), project_id))
        if not self.technology(project_id)["id"]:
            raise TeamError("Choose the programming language of the project first.")
        text = (request or (before["delivery"] or {}).get("request") or project["description"] or "").strip()
        if len(text) < 10:
            raise TeamError("Describe what the project must do (at least 10 characters): the business analyst starts from it.")
        facts = self.orch.facts(project_id)
        text += facts if facts.strip() not in text else ""
        extra = self._settings(settings or {})
        with self._lock:
            if before["running"]:
                self.pipelines.cancel(before["delivery"]["id"], user=user)
            with self.db.transaction() as tx:
                cur = tx.execute("INSERT INTO teams (project_id, status, request, settings, created_by, created_at) VALUES (?,?,?,?,?,?)",
                                 (project_id, "starting", text, dumps(extra), user.username, now_iso()))
                team_id = int(cur.lastrowid)
                for m in clean:
                    self._insert_member(tx, team_id, m)
                tx.execute("UPDATE projects SET execution_mode='team' WHERE id=?", (project_id,))
        self.log(project_id, "team.create", f"team:{team_id}", by=user.username, members=[m["code"] for m in clean],
                 changed_over_from=f"pipeline:{before['delivery']['id']}" if before["running"] else None)
        self._wake.set()
        return self.team(team_id)

    @staticmethod
    def _settings(data: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in data.items() if k in SETTINGS and v is not None}
        rounds = out.get("max_rounds", 4)
        if isinstance(rounds, bool) or not isinstance(rounds, int) or not 1 <= rounds <= 10:
            raise TeamError("The number of attempts is between 1 and 10.")
        if out.get("notify", "all") not in ("all", "important"):
            raise TeamError("Notify about 'all' or 'important' events.")
        return out

    def _begin(self, team: dict[str, Any]) -> None:
        """The repository, the integration branch and the first tasks."""
        pid = team["project_id"]
        if self.orch.busy_task(pid):
            return self._note(team, "Waiting until the running task of the single agent has stopped.")
        repo = self.repo(team)
        try:
            main = repo.prepare(team["integration_branch"])
        except RepoError as e:
            return self._note(team, str(e))
        ws, have = repo.open(team["integration_branch"]), set()
        if not brief.document_problem("requirements", ws):
            have.add("requirements")
            if not brief.document_problem("user_stories", ws):
                have |= {"stories"} | {k for k, a in (("ux", "ui_ux_design"), ("test_design", "test_cases")) if not brief.document_problem(a, ws)}
                have |= {k for k, f in (("architecture", plan.ARCHITECTURE), ("contracts", plan.CONTRACTS)) if (ws / f).is_file()}
        self._store(team, plan.initial(self.members(team["id"]), have=have))
        self._set("teams", team["id"], status="running", message="", main_branch=main, started_at=now_iso())
        self.log(pid, "team.start", f"team:{team['id']}", main_branch=main, integration_branch=team["integration_branch"], taken_over=sorted(have))
        team.update(self.team(team["id"]))
        return None

    def _expand(self, team: dict[str, Any]) -> None:
        """The stories are approved: make the tasks of development, testing, documentation and deployment."""
        if team["context"].get("planned"):
            return
        now = {t["data"].get("ref"): t for t in self.tasks(team["id"])}
        if now.get("stories", {}).get("status") != "completed":
            return
        repo, target = self.repo(team), team["integration_branch"]
        items: list[dict[str, Any]] = []
        if now["stories"]["review_status"] == "taken over":  # the plan of the single agent goes on
            try:
                data = json.loads(repo.text(target, brief.PLAN_FILE) or "[]")
            except ValueError:
                data = []
            items = [i for i in data if isinstance(i, dict) and i.get("id")] if isinstance(data, list) else []
            items = [i for i in items if i.get("status") != "later"] or items  # "later": left for a person, who asks for it with a task
        specs = plan.development(self.members(team["id"]), brief.stories(repo.open(target)), language=self.technology(team["project_id"])["id"],
                                 known=set(now), items=items or None)
        self._store(team, specs)
        team["context"]["planned"] = now_iso()
        self._keep(team)
        self.log(team["project_id"], "team.plan", f"team:{team['id']}", tasks=len(specs), modules=len({s.epic for s in specs if s.epic}))

    def _complete_roles(self, team: dict[str, Any]) -> None:
        """A role that was missing is there now: plan its tasks too (for example a tester who joins later)."""
        if team["status"] not in ("running", "paused"):
            return
        members, rows = self.members(team["id"]), self.tasks(team["id"])
        known = {t["data"].get("ref") for t in rows}
        specs = plan.initial(members)
        if team["context"].get("planned"):  # development has begun: only what still makes sense
            specs = [s for s in specs if s.kind == "test_design"]
            epics: dict[str, list[str]] = {}
            stories: dict[str, list[str]] = {}
            for t in rows:
                if t["kind"] == "develop" and t["epic"]:
                    epics.setdefault(t["epic"], []).append(t["data"]["ref"])
                    stories.setdefault(t["epic"], []).extend(t["stories"])
            specs += plan.after_development(members, epics, stories, [r for x in epics.values() for r in x], known | {s.ref for s in specs},
                                            brief.stories(self.repo(team).open(team["integration_branch"])))
        self._store(team, specs, by=PM)
