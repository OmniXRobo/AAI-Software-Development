"""Deterministic English/Arabic wording for stand-up turns.

The text is assembled from facts only. When a fact list is empty the agent says so plainly; it never fills the gap.
"""

from __future__ import annotations

import re
from typing import Any

L = {
    "en": {
        "q1": "Since the last stand-up I completed", "q1_none": "I did not complete any task since the last stand-up.",
        "files": "Files changed", "tests": "Verification runs: {p} passed, {f} failed.", "tfs": "TFS work items",
        "unverified": "(finished without verification commands)",
        "q2": "I am working on", "q2_none": "I have no task in progress.", "last": "last action",
        "q3": "Problems I hit", "q3_none": "I did not hit any problem in this period.",
        "q4": "Fixed", "q4_none": "Nothing was fixed in this period.",
        "q5": "I am waiting for", "q5_none": "I am not waiting for anyone.", "hours": "h",
        "q6": "Next I will work on", "q6_none": "I have no queued task.",
        "est": "Based on {n} past tasks, a task of mine usually takes {a}-{b} minutes.",
        "est_none": "There is not enough history to estimate how long this will take.",
        "baseline": "This is the first stand-up for this project, so I am reporting everything recorded up to now.",
        "since": "Reporting the period since the previous stand-up on {ts} (UTC).",
        "open": "Good {part}. This is the {title}. {n} agents have recorded activity. I will go through each of them; "
                "the manager can interrupt, skip or ask a question at any time.",
        "open_none": "No agent has recorded any activity in this period, so there is nothing to report yet.",
        "close": "Summary: {c} tasks completed, {p} in progress, {b} open blockers, {a} action items. "
                 "End of stand-up.",
        "edge": "{a}, I am waiting for your task #{dep} '{title}' (currently {status}) before I can start task #{t}.",
        "edge_reply": "Understood. Task #{dep} is {status}.",
        "no_llm": "I can only answer this from the recorded facts and no local model is available for free-form "
                  "questions right now.",
    },
    "ar": {
        "q1": "منذ الاجتماع السابق أنجزت", "q1_none": "لم أنجز أي مهمة منذ الاجتماع السابق.",
        "files": "الملفات التي تم تعديلها", "tests": "عمليات التحقق: {p} ناجحة، {f} فاشلة.", "tfs": "عناصر TFS",
        "unverified": "(انتهت بدون أوامر تحقق)",
        "q2": "أعمل حالياً على", "q2_none": "لا توجد لدي مهمة قيد التنفيذ.", "last": "آخر إجراء",
        "q3": "المشكلات التي واجهتها", "q3_none": "لم أواجه أي مشكلة في هذه الفترة.",
        "q4": "ما تم إصلاحه", "q4_none": "لم يتم إصلاح شيء في هذه الفترة.",
        "q5": "أنتظر", "q5_none": "لا أنتظر أحداً.", "hours": "ساعة",
        "q6": "سأعمل بعد ذلك على", "q6_none": "لا توجد لدي مهام في قائمة الانتظار.",
        "est": "بناءً على {n} مهام سابقة، تستغرق مهمتي عادةً من {a} إلى {b} دقيقة.",
        "est_none": "لا يوجد سجل كافٍ لتقدير المدة.",
        "baseline": "هذا أول اجتماع لهذا المشروع، لذلك أعرض كل ما تم تسجيله حتى الآن.",
        "since": "أعرض الفترة منذ الاجتماع السابق بتاريخ {ts} (بالتوقيت العالمي).",
        "open": "صباح الخير. هذا {title}. سجّل {n} من الوكلاء نشاطاً. سأمر على كل منهم، ويمكن للمدير المقاطعة أو "
                "التخطي أو طرح سؤال في أي وقت.",
        "open_none": "لم يسجل أي وكيل نشاطاً في هذه الفترة، لذلك لا يوجد ما يتم عرضه بعد.",
        "close": "الملخص: {c} مهام منجزة، {p} قيد التنفيذ، {b} عوائق مفتوحة، {a} بنود عمل. انتهى الاجتماع.",
        "edge": "{a}، أنتظر مهمتك رقم {dep} '{title}' (حالتها الآن {status}) قبل أن أبدأ المهمة رقم {t}.",
        "edge_reply": "مفهوم. المهمة رقم {dep} حالتها {status}.",
        "no_llm": "يمكنني الإجابة فقط من الحقائق المسجلة، ولا يتوفر حالياً نموذج محلي للأسئلة الحرة.",
    },
}


