"""Structured delivery artifacts written by agents and validated by AAI.

Agents save artifacts with the ``save_artifact`` tool. The content is validated immediately so a small
local model gets precise feedback, and the file is written to a fixed place in the project workspace
(part of the delivered source, under ``docs/aai/``). Read-only analyst agents may use this tool: it can
only write these managed files.
"""

from __future__ import annotations

import json
import re
import hashlib
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

from . import criteria, requirements_check, template_text
from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj
from ..storage.files import write_whole

ARTIFACTS: dict[str, str] = {
    "requirements": "docs/aai/REQUIREMENTS.md",
    "user_stories": "docs/aai/user_stories.json",
    "test_cases": "docs/aai/test_cases.json",
    "ui_ux_design": "docs/aai/UI_UX_DESIGN.md",
    "review_report": "docs/aai/CODE_REVIEW.md",
    "test_report": "docs/aai/TEST_REPORT.md",
    "support_runbook": "docs/aai/SUPPORT_RUNBOOK.md",
    "impact_analysis": "docs/aai/change_requests/IMPACT_ANALYSIS.md",
    "mockup": "docs/aai/mockups/{name}.html",
    "dev_plan": "docs/aai/dev_plan.json",
    "run_config": "docs/aai/run.json",
    "access_matrix": "docs/aai/access_matrix.json",
    "user_manual": "docs/aai/USER_MANUAL.md",
    "user_manual_ar": "docs/aai/USER_MANUAL.ar.md",
}
# What people approve before the development. Agents that write, repair or judge the code read it and never change it.
APPROVED = tuple(ARTIFACTS[k] for k in ("requirements", "user_stories", "test_cases", "ui_ux_design"))
READERS = {"autonomous_coding", "technical_recovery", "code_review", "regression_testing"}
MOCKUP_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,59}$")
PLAN_STATUSES = {"todo", "doing", "done", "blocked"}
HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
MAX_MOCKUP = 300_000
TEST_TYPES = {"functional", "ui", "api", "integration", "performance", "security", "regression"}



PLACEHOLDER = re.compile(r"\[\d+ chars; read the saved file if needed\]|\.\.\.\[older content compressed\]\.\.\.", re.I)

def approved_documents(agent: str, created_by: str, ws: Path) -> Callable[[str], str | None] | None:
    """The guard (harness.policy) of a task of a delivery that must not change the approved documents. None: the task may."""
    if agent not in READERS or not created_by.startswith("pipeline:"):
        return None

    def guard(rel: str) -> str | None:
        name = next((a for a in APPROVED if a.casefold() == rel.casefold()), None)
        if name is None or not (ws / name).is_file():
            return None
        return (f"{name} is approved and stays as it is. Nothing was written. Read it with read_file and change the code. If the document is"
                " missing something, say so with record_decision or when you call finish.")
    return guard


def placeholder(content):
    return bool(PLACEHOLDER.search(content))

class ScreenParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.tests, self.problems = set(), set(), []
        self.viewport = False
        self.lang = False
    def handle_starttag(self, tag, pairs):
        a = dict(pairs)
        if tag == "html":
            self.lang = bool(a.get("lang"))
        if tag == "meta" and a.get("name") == "viewport":
            self.viewport = True
        for key, seen in (("id", self.ids), ("data-testid", self.tests)):
            val = a.get(key)
            if val:
                if val in seen:
                    self.problems.append(f"Duplicate {key}: {val}")
                seen.add(val)
        if tag in ("input", "select", "textarea", "button", "a") and a.get("type") != "hidden":
            if not a.get("data-testid"):
                self.problems.append(f"{tag} missing data-testid")
        if tag == "img" and "alt" not in a:
            self.problems.append("Image missing alt")

def quality_checks(html):
    parser = ScreenParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        return ["HTML parse failed"]
    return parser.problems + ([] if parser.viewport else ["Missing responsive viewport meta"]) + ([] if parser.lang else ["Missing html lang"])

