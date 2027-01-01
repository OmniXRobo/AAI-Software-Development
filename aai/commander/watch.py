"""AAI Commander follows its orders: it collects what the agents deliver, sends failed work back with the reason, has defects
corrected and tested again, and tells the person what really happened. It never calls work finished that is not proven."""

from __future__ import annotations

import time
from typing import Any

from ..orchestrator.engine import OrchestratorError
from ..pipeline.engine import PipelineError
from ..security.rbac import PIPELINE_DECIDERS
from . import planner
from .orders import Orders
from .status import BAD, OPEN, PHASES, TEST_STAGES, verdict
from .words import say, word

MAX_RETRIES, MAX_ROUNDS = 2, 3
PHASE_OF = {k: (en, ar) for _, en, ar, keys, _ in PHASES for k in keys}


class Watch:
    def __init__(self, f: Any, orders: Orders) -> None:
        self.f, self.db, self.orders, self.store, self.releases, self.status = f, f.db, orders, orders.store, orders.releases, orders.status
        self.library: Any = None
        self.patience = 15.0  # seconds

    def order(self, o: dict[str, Any]) -> list[str]:
        """One look at a working order. Returns what is new for the person."""
        said: list[str] = []
        d = o["data"]
        self._report(o)
        open_ = self._tasks(o, said)
        if d.get("manual") and not open_:
            self._manual(o, said)
            open_ = d["manual"]["status"] == "waiting"
        if d.get("release"):
            open_ = self._release(o, said, open_) or open_
        if d.get("pipeline"):
            open_ = self._delivery(o, said) or open_
        if not open_ and o["status"] == "working":
            bad = d.get("problem") or d.get("step_failed")
            o["status"] = "attention" if bad else "done"
            if not bad and (d.get("tasks") or d.get("release")):
                said.append(self._summary(o))
        self.store.save_order(o)
        return said

    # ------------------------------------------------------------------ what agents reported
    def _report(self, o: dict[str, Any]) -> None:
        """Results and failures of the agents go into the message history once, in their own words."""
        d = o["data"]
        ids = list(d.get("tasks") or [])
        if d.get("pipeline"):
            ids += [r["id"] for r in self.db.query("SELECT id FROM tasks WHERE created_by=? ORDER BY id", (f"pipeline:{d['pipeline']}",))]
        told = d.setdefault("told", {})
        for tid in ids:
            row = self.db.one("SELECT status, attempts, finished_at FROM tasks WHERE id=?", (tid,))
            if not row or row["status"] not in ("succeeded", "failed", "blocked", "cancelled"):
                continue
            mark = f"{row['status']}:{row['finished_at']}"
            if told.get(str(tid)) == mark:
                continue
            told[str(tid)] = mark
            t = self.f.orchestrator.task(tid)
            body = (t.get("result") or {}).get("summary") if row["status"] == "succeeded" else t["error"]
            self.store.note(t["project_id"], t["agent_id"], "commander", {"succeeded": "result", "cancelled": "cancelled"}.get(row["status"], "failure"), str(body or row["status"]), order_id=o["id"], task_id=tid)

    # ------------------------------------------------------------------ tasks
    def _problem(self, o: dict[str, Any], said: list[str], why: str) -> None:
        o["data"]["problem"] = why[:1500]
        said.append(say(o["language"], "attention", title=o["title"], why=why))

    def _tasks(self, o: dict[str, Any], said: list[str]) -> bool:
        """True while something is still to be done. Corrects failures within limits."""
        d, lang = o["data"], o["language"]
        rows = [self.f.orchestrator.task(t) for t in dict.fromkeys(d.get("tasks") or [])]
        if d.get("problem"):
            return any(t["status"] in ("queued", "running", "pause_requested", "cancel_requested") for t in rows)
        for t in rows:
            if t["status"] != "failed":
                continue
            tries = d.setdefault("retries", {})
            n = tries.get(str(t["id"]), 0)
            why = str(t["error"] or "no reason given")
            if n >= MAX_RETRIES or "not configured in this build" in why:
                self._problem(o, said, say(lang, "gave_up", agent=self.status.name(t["agent_id"]), task=t["title"], n=n + 1, error=why[:600]))
                return False
            tries[str(t["id"])] = n + 1
            self.orders.restart(t["project_id"], t, f"The last attempt ended with this error:\n{why[:3000]}\nFind its cause and correct it. Do not repeat the same attempt.", o)
            d.get("told", {}).pop(str(t["id"]), None)
            said.append(say(lang, "correct_failed", agent=self.status.name(t["agent_id"]), title=t["title"], error=why[:200], round=n + 1, max=MAX_RETRIES))
            return True
        blocked = [t for t in rows if t["status"] == "blocked"]
        for t in blocked:
            deps = [self.f.orchestrator.task(x)["status"] for x in t["depends_on"]]
            if t["depends_on"] and not any(s in (*BAD, "cancelled") for s in deps):  # what it waited for goes on again
                self.f.orchestrator.control(t["id"], "retry", "commander")
                return True
        if blocked and not any(t["status"] in OPEN for t in rows):
            if any(t["status"] == "cancelled" for t in rows):
                d["problem"] = "cancelled"
                return False
            self._problem(o, said, say(lang, "gave_up", agent=self.status.name(blocked[0]["agent_id"]), task=blocked[0]["title"], n=blocked[0]["attempts"], error=str(blocked[0]["error"])[:600]))
            return False
        if any(t["status"] in OPEN for t in rows):
            return True
        return self._tested(o, said, rows)

    def _tested(self, o: dict[str, Any], said: list[str], rows: list[dict[str, Any]]) -> bool:
        """Every test task has an outcome that something proves, or the work goes back."""
        d, lang = o["data"], o["language"]
        settled = d.setdefault("settled", {})
        bad: list[tuple[dict[str, Any], list[str]]] = []
        for t in rows:
            if t["status"] != "succeeded" or t["stage"] not in TEST_STAGES or t["agent_id"] not in planner.TESTERS or settled.get(str(t["id"])):
                continue
            state, proof, found = verdict(self.db, t)
            if state == "passed":
                settled[str(t["id"])] = "passed"
            elif state == "failed":
                settled[str(t["id"])] = "failed"
                bad.append((t, found))
            else:
                self._problem(o, said, say(lang, "tests_none", agent=self.status.name(t["agent_id"])))
                return False
        if not bad:
            return False
        rounds = d["rounds"] = d.get("rounds", 0) + 1
        defects = [x for _, found in bad for x in found]
        if rounds > MAX_ROUNDS or d.get("only_test") and not d.get("correct", True):
            self._problem(o, said, say(lang, "defects_left", n=len(defects), max=MAX_ROUNDS))
            return False
        fixer = "debugging_self_healing"
        text = "The testers found these defects. Reproduce each one, correct its cause and add a test that fails without the correction:\n" + "\n".join(f"- {x}" for x in defects)
        for t, _ in bad:
            text += f"\n\nReport of task #{t['id']} ({self.status.name(t['agent_id'])}):\n{str((t.get('result') or {}).get('summary') or '')[:3000]}"
        step = o["steps"][-1]
        fix = self.orders.add_tasks(o, step, [fixer], title=f"Correct {len(defects)} defects, round {rounds}", text=text, after=[])
        again: list[int] = []
        for t, _ in bad:  # the same tester checks it, not the one who corrected it
            kind = next((k for k, a in planner.TEST_AGENTS.items() if a == t["agent_id"]), "functional")
            again += self.orders.add_tasks(o, step, [t["agent_id"]], title=f"Test again, round {rounds}", text=f"Check that these defects are corrected, and that nothing else broke:\n{chr(10).join('- ' + x for x in defects)}", after=fix, kinds={t["agent_id"]: kind})
            self.db.execute("UPDATE defects SET status='in_progress', fix_task_id=? WHERE task_id=? AND status='open'", (fix[0], t["id"]))
        if d.get("release"):
            r = self.releases.get(d["release"])
            self.releases._set(r["id"], r["status"], after=again)
        said.append(say(lang, "correcting", n=len(defects), agent=self.status.name(fixer), round=rounds, max=MAX_ROUNDS))
        return True

    # ------------------------------------------------------------------ deployments, manual
    def _release(self, o: dict[str, Any], said: list[str], tasks_open: bool) -> bool:
        d, lang = o["data"], o["language"]
        r = self.releases.get(d["release"])
        env, state, res = word(lang, "env", r["environment"]), r["status"], r["result"]
        if d.get("problem") and state in ("waiting_tests", "held"):  # never deploy what is not tested
            self.releases._set(r["id"], "cancelled", why="The tests before it did not pass.")
            return False
        ready = not tasks_open and not d.get("problem")
        if state == "waiting_tests" and bool(res.get("unproven")) == ready:
            self.releases._set(r["id"], state, unproven=not ready)
        if state in ("waiting_tests", "deploying", "held"):
            return True
        if state == "waiting_approval":
            if d.get("asked") != r["approval_id"]:
                d["asked"] = r["approval_id"]
                a = self.f.approvals.get(r["approval_id"])
                if a["status"] == "pending":
                    said.append(say(lang, "release_waits", env=env, who=", ".join(self.f.approvals.approvers(a)) or "-"))
            return True
        if d.get("release_told") != f"{r['id']}:{state}":
            d["release_told"] = f"{r['id']}:{state}"
            if state == "succeeded":
                said.append(say(lang, "rolled_back" if r["kind"] == "rollback" else "released", env=env, url=res.get("url"), health=res.get("health")))
            elif state == "rejected":
                self._problem(o, said, say(lang, "release_rejected", env=env, why=res.get("why") or ""))
            elif state == "failed":
                self._problem(o, said, say(lang, "release_failed", env=env, why=res.get("why") or f"{res.get('health')}\n{str(res.get('output') or '')[-600:]}"))
            else:
                d["problem"] = state
        return False

    def _manual(self, o: dict[str, Any], said: list[str]) -> None:
        from ..pipeline import manual
        from ..pipeline.manual_video import make_video
        d, lang, pid = o["data"], o["language"], o["project_id"]
        if d["manual"]["status"] != "waiting" or d.get("problem"):
            d["manual"]["status"] = "stopped" if d["manual"]["status"] == "waiting" else d["manual"]["status"]
            return
        ws, pipes, name = self.f.orchestrator.workspace(pid), self.f.pipelines, self.f.orchestrator.project(pid)["name"]
        video = None
        if d["manual"]["video"] and pipes.speech is not None and pipes.render_png is not None:
            def video(**kw: Any) -> dict[str, Any]:
                return make_video(synthesize=pipes.speech.synthesize, render=pipes.render_png, theme=dict(pipes.design_defaults or {}), rate=1.0, **kw)
        try:
            res = manual.publish(ws, title=f"{name}: user manual", titles={"en": f"{name}: user manual", "ar": f"{name}: دليل المستخدم"}, pdf=pipes.pdf, video=video)
            what = [f"{lg.upper()}" + (" PDF" if res["manuals"][lg]["pdf"] else " HTML") + (f", video {res['videos'][lg]['seconds']} s" if lg in res["videos"] else "") for lg in res["languages"]]
            if not what:
                raise ValueError("docs/aai/USER_MANUAL.md was not written.")
            d["manual"]["status"] = "done"
            said.append(say(lang, "manual_done", what="; ".join(what)))
            errors = {k: v for k, v in (res.get("video_errors") or {}).items()} if d["manual"]["video"] else {}
            if d["manual"]["video"] and (errors or video is None):
                self._problem(o, said, "Video: " + ("; ".join(f"{k}: {v}" for k, v in errors.items()) or "no offline voice or browser is installed"))
            if self.library:
                self.library.scan_project(pid)
        except Exception as e:  # the PDF needs a browser: the real reason goes to the person
            d["manual"]["status"] = "failed"
            self._problem(o, said, str(e)[:600])

    # ------------------------------------------------------------------ a delivery
    def _delivery(self, o: dict[str, Any], said: list[str]) -> bool:
        """Milestones of the delivery. It corrects its own steps; Commander tells when a phase is done or a person is needed."""
        d, lang = o["data"], o["language"]
        p = self.f.pipelines.get(d["pipeline"])
        seen = d.setdefault("seen", {})
        if d.get("owner_of") is None:  # several orders can look at one delivery: only the newest one talks about it
            d["owner_of"] = p["id"]
        newer = [x for x in self.store.orders(status=("working",), project_id=o["project_id"]) if x["id"] > o["id"] and x["data"].get("pipeline") == p["id"]]
        if newer:
            d["pipeline"] = None
            return False
        self._technology(p, o)
        done_now, again = [], []
        for _, en, ar, keys, _k in PHASES:
            states = [s["status"] for s in p["stages"] if s["key"] in keys]
            done = bool(states) and all(s in ("succeeded", "skipped") for s in states)
            title = ar if lang == "ar" else en
            if done and not seen.get(en) and not seen.get("told:" + en):  # every phase is announced once, not after each correction
                done_now.append(title)
                seen["told:" + en] = True
            if seen.get(en) and not done and not seen.get("again:" + en):
                again.append(title)
                seen["again:" + en] = True
            seen[en] = done
        if done_now and "first" in seen and p["status"] != "completed":
            said.append(" ".join(say(lang, "phase_done", phase=x) for x in done_now))
        if again:
            said.append(say(lang, "phase_again", phase=", ".join(again)))
        seen["first"] = True
        for s in p["stages"]:
            mark = f"{s['status']}:{s['approval_id'] or ''}:{p['cycle']}"
            old = seen.get("s:" + s["key"])
            if s["status"] in ("waiting", "failed", "blocked"):
                if old == mark:
                    continue
                if s["status"] != "waiting":  # the delivery corrects many failures by itself: only one that stays is told
                    first = seen.get("f:" + s["key"]) or [mark, time.time()]
                    fresh = "f:" + s["key"] not in seen or first[0] != mark
                    seen["f:" + s["key"]] = [mark, time.time()] if fresh else first
                    if fresh or time.time() - first[1] < self.patience:
                        continue
                seen["s:" + s["key"]] = mark
                if s["status"] == "waiting":
                    w = [x for x in self.status.waiting(o["project_id"], p) if x["id"] == s["approval_id"] or x["stage"] == s["key"]]
                    said.append(say(lang, "delivery_waits", stage=s["title"], who=", ".join(str(x).replace("_", " ") for x in (w[0]["who"] if w else [])) or "-"))
                else:
                    said.append(say(lang, "delivery_failed", stage=s["title"], why=str(s["message"] or "")[:800]))
        if p["status"] == "completed":
            said.append(say(lang, "delivery_done", name=self.f.orchestrator.project(o["project_id"])["name"]) + " " + self._evidence(o))
            d["pipeline"] = None
            return False
        if p["status"] == "cancelled":
            d["problem"] = d.get("problem") or "cancelled"
            d["pipeline"] = None
            return False
        return True

    def _technology(self, p: dict[str, Any], o: dict[str, Any]) -> None:
        """The person named the technology in the instructions: the delivery does not ask for it a second time."""
        chosen = (p["context"].get("options") or {}).get("technology")
        stage = next((s for s in p["stages"] if s["key"] == "technology"), None)
        if not chosen or not stage or stage["status"] != "waiting" or p["status"] == "paused":
            return
        try:
            user = self.orders.user(o["username"])
            if set(user.roles) & PIPELINE_DECIDERS:
                self.f.pipelines.answer(p["id"], "technology", user=user, option_id=chosen, notes="Named in the project instructions (AAI Commander)")
        except (PermissionError, PipelineError, OrchestratorError, ValueError):
            pass  # a person answers the question on the delivery page

    # ------------------------------------------------------------------ the result
    def _evidence(self, o: dict[str, Any]) -> str:
        lang, pid = o["language"], o["project_id"]
        t = self.status.tests(pid)
        r = next((x for x in self.releases.list(pid, 5) if x["status"] == "succeeded"), None)
        out = []
        if t and t["state"] == "passed":
            out.append(say(lang, "tests_ok", evidence=t["evidence"]))
        if r:
            out.append(say(lang, "released", env=word(lang, "env", r["environment"]), url=r["result"].get("url"), health=r["result"].get("health")))
        return " ".join(out)

    def _summary(self, o: dict[str, Any]) -> str:
        lang = o["language"]
        lines = [say(lang, "done", title=o["title"])]
        for tid in dict.fromkeys(o["data"].get("tasks") or []):
            t = self.f.orchestrator.task(tid)
            if t["status"] != "succeeded":
                lines.append(say(lang, "done_by", agent=self.status.name(t["agent_id"]), summary=word(lang, "progress_word", t["status"])))
                continue
            text = " ".join(str((t.get("result") or {}).get("summary") or "").split())[:400]
            if t["agent_id"] in planner.TESTERS and t["stage"] in TEST_STAGES:
                state, proof, found = verdict(self.db, t)
                text = (say(lang, "tests_ok", evidence=proof) if state == "passed" else say(lang, "tests_bad", n=len(found))) + " " + text
            lines.append(say(lang, "done_by", agent=self.status.name(t["agent_id"]), summary=text))
        return "\n".join(lines)
