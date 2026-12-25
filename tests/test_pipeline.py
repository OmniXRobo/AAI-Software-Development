"""End-to-end lifecycle pipeline:

request → requirements → (BA) → epics, features, stories → (BA) → TFS hierarchy
  → in parallel: [test cases → (QA lead) → TFS test cases → TFS test plan and suites]
                 [UI/UX mock-ups → design review: change requests by text/voice/upload, then approval]
→ technology with framework, coding style and integrations → development (task list, verified build)
→ code review → security scan → (test deploy approval) → deploy test → Playwright/API/security tests
→ performance → manual testing → product owner demo → user manual → PDF + F1 help → production → support.

The model is the scripted test double (dispatching on the task); TFS is the REST test double; deployment runs a
real command and a real health check / load test against a local HTTP server.
"""

import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from aai.harness import screen_batches as sb
from aai.pipeline.engine import PipelineError, check_details
from conftest import act
from test_speech import tone_voice
from test_integrations import TFS_CFG, FakeTfs

PY = sys.executable
PASS_EVIDENCE = {"verdict": "PASS", "findings": [], "coverage": {"stories": 2, "implemented": 2, "partial": 0,
                                                                 "not_implemented": 0, "percent": 100.0},
                 "comparison": {"resolved": [], "remaining": [], "new": []}, "seconds": 0.1,
                 "browser": {"engine": "test", "pages": []}}
PYN = Path(sys.executable).name  # verification commands give executables by name

STORIES = [
    {"id": "US-001", "epic": "Operations", "feature": "Trip planning", "title": "Plan a trip", "as_a": "dispatcher",
     "i_want": "to create a trip with a bus and driver", "so_that": "routes are covered", "screen": "trip-create",
     "acceptance_criteria": ["Driver must have valid medical clearance", "Bus must not be in maintenance"],
     "priority": 1},
    {"id": "US-002", "epic": "Operations", "feature": "Trip search", "title": "Search trips", "as_a": "manager",
     "i_want": "to search trips by date", "so_that": "I can review operations",
     "acceptance_criteria": ["Results filter by date range"]},
]
TESTS = [
    {"id": "TC-001", "story_id": "US-001", "title": "Reject driver without clearance", "type": "functional",
     "steps": [{"action": "Select driver D-7 (clearance expired)", "expected": "Error 'Medical clearance expired'"}],
     "test_data": {"driver": "D-7", "clearance_until": "2026-01-01"}},
    {"id": "TC-002", "story_id": "US-002", "title": "Search by date", "type": "ui",
     "steps": [{"action": "Search 2026-12-01..2026-12-03", "expected": "Only trips in range are listed"}],
     "test_data": [{"trip": "T1", "date": "2026-12-02"}, {"trip": "T2", "date": "2026-11-01"}]},
]
MOCKUP = ("<!doctype html><html lang=\"en\"><head><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><style>body{font-family:Tahoma;color:#0b3d91}</style></head><body>"
          "<form><label>Driver <select data-testid=\"trip-driver\"><option>D-1</option></select></label>"
          "<button data-testid=\"trip-save\">Save</button></form></body></html>")
MANUAL = ("# Fleet user manual\n\n## Plan a trip {#trip-create}\n\nOpen **Trips**, choose the driver and the bus, then"
          " press *Save*. A driver whose medical clearance expired cannot be chosen.\n\n1. Choose the depot\n"
          "2. Choose the route\n\n![Trip screen](screenshots/trip-create.png)\n\n## Search trips {#trip-search}\n\n"
          "Enter a date range and press Search.\n")
MANUAL_AR = ("# دليل مستخدم نظام الأسطول\n\n## تخطيط رحلة {#trip-create}\n\nافتح شاشة **الرحلات**، ثم اختر السائق"
             " والحافلة، ثم اضغط *حفظ*. لا يمكن اختيار سائق انتهت صلاحية شهادته الطبية.\n\n1. اختر المستودع\n"
             "2. اختر المسار\n\n![شاشة الرحلة](screenshots/trip-create.png)\n\n## البحث عن الرحلات {#trip-search}\n\n"
             "أدخل نطاق التاريخ ثم اضغط زر البحث لعرض الرحلات المطابقة.\n")


class App(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"<h1>Fleet</h1>")


@pytest.fixture
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), App)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture
def env(factory, server):
    u = factory.users
    users = {r: u.create(n, p, roles=[r]) for r, n, p in [
        ("administrator", "admin", "Adm1n!Passw0rd"), ("business_analyst", "ba", "Bus1ness!Analyst"),
        ("product_owner", "po", "Pr0duct!Owner26"), ("technical_lead", "lead", "Arch!Tect2026x"),
        ("developer", "dev", "Dev3loper!Pass"), ("qa_lead", "qalead", "Qa!Lead2026xx"),
        ("qa_engineer", "tester", "Manual!Qa2026xx"), ("release_manager", "release", "Sh1p!It2026xx"),
        ("ui_ux_designer", "designer", "Des1gner!2026x")]}
    fake = FakeTfs()
    factory.pipelines.tfs_transport = httpx.MockTransport(fake.handler)
    factory.pipelines.health_attempts = 1
    # These tests cover the lifecycle; the evidence gate itself is tested against real applications in
    # test_evidence.py, and its pipeline wiring in test_development_verification_reopens_false_claims.
    factory.pipelines.evidence_gate = lambda ws, **kw: dict(PASS_EVIDENCE)
    factory.pipelines.pdf = lambda html: b"%PDF-1.4 " + html.encode()[:200]
    factory.speech.models_dir.mkdir(parents=True, exist_ok=True)
    tone_voice(factory.speech.models_dir, "en_US-lessac-medium", "en-us")  # test voice; Arabic is added by a test
    c = factory.connections
    c.create(kind="tfs", name="tfs", created_by="admin", secret="pat-123", config={**TFS_CFG, "allow_write": True})
    for envname in ("test", "production"):
        c.create(kind="deploy_target", name=f"{envname}-server", created_by="admin",
                 config={"environment": envname, "command": [PY, "-c", f"print('deployed to {envname}')"],
                         "url": server})
    pid = factory.orchestrator.create_project(name="Fleet", created_by="admin", automation_mode="fully_automatic")
    for usr in users.values():  # the whole team is assigned to the project
        u.update(usr.id, projects=[pid])
    return users, fake, pid


QA_BATCH_PROMPT = "Design concise executable test cases for EVERY numbered acceptance criterion"


def qa_batch_reply(prompt):
    """One positive and one negative case for every acceptance criterion the batch prompt names."""
    story_id = re.search(r'"id": "([^"]+)"', prompt).group(1)
    criteria = re.search(r'"criteria": \{(.*?)\n  \}', prompt, re.S).group(1)
    cases = []
    for number, text in re.findall(r'"(\d+)": "([^"]*)"', criteria):
        for scenario in ("positive", "negative"):
            cases.append({"criterion": int(number), "scenario": scenario, "title": f"{story_id} {text} ({scenario})",
                          "type": "functional", "preconditions": "Synthetic fleet data loaded",
                          "steps": [{"action": f"Check: {text}", "expected": "Accepted" if scenario == "positive"
                                     else "Rejected with a clear message"}],
                          "test_data": {"story": story_id, "criterion": int(number), "valid": scenario == "positive"}})
    return json.dumps({"cases": cases})


def criteria_reply(prompt):
    """One detailed criterion for every short statement the prompt names."""
    from aai.harness.criteria_batches import PROMPT
    assert prompt.startswith(PROMPT)
    statements = re.search(r'"short_statements": \{(.*?)\n  \}', prompt, re.S).group(1)
    return json.dumps({"criteria": [
        {"covers": [int(n)], "title": text, "description": f"Given a signed-in user on the screen, when the user saves,"
         f" AAI checks this rule: {text}. When it is not met the record is not saved and the field shows the reason."}
        for n, text in re.findall(r'"(\d+)": "([^"]*)"', statements)]})


def screen_spec(ids, **kw):
    """The description of one screen, as the design prompts ask for it."""
    return {"title": "Trips", "title_ar": "الرحلات", "purpose": "Plan and find trips.", "layout": "form", "roles": ["dispatcher"],
            "fields": [{"label": "Driver", "label_ar": "السائق", "type": "select", "options": ["D-1"], "required": True}],
            "actions": [{"label": "Save", "label_ar": "حفظ", "kind": "primary", "story": ids[0] if ids else ""}],
            "covers": {i: f"The user completes {i} here." for i in ids}, **kw}


def screen_reply(prompt):
    ids = re.findall(r'^    "id": "([^"]+)"', prompt.split("\nSTORIES\n")[-1], re.M)
    if prompt.startswith(sb.CHANGE):
        return json.dumps({"look": {"buttons": "end", "font": "Dubai"}, "not_possible": "use our logo"})
    if prompt.startswith(sb.GROUP):
        return json.dumps({"screens": [{"id": "trip-create", "stories": ids}]})
    return json.dumps(screen_spec(ids), ensure_ascii=False)


