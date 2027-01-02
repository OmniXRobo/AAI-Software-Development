"""Task #100 on the intranet PC: one request with 38 epics. AAI keeps the list of epics and asks the model for one piece
at a time; each piece is checked and saved, and a Retry continues where the work stopped."""

import json
import re

from aai.harness import requirements_batches as rb
from aai.harness.criteria_batches import PROMPT as CRITERIA
from aai.pipeline import criteria
from tests.test_pipeline import Model, approve, criteria_reply, drive, env, server, stage  # noqa: F401

EPICS = ("Driver Management", "Driver Eligibility Management", "Bus Management", "Bus Maintenance", "Station Management", "Trip Creation",
         "Trip Editing", "Trip Cancellation", "Trip Approval", "Driver Sign-In", "Break Management", "Dashboard", "Audit Trail")
PROMPT = """# MASTER USER STORY GENERATION PROMPT
## Project: City Transport (CTM)

You are required to generate:

1. EPICs.
2. Features.
3. User Stories.
4. Acceptance Criteria.
5. Rollback Rules.

# 2. HIERARCHY

PROJECT
  EPIC

Examples:

EPIC-CTM-001
US-CTM-0001

# 3. EPIC AND FEATURE COVERAGE

At a minimum, cover:

""" + "\n".join(f"{n}. {e}." for n, e in enumerate(EPICS, 1)) + """

Do not limit the number of user stories.

# 4. TEMPLATE

## E. Preconditions

- User must have permission.

# 9. BUS ELIGIBILITY BUSINESS LOGIC

- Bus registration.
- Bus activation.

# 10. TRIP WORKFLOW

## Trip Creation

Cover:

- Future date selection.
- Route selection.
- Station sequence.
- Driver selection.
- Save as draft.

## Trip Approval

- Approve.
- Return for correction.

## Cancellation

- Cancellation reason.
- Bus release.

# 15. ADDITIONAL USER STORIES THAT MUST NOT BE MISSED

- Bus breakdown before departure.
- Severe weather.
- Public holiday scheduling.
"""


def test_the_epics_and_what_each_must_cover_come_from_the_request():
    got = {e["title"]: e["cover"] for e in rb.epics(PROMPT)}
    assert list(got) == [*EPICS, "Additional situations"]
    assert got["Trip Creation"][0] == "Future date selection" and len(got["Trip Creation"]) == 5
    assert got["Trip Cancellation"] == ["Cancellation reason", "Bus release"]
    assert "Bus registration" in got["Bus Management"] and "Bus breakdown before departure" in got["Bus Management"]
    assert got["Additional situations"] == ["Severe weather", "Public holiday scheduling"]
    assert rb.epics("Build a trip planner.\n\n## Modules\n\n- Trips\n- Drivers\n") == []  # small: the normal way


class Writer:
    """Answers each kind of prompt; ``bad`` maps a word in the prompt to a wrong answer."""

    def __init__(self):
        self.prompts, self.bad = [], {}

    def __call__(self, body):
        text = "\n".join(m["content"] for m in body["messages"] if m["role"] == "user")
        self.prompts.append(text)
        for word, answer in self.bad.items():
            if word in text:
                return answer
        if text.startswith(CRITERIA):
            return criteria_reply(text)
        epic = re.search(r'"(?:epic|title)": "([^".]+)"', text)[1]
        if text.startswith(rb.SECTION):
            return json.dumps({"purpose": f"{epic} keeps the records that planners and drivers need every day.", "roles": "Planner",
                               "functions": [f"Create a {epic} record", f"Change a {epic} record"], "rules": [{"rule": "No double use"}]})
        if text.startswith(rb.DETAIL):
            return json.dumps({"business_objective": "Planners need it.", "trigger": "Save is pressed", "preconditions": ["Signed in"],
                               "main_flow": ["Open", "Fill in", "Save"], "exception_flows": "Database error: nothing is saved",
                               "rollback": ["No partial record"]})
        ops = re.search(r'"operations": (\[.*?\]|"[^"]*")', text, re.S)[1]
        ops = json.loads(ops)
        return json.dumps({"stories": [{"feature": epic, "title": f"{epic}: {o}", "as_a": "planner", "i_want": f"to use {o}",
                                        "so_that": "the work is planned", "priority": 1, "acceptance_criteria": [f"{o} is saved"]}
                                       for o in (ops if isinstance(ops, list) else ["create", "change"])]})


