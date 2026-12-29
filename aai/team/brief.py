"""What a member is told for one piece of work, and where it may write."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from .. import kits, starters
from ..pipeline import criteria as criteria_mod
from ..pipeline import recovery, template_text
from ..pipeline.artifacts import ARTIFACTS, cross_check, design_problems, validate
from ..pipeline.engine import TEMPLATES, _Ctx
from . import plan

TEST_PARTS = {"tests", "test", "e2e", "__tests__", "spec"}
TEST_NAME = re.compile(r"(^test_.*\.py|_test\.\w+|\.(test|spec)\.[jt]sx?|Tests?\.(java|cs|php))$")
PLAN_FILE = "docs/aai/dev_plan.json"
APP_DOCS = {"docs/aai/run.json", "docs/aai/access_matrix.json", PLAN_FILE}
DEPLOY = re.compile(r"^(docs/deployment/|deploy/|scripts/|\.github/|Dockerfile|docker-compose|\.dockerignore|Jenkinsfile|.*\.example$)")

TOPICS = {
    "rules": "Write the business rules and the data matrix from docs/aai/REQUIREMENTS.md. Rules: a table with ID (BR-001), area,"
             " condition, result, exceptions and source. Data matrix: for every record its fields with type, required or optional,"
             " allowed values, the field it depends on, and its checks. Mark what is not in the requirements as ASSUMPTION.",
    "architecture": "Design the solution from docs/aai/REQUIREMENTS.md and docs/aai/user_stories.json for {technology}. Sections:"
                    " Overview; Modules (one for each epic, with its responsibility and folder); Database (every table with columns,"
                    " types, keys, relations and indexes); Integrations; Folder structure; Coding standards; Error handling and"
                    " logging. Name files and folders, so that developers who work at the same time touch different files.",
    "contracts": "Define the contract of every endpoint from docs/aai/user_stories.json and docs/architecture/ARCHITECTURE.md, so"
                 " that screens and server side can be built at the same time. For each endpoint: ID (API-001), method and path,"
                 " roles, request fields with types and checks, response example in JSON, error codes, story IDs. Start with the"
                 " common rules: sign-in, dates, numbers, paging and the format of an error.",
    "security": "Design security and deployment from docs/aai/REQUIREMENTS.md and docs/aai/user_stories.json for {technology}."
                " Sections: Roles and permissions (a table: role, module, actions); Sign-in and sessions; Data protection; Audit;"
                " Environments and configuration (no secrets in files); Deployment; Backup and restore; Rollback; Monitoring.",
    "design_system": "Write the design system for the application described in docs/aai/REQUIREMENTS.md. Sections: Colours for light"
                     " and dark with contrast; Type and spacing; Navigation; Buttons, fields, tables, cards, dialogs and messages"
                     " with every state; Arabic and right-to-left layout; Accessibility and keyboard use; Screen sizes.",
    "deployment": "Prepare build and deployment for {technology}. Read docs/architecture and docs/aai/run.json when they exist."
                  " Write scripts under deploy/ (build, start, backup, restore, rollback) and configuration examples ending in"
                  " .example without any secret. Then write the deployment guide: requirements, build, configuration, database,"
                  " start, check, backup, rollback, monitoring. The build and tests must still pass: {verify}.",
    "performance": "Measure the application on the connected test server with the load test tools you have. Report only what you"
                   " measured: scenario, users, duration, response times, throughput, errors, bottlenecks and recommendations.",
    "techdocs": "Write the technical guide from the code and the documents in docs/. Sections: Architecture summary; Installation;"
                " Configuration; Database; API overview (every route in the code); Roles; Running the tests; Troubleshooting;"
                " Release notes. Read the code: describe what is there, nothing else.",
}
PIPELINE_KEYS = {"requirements": "requirements", "stories": "user_stories", "ux": "ui_ux", "test_design": "test_design", "manual": "user_manual"}


def is_test(path: str) -> bool:
    p = Path(path)
    return any(x.lower() in TEST_PARTS for x in p.parts[:-1]) or bool(TEST_NAME.search(p.name))


def writable(writes: str, *, task: dict[str, Any], locked: set[str]) -> Callable[[str], str | None]:
    """The files this task may write: (path) -> why not, or None. ``locked``: files that belong to the testers."""
    data = task.get("data") or {}
    own = {x for x in (data.get("document"),) if x}

    def guard(path: str) -> str | None:
        if path in own or path.startswith((".aai_", "docs/aai/quarantine/", "docs/aai/backups/")):
            return None
        if path in locked:
            return (f"{path} was written by the testers. A developer does not change the tests that check the work. If a test is"
                    " wrong, say so with team_message kind 'dispute' and call finish.")
        if writes == "code":
            if not path.startswith("docs/") or path in APP_DOCS:
                return None
            return f"{path} belongs to another member. A developer writes code and tests, not files under docs/."
        if writes == "tests":
            if is_test(path) or path.startswith(("docs/testing/", "docs/aai/screenshots/")) or path in ("docs/aai/TEST_REPORT.md",
                                                                                                       "docs/aai/test_cases.json"):
                return None
            return (f"{path} is not a test file. A tester does not change the application: report the problem with defect_log, and"
                    " write tests only in the test folder.")
        if writes == "deploy":
            return None if DEPLOY.match(path) else f"{path} is not a deployment file. Use deploy/ and docs/deployment/."
        return None if path.startswith("docs/") and path != PLAN_FILE else f"{path} is not a document. This role writes only under docs/."
    return guard


def _load(ws: Path, name: str) -> Any:
    try:
        return json.loads((ws / "docs/aai" / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def stories(ws: Path) -> list[dict[str, Any]]:
    data = _load(ws, "user_stories.json")
    return [s for s in data if isinstance(s, dict) and s.get("id")] if isinstance(data, list) else []


def instructions(task: dict[str, Any], member: dict[str, Any], role: dict[str, Any], *, request: str, tech: dict[str, Any], ws: Path,
                 note: str = "", kind: str = "work") -> str:
    """The text of one run. ``note``: what came back from checks, review or the testers."""
    verify = " && ".join(" ".join(c) for c in tech.get("verify") or []) or "(none)"
    label = tech.get("label") or tech.get("language") or "the technology of the project"
    head = (f"You are {member['name']} ({member['code']}), {role['name']}, {member['specialization']}, in an AI development team."
            f" The project manager PM-01 gave you task {task['code']}: {task['title']}.\nYou work in your own copy of the project on"
            f" the branch {task['branch']}. AAI commits, checks and merges your work when you call finish: do not use git."
            " Do only this task. Ask with team_message when something is missing: kind 'blocker' when you cannot go on without the"
            " answer, kind 'question' when you can. Never put passwords or keys in a message or a file.\n")
    if note:
        head += f"\nTHIS CAME BACK TO YOU. Correct it, keep what is right:\n{note[:6000]}\n"
    if kind == "resolve":
        return (head + "\nMERGE CONFLICT. Another member's accepted work changed the same places as yours. The files hold markers"
                " (<<<<<<<, =======, >>>>>>>). In each file keep the work of both sides, remove every marker, and make sure the"
                f" result builds. Do not drop the other member's change.\nThe build and tests that must pass: {verify}")
    k, data = task["kind"], task["data"]
    if k in PIPELINE_KEYS:
        d = next(s for s in TEMPLATES["enterprise_application"] if s["key"] == PIPELINE_KEYS[k])
        text = d["instructions"].format_map(_Ctx(request=request, design_brief="modern, clear and professional; light and dark; English and Arabic",
                                                 verify_text=verify, technology_label=label))
        return head + "\n" + text
    if k in ("document", "devops", "performance"):
        what = TOPICS[data["topic"]].format(technology=label, verify=verify) if data["topic"] in TOPICS else (
            f"{task['description']}\n\n{_acceptance(task)}\nRead the documents under docs/ and the code you need.")
        return (head + "\n" + what + f"\n\nSave the document with"
                f" team_document (it is saved as {data['document']}). Write long documents section by section with mode 'append'."
                + (f"\n\nPROJECT REQUEST:\n{request[:3000]}" if data["topic"] in ("rules", "design_system") else ""))
    if k == "interface":
        return (head + f"\nA developer asks for a change of an interface:\n{task['description']}\n\nRead {data['document']} and the code that"
                " uses it. Decide. When the change is right, save the whole corrected document with team_document, and describe the"
                " change in a last section 'Changes'. When it is not, add your decision and the reason to that section.")
    if k in plan.TEST_KINDS:
        return head + _testing(task, ws, verify, label)
    return head + _coding(task, ws, verify, label, tech)


def _acceptance(task: dict[str, Any]) -> str:
    return "ACCEPTANCE CRITERIA:\n" + "\n".join(f"- {c}" for c in task["criteria"][:40]) if task["criteria"] else ""


def _testing(task: dict[str, Any], ws: Path, verify: str, label: str) -> str:
    sids = set(task["stories"])
    cases = [c for c in _load(ws, "test_cases.json") if isinstance(c, dict) and str(c.get("story_id")) in sids]
    listed = "\n".join(f"- {c.get('id')} ({c.get('story_id')} {c.get('criterion_id') or ''}) {c.get('title')}" for c in cases[:30])
    what = ("Write automated end-to-end, API and role tests of the main workflows" if task["kind"] == "automation" else
            "Test this finished module independently. Test what the requirements say, not what the code does")
    return (f"\n{what}. Application: {label}.\nRead the code to learn how to call it, then write tests in the project's test folder, in"
            f" new files. Include wrong input, limits and roles that must be refused. Run them: {verify}.\nWhen a test fails, find out"
            " which side is wrong. Test wrong: correct the test. Application wrong: keep the failing test and report it with defect_log"
            " (title, steps, expected, actual, severity critical/high/medium/low). You cannot change the application. Do not weaken a"
            f" test to make it pass.\n\n{_acceptance(task)}" + (f"\n\nTEST CASES:\n{listed}" if listed else "")
            + f"\n\nCODE THAT EXISTS (file: symbols and routes):\n{recovery.repo_index(ws)}")


def _coding(task: dict[str, Any], ws: Path, verify: str, label: str, tech: dict[str, Any]) -> str:
    docs = [p for p in (plan.ARCHITECTURE, plan.CONTRACTS, plan.RULES, plan.SECURITY, plan.DESIGN_SYSTEM, "docs/aai/UI_UX_DESIGN.md",
                        "docs/aai/user_stories.json", "docs/aai/REQUIREMENTS.md") if (ws / p).is_file()]
    text = f"\nBuild with: {label}.\n{task['description']}\n\n{_acceptance(task)}\n\nREAD FIRST, only what this task needs: {', '.join(docs) or 'the code'}."
    if task["skill"] == "frontend":
        text += " You build the screens. Use the endpoints of the API contracts exactly; another member builds the server side."
    elif task["skill"] == "backend":
        text += " You build the server side. Follow the API contracts exactly; another member builds the screens."
    if (ws / plan.CONTRACTS).is_file():
        text += (" When a contract cannot work as written, do not change it alone: send team_message kind 'interface_change' with what"
                 " must change and why, and follow the contract until it is decided.")
    if task["kind"] == "foundation":
        text += ("\n\nThis is the foundation other developers build on at the same time: project structure, configuration, database set-up,"
                 " sign-in, roles, navigation and tests, without the modules themselves. Give every module its own file or folder, and"
                 " make adding one need as few changes in shared files as possible.")
    elif task["kind"] == "fix":
        text += ("\n\nReproduce the defect first with the failing test or the steps, then correct the cause in the application. The files of"
                 " the testers cannot be changed. If the test is wrong, not the application, send team_message kind 'dispute' with the"
                 " reason, and call finish without changing code.")
    else:
        text += ("\n\nOther developers build other modules at the same time. Put your code in new files of this module, and change shared"
                 " files only by adding lines.")
    text += f" Security foundation: {kits.describe(tech.get('id') or '')}." + starters.describe(ws)
    item = task["data"].get("item")
    if item:
        text += f"\n\nTHIS TASK: build only plan item {item} ({task['title'].removeprefix('Build ')})."
    text += ("\n\nHOW TO WRITE CODE: create every new file with write_file and its complete content, one file per step. Use edit_file only"
             " to change a few lines of a file you have just read. Write unit tests for the rules you build. Run the build and tests,"
             f" correct what fails, then call finish. The task succeeds only when this passes: {verify}\n\n")
    return text + recovery.context_pack(ws, {"id": item or task["code"], "title": task["title"], "stories": task["stories"]}, budget=4500)


def review(task: dict[str, Any], reviewer: str, files: list[str], diff: str, document: str = "") -> str:
    what = f"the document {document}" if document else "the change of another member"
    return (f"You are {reviewer}, and you review {what} for task {task['code']}: {task['title']}. You did not write it. You see the branch"
            f" with the change in it; the build and tests have already passed.\n\n{_acceptance(task)}\n\nCheck: does it do what the criteria"
            " say, completely; security (permissions on every route, SQL parameters, secrets); errors and input checks; tests of the rules;"
            " fit with the architecture and contracts under docs/. Read the files you need. Only real problems of this change count: name the"
            " file, the line and the correction. Style wishes are not a reason to send it back.\n\nEnd with team_review: verdict 'approve' or"
            f" 'changes', and the findings. Then call finish.\n\nCHANGED FILES: {', '.join(files[:60])}\n\nCHANGE:\n{diff[:9000]}")


def answer(question: dict[str, Any], who: str) -> str:
    return (f"You are {who} in an AI development team. {question['sender']} asks you:\n\n{question['body']}\n\nRead the documents under docs/ and"
            " the code you need, and answer in a few exact sentences: names, fields, rules, files. Say where it is written. When nothing decides"
            " it, give the simplest answer that fits the requirements and start it with ASSUMPTION. Send the answer with team_message kind"
            f" 'answer' to {question['sender']}, then call finish.")


def retest(defect: dict[str, Any], who: str) -> str:
    return (f"You are {who}. Defect #{defect['id']} was corrected by another member. Check it again, independently.\n\n{defect['title']}\n"
            f"{defect['description'][:5000]}\n\nRead the corrected code, run the tests, and go through the steps of the defect. Report with"
            " team_review: verdict 'approve' when the defect is gone, 'changes' with what is still wrong. Then call finish.")


def context(ws: Path, decisions: list[dict[str, Any]], messages: list[dict[str, Any]], board: str) -> str:
    parts = []
    if messages:
        parts.append("MESSAGES FOR YOU:\n" + "\n".join(f"- {m['sender']} ({m['kind']}): {m['body'][:700]}" for m in messages[-8:]))
    if decisions:
        parts.append("DECISIONS OF THE TEAM:\n" + "\n".join(f"- {d['title']}: {d['body'][:300]}" for d in decisions[-8:]))
    if board:
        parts.append("WHO DOES WHAT:\n" + board)
    docs = sorted(p.relative_to(ws).as_posix() for p in (ws / "docs").rglob("*.md")
                  if not {"history", "backups", "quarantine"} & set(p.parts)) if (ws / "docs").is_dir() else []
    if docs:
        parts.append("APPROVED DOCUMENTS IN YOUR FOLDER: " + ", ".join(docs[:40]))
    return "\n\n".join(parts)[:6000]


def story_lines(ws: Path) -> list[str]:
    return [f"{s['id']} {line}" for s in stories(ws) for line in criteria_mod.lines(s, 120)]


def document_problem(kind: str, ws: Path) -> str | None:
    """Is the document there and complete? The same rules as in a delivery with a single agent."""
    path = ws / ARTIFACTS[kind]
    if not path.is_file():
        return f"{ARTIFACTS[kind]} was not saved. Save it with save_artifact kind '{kind}'."
    text = path.read_text(encoding="utf-8", errors="replace")
    found = validate(kind, text) or template_text.problems(kind, text)
    if not found and kind == "user_stories":
        for s in json.loads(text):
            found += [f"{s['id']}: {p}" for p in criteria_mod.detail_problems(s)] if criteria_mod.detailed(s) else []
    if not found and kind == "test_cases":
        found = cross_check(json.loads(text), stories(ws))
    if not found and kind == "ui_ux_design":
        found = design_problems(ws / "docs/aai")
    return f"{ARTIFACTS[kind]}: " + "; ".join(found[:12]) if found else None


def settle(path: str, ours: str | None, theirs: str | None) -> str | None:
    """Conflicts AAI can settle itself without a loss: lists of its own documents, where both sides added entries."""
    if path not in APP_DOCS or ours is None or theirs is None:
        return None
    if path == PLAN_FILE:
        return theirs
    try:
        a, b = json.loads(ours), json.loads(theirs)
    except ValueError:
        return None
    if isinstance(a, list) and isinstance(b, list):
        known = {json.dumps(x, sort_keys=True) for x in b}
        ids = {str(x.get("id")) for x in b if isinstance(x, dict) and x.get("id")}
        new = [x for x in a if json.dumps(x, sort_keys=True) not in known]
        if any(isinstance(x, dict) and str(x.get("id")) in ids for x in new):
            return None  # both changed the same entry
        return json.dumps(b + new, indent=2, ensure_ascii=False) + "\n"
    lists = ("pages", "users")
    if isinstance(a, dict) and isinstance(b, dict) and {k: v for k, v in a.items() if k not in lists} == {
            k: v for k, v in b.items() if k not in lists}:
        merged = dict(b)
        for k in lists:
            merged[k] = list(b.get(k) or []) + [x for x in a.get(k) or [] if x not in (b.get(k) or [])]
        return json.dumps(merged, indent=2, ensure_ascii=False) + "\n"
    return None