class Model:
    """Scripted model: picks the script by the task title, the step by the number of earlier replies."""

    def __init__(self):
        self.dev_files = [("trip.py", "def can_assign(clearance_ok):\n    allowed = bool(clearance_ok)\n    return allowed\n")]
        self.fixed_files = None  # used once later stages sent failures back
        self.system_verdict = ["PASS"]
        self.review = "VERDICT: PASS\nNo blocking issues found in trip.py."
        self.seen = []

    def scripts(self, task=""):
        dev = [act("save_artifact", kind="dev_plan", content=json.dumps([
                   {"id": "D1", "title": "Trip rules", "status": "doing"}, {"id": "D2", "title": "Trip screen", "status": "todo"}]))]
        files = self.fixed_files if self.fixed_files and "FAILURES TO FIX" in task else self.dev_files
        dev += [act("write_file", path=p, content=c) for p, c in files]
        dev += [act("write_file", path="check.py", content="import trip\nassert trip.can_assign(True)\nprint('ok')\n"),
                act("save_artifact", kind="dev_plan", content=json.dumps([
                    {"id": "D1", "title": "Trip rules", "status": "done", "files": ["trip.py"]}, {"id": "D2", "title": "Trip screen", "status": "done", "files": ["trip.py"]}])),
                act("finish", summary="implemented trip rules")]
        runs = self.seen.count("Automated functional")
        verdict = self.system_verdict[min(max(runs - 1, 0), len(self.system_verdict) - 1)]
        return {
            "Write the complete requirements": [act("save_artifact", kind="requirements", content="# Fleet transport\n\n"
                                                    "Trip planning, drivers, buses, medical clearance, maintenance."),
                                                act("finish", summary="spec")],
            "Break down into epics": [act("save_artifact", kind="user_stories", content=json.dumps(STORIES)),
                                      act("finish", summary="stories")],
            "Write the test plan": [act("save_artifact", kind="test_cases", content=json.dumps(TESTS)),
                                    act("finish", summary="tests")],
            "Build the application": dev,
            "Independent code review": [act("save_artifact", kind="review_report", content=self.review),
                                        act("finish", summary="reviewed")],
            "Automated functional": [act("save_artifact", kind="test_report", content=f"VERDICT: {verdict}\nTC-001"
                                         f" {verdict} (tests/e2e/test_trip.py)\nTC-002 PASS"), act("finish", summary="tested")],
            "Write the user manual": [act("save_artifact", kind="user_manual", content=MANUAL),
                                      act("save_artifact", kind="user_manual_ar", content=MANUAL_AR),
                                      act("finish", summary="manual")],
            "Production support runbook": [act("save_artifact", kind="support_runbook", content="# Support\nMonitor"
                                               " /health; FAQ: how to reset a trip."), act("finish", summary="runbook")],
            "Propose the data model": [act("propose_data_model", name="Fleet", model={"entities": {
                                           "bus": {"description": "A vehicle", "fields": {"plate": {"type": "text", "length": 12, "required": True, "unique": True}},
                                                   "access": {"create": ["operations"], "read": ["*"]}}}}), act("finish", summary="model")],
            "Propose the workflows": [act("propose_workflow", name="Trip", model={
                                          "entity": "trip", "initial": "draft", "states": {"draft": {}, "approved": {"final": True}},
                                          "transitions": {"submit": {"from": ["draft"], "to": "approved", "roles": ["employee"],
                                                                     "approvals": {"steps": [{"role": "manager"}], "reject_to": "draft"}}}}),
                                      act("finish", summary="workflows")],
            "Propose the business rules": [act("propose_business_rule", rule_key="BR-CLEARANCE", name="Medical clearance",
                                               description="A driver whose medical clearance has expired cannot be assigned to a trip."),
                                           act("finish", summary="rules")],
            "Impact analysis": [act("save_artifact", kind="impact_analysis", content="# Impact\nAffects trip.py, US-001,"
                                    " TC-001. Add cancel(reason)."), act("finish", summary="impact")],
        }

    def __call__(self, body):
        msgs = body.get("messages", [])
        task = next((m["content"] for m in msgs if m["role"] == "user"), "")
        step = sum(1 for m in msgs if m["role"] == "assistant")
        if task.startswith("Write the detailed acceptance criteria"):
            return criteria_reply(task)
        if task.startswith(QA_BATCH_PROMPT):  # pipeline test design asks for one JSON batch per story slice
            if "Write the test plan" not in self.seen:
                self.seen.append("Write the test plan")
            return qa_batch_reply(task)
        if task.startswith((sb.GROUP, sb.SCREEN, sb.CHANGE)):  # the design stage asks for one screen at a time
            if "Design the screens" not in self.seen:
                self.seen.append("Design the screens")
            return screen_reply(task)
        for key in self.scripts(task):
            if key in task:
                if step == 0:
                    self.seen.append(key)
                steps = self.scripts(task)[key]
                return steps[min(step, len(steps) - 1)]
        return act("finish", summary="nothing to do")


def drive(f, limit=80):
    for _ in range(limit):
        f.pipelines.advance_all()
        if f.orchestrator.run_once() is None:
            f.pipelines.advance_all()
            if f.orchestrator.run_once() is None:
                return


def approve(f, p, key, user):
    stage = next(s for s in f.pipelines.get(p)["stages"] if s["key"] == key)
    assert stage["status"] == "waiting", stage
    a = f.approvals.get(stage["approval_id"])
    f.approvals.decide(a["id"], user, "approve", artifact_sha=a["artifact_hash"])
    drive(f)


def status(f, p):
    return {s["key"]: s["status"] for s in f.pipelines.get(p)["stages"]}


def stage(f, p, key):
    return next(s for s in f.pipelines.get(p)["stages"] if s["key"] == key)


def to_design_and_tests(f, users, p):
    drive(f)
    approve(f, p, "approve_requirements", users["business_analyst"])
    approve(f, p, "approve_stories", users["business_analyst"])