def submit(factory, pid, text=PROMPT):
    tid = factory.orchestrator.create_task(project_id=pid, title="create user stories and acceptance criteria", instructions=text,
                                           agent_id="business_requirements", created_by="tufail", max_attempts=2, requires_approval=False)
    factory.orchestrator.run_until_idle()
    return tid


def test_a_large_request_is_worked_through_epic_by_epic(factory, fake_server):
    pid = factory.orchestrator.create_project(name="CTM", created_by="a")
    ws = factory.orchestrator.workspace(pid)
    docs = ws / "docs/aai"
    docs.mkdir(parents=True)
    (docs / "REQUIREMENTS.md").write_text("# R\n\n- **Business Rule 1:** [Description of Business Rule 1]\n" * 3, encoding="utf-8")
    (docs / "user_stories.json").write_text(json.dumps([{"id": "US-001", "title": "[Title of User Story 1 ...]"}]), encoding="utf-8")
    model = fake_server.replies = Writer()
    model.bad = {'"epic": "Dashboard"': '{"stories": [{"title": "[Title of User Story 1]"}]}'}
    tid = submit(factory, pid)
    t = factory.orchestrator.task(tid)
    # one epic could not be written: not succeeded, not started again from the beginning, the rest is saved
    assert t["status"] == "failed" and "Dashboard" in t["error"] and t["attempts"] == 1, t
    stories = json.loads((docs / "user_stories.json").read_text(encoding="utf-8"))
    assert stories[0]["id"] == "US-CTM-0001" and {s["epic"] for s in stories} == {*EPICS, "Additional situations"} - {"Dashboard"}
    before, done = len(stories), len(model.prompts)
    model.bad = {}
    factory.orchestrator.control(tid, "retry", "tufail")
    factory.orchestrator.run_until_idle()
    t = factory.orchestrator.task(tid)
    assert t["status"] == "succeeded" and "14 epics" in t["result"]["summary"], t
    stories = json.loads((docs / "user_stories.json").read_text(encoding="utf-8"))
    assert len(stories) == before + 2 and len({s["id"] for s in stories}) == len(stories)
    assert all(s["main_flow"] == ["Open", "Fill in", "Save"] and not criteria.detail_problems(s) for s in stories)
    assert not any(p.startswith(rb.SECTION) for p in model.prompts[done:])  # not written twice
    text = (docs / "REQUIREMENTS.md").read_text(encoding="utf-8")
    assert "[Description" not in text and text.count("\n## ") == 15 and "- rule: No double use" in text
    assert (docs / f"history/REQUIREMENTS.before-task-{tid}.md").is_file()
    longest = max(len(p) for p in model.prompts)
    assert longest < 16_000, longest  # fits a window of 8192 tokens together with the answer
    # the same request again adds nothing: every epic has its stories
    submit(factory, pid)
    assert len(json.loads((docs / "user_stories.json").read_text(encoding="utf-8"))) == len(stories)


def test_an_operation_without_a_story_is_asked_for_again_and_then_named(factory, fake_server):
    pid = factory.orchestrator.create_project(name="CTM", created_by="a")
    model = fake_server.replies = Writer()
    model.bad = {'"operations": [\n    "Approve"': json.dumps({"stories": [{
        "feature": "Approval", "title": "Approve a trip", "as_a": "approver", "i_want": "to approve", "so_that": "it can run",
        "priority": 1, "acceptance_criteria": ["Approved trips are locked"]}]})}
    t = factory.orchestrator.task(submit(factory, pid))
    asked = [p for p in model.prompts if p.startswith(rb.STORIES) and '"epic": "Trip Approval"' in p.split("STORIES THAT EXIST")[0]]
    assert len(asked) == rb.ATTEMPTS and "No story covers: Return for correction" in asked[1]
    assert t["status"] == "succeeded" and "Trip Approval: Return for correction" in t["result"]["summary"], t