# English singular forms for counts of one ("1 agent has", not "1 agents have").
EN_SINGULAR = [(re.compile(r"\b1 agents have\b"), "1 agent has"), (re.compile(r"\b1 (past |open )?(task|blocker|file|minute|agent)s\b"), r"1 \1\2"),
               (re.compile(r"\b1 action items\b"), "1 action item")]


def t(lang: str, key: str, **kw: Any) -> str:
    text = L.get(lang, L["en"])[key].format(**kw)
    if lang not in L or lang == "en":
        for rx, rep in EN_SINGULAR:
            text = rx.sub(rep, text)
    return text


def _refs(items: list[dict[str, Any]], fmt) -> str:
    return "; ".join(fmt(i) for i in items)


def agent_sections(f: dict[str, Any], lang: str) -> list[tuple[str, str, list[str]]]:
    """Return (topic, text, evidence refs) for the six stand-up questions."""
    out: list[tuple[str, str, list[str]]] = []
    if f["completed"]:
        lines = [f"{t(lang, 'q1')}: " + _refs(f["completed"], lambda c: f"#{c['task_id']} {c['title']}"
                                             + ("" if c["verified"] else " " + t(lang, "unverified")))]
        if f["files_changed"]:
            lines.append(f"{t(lang, 'files')}: " + ", ".join(f["files_changed"][:8])
                         + (f" (+{len(f['files_changed']) - 8})" if len(f["files_changed"]) > 8 else ""))
        if f["tests"]:
            lines.append(t(lang, "tests", p=f["tests_passed"], f=f["tests_failed"]))
        if f["tfs_items"]:
            lines.append(f"{t(lang, 'tfs')}: " + ", ".join(f"#{i}" for i in f["tfs_items"]))
        out.append(("completed", " ".join(lines), [f"task:{c['task_id']}" for c in f["completed"]]))
    else:
        txt = t(lang, "q1_none")
        if f["files_changed"]:
            txt += f" {t(lang, 'files')}: " + ", ".join(f["files_changed"][:8])
        if f["tests"]:
            txt += " " + t(lang, "tests", p=f["tests_passed"], f=f["tests_failed"])
        out.append(("completed", txt, []))
    if f["current"]:
        out.append(("current", f"{t(lang, 'q2')}: " + _refs(
            f["current"], lambda c: f"#{c['task_id']} {c['title']} ({c['status']}"
                                    + (f", {t(lang, 'last')}: {c['last_action']}" if c["last_action"] else "") + ")"),
                    [f"task:{c['task_id']}" for c in f["current"]]))
    else:
        out.append(("current", t(lang, "q2_none"), []))
    if f["problems"]:
        out.append(("problems", f"{t(lang, 'q3')}: " + _refs(
            f["problems"][:6], lambda p: f"#{p['task_id']} {p['kind']}" + (f": {p['detail']}" if p["detail"] else "")),
                    [f"task:{p['task_id']}" for p in f["problems"][:6]]))
    else:
        out.append(("problems", t(lang, "q3_none"), []))
    if f["fixed"]:
        out.append(("fixed", f"{t(lang, 'q4')}: " + _refs(f["fixed"], lambda x: f"#{x['task_id']} {x['problem']}"
                                                         f" -> {x['evidence']}"),
                    [f"task:{x['task_id']}" for x in f["fixed"]]))
    else:
        out.append(("fixed", t(lang, "q4_none"), []))
    if f["waiting"]:
        out.append(("waiting", f"{t(lang, 'q5')}: " + _refs(
            f["waiting"], lambda w: f"{w.get('waiting_on_name') or w['waiting_on']} - {w['required_action']}"
                                    f" ({w['waiting_hours']}{t(lang, 'hours')})"),
                    [f"blocker:{w['id']}" for w in f["waiting"]]))
    else:
        out.append(("waiting", t(lang, "q5_none"), []))
    if f["next"]:
        txt = f"{t(lang, 'q6')}: " + _refs(f["next"], lambda n: f"#{n['task_id']} {n['title']}") + "."
    else:
        txt = t(lang, "q6_none")
    est = f.get("estimate")
    if est is not None:
        txt += " " + (t(lang, "est", n=est["samples"], a=est["p25_minutes"], b=est["p75_minutes"]) if est["available"]
                      else t(lang, "est_none"))
    out.append(("next", txt, [f"task:{n['task_id']}" for n in f["next"]]))
    return out