def test_full_lifecycle_to_production(factory, fake_server, env):
    users, fake, pid = env
    f, P = factory, factory.pipelines
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Create transport software for trips, drivers and buses.", created_by="admin",
                options={"performance": {"requests": 40, "concurrency": 4},
                         "design": {"organization": "Fleet Co", "primary_color": "#0b3d91"}})
    to_design_and_tests(f, users, p)
    # TFS: Epic -> Features -> Stories, each linked to its parent, stories with acceptance criteria
    titles = [next(o["value"] for o in ops if o["path"] == "/fields/System.Title") for ops in fake.ops]
    assert titles[:5] == ["Operations", "Trip planning", "Trip search", "US-001 Plan a trip", "US-002 Search trips"]
    # each acceptance criterion is a child item of its story, with its own title and description
    assert titles[5:8] == ["AC 01 Driver must have valid medical clearance", "AC 02 Bus must not be in maintenance",
                           "AC 01 Results filter by date range"]
    tfs = P.get(p)["context"]["tfs"]
    epic_id, feat_id = tfs["epics"]["Operations"], tfs["features"]["Operations/Trip planning"]
    parent = lambda ops: next(o["value"]["url"] for o in ops if o["path"] == "/relations/-"
                              and o["value"]["rel"] == "System.LinkTypes.Hierarchy-Reverse")
    assert parent(fake.ops[1]).endswith(f"/{epic_id}") and parent(fake.ops[3]).endswith(f"/{feat_id}")
    assert any(o["path"] == "/fields/Microsoft.VSTS.Common.AcceptanceCriteria" and "medical clearance" in o["value"]
               for o in fake.ops[3])
    # test design and UI/UX ran side by side after the BA's approval
    st = status(f, p)
    assert st["approve_tests"] == "waiting" and st["approve_design"] == "waiting", st
    assert {"Write the test plan", "Design the screens"} <= set(model.seen)
    ws = f.orchestrator.workspace(pid)
    assert json.loads((ws / "docs/aai/design_inputs/THEME.json").read_text())["primary_color"] == "#0b3d91"
    ui_task = f.orchestrator.task(stage(f, p, "ui_ux")["task_id"])
    assert "Fleet Co" in ui_task["instructions"] and (ws / "docs/aai/mockups/trip-create.html").exists()

    # the designer asks for a change (text + own mock-up image) instead of approving
    with pytest.raises(PipelineError):
        P.design_feedback(p, user=users["developer"], text="make it blue")
    old_approval = stage(f, p, "approve_design")["approval_id"]
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    entry = P.design_feedback(p, user=users["ui_ux_designer"], text="Put the save button on the right, use our logo",
                              files=[("my-mock.png", png)])
    assert entry["files"] == ["upload-1-1.png"] and (ws / "docs/aai/design_inputs/upload-1-1.png").read_bytes() == png
    assert "No vision-capable model" in (ws / "docs/aai/design_inputs/upload-1-1.png.md").read_text()
    assert f.approvals.get(old_approval)["status"] == "invalidated"
    drive(f)
    redo = f.orchestrator.task(stage(f, p, "ui_ux")["task_id"])
    assert "save button on the right" in redo["instructions"] and "upload-1-1.png" in redo["instructions"]
    page, doc = ((ws / "docs/aai" / x).read_text(encoding="utf-8") for x in ("mockups/trip-create.html", "UI_UX_DESIGN.md"))
    assert ".bar{justify-content:flex-end}" in page and "font-family:Dubai," in page and "#0b3d91" in page
    assert "cannot show it: use our logo" in doc
    approve(f, p, "approve_design", users["ui_ux_designer"])
    assert status(f, p)["technology"] == "pending"  # still waiting for the test track
    with pytest.raises(Exception):  # business analyst cannot approve test cases
        a = f.approvals.get(stage(f, p, "approve_tests")["approval_id"])
        f.approvals.decide(a["id"], users["business_analyst"], "approve", artifact_sha=a["artifact_hash"])
    approve(f, p, "approve_tests", users["qa_lead"])
    tc_ops = next(ops for ops in fake.ops if any(o["path"] == "/fields/Microsoft.VSTS.TCM.Steps" for o in ops))
    rel = next(o for o in tc_ops if o["path"] == "/relations/-")
    assert rel["value"]["rel"] == "Microsoft.VSTS.Common.TestedBy-Reverse"
    # the test case is linked to the criterion it checks, not to the story
    assert tfs["acceptance_criteria"].keys() == {"US-001/AC 01", "US-001/AC 02", "US-002/AC 01"}
    assert parent(fake.ops[5]).endswith(f"/{tfs['user_stories']['US-001']}")
    assert rel["value"]["url"].endswith(f"/{tfs['acceptance_criteria']['US-001/AC 01']}")
    # test plan -> static suite per feature -> static suite per story holding that story's TFS test cases
    assert fake.plans[0]["name"].startswith("Fleet")
    assert [s["name"] for s in fake.suites] == ["Trip planning", "US-001 Plan a trip", "Trip search", "US-002 Search trips"]
    assert [s["parent"] for s in fake.suites] == [900, 901, 900, 903]
    assert {s["suiteType"] for s in fake.suites} == {"StaticTestSuite"}
    cases = json.loads((ws / "docs/aai/test_cases.json").read_text())
    tc_ids = P.get(p)["context"]["tfs"]["test_cases"]
    assert sorted(fake.members[902]) == sorted(tc_ids[c["id"]] for c in cases if c["story_id"] == "US-001")
    assert sorted(fake.members[904]) == sorted(tc_ids[c["id"]] for c in cases if c["story_id"] == "US-002")

    # technology with detailed choices; only deciders may answer; bad choices refused
    assert P.get(p)["status"] == "waiting" and status(f, p)["technology"] == "waiting"
    q = stage(f, p, "technology")
    java = next(o for o in q["options"] if o["id"] == "java")
    assert any(fl["key"] == "build_tool" and "Gradle" in fl["choices"] for fl in java["details"])
    assert any(fl["key"] == "integration" and fl["multiple"] for fl in q["common_details"])
    with pytest.raises(PipelineError):
        P.answer(p, "technology", user=users["developer"], option_id="dotnet")
    with pytest.raises(PipelineError):
        P.answer(p, "technology", user=users["product_owner"], option_id="java", details={"build_tool": "Ant"})
    P.answer(p, "technology", user=users["product_owner"], notes="Simple admin UI",
             custom={"label": "Python test stack", "language": "python", "verify": [[PYN, "check.py"]]},
             details={"architecture": "Modular monolith (one module per business area)",
                      "integration": ["REST API with OpenAPI documentation", "ActiveMQ / JMS messaging"],
                      "api_specs": "Driver registry: GET /drivers/{id}"})
    drive(f)
    st = status(f, p)
    assert st["development"] == "succeeded" and st["code_review"] == "succeeded" and st["security_scan"] == "succeeded", [
        (s["key"], s["message"]) for s in P.get(p)["stages"] if s["status"] not in ("succeeded", "pending")]
    dev_task = f.orchestrator.task(stage(f, p, "development")["task_id"])
    assert "ActiveMQ / JMS messaging" in dev_task["instructions"] and "Driver registry" in dev_task["instructions"]
    assert json.loads((ws / "docs/aai/dev_plan.json").read_text())[0]["status"] == "done"
    assert stage(f, p, "development")["evidence"]["verification"][0]["exit_code"] == 0
    assert st["approve_test_deploy"] == "waiting"
    approve(f, p, "approve_test_deploy", users["technical_lead"])
    st = status(f, p)
    assert st["deploy_test"] == "succeeded" and st["system_test"] == "succeeded" and st["performance"] == "succeeded"
    sys_task = f.orchestrator.task(stage(f, p, "system_test")["task_id"])
    assert "Python Playwright scripts in tests/e2e/" in sys_task["instructions"]
    assert stage(f, p, "performance")["evidence"]["requests"] == 40

    with pytest.raises(PipelineError):  # developers cannot sign off manual testing
        P.confirm(p, "manual_testing", user=users["developer"], ok=True)
    # fix v20: a tester rejects with a defect; development runs again and the next sign-off shows what was done
    P.confirm(p, "manual_testing", user=users["qa_engineer"], ok=False, note="Trip save button does nothing")
    assert P.get(p)["context"]["defects"][0]["status"] == "open"
    drive(f)
    redo = f.orchestrator.task(stage(f, p, "development")["task_id"])
    assert "[manual_testing] Manual testing by" in redo["instructions"] and "save button does nothing" in redo["instructions"]
    if status(f, p).get("approve_test_deploy") == "waiting":
        approve(f, p, "approve_test_deploy", users["technical_lead"])
    drive(f)
    assert status(f, p)["manual_testing"] == "waiting", status(f, p)
    defect = P.get(p)["context"]["defects"][0]
    assert defect["status"] in ("code_changed", "not_fixed") and defect["task_id"] == redo["id"]
    msg = stage(f, p, "manual_testing")["message"]
    assert "Defects reported earlier" in msg and "(1) Trip save button does nothing" in msg, msg
    assert ("code changed in task" if defect["status"] == "code_changed" else "NOT FIXED") in msg
    P.confirm(p, "manual_testing", user=users["qa_engineer"], ok=True, note="Smoke-tested trip screen")
    ctx = P.get(p)["context"]
    assert ctx["defects"][0]["status"].startswith("reviewed_")
    assert not [n for n in ctx["fix_notes"] if n["stage"] == "manual_testing"]
    # the end-to-end tests saved a screenshot of the trip screen (the manual shows it)
    (ws / "docs/aai/screenshots").mkdir(parents=True, exist_ok=True)
    (ws / "docs/aai/screenshots/trip-create.png").write_bytes(
        (Path(__file__).parents[1] / "docs/verification/ui_access_policies.png").read_bytes())
    P.confirm(p, "po_acceptance", user=users["product_owner"], ok=True)
    P.manual_video = {"fail_without_video": True, "rate": 1.0}  # a missing video is only a warning by default (v31)
    drive(f)
    # user manual in English and Arabic -> help site, PDFs and narrated videos, before the production approval.
    # Only the English voice is installed at first: the release waits, and says which voice is missing.
    st = status(f, p)
    assert st["user_manual"] == "succeeded" and st["publish_manual"] == "failed", st
    assert "Arabic: No offline voice installed for language 'ar'" in stage(f, p, "publish_manual")["message"]
    tone_voice(f.speech.models_dir, "ar_JO-kareem-medium", "ar")
    P.retry(p, "publish_manual", user=users["administrator"])
    drive(f)
    st = status(f, p)
    assert st["publish_manual"] == "succeeded", stage(f, p, "publish_manual")
    assert 'data-lang="en"' in (ws / "help/index.html").read_text(encoding="utf-8") and 'data-lang="ar"' in (ws / "help/index.html").read_text(encoding="utf-8")
    en_html, ar_html = (ws / "help/en/index.html").read_text(encoding="utf-8"), (ws / "help/ar/index.html").read_text(encoding="utf-8")
    assert 'id="trip-create"' in en_html and "<strong>Trips</strong>" in en_html and "<script>" not in en_html
    assert 'dir="rtl"' in ar_html and 'id="trip-create"' in ar_html and "<strong>الرحلات</strong>" in ar_html
    assert 'src="../img/trip-create.png"' in en_html and (ws / "help/img/trip-create.png").is_file()
    assert 'src="manual.mp4"' in en_html and 'srclang="ar"' in ar_html and "manual.mp4#t=" in ar_html
    assert "F1" in (ws / "help/f1-help.js").read_text()
    for lg in ("en", "ar"):
        assert (ws / f"help/{lg}/USER_MANUAL.pdf").read_bytes().startswith(b"%PDF")
        assert (ws / f"help/{lg}/manual.vtt").read_text(encoding="utf-8").startswith("WEBVTT")
        import av
        with av.open(str(ws / f"help/{lg}/manual.mp4")) as c:
            assert {s.type for s in c.streams} == {"video", "audio"} and c.duration > 0
    ev = stage(f, p, "publish_manual")["evidence"]
    assert ev["anchors"] == ["trip-create", "trip-search"] and ev["videos"]["ar"]["voice"] == "ar_JO-kareem-medium"
    assert [c["id"] for c in ev["videos"]["en"]["chapters"]] == ["trip-create", "trip-search"]
    assert "USER_MANUAL.md" in f.approvals.get(stage(f, p, "approve_production")["approval_id"])["artifact_ref"]
    approve(f, p, "approve_production", users["release_manager"])
    pl = P.get(p)
    assert pl["status"] == "completed", status(f, p)
    actions = {e["action"] for e in f.audit.list(limit=500)}
    assert {"pipeline.start", "tfs.sync_user_stories", "tfs.sync_test_cases", "tfs.sync_test_plan", "deploy.test",
            "deploy.production", "pipeline.answer", "pipeline.design_feedback", "security.scan",
            "pipeline.completed"} <= actions
    assert f.audit.verify()["ok"]

    # ---- change request after release: impact analysis -> developer approval -> rebuild + retest everything
    cid = P.create_change_request(p, title="Add trip cancellation", prompt="Dispatchers must cancel trips with a reason.",
                                  user=users["product_owner"])
    drive(f)
    cr = P.change_requests(pipeline_id=p)[0]
    assert cr["id"] == cid and cr["status"] == "awaiting_approval"
    a = f.approvals.get(cr["approval_id"])
    with pytest.raises(Exception):  # the product owner who raised it is not a change-request approver
        f.approvals.decide(a["id"], users["product_owner"], "approve", artifact_sha=a["artifact_hash"])
    model.dev_files = [("trip.py", "def can_assign(clearance_ok):\n    return clearance_ok\n\n\ndef cancel(reason):\n"
                                   "    return bool(reason)\n")]
    f.approvals.decide(a["id"], users["developer"], "approve", artifact_sha=a["artifact_hash"])
    drive(f)
    pl = P.get(p)
    assert P.change_requests(pipeline_id=p)[0]["status"] == "implementing" and pl["status"] == "waiting"
    dev_task = f.orchestrator.task(stage(f, p, "development")["task_id"])
    assert "CR-1: Add trip cancellation" in dev_task["instructions"]
    assert status(f, p)["approve_test_deploy"] == "waiting"  # source changed: new approval, everything retested
    assert pl["context"]["history"], "previous results are kept"


def test_security_findings_and_failed_tests_go_back_to_development(factory, fake_server, env):
    users, fake, pid = env
    f, P = factory, factory.pipelines
    model = Model()
    model.dev_files = [("trip.py", "def can_assign(clearance_ok):\n    allowed = bool(clearance_ok)\n    return allowed\n"),
                       ("settings.py", 'password = "Sup3rSecretValue1"\n')]
    model.system_verdict = ["FAIL", "PASS"]
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    to_design_and_tests(f, users, p)
    approve(f, p, "approve_tests", users["qa_lead"])
    approve(f, p, "approve_design", users["product_owner"])
    model.fixed_files = [("trip.py", "def can_assign(clearance_ok):\n    allowed = bool(clearance_ok)\n    return allowed\n"),
                         ("settings.py", "import os\npassword = os.environ.get('APP_PASSWORD', '')\n")]
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "check.py"]]})
    drive(f)
    pl = P.get(p)
    # the first build had a hard-coded password: the scan sent it back once with the finding
    first_dev = pl["context"]["fix_notes"][0]
    assert first_dev["stage"] == "security_scan" and "settings.py" in first_dev["detail"]
    assert status(f, p)["security_scan"] == "succeeded" and pl["context"]["fix_cycles"] == 1
    approve(f, p, "approve_test_deploy", users["technical_lead"])
    pl = P.get(p)
    assert pl["context"]["fix_cycles"] == 2 and pl["context"]["fix_notes"][-1]["stage"] == "system_test"
    dev_task = f.orchestrator.task(stage(f, p, "development")["task_id"])
    assert "VERDICT: FAIL" in dev_task["instructions"]
    assert status(f, p)["approve_test_deploy"] == "waiting"  # redeploy needs approval again


