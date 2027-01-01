"""Orders: what AAI Commander really does after a message, step by step, through the factory's own engines.

Every step is checked again when it runs, with the rights the person has at that moment. What an order did is stored after every
step, so AAI goes on after a restart without doing anything twice. A step that has to wait (a running agent stops only
after its current action) is looked at again in the next round and keeps nobody else waiting.
"""

from __future__ import annotations

import re
from typing import Any

from ..orchestrator.engine import OrchestratorError
from ..pipeline.engine import _RULES, PIPELINE_DECIDERS, PipelineError
from ..security.rbac import can_access_project, can_approve_stage, has_permission
from ..storage.db import dumps, loads
from . import brief as briefs
from . import planner
from .status import ACTIVE, PHASES
from .store import CommanderError
from .words import say, step_title, word, word_all

ASK, DANGER = "ask", "danger"
# What starts work is confirmed in the assisted mode. What cannot simply be undone is confirmed in every mode.
GATES = {"create_project": ASK, "start_delivery": ASK, "change": ASK, "assign": ASK, "deploy": ASK, "manual": ASK, "reassign": ASK, "cancel": DANGER, "rollback": DANGER}
NEEDS = {"create_project": "project.create", "start_delivery": "task.create", "change": "task.create", "assign": "task.create", "test": "task.create", "manual": "task.create",
         "instruct": "task.create", "pause": "task.control", "resume": "task.control", "cancel": "task.control", "retry": "task.control", "reassign": "task.control",
         "hold_deployment": "task.control", "deploy": "task.control", "rollback": "task.control", "approve": "approval.decide"}
DANGEROUS = re.compile(r"\b(?:drop|truncate|wipe|erase|purge)\b.{0,40}\b(?:table|database|schema|data|records?)\b|\bdelete\b.{0,30}\b(?:all|every|the whole|customer|user|production)\b.{0,30}\b(?:data|records?|users?|customers?|orders?|files|tables?|database)\b"
                       r"|\b(?:delete|drop)\b.{0,20}\b(?:database|table)\b|\b(?:buy|purchase|subscribe to|pay for)\b.{0,40}\b(?:licen[cs]e|plan|service|server|domain|hosting|subscription|credits?)\b"
                       r"|\b(?:grant|give|make)\b.{0,40}\b(?:admin(?:istrator)?|root|superuser)\b.{0,20}\b(?:rights?|access|role|permissions?)?|\bpublish\b.{0,40}\b(?:public(?:ly)?|internet|social media)\b"
                       r"|احذف.{0,30}(?:قاعدة البيانات|كل البيانات|جميع البيانات|الجدول)|امسح.{0,20}(?:البيانات|قاعدة)|اشتر", re.I)
DELETE_PROJECT = re.compile(r"\b(?:delete|erase|destroy)\b.{0,20}\bprojects?\b|احذف.{0,15}(?:المشروع|مشروع)", re.I)
AREAS = {"ui": {"ui_ux_design", "frontend_development"}, "ux": {"ui_ux_design"}, "design": {"ui_ux_design"}, "frontend": {"frontend_development"}, "backend": {"backend_development"},
         "database": {"database_development"}, "security": {"security_testing"}, "performance": {"performance_load_testing"}, "documentation": {"documentation"}, "manual": {"documentation"},
         "test": planner.TESTERS, "tests": planner.TESTERS, "testing": planner.TESTERS, "development": {"autonomous_coding", *planner.WRITES_CODE}, "coding": {"autonomous_coding", *planner.WRITES_CODE},
         "requirements": {"business_requirements"}, "تصميم": {"ui_ux_design"}, "التصميم": {"ui_ux_design"}, "واجهة": {"ui_ux_design", "frontend_development"}, "الواجهة": {"ui_ux_design", "frontend_development"},
         "اختبار": planner.TESTERS, "الاختبارات": planner.TESTERS, "التطوير": {"autonomous_coding", *planner.WRITES_CODE}}
TEAM_ROLE = {"ui_ux_design": "ui_ux_designer", "business_requirements": "business_analyst", "enterprise_architecture": "solution_architect", "performance_load_testing": "performance_tester",
             "playwright_automation": "qa_automation", "documentation": "technical_writer", "deployment": "devops_engineer", "ci_cd": "devops_engineer"}
DUTY = {
    "ui_ux_design": "Improve or change the design for this request. Write the design decisions, colours, layout and states that the frontend developer needs to docs/aai/commander/design.md, and change the style files if the application has them.",
    "frontend_development": "Change the screens for this request in the existing code. Follow docs/aai/commander/design.md if it exists. Keep everything else as it is. Build, and run the tests.",
    "backend_development": "Change the server side for this request in the existing code: reproduce a defect first, correct its cause, add a test that fails without the change. Build, and run the tests.",
    "database_development": "Look at the schema, the queries and the indexes for this request. Make changes as migrations. Never drop or empty a table and never delete data. State what was measured before and after.",
    "documentation": "Write or update docs/aai/USER_MANUAL.md (English) and docs/aai/USER_MANUAL.ar.md (Arabic): every screen and function that the application really has, one '## ' heading per topic, numbered steps.",
}
TEST_DUTY = {
    "functional": "Run the functional and regression tests of the whole application. Check the functions of the request and that what worked before still works.",
    "automation": "Test the user interface in a browser: open the main screens, fill in the forms, check the results. Keep the tests in the project.",
    "security": "Run the security scan and check every finding in the code. Test sign-in, permissions, input validation and secrets in the source code.",
    "performance": "Measure the response times of the main functions and of the slow queries, and compare them with the requirements.",
}
VERDICT = ("\n\nRun real commands, a browser or a scan: a result without them does not count. Do not correct the application yourself. Record each defect with defect_log."
           " End your summary with one line DEFECT: <title> for each open defect, and a last line RESULT: PASSED or RESULT: FAILED.")


