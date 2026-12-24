"""AI Stand-Up Meeting engine (completion prompt sections 8-12, 15-19).

The AI Scrum Master runs the meeting from a frozen snapshot of real execution facts taken when the meeting is
prepared. The flow is fully controlled: the cursor only moves when the manager asks for the next turn (or when an
asynchronous report is produced), every turn is stored, and agent-to-agent turns are generated only from real task
dependencies, each spoken once, so the conversation cannot loop.

Manager questions are answered from the facts (keyword intents in English and Arabic). Free-form questions go to the
local model with the facts as the only context; when no model is available the agent says so instead of guessing.
Manager instructions are permission-checked, executed through the orchestrator/pipeline and audited; anything that
changes scope becomes a change request.
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from ..security.rbac import has_permission
from ..storage.db import Database, dumps, loads, now_iso
from . import render
from .facts import FactCollector

KINDS = {"daily": "Daily Stand-Up", "sprint_planning": "Sprint Planning", "sprint_review": "Sprint Review",
         "retrospective": "Retrospective", "blocker_review": "Blocker Review", "release_readiness": "Release Readiness",
         "management": "Management Review", "async": "Asynchronous Stand-Up Report"}
KINDS_AR = {"daily": "الاجتماع اليومي", "sprint_planning": "تخطيط السبرنت", "sprint_review": "مراجعة السبرنت",
            "retrospective": "الاجتماع الاسترجاعي", "blocker_review": "مراجعة العوائق",
            "release_readiness": "جاهزية الإصدار", "management": "مراجعة الإدارة", "async": "تقرير الاجتماع غير المتزامن"}
SM = "scrum_master"

# English terms match at the start of a word ("fix" matches "fixed", not "prefix"); Arabic terms match anywhere
# because Arabic attaches prefixes such as ال and و to words.
_INTENT_TERMS: list[tuple[str, str, str]] = [
    ("help", r"help|need|wait|block|stuck|depend", r"مساعد|تحتاج|انتظ|عائق|عوائق|متوقف"),
    ("current", r"next|plan|tomorrow", r"التالي|القادم|ستعمل|خطة"),
    ("estimate", r"how long|when will|estimat|eta|finish by", r"متى|كم من الوقت|تقدير"),
    ("problems", r"fix|resolv|solved", r"أصلح|إصلاح"),
    ("problems", r"problem|issue|error|fail|bug", r"مشكل|خطأ|فشل"),
    ("current", r"working on|doing|current|progress|right now", r"تعمل|حالياً|الآن|قيد"),
    ("completed", r"complet|done|finish|did you|deliver", r"أنجز|انتهي|اكتمل|ماذا فعلت"),
    ("tests", r"test|verif", r"اختبار|تحقق"),
    ("files", r"file|changed|code", r"ملف|ملفات|كود"),
]
INTENTS: list[tuple[str, str]] = [(n, rf"\b(?:{en})|{ar}") for n, en, ar in _INTENT_TERMS]
# Questions that ask for a reason, an opinion or a comparison need the model, not a recorded-facts section.
REASONING_RX = re.compile(r"\b(?:why|how come|how did|how do|explain|what would|should|could|would you|reason|cause"
                          r"|compare|difference|recommend|suggest|risk|impact)\b|لماذا|كيف|اشرح|سبب|تقترح|توصي",
                          re.IGNORECASE)


class MeetingError(ValueError):
    pass


class MeetingEngine:
    def __init__(self, db: Database, *, blockers: Any, identities: Any, notifier: Any, orchestrator: Any,
                 pipelines: Any, connections: Any, gateway: Any, audit: Any) -> None:
        self.db, self.blockers, self.ids, self.notifier = db, blockers, identities, notifier
        self.orch, self.pipelines, self.connections, self.gateway, self.audit = (orchestrator, pipelines, connections,
                                                                                 gateway, audit)
        self.facts = FactCollector(db, blockers)
        from collections import OrderedDict
        import threading
        self._answer_cache = OrderedDict()
        self._answer_lock = threading.RLock()
        self.tfs_transport: Any = None  # tests inject a mock transport

    # --- sprints --------------------------------------------------------------------------------
    def create_sprint(self, project_id: int, *, name: str, goal: str, start_date: str, end_date: str, actor: str) -> int:
        if not name.strip():
            raise MeetingError("Sprint name is required")
        for d in (start_date, end_date):
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d or ""):
                raise MeetingError("Dates must be YYYY-MM-DD")
        if end_date < start_date:
            raise MeetingError("The sprint ends before it starts")
        self.db.execute("UPDATE sprints SET status='closed' WHERE project_id=? AND status='active'", (project_id,))
        cur = self.db.execute("INSERT INTO sprints (project_id, name, goal, start_date, end_date, status, created_by,"
                              " created_at) VALUES (?,?,?,?,?,?,?,?)",
                              (project_id, name.strip()[:120], goal.strip()[:1000], start_date, end_date, "active",
                               actor, now_iso()))
        self.audit.record(actor=actor, action="sprint.create", project_id=project_id, target=f"sprint:{cur.lastrowid}")
        return int(cur.lastrowid)

    def sprints(self, project_id: int) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM sprints WHERE project_id=? ORDER BY id DESC", (project_id,))

    def active_sprint(self, project_id: int) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM sprints WHERE project_id=? AND status='active' ORDER BY id DESC LIMIT 1",
                           (project_id,))

    # --- lifecycle --------------------------------------------------------------------------------
    def get(self, mid: int) -> dict[str, Any]:
        m = self.db.one("SELECT * FROM meetings WHERE id=?", (mid,))
        if not m:
            raise MeetingError(f"Meeting {mid} not found")
        for k in ("participants", "human_participants", "agenda"):
            m[k] = loads(m[k], [])
        m["summary"] = loads(m["summary"], {})
        return m

    def previous(self, project_id: int, before_id: int | None = None) -> dict[str, Any] | None:
        sql = ("SELECT id, period_end, kind, title FROM meetings WHERE project_id=? AND status IN ('ended','reported')"
               " AND kind IN ('daily','async')")
        params: list[Any] = [project_id]
        if before_id:
            sql += " AND id<?"
            params.append(before_id)
        return self.db.one(sql + " ORDER BY period_end DESC, id DESC LIMIT 1", params)

    def prepare(self, project_id: int, *, organizer: str, kind: str = "daily", language: str = "en",
                title: str | None = None, humans: list[str] | None = None) -> int:
        if kind not in KINDS:
            raise MeetingError(f"Unknown meeting type '{kind}'")
        if language not in ("en", "ar", "bilingual"):
            raise MeetingError("language must be en, ar or bilingual")
        self.orch.project(project_id)
        self.blockers.sync(project_id)
        prev = self.previous(project_id)
        since, until = (prev["period_end"] if prev else None), now_iso()
        last, today, earlier = since, None, 0
        if kind in ("daily", "async"):  # yesterday and today, by this computer's clock
            midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
            yesterday = (midnight - timedelta(days=1)).replace(tzinfo=None).astimezone()
            today, since = (d.astimezone(timezone.utc).isoformat(timespec="milliseconds") for d in (midnight, yesterday))
            if last is None or last < since:
                earlier = self.facts.finished_between(project_id, last, since)
        agents = self.facts.active_agents(project_id, since, until)
        agents = [a for a in agents if a in self.ids.catalog.agents and a != SM]
        facts = {a: self.facts.for_agent(project_id, a, since, until) for a in agents}
        for x in facts.values():
            x["period"]["today"] = today
        edges = [e for e in self.facts.dependency_edges(project_id) if e["from_agent"] in facts]
        seen, agenda = set(), [{"type": "open"}]
        for a in agents:
            agenda.append({"type": "agent", "agent_id": a})
            for e in edges:
                key = (e["task_id"], e["dep_id"])
                if e["from_agent"] == a and key not in seen:
                    seen.add(key)
                    agenda.append({"type": "edge", **e})
        agenda.append({"type": "close"})
        sprint = self.active_sprint(project_id)
        proj = self.orch.project(project_id)
        ttl = title or f"{KINDS[kind]} - {proj['name']}" + (f" - {sprint['name']}" if sprint else "")
        cur = self.db.execute(
            "INSERT INTO meetings (project_id, sprint_id, kind, title, organizer, status, language, previous_meeting_id,"
            " period_start, period_end, participants, human_participants, agenda, summary, created_at) VALUES"
            " (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (project_id, sprint["id"] if sprint else None, kind, ttl[:200], organizer, "ready", language,
             prev["id"] if prev else None, since, until, dumps([SM] + agents), dumps(humans or [organizer]),
             dumps(agenda), dumps({"facts": facts, "edges": edges, "muted": [], "instructions": [],
                                   "today": today, "last_meeting": last, "earlier": earlier}), now_iso()))
        mid = int(cur.lastrowid)
        self.audit.record(actor=organizer, action="meeting.prepare", project_id=project_id, target=f"meeting:{mid}",
                          details={"kind": kind, "agents": len(agents), "since": since})
        return mid

    def _langs(self, m: dict[str, Any]) -> list[str]:
        return ["en", "ar"] if m["language"] == "bilingual" else [m["language"]]

    def _turn(self, m: dict[str, Any], speaker_type: str, speaker_id: str, topic: str, texts: dict[str, str],
              evidence: list[str] | None = None) -> None:
        name = self.ids.name(speaker_id) if speaker_type == "agent" else speaker_id
        for lang, text in texts.items():
            self.db.execute("INSERT INTO meeting_turns (meeting_id, speaker_type, speaker_id, speaker_name, topic, text,"
                            " language, evidence, ts) VALUES (?,?,?,?,?,?,?,?,?)",
                            (m["id"], speaker_type, speaker_id, name, topic, text, lang, dumps(evidence or []),
                             now_iso()))

    def _set(self, mid: int, **kw: Any) -> None:
        cols = ", ".join(f"{k}=?" for k in kw)
        self.db.execute(f"UPDATE meetings SET {cols} WHERE id=?", (*[  # nosec B608 - fixed column names
            dumps(v) if isinstance(v, (dict, list)) else v for v in kw.values()], mid))

    def start(self, mid: int, *, actor: str) -> dict[str, Any]:
        m = self.get(mid)
        if m["status"] != "ready":
            raise MeetingError(f"The meeting is {m['status']}")
        self._set(mid, status="live", started_at=now_iso())
        self.audit.record(actor=actor, action="meeting.start", project_id=m["project_id"], target=f"meeting:{mid}")
        return self.advance(mid, actor=actor)

    def _require_live(self, m: dict[str, Any]) -> None:
        if m["status"] != "live":
            raise MeetingError(f"The meeting is {m['status']}" + (" (resume it first)" if m["status"] == "paused" else ""))

    def _speak(self, m: dict[str, Any], item: dict[str, Any]) -> None:
        facts, langs = m["summary"]["facts"], self._langs(m)
        if item["type"] == "open":
            n = len(facts)
            by_day = "today" in m["summary"] and m["summary"]["today"]
            texts = {lang: render.opening(lang, (KINDS_AR if lang == "ar" else KINDS)[m["kind"]], n, by_day=bool(by_day),
                                          last=m["summary"].get("last_meeting") or (None if by_day else m["period_start"]),
                                          earlier=m["summary"].get("earlier", 0)) for lang in langs}
            self._turn(m, "agent", SM, "opening", texts)
        elif item["type"] == "agent":
            f = facts[item["agent_id"]]
            per_lang = {lang: render.agent_sections(f, lang) for lang in langs}
            for i, (topic, _, ev) in enumerate(per_lang[langs[0]]):
                self._turn(m, "agent", item["agent_id"], topic, {lang: per_lang[lang][i][1] for lang in langs}, ev)
        elif item["type"] == "edge":
            a_name = self.ids.name(item["to_agent"])
            self._turn(m, "agent", item["from_agent"], "dependency",
                       {lang: render.t(lang, "edge", a=a_name, dep=render.work([item["dep_title"]], lang),
                                       t=render.work([item["task_title"]], lang)) for lang in langs},
                       [f"task:{item['task_id']}", f"task:{item['dep_id']}"])
            live = self.db.one("SELECT status FROM tasks WHERE id=?", (item["dep_id"],)) or {"status": ""}
            key = {"succeeded": "edge_done", "running": "edge_run", "failed": "edge_fail", "blocked": "edge_fail"}.get(
                live["status"], "edge_wait")
            self._turn(m, "agent", item["to_agent"], "dependency", {lang: render.t(lang, key) for lang in langs},
                       [f"task:{item['dep_id']}"])
        elif item["type"] == "close":
            s = self.stats(m)
            self._turn(m, "agent", SM, "closing", {lang: render.closing(lang, s, self._needs(m, lang)) for lang in langs})

    @staticmethod
    def _needs(m: dict[str, Any], lang: str) -> list[str]:
        """Everything the team asks of people, each once."""
        return list(dict.fromkeys(x for f in m["summary"]["facts"].values() for x in render.help_lines(f, lang)))

    def stats(self, m: dict[str, Any]) -> dict[str, int]:
        facts = m["summary"]["facts"]
        return {"completed": sum(len(f["completed"]) for f in facts.values()),
                "in_progress": sum(len(f["current"]) for f in facts.values()),
                "open_blockers": len(self.blockers.list(m["project_id"])),
                "action_items": (self.db.one("SELECT COUNT(*) AS n FROM action_items WHERE meeting_id=?", (m["id"],))
                                 or {"n": 0})["n"],
                "agents": len(facts)}

    def advance(self, mid: int, *, actor: str) -> dict[str, Any]:
        """Speak the next agenda item. Muted agents are passed over; the close item ends the meeting."""
        m = self.get(mid)
        self._require_live(m)
        muted = set(m["summary"].get("muted", []))
        cur = m["cursor"]
        while cur < len(m["agenda"]):
            item = m["agenda"][cur]
            cur += 1
            if item["type"] == "agent" and item["agent_id"] in muted:
                continue
            if item["type"] == "edge" and (item["from_agent"] in muted or item["to_agent"] in muted):
                continue
            self._speak(m, item)
            self._set(mid, cursor=cur)
            if item["type"] == "close":
                self.end(mid, actor=actor, closing_spoken=True)
            break
        return self.view(mid)

    def skip(self, mid: int, *, actor: str) -> dict[str, Any]:
        m = self.get(mid)
        self._require_live(m)
        if m["cursor"] < len(m["agenda"]) - 1:
            self._set(mid, cursor=m["cursor"] + 1)
            self._turn(m, "system", "system", "skip", {"en": "Next item skipped by " + actor})
        return self.view(mid)

    def select(self, mid: int, agent_id: str, *, actor: str) -> dict[str, Any]:
        """Let the chosen agent speak next (moves its item to the cursor)."""
        m = self.get(mid)
        self._require_live(m)
        agenda, cur = m["agenda"], m["cursor"]
        idx = next((i for i, it in enumerate(agenda) if it["type"] == "agent" and it["agent_id"] == agent_id), None)
        if idx is None:
            raise MeetingError("This agent is not a participant of the meeting")
        if idx < cur:
            agenda.insert(cur, dict(agenda[idx]))  # already spoke: speak again from the frozen facts
        else:
            agenda.insert(cur, agenda.pop(idx))
        self._set(mid, agenda=agenda)
        return self.advance(mid, actor=actor)

    def mute(self, mid: int, agent_id: str, muted: bool, *, actor: str) -> dict[str, Any]:
        m = self.get(mid)
        s = m["summary"]
        ms = set(s.get("muted", []))
        (ms.add if muted else ms.discard)(agent_id)
        s["muted"] = sorted(ms)
        self._set(mid, summary=s)
        return self.view(mid)

    def pause(self, mid: int, *, actor: str) -> dict[str, Any]:
        m = self.get(mid)
        self._require_live(m)
        self._set(mid, status="paused", paused_at=now_iso())
        return self.view(mid)

    def resume(self, mid: int, *, actor: str) -> dict[str, Any]:
        m = self.get(mid)
        if m["status"] != "paused":
            raise MeetingError("The meeting is not paused")
        from .blockers import hours_since
        self._set(mid, status="live", paused_at=None,
                  paused_seconds=m["paused_seconds"] + int(hours_since(m["paused_at"]) * 3600))
        return self.view(mid)

    def end(self, mid: int, *, actor: str, closing_spoken: bool = False) -> dict[str, Any]:
        m = self.get(mid)
        if m["status"] not in ("live", "paused", "ready"):
            raise MeetingError(f"The meeting is {m['status']}")
        if not closing_spoken and m["status"] != "ready":
            m["status"] = "live"
            self._speak(m, {"type": "close"})
        self._set(mid, status="ended" if m["status"] != "ready" else "cancelled", ended_at=now_iso(),
                  minutes_status="draft", cursor=len(m["agenda"]))
        self.audit.record(actor=actor, action="meeting.end", project_id=m["project_id"], target=f"meeting:{mid}")
        return self.view(mid)

    def async_report(self, project_id: int, *, organizer: str, language: str = "en", mid: int | None = None) -> int:
        """Produce the stand-up as a written report without a live session (all agenda items, in order)."""
        if mid is None:
            mid = self.prepare(project_id, organizer=organizer, kind="async", language=language)
        else:
            self._set(mid, kind="async")
        self._set(mid, status="live", started_at=now_iso())
        m = self.get(mid)
        for item in m["agenda"][m["cursor"]:]:
            self._speak(m, item)
        self._set(mid, status="reported", cursor=len(m["agenda"]), ended_at=now_iso(), minutes_status="draft")
        self.audit.record(actor=organizer, action="meeting.async_report", project_id=project_id,
                          target=f"meeting:{mid}")
        return mid

    # --- questions ----------------------------------------------------------------------------
    def _intent(self, q: str) -> str | None:
        ql = q.lower()
        for name, rx in INTENTS:
            if re.search(rx, ql):
                return name
        return None

    def _answer(self, m: dict[str, Any], agent_id: str, question: str, lang: str) -> tuple[str, list[str]]:
        f = m["summary"]["facts"].get(agent_id)
        if f is None:  # not an active participant: collect facts now for the same period
            f = self.facts.for_agent(m["project_id"], agent_id, m["period_start"], m["period_end"])
        sections = {topic: (text, ev) for topic, text, ev in render.agent_sections(f, lang)}
        intent = self._intent(question)
        if REASONING_RX.search(question) and intent not in ("estimate",):
            text, ok = self._llm_answer(agent_id, question, f, lang, scope=f"{m['project_id']}:{m['id']}")
            if ok or not intent:
                return text, (sections.get(intent, ("", []))[1] if intent else [])
        if intent == "help" and render.waits(f, lang):
            text, ev = sections["help"]
            return " ".join([*render.waits(f, lang), text]), ev
        if intent in sections:
            return sections[intent]
        if intent == "estimate":
            return render.estimate(f, lang), sections.get("current", ("", []))[1]
        if intent == "tests":
            return render.tests(f, lang), [f"task:{x['task_id']}" for x in f["tests"][-6:]]
        if intent == "files":
            return render.files(f, lang), [f"task:{c['task_id']}" for c in f["completed"]]
        return self._llm_answer(agent_id, question, f, lang, scope=f"{m['project_id']}:{m['id']}")[0], []

    def _llm_answer(self, agent_id: str, question: str, facts: dict[str, Any], lang: str, *, scope: str = "") -> tuple[str, bool]:
        from ..llm.types import ChatMessage, ChatRequest
        sysmsg = ("You are an AI agent answering a manager's question in a stand-up meeting. Answer ONLY from the "
                  "FACTS JSON below, which is the recorded execution history. If the facts do not contain the answer, "
                  "say that it is not recorded. Never invent tasks, results, dates or estimates. The manager is not technical: "
                  "use everyday words, describe work by what it is for, and give no task numbers, file names, commands, "
                  "program names or error messages. "
                  f"Reply in {'Arabic' if lang == 'ar' else 'English'}, in at most 4 sentences.\nFACTS:\n"
                  + json.dumps(facts, ensure_ascii=False)[:12000])
        import hashlib
        import time
        route = getattr(self.gateway, "config", {})
        key = hashlib.sha256(json.dumps([scope, agent_id, lang, question.strip(), facts, route],
                                       sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
        # Serialize only meeting reasoning; concurrent duplicate requests reuse the result.
        with self._answer_lock:
            cached = self._answer_cache.get(key)
            if cached and time.monotonic() - cached[0] < 600:
                self._answer_cache.move_to_end(key)
                return cached[1], True
            try:
                resp = self.gateway.chat(SM, ChatRequest([ChatMessage("system", sysmsg), ChatMessage("user", question)],
                                                         temperature=0.0, max_tokens=300))
                text = (resp.content or "").strip()
                if text:
                    self._answer_cache[key] = (time.monotonic(), text)
                    self._answer_cache.move_to_end(key)
                    while len(self._answer_cache) > 128:
                        self._answer_cache.popitem(last=False)
                    return text, True
            except Exception:
                pass
        return render.t(lang, "no_llm"), False

    def ask(self, mid: int, *, actor: str, question: str, target: str = "all") -> dict[str, Any]:
        m = self.get(mid)
        self._require_live(m)
        question = question.strip()[:2000]
        if not question:
            raise MeetingError("Question is empty")
        lang = m["language"] if m["language"] != "bilingual" else (
            "ar" if re.search(r"[؀-ۿ]", question) else "en")
        self._turn(m, "human", actor, "question", {lang: question}, [f"target:{target}"])
        targets = [a for a in m["participants"] if a != SM] if target == "all" else [target]
        # A broadcast reasoning question costs ONE call, not one call per participant/language.
        intent = self._intent(question)
        reasoning = bool(REASONING_RX.search(question)) and intent != "estimate"
        if target == "all" and (reasoning or not intent):
            facts = {}
            for a in targets:
                f = m["summary"]["facts"].get(a)
                if f is None:
                    f = self.facts.for_agent(m["project_id"], a, m["period_start"], m["period_end"])
                facts[a] = {k: f.get(k, [])[:4] for k in ("current", "problems", "waiting", "completed", "next")}
            # Keep the prompt bounded while retaining a valid JSON structure.
            compact = {}
            for a, f in facts.items():
                candidate = {**compact, a: f}
                if len(json.dumps(candidate, ensure_ascii=False)) > 11000:
                    break
                compact = candidate
            text, _ = self._llm_answer(SM, question, {"agents": compact, "agents_omitted": len(facts)-len(compact)},
                                       lang, scope=f"{m['project_id']}:{m['id']}")
            self._turn(m, "agent", SM, "answer", {lang: text}, [])
            return self.view(mid)
        # Answers from recorded facts are given in every meeting language.
        langs = self._langs(m) if intent and not reasoning else [lang]
        for a in targets:
            if a not in self.ids.catalog.agents:
                raise MeetingError(f"Unknown agent '{a}'")
            texts, ev = {}, []
            for lg in langs:
                texts[lg], ev = self._answer(m, a, question, lg)
            self._turn(m, "agent", a, "answer", texts, ev)
        return self.view(mid)

    # --- manager instructions ---------------------------------------------------------------------
    def instruct(self, mid: int, *, actor: str, roles: list[str], action: str, args: dict[str, Any]) -> dict[str, Any]:
        m = self.get(mid)
        if m["status"] not in ("live", "paused"):
            raise MeetingError("Instructions can be given while the meeting is running")
        pid = m["project_id"]

        def task_of(key: str = "task_id") -> dict[str, Any]:
            t = self.orch.task(int(args[key]))
            if t["project_id"] != pid:
                raise MeetingError("The task belongs to another project")
            return t

        def need(perm: str) -> None:
            if not has_permission(roles, perm):
                raise PermissionError(f"Permission '{perm}' is required for '{action}'")

        if action == "prioritize":
            need("task.control")
            t = task_of()
            pr = int(args["priority"])
            if not 1 <= pr <= 9:
                raise MeetingError("Priority must be 1 (highest) to 9")
            if t["status"] not in ("queued", "paused", "waiting_approval", "blocked"):
                raise MeetingError(f"Task #{t['id']} is {t['status']}; only waiting work can be re-prioritised safely")
            self.db.execute("UPDATE tasks SET priority=? WHERE id=?", (pr, t["id"]))
            self.orch.add_event(t["id"], "reprioritized", {"by": actor, "from": t["priority"], "to": pr,
                                                           "meeting_id": mid})
            result = f"Task #{t['id']} priority changed from {t['priority']} to {pr}."
        elif action in ("retry", "pause", "resume", "cancel"):
            need("task.control")
            t = task_of()
            new = self.orch.control(t["id"], action, actor)
            result = f"Task #{t['id']}: {action} -> {new}."
        elif action == "remind":
            rtype = args.get("recipient_type", "role")
            if rtype not in ("role", "user"):
                raise MeetingError("recipient_type must be role or user")
            self.notifier.send(recipient_type=rtype, recipient=str(args["recipient"]), kind="meeting_reminder",
                               title=f"Reminder from {m['title']}", body=str(args.get("text", ""))[:1000],
                               project_id=pid, link=f"#/standup/{mid}", dedupe_hours=0)
            result = f"Reminder sent to {rtype} {args['recipient']}."
        elif action == "action_item":
            aid = self.add_action_item(pid, mid, actor=actor, text=str(args.get("text", "")),
                                       owner_type=args.get("owner_type", "user"), owner=str(args.get("owner", "")),
                                       due_date=args.get("due_date"), related=args.get("related"))
            result = f"Action item #{aid} recorded."
        elif action == "assign":
            need("task.create")
            agent = str(args["agent_id"])
            if agent not in self.ids.catalog.agents:
                raise MeetingError(f"Unknown agent '{agent}'")
            tid = self.orch.create_task(project_id=pid, title=str(args["title"])[:200], agent_id=agent,
                                        instructions=str(args.get("instructions", ""))[:8000],
                                        created_by=actor, priority=int(args.get("priority", 5)))
            result = f"Task #{tid} created for {self.ids.name(agent)}."
        elif action == "change_request":
            need("project.write")
            cid = self.pipelines.create_change_request(int(args["pipeline_id"]), title=str(args["title"]),
                                                       prompt=str(args["description"]),
                                                       user=type("U", (), {"username": actor})())
            result = f"Change request CR-{cid} created; it goes through impact analysis and approval."
        else:
            raise MeetingError(f"Unknown instruction '{action}'")
        s = m["summary"]
        s.setdefault("instructions", []).append({"ts": now_iso(), "by": actor, "action": action, "args": args,
                                                 "result": result})
        self._set(mid, summary=s)
        self._turn(m, "agent", SM, "instruction", {"en": f"Instruction from {actor}: {result}"})
        self.audit.record(actor=actor, action=f"meeting.instruct.{action}", project_id=pid, target=f"meeting:{mid}",
                          details={"args": {k: v for k, v in args.items() if k != "instructions"}, "result": result})
        return {"result": result, "meeting": self.view(mid)}

    # --- action items --------------------------------------------------------------------------
    def add_action_item(self, project_id: int, meeting_id: int | None, *, actor: str, text: str, owner_type: str,
                        owner: str, due_date: str | None = None, related: str | None = None) -> int:
        if not text.strip() or not owner.strip():
            raise MeetingError("Action item text and owner are required")
        if owner_type not in ("user", "role", "agent"):
            raise MeetingError("owner_type must be user, role or agent")
        if owner_type == "agent" and owner not in self.ids.catalog.agents:
            raise MeetingError(f"Unknown agent '{owner}'")
        if due_date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due_date):
            raise MeetingError("due_date must be YYYY-MM-DD")
        cur = self.db.execute("INSERT INTO action_items (project_id, meeting_id, text, owner_type, owner, due_date,"
                              " status, related, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (project_id, meeting_id, text.strip()[:1000], owner_type, owner.strip()[:100], due_date,
                               "open", (related or "")[:200] or None, actor, now_iso()))
        return int(cur.lastrowid)

    def action_items(self, project_id: int, *, meeting_id: int | None = None, status: str | None = None) -> list[dict[str, Any]]:
        sql, params = "SELECT * FROM action_items WHERE project_id=?", [project_id]
        if meeting_id:
            sql += " AND meeting_id=?"
            params.append(meeting_id)
        if status:
            sql += " AND status=?"
            params.append(status)
        return self.db.query(sql + " ORDER BY id", params)

    def set_action_status(self, item_id: int, status: str, *, actor: str) -> None:
        if status not in ("open", "done", "cancelled"):
            raise MeetingError("status must be open, done or cancelled")
        self.db.execute("UPDATE action_items SET status=?, closed_at=? WHERE id=?",
                        (status, now_iso() if status != "open" else None, item_id))
        self.audit.record(actor=actor, action="action_item.status", target=f"action_item:{item_id}",
                          details={"status": status})

    # --- views, memory and minutes ------------------------------------------------------------
    def turns(self, mid: int, after_id: int = 0) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM meeting_turns WHERE meeting_id=? AND id>? ORDER BY id", (mid, after_id))
        for r in rows:
            r["evidence"] = loads(r["evidence"], [])
            r["topic_label"] = render.topic(r["language"], r["topic"])
        return rows

    def view(self, mid: int) -> dict[str, Any]:
        m = self.get(mid)
        facts = m["summary"]["facts"]
        cards = []
        live = m["status"] in ("live", "paused")
        current = m["agenda"][m["cursor"] - 1] if live and 0 < m["cursor"] <= len(m["agenda"]) else None
        for a in m["participants"]:
            ident = self.ids.get(a)
            f = facts.get(a)
            if a == SM:
                status = "speaking" if current and current["type"] in ("open", "close") else "facilitating"
            elif a in m["summary"].get("muted", []):
                status = "muted"
            elif current and (current.get("agent_id") == a or current.get("from_agent") == a):
                status = "speaking"
            elif f and any(w["waiting_on_type"] != "agent" for w in f["waiting"]):
                status = "waiting"
            elif f and f["current"]:
                status = "running"
            elif f and f["waiting"]:
                status = "waiting"
            elif f and f["completed"]:
                status = "completed"
            elif f and f["next"]:
                status = "queued"
            else:
                status = "idle"
            detail = render.card(f, self._langs(m)[0]) if f else ""
            cards.append({"agent_id": a, "name": ident["display_name"], "role": ident["role_title"] or ident["catalog_name"],
                          "icon": ident["icon"], "avatar": ident["avatar"], "gender": ident["gender"],
                          "status": status, "detail": detail, "is_ai": True})
        m.pop("summary_facts", None)
        out = {k: v for k, v in m.items() if k != "summary"}
        out.update({"cards": cards, "stats": self.stats(m), "muted": m["summary"].get("muted", []),
                    "instructions": m["summary"].get("instructions", []), "edges": m["summary"].get("edges", []),
                    "remaining": max(0, len(m["agenda"]) - m["cursor"]), "kind_label": KINDS[m["kind"]],
                    "sprint": self.db.one("SELECT * FROM sprints WHERE id=?", (m["sprint_id"],)) if m["sprint_id"] else None,
                    "turns": self.turns(mid), "action_items": self.action_items(m["project_id"], meeting_id=mid),
                    "previous": self.db.one("SELECT id, title, period_end FROM meetings WHERE id=?",
                                            (m["previous_meeting_id"],)) if m["previous_meeting_id"] else None})
        return out

    def history(self, project_id: int, limit: int = 50) -> list[dict[str, Any]]:
        return self.db.query("SELECT id, kind, title, status, language, organizer, created_at, started_at, ended_at,"
                             " period_start, period_end, minutes_status FROM meetings WHERE project_id=?"
                             " ORDER BY id DESC LIMIT ?", (project_id, limit))

    def compare(self, mid: int) -> dict[str, Any]:
        """Meeting memory: what changed since the previous stand-up, with references."""
        m = self.get(mid)
        prev = self.get(m["previous_meeting_id"]) if m["previous_meeting_id"] else None
        open_now = self.blockers.list(m["project_id"])
        resolved = [b for b in self.blockers.list(m["project_id"], status="resolved")
                    if prev and b["resolved_at"] and b["resolved_at"] > prev["period_end"]]
        new_blockers = [b for b in open_now if not prev or b["created_at"] > prev["period_end"]]
        stale = self.blockers.stale(m["project_id"])
        prev_waiting = {(a, w["id"]) for a, f in (prev["summary"]["facts"].items() if prev else []) for w in f["waiting"]}
        still_waiting = [{"agent_id": a, "blocker_id": w["id"], "description": w["description"]}
                         for a, f in m["summary"]["facts"].items() for w in f["waiting"] if (a, w["id"]) in prev_waiting]
        prev_open_items = self.action_items(m["project_id"], meeting_id=prev["id"]) if prev else []
        return {"baseline": prev is None, "previous": {"id": prev["id"], "period_end": prev["period_end"]} if prev else None,
                "completed_since": [{"agent_id": a, **c} for a, f in m["summary"]["facts"].items() for c in f["completed"]],
                "new_blockers": new_blockers, "resolved_blockers": resolved, "still_waiting": still_waiting,
                "repeated_blockers": stale,
                "previous_action_items": [{"id": i["id"], "text": i["text"], "owner": i["owner"], "status": i["status"]}
                                          for i in prev_open_items]}

    def minutes(self, mid: int) -> dict[str, Any]:
        m = self.view(mid)
        if m["status"] not in ("ended", "reported"):
            raise MeetingError("Minutes are available after the meeting ends")
        mm = self.get(mid)
        return {"meeting": {k: m[k] for k in ("id", "title", "kind", "kind_label", "language", "organizer", "status",
                                              "period_start", "period_end", "started_at", "ended_at", "minutes_status",
                                              "minutes_approved_by")},
                "sprint": m["sprint"], "attendees": {"ai_agents": [{"agent_id": c["agent_id"], "name": c["name"],
                                                                   "role": c["role"]} for c in m["cards"]],
                                                      "humans": m["human_participants"]},
                "turns": m["turns"], "facts": mm["summary"]["facts"], "instructions": m["instructions"],
                "action_items": m["action_items"], "blockers": self.blockers.list(m["project_id"]),
                "memory": self.compare(mid), "stats": m["stats"]}

    def approve_minutes(self, mid: int, *, actor: str) -> None:
        m = self.get(mid)
        if m["minutes_status"] != "draft":
            raise MeetingError(f"Minutes are {m['minutes_status']}")
        self._set(mid, minutes_status="approved", minutes_approved_by=actor)
        self.audit.record(actor=actor, action="meeting.minutes.approve", project_id=m["project_id"],
                          target=f"meeting:{mid}")

    def publish_action_items(self, mid: int, *, actor: str) -> list[dict[str, Any]]:
        """Send action items of approved minutes to TFS. Items that reference an existing work item (#123) get a
        comment on it; the others become new Task work items. Only ids returned by TFS are stored."""
        from ..integrations.tfs import TfsClient
        m = self.get(mid)
        if m["minutes_status"] != "approved":
            raise MeetingError("Approve the minutes before publishing action items")
        conn = self.connections.for_project(m["project_id"], "tfs")
        client = TfsClient(conn["config"], self.connections.secret(conn["id"]), transport=self.tfs_transport)
        out = []
        try:
            for it in self.action_items(m["project_id"], meeting_id=mid):
                if it["tfs_id"]:
                    out.append({"id": it["id"], "tfs_id": it["tfs_id"], "result": "already published"})
                    continue
                ref = re.search(r"#(\d+)", it["related"] or "")
                body = f"Action item from {m['title']} (AAI meeting {mid}): {it['text']} - owner {it['owner']}" + (
                    f", due {it['due_date']}" if it["due_date"] else "")
                try:
                    if ref:
                        client.add_comment(int(ref.group(1)), body)
                        tfs_id, res = int(ref.group(1)), "comment added to existing work item"
                    else:
                        r = client.create_item("Task", it["text"][:250], description=html.escape(body),
                                               tags="AAI; Stand-up")
                        tfs_id, res = int(r["id"]), "work item created"
                    self.db.execute("UPDATE action_items SET tfs_id=? WHERE id=?", (tfs_id, it["id"]))
                    out.append({"id": it["id"], "tfs_id": tfs_id, "result": res})
                except Exception as e:  # report each failure, keep going
                    out.append({"id": it["id"], "tfs_id": None, "result": f"failed: {e}"})
        finally:
            client.close()
        self.audit.record(actor=actor, action="meeting.publish_tfs", project_id=m["project_id"],
                          target=f"meeting:{mid}", details={"results": out})
        return out

    # --- exports -------------------------------------------------------------------------------
    def minutes_html(self, mid: int, lang: str = "en") -> str:
        d = self.minutes(mid)
        ar = lang == "ar"
        mt = d["meeting"]
        L = (lambda en, a: a if ar else en)
        e = html.escape
        langs = {"en"} if lang == "en" else {"ar"} if ar else {"en", "ar"}
        rows = "".join(f"<tr><td>{e(t['ts'][11:19])}</td><td>{e(t['speaker_name'])}"
                       f"{' (AI)' if t['speaker_type'] == 'agent' else ''}</td><td>{e(render.topic(lang, t['topic']))}</td>"
                       f"<td dir='auto'>{e(t['text'])}</td><td>{e(', '.join(t['evidence']))}</td></tr>"
                       for t in d["turns"] if t["language"] in langs or t["speaker_type"] != "agent")
        items = "".join(f"<tr><td>{i['id']}</td><td dir='auto'>{e(i['text'])}</td><td>{e(i['owner'])}</td>"
                        f"<td>{e(i['due_date'] or '')}</td><td>{e(i['status'])}</td><td>{i['tfs_id'] or ''}</td></tr>"
                        for i in d["action_items"])
        blk = "".join(f"<tr><td dir='auto'>{e(x)}</td><td>{b['waiting_hours']}</td></tr>" for b in d["blockers"]
                      if (x := render.help_line(b, "ar" if ar else "en")))
        att = ", ".join(e(a["name"]) + " (AI)" for a in d["attendees"]["ai_agents"])
        hum = ", ".join(e(h) for h in d["attendees"]["humans"])
        st = d["stats"]
        return (f"<!doctype html><html lang='{lang if lang != 'bilingual' else 'en'}' dir='{'rtl' if ar else 'ltr'}'><head>"
                "<meta charset='utf-8'><title>" + e(mt["title"]) + "</title><style>body{font:13px 'Segoe UI',Tahoma,"
                "sans-serif;color:#111;margin:24px}h1{color:#0b3d91;font-size:20px}table{border-collapse:collapse;"
                "width:100%;margin:8px 0 18px}td,th{border:1px solid #cdd3dd;padding:4px 6px;vertical-align:top;"
                "text-align:start}th{background:#eef2f8}.meta td{border:0;padding:2px 8px}</style></head><body>"
                f"<h1>{e(mt['title'])}</h1><table class='meta'>"
                f"<tr><td>{L('Type', 'النوع')}</td><td>{e(mt['kind_label'])}</td></tr>"
                f"<tr><td>{L('Period', 'الفترة')}</td><td>{e((mt['period_start'] or L('first meeting', 'أول اجتماع'))[:16])}"
                f" - {e(mt['period_end'][:16])} UTC</td></tr>"
                f"<tr><td>{L('Organizer', 'المنظم')}</td><td>{e(mt['organizer'])}</td></tr>"
                f"<tr><td>{L('AI agents', 'وكلاء الذكاء الاصطناعي')}</td><td>{att}</td></tr>"
                f"<tr><td>{L('People', 'الحضور')}</td><td>{hum}</td></tr>"
                f"<tr><td>{L('Minutes', 'المحضر')}</td><td>{e(mt['minutes_status'])}"
                f"{' - ' + e(mt['minutes_approved_by']) if mt['minutes_approved_by'] else ''}</td></tr>"
                f"<tr><td>{L('Summary', 'الملخص')}</td><td>{st['completed']} {L('completed', 'منجزة')}, {st['in_progress']}"
                f" {L('in progress', 'قيد التنفيذ')}, {st['open_blockers']} {L('waiting for something', 'بانتظار إجراء')}</td></tr></table>"
                f"<h2>{L('Discussion', 'النقاش')}</h2><table><tr><th>{L('Time', 'الوقت')}</th><th>{L('Speaker', 'المتحدث')}"
                f"</th><th>{L('Topic', 'الموضوع')}</th><th>{L('Statement', 'البيان')}</th><th>{L('Evidence', 'الدليل')}"
                f"</th></tr>{rows}</table><h2>{L('Action items', 'بنود العمل')}</h2><table><tr><th>#</th><th>"
                f"{L('Action', 'البند')}</th><th>{L('Owner', 'المسؤول')}</th><th>{L('Due', 'الاستحقاق')}</th><th>"
                f"{L('Status', 'الحالة')}</th><th>TFS</th></tr>{items}</table><h2>{L('Help needed from people', 'المساعدة المطلوبة من الأشخاص')}</h2>"
                f"<table><tr><th>{L('What to do', 'المطلوب')}</th><th>{L('Waiting for (hours)', 'مدة الانتظار (ساعات)')}</th>"
                f"</tr>{blk}</table>"
                f"<p>{L('All agent statements are generated from recorded execution history; references in the Evidence column.', 'جميع بيانات الوكلاء مولدة من سجل التنفيذ الفعلي، والمراجع في عمود الدليل.')}</p>"
                "</body></html>")

    def action_items_csv(self, mid: int) -> str:
        m = self.get(mid)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "text", "owner_type", "owner", "due_date", "status", "related", "tfs_id", "created_by"])
        for i in self.action_items(m["project_id"], meeting_id=mid):
            w.writerow([i["id"], i["text"], i["owner_type"], i["owner"], i["due_date"] or "", i["status"],
                        i["related"] or "", i["tfs_id"] or "", i["created_by"]])
        return buf.getvalue()

    # --- schedules --------------------------------------------------------------------------------
    @staticmethod
    def _tz(name: str) -> Any:
        m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", name or "")
        if m:
            off = timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))
            return timezone(off if m.group(1) == "+" else -off)
        from zoneinfo import ZoneInfo
        try:
            return ZoneInfo(name)
        except Exception as e:
            raise MeetingError(f"Unknown time zone '{name}' (use an IANA name such as Asia/Dubai or +04:00)") from e

    def next_run(self, time_of_day: str, tzname: str, weekdays: list[int], after: datetime) -> datetime:
        tz = self._tz(tzname)
        hh, mm = (int(x) for x in time_of_day.split(":"))
        local = after.astimezone(tz)
        for i in range(0, 8):
            day = (local + timedelta(days=i)).date()
            cand = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
            if cand.weekday() in weekdays and cand > local:
                return cand.astimezone(timezone.utc)
        raise MeetingError("No working day selected")

    def create_schedule(self, project_id: int, *, actor: str, time_of_day: str, tz: str = "Asia/Dubai",
                        weekdays: list[int] | None = None, language: str = "en", recipients: list[str] | None = None,
                        reminder_minutes: int = 15, auto_report: bool = True) -> int:
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", time_of_day or ""):
            raise MeetingError("time_of_day must be HH:MM")
        wd = sorted({int(d) for d in (weekdays if weekdays is not None else [0, 1, 2, 3, 4])})
        if not wd or any(d < 0 or d > 6 for d in wd):
            raise MeetingError("weekdays must be 0 (Monday) to 6 (Sunday)")
        nr = self.next_run(time_of_day, tz, wd, datetime.now(timezone.utc))
        cur = self.db.execute("INSERT INTO standup_schedules (project_id, time_of_day, timezone, weekdays, language,"
                              " recipients, reminder_minutes, auto_report, enabled, next_run_at, created_by, created_at)"
                              " VALUES (?,?,?,?,?,?,?,?,1,?,?,?)",
                              (project_id, time_of_day, tz, dumps(wd), language, dumps(recipients or ["project_manager"]),
                               int(reminder_minutes), int(bool(auto_report)), nr.isoformat(timespec="milliseconds"),
                               actor, now_iso()))
        self.audit.record(actor=actor, action="standup.schedule.create", project_id=project_id,
                          target=f"standup_schedule:{cur.lastrowid}")
        return int(cur.lastrowid)

    def schedules(self, project_id: int | None = None) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM standup_schedules" + (" WHERE project_id=?" if project_id else "")
                             + " ORDER BY id", (project_id,) if project_id else ())
        for r in rows:
            r["weekdays"], r["recipients"] = loads(r["weekdays"], []), loads(r["recipients"], [])
        return rows

    def delete_schedule(self, sid: int, *, actor: str) -> None:
        self.db.execute("DELETE FROM standup_schedules WHERE id=?", (sid,))
        self.audit.record(actor=actor, action="standup.schedule.delete", target=f"standup_schedule:{sid}")

    def tick(self, now: datetime | None = None, *, grace_minutes: int = 60) -> list[int]:
        """Prepare due stand-ups and notify; turn a prepared stand-up nobody started into an asynchronous report.
        Never opens a microphone or starts speaking by itself."""
        from .blockers import _parse
        now = now or datetime.now(timezone.utc)
        done = []
        for s in self.schedules():
            if not s["enabled"]:
                continue
            if s["last_meeting_id"] and s["auto_report"]:
                m = self.db.one("SELECT status, created_at FROM meetings WHERE id=?", (s["last_meeting_id"],))
                if m and m["status"] == "ready" and (now - _parse(m["created_at"])).total_seconds() > grace_minutes * 60:
                    self.async_report(s["project_id"], organizer="scheduler", language=s["language"],
                                      mid=s["last_meeting_id"])
                    for r in s["recipients"]:
                        self.notifier.send(recipient_type="role", recipient=r, kind="standup_report",
                                           title="Asynchronous stand-up report is ready", project_id=s["project_id"],
                                           link=f"#/standup/{s['last_meeting_id']}", dedupe_hours=0)
            nr = _parse(s["next_run_at"])
            if nr and now >= nr - timedelta(minutes=s["reminder_minutes"]) and now < nr and not s.get("reminded"):
                for r in s["recipients"]:
                    self.notifier.send(recipient_type="role", recipient=r, kind="standup_reminder",
                                       title=f"Stand-up at {s['time_of_day']} ({s['timezone']})",
                                       project_id=s["project_id"], dedupe_hours=1)
            if nr and now >= nr:
                mid = self.prepare(s["project_id"], organizer="scheduler", language=s["language"])
                for r in s["recipients"]:
                    self.notifier.send(recipient_type="role", recipient=r, kind="standup_ready",
                                       title="The stand-up is prepared and ready to start", project_id=s["project_id"],
                                       link=f"#/standup/{mid}", dedupe_hours=0)
                nxt = self.next_run(s["time_of_day"], s["timezone"], s["weekdays"], now)
                self.db.execute("UPDATE standup_schedules SET last_run_at=?, last_meeting_id=?, next_run_at=? WHERE id=?",
                                (now.isoformat(timespec="milliseconds"), mid, nxt.isoformat(timespec="milliseconds"),
                                 s["id"]))
                done.append(mid)
        return done