def test_missing_connections_block_honestly_and_tfs_skip_is_recorded(factory, fake_server):
    admin = factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"])
    ba = factory.users.create("ba", "Bus1ness!Analyst", roles=["business_analyst"])
    pid = factory.orchestrator.create_project(name="NoTfs", created_by="admin", automation_mode="fully_automatic")
    fake_server.replies = Model()
    P = factory.pipelines
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    drive(factory)
    approve(factory, p, "approve_requirements", ba)
    approve(factory, p, "approve_stories", ba)
    pl = P.get(p)
    st = stage(factory, p, "tfs_stories")
    assert pl["status"] == "needs_attention" and st["status"] == "blocked" and "No enabled tfs" in st["message"]
    with pytest.raises(PipelineError):
        P.skip(p, "tfs_stories", user=admin, reason="")
    P.skip(p, "tfs_stories", user=admin, reason="TFS not available in the pilot")
    assert status(factory, p)["tfs_stories"] == "skipped"
    assert "pipeline.skip" in {e["action"] for e in factory.audit.list(limit=100)}
    with pytest.raises(PipelineError):
        P.start(project_id=pid, request="again", created_by="admin")  # one active pipeline per project
    with pytest.raises(PipelineError):
        P.create_change_request(p, title="x", prompt="y", user=admin)  # nothing built yet


def test_tfs_project_with_only_epic_issue_and_task_types(factory, fake_server, env):
    """Pipeline #2 on the intranet PC: a Basic-process project has no Feature and no User Story type."""
    users, fake, pid = env
    fake.types = ["Epic", "Issue", "Task", "Test Case"]
    fake.fields = {"Issue": ["System.Title", "System.Description", "Microsoft.VSTS.Common.Priority"]}
    fake_server.replies = Model()
    p = factory.pipelines.start(project_id=pid, request="Transport app", created_by="admin")
    to_design_and_tests(factory, users, p)
    row = stage(factory, p, "tfs_stories")
    assert row["status"] == "succeeded", row["message"]
    assert "no Feature type" in row["message"] and "'Issue'" in row["message"]
    made = [i["System.WorkItemType"] for n, i in fake.items.items() if n != 101]  # 101 was there before
    assert "Epic" in made and "Issue" in made and not {"Feature", "User Story"} & set(made)
    issues = [ops for ops in fake.ops if any("Acceptance criteria" in str(o["value"]) for o in ops)]
    assert len(issues) == len(STORIES)
    epics = set(factory.pipelines.get(p)["context"]["tfs"]["epics"].values())
    for ops, story in zip(issues, STORIES, strict=True):
        assert not any("AcceptanceCriteria" in o["path"] for o in ops)  # the type has no such field
        assert story["feature"] in next(o["value"] for o in ops if o["path"].endswith("System.Tags"))
        parent = next(o["value"] for o in ops if o["path"] == "/relations/-")
        assert parent["rel"] == "System.LinkTypes.Hierarchy-Reverse" and int(parent["url"].rsplit("/", 1)[1]) in epics


def test_tfs_without_a_story_type_names_the_types_it_has(factory, fake_server, env):
    users, fake, pid = env
    fake.types = ["Epic", "Task"]
    fake_server.replies = Model()
    p = factory.pipelines.start(project_id=pid, request="Transport app", created_by="admin")
    to_design_and_tests(factory, users, p)
    row = stage(factory, p, "tfs_stories")
    assert row["status"] == "failed" and "its types: Epic, Task" in row["message"] and not fake.ops


def test_skipped_tfs_rows_can_be_created_and_linked_later(factory, fake_server, env):
    users, fake, pid = env
    fake.types = ["Epic", "Task", "Test Case"]
    fake_server.replies = Model()
    P = factory.pipelines
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    to_design_and_tests(factory, users, p)
    with pytest.raises(PipelineError):
        P.run_skipped(p, "tfs_stories", user=users["administrator"])  # failed, not skipped
    P.skip(p, "tfs_stories", user=users["administrator"], reason="no story type")
    with pytest.raises(PipelineError):
        P.run_skipped(p, "tfs_stories", user=users["developer"])
    with pytest.raises(PipelineError, match="its types: Epic, Task"):
        P.run_skipped(p, "tfs_stories", user=users["administrator"])
    assert status(factory, p)["tfs_stories"] == "skipped"  # a failed try cannot stop the pipeline
    drive(factory)
    if status(factory, p).get("approve_tests") == "waiting":
        approve(factory, p, "approve_tests", users["qa_lead"])
    assert status(factory, p)["tfs_tests"] == "succeeded"
    cases = factory.pipelines.get(p)["context"]["tfs"]["test_cases"]
    before = status(factory, p)
    fake.types.append("Issue")
    P.run_skipped(p, "tfs_stories", user=users["administrator"])
    after = status(factory, p)
    assert after.pop("tfs_stories") == "succeeded" and before.pop("tfs_stories") == "skipped" and after == before
    assert {i for i, _, _ in fake.links} == set(cases.values())
    assert {rel for _, rel, _ in fake.links} == {"Microsoft.VSTS.Common.TestedBy-Reverse"}
    assert "linked now" in stage(factory, p, "tfs_stories")["message"]


def test_artifact_validation_feedback(factory):
    from aai.pipeline.artifacts import cross_check, validate
    assert validate("user_stories", "[]")
    probs = validate("user_stories", json.dumps([{"id": "US-1", "title": "t"}]))
    assert any("acceptance_criteria" in x for x in probs) and any("'epic'" in x for x in probs)
    assert validate("test_cases", json.dumps(TESTS)) == []
    assert cross_check(TESTS[:1], STORIES) == ["story US-002 has no test case"]
    assert validate("mockup", MOCKUP) == []
    bad = validate("mockup", '<div><script>x()</script><img src="https://cdn.example/x.png" onclick="y()"></div>')
    assert len(bad) == 4  # no data-testid, script, handler, external resource
    assert validate("dev_plan", json.dumps([{"id": "1", "title": "x", "status": "started"}]))
    assert validate("user_manual", MANUAL) == []


def test_technology_details_validation():
    clean, verify = check_details("java", {"build_tool": "Gradle", "integration": ["Red Hat Fuse / Apache Camel routes"]})
    assert verify == [["gradle", "build"]] and clean["integration"] == ["Red Hat Fuse / Apache Camel routes"]
    with pytest.raises(PipelineError):
        check_details("java", {"architecture": ["Layered (controllers, services, repositories)",
                                                "Clean architecture (domain at the centre)"]})
    with pytest.raises(PipelineError):
        check_details("dotnet", {"build_tool": "Maven"})  # not a .NET choice


def test_manual_markdown_is_escaped_and_real_pdf(tmp_path):
    from aai.pipeline import manual
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "docs/aai/USER_MANUAL.md").write_text(MANUAL + "\n## Danger\n\n<script>alert(1)</script> [x](javascript:y)\n",
                                                      encoding="utf-8")
    from aai.reports.pdf import PdfError, html_to_pdf
    try:
        res = manual.publish(tmp_path, title="Fleet: user manual", pdf=html_to_pdf)
    except PdfError as e:  # pragma: no cover - only when no Chromium is installed
        pytest.skip(str(e))
    page = (tmp_path / "help/en/index.html").read_text()
    assert "<script>" not in page and "&lt;script&gt;" in page and 'href="javascript' not in page
    assert "<img" not in page  # the referenced screenshot does not exist, so no image is shown
    assert res["pdf_bytes"] > 1000 and (tmp_path / "help/en/USER_MANUAL.pdf").read_bytes().startswith(b"%PDF")
    assert res["languages"] == ["en"] and res["videos"] == {}  # no video maker given: nothing claimed


def test_pipeline_screens_api_previews_and_design_upload(factory, fake_server, env):
    import base64

    from fastapi.testclient import TestClient

    from aai.web.server import create_app
    from test_api import login
    users, fake, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Model()
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    to_design_and_tests(f, users, p)
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "designer", "Des1gner!2026x")
        r = c.get(f"/api/pipelines/{p}/screens")
        assert r.status_code == 200, r.text
        sc = r.json()
        assert sc["mockups"] == ["trip-create", "trip-create-ar"] and sc["manual"]["help"] is False and sc["manual"]["languages"] == []
        r = c.get(f"/api/pipelines/{p}/mockups/trip-create")
        assert r.status_code == 200 and "trip-create-save" in r.text
        assert "sandbox" in r.headers["content-security-policy"] and "frame-ancestors 'self'" in r.headers["content-security-policy"]
        assert r.headers["x-frame-options"] == "SAMEORIGIN" and "x-aai-preview" not in r.headers
        assert c.get("/api/health").headers["x-frame-options"] == "DENY"  # everything else stays unframeable
        assert c.get(f"/api/pipelines/{p}/mockups/..%2Fsecret").status_code == 404
        assert c.post(f"/api/pipelines/{p}/design-feedback", json={"text": "x", "files": [
            {"name": "a.exe", "data_base64": base64.b64encode(b"MZ").decode()}]}).status_code == 400
        r = c.post(f"/api/pipelines/{p}/design-feedback", json={"text": "Bigger buttons", "files": [
            {"name": "mine.png", "data_base64": base64.b64encode(b"\x89PNG\r\n\x1a\nxx").decode()}]})
        assert r.status_code == 200, r.text
        assert r.json()["feedback"]["files"] == ["upload-1-1.png"]
        login(c, "tester", "Manual!Qa2026xx")
        assert c.post(f"/api/pipelines/{p}/design-feedback", json={"text": "no"}).status_code in (400, 403)


