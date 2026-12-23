"""Choose a model by the size of the task (``llm.tiers``): small work to a light model, hard work to a strong one.

The rule is fixed and readable; no model decides it, and the reason is recorded on the task. It only chooses when the
administrator has named models for the tier and the agent has no route of its own. The normal route stays behind the
chosen model, so a tier model that is down never stops a task."""

from __future__ import annotations

import re
from typing import Any

# Work whose mistakes are expensive, or that is started because the first model failed.
HARD = {"technical_recovery", "architecture", "solution_architecture", "security_testing", "database_design"}
_FILES = re.compile(r"[\w./-]+\.(?:java|py|php|cs|ts|tsx|js|jsx|sql|html|css|xml|json|ya?ml|kt|go)\b")


def assess(task: dict[str, Any], agent_id: str, state: dict[str, Any] | None = None) -> tuple[str, str]:
    """("light" | "standard" | "strong", why)"""
    text = f"{task.get('title') or ''}\n{task.get('instructions') or ''}"
    files = len(set(_FILES.findall(text)))
    if int((state or {}).get("verify_failures") or 0) >= 2:
        return "strong", "the verification failed twice"
    if int(task.get("attempts") or 1) > 1:
        return "strong", f"attempt {task['attempts']} of this task"
    if agent_id in HARD:
        return "strong", f"{agent_id} work"
    if len(text) > 6000 or files > 6:
        return "strong", f"{len(text)} characters of instructions, {files} files named"
    if len(text) <= 1200 and files <= 2 and len(task.get("verify_commands") or []) <= 1:
        return "light", f"{len(text)} characters of instructions, {files} files named"
    return "standard", f"{len(text)} characters of instructions, {files} files named"