def design_paths(workspace, task_id=0, draft=False):
    return workspace / "docs/aai" / ("design_drafts/" + str(task_id) if draft else "")

def design_problems(folder):
    document = folder / "UI_UX_DESIGN.md"
    if not document.is_file():
        return ["Missing UI_UX_DESIGN.md"]
    content = document.read_text(encoding="utf-8")
    problems = validate("ui_ux_design", content)
    screens = sorted((folder / "mockups").glob("*.html"))
    if not screens:
        problems.append("No mock-ups saved")
    for screen in screens:
        html = screen.read_text(encoding="utf-8")
        problems.extend(f"{screen.stem}: {problem}" for problem in validate_mockup(html) + quality_checks(html))
        if screen.stem not in content:
            problems.append(f"Design document missing screen ID {screen.stem}")
    workspace_docs = folder.parent.parent if folder.parent.name == "design_drafts" else folder
    story_file = workspace_docs / "user_stories.json"
    if story_file.is_file():
        try:
            for story in json.loads(story_file.read_text(encoding="utf-8")):
                if str(story["id"]) not in content:
                    problems.append(f"Design traceability missing story {story['id']}")
        except (ValueError, KeyError, TypeError):
            problems.append("Cannot validate story traceability: invalid user stories")
    return problems[:30]

# Earlier versions of these documents are kept in docs/aai/history/ when another one takes their place.
VERSIONED = {"requirements", "user_stories", "test_cases"}
HISTORY = "docs/aai/history"


def keep_version(workspace: Path, kind: str, label: str) -> str | None:
    """Copy the current document to the history, once for each label (a task saves the same file many times)."""
    current = workspace / ARTIFACTS[kind]
    if kind not in VERSIONED or not current.is_file():
        return None
    copy = workspace / HISTORY / f"{current.stem}.{label}{current.suffix}"
    if copy.exists():
        return None
    write_whole(copy, current.read_text(encoding="utf-8"))
    return copy.relative_to(workspace).as_posix()


def artifact_path(kind: str, **fmt: Any) -> str:
    if re.fullmatch(r"(epic|feature|user_?stor(y|ies)|stor(y|ies)|acceptance_criteri(on|a))s?", kind.strip().lower().replace(" ", "_")) \
            and kind != "user_stories":
        # Found on the intranet PC (#100): the agent tried to save an epic four times, then gave up.
        raise ValueError(f"There is no artifact kind '{kind}'. Epics, features and acceptance criteria are saved inside"
                         " the user stories: use kind 'user_stories' with a JSON array in which every story names its"
                         " 'epic' and 'feature' and holds its 'acceptance_criteria'")
    if kind not in ARTIFACTS:
        raise ValueError(f"Unknown artifact kind '{kind}'. Known: {', '.join(sorted(ARTIFACTS))}")
    return ARTIFACTS[kind].format(**fmt)


def _str(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip())


def validate_mockup(html: str) -> list[str]:
    """Mock-ups are previewed inside AAI, so they must be self-contained, script-free HTML."""
    problems = []
    low = html.lower()
    if len(html) > MAX_MOCKUP:
        problems.append(f"Larger than {MAX_MOCKUP // 1000} KB")
    if "<html" not in low and "<body" not in low and "<div" not in low and "<form" not in low:
        problems.append("Not an HTML page")
    if "data-testid" not in low:
        problems.append("Every interactive element needs a data-testid; none found")
    if re.search(r"<\s*(script|iframe|object|embed)\b", low):
        problems.append("No <script>, <iframe>, <object> or <embed>: mock-ups are static HTML and CSS")
    if re.search(r"\son[a-z]+\s*=", low):
        problems.append("No inline event handlers (onclick=...)")
    if re.search(r"(src|href)\s*=\s*[\"']?\s*(https?:)?//", low) or "@import" in low or "url(http" in low:
        problems.append("No external resources (the preview is offline): inline the CSS, use data: images")
    return problems


