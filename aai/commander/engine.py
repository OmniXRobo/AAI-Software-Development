"""AAI Commander: one conversation, by voice or text, in front of the whole factory.

A message is stored at once and worked on in the background, so a slow language model or a closed browser stops nothing:
understand it (``planner``), write down what it changes in the project instructions (``brief``), carry it out through the
factory's own orchestrator, delivery, approvals and teams (``orders``), follow it to its proven end (``watch``).
"""

from __future__ import annotations

import re
import threading
import traceback
from typing import Any

from ..llm.types import ChatMessage, ChatRequest
from ..security.rbac import PIPELINE_DECIDERS, can_access_project
from . import brief as briefs
from . import planner
from .files import Files
from .library import Library
from .orders import DANGER, DELETE_PROJECT, Orders
from .releases import Releases
from .status import Status
from .store import CommanderError, Store
from .watch import Watch
from .words import say, word

YES = re.compile(r"^\s*(?:yes|ok(?:ay)?|sure|go ahead|confirm(?:ed)?|start(?: (?:the )?project| it| now)?|do it|please do|proceed|نعم|موافق|ابدأ|تأكيد|أكد|حسنا|حسناً|تفضل)(?:[ ,]+(?:please|go ahead|start|من فضلك))*\s*[.!]?\s*$", re.I)
NO = re.compile(r"^\s*(?:no|don'?t|cancel(?: (?:it|that))?|stop|not now|لا|ألغ|إلغاء|ليس الآن)\s*[.!]?\s*$", re.I)
MAX_TEXT = 200_000