class Wait(Exception):
    """The step cannot run yet. It is tried again in the next round."""


class Orders:
    def __init__(self, f: Any, store: Any, releases: Any, status: Any) -> None:
        self.f, self.db, self.store, self.releases, self.status = f, f.db, store, releases, status
        self.files: Any = None

    # ------------------------------------------------------------------ who may
    def user(self, username: str) -> Any:
        row = self.db.one("SELECT id FROM users WHERE username=? AND active=1", (username,))
        if not row:
            raise PermissionError("The account is not active any more.")
        return self.f.users.get(row["id"])

    def check(self, user: Any, action: str, pid: int | None) -> None:
        need = NEEDS.get(action, "project.read")
        if not has_permission(user.roles, need):
            raise PermissionError(f"your role does not have the right \"{need}\".")
        if pid and not can_access_project(user.roles, user.projects, pid):
            raise PermissionError("you have no access to this project.")

    # ------------------------------------------------------------------ make an order
    def steps(self, actions: list[dict[str, Any]], *, mode: str, text: str, language: str) -> list[dict[str, Any]]:
        danger = bool(DANGEROUS.search(text))
        out = []
        for a in actions:
            action, args = a["action"], a["args"]
            if action in planner.READ_ONLY:
                continue
            gate = GATES.get(action, "")
            if (danger and action in ("change", "assign", "instruct", "retry")) or (action == "deploy" and args.get("environment") == "production"):
                gate = DANGER
            if gate == ASK and mode == "full_auto":
                gate = ""
            step = {"action": action, "args": args, "gate": gate, "status": "todo", "text": "", "tasks": [], "title": ""}
            out.append(step)
            if action == "create_project":
                out.append({"action": "start_delivery", "args": {}, "gate": gate, "status": "todo", "text": "", "tasks": [], "title": ""})
        for s in out:
            s["title"] = step_title(language, s["action"], s["args"], self.f.catalog.agents)
        return out

    def run(self, o: dict[str, Any]) -> list[str]:
        """Goes as far as it can. Returns what there is to say."""
        said: list[str] = []
        for step in o["steps"]:
            if step["status"] in ("done", "cancelled"):
                continue
            if step["status"] == "failed":
                break
            if step["gate"] and not o["data"].get("confirmed"):
                o["status"] = "waiting_confirmation"
                self.store.save_order(o)
                return said
            try:
                user = self.user(o["username"])
                self.check(user, step["action"], o["project_id"])
                text = getattr(self, f"do_{step['action']}")(o, step, user)
                step.update(status="done", text=text or "")
            except Wait as w:
                first = step["status"] != "waiting"
                step["status"] = "waiting"
                if first and str(w):
                    said.append(str(w))
                self.store.save_order(o)
                return said
            except PermissionError as e:
                step.update(status="failed", text=say(o["language"], "refused", why=str(e)))
            except (ValueError, LookupError, OrchestratorError, PipelineError, RuntimeError, OSError) as e:
                step.update(status="failed", text=say(o["language"], "could_not", why=str(e)[:600]))
            if step["text"]:
                said.append(step["text"])
            self.store.save_order(o)
            if step["status"] == "failed":
                break
        failed = any(s["status"] == "failed" for s in o["steps"])
        o["status"] = "working" if self.work_of(o) else "attention" if failed else "done"
        if failed:
            o["data"]["step_failed"] = True
        self.store.save_order(o)
        return said

    @staticmethod
    def work_of(o: dict[str, Any]) -> bool:
        d = o["data"]
        return bool(d.get("tasks") or d.get("release") or d.get("pipeline") or d.get("manual"))

    def confirm(self, o: dict[str, Any], accept: bool) -> None:
        if o["status"] != "waiting_confirmation":
            raise CommanderError("This is already decided.")
        if accept:
            o["data"]["confirmed"] = True
            o["status"] = "running"
        else:
            for s in o["steps"]:
                if s["status"] in ("todo", "waiting"):
                    s["status"] = "cancelled"
            o["status"] = "working" if self.work_of(o) else "cancelled"
        self.store.save_order(o)

    # ------------------------------------------------------------------ helpers
    def pid(self, o: dict[str, Any]) -> int:
        if not o["project_id"]:
            raise CommanderError(say(o["language"], "need_project"))
        return int(o["project_id"])

    def team(self, pid: int) -> dict[str, Any] | None:
        return self.f.teams.of_project(pid) if self.f.orchestrator.project(pid)["execution_mode"] == "team" else None

    def running(self, pid: int) -> dict[str, Any] | None:
        p = self.status.pipeline(pid)
        return p if p and p["status"] not in ("completed", "cancelled") else None

    def find(self, pid: int, what: str, states: tuple[str, ...]) -> tuple[list[dict[str, Any]], bool]:
        """The tasks that the words mean, and whether that is sure."""
        rows = self.db.query(f"SELECT id, title, agent_id, stage, status, created_by, error FROM tasks WHERE project_id=? AND status IN ({','.join('?' * len(states))}) ORDER BY id", (pid, *states))
        words = [w for w in re.findall(r"#?[\w]+", what.casefold()) if w not in ("all", "the", "and", "changes", "change", "task", "tasks", "work", "current")]
        if not words:
            return rows, True
        number = {int(w.lstrip("#")) for w in words if w.lstrip("#").isdigit()}
        if number:
            return [r for r in rows if r["id"] in number], True
        agents = set().union(*(AREAS.get(w, set()) for w in words))
        named = planner.agent_named(what)
        hit = [r for r in rows if r["agent_id"] in agents or r["agent_id"] == named]
        if not hit:
            hit = [r for r in rows if all(w in f"{r['title']} {self.status.name(r['agent_id'])}".casefold() for w in words)]
        return (hit, True) if hit else (rows, False)

    def names(self, rows: list[dict[str, Any]]) -> str:
        return "; ".join(f"#{r['id']} {r['title'][:80]} ({self.status.name(r['agent_id'])})" for r in rows[:8]) + (" …" if len(rows) > 8 else "")

    def file(self, pid: int, by: str) -> str:
        """The current instructions as a file in the project, where every agent can read them."""
        b = self.store.brief(project_id=pid)
        text = briefs.master_prompt(self.f.orchestrator.project(pid)["name"], b["body"] if b else briefs.empty(), self.store.said(conversation_id=None, project_id=pid), b["version"] if b else 0)
        files = []
        for m in self.store.attached(pid):
            files += self.files.into(m["conversation_id"], m["attachments"], lambda rel, data: self.f.checkpoints.put(pid, rel, data))
        if files:
            text += "\n\n## FILES FROM THE CLIENT (in the project folder)\n\n" + "\n".join(f"- {x}" for x in files)
        self.f.checkpoints.put(pid, "docs/aai/commander/PROJECT_INSTRUCTIONS.md", text.encode("utf-8"))
        return text

    def add_tasks(self, o: dict[str, Any], step: dict[str, Any], agents: list[str], *, title: str, text: str, chain: bool = True, after: list[int] | None = None, kinds: dict[str, str] | None = None) -> list[int]:
        """Tasks for specialists. In a chain everyone continues from the result of the one before."""
        pid = self.pid(o)
        self.file(pid, o["username"])
        verify = self.f.pipelines.verify_commands(pid)
        before, out = list(after if after is not None else o["data"].get("last") or []), []
        for a in agents:
            name = self.status.name(a)
            tester = a in planner.TESTERS
            kind = (kinds or {}).get(a) or next((k for k, x in planner.TEST_AGENTS.items() if x == a), "functional")
            duty = TEST_DUTY[kind] + VERDICT if tester else DUTY.get(a, "Do your part of this request in the existing project. Keep everything else as it is, and prove your result by building and testing.")
            tid = self.f.orchestrator.create_task(
                project_id=pid, title=f"{title} [{name}]"[:300], agent_id=a, created_by=f"commander:{o['id']}", depends_on=before, priority=4,
                verify_commands=verify if a in planner.WRITES_CODE or a in ("regression_testing", "build_compilation") else [],
                instructions=f"ORDER FROM AAI COMMANDER (order {o['id']}, asked by {o['username']})\n\nREQUEST\n{text}\n\nYOUR PART\n{duty}\n\n"
                             f"The complete project instructions are in docs/aai/commander/PROJECT_INSTRUCTIONS.md. Nothing there may get lost.\n{_RULES}")
            self.store.note(pid, "commander", a, "assign", f"{title}\n\n{text}", order_id=o["id"], task_id=tid)
            out.append(tid)
            if chain:
                before = [tid]
        step["tasks"] += out
        o["data"].setdefault("tasks", []).extend(out)
        o["data"]["last"] = [out[-1]] if chain and out else out or o["data"].get("last") or []
        return out

    # ------------------------------------------------------------------ steps
    def write_brief(self, cid: int, language: str) -> str:
        """The language model writes the sections out. What it leaves out is put back, and without it the sorted words stay.
        Returns who wrote it, or "" when the person said more meanwhile and it must be done again."""
        b = self.store.brief(conversation_id=cid)
        said = "\n\n".join(self.store.said(conversation_id=cid, project_id=None))
        if not b or not said or b["reason"] == "Edited by hand":
            return "person"
        made: dict[str, list[str]] | None = None
        model = ""
        try:
            for part in briefs.pieces(said):
                r = planner.chat(self.f.gateway, planner.ChatRequest([planner.ChatMessage("system", briefs.prompt(language)), planner.ChatMessage("user", part)],
                                                                          json_mode=True, temperature=0.1, max_tokens=4000), wait=600, seconds=300)
                new = briefs.clean(briefs.read_json(r.content or ""))
                made, model = briefs.merge(made, new) if made else new, r.model_id
        except Exception as e:  # no model or no JSON: the words of the person, sorted, are a complete instruction too
            return f"rules ({str(e)[:200] or type(e).__name__})"
        if not made or not any(made.values()):
            return "rules (the answer of the model was empty)"
        made, back = briefs.keep_facts(made, said)
        latest = self.store.brief(conversation_id=cid)
        if not latest:  # the project was created or the conversation left
            return "person"
        if latest["version"] != b["version"]:
            return "person" if latest["reason"] == "Edited by hand" else ""
        self.store.save_brief(briefs.with_standards(made), conversation_id=cid, project_id=None, changes=[], by="commander",
                              reason="Written out by the language model" + (f"; put back: {', '.join(back)}"[:300] if back else ""))
        return model

    def do_create_project(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        cid, args = o["conversation_id"], step["args"]
        full = self.store.talk(cid)["mode"] == "full_auto"
        if full and o["data"].get("brief") == "todo":
            raise Wait("")  # the model still writes the instructions out. Who pressed Start gets exactly the version that they saw.
        note = ""
        if full and not set(user.roles) & PIPELINE_DECIDERS:
            full, note = False, " " + say(o["language"], "no_autopilot")
        name = args["name"]
        taken = {r["name"].casefold() for r in self.db.query("SELECT name FROM projects")}
        n = 2
        while name.casefold() in taken:
            name, n = f"{args['name']} {n}", n + 1
        b = self.store.brief(conversation_id=cid)
        about = (b["body"]["objective"][:1] if b else None) or [name]
        pid = self.f.orchestrator.create_project(created_by=user.username, name=name, description=about[0][:1000], scenario="new_application", automation_mode="fully_automatic")
        if full:
            self.f.approvals.autopilot.set(pid, "autopilot", user=user)
        if "administrator" not in user.roles and pid not in user.projects:
            self.f.users.update(user.id, projects=[*user.projects, pid])
        args["name"] = name
        o["project_id"] = pid
        self.store.save_order(o)
        # The conversation, its instructions and the person's words belong to this project from now on.
        self.db.execute("UPDATE commander_briefs SET project_id=? WHERE conversation_id=? AND project_id IS NULL", (pid, cid))
        for m in self.store.messages(cid, limit=2000):
            if m["data"].get("instruction") and not m["data"].get("project_id"):
                self.store.set_message(m["id"], data={**m["data"], "project_id": pid})
        self.store.set_talk(cid, project_id=pid, title=name)
        return note.strip()

    def do_start_delivery(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        pid = self.pid(o)
        team = self.team(pid)
        if team:
            if team["status"] != "paused":
                return say(o["language"], "already_running")
            self.f.teams.control(team["id"], "resume", user)
            return say(o["language"], "resumed", what=word_all(o["language"]))
        if self.running(pid):
            return say(o["language"], "already_running")
        b = self.store.brief(project_id=pid)
        if not b:
            said = self.store.said(conversation_id=None, project_id=pid)
            if not said:
                raise CommanderError("There are no project instructions yet. Tell me what the application has to do.")
            b = self.store.save_brief(briefs.with_standards(briefs.sort_text("\n".join(said))), conversation_id=o["conversation_id"], project_id=pid, changes=[], reason="Made from the conversation", by="commander")
        if b["status"] != "approved":
            b = self.store.save_brief(b["body"], conversation_id=o["conversation_id"], project_id=pid, changes=[], reason="Approved by starting the project", by=user.username, status="approved")
        text = self.file(pid, user.username)
        tech = step["args"].get("technology") or planner.technology("\n".join(b["body"]["technology"])) or next((s["args"].get("technology") for s in o["steps"] if s["action"] == "create_project"), "") or ""
        name = self.f.orchestrator.project(pid)["name"]
        design = briefs.theme(b["body"])
        pipe = self.f.pipelines.start(project_id=pid, request=text, created_by=user.username, title=name, options={k: v for k, v in (("design", design), ("technology", tech)) if v})
        o["data"]["pipeline"] = pipe
        p = self.f.pipelines.get(pipe)
        stage = next((s for s in p["stages"] if s["status"] in ("running", "waiting", "pending")), {"title": "", "key": ""})
        first = next((ar for _, _, ar, keys, _ in PHASES if stage["key"] in keys), stage["title"]) if o["language"] == "ar" else stage["title"]
        self.store.note(pid, "commander", "business_requirements", "assign", text, order_id=o["id"], task_id=next((s["task_id"] for s in p["stages"] if s["task_id"]), None))
        return say(o["language"], "created" if any(s["action"] == "create_project" for s in o["steps"]) else "started", name=name, first=first)

    def record_change(self, o: dict[str, Any], user: Any, text: str, changes: list[dict[str, Any]]) -> dict[str, Any]:
        """A new version of the instructions: what it was before stays readable."""
        pid = self.pid(o)
        b = self.store.brief(project_id=pid)
        body = b["body"] if b else briefs.empty()
        if any(c.get("section") == "branding" and c.get("op") != "remove" and briefs.FACTS["colour"].search(str(c.get("text") or "")) for c in changes):
            extra = briefs.replaced_colours(body, next(str(c["text"]) for c in changes if c.get("section") == "branding" and c.get("text")))
            if extra:
                changes = extra + [c for c in changes if c.get("section") != "branding"]
        new, done = briefs.apply_changes(body, changes)
        if not done:
            new, done = briefs.apply_changes(body, [{"section": briefs.section_of(text), "op": "add", "text": text[:4000]}])
        if not done:
            return b or self.store.save_brief(new, conversation_id=o["conversation_id"], project_id=pid, changes=[], reason=text, by=user.username, status="approved")
        return self.store.save_brief(new, conversation_id=o["conversation_id"], project_id=pid, changes=done, reason=text, by=user.username, status="approved" if b and b["status"] == "approved" else "draft")

    def do_change(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        pid, args, lang = self.pid(o), step["args"], o["language"]
        text, area = args["instructions"], args["area"]
        p = self.running(pid)
        # The steps that the change stops must have stopped first, or two agents would write the same files.
        touched = {"ui_ux", "development"} if area == "ui" else {s["key"] for s in (p or {}).get("stages", [])}
        for s in (p or {}).get("stages", []):
            if s["key"] in touched and s["task_id"] and s["status"] not in ("succeeded", "skipped") and self.f.orchestrator.task(s["task_id"])["status"] in ("pause_requested", "cancel_requested"):
                raise Wait(say(lang, "change_wait"))
        if "version" not in step:  # once, also when the step has to wait afterwards
            b = self.record_change(o, user, text, args.get("changes") or [])
            step["version"] = b["version"]
            self.store.save_order(o)
            self.file(pid, user.username)
        note = say(lang, "changed_brief", version=step["version"])
        team = self.team(pid)
        if team:
            t = self.f.teams.add_task(team["id"], {"title": args["title"], "role": "ui_ux_designer" if area == "ui" and self._has_role(team, "ui_ux_designer") else "developer", "description": text, "priority": 1}, user)
            return f"{note} {say(lang, 'team_task', code=t['code'], title=t['title'])}"
        if p is None and not (self.status.pipeline(pid) or {}).get("id"):
            if self.db.one("SELECT id FROM tasks WHERE project_id=? LIMIT 1", (pid,)) or self._has_code(pid):
                return f"{note} {self._work(o, step, text, args['title'], planner.people_for(text, self.situation(pid)) if area != 'ui' else ['ui_ux_design', 'frontend_development', 'regression_testing'])}"
            return note
        last = p or self.status.pipeline(pid)
        stages = {s["key"]: s for s in last["stages"]}  # type: ignore[index]
        built = stages["development"]["status"] in ("succeeded", "skipped") or last["status"] in ("completed",)  # type: ignore[index]
        if built and area == "ui":
            return f"{note} {self._work(o, step, text, args['title'], ['ui_ux_design', 'frontend_development', 'regression_testing'])}"
        if built:
            cr = self.f.pipelines.create_change_request(last["id"], title=args["title"], prompt=text, user=user)  # type: ignore[index]
            o["data"]["pipeline"] = last["id"]  # type: ignore[index]
            o["data"]["cr"] = cr
            self.store.note(pid, "commander", "change_impact", "assign", text, order_id=o["id"])
            return f"{note} {say(lang, 'change_request', id=cr)}"
        if p is None:
            return note
        tech = planner.technology(text) if area == "technology" else ""
        b2 = self.store.brief(project_id=pid)
        self.f.pipelines.amend(p["id"], text=text, user=user, design=briefs.theme(b2["body"]) if area == "ui" and b2 else None, technology=tech)
        key = {"ui": "ui_ux", "technology": "technology"}.get(area, "requirements")
        o["data"]["pipeline"] = p["id"]
        if stages[key]["status"] == "pending" and not stages[key]["task_id"]:
            return f"{note} {say(lang, 'change_later')}"
        p["context"].pop("paused", None)
        fresh = self.f.pipelines.get(p["id"])
        if fresh["context"].pop("paused", None):
            self.f.pipelines._save_ctx(p["id"], fresh["context"])
        self.f.pipelines.retry(p["id"], key, user=user, note=text)
        for agent in {"ui": ("ui_ux_design", "frontend_development")}.get(area, ("business_requirements",)):
            self.store.note(pid, "commander", agent, "change", text, order_id=o["id"], task_id=next((s["task_id"] for s in self.f.pipelines.get(p["id"])["stages"] if s["key"] == key), None))
        return f"{note} {say(lang, 'change_redo', stage=stages[key]['title'])}"

    def _has_role(self, team: dict[str, Any], base: str) -> bool:
        return any(m["base"] == base for m in self.f.teams.members(team["id"]))

    def _has_code(self, pid: int) -> bool:
        ws = self.f.orchestrator.workspace(pid)
        return ws.is_dir() and any(x.is_file() for d in ws.iterdir() if d.name not in ("docs", ".git", ".aai") for x in ([d] if d.is_file() else d.glob("*")))

    def situation(self, pid: int | None) -> dict[str, Any]:
        """What the planner has to know about the project to choose the right people."""
        if not pid:
            return {"project": None}
        p = self.status.pipeline(pid)
        ws = self.f.orchestrator.workspace(pid)
        dev = next((s["status"] for s in (p or {}).get("stages", []) if s["key"] == "development"), None)
        front = any(next(ws.glob(x), None) for x in ("frontend", "client", "**/package.json", "templates", "resources/views", "src/main/webapp", "*.html")) if ws.is_dir() else False
        return {"project": {"id": pid}, "built": dev == "succeeded" or (p is None and self._has_code(pid)), "has_frontend": bool(front)}

    def _work(self, o: dict[str, Any], step: dict[str, Any], text: str, title: str, agents: list[str]) -> str:
        known = self.f.catalog.agents
        agents, notes = planner.staff(agents, known=known, available=self.f.catalog.availability)
        if not agents:
            raise CommanderError(" ".join(notes) or "No agent can do this on this computer.")
        pid = self.pid(o)
        team = self.team(pid)
        if team:
            base = TEAM_ROLE.get(agents[0], "tester" if agents[0] in planner.TESTERS else "developer")
            t = self.f.teams.add_task(team["id"], {"title": title if len(title) > 4 else f"Task: {title}", "role": base if self._has_role(team, base) else "developer", "description": text, "priority": 1}, self.user(o["username"]))
            return say(o["language"], "team_task", code=t["code"], title=t["title"])
        self.add_tasks(o, step, agents, title=title, text=text)
        return " ".join([say(o["language"], "assigned", agents=", ".join(self.status.name(a) for a in agents), title=title), *notes])

    def do_assign(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        return self._work(o, step, step["args"]["instructions"], step["args"]["title"], step["args"]["agents"])

    def do_test(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        pid, kinds, lang = self.pid(o), step["args"]["kinds"], o["language"]
        if not self._has_code(pid) and not self.team(pid):
            coming = (self.status.pipeline(pid) or {}).get("status") not in (None, "completed", "cancelled")
            raise CommanderError("There is no application to test yet. The delivery runs these tests when the application is built, before any deployment." if coming
                                 else "There is no application to test in this project yet.")
        if self.team(pid):
            return self._work(o, step, "\n".join(TEST_DUTY[k] for k in kinds), ", ".join(word(lang, "kind", k) for k in kinds) + " tests", [planner.TEST_AGENTS[kinds[0]]])
        before, out, notes = list(o["data"].get("last") or []), [], []
        for k in kinds:
            agents, more = planner.staff([planner.TEST_AGENTS[k]], known=self.f.catalog.agents, available=self.f.catalog.availability)
            notes += more
            if agents:
                out += self.add_tasks(o, step, agents, title=f"{word('en', 'kind', k).capitalize()} tests", text=TEST_DUTY[k], after=before, kinds={agents[0]: k})
        if not out:
            raise CommanderError(" ".join(notes))
        o["data"]["last"] = out
        return " ".join([say(lang, "testing", kinds=", ".join(word(lang, "kind", k) for k in kinds)), *notes])

    def do_pause(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        pid, lang, what = self.pid(o), o["language"], step["args"]["what"]
        team = self.team(pid)
        if team:
            self.f.teams.control(team["id"], "pause", user)
            return say(lang, "paused", what=word_all(lang))
        rows, sure = self.find(pid, what, ("queued", "running"))
        every = what == "all" or not sure
        p, held = self.running(pid), []
        if every and p and p["status"] != "paused" and set(user.roles) & PIPELINE_DECIDERS:
            self.f.pipelines.pause(p["id"], user=user)
            held.append("delivery")
            rows = [r for r in rows if r["created_by"] != f"pipeline:{p['id']}"]
        for r in rows:
            try:
                self.f.orchestrator.control(r["id"], "pause", user.username)
            except OrchestratorError:
                continue
            held.append(r)
            self.store.note(pid, "commander", r["agent_id"], "pause", f"Stop after the current step. {user.username} paused this work.", order_id=o["id"], task_id=r["id"])
        if not held:
            return say(lang, "nothing_to", action=word(lang, "verb", "pause"))
        if not sure:
            return say(lang, "paused_all_unsure")
        return say(lang, "paused", what=word_all(lang) if every else self.names([h for h in held if isinstance(h, dict)]))

    def do_resume(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        pid, lang, what = self.pid(o), o["language"], step["args"]["what"]
        team = self.team(pid)
        if team:
            self.f.teams.control(team["id"], "resume", user)
            return say(lang, "resumed", what=word_all(lang))
        rows, _ = self.find(pid, what, ("paused", "pause_requested"))
        p, done = self.running(pid), False
        if p and p["status"] == "paused":
            self.f.pipelines.resume(p["id"], user=user)
            done = True
        for r in rows:
            if self.f.orchestrator.resume_paused(r["id"], user.username):
                done = True
                self.store.note(pid, "commander", r["agent_id"], "resume", "Go on with this work.", order_id=o["id"], task_id=r["id"])
        if what == "all" and self.releases.let_go(pid, user.username):
            done = True
        return say(lang, "resumed", what=self.names(rows) or word_all(lang)) if done else say(lang, "nothing_to", action=word(lang, "verb", "resume"))

    def do_cancel(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        pid, lang, what = self.pid(o), o["language"], step["args"]["what"]
        rows, sure = self.find(pid, what, ("queued", "waiting_approval", "paused", "running"))
        if not rows and not self.running(pid) and not self.team(pid):
            return say(lang, "nothing_to", action=word(lang, "verb", "cancel"))
        if not sure:  # what is cancelled is gone: never guess
            raise CommanderError(say(lang, "which", list=self.names(rows)))
        team = self.team(pid)
        if team and what == "all":
            self.f.teams.control(team["id"], "cancel", user)
            return say(lang, "cancelled", what=word_all(lang))
        p = self.running(pid)
        if what == "all" and p:
            self.f.pipelines.cancel(p["id"], user=user)
            self.releases.cancel(pid, user.username)
        for r in rows:
            try:
                self.f.orchestrator.control(r["id"], "cancel", user.username)
                self.store.note(pid, "commander", r["agent_id"], "cancel", f"{user.username} cancelled this work.", order_id=o["id"], task_id=r["id"])
            except OrchestratorError:
                pass  # the delivery has stopped it already
        return say(lang, "cancelled", what=word_all(lang) if what == "all" else self.names(rows))

    def do_retry(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        pid, lang, args = self.pid(o), o["language"], step["args"]
        p = self.running(pid)
        stage = next((s for s in (p or {}).get("stages", []) if s["status"] in ("failed", "blocked")), None)
        rows, sure = self.find(pid, args["what"], ("failed", "blocked"))
        inside = {s["task_id"] for s in (p or {}).get("stages", [])} | {r["id"] for r in rows if r["created_by"].startswith("pipeline:")}
        done = []
        if stage and (args["what"] == "all" or not sure or any(r["id"] == stage["task_id"] for r in rows)):
            self.f.pipelines.retry(p["id"], stage["key"], user=user, note=args.get("note") or "")  # type: ignore[index]
            o["data"]["pipeline"] = p["id"]  # type: ignore[index]
            done.append(stage["title"])
        mine = [r for r in rows if r["id"] not in inside]
        if mine and not done and args["what"] == "all":  # the newest failure and what waited for it
            failed = [r for r in mine if r["status"] == "failed"]
            mine = (failed[-1:] + [r for r in mine if r["status"] == "blocked" and failed and r["id"] > failed[-1]["id"]]) or mine[-1:]
        for r in mine if not done else []:
            self.restart(pid, r, args.get("note") or f"The last attempt ended with: {str(r['error'] or '')[:1500]}", o)
            done.append(f"#{r['id']} {r['title'][:80]}")
            o["data"].setdefault("tasks", []).append(r["id"])
        last = next(iter(self.releases.list(pid, 1)), None)
        if not done and last and last["status"] in ("failed", "rejected") and last["kind"] == "deploy":
            o["data"]["release"] = self.releases.request(pid, last["environment"], user.username)
            done.append(word(lang, "env", last["environment"]))
        return say(lang, "retried", what="; ".join(done)) if done else say(lang, "nothing_to", action=word(lang, "verb", "retry"))

    def restart(self, pid: int, task: dict[str, Any], why: str, o: dict[str, Any] | None = None) -> None:
        """A failed task again, with the reason in its instructions."""
        t = self.f.orchestrator.task(task["id"])
        if t["status"] == "failed":
            text = re.split(r"\n\nCORRECTION FROM AAI COMMANDER", t["instructions"])[0]
            self.f.orchestrator.update_task_plan(t["id"], instructions=f"{text}\n\nCORRECTION FROM AAI COMMANDER\n{why}", actor="commander")
        if self.f.orchestrator.task(t["id"])["status"] in ("failed", "cancelled", "blocked"):
            self.f.orchestrator.control(t["id"], "retry", "commander")
        self.store.note(pid, "commander", t["agent_id"], "correction", why, order_id=(o or {}).get("id"), task_id=t["id"])

    def do_instruct(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        """More words for work that is under way: a running agent stops after its step, reads them and goes on."""
        pid, lang, args = self.pid(o), o["language"], step["args"]
        orch = self.f.orchestrator
        team = self.team(pid)
        if team:
            self.f.teams.note(team["id"], "ALL", args["instructions"], user)
            return say(lang, "instructed", agents=word_all(lang))
        if "told" not in step:
            rows, _ = self.find(pid, args["what"], ("queued", "running", "paused", "pause_requested"))
            if not rows:
                return say(lang, "nothing_to", action=word(lang, "verb", "instruct"))
            step["told"] = {str(r["id"]): r["status"] for r in rows}
            for r in rows:
                if r["status"] == "running":
                    try:
                        orch.control(r["id"], "pause", "commander")
                    except OrchestratorError:
                        pass
            self.store.save_order(o)
        stopping = [t for t in step["told"] if step["told"][t] != "ok" and orch.task(int(t))["status"] in ACTIVE]
        if stopping:
            raise Wait(say(lang, "change_wait"))
        names = []
        for tid, was in step["told"].items():
            t = orch.task(int(tid))
            if was == "ok":
                names.append(self.status.name(t["agent_id"]))
                continue
            if t["status"] not in ("queued", "paused"):
                continue
            self.tell(t, f"{user.username}: {args['instructions']}")
            if was == "running" and t["status"] == "paused":
                orch.resume_paused(t["id"], "commander")
            step["told"][tid] = "ok"
            self.store.save_order(o)
            self.store.note(pid, "commander", t["agent_id"], "instruct", args["instructions"], order_id=o["id"], task_id=t["id"])
            names.append(self.status.name(t["agent_id"]))
        return say(lang, "instructed", agents=", ".join(dict.fromkeys(names))) if names else say(lang, "nothing_to", action=word(lang, "verb", "instruct"))

    def tell(self, t: dict[str, Any], text: str) -> None:
        more = f"\n\nADDITIONAL INSTRUCTION FROM AAI COMMANDER\n{text}"
        cp = self.db.one("SELECT step, state FROM checkpoints WHERE task_id=?", (t["id"],))
        state = loads(cp["state"], None) if cp else None
        if isinstance(state, dict) and isinstance(state.get("messages"), list):  # it goes on from there and reads this next
            state["messages"].append({"role": "user", "content": more.strip()})
            self.db.execute("UPDATE checkpoints SET state=? WHERE task_id=?", (dumps(state), t["id"]))
        self.f.orchestrator.update_task_plan(t["id"], instructions=t["instructions"] + more, actor="commander")

    def do_reassign(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        pid, lang, args = self.pid(o), o["language"], step["args"]
        t = self.f.orchestrator.task(args["task"])
        if t["project_id"] != pid:
            raise CommanderError("This task belongs to another project.")
        if t["status"] not in ("queued", "paused", "failed", "blocked") or t["approval_id"] or str(t["created_by"]).startswith(("pipeline:", "team:")):
            raise CommanderError("Only a task outside a delivery or a team that is not running can go to another agent.")
        ok, missing = self.f.catalog.availability(args["agent"])
        if not ok:
            raise CommanderError(f"{self.status.name(args['agent'])} cannot work here: {', '.join(missing)} missing.")
        old = t["agent_id"]
        self.db.execute("UPDATE tasks SET agent_id=?, stage=? WHERE id=?", (args["agent"], self.f.catalog.agents[args["agent"]]["stage"], t["id"]))
        self.db.execute("DELETE FROM checkpoints WHERE task_id=?", (t["id"],))
        self.f.orchestrator.add_event(t["id"], "reassigned", {"by": user.username, "from": old, "to": args["agent"]})
        self.f.audit.record(actor=user.username, action="task.reassign", project_id=pid, target=f"task:{t['id']}", details={"from": old, "to": args["agent"]})
        self.store.note(pid, "commander", args["agent"], "assign", f"You take over from {self.status.name(old)}: {t['title']}", order_id=o["id"], task_id=t["id"])
        if t["status"] in ("failed", "blocked"):
            self.f.orchestrator.control(t["id"], "retry", "commander")
        return say(lang, "reassigned", task=t["id"], agent=self.status.name(args["agent"]))

    def do_hold_deployment(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        self.releases.hold(self.pid(o), user.username)
        return say(o["language"], "held")

    def do_deploy(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        pid, lang, env = self.pid(o), o["language"], step["args"]["environment"]
        envname = word(lang, "env", env)
        p = self.running(pid)
        stage = next((s for s in (p or {}).get("stages", []) if s["key"] == f"deploy_{env}"), None)
        self.releases.let_go(pid, user.username)
        if stage and stage["status"] not in ("succeeded", "skipped"):
            o["data"]["pipeline"] = p["id"]  # type: ignore[index]
            return say(lang, "delivery_deploys", env=envname)
        if not self._has_code(pid):
            raise CommanderError("There is no application to deploy in this project yet.")
        tested = o["data"].get("last") or []
        if not any(s["action"] == "test" for s in o["steps"]):  # a version is built and tested before it goes to a server
            tested = self.add_tasks(o, step, ["build_compilation", "regression_testing"], title=f"Check before deployment to {env}", text="Build the latest version and test it before it is deployed.")[-1:]
        o["data"]["release"] = self.releases.request(pid, env, user.username, after=tested)
        return say(lang, "release_asked", env=envname, after=say(lang, "after_tests"))

    def do_rollback(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        pid, lang, env = self.pid(o), o["language"], step["args"]["environment"]
        _, old = self.releases.before(pid, env)
        o["data"]["release"] = self.releases.rollback(pid, env, user.username)
        return say(lang, "rollback_asked", env=word(lang, "env", env), when=str((old or {}).get("finished_at") or "")[:16].replace("T", " "))

    def do_manual(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        pid, lang = self.pid(o), o["language"]
        if not self._has_code(pid):
            raise CommanderError("There is no application to describe in this project yet.")
        self._work(o, step, "Write the user manual of this application in English and Arabic.", "User manual", ["documentation"])
        o["data"]["manual"] = {"video": step["args"]["video"], "status": "waiting"}
        return say(lang, "manual_started", video=say(lang, "manual_video") if step["args"]["video"] else "")

    def do_approve(self, o: dict[str, Any], step: dict[str, Any], user: Any) -> str:
        pid, lang, what = self.pid(o), o["language"], step["args"]["what"].casefold()
        mine = [a for a in self.f.approvals.list(status="pending", project_id=pid) if can_approve_stage(user.roles, a["stage"])]
        if not mine:
            return say(lang, "approve_none")
        words = {w for w in re.findall(r"\w{4,}", what) if w not in ("approve", "approved", "the", "this", "please")}
        hit = [a for a in mine if words & set(re.findall(r"\w{4,}", f"{a['title']} {a['stage'].replace('_', ' ')}".casefold()))] or ([] if words and len(mine) > 1 else mine)
        if len(hit) != 1:
            return say(lang, "approve_which", list="; ".join(a["title"] for a in (hit or mine)[:6]))
        self.f.approvals.decide(hit[0]["id"], user, "approve", artifact_sha=hit[0]["artifact_hash"], comment="Approved through AAI Commander")
        self.f.orchestrator.sync_approvals()
        self.f.pipelines.wake()
        return say(lang, "approved", title=hit[0]["title"])