def test_finish_without_saving_the_document_is_refused_while_the_agent_can_act(factory, fake_server):
    # Found in the Bus Trip acceptance test: the UI/UX agent finished saying the design document was saved when it
    # was not; the stage failed only after the agent had stopped. Now the finish is refused and the agent is told.
    factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"])
    pid = factory.orchestrator.create_project(name="Claim", created_by="admin", automation_mode="fully_automatic")
    replies = iter([act("list_files", path="."), act("finish", summary="requirements saved"),
                    act("save_artifact", kind="requirements", content="# Fleet transport\n\nTrip planning, drivers,"
                        " buses, medical clearance and maintenance rules."),
                    act("finish", summary="requirements saved")])
    fake_server.replies = lambda body: next(replies)
    p = factory.pipelines.start(project_id=pid, request="Transport app", created_by="admin")
    drive(factory)
    st = stage(factory, p, "requirements")
    assert st["status"] == "succeeded", st
    ev = factory.orchestrator.events(st["task_id"])
    assert any(e["kind"] == "finish_refused" and "docs/aai" in e["data"]["reason"] for e in ev)


def test_rerun_that_saves_nothing_fails_on_the_agents_claim(factory, fake_server):
    # Found in the Bus Trip acceptance test: a rerun answered "Appended US-001 to US-014" without saving, and passed.
    po = factory.users.create("po", "Pr0duct!Owner26", roles=["product_owner"])
    factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"])
    pid = factory.orchestrator.create_project(name="Rerun", created_by="admin", automation_mode="fully_automatic")
    fake_server.replies = Model()
    P = factory.pipelines
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    drive(factory)
    assert stage(factory, p, "approve_requirements")["status"] == "waiting"
    fake_server.replies = lambda body: (act("list_files", path=".") if not any(m["role"] == "assistant" for m in
                                        body.get("messages", [])) else act("finish", summary="Updated the document"))
    P.retry(p, "requirements", user=po, note="Add the offline map rules")
    drive(factory)
    st = stage(factory, p, "requirements")
    assert st["status"] == "failed" and "without changing" in st["message"], st
    ev = factory.orchestrator.events(st["task_id"])
    assert sum(e["kind"] == "finish_refused" for e in ev) == 2


def test_development_works_through_the_plan_one_item_per_task(factory, fake_server, env):
    # Found in the Bus Trip acceptance test: a CPU-hosted 20B model refused the whole application in one task.
    users, fake, pid = env
    f, P = factory, factory.pipelines
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    to_design_and_tests(f, users, p)
    approve(f, p, "approve_tests", users["qa_lead"])
    approve(f, p, "approve_design", users["product_owner"])
    ws = f.orchestrator.workspace(pid)
    plan = [{"id": "D1", "title": "Trip rules", "status": "todo"}, {"id": "D2", "title": "Trip screen", "status": "todo"}]
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps(plan))

    def dev(body):  # one item per task: build it, mark it done, finish
        msgs = body.get("messages", [])
        task = next((m["content"] for m in msgs if m["role"] == "user"), "")
        if "Build the application" not in task:
            return model(body)
        item = "D1" if "plan item D1" in task else "D2" if "plan item D2" in task else None
        step = sum(1 for m in msgs if m["role"] == "assistant")
        if item is None:
            return act("finish", summary="all done")
        return [act("write_file", path=f"{item.lower()}.py", content="x = 1\ny = 2\nz = x + y\n"),
                act("save_artifact", kind="dev_plan", mode="append",
                    content=json.dumps([{"id": item, "title": item, "status": "done", "files": [f"{item.lower()}.py"]}])),
                act("finish", summary=f"{item} built")][min(step, 2)]
    fake_server.replies = dev
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    drive(f)
    dev_tasks = [t for t in f.orchestrator.tasks(project_id=pid) if t["agent_id"] == "autonomous_coding"]
    titles = sorted(t["title"] for t in dev_tasks)
    assert any("D1 Trip rules" in t for t in titles) and any("D2 Trip screen" in t for t in titles), titles
    assert status(f, p)["development"] == "succeeded"
    assert (ws / "d1.py").exists() and (ws / "d2.py").exists()


def _to_development(f, users, model, fake_server, p, plan):
    to_design_and_tests(f, users, p)
    approve(f, p, "approve_tests", users["qa_lead"])
    approve(f, p, "approve_design", users["product_owner"])
    ws = f.orchestrator.workspace(f.pipelines.get(p)["project_id"])
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps(plan))
    return ws


def _approved_as_it_is(f, p):
    """The tests below replace the stories to rebuild a state from the intranet PC: as if people had approved them so."""
    P = f.pipelines
    for key, names in (("approve_requirements", ["requirements"]), ("approve_stories", ["user_stories"])):
        s = stage(f, p, key)
        P._set_stage(s["id"], "succeeded", evidence={**s["evidence"],
                                                     "artifact_sha256": P._artifact_content(P.get(p), names)[0]})


def test_development_verification_reopens_false_claims(factory, fake_server, env):
    """The platform's verification stage, not the agent's 'done', decides; a false claim is reopened and rebuilt."""
    users, fake, pid = env
    f, P = factory, factory.pipelines
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    ws = _to_development(f, users, model, fake_server, p, [
        {"id": "D1", "title": "Trip rules", "status": "todo"}, {"id": "D2", "title": "Trip screen", "status": "todo"}])
    built = []

    def dev(body):
        msgs = body.get("messages", [])
        task = next((m["content"] for m in msgs if m["role"] == "user"), "")
        if "Build the application" not in task:
            return model(body)
        item = "D1" if "plan item D1" in task else "D2" if "plan item D2" in task else None
        step = sum(1 for m in msgs if m["role"] == "assistant")
        if item is None:
            return act("finish", summary="all done")
        if step == 0:
            built.append(item)
            assert "This item lists no stories" in task  # the context pack reaches the agent
            assert item == "D1" or "CODE THAT EXISTS" in task
        return [act("write_file", path=f"{item.lower()}.py", content="x = 1\ny = 2\nz = x + y\n"),
                act("save_artifact", kind="dev_plan", mode="append",
                    content=json.dumps([{"id": item, "status": "done", "files": [f"{item.lower()}.py"]}])),
                act("finish", summary=f"{item} built")][min(step, 2)]

    runs = []

    def gate(w, **kw):
        runs.append(kw.get("previous"))
        if len(runs) == 1:  # first verification: D2's claim cannot be verified
            return {**PASS_EVIDENCE, "verdict": "FAIL", "findings": [
                {"check": "claim", "key": "claim:D2:d2.py", "severity": "blocker", "item_id": "D2",
                 "message": "Plan item D2 is marked done and names d2.py, but that file holds no real code."}],
                    "coverage": {**PASS_EVIDENCE["coverage"], "implemented": 1, "percent": 50.0}}
        return dict(PASS_EVIDENCE)

    P.evidence_gate = gate
    fake_server.replies = dev
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    drive(f)
    pl = P.get(p)
    assert built == ["D1", "D2", "D2"], built            # D2 was reopened and built again
    assert pl["context"]["false_claims"] == 1
    assert runs[1] is not None and runs[1]["verdict"] == "FAIL"  # the second run compares with the first
    assert status(f, p)["verify_app"] == "succeeded" and status(f, p)["code_review"] == "succeeded"
    item = next(i for i in json.loads((ws / "docs/aai/dev_plan.json").read_text()) if i["id"] == "D2")
    assert item["status"] == "done" and "AAI could not verify" in item["reopened"]


def test_recovery_agent_then_named_blocker_and_independent_items_continue(factory, fake_server, env):
    """Two failed tasks on an item bring in the recovery agent with the facts of the attempts; if it fails too the
    item is blocked with its reason, items depending on it wait, unrelated items are still built."""
    users, fake, pid = env
    f, P = factory, factory.pipelines
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    _to_development(f, users, model, fake_server, p, [
        {"id": "F1", "title": "Foundation", "status": "todo"},
        {"id": "W1", "title": "Workflow", "status": "todo", "depends_on": ["F1"]},
        {"id": "R1", "title": "Reports", "status": "todo"}])
    seen = []

    def dev(body):
        msgs = body.get("messages", [])
        task = next((m["content"] for m in msgs if m["role"] == "user"), "")
        if "Build the application" not in task:
            return model(body)
        item = next((i for i in ("F1", "W1", "R1") if f"plan item {i}" in task), None)
        step = sum(1 for m in msgs if m["role"] == "assistant")
        if step == 0:
            seen.append((item, "RECOVERY TASK" in task))
        if item == "F1":  # never manages it: an edit that keeps failing
            return [act("edit_file", path="missing.py", old_text="a", new_text="b"),
                    act("finish", summary="F1 done")][min(step, 1)]
        return [act("write_file", path=f"{item.lower()}.py", content="x = 1\ny = 2\nz = x + y\n"),
                act("save_artifact", kind="dev_plan", mode="append",
                    content=json.dumps([{"id": item, "status": "done", "files": [f"{item.lower()}.py"]}])),
                act("finish", summary=f"{item} built")][min(step, 2)]

    P.evidence_gate = lambda ws, **kw: dict(PASS_EVIDENCE)
    fake_server.replies = dev
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    drive(f, limit=120)
    f1 = [r for i, r in seen if i == "F1"]
    assert f1 == [False, False, True], seen              # two normal attempts, then the recovery agent
    assert ("R1", False) in seen and not any(i == "W1" for i, _ in seen)  # unrelated item built, dependent waits
    rec = [t for t in f.orchestrator.tasks(project_id=pid) if t["agent_id"] == "technical_recovery"]
    assert len(rec) == 1 and "edit_file" in rec[0]["instructions"]  # it got the facts of the failed attempts
    st = stage(f, p, "development")
    assert st["status"] == "failed" and "F1 Foundation" in st["message"] and "Blockers" in st["message"]
    plan = {i["id"]: i for i in json.loads((f.orchestrator.workspace(pid) / "docs/aai/dev_plan.json").read_text())}
    assert plan["F1"]["status"] == "blocked" and plan["W1"]["status"] == "todo" and plan["R1"]["status"] == "done"