def validate(kind: str, content: str) -> list[str]:
    """Return a list of problems (empty when valid)."""
    if placeholder(content):
        return ["Context placeholder is not an artifact. Supply full original content."]
    if kind == "mockup":
        return validate_mockup(content)
    if kind in ("user_manual", "user_manual_ar"):
        problems = [] if len(content.strip()) >= 200 else ["The manual is too short"]
        if not re.search(r"^## ", content, re.M):
            problems.append("Use one '## ' section per screen or task")
        if kind == "user_manual_ar":
            if len(re.findall(r"[\u0600-\u06FF]", content)) < 100:
                problems.append("The Arabic manual must be written in Arabic")
            bare = [ln for ln in content.splitlines() if ln.startswith("## ") and not re.search(r"\{#[a-z0-9-]+\}\s*$", ln)]
            if bare:
                problems.append("Every '## ' heading of the Arabic manual needs the same {#id} as in the English"
                                f" manual, e.g. '## تخطيط رحلة {{#trip-create}}'. Missing on: {bare[0][:80]}")
        for ref in re.findall(r"!\[[^\]]*\]\(([^)\s]+)\)", content):
            if not re.match(r"^(docs/aai/)?screenshots/[A-Za-z0-9][A-Za-z0-9_.-]*\.(png|jpe?g|webp)$", ref, re.I):
                problems.append(f"Image '{ref}': use screenshots from docs/aai/screenshots, e.g."
                                " ![Trip screen](screenshots/trip-create.png)")
        return problems
    if kind == "ui_ux_design" and len(content.strip()) < 200:
        return ["Design document must include complete screen specifications (at least 200 characters)."]
    if not ARTIFACTS[kind].endswith(".json"):
        return [] if len(content.strip()) >= 40 else ["The document is empty or too short."]
    if kind == "run_config":
        return validate_run_config(content)
    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        return [f"Not valid JSON: {e}"]
    if not isinstance(data, list) or not data:
        return ["Expected a non-empty JSON array."]
    problems: list[str] = []
    ids = set()
    for i, item in enumerate(data):
        where = f"item {i}"
        if not isinstance(item, dict):
            problems.append(f"{where}: must be an object")
            continue
        if not _str(item.get("id")):
            problems.append(f"{where}: 'id' is required")
        elif item["id"] in ids:
            problems.append(f"{where}: duplicate id {item['id']}")
        ids.add(item.get("id"))
        if kind == "dev_plan":
            if not _str(item.get("title")):
                problems.append(f"{where}: 'title' is required")
            if item.get("status") not in PLAN_STATUSES:
                problems.append(f"{where}: 'status' must be one of {sorted(PLAN_STATUSES)}")
            for f in ("files", "stories", "tests", "depends_on"):
                if f in item and not (isinstance(item[f], list) and all(_str(x) for x in item[f])):
                    problems.append(f"{where}: '{f}' must be a list of strings")
            if item.get("status") == "done" and not item.get("files"):
                # Evidence, not a claim: found in the Bus Trip acceptance test, all 12 items were marked done
                # while most stories had no code at all.
                problems.append(f"{where} ({item.get('id')}): an item marked done must list the files that"
                                " implement it in 'files' (and its tests in 'tests'); AAI checks that they exist")
        elif kind == "access_matrix":
            if str(item.get("method", "")).upper() not in HTTP_METHODS:
                problems.append(f"{where}: 'method' must be one of {sorted(HTTP_METHODS)}")
            if not _str(item.get("path")) or not str(item["path"]).startswith("/"):
                problems.append(f"{where}: 'path' must start with / (path parameters as {{id}})")
            roles = item.get("roles")
            if not isinstance(roles, list) or not roles or not all(_str(r) for r in roles):
                problems.append(f"{where}: 'roles' must list the roles allowed to call it (['*'] for public)")
        elif kind == "user_stories":
            for f in ("title", "as_a", "i_want", "so_that", "epic", "feature"):
                if not _str(item.get(f)):
                    problems.append(f"{where}: '{f}' is required")
            problems += [f"{where}: {x}" for x in criteria.format_problems(item.get("acceptance_criteria"))]
        elif kind == "test_cases":
            for f in ("story_id", "title"):
                if not _str(item.get(f)):
                    problems.append(f"{where}: '{f}' is required")
            if item.get("type", "functional") not in TEST_TYPES:
                problems.append(f"{where}: 'type' must be one of {sorted(TEST_TYPES)}")
            steps = item.get("steps")
            if not isinstance(steps, list) or not steps or not all(
                    isinstance(s, dict) and _str(s.get("action")) and _str(s.get("expected")) for s in steps):
                problems.append(f"{where}: 'steps' must be a non-empty list of {{action, expected}}")
            if "test_data" in item and not isinstance(item["test_data"], (dict, list)):
                problems.append(f"{where}: 'test_data' must be an object or a list")
        if len(problems) > 20:
            break
    if kind == "user_stories" and not problems:
        problems = requirements_check.shape_problems(data)
    return problems