def test_a_delivery_with_a_large_request_uses_it_for_both_stages(factory, fake_server, env):  # noqa: F811
    users, fake, pid = env
    writer = Writer()
    writer.bad = {'"title": "Dashboard"': "{}"}
    fake_server.replies = writer
    p = factory.pipelines.start(project_id=pid, request=PROMPT, created_by="admin")
    drive(factory)
    st = stage(factory, p, "requirements")
    assert st["status"] == "failed" and "Dashboard" in st["message"], st
    writer.bad = {}
    n = len(writer.prompts)
    factory.pipelines.retry(p, "requirements", user=users["administrator"])
    drive(factory)
    again = stage(factory, p, "requirements")
    assert again["status"] == "succeeded" and again["task_id"] == st["task_id"] and len(writer.prompts) == n + 1
    approve(factory, p, "approve_requirements", users["business_analyst"])
    drive(factory)
    st = stage(factory, p, "user_stories")
    assert st["status"] == "succeeded" and "14 epics" in st["message"], st
    stories = json.loads((factory.orchestrator.workspace(pid) / "docs/aai/user_stories.json").read_text(encoding="utf-8"))
    assert len({s["epic"] for s in stories}) == 14 and stories[0]["title"].startswith("Driver Management: Create")
    document = (factory.orchestrator.workspace(pid) / "docs/aai/REQUIREMENTS.md").read_text(encoding="utf-8")
    for named in ("Station sequence", "Return for correction", "Bus release"):  # the model left them out, the request names them
        assert f"- {named}" in document and any(named in s["title"] for s in stories), named
    assert stage(factory, p, "approve_stories")["status"] == "waiting"


def test_values_of_a_list_do_not_become_functions():
    cover = ["Maintain roles: Officer, Driver, Clerk, Manager", "Lock an account"]
    functions = [*(f"Provide access to the {r} role" for r in ("Officer", "Driver", "Clerk", "Manager")), "Lock an account"]
    assert rb._without_values(functions, cover) == cover
    assert rb._without_values(["Create a trip", "Create a stop", "Create a route"], []) == ["Create a trip", "Create a stop", "Create a route"]


def test_an_operation_of_the_request_is_asked_for():
    assert rb._open(["Return for correction", "Approve"], "Approve the trip") == ["Return for correction"]


QWEN_MODULES = """# Requirements

## 3. Modules and Screens

### Module 1: Leave Request Management
- **Screen ID: leave-request-create**
  - Description: Form for a driver to submit a new leave request.
  - Fields: Leave Type, Start Date, End Date, Reason.
  - Actions: Submit, Cancel.

- **Screen ID: leave-request-list**
  - Actions: View Details.

### Module 2: HR Reporting
#### Screen ID: hr-report-leave
- Fields: Driver Name, Used Days.

## 4. Business Rules
- **BR-01**: A driver can request Annual, Sick, or Emergency leave.
"""


def test_modules_with_their_own_heading_are_the_epics_not_the_labels_below_a_screen():
    got = rb.epics(QWEN_MODULES)
    assert [e["title"] for e in got] == ["Leave Request Management", "HR Reporting"]
    assert got[0]["cover"] == ["leave-request-create; Description: Form for a driver to submit a new leave request; Actions: Submit, Cancel", "leave-request-list; Actions: View Details"]
    assert got[1]["cover"] == ["hr-report-leave"]
    flat = "## Modules\n" + "\n".join(f"- {x}" for x in ("Trips", "Description: all of it", "Drivers", "Vehicles", "Actions: Save", "Reports"))
    assert [e["title"] for e in rb.epics(flat)] == ["Trips", "Drivers", "Vehicles", "Reports"]


def test_the_design_gets_rules_and_tables_from_chapters_for_the_whole_application(tmp_path):
    from aai.harness import blueprint_batches
    (tmp_path / "docs/aai").mkdir(parents=True)
    (tmp_path / "docs/aai/REQUIREMENTS.md").write_text(QWEN_MODULES + "- UNKNOWN: Is there e-mail?\n\n## 5. Data Model (Draft)\n- **Entity: Driver**\n  - Fields: ID, Name.\n\n## 6. Integrations\n- None at all.\n")
    got = blueprint_batches.sources(tmp_path, "An application for leave.")
    assert [a["rules"] for a in got] == [["BR-01: A driver can request Annual, Sick, or Emergency leave"]] * 2
    assert [a["data"] for a in got] == [["Entity: Driver; Fields: ID, Name"]] * 2