def test_done_claim_from_a_failed_task_is_reopened(factory, fake_server, env):
    """Found in the Bus Trip rebuild: the agent marked its item done, then its task failed verification. That claim
    must not stand: the item is reopened and built again (here the recovery agent repairs the build)."""
    users, fake, pid = env
    f, P = factory, factory.pipelines
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    _to_development(f, users, model, fake_server, p, [{"id": "F1", "title": "Foundation", "status": "todo"}])
    seen = []

    def dev(body):
        msgs = body.get("messages", [])
        task = next((m["content"] for m in msgs if m["role"] == "user"), "")
        if "Build the application" not in task:
            return model(body)
        recovery = "RECOVERY TASK" in task
        step = sum(1 for m in msgs if m["role"] == "assistant")
        if step == 0:
            seen.append(recovery)
        acts = [act("write_file", path="f1.py", content="x = 1\ny = 2\nz = x + y\n"),
                act("delete_file", path="broken.flag") if recovery else act("write_file", path="broken.flag",
                                                                                 content="x"),
                act("save_artifact", kind="dev_plan", mode="append",
                    content=json.dumps([{"id": "F1", "status": "done", "files": ["f1.py"]}])),
                act("finish", summary="F1 built")]
        return acts[min(step, 3)]

    P.evidence_gate = lambda ws, **kw: dict(PASS_EVIDENCE)
    fake_server.replies = dev
    check = "import os, sys; sys.exit(1 if os.path.exists('broken.flag') else 0)"
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", check]]})
    drive(f, limit=120)
    # the failed "done" did not end the item: normal attempts (each task retries once), then the recovery agent
    assert seen[-1] is True and seen.count(True) == 1 and seen.count(False) >= 2, seen
    plan = {i["id"]: i for i in json.loads((f.orchestrator.workspace(pid) / "docs/aai/dev_plan.json").read_text())}
    assert plan["F1"]["status"] == "done" and "Marked done by task" in plan["F1"]["reopened"]
    assert status(f, p)["development"] == "succeeded"


def test_item_task_is_verified_by_its_tests_and_done_items_tests(factory, fake_server, env):
    """Found in the Bus Trip rebuild: with the whole suite as each item's check, old failing tests of items not rebuilt
    yet made every item task fail. An item task is checked with its own tests plus the done items' tests."""
    users, fake, pid = env
    f, P = factory, factory.pipelines
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    ws = _to_development(f, users, model, fake_server, p, [
        {"id": "F1", "title": "Foundation", "status": "todo"}, {"id": "O1", "title": "Old module", "status": "todo"}])
    (ws / "tests").mkdir(exist_ok=True)
    (ws / "tests/test_o1.py").write_text("def test_old():\n    assert False\n")   # stale test of a later item
    checks = {}

    def dev(body):
        msgs = body.get("messages", [])
        task = next((m["content"] for m in msgs if m["role"] == "user"), "")
        if "Build the application" not in task:
            return model(body)
        item = next((i for i in ("F1", "O1") if f"plan item {i}" in task), None)
        step = sum(1 for m in msgs if m["role"] == "assistant")
        if item is None:
            return act("finish", summary="all done")
        if step == 0:
            checks[item] = "HOW THIS TASK IS CHECKED" in task
        low = item.lower()
        return [act("write_file", path=f"{low}.py", content="x = 1\ny = 2\nz = x + y\n"),
                act("write_file", path=f"tests/test_{low}.py", content="def test_ok():\n    assert 1 + 1 == 2\n"),
                act("save_artifact", kind="dev_plan", mode="append", content=json.dumps(
                    [{"id": item, "status": "done", "files": [f"{low}.py"], "tests": [f"tests/test_{low}.py"]}])),
                act("finish", summary=f"{item} built")][min(step, 3)]

    P.evidence_gate = lambda w, **kw: dict(PASS_EVIDENCE)
    fake_server.replies = dev
    P.answer(p, "technology", user=users["technical_lead"],
             custom={"label": "Py", "verify": [[PYN, "-m", "pytest", "-q", "-p", "no:cacheprovider"]]})
    drive(f, limit=120)
    assert checks == {"F1": True, "O1": True}, checks
    tasks = [t for t in f.orchestrator.tasks(project_id=pid) if "plan item F1" in (t["instructions"] or "")]
    assert tasks[0]["status"] == "succeeded"             # passed although tests/test_o1.py still failed then
    assert status(f, p)["development"] == "succeeded"    # the whole suite passed at the end


def test_item_with_a_stub_handler_is_reopened_although_its_tests_passed(factory, fake_server, env):
    """Found in the Bus Trip rebuild: module 5 passed its own tests with a POST handler returning a fixed trip."""
    users, fake, pid = env
    f, P = factory, factory.pipelines
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    ws = _to_development(f, users, model, fake_server, p, [{"id": "F1", "title": "Trips", "status": "todo"}])
    stub = ("from fastapi import APIRouter\nrouter = APIRouter()\n\n@router.post('/trip')\n"
            "def create_trip(p: dict):\n    return {'id': 1, 'status': 'draft'}\n")
    real = ("from fastapi import APIRouter, Depends\nfrom app.db import get_db\nrouter = APIRouter()\n\n"
            "@router.post('/trip')\ndef create_trip(p: dict, db=Depends(get_db)):\n    return {'id': db.add(p)}\n")
    attempts = []

    def dev(body):
        msgs = body.get("messages", [])
        task = next((m["content"] for m in msgs if m["role"] == "user"), "")
        if "Build the application" not in task:
            return model(body)
        if "plan item F1" not in task:
            return act("finish", summary="all done")
        step = sum(1 for m in msgs if m["role"] == "assistant")
        if step == 0:
            attempts.append(task)
        code = stub if len(attempts) == 1 else real
        return [act("write_file", path="trips.py", content=code),
                act("save_artifact", kind="dev_plan", mode="append",
                    content=json.dumps([{"id": "F1", "status": "done", "files": ["trips.py"]}])),
                act("finish", summary="F1 built")][min(step, 2)]

    P.evidence_gate = lambda w, **kw: dict(PASS_EVIDENCE)
    fake_server.replies = dev
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    drive(f, limit=120)
    assert len(attempts) == 2, len(attempts)
    item = json.loads((ws / "docs/aai/dev_plan.json").read_text())[0]
    assert item["status"] == "done" and "stub" in item["reopened"]
    assert P.get(p)["context"]["false_claims"] >= 1


def test_unexpected_stage_error_fails_the_stage_instead_of_hanging(factory, fake_server, env):
    users, fake, pid = env
    f, P = factory, factory.pipelines
    fake_server.replies = Model()
    p = P.start(project_id=pid, request="Create transport software for trips, drivers and buses.", created_by="admin")

    def broken(*a, **kw):
        raise RuntimeError("adapter bug")
    P._run_tfs_sync = broken  # the first TFS stage hits a bug the handler does not catch
    drive(f)
    approve(f, p, "approve_requirements", users["business_analyst"])
    approve(f, p, "approve_stories", users["business_analyst"])
    s = stage(f, p, "tfs_stories")
    assert s["status"] == "failed" and "RuntimeError: adapter bug" in s["message"] and "Retry" in s["message"]
    assert P.get(p)["status"] == "needs_attention"


def test_rerun_that_saves_nothing_fails_also_for_a_windows_crlf_document(factory, fake_server):
    # On Windows the document is saved with CRLF line ends; the unchanged check must still see it as unchanged.
    po = factory.users.create("po", "Pr0duct!Owner26", roles=["product_owner"])
    factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"])
    pid = factory.orchestrator.create_project(name="Rerun", created_by="admin", automation_mode="fully_automatic")
    fake_server.replies = Model()
    P = factory.pipelines
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    drive(factory)
    doc = factory.orchestrator.workspace(pid) / "docs/aai/REQUIREMENTS.md"
    doc.write_bytes(doc.read_bytes().replace(b"\n", b"\r\n"))
    fake_server.replies = lambda body: (act("list_files", path=".") if not any(m["role"] == "assistant" for m in
                                        body.get("messages", [])) else act("finish", summary="Updated the document"))
    P.retry(p, "requirements", user=po, note="Add the offline map rules")
    drive(factory)
    st = stage(factory, p, "requirements")
    assert st["status"] == "failed" and "without changing" in st["message"], st


def _dev_item(model, item_ids, *, before=None):
    """Development model: builds the plan item named in the task (after an optional first action)."""
    def dev(body):
        msgs = body.get("messages", [])
        task = next((m["content"] for m in msgs if m["role"] == "user"), "")
        if "Build the application" not in task:
            return model(body)
        item = next((i for i in item_ids if f"plan item {i}" in task), None)
        step = sum(1 for m in msgs if m["role"] == "assistant")
        if item is None:
            return act("finish", summary="all done")
        steps = ([before] if before else []) + [
            act("write_file", path=f"{item.lower()}.py", content="x = 1\ny = 2\nz = x + y\n"),
            act("save_artifact", kind="dev_plan", mode="append",
                content=json.dumps([{"id": item, "status": "done", "files": [f"{item.lower()}.py"]}])),
            act("finish", summary=f"{item} built")]
        return steps[min(step, len(steps) - 1)]
    return dev


def test_missing_jdk_blocks_development_on_prerequisites_without_the_recovery_agent(factory, fake_server, env,
                                                                                    monkeypatch, tmp_path):
    """Found on the intranet PC (V1.0.26): Java 1.8, no javac, no Maven. Development must stop as blocked on
    prerequisites with the RUNTIME_MANAGER steps, not spend tasks and then a recovery agent on it; Retry continues."""
    from aai.harness import portable_runtime as pr
    users, fake, pid = env
    f, P = factory, factory.pipelines
    monkeypatch.setenv("AAI_TOOLS_DIR", str(tmp_path / "AAI" / "development_tools"))
    tools = {"ok": False}
    monkeypatch.setattr(pr, "required_tools", lambda cmds: ["java", "javac", "mvn"] if cmds else [])
    monkeypatch.setattr(pr, "probe", lambda exe, base=None, folder=None: {
        "tool": exe, "path": None, "version": "17" if tools["ok"] else None, "detail": "",
        "status": "installed" if tools["ok"] else "missing"})
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    _to_development(f, users, model, fake_server, p, [{"id": "D1", "title": "Trip rules", "status": "todo"}])
    fake_server.replies = _dev_item(model, ["D1"])
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    drive(f)
    st = stage(f, p, "development")
    assert st["status"] == "blocked" and st["evidence"]["blocked_on"] == "prerequisites", st
    assert "RUNTIME_MANAGER.cmd install-bundle" in st["message"] and "mvn (missing" in st["message"]
    assert P.get(p)["status"] == "needs_attention"
    agents = [t["agent_id"] for t in f.orchestrator.tasks(project_id=pid)]
    assert "autonomous_coding" not in agents and "technical_recovery" not in agents  # nothing was queued
    tools["ok"] = True  # RUNTIME_MANAGER.cmd install-bundle
    P.retry(p, "development", user=users["technical_lead"])
    drive(f)
    assert status(f, p)["development"] == "succeeded"
    assert "technical_recovery" not in [t["agent_id"] for t in f.orchestrator.tasks(project_id=pid)]


