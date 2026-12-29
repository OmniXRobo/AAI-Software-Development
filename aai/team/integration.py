"""The way of a finished piece of work to the integration branch: newest work in, checks, review or approval, merge.

AAI itself builds and tests; the results the agents report never count. Nothing is merged that failed, and nobody accepts
work of their own."""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any, Callable

from ..harness import prereq_gate
from ..harness.policy import Policy
from ..harness.result_cache import ResultCache
from ..harness.tools import run_argv
from ..limits import Limits
from ..pipeline.artifacts import ARTIFACTS
from ..security.redaction import redact_text
from ..storage.db import loads, now_iso
from . import brief, plan
from .records import FINISHED, REVIEWER
from .repo import RepoError, TeamRepo
from .roles import PM, TeamError
from .work import OPEN, Work


class Integration(Work):
    _tests_checked: Callable[..., bool]
    _fixed: Callable[..., None]

    def _merges(self, team: dict[str, Any]) -> None:
        steps = {"open": self._bring_in, "checking": self._checked, "review": self._review, "waiting_approval": self._approval, "approved": self._accept}
        for row in self.db.query("SELECT id FROM team_merges WHERE team_id=? AND status IN ('open','checking','review','waiting_approval','approved')"
                                 " ORDER BY id", (team["id"],)):
            for _ in range(8):  # one request can take several steps at once
                merge = self.merge(row["id"])
                task = self.task(merge["team_task_id"])
                if task["status"] in FINISHED:
                    self._set("team_merges", merge["id"], status="closed", updated_at=now_iso())
                    break
                step = steps.get(merge["status"])
                try:
                    if not step or not step(team, task, merge):
                        break
                except (RepoError, OSError) as e:
                    self._status(task, "blocked", reason=f"The branch {merge['source']} is not usable: {e}")
                    self._set("team_merges", merge["id"], status="changes_requested", updated_at=now_iso())
                    self.tell(team, f"{task['code']}: the branch is not usable", str(e), page="team-code")
                    break

    def _bring_in(self, team: dict[str, Any], task: dict[str, Any], merge: dict[str, Any]) -> bool:
        """The newest integration branch goes into the member's branch, so that what is checked is what will be merged."""
        repo, target, source = self.repo(team), merge["target"], merge["source"]
        who = self.code(merge["member_id"]) or PM
        base = repo.sha(target)
        found = repo.bring_in(source, target, who)
        for f in list(found):
            if (text := brief.settle(f, repo.side(source, 2, f), repo.side(source, 3, f))) is not None:
                repo.take(source, f, text)
                found.remove(f)
        if found:
            self._set("team_merges", merge["id"], status="conflict", conflicts=found, verdict="", updated_at=now_iso())
            self.log(team["project_id"], "team.conflict", f"team_merge:{merge['id']}", result="failed", task=task["code"], branch=source, files=found[:30], member=who)
            self.tell(team, f"{task['code']}: merge conflict in {len(found)} file(s)", f"{who} resolves it: {', '.join(found[:10])}", important=False)
            self._send_back(task, "resolve", "Files in conflict: " + ", ".join(found))
            return False
        if repo.merging(repo.open(source)):
            repo.commit(source, f"Bring in {target}", who)
        files, (add, rem) = repo.changed(target, source), repo.size(target, source)
        keep = merge["verdict"] if merge["verdict"].endswith(self._content(repo, source, files)) else ""  # approved, and the work itself is the same
        self._set("team_merges", merge["id"], status="checking", head_sha=repo.sha(source), base_sha=base, files=files, conflicts=[], additions=add,
                  deletions=rem, verdict=keep, updated_at=now_iso())
        self._start_check(team, task, self.merge(merge["id"]), "build_test")
        return True

    @staticmethod
    def _content(repo: TeamRepo, branch: str, files: list[str]) -> str:
        """A mark of the member's own files as they are now: a review counts as long as they stay the same."""
        h = hashlib.sha256()
        for f in files:
            h.update(f"{f}\0{repo.text(branch, f)}\0".encode())
        return h.hexdigest()

    # --- checks -------------------------------------------------------------------
    def _start_check(self, team: dict[str, Any], task: dict[str, Any] | None, merge: dict[str, Any] | None, kind: str) -> int:
        """AAI builds and tests a branch, one at a time: a build needs the memory of the PC."""
        branch, repo = merge["source"] if merge else team["integration_branch"], self.repo(team)
        commands = self._verify(team, task) if task else self.technology(team["project_id"])["verify"]
        cid = self._new_check(team, task, merge, kind if commands else "documents", branch, repo.sha(branch), " && ".join(" ".join(c) for c in commands))
        if not commands:
            why = self._work_problem(team, task) if task else None
            self._end_check(team, cid, "failed" if why else "passed", why or "The documents are complete.")
            return cid
        folder = repo.open(branch)
        self._live.add(cid)

        def work() -> None:
            try:
                with self._checking:
                    result = self._commands(team, folder, commands)
                self._end_check(team, cid, *result)
            except Exception as e:  # recorded: never a pass
                self._end_check(team, cid, "error", f"The check could not run: {type(e).__name__}: {e}")
            finally:
                self._live.discard(cid)
                self._wake.set()
        if self.inline:
            work()
        else:
            threading.Thread(target=work, name=f"team-check-{cid}", daemon=True).start()
        return cid

    def _new_check(self, team: dict[str, Any], task: dict[str, Any] | None, merge: dict[str, Any] | None, kind: str, branch: str, sha: str, command: str) -> int:
        cur = self.db.execute("INSERT INTO team_checks (team_id, team_task_id, merge_id, defect_id, kind, branch, commit_sha, status, command, started_at)"
                              " VALUES (?,?,?,?,?,?,?,?,?,?)", (team["id"], task["id"] if task else None, merge["id"] if merge else None,
                                                              task["defect_id"] if task else None, kind, branch, sha, "running", command, now_iso()))
        return int(cur.lastrowid)

    def _commands(self, team: dict[str, Any], folder: Path, commands: list[list[str]]) -> tuple[str, str, bool]:
        cfg = self.orch.harness_cfg
        policy = Policy(folder, {"run_command"}, set(cfg.get("allowed_executables", [])), int(cfg.get("command_timeout_seconds", 600)),
                        int(cfg.get("max_output_chars", 20000)), limits=Limits.of(cfg))
        policy.interrupted = lambda: self.orch.kill_switch() or self._stop.is_set()
        if cfg.get("reuse_results", True):
            policy.results = ResultCache(self.db, folder, team["project_id"], None, hours=float(cfg.get("reuse_results_hours", 12)))
        gate = prereq_gate.check(commands, policy.command_env(), workspace=folder)
        if gate["missing"]:
            return "error", prereq_gate.guidance(gate["missing"], gate.get("auto_install")), False
        out, reused = [], True
        for argv in commands:
            r = run_argv(policy, argv)
            out.append(f"$ {' '.join(argv)}\n{r.output}")
            reused = reused and bool(r.data.get("reused"))
            if not r.ok:
                return "error" if policy.interrupted() or prereq_gate.is_environment_failure(r.output) else "failed", "\n\n".join(out), False
        return "passed", "\n\n".join(out), reused

    def _end_check(self, team: dict[str, Any], cid: int, status: str, output: str, reused: bool = False) -> None:
        self._set("team_checks", cid, status=status, output=redact_text(output)[-20000:], reused=int(reused), finished_at=now_iso())
        c = self.db.one("SELECT c.*, t.code FROM team_checks c LEFT JOIN team_tasks t ON t.id=c.team_task_id WHERE c.id=?", (cid,))
        self.log(team["project_id"], "team.check", f"team_check:{cid}", result=status, check=c["kind"], branch=c["branch"],
                 commit=(c["commit_sha"] or "")[:12], task=c["code"])

    def _checked(self, team: dict[str, Any], task: dict[str, Any], merge: dict[str, Any]) -> bool:
        check = self.db.one("SELECT * FROM team_checks WHERE merge_id=? ORDER BY id DESC LIMIT 1", (merge["id"],))
        if check and check["status"] == "running" and check["id"] in self._live:
            return False
        if not check or check["status"] == "running":  # AAI stopped while it ran
            if check:
                self._set("team_checks", check["id"], status="error", output="AAI stopped during this check. It ran again.", finished_at=now_iso())
            self._start_check(team, task, merge, "build_test")
            return self.inline
        if check["status"] == "error":
            if self.orch.kill_switch() or self._stop.is_set():
                return False
            if task["data"].get("check_error") != check["output"][:300]:  # once more; the same error again is for a person
                task["data"]["check_error"] = check["output"][:300]
                self._set("team_tasks", task["id"], data=task["data"])
                self._set("team_merges", merge["id"], status="open", updated_at=now_iso())
                return True
            self._set("team_merges", merge["id"], status="needs_checks", updated_at=now_iso())
            self._status(task, "blocked", reason=f"The build and tests cannot run on this PC: {check['output'][:1200]}")
            self.tell(team, f"{task['code']}: the build cannot run on this PC", check["output"][:1000])
            return False
        if task["data"].pop("check_error", None):
            self._set("team_tasks", task["id"], data=task["data"])
        if task["kind"] in plan.TEST_KINDS:
            return self._tests_checked(team, task, merge, check)
        if check["status"] == "failed":
            self.tell(team, f"{task['code']}: build or tests failed", check["output"][-600:], important=False)
            self._attempt_failed(team, task, "AAI ran the checks on your branch, together with the newest accepted work of the others, and they failed:\n"
                                 + check["output"][-5000:])
            return False
        gate = task["data"].get("gate")
        nxt = "approved" if merge["verdict"].startswith("approve") else "waiting_approval" if gate else "review"
        self._set("team_tasks", task["id"], checked_at=now_iso(), review_status="approval" if gate else "review")
        self._set("team_merges", merge["id"], status=nxt, updated_at=now_iso())
        return True

    # --- review -------------------------------------------------------------------
    def _reviewer(self, team: dict[str, Any], task: dict[str, Any], author: int | None) -> dict[str, Any] | str:
        """A member who did not write it: "busy" when all who could are at work, "none" when the team has nobody else (the
        review agent of AAI does it then)."""
        order = ("developer", "solution_architect", "tester", "qa_automation") if task["kind"] in plan.CODE_KINDS | {"devops"} else \
            ("business_analyst", "solution_architect", "tester", "technical_writer", "developer")
        wrote = {r["member_id"] for r in self.db.query("SELECT member_id FROM team_task_runs WHERE team_task_id=? AND kind IN ('work','rework','resolve')",
                                                       (task["id"],))} | {author}
        able = [m for m in self.members(team["id"]) if m["status"] == "active" and m["base"] in order and m["id"] not in wrote]
        free, load = {m["id"] for m in self._free(team["id"])}, self._load(team["id"])
        ready = sorted((m for m in able if m["id"] in free), key=lambda m: (order.index(m["base"]), load.get(m["code"], 0), m["code"]))
        return ready[0] if ready else "busy" if able else "none"

    def _review(self, team: dict[str, Any], task: dict[str, Any], merge: dict[str, Any]) -> bool:
        if self.db.one(f"SELECT id FROM team_task_runs WHERE merge_id=? AND kind='review' AND status IN {OPEN}", (merge["id"],)):  # nosec B608 - fixed text
            return False
        found = self._reviewer(team, task, merge["member_id"])
        if found == "busy":
            return False
        reviewer = found if isinstance(found, dict) else None
        name = f"{reviewer['name']} ({reviewer['code']}), {reviewer['role_name']}" if reviewer else "the independent reviewer of AAI"
        doc = task["data"].get("document") or (ARTIFACTS[task["data"]["artifact"]] if task["data"].get("artifact") else "")
        text = brief.review(task, name, merge["files"], self.repo(team).diff(merge["target"], merge["source"], 12000),
                            "" if task["kind"] in plan.CODE_KINDS else doc)
        self._run(team, task, reviewer, "review", merge["source"], text, "code_review", merge_id=merge["id"])
        self._set("team_merges", merge["id"], reviewer_id=reviewer["id"] if reviewer else None, updated_at=now_iso())
        self.tell(team, f"{task['code']}: {reviewer['code'] if reviewer else 'AAI'} reviews it", important=False)
        return False

    def agent_verdict(self, run: dict[str, Any], verdict: str, findings: str) -> None:
        if run["kind"] not in ("review", "retest"):
            raise TeamError("This task is not a review.")
        if verdict not in ("approve", "changes") or verdict == "changes" and len(findings.strip()) < 10:
            raise TeamError("The verdict is approve or changes. Write what must change: file, line and correction.")
        self._set("team_task_runs", run["id"], result={"verdict": verdict, "findings": redact_text(findings)[:8000]})

    @staticmethod
    def _verdict(run: dict[str, Any], agent: dict[str, Any]) -> tuple[str, str]:
        """The verdict of a review: from the tool, else from the last words of the agent. Without one it is no approval."""
        given = loads(run["result"], {})
        text = str((agent["result"] or {}).get("summary") or "")
        if given.get("verdict"):
            return given["verdict"], given.get("findings") or text[:2000]
        if "VERDICT: FAIL" in text.upper():
            return "changes", text[:8000]
        return ("approve" if agent["status"] == "succeeded" and "VERDICT: PASS" in text.upper() else ""), text[:8000]

    def _review_ended(self, team: dict[str, Any], task: dict[str, Any], run: dict[str, Any], agent: dict[str, Any]) -> None:
        merge = self.merge(run["merge_id"])
        if merge["status"] != "review":
            return
        verdict, findings = self._verdict(run, agent)
        if verdict:
            return self._decide(team, task, merge, verdict, findings, self.code(run["member_id"]) or REVIEWER)
        if self.db.one("SELECT COUNT(*) AS n FROM team_task_runs WHERE merge_id=? AND kind='review'", (merge["id"],))["n"] % 3 == 0:
            self._set("team_merges", merge["id"], status="needs_person", review_notes="Three reviews ended without a verdict.", updated_at=now_iso())
            self._status(task, "blocked", reason="Three reviews ended without a verdict. Review the change yourself on the Code integration page.")
            self.tell(team, f"{task['code']} needs your review", page="team-code")
        return None

    def _decide(self, team: dict[str, Any], task: dict[str, Any], merge: dict[str, Any], verdict: str, findings: str, who: str) -> None:
        self.log(team["project_id"], "team.review", f"team_merge:{merge['id']}", by=who, result=verdict, task=task["code"], branch=merge["source"],
                 commit=(merge["head_sha"] or "")[:12], findings=findings[:600])
        cols = {"reviewed_by": who, "review_notes": findings[:8000], "updated_at": now_iso()}
        if verdict != "approve":
            self._set("team_merges", merge["id"], verdict="changes", **cols)
            return self._attempt_failed(team, task, f"{who} reviewed your work and asks for changes:\n{findings}")
        if team["settings"]["owner_merges"]:  # a person has the last word on every merge
            self._set("team_merges", merge["id"], status="waiting_approval", **cols)
            return None
        self._set("team_merges", merge["id"], status="approved", verdict=f"approve {self._content(self.repo(team), merge['source'], merge['files'])}", **cols)
        self._status(task, "approved", by=who, approved_at=now_iso(), review_status="approved")
        return None

    def _approval(self, team: dict[str, Any], task: dict[str, Any], merge: dict[str, Any]) -> bool:
        """A person approves documents (and every merge, when the team is set up so). The approval counts for this content."""
        mark = self._content(self.repo(team), merge["source"], merge["files"])
        a = self.approvals.get(merge["approval_id"]) if merge["approval_id"] else None
        if not a or a["artifact_hash"] != mark or a["status"] in ("invalidated", "expired"):
            aid = self.approvals.request(project_id=team["project_id"], stage=task["data"].get("gate") or "change_request", title=f"{task['code']} {task['title']}",
                                         artifact_ref=f"team_merge:{merge['id']}", artifact_sha=mark, requested_by=f"team:{team['id']}")
            self._set("team_merges", merge["id"], approval_id=aid)
            a = self.approvals.get(aid)
            if a["status"] == "pending":
                self.tell(team, f"{task['code']} {task['title']} waits for your approval", page="approvals")
        if a["status"] == "approved":
            by = "automatic" if a.get("automatic") else ", ".join(d["username"] for d in a["decisions"])
            self.log(team["project_id"], "team.approve", f"team_merge:{merge['id']}", task=task["code"], approved_by=by, approval=a["id"])
            self._set("team_merges", merge["id"], status="approved", verdict=f"approve {mark}", reviewed_by=by, updated_at=now_iso())
            self._status(task, "approved", approved_at=now_iso(), review_status="approved")
            return True
        if a["status"] == "rejected":
            why = " ".join(d["comment"] or "" for d in a["decisions"] if d["decision"] == "reject")
            self._set("team_merges", merge["id"], verdict="changes", review_notes=why, approval_id=None, updated_at=now_iso())
            self._attempt_failed(team, task, f"A person reviewed it and asks for changes: {why}")
        return False

    # --- merge ----------------------------------------------------------------------
    def _accept(self, team: dict[str, Any], task: dict[str, Any], merge: dict[str, Any]) -> bool:
        repo, target = self.repo(team), merge["target"]
        if repo.sha(target) != merge["base_sha"] or repo.sha(merge["source"]) != merge["head_sha"]:
            self._set("team_merges", merge["id"], status="open", updated_at=now_iso())  # others were faster: bring in, check again
            return True
        who = self.code(merge["member_id"]) or PM
        sha = repo.accept(target, merge["source"], f"Merge {task['code']} {task['title']} ({who})", PM)
        self._set("team_merges", merge["id"], status="merged", merged_sha=sha, merged_at=now_iso(), updated_at=now_iso())
        if repo.tree(sha) == repo.tree(merge["head_sha"]) and (commands := self._verify(team, task)):
            cid = self._new_check(team, task, merge, "regression", target, sha, " && ".join(" ".join(c) for c in commands))
            self._end_check(team, cid, "passed", "The merged files are exactly the files that were built and tested on the branch, with the newest"
                            " integration branch in it. That result counts.", True)
        self.log(team["project_id"], "team.merge", f"team_merge:{merge['id']}", task=task["code"], title=task["title"], member=who, branch=merge["source"],
                 target_branch=target, commit=sha[:12], files=len(merge["files"]))
        self._merged(team, task, self.merge(merge["id"]))
        return False

    def _merged(self, team: dict[str, Any], task: dict[str, Any], merge: dict[str, Any]) -> None:
        repo, ctx, target = self.repo(team), team["context"], team["integration_branch"]
        self._status(task, "completed", completed_at=now_iso(), review_status="merged", by=self.code(task["member_id"]) or PM)
        self.tell(team, f"{task['code']} {task['title']} is finished", important=False)
        repo.close(merge["source"])
        mine = merge["files"] if task["kind"] in plan.TEST_KINDS else task["data"].get("locked") or []
        ctx["tester_files"] = sorted({*(ctx.get("tester_files") or []), *(f for f in mine if not f.startswith("docs/"))})
        if plan.CONTRACTS in merge["files"]:
            ctx["contract_version"] = n = int(ctx.get("contract_version") or 0) + 1
            self._decide_and_remember(team, f"API contracts, version {n}", f"{task['code']} {task['title']}: {plan.CONTRACTS}", f"member:{PM}")
            if n > 1:
                self._send(team, PM, "ALL", "interface_change", f"The API contracts changed (version {n}). Read {plan.CONTRACTS} again before you go on.", task["id"])
        self._keep(team)
        if task["kind"] in plan.CODE_KINDS:
            self._write_plan(team, repo, target)
        if task["kind"] == "fix" and task["defect_id"]:
            self._fixed(team, task)
        self._index(team, repo.open(target))

    def _index(self, team: dict[str, Any], folder: Path) -> None:
        """The search and the project pages know the accepted work. It is a help, so its failure stops nothing."""
        try:
            self.orch.knowledge.index(team["project_id"], folder, embed=False)
        except Exception as e:
            self.log(team["project_id"], "team.index", f"team:{team['id']}", result="failed", reason=f"{type(e).__name__}: {e}"[:300])

    def _write_plan(self, team: dict[str, Any], repo: TeamRepo, target: str) -> None:
        """docs/aai/dev_plan.json, which other parts of AAI read (traceability, the Java templates), follows the real state."""
        try:
            old = {str(i.get("id")): i for i in json.loads(repo.text(target, brief.PLAN_FILE) or "[]") if isinstance(i, dict)}
        except ValueError:
            old = {}
        items = []
        for t in self.tasks(team["id"], "AND kind IN ('develop','foundation','database') AND status<>'cancelled'"):
            iid, m = str(t["data"].get("item") or t["data"].get("slug") or t["code"]), self.merge_of(t["id"])
            if t["review_status"] == "taken over" and iid in old:
                items.append(old[iid])
                continue
            files = [f for f in m["files"] if not f.startswith("docs/")] if m and m["status"] == "merged" else []
            items.append({"id": iid, "title": t["title"], "status": "done" if files else "todo", "stories": t["stories"], "depends_on": [],
                          "files": [f for f in files if not brief.is_test(f)] or files, "tests": [f for f in files if brief.is_test(f)]})
        items += [i for iid, i in old.items() if i.get("status") == "later" and iid not in {x["id"] for x in items}]  # left for a person
        repo.write(target, {brief.PLAN_FILE: json.dumps(items, indent=2, ensure_ascii=False) + "\n"}, "Plan: progress of the team")