class Commander:
    def __init__(self, f: Any) -> None:
        self.f, self.db = f, f.db
        self.store = Store(f.db)
        self.releases = Releases(f)
        self.status = Status(f)
        self.files = Files(f.settings.home)
        self.orders = Orders(f, self.store, self.releases, self.status)
        self.orders.files = self.files
        self.watch = Watch(f, self.orders)
        self.library = self.watch.library = Library(f)
        f.scheduler.extra_ticks.append(self.library.tick)
        self._stop, self._wake, self._work = threading.Event(), threading.Event(), threading.Event()
        self._lock = threading.RLock()  # orders are carried out one after the other
        self._threads: list[threading.Thread] = []
        self._writing: set[int] = set()
        self.errors: list[str] = []
        f.orchestrator.lifecycle_listeners.append(lambda *_a, **_k: self._work.set())

    # ------------------------------------------------------------------ from the screen
    def talk(self, cid: int, user: Any) -> dict[str, Any]:
        return self.store.talk(cid, user.username)

    def start_talk(self, user: Any, *, project_id: int | None = None, mode: str = "assisted") -> dict[str, Any]:
        self._mode(mode, user)
        if project_id:
            self._may_see(user, project_id)
        return self.store.new_talk(user.username, project_id=project_id, mode=mode, title=self.f.orchestrator.project(project_id)["name"] if project_id else "")

    def _mode(self, mode: str, user: Any) -> None:
        if mode not in ("assisted", "full_auto"):
            raise CommanderError("The mode is assisted or full_auto.")
        if mode == "full_auto" and not set(user.roles) & PIPELINE_DECIDERS:
            raise PermissionError("Only administrators, product owners, project managers or technical leads can choose full automation.")

    def _may_see(self, user: Any, pid: int) -> None:
        self.f.orchestrator.project(pid)
        if not can_access_project(user.roles, user.projects, pid):
            raise PermissionError("You have no access to this project.")

    def change_talk(self, cid: int, user: Any, *, project_id: int | None = None, mode: str | None = None, title: str | None = None, archived: bool | None = None) -> dict[str, Any]:
        c = self.talk(cid, user)
        fields: dict[str, Any] = {}
        if project_id is not None:
            if project_id:
                self._may_see(user, project_id)
            fields["project_id"] = project_id or None
        if mode:
            self._mode(mode, user)
            fields["mode"] = mode
        if title is not None:
            fields["title"] = " ".join(title.split())[:120]
        if archived is not None:
            fields["archived"] = int(archived)
        if fields:
            self.store.set_talk(cid, **fields)
        if mode and mode != c["mode"]:
            self.store.say(cid, "commander", say(self._language(cid), "mode_full" if mode == "full_auto" else "mode_assisted"), language=self._language(cid))
        return self.store.talk(cid)

    def _language(self, cid: int) -> str:
        row = self.db.one("SELECT language FROM commander_messages WHERE conversation_id=? AND author='user' ORDER BY id DESC LIMIT 1", (cid,))
        return row["language"] if row else str(self.f.settings.get("ui.default_language", "en"))

    def send(self, cid: int, user: Any, text: str, *, via: str = "text", language: str = "", files: list[int] | None = None) -> dict[str, Any]:
        """Stores the complete message and returns at once. Nothing of a long instruction is cut off."""
        self.talk(cid, user)
        text = text.strip()
        attachments = self.files.attached(cid, files or [])
        if not text and attachments:
            text = ", ".join(a["name"] for a in attachments)
        if not text:
            raise CommanderError("The message is empty.")
        if len(text) > MAX_TEXT:
            raise CommanderError(f"The message is longer than {MAX_TEXT:,} characters. Send it in parts, or attach a document.")
        lang = language if language in ("en", "ar") else planner.language_of(text, self._language(cid))
        mid = self.store.say(cid, "user", text, language=lang, via=via if via in ("voice", "text") else "text", status="queued", attachments=attachments)
        self._wake.set()
        return self.store.message(mid)

    def decide(self, oid: int, user: Any, accept: bool) -> dict[str, Any]:
        with self._lock:
            o = self.store.order(oid)
            self.talk(o["conversation_id"], user)
            self.orders.confirm(o, accept)
            self.f.audit.record(actor=user.username, action="commander.confirm" if accept else "commander.decline", project_id=o["project_id"], target=f"order:{oid}", details={"title": o["title"]})
        self._work.set()
        return self.store.order(oid)

    def edit_brief(self, user: Any, body: dict[str, Any], *, conversation_id: int | None = None, project_id: int | None = None, version: int) -> dict[str, Any]:
        """A person edits the instructions in the panel. In a running project the changes also go to the delivery."""
        if project_id:
            self._may_see(user, project_id)
            self.orders.check(user, "change", project_id)
        else:
            self.talk(conversation_id or 0, user)
        with self._lock:
            old = self.store.brief(conversation_id=conversation_id, project_id=project_id)
            if (old["version"] if old else 0) != version:
                raise CommanderError("The instructions were changed in the meantime. Reload them, then make your change again.")
            new = briefs.clean(body)
            changes = briefs.difference(old["body"] if old else briefs.empty(), new)
            if not changes:
                return old or {}
            b = self.store.save_brief(new, conversation_id=conversation_id or (old or {}).get("conversation_id"), project_id=project_id, changes=changes, reason="Edited by hand", by=user.username,
                                      status=old["status"] if old else "draft")
            if project_id:
                self.orders.file(project_id, user.username)
                p = self.orders.running(project_id)
                if p:
                    text = "\n".join(f"- {briefs.TITLES[c['section']]}: " + {"add": f"new: {c.get('text')}", "replace": f"\"{c.get('old')}\" is now \"{c.get('text')}\"", "remove": f"no longer wanted: {c.get('old')}"}[c["op"]] for c in changes)
                    design = briefs.theme(new) if any(c["section"] in ("branding", "ui_ux") for c in changes) else None
                    self.f.pipelines.amend(p["id"], text=text, user=user, design=design)
        self.f.audit.record(actor=user.username, action="commander.instructions", project_id=project_id, target=f"brief:{b['id']}", details={"version": b["version"], "changes": len(changes)})
        return b

    # ------------------------------------------------------------------ one message
    def _names(self, user: Any) -> dict[str, int]:
        rows = self.db.query("SELECT id, name FROM projects ORDER BY id")
        return {r["name"]: r["id"] for r in rows if can_access_project(user.roles, user.projects, r["id"])}

    def _state(self, pid: int | None, draft: dict[str, Any] | None) -> str:
        """The facts that the language model may use."""
        if not pid:
            lines = ["No project is selected."]
            if draft:
                lines.append("A new project is being prepared and not started. Its instructions so far: " + "; ".join(x for k in briefs.KEYS for x in draft["body"][k][:3])[:1500])
            return "\n".join(lines)
        s = self.status.project(pid)
        lines = [f"Project: {s['project']['name']}", f"Phase: {(s['phase'] or {}).get('title', 'not started')}, {s['percent']}% done", f"Delivery: {(s['delivery'] or {}).get('status', 'none')}",
                 f"Tasks: {s['tasks']}", "Agents: " + ("; ".join(f"{a['agent']} task #{a['task_id']} \"{a['task'][:80]}\" {a['status']}" for a in s["agents"][:12]) or "none")]
        if s["waiting"]:
            lines.append("Waiting for a person: " + "; ".join(w["title"] for w in s["waiting"][:6]))
        bad = self.status.failure(pid)
        if bad:
            lines.append(f"Latest failure: {bad['where']}: {str(bad['why'])[:400]}")
        if s["tests"]:
            lines.append(f"Latest test: {s['tests']['state']} ({s['tests']['evidence']})")
        b = self.store.brief(project_id=pid)
        if b:
            lines.append("Instructions: " + "; ".join(x for k in briefs.KEYS for x in b["body"][k][:2])[:1500])
        return "\n".join(lines)

    def process(self, mid: int) -> None:
        m = self.store.message(mid)
        cid, lang = m["conversation_id"], m["language"]
        self.store.set_message(mid, status="processing")
        c = self.store.talk(cid)
        try:
            user = self.orders.user(c["username"])
            self._answer(c, m, user, self._with_files(m))
            self.store.set_message(mid, status="done")
        except (PermissionError, LookupError, ValueError) as e:
            self.store.say(cid, "commander", say(lang, "refused" if isinstance(e, PermissionError) else "could_not", why=str(e)), language=lang, data={"problem": True})
            self.store.set_message(mid, status="done")
        except Exception as e:  # the person must not wait for an answer that never comes
            self.errors = [*self.errors[-19:], f"message {mid}: {traceback.format_exc()[-2000:]}"]
            self.store.say(cid, "commander", say(lang, "could_not", why=f"{type(e).__name__}: {e}"[:400]), language=lang, data={"problem": True})
            self.store.set_message(mid, status="failed")

    @staticmethod
    def _with_files(m: dict[str, Any]) -> str:
        """The text of attached documents belongs to the instruction."""
        return m["text"] + "".join(f"\n\n[{a['name']}]\n{a['text']}" for a in m["attachments"] if a.get("text"))

    def _answer(self, c: dict[str, Any], m: dict[str, Any], user: Any, text: str) -> None:
        cid, lang = c["id"], m["language"]
        waiting = next((o for o in reversed(self.store.orders(status=("waiting_confirmation",), conversation_id=cid))), None)
        if waiting and (YES.match(text) or NO.match(text)):
            self.decide(waiting["id"], user, bool(YES.match(text)))
            self.store.set_message(m["id"], data={**m["data"], "order": waiting["id"]})
            return
        if DELETE_PROJECT.search(text):
            self.store.say(cid, "commander", say(lang, "no_delete"), language=lang)
            return
        draft = self.store.brief(conversation_id=cid) if waiting and waiting["project_id"] is None else None
        pid = None if draft else c["project_id"]
        if pid and not can_access_project(user.roles, user.projects, pid):
            raise PermissionError("you have no access to this project any more.")
        names = self._names(user)
        known = self.f.catalog.agents
        situation = {**self.orders.situation(pid), "draft": bool(draft)}
        history = "\n".join(f"{x['author']}: {x['text'][:400]}" for x in self.store.messages(cid, limit=9) if x["id"] < m["id"])
        plan = planner.plan(self.f.gateway, text, situation=situation, state=self._state(pid, draft), history=history, known=known, names=list(names),
                            seconds=float(self.f.settings.data["commander"]["think_seconds"]))
        actions = plan["actions"]
        kinds = {a["action"] for a in actions}
        data = {**m["data"], "planner": plan["planner"], "actions": [a["action"] for a in actions]}
        if draft:
            # Until the project starts, what the person says belongs to its instructions, unless it is a question.
            asks = kinds <= {"answer", "report", "ask", "select_project"} and planner.QUESTION.search(text)
            if not asks and "select_project" not in kinds:
                self.store.set_message(m["id"], data={**data, "instruction": True})
                return self._to_draft(cid, lang, text, plan, draft, user)
        if "create_project" in kinds:
            self.store.set_message(m["id"], data={**data, "instruction": True})
            return self._new_project(c, m, user, text, actions, plan)
        select = next((a for a in actions if a["action"] == "select_project"), None)
        reply: list[str] = []
        if select:
            pid = names[select["args"]["name"]]
            self.store.set_talk(cid, project_id=pid, title=select["args"]["name"])
            reply.append(say(lang, "switched", name=select["args"]["name"]))
        instruction = bool(kinds & {"change", "assign", "instruct"})
        self.store.set_message(m["id"], data={**data, **({"instruction": True, "project_id": pid} if instruction and pid else {})})
        for a in actions:
            if a["action"] == "report":
                reply.append(self.report(pid, a["args"], lang) if pid else say(lang, "need_project"))
            elif a["action"] == "ask":
                reply.append(a["args"]["question"] or say(lang, "ask"))
            elif a["action"] == "answer" and not select:
                reply.append(self._chat(plan, lang))
            elif a["action"] == "change":
                a["args"]["changes"] = plan["changes"]
                plan["changes"] = []
        if plan.get("no_model") and plan["no_model"] != "the model is busy" and kinds != {"report"}:
            reply.append(say(lang, "need_model", why=plan["no_model"][:160]))
        steps = self.orders.steps(actions, mode=c["mode"], text=text, language=lang)
        if steps and not pid:
            reply = [say(lang, "need_project")]
            steps = []
        if reply:
            self.store.say(cid, "commander", "\n\n".join(dict.fromkeys(reply)), language=lang)
        if steps:
            title = next((str(s["args"]["title"]) for s in steps if s["args"].get("title")), steps[0]["title"])
            o = self.store.new_order(conversation_id=cid, message_id=m["id"], project_id=pid, username=user.username, title=title, language=lang, steps=steps)
            self.carry_out(o)

    def _chat(self, plan: dict[str, Any], lang: str) -> str:
        return plan["reply"] or say(lang, "hello")

    def _new_project(self, c: dict[str, Any], m: dict[str, Any], user: Any, text: str, actions: list[dict[str, Any]], plan: dict[str, Any]) -> None:
        cid, lang = c["id"], m["language"]
        self.orders.check(user, "create_project", None)
        self.store.set_talk(cid, project_id=None, title=actions[0]["args"]["name"])
        body = briefs.with_standards(briefs.sort_text(text))
        self.store.save_brief(body, conversation_id=cid, project_id=None, changes=[], reason="From your instruction", by="commander")
        found = [v for values in briefs.facts(text).values() for v in values]
        reply = [say(lang, "ack_new")]
        if found:
            reply.append(say(lang, "facts", facts=", ".join(found[:30])))
        if c["mode"] != "full_auto":
            reply.append(say(lang, "start_hint", name=actions[0]["args"]["name"]))
        self.store.say(cid, "commander", "\n\n".join(reply), language=lang, data={"brief": True})
        steps = self.orders.steps(actions, mode=c["mode"], text=text, language=lang)
        self.store.new_order(conversation_id=cid, message_id=m["id"], project_id=None, username=user.username, title=actions[0]["args"]["name"], language=lang, steps=steps, data={"brief": "todo"})
        self._work.set()  # the model writes the sections beside the conversation; the sorted words are there already

    def _to_draft(self, cid: int, lang: str, text: str, plan: dict[str, Any], draft: dict[str, Any], user: Any) -> None:
        with self._lock:
            draft = self.store.brief(conversation_id=cid) or draft
            changes = [{"section": k, "op": "add", "text": x} for k, lines in briefs.sort_text(text).items() for x in lines]
            replaced: list[dict[str, Any]] = [c for c in plan["changes"] if c.get("op") in ("replace", "remove")]
            colour = next((c["text"] for c in changes if c["section"] in ("branding", "ui_ux") and briefs.FACTS["colour"].search(c["text"])), None)
            if colour:
                replaced += briefs.replaced_colours(draft["body"], colour)
            body, done = briefs.apply_changes(draft["body"], [*replaced, *changes])
            b = self.store.save_brief(body, conversation_id=cid, project_id=None, changes=done, reason=text, by=user.username)
            tech = planner.technology(text)
            for o in self.store.orders(status=("waiting_confirmation", "running"), conversation_id=cid):
                for s in o["steps"]:
                    if tech and s["action"] == "create_project":
                        s["args"]["technology"] = tech
                self.store.save_order(o)
        self.store.say(cid, "commander", say(lang, "draft_changed", n=len(done), version=b["version"]), language=lang, data={"brief": True})

    # ------------------------------------------------------------------ carry out
    def carry_out(self, o: dict[str, Any]) -> None:
        """One round of an order, and what there is to say about it."""
        with self._lock:
            o = self.store.order(o["id"])
            before = o["status"]
            if before == "running":
                said = self.orders.run(o)
            elif before == "working":
                said = self.watch.order(o)
            else:
                return
            lang, cid = o["language"], o["conversation_id"]
            if said:
                self.store.say(cid, "commander", "\n\n".join(said), language=lang, data={"order": o["id"], **({"problem": True} if o["status"] == "attention" else {})})
            if o["status"] == "waiting_confirmation" and not o["data"].get("card"):
                todo = [s for s in o["steps"] if s["status"] in ("todo", "waiting")]
                danger = any(s["gate"] == DANGER for s in todo)
                o["data"]["card"] = self.store.say(cid, "commander", say(lang, "confirm_danger" if danger else "confirm"), language=lang,
                                                   data={"order": o["id"], "card": True, "danger": danger, "start": any(s["action"] == "create_project" for s in todo), "steps": [s["title"] for s in todo]})
                self.store.save_order(o)
            if o["status"] in ("attention", "waiting_confirmation") and o["status"] != before or o["status"] == "done" and before == "working":
                self.f.notifier.send(recipient_type="user", recipient=o["username"], kind="commander", title=f"AAI Commander: {o['title']}"[:300], body=(said[-1] if said else say(lang, "confirm"))[:2000],
                                     project_id=o["project_id"], link=f"#/commander/{cid}", dedupe_hours=1)

    def _write(self, oid: int) -> None:
        """The sections of a new project, beside everything else: a slow model must not keep other work waiting."""
        try:
            o = self.store.order(oid)
            by = ""
            for _ in range(3):  # again when the person added something meanwhile
                by = by or self.orders.write_brief(o["conversation_id"], o["language"])
            with self._lock:
                o = self.store.order(oid)
                o["data"].update(brief="done", brief_by=by or "rules (the person went on speaking)")
                self.store.save_order(o)
        except Exception:
            self.errors = [*self.errors[-19:], f"instructions of order {oid}: {traceback.format_exc()[-2000:]}"]
            with self._lock:
                o = self.store.order(oid)
                o["data"].update(brief="done", brief_by="rules (error)")
                self.store.save_order(o)
        finally:
            self._writing.discard(oid)
            self._work.set()

    def tick(self) -> None:
        """Orders, deployments: everything that goes on without a message."""
        for o in self.store.orders(status=("running", "waiting_confirmation"), limit=500):
            if o["data"].get("brief") == "todo" and o["id"] not in self._writing:
                self._writing.add(o["id"])
                if self._threads:
                    threading.Thread(target=self._write, args=(o["id"],), daemon=True, name=f"aai-commander-write-{o['id']}").start()
                else:
                    self._write(o["id"])
        for o in self.store.orders(status=("running", "working"), limit=500):
            try:
                self.carry_out(o)
            except Exception:  # one order must not stop the others
                self.errors = [*self.errors[-19:], f"order {o['id']}: {traceback.format_exc()[-2000:]}"]
        self.releases.tick()

    def process_waiting(self) -> int:
        n = 0
        while row := self.db.one("SELECT id FROM commander_messages WHERE author='user' AND status='queued' ORDER BY id LIMIT 1"):
            self.process(row["id"])
            n += 1
            if self._stop.is_set():
                break
        return n

    def recover(self) -> None:
        """After a restart: a message that was being read is read again only when nothing came of it yet."""
        for r in self.db.query("SELECT id FROM commander_messages WHERE author='user' AND status='processing'"):
            made = self.db.one("SELECT id FROM commander_orders WHERE message_id=?", (r["id"],)) or self.db.one(
                "SELECT id FROM commander_messages WHERE id>? AND author='commander' AND conversation_id=(SELECT conversation_id FROM commander_messages WHERE id=?)", (r["id"], r["id"]))
            self.store.set_message(r["id"], status="done" if made else "queued")
        self.releases.recover()

    def start(self, poll: float = 2.0) -> None:
        if self._threads:
            return
        self._stop.clear()
        self.releases.background = True
        self.recover()

        def loop(wake: threading.Event, work: Any, pause: float) -> None:
            while not self._stop.is_set():
                wake.wait(pause)
                wake.clear()
                try:
                    work()
                except Exception:
                    self.errors = [*self.errors[-19:], traceback.format_exc()[-2000:]]
        self._threads = [threading.Thread(target=loop, args=(self._wake, self.process_waiting, poll), daemon=True, name="aai-commander-talk"),
                         threading.Thread(target=loop, args=(self._work, self.tick, poll), daemon=True, name="aai-commander-work")]

        def manuals() -> None:  # an upgrade brought newer ones, or a file was added while AAI was stopped
            try:
                self.library.scan()
            except Exception:
                self.errors = [*self.errors[-19:], traceback.format_exc()[-2000:]]
        threading.Thread(target=manuals, daemon=True, name="aai-library").start()
        for t in self._threads:
            t.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        self._work.set()
        for t in self._threads:
            t.join(timeout)
        self._threads = []
        self.releases.background = False

    # ------------------------------------------------------------------ answers from real data
    def report(self, pid: int, args: dict[str, Any], lang: str) -> str:
        s = self.status.project(pid)
        about = args.get("about")
        if about == "failure":
            bad = self.status.failure(pid)
            if not bad:
                return say(lang, "no_failure")
            return "\n\n".join(x for x in (say(lang, "failure", where=bad["where"], why=str(bad["why"])[:1500]), self._explain(bad, lang), say(lang, "failure_next")) if x)
        if about == "agent" and args.get("agent"):
            wanted = {args["agent"]} | ({"frontend_development", "backend_development", "database_development", "debugging_self_healing"} if args["agent"] == "autonomous_coding" else
                                        planner.TESTERS if args["agent"] == "regression_testing" else set())
            rows = [a for a in s["agents"] if a["agent"] in wanted]
            if not rows:
                return say(lang, "agent_none", agent=self.status.name(args["agent"]))
            return "\n".join(say(lang, "agent_line", agent=a["name"], id=a["task_id"], title=a["task"], status=word(lang, "progress_word", a["status"]),
                                 more=f" {a['blocker'] or a['summary']}"[:500] if a["blocker"] or a["summary"] else "") for a in rows[:8])
        tests = f"{s['tests']['agent']}: {s['tests']['state']} ({s['tests']['evidence'] or '-'})" + ("\n" + "\n".join("- " + d for d in s["tests"]["defects"][:10]) if s["tests"]["defects"] else "") if s["tests"] else ""
        last = s["releases"][0] if s["releases"] else None
        release = f"{word(lang, 'env', last['environment'])}, {last['status'].replace('_', ' ')} {last['url'] or last['why']}".strip() if last else ""
        if about == "tests":
            return say(lang, "status_tests", what=tests) if tests else say(lang, "no_tests")
        if about == "deployment":
            return (say(lang, "status_release", what=release) if release else say(lang, "no_release")) + (" " + say(lang, "held") if s["deploy_hold"] else "")
        phase = s["phase"]
        lines = [say(lang, "status_head", name=s["project"]["name"], percent=s["percent"], phase=(phase["title_ar"] if lang == "ar" else phase["title"]) if phase else "") if s["delivery"] or s["agents"]
                 else say(lang, "status_none", name=s["project"]["name"])]
        t = s["tasks"]
        lines.append(say(lang, "status_tasks", done=t["completed"], open=t["pending"], failed=t["failed"], blocked=t["blocked"]))
        active = [f"{a['name']} (#{a['task_id']} {a['task'][:80]})" for a in s["agents"] if a["status"] in ("running", "pause_requested", "cancel_requested")]
        lines.append(say(lang, "status_agents", list="; ".join(active)) if active else say(lang, "status_idle"))
        if s["waiting"]:
            lines.append(say(lang, "status_waiting", list="; ".join(w["title"] for w in s["waiting"][:6])))
        lines.append(say(lang, "status_tests", what=tests) if tests else say(lang, "no_tests"))
        lines.append(say(lang, "status_release", what=release) if release else say(lang, "no_release"))
        if s["deploy_hold"]:
            lines.append(say(lang, "held"))
        return "\n".join(lines)

    def _explain(self, bad: dict[str, Any], lang: str) -> str:
        """The same failure in simple words, when a model is free to write them."""
        from ..security.redaction import redact_text
        try:
            r = self.f.gateway.chat("commander", ChatRequest([ChatMessage("system", "Explain this failure of a software project to its owner in at most three simple sentences in "
                                                                          + ("Arabic" if lang == "ar" else "English") + ". Use only what the text says. If the cause is not in it, say so."),
                                                              ChatMessage("user", redact_text(f"{bad['where']}\n{bad['why']}")[:4000])], temperature=0.0, max_tokens=300), slot_timeout=10, retries=0)
            return (r.content or "").strip()[:1200]
        except Exception:
            return ""

