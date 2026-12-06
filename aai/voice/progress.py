"""Spoken progress updates from real agent execution events.

Every update is derived from a row in ``task_events`` (written by the orchestrator and the agent harness while the
task really runs) or from the task record itself. Nothing is announced that did not happen. The mapping below turns
an event into a short sentence in English or Arabic; ``ProgressThrottle`` keeps announcements meaningful (milestones
always, routine steps at most every N seconds, never the same sentence twice in a row).
"""

from __future__ import annotations

import re
import time
from typing import Any

# tool name pattern -> activity key
TOOL_ACTIVITY: list[tuple[str, str]] = [
    (r"^(search_code|graph_impact|support_search_docs|list_files)$", "searching"),
    (r"^read_file$", "reading_code"),
    (r"^(write_file|edit_file|save_artifact)$", "generating_code"),
    (r"^tfs_", "checking_tfs"),
    (r"^(db_|database)", "checking_database"),
    (r"^(mq_|camel_routes)", "checking_integration"),
    (r"^(deploy_run|deploy_)", "deploying"),
    (r"^(ci_trigger_build|ci_build_status|ci_build_log)$", "compiling"),
    (r"^(browser_|jmeter_run|load_test_run)", "running_tests"),
    (r"^(defect_log|defect_list)$", "investigating_defects"),
    (r"^security_scan$", "security_scan"),
    (r"^approvals_pending$", "waiting_approval"),
    (r"^propose_business_rule$", "analysing_requirements"),
]
COMMAND_ACTIVITY: list[tuple[str, str]] = [
    (r"\b(pytest|playwright|phpunit|jest|mvn\s+test|gradle\s+test|dotnet\s+test|npm\s+(run\s+)?test)\b", "running_tests"),
    (r"\b(mvn|gradle|javac|dotnet\s+build|msbuild|npm\s+run\s+build|cargo\s+build|go\s+build)\b", "compiling"),
]

TEXT = {
    "en": {
        "searching": "{agent} is searching the project information.",
        "reading_code": "{agent} is reading the source code.",
        "generating_code": "{agent} is writing code.",
        "checking_tfs": "{agent} is checking TFS.",
        "checking_database": "{agent} is checking the database.",
        "checking_integration": "{agent} is checking the integrations.",
        "deploying": "{agent} is deploying the application.",
        "compiling": "{agent} is compiling the application.",
        "running_tests": "{agent} is running the automated tests.",
        "investigating_defects": "{agent} is investigating defects.",
        "security_scan": "{agent} is running the security scan.",
        "waiting_approval": "{agent} is checking pending approvals.",
        "analysing_requirements": "{agent} is analysing the requirements.",
        "started": "{agent} has started task {task}: {title}.",
        "verification": "{agent} ran {n} verification command(s): {ok} passed and {bad} failed.",
        "strategy_change": "{agent} is changing its approach after repeated attempts.",
        "llm_error": "{agent} could not reach the local language model: {error}",
        "retry_scheduled": "Task {task} failed and will be retried automatically.",
        "recovered": "Task {task} was recovered after a restart and continues.",
        "succeeded": "Task {task}, {title}, is complete and verified. {summary}",
        "succeeded_unverified": "Task {task}, {title}, finished. {summary} No verification command was configured.",
        "failed": "Task {task}, {title}, failed. {error}",
        "cancelled": "Task {task} was cancelled.",
        "paused": "Task {task} is paused.",
        "waiting_approval_task": "Task {task} is waiting for approval by an authorised person.",
        "blocked": "Task {task} is blocked: {error}",
        "approved": "Task {task} was approved and will start.",
        "rejected": "Task {task} was rejected by the approver.",
        "queued": "Task {task} is queued and will start when a worker is free.",
    },
    "ar": {
        "searching": "{agent} يبحث في معلومات المشروع.",
        "reading_code": "{agent} يقرأ الشيفرة المصدرية.",
        "generating_code": "{agent} يكتب الشيفرة.",
        "checking_tfs": "{agent} يتحقق من TFS.",
        "checking_database": "{agent} يتحقق من قاعدة البيانات.",
        "checking_integration": "{agent} يتحقق من التكاملات.",
        "deploying": "{agent} ينشر التطبيق.",
        "compiling": "{agent} يبني التطبيق.",
        "running_tests": "{agent} يشغّل الاختبارات الآلية.",
        "investigating_defects": "{agent} يحقق في العيوب.",
        "security_scan": "{agent} يجري الفحص الأمني.",
        "waiting_approval": "{agent} يتحقق من الموافقات المعلقة.",
        "analysing_requirements": "{agent} يحلل المتطلبات.",
        "started": "بدأ {agent} المهمة {task}: {title}.",
        "verification": "نفّذ {agent} {n} أمر تحقق: نجح {ok} وفشل {bad}.",
        "strategy_change": "{agent} يغيّر طريقته بعد محاولات متكررة.",
        "llm_error": "تعذر على {agent} الوصول إلى النموذج المحلي: {error}",
        "retry_scheduled": "فشلت المهمة {task} وستُعاد تلقائياً.",
        "recovered": "استؤنفت المهمة {task} بعد إعادة التشغيل.",
        "succeeded": "اكتملت المهمة {task}، {title}، وتم التحقق منها. {summary}",
        "succeeded_unverified": "انتهت المهمة {task}، {title}. {summary} لم يُضبط أمر تحقق.",
        "failed": "فشلت المهمة {task}، {title}. {error}",
        "cancelled": "أُلغيت المهمة {task}.",
        "paused": "المهمة {task} متوقفة مؤقتاً.",
        "waiting_approval_task": "المهمة {task} بانتظار موافقة شخص مخول.",
        "blocked": "المهمة {task} معطلة: {error}",
        "approved": "تمت الموافقة على المهمة {task} وستبدأ.",
        "rejected": "رفض المعتمد المهمة {task}.",
        "queued": "المهمة {task} في قائمة الانتظار وستبدأ عند توفر عامل.",
    },
}
MILESTONES = {"started", "verification", "succeeded", "succeeded_unverified", "failed", "cancelled", "paused",
              "blocked", "approved", "rejected", "retry_scheduled", "recovered", "llm_error",
              "waiting_approval_task"}