def test_build_tool_missing_at_run_time_never_counts_toward_recovery(factory, fake_server, env, monkeypatch):
    """A task stopped by a missing tool is blocked on prerequisites; two such stops on one item do not bring in the
    recovery agent once the tool is installed."""
    from aai.harness import portable_runtime as pr
    users, fake, pid = env
    f, P = factory, factory.pipelines
    real, tools = pr.resolve_command, {"ok": False}

    def resolve(argv, env_, paths):
        if pr.name_of(argv[0]) == "mvn":
            if not tools["ok"]:
                raise FileNotFoundError("Approved executable not found: mvn")
            argv = [PYN, "-c", "print('Apache Maven 3.9.11')"]
        return real(argv, env_, paths)
    monkeypatch.setattr(pr, "resolve_command", resolve)
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    _to_development(f, users, model, fake_server, p, [{"id": "D1", "title": "Trip rules", "status": "todo"}])
    fake_server.replies = _dev_item(model, ["D1"], before=act("run_command", argv=["mvn", "-version"]))
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    drive(f)
    for _ in range(2):  # blocked, retried while the tool is still missing, blocked again
        st = stage(f, p, "development")
        assert st["status"] == "blocked" and "mvn (missing" in st["message"], st
        task = f.orchestrator.task(st["evidence"]["task_id"])
        assert task["status"] == "blocked" and task["agent_id"] == "autonomous_coding"
        if _ == 0:
            P.retry(p, "development", user=users["technical_lead"])
            drive(f)
    tools["ok"] = True
    P.retry(p, "development", user=users["technical_lead"])
    drive(f)
    tasks = f.orchestrator.tasks(project_id=pid)
    assert "technical_recovery" not in [t["agent_id"] for t in tasks]
    assert status(f, p)["development"] == "succeeded"


def test_retry_after_the_pre_patch_recovery_loop_reopens_the_item_for_the_coding_agent(factory, fake_server, env):
    """Found on the intranet PC after Patch 002: the state left by the old code (two coding tasks stopped by the
    preflight, a recovery task that ended on 'BLOCKED by policy: Executable apt-get', the item blocked) made Retry
    re-run that recovery task. Retry must reopen the item and queue the coding agent, after checking prerequisites."""
    users, fake, pid = env
    f, P, o = factory, factory.pipelines, factory.orchestrator
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    ws = _to_development(f, users, model, fake_server, p, [{"id": "D1", "title": "Trip rules", "status": "todo"}])
    fake_server.replies = _dev_item(model, ["D1"])
    # The old code's leftovers, recorded the way it recorded them.
    tids = []
    for agent, err in [("autonomous_coding", "Missing or incompatible build prerequisites: mvn (missing, version"
                        " unknown). No administrator needed: ..."),
                       ("autonomous_coding", "Missing or incompatible build prerequisites: mvn (missing, version"
                        " unknown). No administrator needed: ..."),
                       ("technical_recovery", "4 consecutive tool errors; last: BLOCKED by policy: Executable"
                        " 'apt-get' is not in the allowed list for this agent.")]:
        tid = o.create_task(project_id=pid, title=f"old {agent}", agent_id=agent, created_by="admin")
        f.db.execute("UPDATE tasks SET status='failed', error=? WHERE id=?", (err, tid))
        tids.append(tid)
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    pl = P.get(p)
    dev = stage(f, p, "development")
    pl["context"]["items"] = {"D1": {"tasks": tids}}
    P._save_ctx(p, pl["context"], "needs_attention")
    P._set_stage(dev["id"], "failed", task_id=tids[-1], message="Development is blocked")
    plan = [{"id": "D1", "title": "Trip rules", "status": "blocked", "blocker": "Not finished after 3 tasks"}]
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps(plan))
    P.retry(p, "development", user=users["technical_lead"])
    assert o.task(tids[-1])["status"] == "failed"  # the old recovery task was not re-run
    drive(f)
    new = [t for t in o.tasks(project_id=pid) if t["id"] not in tids and "Build the application" in t["title"]]
    assert new and all(t["agent_id"] == "autonomous_coding" for t in new), [(t["id"], t["agent_id"]) for t in new]
    assert status(f, p)["development"] == "succeeded"


def test_retry_after_cancelling_a_recovery_task_started_by_the_old_code(factory, fake_server, env):
    """The person cancels the recovery task the old code re-ran (task #37 on the intranet PC), then presses Retry."""
    users, fake, pid = env
    f, P, o = factory, factory.pipelines, factory.orchestrator
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    ws = _to_development(f, users, model, fake_server, p, [{"id": "D1", "title": "Trip rules", "status": "todo"}])
    fake_server.replies = _dev_item(model, ["D1"])
    tids = []
    for agent, status_, err in [("autonomous_coding", "failed", "Missing or incompatible build prerequisites: mvn"),
                                ("autonomous_coding", "failed", "Missing or incompatible build prerequisites: mvn"),
                                ("technical_recovery", "cancelled", None)]:
        tid = o.create_task(project_id=pid, title=f"old {agent}", agent_id=agent, created_by="admin")
        f.db.execute("UPDATE tasks SET status=?, error=? WHERE id=?", (status_, err, tid))
        tids.append(tid)
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    pl = P.get(p)
    pl["context"]["items"] = {"D1": {"tasks": tids}}
    P._save_ctx(p, pl["context"], "needs_attention")
    P._set_stage(stage(f, p, "development")["id"], "failed", task_id=tids[-1], message="Task cancelled")
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps([{"id": "D1", "title": "Trip rules", "status": "todo"}]))
    P.retry(p, "development", user=users["technical_lead"])
    drive(f)
    new = [t for t in o.tasks(project_id=pid) if t["id"] not in tids and "Build the application" in t["title"]]
    assert new and all(t["agent_id"] == "autonomous_coding" for t in new)
    assert status(f, p)["development"] == "succeeded"


def test_retry_reopens_blocked_items_instead_of_resuming_the_whole_app_task(factory, fake_server, env):
    """Found on the intranet PC after fix v10: two items were blocked after real attempts, and Retry resumed the old
    whole-app task (#27), so no item task (and no scaffold) ran. Retry reopens them and queues item tasks."""
    users, fake, pid = env
    f, P, o = factory, factory.pipelines, factory.orchestrator
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    ws = _to_development(f, users, model, fake_server, p, [{"id": "D1", "title": "Trip rules", "status": "todo"},
                                                           {"id": "D2", "title": "Trip list", "status": "todo"}])
    fake_server.replies = _dev_item(model, ["D1", "D2"])
    tids = []
    for agent in ("autonomous_coding", "autonomous_coding", "technical_recovery", "autonomous_coding"):
        tid = o.create_task(project_id=pid, title=f"old {agent}", agent_id=agent, created_by="admin")
        f.db.execute("UPDATE tasks SET status='failed', error='4 consecutive tool errors' WHERE id=?", (tid,))
        tids.append(tid)
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    pl = P.get(p)
    pl["context"]["items"] = {"D1": {"tasks": tids[:3]}, "D2": {"tasks": tids[:3]}}
    P._save_ctx(p, pl["context"], "needs_attention")
    P._set_stage(stage(f, p, "development")["id"], "failed", task_id=tids[-1], message="Development is blocked")
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps([
        {"id": "D1", "title": "Trip rules", "status": "blocked", "blocker": "Not finished after 3 tasks"},
        {"id": "D2", "title": "Trip list", "status": "blocked", "blocker": "Not finished after 3 tasks"},
        {"id": "task-27", "title": "Build the application (plan, compile, test, fix until green)", "status": "doing"}]))
    assert P._artifact_finish_check(tids[-1])  # a retried whole-app task cannot finish with items still blocked
    P.retry(p, "development", user=users["technical_lead"])
    assert o.task(tids[-1])["status"] == "failed"  # the whole-app task was not resumed
    drive(f)
    new = [t for t in o.tasks(project_id=pid) if t["id"] not in tids and "Build the application" in t["title"]]
    assert new and all(t["agent_id"] == "autonomous_coding" for t in new), [(t["id"], t["agent_id"]) for t in new]
    assert all("THIS TASK: build only plan item" in t["instructions"] for t in new)
    assert status(f, p)["development"] == "succeeded"
    plan = json.loads((ws / "docs/aai/dev_plan.json").read_text())
    assert all(i["status"] == "done" for i in plan) and {i["id"] for i in plan} == {"D1", "D2"}  # task-27 dropped


def test_epics_without_a_plan_item_get_items_once_the_plan_is_done(factory, fake_server, env):
    """Found on the intranet PC: the 3 trip items were done, but the stories had more epics, so the stage queued
    whole-app tasks (#45, #46) that could not tell what was missing. AAI adds create and list items for each epic
    no item covers (not for one whose entity is already built) and builds them."""
    users, fake, pid = env
    f, P, o = factory, factory.pipelines, factory.orchestrator
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    ws = _to_development(f, users, model, fake_server, p, [
        {"id": "trip-details", "title": "Trip details", "status": "todo", "stories": ["US-1"]}])
    (ws / "docs/aai/user_stories.json").write_text(json.dumps([
        {"id": "US-1", "epic": "Trip Management", "title": "See a trip"},
        {"id": "US-2", "epic": "Driver Management", "title": "Register drivers"},
        {"id": "US-3", "epic": "Trip Management", "title": "Edit a trip"},
        {"id": "US-4", "epic": "Trip & Route Reports", "title": "Trip report"},
        {"id": "US-5", "epic": "Maintenance", "title": "Plan maintenance"}]))
    _approved_as_it_is(f, p)
    built = ["trip-details", "driver-create", "driver-list", "maintenance-create", "maintenance-list",
             "trip-route-reports-create", "trip-route-reports-list"]
    fake_server.replies = _dev_item(model, built)
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    drive(f)
    assert status(f, p)["development"] == "succeeded", stage(f, p, "development")["message"]
    plan = {i["id"]: i for i in json.loads((ws / "docs/aai/dev_plan.json").read_text())}
    assert set(plan) == set(built)
    assert plan["driver-create"]["stories"] == ["US-2"] and plan["driver-list"]["depends_on"] == ["driver-create"]
    assert all(i["status"] == "done" for i in plan.values())
    whole = [t for t in o.tasks(project_id=pid) if t["title"].endswith("fix until green)")]
    assert not whole, [t["title"] for t in whole]  # no task without an item was needed


