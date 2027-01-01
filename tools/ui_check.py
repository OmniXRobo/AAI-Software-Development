"""Open every page of the AAI interface in a real browser and check it.

    python tools/ui_check.py --out shots [--axe axe.min.js] [--browser chromium|firefox|webkit] [--lang en,ar]
                             [--width 1440,768] [--theme light,dark] [--repo .] [--only pipeline,dashboard]

For each page: script errors, failed requests, sideways scrolling of the page, untranslated labels, raw database names
in table headings and, with axe-core, accessibility rules (WCAG 2 A and AA). Everything runs on this PC with example
data; nothing is downloaded. Alignment is measured too (see ALIGNMENT). Exits 1 when a check fails. The result is written to <out>/result.json.
"""
from __future__ import annotations

import argparse
import json
import re
import socket
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

PW = "Str0ng!Passw0rd#1"
PAGES = ["commander", "library", "commander-services", "dashboard", "command", "scorecard", "pipeline", "workflow", "approvals", "projects", "applications", "graph",
         "requirements", "blueprint", "reverse", "modernization", "rules", "datamodel", "flows", "matrix", "masterdata", "architecture", "uiux", "workspace",
         "technology", "database", "integration", "share", "sourcecontrol", "transfer", "tfs", "cicd", "deployments", "testing", "security",
         "performance", "defects", "reports", "maps", "standup", "blockers", "identities", "notifications", "agents",
         "llm", "gpu", "voice", "support", "scheduler", "users", "roles", "audit", "settings", "health", "backup",
         "versions", "help", "team", "team-manager", "team-board", "team-code", "team-defects", "team-messages", "team-activity", "projects/new", *(f"blueprint:{part}" for part in ("tables", "screens", "menu", "dashboard", "flows", "rules", "roles", "connections", "technology", "versions", "build", "document"))]


# What people paste as the description of a project: a long prompt in markdown.
PROMPT = """# MASTER PROMPT: BUS TRIP BOOKING

## 1. PROJECT INITIALIZATION

Create a **new** enterprise application. It must be *traceable*, testable and measurable.

**Project Name:** Bus Trip Booking
**Project Code:** BTB

---

## 2. PROJECT OBJECTIVE

The system must manage:

1. Driver registration.
2. Bus registration:
   - Bus types and models.
   - Seat capacity.
3. Trip planning.

- [x] Requirements approved
- [ ] Screens approved

| Agent | Role | Scope |
|---|---|:---:|
| BA-01 | Business Analyst | Requirements |
| DEV-01 | Developer | `src/trips` |

```sql
SELECT id FROM trip WHERE seats > 0;
```

> Do not reuse data of other projects.
""" + "\n".join(f"\n### {n}. Module {n}\n\n- Create, list and edit records.\n- Every change is written to the audit log." for n in range(3, 14))


# A project whose application AAI has generated keeps long sentences about its technology, some of them one level down.
TECHNOLOGY = {"language": "java", "stack": "Java 21, Spring Boot 3, Spring Data JPA, Flyway, PostgreSQL or Microsoft SQL Server, React 18 with TypeScript, Vite, Playwright and JUnit 5",
              "details": {"framework": "Made by AAI from the approved blueprint: Spring Boot, React + TypeScript"}}