def validate_run_config(content: str) -> list[str]:
    """docs/aai/run.json tells AAI how to start the application and sign in, so it can verify it itself."""
    try:
        cfg = json.loads(content)
    except json.JSONDecodeError as e:
        return [f"Not valid JSON: {e}"]
    if not isinstance(cfg, dict):
        return ["Expected a JSON object {start, health, pages, login, users}"]
    problems = []
    start = cfg.get("start")
    if not isinstance(start, list) or not start or not all(isinstance(x, str) for x in start):
        problems.append("'start' must be the command as a list of strings, with {port} where the port goes, e.g."
                        " [\"python\", \"-m\", \"uvicorn\", \"app.main:app\", \"--port\", \"{port}\"]")
    elif not any("{port}" in x for x in start) and "PORT" not in json.dumps(cfg.get("env") or {}):
        problems.append("'start' must contain {port} (or the application must read the PORT variable: say so in"
                        " 'env': {\"PORT\": \"{port}\"})")
    if "pages" in cfg and not (isinstance(cfg["pages"], list) and all(isinstance(x, str) and x.startswith("/")
                                                                        for x in cfg["pages"])):
        problems.append("'pages' must list page paths starting with /")
    lg = cfg.get("login")
    if not isinstance(lg, dict) or not _str(lg.get("path")):
        problems.append("'login' must be an object {path, form (true for an HTML form post), username_field,"
                        " password_field, token_field}")
    elif "form" in lg and not isinstance(lg["form"], bool):
        # Found on the intranet PC (#57): "form": "username, password" was accepted.
        problems.append("'login.form' must be true (an HTML form post) or false (a JSON post), not"
                        f" {json.dumps(lg['form'])[:60]}; name the fields in username_field and password_field")
    elif lg.get("form") is True and not (_str(lg.get("username_field")) and _str(lg.get("password_field"))):
        problems.append("'login' with form true needs username_field and password_field (the form's input names)")
    users = cfg.get("users")
    if not isinstance(users, list) or not users or not all(
            isinstance(u, dict) and _str(u.get("role")) and _str(u.get("username")) and _str(u.get("password"))
            for u in users):
        problems.append("'users' must list one TEST account per role: {role, username, password} (test data only)")
    return problems


def cross_check(test_cases: list[dict[str, Any]], stories: list[dict[str, Any]]) -> list[str]:
    """Every story needs at least one test case and every test case must reference a known story. The same goes for
    each acceptance criterion of the stories that have titled criteria (see criteria.py)."""
    story_ids = {s["id"] for s in stories}
    covered = {t["story_id"] for t in test_cases}
    problems = [f"test case {t['id']} references unknown story {t['story_id']}" for t in test_cases
                if t["story_id"] not in story_ids]
    problems += [f"story {sid} has no test case" for sid in sorted(story_ids - covered)]
    wrong, uncovered = criteria.case_problems(test_cases, stories)
    return problems + wrong + uncovered


