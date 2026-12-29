"""Independent testing: the result of the testers, defects with their correction and retest, and disputes.

A member never confirms work of its own. A defect that a failing test proves is retested by running that test again; any
other defect is checked by a tester who did not correct it."""

from __future__ import annotations

from typing import Any

from ..storage.db import now_iso
from . import brief, plan
from .integration import Integration
from .records import UNRESOLVED
from .roles import PM

FINAL_REF, SCAN_REF = "team-final", "team-scan:"


def by_platform(defect: dict[str, Any]) -> bool:
    """AAI found it with a check of its own, so the same check decides whether it is gone."""
    return str(defect["ref"] or "").startswith((FINAL_REF, SCAN_REF))


class Testing(Integration):
    def _defects_of(self, team_task_id: int, states: tuple[str, ...] = UNRESOLVED) -> list[dict[str, Any]]:
        return [d for d in self.db.query("SELECT * FROM defects WHERE team_task_id=? AND accepted_at IS NULL ORDER BY id", (team_task_id,))
                if d["status"] in states]

    def _tests_checked(self, team: dict[str, Any], task: dict[str, Any], merge: dict[str, Any], check: dict[str, Any]) -> bool:
        """AAI ran the testers' tests on their branch, with the accepted work of the developers in it."""
        self._link_defects(task)
        passed, who = check["status"] == "passed", self.code(task["member_id"]) or PM
        for d in self._defects_of(task["id"], ("fixed",)):
            if d["source"] == "test":
                self._close_defect(team, d, passed, f"AAI ran the tests of {who} again: {'they pass' if passed else 'they still fail'}.")
        waiting = self._defects_of(task["id"])
        if not passed and not waiting:
            if not task["data"].get("asked"):
                task["data"]["asked"] = True
                self._set("team_tasks", task["id"], data=task["data"])
                self._attempt_failed(team, task, "AAI ran the tests on your branch and they fail. For every failing test decide which side is wrong. The test: correct"
                                     " it. The application: keep the test and report the problem with defect_log.\n" + check["output"][-5000:])
                return False
            first = next((x.split("FIRST ERROR:", 1)[1].strip() for x in check["output"].splitlines() if "FIRST ERROR:" in x), "the acceptance tests fail")
            d = self.defects.create(team["project_id"], title=f"{task['module'] or task['title']}: {first}"[:300], severity="high", source="test",
                                    description=f"The acceptance tests of {who} fail on the finished module.\nBranch: {merge['source']}\nExpected: the tests"
                                                f" pass.\nActual:\n{check['output'][-6000:]}", actor=f"member:{who}")
            self._set("defects", d["id"], team_task_id=task["id"], reporter_id=task["member_id"], story_id=", ".join(task["stories"][:5]) or None, priority=2)
            waiting = [self.defects.get(d["id"])]
        if waiting:
            for d in waiting:  # with a failing test, running it again is the retest; without one a tester looks again
                self._set("defects", d["id"], source="agent" if passed else "test")
            self._set("team_merges", merge["id"], status="waiting_defects", updated_at=now_iso())
            self._status(task, "blocked", reason=f"Waits for the correction of {', '.join('defect #' + str(d['id']) for d in waiting)}")
            worst = any(d["severity"] == "critical" for d in waiting)
            self.tell(team, f"{task['code']}: {len(waiting)} defect(s) found" + (", critical" if worst else ""), "; ".join(d["title"] for d in waiting)[:1000],
                      important=worst, page="team-defects")
            return False
        self._set("team_tasks", task["id"], checked_at=now_iso(), approved_at=now_iso())
        if not merge["files"]:  # only defects were reported, and they are corrected and tested again
            self._set("team_merges", merge["id"], status="closed", updated_at=now_iso())
            self._status(task, "completed", completed_at=now_iso(), review_status="tested")
            self.repo(team).close(merge["source"])
            return False
        self._set("team_merges", merge["id"], status="approved", verdict="approve", reviewed_by="AAI checks", updated_at=now_iso())
        return True

    # --- defects ------------------------------------------------------------------
    def _triage(self, team: dict[str, Any]) -> None:
        """Every open defect gets a correction by the developer who built the module, never by the member who reported it."""
        for d in self.db.query("SELECT * FROM defects WHERE project_id=? AND status IN ('open','fixed') AND accepted_at IS NULL ORDER BY id", (team["project_id"],)):
            source = self.task(d["team_task_id"]) if d["team_task_id"] else None
            if d["status"] == "fixed":
                if d["source"] != "test" and not by_platform(d):
                    self._ask_retest(team, d)
                continue
            if self.db.one("SELECT id FROM team_tasks WHERE defect_id=? AND status NOT IN ('completed','cancelled')", (d["id"],)):
                continue
            if source and source["status"] in ("in_progress", "assigned", "changes_requested", "pending_review"):
                continue  # the tester is still at it
            if d["task_id"] and self.db.one("SELECT id FROM team_task_runs WHERE task_id=? AND status IN ('queued','running','paused')", (d["task_id"],)):
                continue
            self._correction(team, d, source)

    def _correction(self, team: dict[str, Any], d: dict[str, Any], source: dict[str, Any] | None) -> None:
        devs = [m for m in self.members(team["id"]) if m["base"] == "developer" and m["status"] in ("active", "paused")]
        text = f"{d['title']} {d['description']}".lower()
        built = [t for t in self.tasks(team["id"], "AND kind IN ('develop','foundation','database') AND status='completed'")
                 if not source or not source["epic"] or t["epic"] == source["epic"]]
        built.sort(key=lambda t: sum(f.lower() in text for f in (self.merge_of(t["id"]) or {}).get("files") or []), reverse=True)
        who = next((m for t in built for m in devs if m["id"] == t["member_id"]), None)
        n = self.db.one("SELECT COUNT(*) AS n FROM team_tasks WHERE defect_id=?", (d["id"],))["n"]
        spec = plan.Spec(f"fix:{d['id']}:{n}", "fix", "development", f"Correct defect #{d['id']}: {d['title']}"[:300], "developer", "A correction, with a test that proves it",
                         d["description"][-6000:], epic=source["epic"] if source else "", module=source["module"] if source else "", weight=2,
                         priority={"critical": 1, "high": 1, "medium": 2}.get(d["severity"], 3), criteria=["The defect no longer happens", "All tests pass"],
                         stories=source["stories"] if source else [], start_condition="At once", member=who["code"] if who else "",
                         data={"slug": f"defect-{d['id']}" + (f"-{n + 1}" if n else ""), "tests_from": source["branch"] if source and d["source"] == "test" else ""})
        tid = self._store(team, [spec])[0]
        self._set("team_tasks", tid, defect_id=d["id"], parent_id=source["id"] if source else None)
        task = self.task(tid)
        self._set("defects", d["id"], status="in_progress", assignee_id=task["member_id"], priority=d["priority"] or task["priority"])
        self.log(team["project_id"], "team.defect", f"defect:{d['id']}", task=task["code"], title=d["title"], severity=d["severity"],
                 member=self.code(task["member_id"]), before="open", after="in_progress")

    def _fixed(self, team: dict[str, Any], task: dict[str, Any]) -> None:
        """The correction is merged. It is not closed yet: somebody else checks it first."""
        d = self.defects.get(task["defect_id"])
        self._set("defects", d["id"], status="fixed", fixed_at=now_iso())
        self.log(team["project_id"], "team.defect", f"defect:{d['id']}", by=self.code(task["member_id"]) or PM, before=d["status"], after="fixed", title=d["title"])
        if d["team_task_id"] and d["source"] == "test" and not self._defects_of(d["team_task_id"], ("open", "in_progress")):
            self._test_again(self.task(d["team_task_id"]), "retest")

    def _test_again(self, source: dict[str, Any], why: str) -> None:
        merge = self.merge_of(source["id"])
        if merge and merge["status"] == "waiting_defects" and source["status"] == "blocked":
            self._set("team_merges", merge["id"], status="open", updated_at=now_iso())
            self._status(source, "pending_review", review_status=why)

    def _ask_retest(self, team: dict[str, Any], d: dict[str, Any]) -> None:
        """A tester checks a defect that has no failing test. It waits while the testers are busy."""
        fix = self.db.one("SELECT id FROM team_tasks WHERE defect_id=? AND kind='fix' ORDER BY id DESC LIMIT 1", (d["id"],))
        if not fix or self._open_runs(team["id"], task_id=fix["id"]):
            return
        task = self.task(fix["id"])
        testers = [m for m in self.members(team["id"]) if m["base"] in ("tester", "qa_automation") and m["status"] == "active" and m["id"] != task["member_id"]]
        tried = self.db.one("SELECT COUNT(*) AS n FROM team_task_runs WHERE team_task_id=? AND kind='retest'", (task["id"],))["n"]
        if not testers or tried >= 3:
            if not task["data"].get("told"):
                task["data"]["told"] = True
                self._set("team_tasks", task["id"], data=task["data"])
                self.tell(team, f"Defect #{d['id']} is corrected. Please check it and close or reopen it.", d["title"], page="team-defects")
            return
        free = {m["id"] for m in self._free(team["id"])}
        who = next((m for m in sorted(testers, key=lambda m: m["id"] != d["reporter_id"]) if m["id"] in free), None)
        if who:
            self._run(team, task, who, "retest", team["integration_branch"], brief.retest(d, f"{who['name']} ({who['code']}), {who['role_name']}"), "code_review")

    def _retest_ended(self, team: dict[str, Any], task: dict[str, Any], run: dict[str, Any], agent: dict[str, Any]) -> None:
        d, who = self.defects.get(task["defect_id"]), self.code(run["member_id"]) or PM
        verdict, findings = self._verdict(run, agent)
        if d["status"] == "fixed" and verdict:
            self._close_defect(team, d, verdict == "approve", f"{who}: {findings[:1500]}", by=who)

    def _close_defect(self, team: dict[str, Any], d: dict[str, Any], gone: bool, note: str, *, by: str = PM) -> None:
        """A defect is closed only here, or by a person: after somebody who did not correct it checked it again."""
        now = now_iso()
        text = d["description"] + f"\n\n[{now[:16]} retest] {note}"
        if gone:
            self._set("defects", d["id"], status="closed", verified_at=now, closed_at=now, description=text)
        else:
            self._set("defects", d["id"], status="open", fixed_at=None, description=text)
        self.log(team["project_id"], "team.defect", f"defect:{d['id']}", by=by, before="fixed", after="closed" if gone else "open", title=d["title"], note=note[:400])
        if d["team_task_id"] and d["source"] != "test" and not self._defects_of(d["team_task_id"]):
            self._test_again(self.task(d["team_task_id"]), "checks")

    def _disputed(self, team: dict[str, Any], task: dict[str, Any], message: dict[str, Any]) -> None:
        """The developer says the test is wrong. The tester looks again; the second time a person decides."""
        d = self.defects.get(task["defect_id"])
        self._set("team_messages", message["id"], status="handled", handled_at=now_iso())
        self._status(task, "cancelled", reason=f"Disputed: {message['body'][:500]}", by=message["sender"], completed_at=now_iso())
        self.log(team["project_id"], "team.dispute", f"defect:{d['id']}", by=message["sender"], title=d["title"], reason=message["body"][:500])
        source = self.task(d["team_task_id"]) if d["team_task_id"] else None
        times = int(source["data"].get("disputes") or 0) + 1 if source else 2
        if times > 1 or source is None:
            self._set("defects", d["id"], status="in_progress")  # nobody works on it until the person has decided
            if source:
                self._status(source, "blocked", reason=f"Defect #{d['id']} is disputed for the second time. A person decides on the Defects page: reject it, or"
                                                       " have it corrected.")
            return self.tell(team, f"Defect #{d['id']} is disputed: please decide", message["body"], page="team-defects")
        source["data"].update(disputes=times, asked=False)
        self._set("team_tasks", source["id"], data=source["data"], rounds=0)
        source["rounds"] = 0
        self._set("defects", d["id"], status="rejected", description=d["description"] + f"\n\n[{message['sender']}] {message['body'][:2000]}")
        self._attempt_failed(team, source, f"{message['sender']} says that the application is right and the test is wrong: {message['body']}\nCheck it against the"
                             " requirements. Correct the test, or report the defect again with defect_log and the requirement that proves it.")
        return None

    def _blocks(self, project_id: int) -> list[dict[str, Any]]:
        """The defects that hold up the completion: all that are not settled. AAI's own checks settle theirs themselves."""
        return [d for d in self.db.query("SELECT * FROM defects WHERE project_id=? AND accepted_at IS NULL AND status IN ('open','in_progress','fixed') ORDER BY id",
                                         (project_id,)) if not (d["status"] == "fixed" and by_platform(d))]
