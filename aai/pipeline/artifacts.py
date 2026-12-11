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
import os
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj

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
    "user_manual": "docs/aai/USER_MANUAL.md",
    "user_manual_ar": "docs/aai/USER_MANUAL.ar.md",
}
MOCKUP_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,59}$")
PLAN_STATUSES = {"todo", "doing", "done"}
MAX_MOCKUP = 300_000
TEST_TYPES = {"functional", "ui", "api", "integration", "performance", "security", "regression"}



PLACEHOLDER = re.compile(r"\[\d+ chars; read the saved file if needed\]|\.\.\.\[older content compressed\]\.\.\.", re.I)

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

def atomic_text(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(content)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)

def artifact_path(kind: str, **fmt: Any) -> str:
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
        elif kind == "user_stories":
            for f in ("title", "as_a", "i_want", "so_that", "epic", "feature"):
                if not _str(item.get(f)):
                    problems.append(f"{where}: '{f}' is required")
            ac = item.get("acceptance_criteria")
            if not isinstance(ac, list) or not ac or not all(_str(a) for a in ac):
                problems.append(f"{where}: 'acceptance_criteria' must be a non-empty list of strings")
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
    return problems


def cross_check(test_cases: list[dict[str, Any]], stories: list[dict[str, Any]]) -> list[str]:
    """Every story needs at least one test case and every test case must reference a known story."""
    story_ids = {s["id"] for s in stories}
    covered = {t["story_id"] for t in test_cases}
    problems = [f"test case {t['id']} references unknown story {t['story_id']}" for t in test_cases
                if t["story_id"] not in story_ids]
    problems += [f"story {sid} has no test case" for sid in sorted(story_ids - covered)]
    return problems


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
    problems = validate(kind, content)
    if kind == "mockup" and ctx.services.get("design_quality"):
        problems += quality_checks(content)
    if not problems and kind == "test_cases":
        stories_file = ctx.policy.workspace / ARTIFACTS["user_stories"]
        if stories_file.exists():
            problems = cross_check(json.loads(content), json.loads(stories_file.read_text(encoding="utf-8")))
    if problems:
        return ToolResult(False, f"{kind} not saved. Fix these problems and call save_artifact again:\n- "
                          + "\n- ".join(problems[:20]))
    if ARTIFACTS[kind].endswith(".json"):
        content = json.dumps(json.loads(content), indent=2, ensure_ascii=False)
    path: Path = ctx.policy.resolve(rel, for_write=True)
    if kind in ("mockup", "ui_ux_design") and path.is_file() and path.read_text(encoding="utf-8") != content:
        old = path.read_text(encoding="utf-8")
        digest = hashlib.sha256(old.encode()).hexdigest()
        group = str(ctx.task_id) if ctx.services.get("design_draft") else "current"
        revision = ctx.policy.resolve(f"docs/aai/design_history/{group}/{kind}/{name or 'design'}/{digest}.txt", for_write=True)
        if not revision.exists():
            atomic_text(revision, old)
    atomic_text(path, content)
    return ToolResult(True, f"Saved {kind} to {rel}", {"path": rel, "kind": kind})


def register(reg: ToolRegistry) -> None:
    reg.register(Tool("save_artifact", "Save a delivery artifact (requirements, user_stories, test_cases, ui_ux_design,"
                      " mockup (with name), dev_plan, review_report, test_report, user_manual, user_manual_ar"
                      " (Arabic manual), support_runbook,"
                      " impact_analysis). Artifacts are validated; fix any reported problems and save again.",
                      _obj({"kind": {"type": "string"}, "content": {"description": "text, or a JSON array for JSON artifacts"},
                            "name": {"type": "string", "description": "mockup only: screen id, e.g. trip-create"}},
                           ["kind", "content"]),
                      "control", _save))
