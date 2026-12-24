"""Context engineering and the Senior Technical Recovery Agent's brief.

Found in the Bus Trip acceptance test: every development task received the same 4,000-character instruction
(the whole request plus every rule) and nothing about the item at hand: not its stories, not its test cases, not
the code that already existed, not what the previous attempt tried and why it failed. The model re-read files,
re-made the same edit_file mistake 41 times and repeated failed strategies.

``context_pack`` gives one development task what it needs for its plan item, in priority order and within a size
budget: the item and its dependencies, its stories and acceptance criteria, its test cases and test data, a
repository index (files and their top-level symbols), and the findings of earlier attempts on it.

``attempt_history`` and ``recovery_brief`` read the real task events of earlier attempts (tool errors, files
changed, finish refusals, verification output) so the recovery agent starts from facts, not from a summary the
failing model wrote about itself.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from . import criteria

SYMBOL = {
    ".py": re.compile(r"^(?:async\s+)?(?:def|class)\s+(\w+)|^@(?:app|router)\.(get|post|put|patch|delete)\(\s*[\"']([^\"']+)", re.M),
    ".java": re.compile(r"^\s*public\s+(?:(?:static|final|abstract)\s+)*(?:class|interface|record|enum|[\w<>\[\],]+)\s+(\w+)\s*[({<]", re.M),
    ".cs": re.compile(r"^\s*public\s+(?:(?:static|sealed|abstract|partial|async)\s+)*(?:class|interface|record|[\w<>\[\],]+)\s+(\w+)\s*[({<]", re.M),
    ".php": re.compile(r"^\s*(?:abstract\s+|final\s+)?(?:class|function|interface)\s+(\w+)|^\s*public\s+function\s+(\w+)", re.M),
    ".js": re.compile(r"^(?:export\s+)?(?:async\s+)?(?:function|class)\s+(\w+)|^\s*(?:app|router)\.(get|post|put|delete)\(\s*[\"']([^\"']+)", re.M),
}
SKIP = {".git", ".aai", ".aai_human", "node_modules", "__pycache__", "target", "bin", "obj", "dist", "build", ".venv", "docs"}


def repo_index(ws: Path, budget: int = 1800) -> str:
    """Files with their top-level symbols and routes, smallest useful map of the code that exists."""
    lines = []
    for p in sorted(ws.rglob("*")):
        rel = p.relative_to(ws)
        if not p.is_file() or set(rel.parts) & SKIP or p.suffix not in SYMBOL:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        syms = []
        for m in SYMBOL[p.suffix].finditer(text):
            g = [x for x in m.groups() if x]
            syms.append(" ".join(g[-2:]).upper() if len(g) >= 2 and g[0] in ("get", "post", "put", "patch", "delete")
                        else g[0] if g else "")
        lines.append(f"- {rel.as_posix()} ({len(text.splitlines())} lines): {', '.join(s for s in syms[:12] if s)}")
    out = "\n".join(lines)
    return out if len(out) <= budget else out[:budget].rsplit("\n", 1)[0] + f"\n- ... ({len(lines)} files in all)"


def _load(ws: Path, rel: str, default: Any) -> Any:
    try:
        return json.loads((ws / rel).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _environment(text: str) -> bool:
    """An error about the PC's build tools (fixed by the portable runtime, not by the code)."""
    from ..harness.prereq_gate import is_environment_failure
    t = str(text)
    return is_environment_failure(t) or bool(re.search(r"(?i)missing or incompatible build prerequisites|approved"
                                                       r" executable not found|install java|java 1\.8", t))


def context_pack(ws: Path, item: dict[str, Any], *, history: list[str] | None = None, budget: int = 5000) -> str:
    """Task-specific context for one plan item, highest priority first, cut to the budget."""
    plan = _load(ws, "docs/aai/dev_plan.json", [])
    stories = {str(s.get("id")): s for s in _load(ws, "docs/aai/user_stories.json", []) if isinstance(s, dict)}
    cases = [c for c in _load(ws, "docs/aai/test_cases.json", []) if isinstance(c, dict)]
    full = next((i for i in plan if isinstance(i, dict) and str(i.get("id")) == str(item.get("id"))), item)
    parts: list[str] = []
    history = [h for h in history or [] if not _environment(h)]
    if history:
        parts.append("EARLIER ATTEMPTS ON THIS ITEM (do not repeat what failed):\n" + "\n".join(f"- {h}" for h in history[-4:]))
    deps = [d for d in plan if isinstance(d, dict) and str(d.get("id")) in [str(x) for x in full.get("depends_on") or []]]
    if deps:
        parts.append("BUILT ON (already done; reuse, do not rewrite):\n" + "\n".join(
            f"- {d.get('id')} {d.get('title')}: files {', '.join(d.get('files') or []) or '?'}" for d in deps))
    sids = [str(x) for x in full.get("stories") or []]
    if sids:
        st = []
        for sid in sids:
            s = stories.get(sid)
            if s:
                st.append(f"- {sid} {s.get('title')}: as {s.get('as_a')}, {s.get('i_want')}.\n  Acceptance: "
                          + " | ".join(criteria.lines(s, 200)))
        parts.append("STORIES OF THIS ITEM (each acceptance criterion needs code and a test):\n" + "\n".join(st))
        tc = [c for c in cases if str(c.get("story_id")) in sids][:8]
        if tc:
            parts.append("TEST CASES TO AUTOMATE (put the id, e.g. TC-001, in the test's name or docstring):\n" + "\n".join(
                f"- {c.get('id')} ({c.get('story_id')}{' ' + c['criterion_id'] if c.get('criterion_id') else ''}) {c.get('title')}; data: {json.dumps(c.get('test_data'), ensure_ascii=False)[:200]}"
                for c in tc))
    else:
        parts.append("This item lists no stories: add 'stories' (story ids it implements) when you mark it done.")
    idx = repo_index(ws)
    if idx:
        parts.append("CODE THAT EXISTS (file: symbols and routes):\n" + idx)
    out, used = [], 0
    for part in parts:
        if used + len(part) > budget:
            out.append(part[: max(0, budget - used)].rsplit("\n", 1)[0] + "\n- ... (cut)")
            break
        out.append(part)
        used += len(part)
    return "\n\n".join(out)