def seed(f) -> dict[str, int]:
    from aai.storage.db import dumps, now_iso
    f.users.create("admin", PW, display_name="Amina Saleh", roles=["administrator"], projects=["*"])
    f.users.create("omar", PW, display_name="Omar Haddad", roles=["developer"], projects=[1])
    ids = [f.orchestrator.create_project(name=n, description=d, created_by="admin", technology={"language": lang} if lang != "java" else TECHNOLOGY)
           for n, d, lang in [("Bus Trip Booking", PROMPT, "java"),
                              ("Clinic Appointments", "Patients book and change appointments.", "python"),
                              ("Fleet Maintenance", "Service plans and work orders for vehicles.", "dotnet")]]
    ws = f.orchestrator.workspace(ids[0])
    (ws / "src").mkdir(parents=True, exist_ok=True)
    (ws / "src/trip.py").write_text("class Trip:\n    def seats_left(self):\n        return self.seats - self.booked\n")
    (ws / "README.md").write_text("# Bus Trip Booking\n")
    f.knowledge.index(ids[0], ws)
    titles = [("Write the requirements specification", "business_requirements", "succeeded", None),
              ("Design the booking screens", "ui_ux_design", "succeeded", None),
              ("Build the trip module", "autonomous_coding", "running", None),
              ("Review the booking service", "code_review", "queued", None),
              ("Test seat limits", "test_case_generation", "failed", "Verification still failing after 3 attempts."),
              ("Check access rules", "security_testing", "paused", None),
              ("Prepare the user manual", "documentation", "waiting_approval", None)]
    for n, (title, agent, status, error) in enumerate(titles * 9):
        if agent not in f.catalog.agents:
            agent = "backend_development"
        tid = f.orchestrator.create_task(project_id=ids[n % 3], title=title, agent_id=agent, created_by="admin",
                                         instructions=f"{title}. Follow the approved requirements.",
                                         requires_approval=status == "waiting_approval")
        res = dumps({"summary": f"{title}: done.", "steps": 6, "verified": True,
                     "verification": [{"argv": ["pytest", "-q"], "ok": True, "exit_code": 0, "output": "14 passed"}]})
        f.db.execute("UPDATE tasks SET status=?, error=?, result=?, started_at=?, finished_at=?, attempts=1 WHERE id=?",
                     ("queued" if status == "running" and n > 6 else status, error, res if status == "succeeded" else None,
                      now_iso(), (datetime.now(timezone.utc) - timedelta(days=n % 9)).isoformat() if status in ("succeeded", "failed") else None, tid))
        f.orchestrator.add_event(tid, "action", {"step": 1, "tool": "read_file", "args": {"path": "src/trip.py"}})
        f.orchestrator.add_event(tid, "observation", {"step": 1, "tool": "read_file", "ok": True, "output": "class Trip"})
    pipe = f.pipelines.start(project_id=ids[0], request="Build a bus trip booking application with roles and reports.",
                             title="Bus Trip Booking", created_by="admin")
    stages = f.db.query("SELECT id, key, type FROM pipeline_stages WHERE pipeline_id=? ORDER BY seq", (pipe,))
    for i, s in enumerate(stages[:9]):
        f.db.execute("UPDATE pipeline_stages SET status=?, message=? WHERE id=?",
                     ("succeeded" if i < 7 else "failed" if i == 7 else "pending",
                      "The tests failed: seats can go below zero." if i == 7 else None, s["id"]))
    f.db.execute("UPDATE pipelines SET status='needs_attention' WHERE id=?", (pipe,))
    f.knowledge.upsert_rule(ids[0], "seat-limit", "Seat limit", "A trip never has more bookings than seats.", body={},
                            source="REQUIREMENTS.md", created_by="admin")
    f.models.save(ids[0], "data_model", "main", "Bus trips", {"entities": {
        "bus": {"description": "A vehicle", "fields": {"plate": {"type": "text", "length": 12, "required": True, "unique": True},
                                                       "seats": {"type": "integer", "min": 1, "max": 80, "required": True}},
                "access": {"create": ["operations"], "read": ["*"], "update": ["operations"]}},
        "driver": {"description": "Who drives", "fields": {"name": {"type": "text", "length": 80, "required": True, "personal": True},
                                                           "licence_until": {"type": "date", "required": True}}},
        "booking": {"description": "One trip", "fields": {
            "bus": {"type": "reference", "to": "bus", "required": True}, "driver": {"type": "reference", "to": "driver"},
            "return_trip": {"type": "reference", "to": "booking"}, "starts_at": {"type": "datetime", "required": True},
            "price": {"type": "decimal", "min": 0}, "state": {"type": "text", "length": 20, "values": ["draft", "approved"], "default": "draft"}},
            "unique": [["bus", "starts_at"]], "access": {"create": ["employee"], "read": ["employee", "operations"]}}}}, by="admin")
    f.models.save(ids[0], "workflow", "booking", "Booking of a trip", {
        "entity": "booking", "initial": "draft", "inputs": {"price": {"type": "number"}},
        "states": {"draft": {}, "submitted": {}, "scheduled": {}, "completed": {"final": True}, "cancelled": {"final": True}}, "transitions": {
            "submit": {"from": ["draft"], "to": "submitted", "roles": ["employee"]},
            "schedule": {"from": ["submitted"], "to": "scheduled", "roles": ["dispatcher"], "approvals": {"steps": [
                {"role": "manager"}, {"role": "finance", "when": {"field": "price", "op": ">", "value": 1000}}], "reject_to": "draft"}},
            "complete": {"from": ["scheduled"], "to": "completed", "roles": ["operations"]},
            "cancel": {"from": ["draft", "submitted", "scheduled"], "to": "cancelled", "roles": ["employee"], "comment": True}}}, by="admin")
    docs = Path(f.orchestrator.workspace(ids[0])) / "docs/aai"
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "user_stories.json").write_text(json.dumps([{
        "id": f"US-{i}", "epic": "Trips", "feature": "Booking", "title": title, "as_a": "employee", "i_want": want, "so_that": "I arrive", "screen": "booking",
        "acceptance_criteria": [{"id": "AC 01", "title": "Seats", "description": text}]} for i, (title, want, text) in enumerate([
            ("Book a seat", "book a seat on a trip", "A trip accepts at most 50 bookings, and the page shows the number of free seats next to the name of the trip."),
            ("Reserve a seat", "book a seat on a trip quickly", "A trip accepts at most 45 bookings, and the page shows the number of free seats next to the name of the trip.")], 1)]), "utf-8")
    (docs / "dev_plan.json").write_text(json.dumps([{"id": "D1", "title": "Booking", "status": "done", "stories": ["US-1"], "files": ["src/Booking.java"]}]), "utf-8")
    f.own_roles.save("fleet_manager", ["project.read", "task.create"], ["architecture"], "admin")
    for i in range(12):
        f.gateway._usage("coder", "local-ollama", "default", type("R", (), {
            "prompt_tokens": 2000 + i, "completion_tokens": 300, "latency_ms": 9000 + i * 50})(), None)
    from aai.generators import references
    f.models.save(ids[0], "blueprint", "application", "HR Management", references.REFERENCES["hrms"](), by="omar")
    # A conversation with AAI Commander about the first project: instructions, a change, a question and messages to agents
    from aai.commander import brief
    talk = f.commander.store.new_talk("admin", project_id=ids[0], title="Bus Trip Booking")
    say = f.commander.store.say
    say(talk["id"], "user", PROMPT, via="voice")
    say(talk["id"], "commander", "Yes, I understand. I will analyse your requirements, prepare the project instructions and coordinate the relevant development, design, testing and deployment agents.", data={"brief": True})
    old = brief.with_standards(brief.sort_text("Create a bus trip booking application. A seat costs AED 25.50. Use a blue design. Employees book seats and managers approve trips."))
    new, changes = brief.apply_changes(old, [{"op": "add", "section": "branding", "text": "Use a blue and white theme."}])
    f.commander.store.save_brief(old, conversation_id=talk["id"], project_id=ids[0], changes=[], reason="First instructions", by="admin", status="approved")
    f.commander.store.save_brief(new, conversation_id=talk["id"], project_id=ids[0], changes=changes, reason="Use a blue and white theme.", by="admin", status="approved")
    f.commander.store.new_order(conversation_id=talk["id"], message_id=None, project_id=ids[0], username="admin", title="Deploy", language="en", status="waiting_confirmation",
                                steps=[{"action": "deploy", "status": "pending", "args": {}}])
    say(talk["id"], "user", "لا تنشر المشروع الآن. نفذ اختبارات الأمان أولاً.", language="ar")
    say(talk["id"], "commander", "**Please confirm.** I will do this:", data={"card": True, "danger": True, "order": 1, "steps": ["Deploy the latest version to the test server"]})
    f.commander.store.note(ids[0], "commander", "functional_testing", "assign", "Test the booking of a seat and report every defect.", task_id=3)
    f.commander.store.note(ids[0], "functional_testing", "commander", "result", "14 tests passed.", task_id=3)
    return {"project": ids[0], "pipeline": pipe}