TERMINAL = {"succeeded", "failed", "cancelled", "blocked", "rejected"}


def _short(text: Any, n: int = 220) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "…"


def activity_for(event: dict[str, Any]) -> str | None:
    """Activity key for an ``action`` event, from the tool (and the command line for run_command)."""
    data = event.get("data") or {}
    tool = str(data.get("tool") or "")
    if tool == "run_command":
        args = data.get("args") or {}
        argv = args.get("argv") or args.get("command") or ""
        cmd = " ".join(argv) if isinstance(argv, list) else str(argv)
        for rx, key in COMMAND_ACTIVITY:
            if re.search(rx, cmd, re.I):
                return key
        return None
    for rx, key in TOOL_ACTIVITY:
        if re.search(rx, tool):
            return key
    return None


def describe(event: dict[str, Any], task: dict[str, Any], agent_name: str, lang: str) -> tuple[str, str] | None:
    """(key, sentence) for one task event, or None when the event is not worth saying."""
    tx = TEXT["ar" if lang == "ar" else "en"]
    kind = event.get("kind")
    data = event.get("data") or {}
    fmt = {"agent": agent_name, "task": task["id"], "title": _short(task.get("title"), 80), "error": "",
           "summary": ""}
    if kind == "action":
        key = activity_for(event)
        return (key, tx[key].format(**fmt)) if key else None
    if kind == "verification":
        res = data.get("results") or []
        ok = sum(1 for r in res if r.get("ok"))
        return "verification", tx["verification"].format(**fmt, n=len(res), ok=ok, bad=len(res) - ok)
    if kind in ("started", "strategy_change", "retry_scheduled", "recovered", "cancelled", "paused", "approved",
                "rejected"):
        if kind == "started" and data.get("resume"):
            kind = "recovered"
        return kind, tx[kind].format(**fmt)
    if kind == "llm_error":
        return kind, tx[kind].format(**{**fmt, "error": _short(data.get("error"), 160)})
    if kind == "blocked":
        return kind, tx[kind].format(**{**fmt, "error": _short(data.get("reason") or data.get("error"), 160)})
    if kind == "failed":
        return "failed", tx["failed"].format(**{**fmt, "error": _short(data.get("error") or task.get("error"), 200)})
    if kind == "succeeded":
        res = task.get("result") or {}
        key = "succeeded" if res.get("verified") else "succeeded_unverified"
        return key, tx[key].format(**{**fmt, "summary": _short(res.get("summary"), 240)})
    return None


def task_state_sentence(task: dict[str, Any], agent_name: str, lang: str) -> tuple[str, str]:
    """Current state of a task from its record (used right after a task is created or when asked)."""
    tx = TEXT["ar" if lang == "ar" else "en"]
    fmt = {"agent": agent_name, "task": task["id"], "title": _short(task.get("title"), 80),
           "error": _short(task.get("error"), 200), "summary": ""}
    st = task["status"]
    if st == "waiting_approval":
        return "waiting_approval_task", tx["waiting_approval_task"].format(**fmt)
    if st == "succeeded":
        res = task.get("result") or {}
        key = "succeeded" if res.get("verified") else "succeeded_unverified"
        return key, tx[key].format(**{**fmt, "summary": _short(res.get("summary"), 240)})
    if st in ("failed", "cancelled", "paused", "blocked", "queued"):
        return st, tx[st].format(**fmt)
    return "started", tx["started"].format(**fmt)


class ProgressThrottle:
    """Decides which updates are spoken. ``level``: off | milestones | detailed."""

    def __init__(self, level: str = "milestones", min_interval: float = 15.0) -> None:
        self.level, self.min_interval = level, float(min_interval)
        self._last_at = 0.0
        self._last_key: str | None = None

    def allow(self, key: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if self.level == "off" and key not in TERMINAL:
            return False
        if key in MILESTONES:
            ok = True
        else:  # routine activity: only when it changes, and not too often (twice as rarely in milestone mode)
            gap = self.min_interval * (1 if self.level == "detailed" else 2)
            ok = key != self._last_key and now - self._last_at >= gap
        if ok:
            self._last_at, self._last_key = now, key
        return ok
