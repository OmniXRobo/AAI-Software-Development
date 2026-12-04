"""Management AI Command Center: questions across the projects a manager may see, answered from real records.

Each answer is built from database records (tasks, verification results, pipelines and their deployment and
performance evidence, approvals, blockers, meetings, defects, security findings, model usage, resource monitor and,
when connected, TFS). Every answer carries:

* ``facts``: statements with their ``status``: ``verified`` (read from a record), ``estimate`` (derived by a stated
  rule) or ``unavailable`` (AAI has no record for it), and
* ``references`` to the supporting records (with links into the application).

Recognised questions are answered without a model. Other questions are answered by the local model from a snapshot
of the same records, and that answer is labelled as a model summary.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from ..llm.types import ChatMessage, ChatRequest, LLMError
from ..storage.db import Database, dumps, now_iso

WEEK = timedelta(days=7)

INTENTS: list[tuple[str, list[str]]] = [
    ("weekly_report", ["weekly report", "management report", "generate a report", "تقرير أسبوعي", "تقرير الإدارة"]),
    ("delayed", ["delayed", "late", "behind schedule", "overdue", "متأخر", "متأخرة"]),
    ("blocked_agents", ["blocked", "stuck", "waiting", "معطل", "متوقف", "عالق", "محظور"]),
    ("approvals", ["approval", "approve", "sign-off", "موافق", "اعتماد"]),
    ("defects", ["defect", "bug", "fixed", "عيوب", "أخطاء", "خلل"]),
    ("security", ["security", "vulnerab", "risk", "أمن", "ثغر", "مخاطر"]),
    ("demo_ready", ["demonstration", "demo", "عرض"]),
    ("production_ready", ["production", "release", "go live", "الإنتاج", "إطلاق"]),
    ("technology", ["java", ".net", "php", "c#", "technology", "technologies", "تقنية", "تقنيات"]),
    ("gpu", ["gpu", "vram", "resource", "consuming", "memory", "الموارد", "الذاكرة", "كرت الشاشة"]),
    ("builds_tests", ["build", "test result", "tests", "compil", "اختبار", "بناء"]),
    ("deployments", ["deploy", "نشر"]),
    ("meetings", ["meeting", "stand-up", "standup", "اجتماع"]),
    ("agents", ["agent", "scorecard", "performance of", "وكيل", "الوكلاء"]),
    ("status", ["status", "progress", "overview", "active projects", "حالة", "تقدم", "المشاريع"]),
]


def classify(question: str) -> str | None:
    q = question.lower()
    for intent, words in INTENTS:
        for w in words:
            if re.search(r"[a-z]", w):
                if re.search(r"(?<![a-z])" + re.escape(w), q):
                    return intent
            elif w in q:
                return intent
    return None


def _fact(text: str, status: str = "verified", refs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"text": text, "status": status, "references": refs or []}


def _ref(kind: str, rid: Any, label: str, link: str | None = None) -> dict[str, Any]:
    return {"type": kind, "id": rid, "label": label, "link": link}


class CommandCenter:
    def __init__(self, db: Database, *, gateway: Any, scorecard: Any, monitor: Callable[[], dict[str, Any]],
                 connections: Any = None, tfs_client: Callable[..., Any] | None = None) -> None:
        self.db, self.gateway, self.scorecard, self.monitor = db, gateway, scorecard, monitor
        self.connections, self.tfs_client = connections, tfs_client

    # ------------------------------------------------------------------ helpers
    def _projects(self, ids: list[int] | None) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM projects ORDER BY id")
        return [r for r in rows if ids is None or r["id"] in ids]

    @staticmethod
    def _in(ids: list[int]) -> str:
        return ",".join(str(int(i)) for i in ids) or "NULL"

    # ------------------------------------------------------------------ entry
    def ask(self, question: str, *, user: str, project_ids: list[int] | None, lang: str = "en") -> dict[str, Any]:
        question = (question or "").strip()
        if not question:
            raise ValueError("Ask a question")
        if len(question) > 1000:
            raise ValueError("Question too long (limit 1,000 characters)")
        intent = classify(question)
        projects = self._projects(project_ids)
        ids = [p["id"] for p in projects]
        if intent:
            res = getattr(self, f"_q_{intent}")(projects, ids)
            res["mode"] = "records"
        else:
            res = self._model_answer(question, projects, ids, lang)
        res.update(intent=intent, question=question, scope=[p["name"] for p in projects],
                   generated_at=now_iso())
        refs = [r for f in res["facts"] for r in f["references"]]
        self.db.execute("INSERT INTO command_questions (username, question, intent, answer, references_, ts)"
                        " VALUES (?,?,?,?,?,?)", (user, question, intent, res["answer"][:4000], dumps(refs[:50]),
                                                  now_iso()))
        return res

    def history(self, user: str, limit: int = 20) -> list[dict[str, Any]]:
        return self.db.query("SELECT id, question, intent, answer, ts FROM command_questions WHERE username=?"
                             " ORDER BY id DESC LIMIT ?", (user, limit))

    @staticmethod
    def _done(answer: str, facts: list[dict[str, Any]]) -> dict[str, Any]:
        return {"answer": answer, "facts": facts}

    # ------------------------------------------------------------------ intents
    def project_status(self, p: dict[str, Any]) -> dict[str, Any]:
        pid = p["id"]
        counts = Counter({r["status"]: r["n"] for r in self.db.query(
            "SELECT status, COUNT(*) AS n FROM tasks WHERE project_id=? GROUP BY status", (pid,))})
        pipe = self.db.one("SELECT * FROM pipelines WHERE project_id=? ORDER BY id DESC LIMIT 1", (pid,))
        stage = None
        if pipe:
            stage = self.db.one("SELECT key, title, status FROM pipeline_stages WHERE pipeline_id=? AND status NOT IN"
                                " ('succeeded','skipped') ORDER BY seq LIMIT 1", (pipe["id"],))
        blockers = self.db.one("SELECT COUNT(*) AS n FROM blockers WHERE project_id=? AND status='open'", (pid,))["n"]
        approvals = self.db.one("SELECT COUNT(*) AS n FROM approvals WHERE project_id=? AND status='pending'",
                                (pid,))["n"]
        return {"project": p, "tasks": dict(counts), "pipeline": pipe, "stage": stage, "blockers": blockers,
                "approvals": approvals}

    def _q_status(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        facts = []
        active = [p for p in projects if p["status"] == "active"]
        for p in active:
            s = self.project_status(p)
            t = s["tasks"]
            total = sum(t.values())
            part = (f"{p['name']}: {total} tasks ({t.get('succeeded', 0)} succeeded, {t.get('running', 0)} running,"
                    f" {t.get('queued', 0) + t.get('pending', 0)} waiting to start, {t.get('failed', 0)} failed,"
                    f" {t.get('blocked', 0) + t.get('waiting_approval', 0)} blocked or waiting for approval);"
                    f" {s['blockers']} open blockers; {s['approvals']} pending approvals")
            refs = [_ref("project", p["id"], p["name"], f"#/projects/{p['id']}")]
            if s["pipeline"]:
                part += (f"; delivery pipeline #{s['pipeline']['id']} is {s['pipeline']['status']}"
                         + (f" at '{s['stage']['title']}' ({s['stage']['status']})" if s["stage"] else ""))
                refs.append(_ref("pipeline", s["pipeline"]["id"], s["pipeline"]["title"],
                                 f"#/pipeline/{s['pipeline']['id']}"))
            facts.append(_fact(part, refs=refs))
        if not active:
            facts.append(_fact("No active projects are visible to you.", "verified"))
        return self._done(f"{len(active)} active project(s).", facts)

    def _q_delayed(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        today = datetime.now(timezone.utc).date().isoformat()
        facts = []
        for sp in self.db.query(f"SELECT * FROM sprints WHERE project_id IN ({self._in(ids)}) AND status='active'"  # nosec B608
                                " AND end_date < ?", (today,)):
            open_n = self.db.one("SELECT COUNT(*) AS n FROM tasks WHERE project_id=? AND status NOT IN"
                                 " ('succeeded','cancelled') AND created_at <= ?", (sp["project_id"], sp["end_date"] + "T23:59:59"))["n"]
            if open_n:
                facts.append(_fact(f"Sprint '{sp['name']}' of project #{sp['project_id']} ended on {sp['end_date']}"
                                   f" with {open_n} unfinished task(s).", refs=[_ref("sprint", sp["id"], sp["name"],
                                                                                     "#/standup")]))
        for st in self.db.query(f"SELECT s.*, p.project_id, p.title AS ptitle FROM pipeline_stages s JOIN pipelines p"  # nosec B608
                                f" ON p.id=s.pipeline_id WHERE p.project_id IN ({self._in(ids)}) AND p.status NOT IN"
                                " ('completed','cancelled') AND s.status IN ('failed','waiting','running')"):
            started = st["started_at"]
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(started)).days if started else 0
            if st["status"] == "failed" or age >= 3:
                facts.append(_fact(f"Pipeline '{st['ptitle']}' stage '{st['title']}' is {st['status']}"
                                   + (f" for {age} day(s)" if age else ""), "estimate" if st["status"] != "failed"
                                   else "verified", [_ref("pipeline", st["pipeline_id"], st["ptitle"],
                                                          f"#/pipeline/{st['pipeline_id']}")]))
        rule = ("Delayed means: an active sprint past its end date with unfinished tasks (verified), a failed pipeline"
                " stage (verified), or a stage running or waiting for 3 days or more (estimate).")
        if not facts:
            return self._done("No project is delayed by these rules. " + rule, [_fact(rule, "estimate")])
        return self._done(f"{len(facts)} delay signal(s). {rule}", facts)

    def _q_blocked_agents(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        facts = []
        for t in self.db.query(f"SELECT id, title, agent_id, status, error, project_id FROM tasks WHERE project_id IN"  # nosec B608
                               f" ({self._in(ids)}) AND status IN ('blocked','waiting_approval') ORDER BY id"):
            facts.append(_fact(f"{t['agent_id']} on task #{t['id']} '{t['title']}' is {t['status']}"
                               + (f": {t['error'][:200]}" if t["error"] else ""),
                               refs=[_ref("task", t["id"], t["title"], f"#/workflow/{t['id']}")]))
        for b in self.db.query(f"SELECT * FROM blockers WHERE project_id IN ({self._in(ids)}) AND status='open'"):  # nosec B608
            facts.append(_fact(f"Blocker #{b['id']} ({b['severity']}): {b['agent_id'] or 'project'} waiting on"
                               f" {b['waiting_on_type']} {b['waiting_on']}: {b['description'][:200]}",
                               refs=[_ref("blocker", b["id"], b["description"][:60], "#/blockers")]))
        return self._done(f"{len(facts)} blocked item(s)." if facts else "No agent is blocked.", facts)

    def _q_approvals(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        rows = self.db.query(f"SELECT * FROM approvals WHERE project_id IN ({self._in(ids)}) AND status='pending'"  # nosec B608
                             " ORDER BY requested_at")
        facts = [_fact(f"#{a['id']} {a['title']} (stage {a['stage']}), requested by {a['requested_by']} on"
                       f" {a['requested_at'][:10]}", refs=[_ref("approval", a["id"], a["title"], f"#/approvals/{a['id']}")])
                 for a in rows]
        return self._done(f"{len(rows)} human approval(s) pending." if rows else "No approvals are pending.", facts)

    def _q_defects(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        since = (datetime.now(timezone.utc) - WEEK).isoformat(timespec="milliseconds")
        facts = []
        fixed = self.db.query(f"SELECT * FROM defects WHERE project_id IN ({self._in(ids)}) AND fixed_at >= ?",  # nosec B608
                              (since,))
        opened = self.db.one(f"SELECT COUNT(*) AS n FROM defects WHERE project_id IN ({self._in(ids)}) AND status"  # nosec B608
                             " IN ('open','in_progress')")["n"]
        facts.append(_fact(f"{len(fixed)} defect(s) in the defect register were fixed in the last 7 days;"
                           f" {opened} are still open.", refs=[_ref("defect", d["id"], d["title"], "#/defects")
                                                              for d in fixed[:20]]))
        corrected = self.db.query(
            f"SELECT t.id, t.title FROM tasks t WHERE t.project_id IN ({self._in(ids)}) AND t.status='succeeded'"  # nosec B608
            " AND t.finished_at >= ? AND (SELECT COUNT(*) FROM task_events e WHERE e.task_id=t.id AND"
            " e.kind='verification') > 1", (since,))
        facts.append(_fact(f"{len(corrected)} agent task(s) this week failed verification and were then fixed and"
                           " verified.", refs=[_ref("task", t["id"], t["title"], f"#/workflow/{t['id']}")
                                               for t in corrected[:20]]))
        if self.connections and "tfs" in self.connections.kinds_configured():
            facts.append(_fact("TFS bugs are not counted here; open the TFS page for TFS bug queries.", "unavailable"))
        return self._done(f"{len(fixed)} defect(s) fixed this week.", facts)

    def _q_security(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        facts, ranking = [], []
        weights = {"critical": 10, "high": 5, "medium": 2, "low": 1}
        for p in projects:
            scan = self.db.one("SELECT * FROM security_scans WHERE project_id=? AND status='completed' ORDER BY id"
                               " DESC LIMIT 1", (p["id"],))
            if not scan:
                facts.append(_fact(f"{p['name']}: no security scan yet.", "unavailable"))
                continue
            sev = Counter(r["severity"] for r in self.db.query(
                "SELECT severity FROM security_findings WHERE scan_id=? AND status='open'", (scan["id"],)))
            score = sum(weights.get(k, 1) * v for k, v in sev.items())
            ranking.append((score, p, scan, sev))
        ranking.sort(key=lambda x: -x[0])
        for score, p, scan, sev in ranking:
            facts.append(_fact(f"{p['name']}: risk score {score} from scan #{scan['id']} on {scan['started_at'][:10]}"
                               f" (open findings: " + ", ".join(f"{v} {k}" for k, v in sev.items()) + ")" if sev else
                               f"{p['name']}: no open findings in scan #{scan['id']}.",
                               refs=[_ref("security_scan", scan["id"], p["name"], "#/security")]))
        top = ranking[0][1]["name"] if ranking and ranking[0][0] else None
        rule = "Risk score = 10 per critical, 5 per high, 2 per medium, 1 per low open finding of the latest scan."
        facts.append(_fact(rule, "estimate"))
        return self._done(f"Highest security risk: {top}." if top else "No open security findings in scanned"
                          " projects.", facts)

    def _stage_done(self, ids: list[int], key: str) -> list[dict[str, Any]]:
        return self.db.query(f"SELECT p.id, p.title, p.project_id, p.status, s.finished_at, s.evidence FROM pipelines p"  # nosec B608
                             f" JOIN pipeline_stages s ON s.pipeline_id=p.id WHERE p.project_id IN ({self._in(ids)}) AND"
                             " s.key=? AND s.status='succeeded'", (key,))

    def _q_demo_ready(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        rows = self._stage_done(ids, "deploy_test")
        facts = [_fact(f"Pipeline '{r['title']}' is deployed on the test server since {r['finished_at'][:16]}"
                       f" ({json.loads(r['evidence'] or '{}').get('url', '')}).",
                       refs=[_ref("pipeline", r["id"], r["title"], f"#/pipeline/{r['id']}")]) for r in rows]
        return self._done(f"{len(rows)} application(s) deployed on a test server and ready to demonstrate." if rows
                          else "No application has a successful test deployment yet.",
                          facts + [_fact("Ready for demonstration = the test deployment and its health check"
                                         " succeeded.", "estimate")])

    def _q_production_ready(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        facts = []
        for r in self._stage_done(ids, "po_acceptance"):
            prod = self.db.one("SELECT status FROM pipeline_stages WHERE pipeline_id=? AND key='deploy_production'",
                               (r["id"],))
            state = prod["status"] if prod else "unknown"
            facts.append(_fact(f"Pipeline '{r['title']}' passed product owner acceptance; production deployment is"
                               f" {state}.", refs=[_ref("pipeline", r["id"], r["title"], f"#/pipeline/{r['id']}")]))
        return self._done(f"{len(facts)} application(s) accepted by the product owner." if facts else
                          "No application has passed product owner acceptance yet.",
                          facts + [_fact("Ready for production = system test, performance, manual testing and product"
                                         " owner acceptance passed; the release still needs the release manager's"
                                         " approval.", "estimate")])

    def _q_technology(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        c: Counter[str] = Counter()
        refs: dict[str, list[dict[str, Any]]] = {}
        for p in projects:
            if p["status"] != "active":
                continue
            tech = json.loads(p["technology"] or "{}")
            lang = str(tech.get("language") or tech.get("label") or "not chosen").lower()
            fam = ("Java" if "java" in lang and "script" not in lang else ".NET" if any(x in lang for x in ("c#", "csharp", ".net", "dotnet", "vb"))
                   else "PHP" if "php" in lang else "Python" if "python" in lang else lang)
            c[fam] += 1
            refs.setdefault(fam, []).append(_ref("project", p["id"], p["name"], f"#/projects/{p['id']}"))
        facts = [_fact(f"{n} active {k} project(s)", refs=refs[k]) for k, n in c.most_common()]
        return self._done(", ".join(f"{k}: {n}" for k, n in c.most_common()) or "No active projects.", facts)

    def _q_gpu(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        m = self.monitor()
        r = m.get("resources", {})
        g = r.get("gpu", {})
        facts = [_fact("GPU now: " + (f"{g.get('utilization_pct')}% busy, VRAM {g.get('used_mb')} of"
                                      f" {g.get('total_mb')} MB" if g.get("available") else "no NVIDIA GPU detected")
                       + f"; RAM {r.get('ram', {}).get('used_mb')} of {r.get('ram', {}).get('total_mb')} MB.",
                       refs=[_ref("monitor", "llm", "Local LLM Manager", "#/llm")])]
        for p in m.get("processes", []):
            if p.get("vram_mb") or p.get("rss_mb"):
                facts.append(_fact(f"Model process {p['id']}: RAM {p.get('rss_mb')} MB, VRAM {p.get('vram_mb') or '—'}"
                                   " MB.", refs=[_ref("llm_process", p["id"], p["id"], "#/llm")]))
        since = (datetime.now(timezone.utc) - WEEK).isoformat(timespec="milliseconds")
        top = self.db.query("SELECT purpose, SUM(prompt_tokens + completion_tokens) AS n, SUM(latency_ms) AS ms FROM"
                            " llm_usage WHERE ts >= ? GROUP BY purpose ORDER BY ms DESC LIMIT 5", (since,))
        for t in top:
            facts.append(_fact(f"{t['purpose']}: {int(t['ms'] or 0) // 1000} s of model time, {t['n']} tokens in the"
                               " last 7 days.", "verified"))
        facts.append(_fact("GPU use per task is not recorded (the model server is shared); model time per agent is"
                           " the closest measure.", "unavailable"))
        return self._done("Model time is the measured proxy for GPU use per agent.", facts)

    def _q_builds_tests(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        since = (datetime.now(timezone.utc) - WEEK).isoformat(timespec="milliseconds")
        rows = self.db.query(f"SELECT e.task_id, e.data, t.title FROM task_events e JOIN tasks t ON t.id=e.task_id"  # nosec B608
                             f" WHERE t.project_id IN ({self._in(ids)}) AND e.kind='verification' AND e.ts >= ?", (since,))
        ok = sum(1 for r in rows if all(x.get("ok") for x in json.loads(r["data"]).get("results", [])))
        facts = [_fact(f"{len(rows)} verification runs (builds and tests) in the last 7 days: {ok} passed,"
                       f" {len(rows) - ok} failed.", refs=[_ref("task", r["task_id"], r["title"],
                                                                f"#/workflow/{r['task_id']}") for r in rows[-20:]])]
        return self._done(facts[0]["text"], facts)

    def _q_deployments(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        rows = self.db.query(f"SELECT s.status, s.finished_at, s.evidence, s.key, p.id, p.title FROM pipeline_stages s"  # nosec B608
                             f" JOIN pipelines p ON p.id=s.pipeline_id WHERE p.project_id IN ({self._in(ids)}) AND"
                             " s.type='deploy' AND s.status IN ('succeeded','failed') ORDER BY s.finished_at DESC"
                             " LIMIT 20")
        facts = [_fact(f"{r['title']}: {r['key'].replace('deploy_', '')} deployment {r['status']} on"
                       f" {(r['finished_at'] or '')[:16]} ({json.loads(r['evidence'] or '{}').get('health', '')})",
                       refs=[_ref("pipeline", r["id"], r["title"], f"#/pipeline/{r['id']}")]) for r in rows]
        return self._done(f"{len(rows)} recent deployment(s)." if rows else "No deployments recorded.", facts)

    def _q_meetings(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        rows = self.db.query(f"SELECT * FROM meetings WHERE project_id IN ({self._in(ids)}) ORDER BY id DESC LIMIT 5")  # nosec B608
        facts = []
        for m in rows:
            s = json.loads(m["summary"] or "{}")
            facts.append(_fact(f"{m['title']} ({m['status']}, {m['created_at'][:10]})"
                               + (f": {s.get('text') or s.get('headline') or ''}"[:300] if s else ""),
                               refs=[_ref("meeting", m["id"], m["title"], f"#/standup/{m['id']}")]))
        return self._done(f"{len(rows)} recent meeting(s)." if rows else "No meetings recorded.", facts)

    def _q_agents(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        rows = self.scorecard.compute(project_ids=ids)
        facts = [_fact(f"{r['name']}: {r['assigned']} tasks, {r['verified_successful']} verified, {r['failed']} failed,"
                       f" quality {r['quality_score'] if r['quality_score'] is not None else '—'}",
                       refs=[_ref("scorecard", r["key"], r["name"], "#/scorecard")]) for r in rows[:15]]
        return self._done(f"{len(rows)} agent(s) have tasks. See the scorecard for details.", facts)

    def _q_weekly_report(self, projects: list[dict[str, Any]], ids: list[int]) -> dict[str, Any]:
        parts = [self._q_status(projects, ids), self._q_approvals(projects, ids), self._q_blocked_agents(projects, ids),
                 self._q_defects(projects, ids), self._q_builds_tests(projects, ids), self._q_deployments(projects, ids)]
        facts = [f for p in parts for f in p["facts"]]
        return self._done("Weekly management summary below. For a PDF or Excel file open Reports and choose"
                          " 'Management report'.", facts + [_fact("Download as PDF/Excel from the Reports page.",
                                                                    "verified", [_ref("report", "management",
                                                                                      "Reports", "#/reports")])])

    # ------------------------------------------------------------------ model fallback
    def snapshot(self, projects: list[dict[str, Any]], ids: list[int]) -> list[dict[str, Any]]:
        facts = []
        for q in ("status", "approvals", "blocked_agents", "delayed", "defects", "builds_tests", "deployments"):
            facts += getattr(self, f"_q_{q}")(projects, ids)["facts"]
        return facts

    def _model_answer(self, question: str, projects: list[dict[str, Any]], ids: list[int], lang: str) -> dict[str, Any]:
        facts = self.snapshot(projects, ids)
        numbered = "\n".join(f"[{i + 1}] ({f['status']}) {f['text']}" for i, f in enumerate(facts))
        system = ("You answer a manager's question using ONLY the numbered records below, which come from the AAI"
                  " database. Cite records like [3]. If the records do not answer the question, say exactly what is"
                  " not recorded. Never invent numbers. Mark anything derived as an estimate. Answer in the language"
                  " of the question, briefly.")
        try:
            resp = self.gateway.chat("command_center" if self.gateway.chain("command_center") else "default",
                                     ChatRequest(messages=[ChatMessage("system", system),
                                                           ChatMessage("user", f"<records>\n{numbered}\n</records>\n\n"
                                                                       f"Question: {question}")],
                                                 temperature=0.1, max_tokens=700))
            text = resp.content.strip()
            cited = {int(n) - 1 for n in re.findall(r"\[(\d+)\]", text)}
            used = [facts[i] for i in sorted(cited) if 0 <= i < len(facts)]
            return {"answer": text, "facts": used or facts[:10], "mode": "model_summary",
                    "note": "Written by the local model from the records listed; check the references."}
        except LLMError as e:
            return {"answer": "This question is not one of the recognised management questions and the local model"
                    f" is not available ({str(e)[:120]}). Here are the current records.", "facts": facts,
                    "mode": "records"}
