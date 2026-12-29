"""Open every page of the AAI interface in a real browser and check it.

    python tools/ui_check.py --out shots [--axe axe.min.js] [--browser chromium|firefox|webkit] [--lang en,ar]
                             [--width 1440,768] [--theme light,dark] [--repo .] [--only pipeline,dashboard]

For each page: script errors, failed requests, sideways scrolling of the page, untranslated labels, raw database names
in table headings and, with axe-core, accessibility rules (WCAG 2 A and AA). Everything runs on this PC with example
data; nothing is downloaded. Exits 1 when a check fails. The result is written to <out>/result.json.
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
PAGES = ["dashboard", "command", "scorecard", "pipeline", "workflow", "approvals", "projects", "applications", "graph",
         "requirements", "blueprint", "reverse", "modernization", "rules", "datamodel", "flows", "matrix", "masterdata", "architecture", "uiux", "workspace",
         "technology", "database", "integration", "share", "sourcecontrol", "tfs", "cicd", "deployments", "testing", "security",
         "performance", "defects", "reports", "maps", "standup", "blockers", "identities", "notifications", "agents",
         "llm", "gpu", "voice", "support", "scheduler", "users", "roles", "audit", "settings", "health", "backup",
         "versions", "help", *(f"blueprint:{part}" for part in ("tables", "screens", "menu", "dashboard", "flows", "rules", "roles", "connections", "technology", "versions", "build", "document"))]


def seed(f) -> dict[str, int]:
    from aai.storage.db import dumps, now_iso
    f.users.create("admin", PW, display_name="Amina Saleh", roles=["administrator"], projects=["*"])
    f.users.create("omar", PW, display_name="Omar Haddad", roles=["developer"], projects=[1])
    ids = [f.orchestrator.create_project(name=n, description=d, created_by="admin", technology={"language": lang})
           for n, d, lang in [("Bus Trip Booking", "Employees book seats on company buses.", "java"),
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
                        if args.axe:
                            for v in page.evaluate("async () => (await axe.run(document, {runOnly: ['wcag2a','wcag2aa','wcag21aa']})).violations"
                                                   ".map(v => ({id: v.id, impact: v.impact, nodes: v.nodes.slice(0, 4).map(n => n.html.slice(0, 160)), n: v.nodes.length}))"):
                                note("accessibility", v["id"], impact=v["impact"], nodes=v["nodes"], count=v["n"])
                        if not args.no_shots:
                            page.screenshot(path=str(args.out / f"{name.replace('/', '-').replace(':', '-')}-{lang}-{theme}-{width}.jpg"),
                                            type="jpeg", quality=70)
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
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
