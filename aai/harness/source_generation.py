"""Source-only recovery: preserve checkpoint evidence, avoid generated/stale build output."""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from .development_progress import read_plan

# Source-only mode has no legitimate reason to inspect old compiler/test output.
# Do not delete it; local-build mode can still read it for real verification.
IGNORED_DIRS = {".git", "node_modules", "target", "surefire-reports", "failsafe-reports",
                ".angular", ".gradle", "dist", "coverage", "__pycache__", ".venv",
                ".design_cache_v20", "design_drafts", "design_history"}
DISABLED_TOOLS = {"run_command", "git_diff", "delegate"}
READ_TOOLS = {"read_file", "list_files", "search_code"}

def excluded(rel: str) -> bool:
    parts = [p.casefold() for p in PurePosixPath(rel.replace("\\", "/")).parts]
    # Do not accidentally hide legitimate Java packages named 'target' under src.
    if "src" in parts:
        n = parts.index("src")
        return any(p in IGNORED_DIRS for p in parts[:n])
    return any(p in IGNORED_DIRS for p in parts)

def source_inventory(workspace: Path) -> str:
    """Small source/config inventory, not code or inferred completion."""
    root = Path(workspace).resolve()
    paths = []
    count = 0
    for folder, dirs, files in os.walk(root, followlinks=False):
        current = Path(folder)
        dirs[:] = sorted(d for d in dirs if not excluded((current/d).relative_to(root).as_posix())
                        and not (current/d).is_symlink())
        for file in sorted(files):
            p = current/file
            if p.is_symlink() or not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if excluded(rel) or rel.startswith("docs/aai/") or file.startswith("."):
                continue
            count += 1
            if len(paths) < 60:
                paths.append(rel[:140])
        if count >= 1500:
            break
    items, status = read_plan(root)
    plan = "\n".join(f"{i['status']} {i['id']}: {i['title']}" for i in items)[:1500] if status == "available" else "No valid dev_plan."
    inventory = "\n".join(paths)[:2200] or "(no source files found)"
    return "Existing source/config files (inspect before editing, not proof of completeness):\n" + inventory + "\nSaved plan:\n" + plan

def source_task_text(text: str) -> str:
    """Project the original task into source-only mode; retain requirements and CRs."""
    text = text.replace("Run the build and tests yourself with run_command, read the errors, fix and repeat until everything passes, then call finish.",
                        "Generate and inspect source and test scripts only, then call finish. Build and execution are deferred.")
    text = text.replace("The task only succeeds when these commands pass:", "Deferred build verification commands:")
    text = text.replace("VERIFICATION (run by the harness after finish):", "DEFERRED VERIFICATION (not executed in source-only mode):")
    text = text.replace("FAILURES TO FIX FROM LATER STAGES (most recent last):",
                        "HISTORICAL ISSUES (use only to guide source corrections; do not investigate old build logs):")
    return text

def working_history(state: dict, messages: list, message_type) -> list:
    """Do not modify or delete any persisted old messages. Discard old build context only in the prompt."""
    if not messages:
        return messages
    index = state.get("source_v24_history_start", 1)
    return [message_type("user", source_task_text(messages[0].content)), *messages[max(1,index):]]

def new_session(state: dict, max_steps: int) -> bool:
    if state.get("source_v24_history_start") is not None:
        return False
    state["source_v24_history_start"] = max(1,len(state.get("messages", [])))
    state["source_v24_ceiling"] = int(state.get("step",0)) + max_steps
    state["source_v24_files"] = []
    state["source_v24_no_write"] = 0
    # Reset loop counters only for this deliberate strategy change. Keep checkpoint steps,
    # original history, tool evidence, metrics, project files and task id intact.
    state["action_counts"] = {}
    state["build_attempts"] = {}
    state["consecutive_errors"] = 0
    state["strategy_warnings"] = 0
    return True

def source_saved(state: dict, tool: str, args: dict, result, workspace: Path) -> bool:
    if not result.ok or tool not in ("write_file", "edit_file"):
        return False
    try:
        root = Path(workspace).resolve()
        path = (root / str(args.get("path",""))).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return False
        rel = path.relative_to(root).as_posix()
    except (OSError, ValueError):
        return False
    if not rel or excluded(rel) or rel.startswith("docs/aai/"):
        return False
    files = state.setdefault("source_v24_files", [])
    rel = rel[:250]
    if rel in files:
        files.remove(rel)
        files.append(rel)
    elif len(files)<500:
        files.append(rel)
    state["source_v24_no_write"] = 0
    return True