def start(home: Path):
    import uvicorn
    from aai.app import Factory
    from aai.config import load_settings
    from aai.web.server import create_app
    f = Factory(load_settings(home), password_iterations=1000)
    ids = seed(f)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(f, start_workers=False), port=port, log_level="error"))
    server.thread = threading.Thread(target=server.run, daemon=True)
    server.thread.start()
    while not server.started:
        time.sleep(0.05)
    f.orchestrator.db.execute("UPDATE tasks SET status='running' WHERE id=3")  # recover() re-queued it
    return f, server, f"http://127.0.0.1:{port}", ids


INSPECT = r"""() => {
  const seen = (e) => e.offsetParent !== null;
  const heads = [...document.querySelectorAll('th')].filter(seen).map(e => e.textContent.trim());
  const root = document.scrollingElement;
  const words = [...document.querySelectorAll('#app-view button, #app-view label > span, #app-view h3, #app-view th, #app-view .label')]
      .filter(seen).map(e => e.textContent.trim()).filter(Boolean);
  return {raw: heads.filter(x => /^[a-z]+(_[a-z0-9]+)+$/.test(x)), sideways: root.scrollWidth - root.clientWidth,
          empty: document.querySelector('#page').innerText.trim().length, words};
}"""


# Alignment faults that can be measured: parts of one line that are not on one height, parts that touch each other, content
# that sticks out of its box, words that are cut, headings that do not stand over their numbers, and "null" as text.
ALIGNMENT = r"""() => {
  const out = [], page = document.querySelector('dialog[open] .dialog-body') || document.querySelector('#page');
  const box = (e) => e.getBoundingClientRect(), seen = (e) => { const b = box(e); return e.checkVisibility({visibilityProperty: true}) && b.width > 1 && b.height > 1; };
  const name = (e) => { const own = e.closest('[data-testid]'); return `${e.tagName.toLowerCase()}${typeof e.className === 'string' && e.className ? '.' + e.className.trim().split(/\s+/).join('.') : ''}`
      + `${own ? ` in ${own.dataset.testid}` : ''} "${(e.textContent || e.placeholder || '').trim().slice(0, 40)}"`; };
  const add = (kind, e, more) => out.push(`${kind}: ${name(e)}${more ? ` (${more})` : ''}`);
  const skip = (e) => e.closest('.ide, .chart, .map-wrap, svg, .thumb, .sr-only, .vc-panel');
  const CONTROL = 'input:not([type=checkbox]):not([type=radio]):not([type=hidden]), select, textarea, .btn';
  const solid = (x) => x.matches(`${CONTROL}, .card, .table-wrap, .notice, .row, .stats, .field, fieldset, summary`);
  // where the visible part of an element ends: a box at its border, a group at its last visible part
  const edge = (x, side) => { const kids = x.matches(`${CONTROL}, .card, .table-wrap, .notice, .stats, fieldset`) ? [] : [...x.children].filter((k) => seen(k) && getComputedStyle(k).position !== 'absolute');
    return !kids.length || [...x.childNodes].some((n) => n.nodeType === 3 && n.data.trim()) ? box(x)[side] : side === 'top' ? Math.min(...kids.map((k) => edge(k, side))) : Math.max(...kids.map((k) => edge(k, side))); };
  const all = [...page.querySelectorAll('*')].filter((e) => !skip(e) && seen(e));
  for (const e of all) {
    const css = getComputedStyle(e), kids = [...e.children].filter((k) => seen(k) && !['absolute', 'fixed', 'sticky'].includes(getComputedStyle(k).position));
    // one line, one height
    if (css.display.endsWith('flex') && css.flexDirection === 'row' && css.alignItems === 'center')
      kids.forEach((k, i) => { const a = i && box(kids[i - 1]), b = box(k); if (a && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 4
        && Math.abs((a.top + a.bottom) / 2 - (b.top + b.bottom) / 2) > 3) add('not on one line', k, `${Math.round((b.top + b.bottom - a.top - a.bottom) / 2)} px`); });
    // fields beside each other
    if (css.display.endsWith('grid')) {
      const fields = kids.map((k) => (k.matches('label:not(.check), .field') ? k.querySelector(CONTROL) : null)).filter((k) => k && seen(k) && k.tagName !== 'TEXTAREA');
      fields.forEach((k, i) => { const a = i && box(fields[i - 1]), b = box(k); if (a && Math.abs(a.top - b.top) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 4) add('fields not on one line', k, `${Math.round(b.top - a.top)} px`); });
    }
    // parts below each other need air
    if (!e.matches('label, .table-wrap, .stats, .seg, .table-tools, tr, thead, tbody, table')) kids.forEach((k, i) => { const p = kids[i - 1]; if (!p || p.matches('.empty') || k.matches('.empty')) return;
      const a = box(p), b = box(k), gap = edge(k, 'top') - edge(p, 'bottom');
      if (gap > -4 && gap < 3.4 && Math.min(a.right, b.right) > Math.max(a.left, b.left) && (solid(p) || solid(k))) add('parts touch', k, `after ${name(p)}`); });
    // content that sticks out
    if (e.matches('.card, fieldset, .dialog-body, .lane, .task-card, .su-card, td, .stat')) {
      const b = box(e);
      for (const k of kids) { const c = box(k); if (c.right > b.right + 1 || c.left < b.left - 1) add('sticks out', k, `of ${name(e).slice(0, 40)}, ${Math.round(Math.max(c.right - b.right, b.left - c.left))} px`); }
    }
    if (e.matches('.btn, .pill, .tab, legend, h3, h4, label > span') && e.scrollWidth > e.clientWidth + 1 && css.display !== 'inline') add('words cut', e, `${e.scrollWidth - e.clientWidth} px`);
    // a place so narrow that ordinary words break in the middle
    const line = parseFloat(css.lineHeight) || parseFloat(css.fontSize) * 1.4;
    if (box(e).width < 160 && box(e).height > line * 2.5) for (const n of e.childNodes) { if (n.nodeType !== 3) continue;
      const word = [...n.data.matchAll(/(?<![\p{L}\p{N}\\/._-])\p{L}{2,14}(?![\p{L}\p{N}\\/._-])/gu)].find((w) => { const r = document.createRange(); r.setStart(n, w.index); r.setEnd(n, w.index + w[0].length);
        return new Set([...r.getClientRects()].map((c) => Math.round(c.top))).size > 1; });
      if (word) { add('words broken', e, `${word[0]}, ${Math.round(box(e).width)} px wide`); break; } }
    for (const n of e.childNodes) if (n.nodeType === 3 && /^\s*((null|undefined|NaN)+|.*\[object Object\].*)\s*$/.test(n.data)) add('no value', e, n.data.trim().slice(0, 30));
  }
  // a heading stands over its values
  for (const tbl of page.querySelectorAll('table')) {
    if (!seen(tbl) || skip(tbl) || !tbl.tHead) continue;
    const side = (c) => { const a = getComputedStyle(c).textAlign, rtl = getComputedStyle(c).direction === 'rtl'; return a === 'start' ? (rtl ? 'right' : 'left') : a === 'end' ? (rtl ? 'left' : 'right') : a; };
    [...tbl.tHead.rows[0].cells].forEach((c, i) => { const under = [...tbl.tBodies[0].rows].map((r) => r.cells[i]).filter((x) => x && x.colSpan === 1 && x.textContent.trim());
      const off = under.find((x) => side(x) !== side(c)); if (off) add('heading not over its values', c, `${side(c)}, values ${side(off)}`); });
    [...tbl.tBodies[0].rows].slice(0, 25).forEach((r) => { const c = [...r.cells].flatMap((x) => { const k = x.querySelector('input, select'); return k && seen(k) ? [k] : []; });
      const mid = (x) => (box(x).top + box(x).bottom) / 2; if (c.length > 1 && !tbl.matches('.ds-matrix') && Math.max(...c.map(mid)) - Math.min(...c.map(mid)) > 3) add('fields of a row not on one line', r); });
    const tall = innerWidth < 1000 ? null : [...tbl.tBodies[0].rows].find((r) => box(r).height > 190 && !r.querySelector('table, pre, dl, ul, input, .card')); if (tall) add('row too tall', tall, `${Math.round(box(tall).height)} px`);
  }
  return [...new Set(out)];
}"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--axe", type=Path)
    ap.add_argument("--browser", default="chromium")
    ap.add_argument("--executable", help="full path of an installed browser to use")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--theme", default="light")
    ap.add_argument("--width", default="1440")
    ap.add_argument("--only", default="")
    ap.add_argument("--no-shots", action="store_true")
    ap.add_argument("--full", action="store_true", help="pictures of the whole page, not only of the window")
    args = ap.parse_args()
    sys.path.insert(0, str(args.repo.resolve()))
    from playwright.sync_api import sync_playwright
    args.out.mkdir(parents=True, exist_ok=True)
    problems, untranslated = [], {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sync_playwright() as p:
        f, server, base, ids = start(Path(tmp) / "home")
        browser = getattr(p, args.browser).launch(**({"executable_path": args.executable} if args.executable else {}))
        pages = args.only.split(",") if args.only else [*PAGES, "workflow/3", f"projects/{ids['project']}"]
        n = 0
        for lang in args.lang.split(","):
            for theme in args.theme.split(","):
                for width in map(int, args.width.split(",")):
                    ctx = browser.new_context(viewport={"width": width, "height": 900})
                    ctx.add_init_script(f"if (window === top) {{ localStorage.setItem('aai.lang','{lang}');localStorage.setItem('aai.theme','{theme}') }}")
                    page = ctx.new_page()
                    where = {"page": "login"}

                    def note(kind, text, **more):
                        problems.append({"kind": kind, "page": where["page"], "lang": lang, "theme": theme, "width": width,
                                         "text": str(text)[:400], **more})
                    page.on("pageerror", lambda e: note("script error", e))
                    page.on("console", lambda m: note("console", m.text) if m.type == "error" and "/api/auth/me" not in
                            (m.location or {}).get("url", "") else None)  # asking who is signed in answers 401 before sign-in
                    page.on("response", lambda r: note("request", f"{r.status} {r.url}") if r.status >= 500 else None)
                    page.goto(base)
                    page.fill("[data-testid=login-username]", "admin")
                    page.fill("[data-testid=login-password]", PW)
                    page.click("[data-testid=login-submit]")
                    page.wait_for_selector("[data-testid=dashboard-stats]")
                    where["page"] = "dashboard"
                    if args.axe:
                        page.evaluate(args.axe.read_text(encoding="utf-8"))
                    for name in pages:
                        key, _, part = name.partition(":")
                        where["page"] = name
                        page.evaluate("k => { location.hash = '#/' + k; }", key)
                        try:
                            page.wait_for_load_state("networkidle", timeout=8000)
                        except Exception:  # noqa: BLE001 - a page that polls quickly is still drawn
                            pass
                        try:  # until the page has its content
                            page.wait_for_selector("#page [data-testid=loading]", state="detached", timeout=15000)
                        except Exception:  # noqa: BLE001 - reported below as it looks
                            note("still loading", "after 15 seconds")
                        page.wait_for_timeout(120)
                        if part:  # a part of the page behind a tab
                            page.locator(f"[data-testid=bp-tab-{part}]").first.click()
                            page.wait_for_timeout(300)
                        got = page.evaluate(INSPECT)
                        n += 1
                        if got["raw"]:
                            note("raw column names", got["raw"])
                        if got["sideways"] > 1:
                            note("page scrolls sideways", f"{got['sideways']} px")
                        if not got["empty"]:
                            note("empty page", "nothing is shown")
                        if lang == "ar":
                            latin = [w for w in got["words"] if re.search(r"[A-Za-z]{3}", w) and not re.search(r"[\u0600-\u06ff]", w)]
                            if latin:
                                untranslated[name] = sorted(set(latin))[:40]
                        for fault in page.evaluate(ALIGNMENT):
                            note("alignment", fault)
                        if args.axe:
                            for v in page.evaluate("async () => (await axe.run(document, {runOnly: ['wcag2a','wcag2aa','wcag21aa']})).violations"
                                                   ".map(v => ({id: v.id, impact: v.impact, nodes: v.nodes.slice(0, 4).map(n => n.html.slice(0, 160)), n: v.nodes.length}))"):
                                note("accessibility", v["id"], impact=v["impact"], nodes=v["nodes"], count=v["n"])
                        if not args.no_shots:
                            page.screenshot(path=str(args.out / f"{name.replace('/', '-').replace(':', '-')}-{lang}-{theme}-{width}.jpg"),
                                            type="jpeg", quality=70, full_page=args.full)
                    ctx.close()
        browser.close()
        server.should_exit = True
        server.thread.join(20)
        f.db.close()
    (args.out / "result.json").write_text(json.dumps({"browser": args.browser, "pages": n, "problems": problems,
                                                      "untranslated": untranslated}, indent=1, ensure_ascii=False),
                                          encoding="utf-8")
    kinds: dict[str, int] = {}
    for x in problems:
        kinds[x["kind"]] = kinds.get(x["kind"], 0) + 1
    print(json.dumps({"browser": args.browser, "page views": n, "problems": kinds}, ensure_ascii=False))
    for x in problems[:60]:  # the log of an automatic run is often all there is; ascii, because a Windows console may not know Arabic
        print(json.dumps(x))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