def test_a_long_request_without_epics_is_divided_first(factory, fake_server, env):  # noqa: F811
    """The Dubai request with Qwen3.6-35B: chapters and no list of epics. One answer could not hold the document, and it ended in the third chapter."""
    _, _, pid = env
    request = "Create a trip system.\n\n# Technology\nA web application.\n\n" + "\n\n".join(
        f"# {name}\n" + f"People work with {name.lower()} every day and need all of it. " * 30 for name in ("Trip planning", "Station tower", "Trip recording", "Fuel purchases"))
    assert len(request) >= rb.LONG and not rb.epics(request)
    writer, asked = Writer(), []
    areas = [{"title": t, "operations": [f"create a {t}", f"close a {t}"]} for t in ("Trip planning", "Station tower", "Trip recording", "Fuel purchases")]

    def reply(body):
        text = "\n".join(m["content"] for m in body["messages"] if m["role"] == "user")
        if text.startswith(rb.PLAN):
            asked.append(text)
            return json.dumps({"epics": [*areas[:3], {"title": "Reports", "operations": ["print a list"]}] if len(asked) == 1 else [*areas, {"title": "Database and Backend", "operations": ["make tables"]}]})
        return writer(body)
    fake_server.replies = reply
    p = factory.pipelines.start(project_id=pid, request=request, created_by="admin")
    drive(factory)
    st = stage(factory, p, "requirements")
    assert st["status"] == "succeeded", st
    assert len(asked) == 2 and "Fuel purchases" in asked[1].split("Validation error")[1] and "Technology" not in asked[1].split("Validation error")[1]
    document = (factory.orchestrator.workspace(pid) / "docs/aai/REQUIREMENTS.md").read_text(encoding="utf-8")
    assert [e["title"] for e in rb.epics(document)] == [a["title"] for a in areas]


def test_an_answer_that_was_cut_off_keeps_its_complete_parts():
    """With Qwen3.6-35B seven minutes of writing were thrown away each time, because the last list did not end."""
    whole = json.dumps({"purpose": "Drivers sign in before each trip, and the officer sees it.", "functions": ["Sign in", "Sign out"], "rules": ["Only the own trip", "One duty at a time"]})
    got = rb._parse_section(rb._whole_parts(whole[:-12]))
    assert got["functions"] == ["Sign in", "Sign out"] and not got["rules"]
    stories = json.dumps({"stories": [{"title": "One", "acceptance_criteria": ["a", "b"]}, {"title": "Two", "acceptance_criteria": ["c", "d"]}]})
    assert json.loads(rb._whole_parts(stories[:-25]))["stories"] == [{"title": "One", "acceptance_criteria": ["a", "b"]}]


def test_operations_of_one_family_become_one_story():
    search = [f"Search trips by {x}." for x in ("reference", "call sign", "city", "driver")]
    got = rb._families(["Create a trip", *search, "Detect duplicate trips", "Detect driver conflicts", "Detect vehicle conflicts", "View the map", "View the list"])
    assert got == ["Create a trip", "Search trips by reference; call sign; city; driver", "Detect duplicate trips", "Detect driver conflicts", "Detect vehicle conflicts", "View the map", "View the list"]
    assert len(rb._families([f"Enter value number{i} of the leg" for i in range(12)])) == 2


def test_stories_of_one_family_are_joined_and_the_same_one_is_kept_once():
    def story(n, title, role="Planner", criteria=("It works", "It is refused", "It is saved")):
        return {"id": f"US-{n:03d}", "epic": "Trips", "feature": "F", "title": title, "as_a": role, "i_want": title, "so_that": "x", "priority": 2, "acceptance_criteria": list(criteria)}
    got = rb._joined([story(1, "Search trips by driver"), story(2, "Search trips by city", "Officer"), story(3, "Search trips by date"),
                      story(4, "View vehicle dashboard"), story(5, "Display vehicle dashboard details"), story(6, "Update driver profiles"), story(7, "Delete driver profiles"),
                      story(8, "Return the recording for correction"), story(9, "Return the recording for correction without rejection"),
                      story(10, "Define the refresh interval", criteria=("OPEN QUESTION: how often?", "System does not invent rules"))])
    assert [s["id"] for s in got] == ["US-001", "US-004", "US-006", "US-007", "US-008", "US-009"]
    assert got[0]["title"] == "Search trips by driver; city; date" and got[0]["as_a"] == "Planner, Officer"