def _trim_closers(content: str) -> str:
    """Small models often close a long JSON array with one bracket too many ('...}]}'). If the text is a
    complete JSON value followed only by closing brackets, keep the value; anything else is left as it is."""
    try:
        json.loads(content)
        return content
    except json.JSONDecodeError:
        pass
    try:
        value, end = json.JSONDecoder().raw_decode(content.strip())
    except json.JSONDecodeError:
        return content
    return json.dumps(value, ensure_ascii=False) if re.fullmatch(r"[\s\]\}]*", content.strip()[end:]) else content


def _save(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    kind = args["kind"]
    allowed = ctx.services.get("allowed_artifacts")
    if allowed is not None and kind not in allowed:
        return ToolResult(False, f"This task may only save these artifacts: {sorted(allowed)}")
    name = str(args.get("name") or "").strip().lower()
    if kind == "mockup" and not MOCKUP_NAME.match(name):
        return ToolResult(False, "A mockup needs 'name': the screen id in lower case with hyphens, e.g. trip-create")
    try:
        rel = artifact_path(kind, name=name)
    except ValueError as e:
        return ToolResult(False, str(e))
    content = args["content"]
    if not isinstance(content, str):
        content = json.dumps(content, indent=2, ensure_ascii=False)
    if kind in ("ui_ux_design", "mockup") and ctx.services.get("design_draft"):
        rel = rel.replace("docs/aai/", f"docs/aai/design_drafts/{int(ctx.task_id)}/", 1)
    if ARTIFACTS[kind].endswith(".json"):
        content = _trim_closers(content)
    mode = str(args.get("mode") or "replace").strip().lower()
    if mode not in ("replace", "append"):
        return ToolResult(False, "'mode' must be 'replace' (default: the content becomes the whole file) or 'append'")
    path: Path = ctx.policy.resolve(rel, for_write=True)
    previous = path.read_text(encoding="utf-8") if path.exists() else ""
    if kind == "run_config" and "Generated by AAI application foundation" in previous:
        # A scaffolded Spring Boot app: AAI writes run.json from the code it generated (see harness/java_app).
        return ToolResult(False, "docs/aai/run.json is written by AAI for this application (from its controllers,"
                          " security configuration and test users) and must not be changed. Do not write it;"
                          " fix the code instead, or call finish.")
    if mode == "append" and kind == "run_config":
        mode = "replace"  # one object: always the whole file
    if kind in ("user_stories", "test_cases") and previous.strip():
        # Template entries saved by an older AAI make place for real ones; the old file stays in the history.
        try:
            old_items = json.loads(previous)
        except json.JSONDecodeError:
            old_items = None
        drop = set(template_text.template_ids(kind, old_items))
        if drop:
            previous = json.dumps([i for i in old_items if str(i.get("id")) not in drop], ensure_ascii=False)
            previous = "" if previous == "[]" else previous
    elif kind == "requirements" and mode == "append" and template_text.problems(kind, previous):
        previous = ""
    if mode == "append" and previous.strip():
        # Large documents can be written section by section (small local models cannot emit them in one reply).
        if ARTIFACTS[kind].endswith(".json"):
            try:
                old, new = json.loads(previous), json.loads(content)
            except json.JSONDecodeError as e:
                return ToolResult(False, f"{kind} not saved. Not valid JSON: {e}")
            if not isinstance(new, list):
                new = [new]
            if not isinstance(old, list):
                old = []
            ids = {str(i.get("id")) for i in new if isinstance(i, dict)}
            existing = {str(i.get("id")) for i in old if isinstance(i, dict)}
            clash = sorted(ids & existing)
            if clash and kind != "dev_plan":
                # Only the plan is updated item by item; elsewhere a reused id would silently drop earlier work.
                return ToolResult(False, f"{kind} not saved: ids already used in the file: {', '.join(clash[:20])}."
                                  " Give new items new ids, or use mode 'replace' with the complete list.")
            if kind == "dev_plan":
                # An update of one item keeps the fields it does not repeat (files, stories, depends_on ...).
                prev = {str(i.get("id")): i for i in old if isinstance(i, dict)}
                new = [{**prev.get(str(i.get("id")), {}), **i} if isinstance(i, dict) else i for i in new]
            content = json.dumps([i for i in old if not (isinstance(i, dict) and str(i.get("id")) in ids)] + new,
                                 ensure_ascii=False)
        else:
            content = previous.rstrip() + "\n\n" + content.strip() + "\n"
    if mode == "replace" and previous.strip() and ARTIFACTS[kind].endswith(".json"):
        # The plan too: in the Bus Trip acceptance test a replace cut the 12-item plan to one item marked done.
        # A replace that drops earlier items is almost always a mistake by the agent (it meant to add items).
        try:
            old_ids = {str(i.get("id")) for i in json.loads(previous) if isinstance(i, dict)}
            new_ids = {str(i.get("id")) for i in json.loads(content) if isinstance(i, dict)}
        except (json.JSONDecodeError, TypeError):
            old_ids, new_ids = set(), set()
        lost = sorted(old_ids - new_ids)
        confirmed = {str(i) for i in (args.get("remove_ids") or [])} if isinstance(args.get("remove_ids"), list) else set()
        if lost and not set(lost) <= confirmed:
            # A yes/no flag was not enough: a small model set it and deleted 39 stories. Deleting needs the ids.
            return ToolResult(False, f"{kind} not saved: replacing the file would delete {len(lost)} existing items"
                              f" ({', '.join(lost[:15])}{'...' if len(lost) > 15 else ''}). To add items use mode"
                              " 'append' with new ids. To really delete items, list every id to delete in remove_ids.")
    problems = validate(kind, content) or template_text.problems(kind, content)
    if not problems and kind in ("user_stories", "test_cases"):
        data = json.loads(content)
        if kind == "user_stories":
            criteria.number(data)
        else:
            stories_file = ctx.policy.workspace / ARTIFACTS["user_stories"]
            if stories_file.exists():
                criteria.link_cases(data, json.loads(stories_file.read_text(encoding="utf-8")))
        content = json.dumps(data, ensure_ascii=False)
    if not problems and kind == "dev_plan":
        problems = _unproven_done(ctx.policy.workspace, args["content"], content)
    if kind == "mockup" and ctx.services.get("design_quality"):
        problems += quality_checks(content)
    note = ""
    if not problems and kind == "test_cases":
        stories_file = ctx.policy.workspace / ARTIFACTS["user_stories"]
        if stories_file.exists():
            problems = cross_check(json.loads(content), json.loads(stories_file.read_text(encoding="utf-8")))
            # Test cases are written in parts, so coverage of every story is checked when the stage finishes
            # (pipeline engine); here only references to unknown stories are refused.
            uncovered = [x for x in problems if x.endswith("has no test case")]
            problems = [x for x in problems if x not in uncovered]
            if not problems and uncovered:
                note = (f" Still without a test case ({len(uncovered)}): "
                        + ", ".join(x.removeprefix("acceptance criterion ").removeprefix("story ")
                                    .removesuffix(" has no test case") for x in uncovered[:15]) + ".")
    if problems:
        return ToolResult(False, f"{kind} not saved. Fix these problems and call save_artifact again:\n- "
                          + "\n- ".join(problems[:20]) + (
                              "\nThe plan is only a note: when the tests pass and the task is done, call finish instead."
                              if kind == "dev_plan" else ""), {"soft": True} if kind == "dev_plan" else {})
    if ARTIFACTS[kind].endswith(".json"):
        content = json.dumps(json.loads(content), indent=2, ensure_ascii=False)
    if kind in ("mockup", "ui_ux_design") and path.is_file() and previous != content:
        digest = hashlib.sha256(previous.encode()).hexdigest()
        group = str(ctx.task_id) if ctx.services.get("design_draft") else "current"
        revision = ctx.policy.resolve(f"docs/aai/design_history/{group}/{kind}/{name or 'design'}/{digest}.txt", for_write=True)
        if not revision.exists():
            write_whole(revision, previous)
    if path.is_file() and path.read_text(encoding="utf-8") != content:
        keep_version(ctx.policy.workspace, kind, f"before-task-{ctx.task_id}" if ctx.task_id else
                     "version-" + hashlib.sha256(path.read_bytes()).hexdigest()[:12])
    write_whole(path, content)
    if ARTIFACTS[kind].endswith(".json"):
        size = f"{len(json.loads(content))} items"
    else:
        size = f"{len(content.splitlines())} lines, sections: " + "; ".join(
            h.lstrip("# ").strip()[:40] for h in re.findall(r"^#{1,2} .+$", content, re.M)[:30])
    how = ("appended; the file now has " if mode == "append" and previous.strip() else
           ("REPLACED the previous content; the file now has " if previous.strip() else "the file has "))
    return ToolResult(True, f"Saved {kind} to {rel} ({how}{size}). To add more, call save_artifact again with"
                      " mode 'append'." + note, {"path": rel, "kind": kind})


def _unproven_done(ws: Path, sent: Any, content: str) -> list[str]:
    """Items this call marks done must name files and tests that exist. Found on the intranet PC
    (V1.0.26, task #39): after 54 steps with no file written, the agent appended trip-details as done, naming a
    controller and a test that did not exist. The pipeline reopens such claims after the task; refusing them here
    tells the agent at once that the files still have to be written."""
    try:
        sent_items = json.loads(sent) if isinstance(sent, str) else sent
        final = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return []
    if isinstance(sent_items, dict):
        sent_items = [sent_items]
    claimed = {str(i.get("id")) for i in sent_items or [] if isinstance(i, dict) and i.get("status") == "done"}
    items = [i for i in final if isinstance(i, dict) and str(i.get("id")) in claimed] if isinstance(final, list) else []
    if not items:
        return []
    # Only existence here (whether the code is real is checked when the task ends, see check_claims).
    problems = []
    root = Path(ws).resolve()
    for item in items:
        for kind, names in (("file", item.get("files") or []), ("test", item.get("tests") or [])):
            for name in names:
                f = (root / str(name)).resolve()
                if not (f.is_relative_to(root) and f.is_file()):
                    problems.append(f"Plan item {item.get('id')} is marked done and names the {kind} {name}, but"
                                    " that file does not exist.")
    if problems:
        problems.append("Write these files with write_file first (complete content), run the build and tests, and"
                        " only then mark the item done. Until then keep its status 'doing'.")
    return problems


def register(reg: ToolRegistry) -> None:
    reg.register(Tool("save_artifact", "Save a delivery artifact (requirements, user_stories, test_cases, ui_ux_design,"
                      " mockup (with name), dev_plan, run_config (how AAI starts and signs in to the application), access_matrix"
                      " (who may call each endpoint), review_report, test_report, user_manual, user_manual_ar"
                      " (Arabic manual), support_runbook,"
                      " impact_analysis). Artifacts are validated; fix any reported problems and save again. mode 'replace'"
                      " (default) writes the whole file; mode 'append' adds a section to a Markdown document, or adds"
                      " items (replacing items with the same id) to a JSON array, so large documents can be written"
                      " in several calls.",
                      _obj({"kind": {"type": "string"}, "content": {"description": "text, or a JSON array for JSON artifacts"},
                            "name": {"type": "string", "description": "mockup only: screen id, e.g. trip-create"},
                            "mode": {"type": "string", "enum": ["replace", "append"]},
                            "remove_ids": {"type": "array", "items": {"type": "string"},
                                           "description": "JSON artifacts, mode replace: every existing id to delete"}},
                           ["kind", "content"]),
                      "control", _save))