def attempt_history(events: list[dict[str, Any]], task: dict[str, Any]) -> dict[str, Any]:
    """Facts about one task from its event log."""
    errors: Counter[str] = Counter()
    samples: list[str] = []
    files: set[str] = set()
    refused = 0
    for e in events:
        data = e.get("data") or {}
        if e["kind"] == "observation":
            tool = data.get("tool")
            if not data.get("ok"):
                msg = str(data.get("output") or data.get("error") or "")[:160].replace("\n", " ")
                errors[tool or "?"] += 1
                if msg and len(samples) < 6 and msg not in samples:
                    samples.append(f"{tool}: {msg}")
            elif tool in ("write_file", "edit_file"):
                path = (data.get("args") or {}).get("path") or (data.get("data") or {}).get("path")
                if path:
                    files.add(str(path))
        elif e["kind"] in ("finish_refused", "early_finish_refused"):
            refused += 1
    result = task.get("result") or {}
    return {"task": task["id"], "status": task["status"], "agent": task.get("agent_id"),
            "summary": str(result.get("summary") or task.get("error") or "")[:300],
            "verification": str(result.get("verification") or "")[-400:], "tool_errors": dict(errors),
            "error_samples": samples, "files_changed": sorted(files), "finish_refused": refused}


def recovery_brief(attempts: list[dict[str, Any]], problem: str, findings: str = "") -> str:
    """Instructions for the Senior Technical Recovery Agent, built from the facts of the failed attempts."""
    lines = ["RECOVERY TASK. Earlier attempts did not finish this work. Their facts (from AAI's logs, not from the"
             " agents' own summaries):"]
    for a in attempts[-4:]:
        errs = ", ".join(f"{k} x{v}" for k, v in a["tool_errors"].items()) or "none"
        lines.append(f"- Task #{a['task']} ({a['agent']}, {a['status']}): claimed \"{a['summary'][:160]}\"; tool"
                     f" errors {errs}; files changed: {', '.join(a['files_changed'][:8]) or 'NONE'};"
                     f" finish refused {a['finish_refused']}x.")
        for s in [x for x in a["error_samples"] if not _environment(x)][:3]:
            lines.append(f"    error: {s}")
        if a["verification"].strip():
            lines.append(f"    verification: {a['verification'][-200:]}")
    lines.append(f"\nWHAT IS STILL WRONG: {problem}")
    if findings:
        lines.append("PLATFORM FINDINGS (checked by AAI, not by an agent):\n" + findings)
    lines.append(
        "\nHOW TO WORK:\n"
        "1. Start from the CURRENT VERIFICATION OUTPUT that AAI gives you below: fix its FIRST error in the code or"
        " pom.xml. Do not write notes, plans or reports; only source files, tests and build files count as work."
        " The build tools are installed (AAI checks them before this task starts).\n"
        "2. Use a different strategy from the attempts above: if edit_file kept failing, rewrite the whole small file"
        " with write_file; if a file grew too large, split it; if imports failed, read the package layout first;"
        " if the same test kept failing, read the test and the code it calls before changing anything.\n"
        "3. Split the work into small steps. After each step run the tests with run_command and read the output.\n"
        "4. Do not delete, skip or weaken tests, do not remove security checks, and do not mark anything done that"
        " AAI cannot verify: AAI re-runs the tests, starts the application, opens every page and tests every"
        " permission after you finish.\n"
        "5. If it still cannot be done, call finish and name exactly what blocks it (missing package, unclear"
        " requirement, decision needed). Write docs/aai/recovery/NOTES.md at most once, only for that blocker.")
    return "\n".join(lines)