def test_retry_after_a_person_cancelled_the_running_development_task(factory, fake_server, env):
    """Retry on the stage after cancelling its task used to raise 'Task is not retryable'."""
    users, fake, pid = env
    f, P, o = factory, factory.pipelines, factory.orchestrator
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    _to_development(f, users, model, fake_server, p, [{"id": "D1", "title": "Trip rules", "status": "todo"}])
    fake_server.replies = _dev_item(model, ["D1"])
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    tid = o.create_task(project_id=pid, title="[Pipeline] Build the application", agent_id="autonomous_coding",
                        instructions="THIS TASK: build only plan item D1 (Trip rules). Go.", created_by="admin")
    f.db.execute("UPDATE tasks SET status='cancelled' WHERE id=?", (tid,))
    P._set_stage(stage(f, p, "development")["id"], "failed", task_id=tid, message="Task #%d cancelled" % tid)
    P.retry(p, "development", user=users["technical_lead"])
    assert o.task(tid)["status"] == "queued"


def test_retry_with_epics_not_in_the_plan_starts_their_item_tasks(factory, fake_server, env):
    """The intranet PC's state after #46: every item done, epics missing, the stage failed on a whole-app task."""
    users, fake, pid = env
    f, P, o = factory, factory.pipelines, factory.orchestrator
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    ws = _to_development(f, users, model, fake_server, p, [
        {"id": "trip-details", "title": "Trip details", "status": "done", "stories": ["US-1"], "files": ["t.py"]}])
    (ws / "t.py").write_text("def trip(x):\n    y = x + 1\n    return y\n")
    (ws / "docs/aai/user_stories.json").write_text(json.dumps([
        {"id": "US-1", "epic": "Trip Management", "title": "See a trip"},
        {"id": "US-2", "epic": "Driver Management", "title": "Register drivers"}]))
    _approved_as_it_is(f, p)
    fake_server.replies = _dev_item(model, ["driver-create", "driver-list"])
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    tid = o.create_task(project_id=pid, title="[Pipeline] Build the application", agent_id="autonomous_coding",
                        instructions="Build the application.", created_by="admin")
    f.db.execute("UPDATE tasks SET status='failed', error='4 consecutive tool errors' WHERE id=?", (tid,))
    P._set_stage(stage(f, p, "development")["id"], "failed", task_id=tid, message="failed", evidence={"focus": None})
    P.retry(p, "development", user=users["technical_lead"])
    assert o.task(tid)["status"] == "failed"  # the whole-app task is not resumed
    drive(f)
    assert status(f, p)["development"] == "succeeded", stage(f, p, "development")["message"]
    assert {i["id"] for i in json.loads((ws / "docs/aai/dev_plan.json").read_text())} == {
        "trip-details", "driver-create", "driver-list"}


def test_a_cancelled_pipeline_continues_after_its_task_is_retried(factory, fake_server, env):
    """Found on the intranet PC: the pipeline was cancelled while the whole-app task #47 ran, #47 was retried on its
    own page and succeeded, and row 13 stayed "running" for good. The pipeline now continues and builds the epics
    the plan lacks; Retry is also accepted on such a row."""
    users, fake, pid = env
    f, P, o = factory, factory.pipelines, factory.orchestrator
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    ws = _to_development(f, users, model, fake_server, p, [
        {"id": "trip-details", "title": "Trip details", "status": "done", "stories": ["US-1"], "files": ["t.py"]}])
    (ws / "t.py").write_text("def trip(x):\n    y = x + 1\n    return y\n")
    (ws / "docs/aai/user_stories.json").write_text(json.dumps([
        {"id": "US-1", "epic": "Trip Management", "title": "See a trip"},
        {"id": "US-2", "epic": "Driver Management", "title": "Register drivers"}]))
    _approved_as_it_is(f, p)
    fake_server.replies = _dev_item(model, ["driver-create", "driver-list"])
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    tid = o.create_task(project_id=pid, title="[Pipeline] Build the application", agent_id="autonomous_coding",
                        instructions="Build the application.", created_by="admin")
    f.db.execute("UPDATE tasks SET status='running' WHERE id=?", (tid,))
    P._set_stage(stage(f, p, "development")["id"], "running", task_id=tid, message="queued", evidence={"focus": None})
    P.cancel(p, user=users["technical_lead"])
    f.db.execute("UPDATE tasks SET status='cancelled' WHERE id=?", (tid,))
    assert P.get(p)["status"] == "cancelled"
    o.control(tid, "retry", "tufail")   # retried on the task's own page
    # On a fast machine both happen within one millisecond, the precision of the recorded times.
    f.db.execute("UPDATE pipelines SET updated_at=(SELECT MAX(ts) FROM task_events WHERE task_id=? AND kind='retry')"
                 " WHERE id=?", (tid, p))
    f.db.execute("UPDATE tasks SET status='succeeded' WHERE id=?", (tid,))
    drive(f)
    assert status(f, p)["development"] == "succeeded", stage(f, p, "development")["message"]
    assert {i["id"] for i in json.loads((ws / "docs/aai/dev_plan.json").read_text())} == {
        "trip-details", "driver-create", "driver-list"}


def test_retry_is_accepted_on_the_running_row_of_a_cancelled_pipeline(factory, fake_server, env):
    users, fake, pid = env
    f, P, o = factory, factory.pipelines, factory.orchestrator
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    _to_development(f, users, model, fake_server, p, [{"id": "D1", "title": "Trip rules", "status": "todo"}])
    fake_server.replies = _dev_item(model, ["D1"])
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    tid = o.create_task(project_id=pid, title="[Pipeline] Build the application", agent_id="autonomous_coding",
                        instructions="Build the application.", created_by="admin")
    P._set_stage(stage(f, p, "development")["id"], "running", task_id=tid, message="queued", evidence={"focus": None})
    P.cancel(p, user=users["technical_lead"])
    P.retry(p, "development", user=users["technical_lead"])
    drive(f)
    assert status(f, p)["development"] == "succeeded", stage(f, p, "development")["message"]


def test_item_task_names_the_files_still_to_create(factory, fake_server, env):
    users, fake, pid = env
    f, P = factory, factory.pipelines
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    _to_development(f, users, model, fake_server, p, [
        {"id": "D1", "title": "Trip details", "status": "todo", "files": ["d1.py", "docs/aai/REQUIREMENTS.md"]}])
    fake_server.replies = _dev_item(model, ["D1"])
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    drive(f)
    t = next(t for t in f.orchestrator.tasks(project_id=pid) if "Build the application" in t["title"])
    assert "create every new file with write_file" in t["instructions"]
    assert "do not exist yet (create them with write_file): d1.py." in t["instructions"]  # the existing one is not named


def test_retry_starts_a_fresh_whole_app_task_instead_of_resuming_an_old_one(factory, fake_server, env):
    """fix v23: found on the intranet PC, Retry (task page, then row) resumed the cancelled whole-app task #64 at
    step 30 with instructions that were out of date. Retry on the row, and on the task page, start a new task."""
    users, fake, pid = env
    f, P, o = factory, factory.pipelines, factory.orchestrator
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    ws = _to_development(f, users, model, fake_server, p, [{"id": "D1", "title": "Trip rules", "status": "todo"}])
    fake_server.replies = _dev_item(model, ["D1"])
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    old = o.create_task(project_id=pid, title="Build the application (old)", agent_id="autonomous_coding",
                        created_by=f"pipeline:{p}")
    f.db.execute("UPDATE tasks SET status='cancelled' WHERE id=?", (old,))
    dev = stage(f, p, "development")
    P._set_stage(dev["id"], "failed", task_id=old, evidence={"task_id": old}, message="cancelled")
    plan = [{"id": "D1", "title": "Trip rules", "status": "done", "files": [], "tests": []}]
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps(plan))
    assert P.stage_of_task(old)["key"] == "development"
    P.retry(p, "development", user=users["technical_lead"])
    assert o.task(old)["status"] == "cancelled"  # not resumed
    assert stage(f, p, "development")["task_id"] != old


def test_task_page_retry_of_an_old_whole_app_task_starts_a_new_one(factory, fake_server, env):
    """fix v24: on the intranet PC, Retry resumed #64 (first started before v23) at step 70. The task page's Retry goes
    through the orchestrator, so the pipeline answers it there: a new whole-app task. An item task still resumes."""
    users, fake, pid = env
    f, P, o = factory, factory.pipelines, factory.orchestrator
    model = Model()
    fake_server.replies = model
    p = P.start(project_id=pid, request="Transport app", created_by="admin")
    ws = _to_development(f, users, model, fake_server, p, [{"id": "D1", "title": "Trip rules", "status": "todo"}])
    fake_server.replies = _dev_item(model, ["D1"])
    P.answer(p, "technology", user=users["technical_lead"], custom={"label": "Py", "verify": [[PYN, "-c", "print(1)"]]})
    old = o.create_task(project_id=pid, title="Build the application (old)", agent_id="autonomous_coding",
                        created_by=f"pipeline:{p}")
    f.db.execute("UPDATE tasks SET status='failed' WHERE id=?", (old,))
    P._set_stage(stage(f, p, "development")["id"], "failed", task_id=old, evidence={"task_id": old}, message="failed")
    (ws / "docs/aai/dev_plan.json").write_text(json.dumps([{"id": "D1", "title": "Trip rules", "status": "done",
                                                            "files": [], "tests": []}]))
    assert o.control(old, "retry", "technical_lead") == "restarted"
    assert o.task(old)["status"] == "failed"  # not resumed
    assert stage(f, p, "development")["task_id"] != old
    item = o.create_task(project_id=pid, title="D2", agent_id="autonomous_coding", created_by=f"pipeline:{p}",
                         instructions="THIS TASK: build only plan item D2 (Trips).")
    f.db.execute("UPDATE tasks SET status='failed' WHERE id=?", (item,))
    assert o.control(item, "retry", "technical_lead") != "restarted"
