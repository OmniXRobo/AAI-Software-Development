"""The project manager of an AI team (PM-01): start, plan, assign, check, review, merge, test, complete.

PM-01 is a fixed set of rules, not a language model, so that a small local model cannot lose the thread of a project. The
members do the thinking and writing: every piece of work is a real task of an agent in the task queue. ``advance`` looks at
the records, does what is due and returns. It can be stopped at any point, and goes on from the records after a restart.

How a change reaches the main branch: a member works on its own branch, in its own folder. AAI commits it, checks which files
it touched, brings in the integration branch, runs build and tests, and asks a member who did not write it for a review (or a
person for an approval). Only then it is merged into the integration branch. The main branch gets the integration branch when
everything is done, no defect is open and a person approved it.
"""

from __future__ import annotations

import hashlib
import threading
import traceback
from pathlib import Path
from typing import Any

from ..approvals.engine import ApprovalError
from ..integrations.git import GitError
from ..storage.db import Database, dumps, loads, now_iso
from . import plan, views
from .control import Control
from .records import FINISHED
from .repo import RepoError, TeamRepo
from .roles import PM
from .testing import FINAL_REF, SCAN_REF


class TeamEngine(Control):
    def __init__(self, db: Database, *, orchestrator: Any, approvals: Any, audit: Any, git: Any, defects: Any, notifier: Any, pipelines: Any,
                 security_scan: Any = None, workers: Any = lambda: 1) -> None:
        self.db, self.orch, self.approvals, self.audit, self.gitservice = db, orchestrator, approvals, audit, git
        self.defects, self.notifier, self.pipelines, self.security_scan, self.workers = defects, notifier, pipelines, security_scan, workers
        self.inline = False  # tests: checks run at once, in the calling thread
        orchestrator.worktree_profile = self.profile
        orchestrator.finish_checks.append(self._finish_check)
        approvals.involved.append(self.involved)
        self._lock = threading.RLock()
        self._stop, self._wake = threading.Event(), threading.Event()
        orchestrator.lifecycle_listeners.append(lambda *_a, **_k: self._wake.set())
        self._checking = threading.Semaphore(1)
        self._live: set[int] = set()  # checks that run in this process
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ the loop
    def advance(self, team_id: int) -> None:
        with self._lock:
            team = self.team(team_id)
            if team["status"] == "starting":
                self._begin(team)
            if team["status"] in ("running", "paused", "cancelled"):
                self._sync_runs(team)
            for step in (self._merges, self._expand, self._triage, self._answers, self._ready, self._dispatch, self._completion, self._snapshot):
                if self.team(team_id)["status"] != "running":
                    return
                step(team)

    def advance_all(self) -> None:
        for t in self.db.query("SELECT id FROM teams WHERE status IN ('starting','running','paused') OR (status='cancelled' AND id IN (SELECT team_id FROM"
                               " team_task_runs WHERE status IN ('queued','running','paused'))) ORDER BY id"):
            try:
                self.advance(t["id"])
            except Exception as e:  # one project must not stop the others; the person sees the reason
                traceback.print_exc()
                self._set("teams", t["id"], message=f"The project manager could not go on: {type(e).__name__}: {e}"[:2000])

    def start_runner(self, poll_seconds: float = 3.0) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()

        def loop() -> None:
            while not self._stop.is_set():
                self._wake.clear()
                try:
                    self.advance_all()
                except Exception:
                    traceback.print_exc()
                self._wake.wait(poll_seconds)

        self._thread = threading.Thread(target=loop, name="teams", daemon=True)
        self._thread.start()

    def stop_runner(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(10)

    # ------------------------------------------------------------------ completion
    def _completion(self, team: dict[str, Any]) -> None:
        """Everything is merged: check the whole, then ask for the merge into the main branch."""
        ctx, pid, rows = team["context"], team["project_id"], self.tasks(team["id"])
        left = [t for t in rows if t["status"] not in FINISHED]
        if not ctx.get("planned") or left or self._open_runs(team["id"]):
            stuck = [t for t in left if t["status"] in ("failed", "blocked")]
            if left and len(stuck) == len([t for t in left if t["status"] != "backlog"]) and not self._open_runs(team["id"]) and stuck:
                return self._note(team, "Waits for you: " + ", ".join(f"{t['code']} ({t['status']})" for t in stuck[:8]))
            return self._note(team, "")
        if not any(t["status"] == "completed" and t["kind"] in plan.CODE_KINDS for t in rows):
            return self._note(team, "No development task is completed, so there is nothing to deliver.")
        if waiting := self._blocks(pid):
            critical = [d for d in waiting if d["severity"] == "critical"]
            return self._note(team, (f"{len(critical)} critical defect(s) block the completion: " if critical else "Defects block the completion: ")
                              + ", ".join(f"#{d['id']}" for d in critical or waiting) + ". Each is corrected and tested again, or a person accepts the risk.")
        repo, target = self.repo(team), team["integration_branch"]
        try:
            if not repo.contains(target, team["main_branch"]):  # a person changed the main branch meanwhile: test it together
                if found := repo.bring_in(target, team["main_branch"], PM):
                    repo.give_up(target)
                    return self._note(team, f"{team['main_branch']} was changed in the meantime and conflicts with the team's work in {', '.join(found[:10])}."
                                            f" Merge it into {target} on the Git page.")
        except RepoError as e:
            return self._note(team, str(e))
        if not self._whole(team, repo):
            return None
        if not any(t["kind"] in plan.TEST_KINDS and t["status"] == "completed" and t["review_status"] != "risk accepted" for t in rows) and not ctx.get("untested"):
            if not ctx.get("asked_untested"):
                ctx["asked_untested"] = now_iso()
                self._keep(team)
                self.tell(team, "Nobody tested this project independently. Accept that, or add a tester.", page="team-manager")
            return self._note(team, "Nobody tested this project independently. A person must accept that before it is merged into the main branch, or add a tester.")
        return self._promote(team, repo.sha(target))

    def _whole(self, team: dict[str, Any], repo: TeamRepo) -> bool:
        """The security scan and the last build and test of the whole result, for exactly this commit."""
        pid, target = team["project_id"], team["integration_branch"]
        sha = repo.sha(target)
        self._security(team, repo.open(target), sha)
        if self._blocks(pid):
            return False  # they are given out with the next step
        last = self.db.one("SELECT * FROM team_checks WHERE team_id=? AND kind='final' ORDER BY id DESC LIMIT 1", (team["id"],))
        if not last or last["commit_sha"] != sha or last["status"] == "running" and last["id"] not in self._live:
            self._note(team, "All tasks are finished. AAI builds and tests the whole result once more.")
            cid = self._start_check(team, None, None, "final")
            last = self.db.one("SELECT * FROM team_checks WHERE id=?", (cid,))
        known = self.db.one("SELECT * FROM defects WHERE project_id=? AND ref=? AND status NOT IN ('closed','rejected') ORDER BY id DESC LIMIT 1", (pid, FINAL_REF))
        if last["status"] == "passed":
            if known and known["status"] == "fixed":
                self._close_defect(team, known, True, "AAI built and tested the whole result again: it passes.")
            return True
        if last["status"] == "failed":
            if known and known["status"] == "fixed":
                self._close_defect(team, known, False, "The whole result still does not pass.\n" + last["output"][-3000:])
            elif not known:
                self.defects.create(pid, title="The complete application does not pass its build and tests", severity="critical", source="test",
                                    description=last["output"][-6000:], ref=FINAL_REF, actor=f"member:{PM}")
            self._note(team, "The last build and test of the whole result did not pass. It is corrected first.")
        elif last["status"] == "error":
            self._note(team, f"The last build cannot run on this PC: {last['output'][:600]}")
        return False

    def _security(self, team: dict[str, Any], folder: Path, sha: str) -> None:
        """AAI's own security scan of the whole result. Critical and high findings become defects; the scan also settles them."""
        if self.security_scan is None or team["context"].get("scanned") == sha:
            return
        pid = team["project_id"]
        found = {SCAN_REF + hashlib.sha256(f"{f['rule']}|{f['file']}|{f['message']}".encode()).hexdigest()[:24]: f
                 for f in self.security_scan(folder) if f["severity"] in ("critical", "high")}
        cid = self._new_check(team, None, None, "security", team["integration_branch"], sha, "security scan")
        self._end_check(team, cid, "failed" if found else "passed", "\n".join(
            f"[{f['severity']}] {f['file']}:{f['line']} {f['message']}" for f in list(found.values())[:100]) or "No critical or high finding.")
        known = {d["ref"]: d for d in self.db.query("SELECT * FROM defects WHERE project_id=? AND ref LIKE ? ORDER BY id", (pid, SCAN_REF + "%"))}
        for ref, d in known.items():
            if d["status"] == "fixed" and not d["accepted_at"]:
                self._close_defect(team, d, ref not in found, f"AAI scanned the whole result again: {'the finding is gone' if ref not in found else 'it is still there'}.")
        for ref, f in list(found.items())[:30]:
            if ref not in known or known[ref]["status"] == "closed":
                self.defects.create(pid, title=f"Security: {f['message'][:200]}", severity=f["severity"], source="security", ref=ref, actor=f"member:{PM}",
                                    description=f"{f['rule']} ({f.get('cwe') or 'no CWE'}) at {f['file']}:{f['line']}")
        team["context"]["scanned"] = sha
        self._keep(team)

    def _promote(self, team: dict[str, Any], head: str) -> None:
        """The merge into the main branch: a person approves exactly this commit."""
        ctx, pid, source, main = team["context"], team["project_id"], team["integration_branch"], team["main_branch"]
        try:
            a = self.approvals.get(ctx["approval"]) if ctx.get("approval") else None
            if a and a["status"] == "rejected" and a["artifact_hash"] == head:
                return self._note(team, f"The merge into {main} was rejected: {' '.join(d['comment'] or '' for d in a['decisions'])} Report what is wrong as a"
                                        " defect, and the team corrects it.")
            if not a or a["artifact_hash"] != head or a["status"] not in ("pending", "approved"):
                aid = self.approvals.request(project_id=pid, stage="change_request", title=f"Merge {source} into {main}: the finished work of the AI team",
                                             artifact_ref=f"git:{source}->{main}", artifact_sha=head, requested_by=f"team:{team['id']}")
                ctx["approval"] = aid
                self._keep(team)
                self.log(pid, "team.promotion_request", f"approval:{aid}", branch=source, target_branch=main, commit=head[:12])
                a = self.approvals.get(aid)
                if a["status"] == "pending":
                    self.tell(team, f"The team is finished: approve the merge into {main}", page="approvals")
            if a["status"] != "approved":
                return self._note(team, f"Everything is finished and tested. The merge into {main} waits for an approval.")
            if self.orch.holds().get(pid):
                return self._note(team, f"The merge into {main} waits until the person who edits the code has finished.")
            done = self.gitservice.merge(pid, source, main, f"member:{PM}", a["id"])
        except (GitError, ApprovalError) as e:
            return self._note(team, f"The merge into {main} is not possible yet: {e}")
        if not done["merged"]:
            return self._note(team, f"The merge into {main} is not possible yet: {done['message']}")
        self._set("teams", team["id"], status="completed", message="", finished_at=now_iso())
        self.log(pid, "team.complete", f"team:{team['id']}", commit=done["sha"][:12], branch=main)
        self._snapshot(self.team(team["id"]))
        self.tell(team, f"The project is complete: the work of the team is on {main}")
        self._index(team, self.orch.workspace(pid))
        return None

    def _snapshot(self, team: dict[str, Any]) -> None:
        """One line of history when a number changed: the trend charts show these records."""
        data = views.numbers(self, team)
        last = self.db.one("SELECT data FROM team_snapshots WHERE team_id=? ORDER BY id DESC LIMIT 1", (team["id"],))
        if not last or loads(last["data"], {}) != data:
            self.db.execute("INSERT INTO team_snapshots (team_id, ts, data) VALUES (?,?,?)", (team["id"], now_iso(), dumps(data)))

    def involved(self, approval: dict[str, Any]) -> dict[str, str]:
        """Segregation of duties: the person who started the team is behind its requests."""
        who = str(approval["requested_by"])
        r = self.db.one("SELECT created_by FROM teams WHERE id=?", (int(who[5:]),)) if who.startswith("team:") and who[5:].isdigit() else None
        return {r["created_by"]: "started this team"} if r else {}
