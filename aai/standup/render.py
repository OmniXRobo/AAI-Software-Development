"""Everyday English and Arabic wording for the stand-up meeting.

The people in the meeting are managers, not programmers: each agent says what was done yesterday, what it is doing
today, which problems there were yesterday and today, and what help it needs from a person. No task numbers, file names,
commands or error texts; those stay in the records, which each statement still refers to.

The text is assembled from facts only. When a fact list is empty the agent says so plainly; it never fills the gap.
"""

from __future__ import annotations

import re
from typing import Any

L = {
    "en": {
        "y_done": "Yesterday I finished {x}.", "t_done": "Today I have already finished {x}.", "p_done": "I finished {x}.",
        "d_none": "I did not finish any work yesterday or today.", "d_none_p": "I did not finish any work in this period.",
        "l_done": "The last work I finished, on {d}, was {x}.",
        "now": "Today I am working on {x}.", "now_none": "I have nothing to work on at the moment.",
        "paused": "My work on {x} is paused.", "ask_wait": "My work on {x} is waiting for a decision by a person.",
        "then": "After that I will work on {x}.", "first": "Today I will start on {x}.",
        "after": "I can start on {x} when {who} has finished.",
        "p_y": "Yesterday: {x}", "p_t": "Today: {x}", "p_none": "I had no problems yesterday or today.",
        "p_none_p": "I had no problems in this period.",
        "solved": "This is solved.", "dropped": "This work is no longer needed.", "unsolved": "This is not solved yet.",
        "h_none": "I do not need any help from you.", "h": "I need your help. {x}",
        "h_retry": "Please decide on the Delivery Pipeline page whether I should try {x} again.",
        "who": "This is for the {x}.", "or": " or ", "and": " and ", "more": "{n} more",
        "files": "I changed {n} files", "files_none": "I did not change any file in this period.",
        "tests": "I tested the work {n} times: {p} times it passed and {f} times it did not.",
        "tests_none": "I did not run any test in this period.",
        "est": "Going by my last {n} pieces of work, one usually takes me {a} to {b} minutes.",
        "est_none": "I have not done enough of this work yet to say how long it will take.",
        "baseline": "This is the first stand-up meeting for this project.",
        "since": "Before that, since our last meeting on {ts}, the team finished {n} other pieces of work.",
        "before": "Before that, the team finished {n} other pieces of work.",
        "period": "It covers the time since our last meeting on {ts}.",
        "open": "Good {part}. This is our {title}. {n} agents have something to tell you: what was done yesterday, what"
                 " happens today, which problems there were and where they need your help. You can ask a question at any"
                 " time.",
        "open_none": "Good morning. No work was done yesterday or today, so there is nothing to tell you.",
        "close": "To sum up: {c} pieces of work are finished and {p} are in progress.",
        "close_help": "We need your help with this: {x}", "close_no_help": "Nobody needs your help at the moment.",
        "close_items": "We noted {a} action items.", "end": "Thank you, this is the end of the meeting.",
        "edge": "{a}, I can start on {t} when you have finished {dep}.",
        "edge_done": "It is finished now, you can start.", "edge_run": "I am working on it now.",
        "edge_fail": "I had a problem with it and could not finish it. A person has to decide whether I try again.",
        "edge_wait": "I have not started it yet.",
        "no_llm": "I can only answer this from the recorded facts and no local model is available for free-form "
                  "questions right now.",
        "c_help": "Needs your help", "c_wait": "Waiting for {x}", "c_work": "Working on {x}", "c_done": "Finished {n} pieces of work",
        "c_next": "Next: {x}",
    },
    "ar": {
        "y_done": "أنجزت بالأمس {x}.", "t_done": "أنجزت اليوم حتى الآن {x}.", "p_done": "أنجزت {x}.",
        "d_none": "لم أنجز أي عمل بالأمس أو اليوم.", "d_none_p": "لم أنجز أي عمل في هذه الفترة.",
        "l_done": "آخر عمل أنجزته كان {x} بتاريخ {d}.",
        "now": "أعمل اليوم على {x}.", "now_none": "لا يوجد لدي عمل في الوقت الحالي.",
        "paused": "عملي على {x} متوقف مؤقتاً.", "ask_wait": "عملي على {x} ينتظر قراراً من أحد المسؤولين.",
        "then": "وبعد ذلك سأعمل على {x}.", "first": "سأبدأ اليوم العمل على {x}.",
        "after": "يمكنني أن أبدأ العمل على {x} عندما ينتهي {who} من عمله.",
        "p_y": "بالأمس: {x}", "p_t": "اليوم: {x}", "p_none": "لم أواجه أي مشكلة بالأمس أو اليوم.",
        "p_none_p": "لم أواجه أي مشكلة في هذه الفترة.",
        "solved": "تم حل هذه المشكلة.", "dropped": "لم يعد هذا العمل مطلوباً.", "unsolved": "لم تُحل هذه المشكلة بعد.",
        "h_none": "لا أحتاج إلى أي مساعدة منكم.", "h": "أحتاج إلى مساعدتكم. {x}",
        "h_retry": "يرجى أن تقرروا في صفحة مسار التسليم هل أحاول {x} مرة أخرى.",
        "who": "هذا موجه إلى {x}.", "or": " أو ", "and": " و", "more": "{n} أعمال أخرى",
        "files": "عدّلت {n} من الملفات", "files_none": "لم أعدّل أي ملف في هذه الفترة.",
        "tests": "اختبرت العمل {n} مرات: نجح {p} مرات ولم ينجح {f} مرات.",
        "tests_none": "لم أُجرِ أي اختبار في هذه الفترة.",
        "est": "بناءً على آخر {n} أعمال أنجزتها، يستغرق العمل الواحد عادةً من {a} إلى {b} دقيقة.",
        "est_none": "لم أنجز بعد ما يكفي من هذا العمل لأقول كم سيستغرق.",
        "baseline": "هذا أول اجتماع لهذا المشروع.",
        "since": "وقبل ذلك، منذ اجتماعنا السابق في {ts}، أنجز الفريق {n} أعمال أخرى.",
        "before": "وقبل ذلك أنجز الفريق {n} أعمال أخرى.",
        "period": "يغطي هذا الاجتماع الفترة منذ اجتماعنا السابق في {ts}.",
        "open": "صباح الخير. هذا {title}. لدى {n} من الوكلاء ما يخبرونكم به: ما أُنجز بالأمس، وما يجري اليوم، والمشكلات"
                 " التي واجهوها، وما يحتاجون فيه إلى مساعدتكم. يمكنكم طرح سؤال في أي وقت.",
        "open_none": "صباح الخير. لم يُنجز أي عمل بالأمس أو اليوم، لذلك لا يوجد ما نخبركم به.",
        "close": "الخلاصة: الأعمال المنجزة {c} والأعمال الجارية {p}.",
        "close_help": "نحتاج إلى مساعدتكم في ما يلي: {x}", "close_no_help": "لا يحتاج أحد إلى مساعدتكم في الوقت الحالي.",
        "close_items": "سجّلنا {a} من بنود العمل.", "end": "شكراً لكم، انتهى الاجتماع.",
        "edge": "{a}، يمكنني أن أبدأ العمل على {t} عندما تنتهي من {dep}.",
        "edge_done": "انتهيت منه الآن، يمكنك أن تبدأ.", "edge_run": "أعمل عليه الآن.",
        "edge_fail": "واجهت مشكلة فيه ولم أستطع إكماله. على أحد المسؤولين أن يقرر هل أحاول مرة أخرى.",
        "edge_wait": "لم أبدأ العمل عليه بعد.",
        "no_llm": "يمكنني الإجابة فقط من الحقائق المسجلة، ولا يتوفر حالياً نموذج محلي للأسئلة الحرة.",
        "c_help": "يحتاج إلى مساعدتكم", "c_wait": "ينتظر {x}", "c_work": "يعمل على {x}", "c_done": "الأعمال المنجزة: {n}",
        "c_next": "التالي: {x}",
    },
}

# The statements of a turn, as headings on the screen and in the minutes.
TOPICS = {
    "opening": ("Opening", "الافتتاح"), "completed": ("Done yesterday and today", "ما أُنجز بالأمس واليوم"),
    "current": ("Today", "عمل اليوم"), "problems": ("Problems", "المشكلات"),
    "help": ("Help needed from you", "المساعدة المطلوبة منكم"), "dependency": ("Between colleagues", "بين الزملاء"),
    "closing": ("Summary", "الخلاصة"), "question": ("Question", "سؤال"), "answer": ("Answer", "إجابة"),
    "instruction": ("Instruction", "تعليمات"), "skip": ("Skipped", "تم التخطي"),
}

# What the stages of the delivery pipeline produce, in words that need no technical knowledge.
WORK = {
    "requirements": ("the list of what the system must do", "قائمة ما يجب أن يقوم به النظام"),
    "user_stories": ("the breakdown of the system into small deliverable parts", "تقسيم النظام إلى أجزاء صغيرة قابلة للتسليم"),
    "test_design": ("the list of checks for the finished system", "قائمة الفحوصات للنظام بعد اكتماله"),
    "ui_ux": ("the design of the screens", "تصميم الشاشات"),
    "development": ("building the application", "بناء التطبيق"),
    "verify_app": ("checking that the application really works", "التأكد من أن التطبيق يعمل فعلاً"),
    "code_review": ("the quality check of the application", "فحص جودة التطبيق"),
    "security_scan": ("the security check", "الفحص الأمني"),
    "deploy_test": ("installing the application on the test server", "تثبيت التطبيق على خادم الاختبار"),
    "system_test": ("testing the complete application", "اختبار التطبيق كاملاً"),
    "performance": ("the speed check of the application", "فحص سرعة التطبيق"),
    "user_manual": ("the user manual", "دليل المستخدم"),
    "publish_manual": ("publishing the user manual", "نشر دليل المستخدم"),
    "deploy_production": ("the release to the real users", "إطلاق التطبيق للمستخدمين"),
    "support_handover": ("the guide for the support team", "دليل فريق الدعم"),
    "tfs_stories": ("copying the plan to TFS / Azure DevOps", "نقل الخطة إلى TFS / Azure DevOps"),
    "tfs_tests": ("copying the checks to TFS / Azure DevOps", "نقل الفحوصات إلى TFS / Azure DevOps"),
    "tfs_test_plan": ("creating the test plan in TFS / Azure DevOps", "إنشاء خطة الاختبار في TFS / Azure DevOps"),
}
# What a person is asked to do, by the stage that waits for it.
ASK = {
    "approve_requirements": ("Please read the list of what the system must do, and approve it or say what to change.",
                             "يرجى قراءة قائمة ما يجب أن يقوم به النظام، ثم اعتمادها أو ذكر ما يجب تغييره."),
    "approve_stories": ("Please read the planned parts of the system, and approve them or say what to change.",
                        "يرجى قراءة الأجزاء المخطط لها من النظام، ثم اعتمادها أو ذكر ما يجب تغييره."),
    "approve_tests": ("Please look at the planned checks, and approve them or say what is missing.",
                      "يرجى الاطلاع على الفحوصات المخطط لها، ثم اعتمادها أو ذكر ما ينقصها."),
    "approve_design": ("Please look at the screen designs, and approve them or say what to change.",
                       "يرجى الاطلاع على تصاميم الشاشات، ثم اعتمادها أو ذكر ما يجب تغييره."),
    "technology": ("Please choose the technology the application is built with.", "يرجى اختيار التقنية التي يُبنى بها التطبيق."),
    "approve_test_deploy": ("Please decide whether the application may be installed on the test server.",
                            "يرجى أن تقرروا هل يمكن تثبيت التطبيق على خادم الاختبار."),
    "manual_testing": ("Please try the application yourself and confirm that it works.",
                       "يرجى تجربة التطبيق بأنفسكم وتأكيد أنه يعمل."),
    "po_acceptance": ("Please look at the finished application and accept it, or say what to change.",
                      "يرجى الاطلاع على التطبيق المكتمل وقبوله، أو ذكر ما يجب تغييره."),
    "approve_production": ("Please decide whether the application may be released to the real users.",
                           "يرجى أن تقرروا هل يمكن إطلاق التطبيق للمستخدمين."),
}
ROLES_AR = {"administrator": "مدير النظام", "project_manager": "مدير المشروع", "product_owner": "مالك المنتج",
            "business_analyst": "محلل الأعمال", "technical_lead": "القائد التقني", "developer": "المطور",
            "qa_lead": "مسؤول الجودة", "tester": "المختبر", "release_manager": "مدير الإصدارات",
            "security_officer": "مسؤول الأمن", "integration_engineer": "مهندس التكامل", "ui_designer": "مصمم الواجهات"}

# What went wrong, by the recorded reason. The first match counts; the last entry matches everything.
CAUSES: list[tuple[str, str, str]] = [
    (r"repeated the same action|without progress", "I went round in circles on {x} and stopped",
     "كنت أدور في حلقة مفرغة أثناء العمل على {x} فتوقفت"),
    (r"model.{0,40}(?:unavailable|time|not answer|fail)|llm|connection refused|ollama|did not answer",
     "the AI model on this computer did not answer while I worked on {x}",
     "لم يستجب نموذج الذكاء الاصطناعي على هذا الجهاز أثناء عملي على {x}"),
    (r"not found on (?:this|the) (?:pc|computer)|executable not found|toolchain|java_home|build tool|not installed",
     "a program that I need for {x} is missing on this computer", "ينقص هذا الجهاز برنامج أحتاج إليه من أجل {x}"),
    (r"offline mode|could not resolve depend|dependenc", "a component that I need for {x} is missing on this computer",
     "ينقص هذا الجهاز مكوّن أحتاج إليه من أجل {x}"),
    (r"data-testid|mock-?up|screen|design", "my screen design for {x} did not pass our own quality check",
     "لم يجتز تصميم الشاشات في {x} فحص الجودة الداخلي"),
    (r"tfs|vs40\d{4}|tf\d{5,6}|azure devops|work item", "TFS / Azure DevOps did not accept what I sent for {x}",
     "لم يقبل نظام TFS / Azure DevOps ما أرسلته من أجل {x}"),
    (r"file not found|no such file|does not exist", "I looked for a part of the application that is not there while I worked on {x}",
     "بحثت عن جزء غير موجود من التطبيق أثناء عملي على {x}"),
    (r"blocked by policy|not allowed|refused|policy", "I tried something in {x} that I am not allowed to do, and it was stopped",
     "حاولت في {x} القيام بشيء غير مسموح لي به فتم إيقافه"),
    (r"steps|too many|budget|limit", "{x} was too big to finish in one go", "كان العمل على {x} أكبر من أن يكتمل دفعة واحدة"),
    (r"verif|test|build|compil|exit code|assert", "the result of {x} did not pass our checks",
     "لم تجتز نتيجة {x} فحوصاتنا"),
    (r"depend", "{x} needs other work that did not succeed", "يحتاج {x} إلى عمل آخر لم ينجح"),
    (r"", "I could not finish {x}", "لم أستطع إكمال {x}"),
]
CAUSES_RX = [(re.compile(rx, re.I), en, ar) for rx, en, ar in CAUSES]

# English singular forms for counts of one ("1 agent has", not "1 agents have").
EN_SINGULAR = [(re.compile(r"\b1 agents have\b"), "1 agent has"),
               (re.compile(r"\b1 pieces of work are\b"), "1 piece of work is"),
               (re.compile(r"\b1 are in progress\b"), "1 is in progress"),
               (re.compile(r"\b1 (other )?pieces of work\b"), r"1 \1piece of work"),
               (re.compile(r"\b1 (times|files|minutes)\b"), lambda m: "1 " + m.group(1)[:-1]),
               (re.compile(r"\b1 action items\b"), "1 action item")]


def t(lang: str, key: str, **kw: Any) -> str:
    texts = L.get(lang, L["en"])
    text = texts[key].format(**kw)
    if lang not in L or lang == "en":
        for rx, rep in EN_SINGULAR:
            text = rx.sub(rep, text)
    return text


def topic(lang: str, key: str) -> str:
    return TOPICS.get(key, (key, key))[lang == "ar"]


def _join(items: list[str], lang: str, word: str = "and") -> str:
    if len(items) < 2:
        return "".join(items)
    return ("، " if lang == "ar" else ", ").join(items[:-1]) + t(lang, word) + items[-1]


def _stages() -> dict[str, str]:
    """Stage title -> stage key, for every pipeline template."""
    from ..pipeline.engine import TEMPLATES
    return {s["title"]: s["key"] for stages in TEMPLATES.values() for s in stages}


def _quoted(text: str, lang: str) -> str:
    return f"«{text}»" if lang == "ar" else f"“{text}”"


def split_title(title: str) -> tuple[str, str]:
    """(stage key or '', the part of it or the task's own words) of a task title."""
    text = re.sub(r"^\[[^\]]*\]\s*", "", str(title)).strip()
    text = re.sub(r"^RECOVERY:\s*", "", text)
    stage, _, focus = text.partition(" — ")
    key = _stages().get(stage.strip(), "")
    if not key:
        focus = text
    return key, re.sub(r"^[A-Z]{1,4}[-_ ]?\d+(?:\.\d+)*[:.]?\s+", "", focus).strip()


def work(titles: list[str], lang: str) -> str:
    """The work behind task titles: 'building “Book a trip” and “Approve a trip”, and the user manual'."""
    ar = lang == "ar"
    stages: dict[str, list[str]] = {}
    for title in titles:
        key, focus = split_title(title)
        parts = stages.setdefault(key, [])
        if focus and focus not in parts:
            parts.append(focus)
    out: list[str] = []
    for key, parts in stages.items():
        named = [_quoted(p, lang) for p in parts[:3]]
        if len(parts) > 3:
            named.append(t(lang, "more", n=len(parts) - 3))
        if not key:
            out += named
        else:
            name = WORK.get(key, (key.replace("_", " "),) * 2)[ar]
            out.append(name + (f" ({_join(named, lang)})" if named else ""))
    return _join(out, lang)


def cause(problem: dict[str, Any]) -> int:
    """Which of CAUSES a recorded problem is."""
    if problem["kind"] == "tool_blocked":
        text = "blocked by policy"
    elif problem["kind"] == "verification_failed":
        text = "verification"
    elif problem["kind"] == "llm_error":
        text = "llm"
    else:
        text = str(problem.get("detail") or "")
    return next(i for i, (rx, _, _) in enumerate(CAUSES_RX) if rx.search(text))


def _problem_text(i: int, titles: list[str], lang: str) -> str:
    text = CAUSES_RX[i][2 if lang == "ar" else 1].format(x=work(titles, lang))
    return text + "."


def _subject(w: dict[str, Any]) -> str:
    """What a blocker is about: the title of its stage or task, taken from its own description."""
    text = str(w.get("description") or "")
    for rx in (r"(?:stage|Task #\d+|CR-\d+) '(.+?)'(?= is| waits|:)", r"(?:answer|sign-off): (.+)\.$"):
        m = re.search(rx, text)
        if m:
            return m.group(1)
    return ""


def roles(names: str, lang: str) -> str:
    out = [ROLES_AR.get(r, r.replace("_", " ")) if lang == "ar" else r.replace("_", " ") for r in str(names).split(",") if r]
    return _join(out, lang, "or")


def help_line(w: dict[str, Any], lang: str) -> str:
    """What a person has to do about an open blocker, in one or two sentences ('' when no person is needed)."""
    if w["waiting_on_type"] == "agent":
        return ""
    ar = lang == "ar"
    subject = _subject(w)
    key = _stages().get(subject, "")
    kind = w.get("kind") or ""
    if key in ASK and kind in ("approval", "decision", "sign_off", ""):
        text = ASK[key][ar]
    elif kind == "approval":
        x = work([subject], lang) if subject else ""
        text = (f"يرجى مراجعة {x or 'العمل المنتظر'} في صفحة الموافقات ثم الموافقة أو الرفض." if ar else
                f"Please look at {x or 'the waiting work'} on the Approvals page and approve or reject it.")
    elif kind == "decision":
        text = (f"يرجى الإجابة عن هذا السؤال في صفحة مسار التسليم: {subject}." if ar else
                f"Please answer this question on the Delivery Pipeline page: {subject}.")
    elif kind == "sign_off":
        text = f"يرجى تأكيد {_quoted(subject, lang)}." if ar else f"Please confirm {_quoted(subject, lang)}."
    elif kind in ("infrastructure", "needs_attention", "failed_dependency"):
        i = cause({"kind": "", "detail": str(w.get("description") or "").split("': ", 1)[-1]})
        said = _problem_text(i, [subject] if subject else [], lang)
        text = said[0].upper() + said[1:] + (
            " يرجى فتح صفحة مسار التسليم ثم اختيار المحاولة مرة أخرى أو التخطي." if ar else
            " Please open the Delivery Pipeline page and choose to try again or to skip it.")
    elif kind == "llm":
        text = ("نموذج الذكاء الاصطناعي على هذا الجهاز لا يستجيب. يرجى تشغيله." if ar else
                "The AI model on this computer does not answer. Please start it.")
    else:  # written by a person
        text = f"{w.get('description') or ''} {w.get('required_action') or ''}".strip()
    if w["waiting_on_type"] == "role" and w.get("waiting_on"):
        text += " " + t(lang, "who", x=roles(w["waiting_on"], lang))
    elif w["waiting_on_type"] == "user" and w.get("waiting_on"):
        text += " " + t(lang, "who", x=str(w["waiting_on"]))
    return text


def help_lines(f: dict[str, Any], lang: str) -> list[str]:
    lines = [x for x in (help_line(w, lang) for w in f["waiting"]) if x]
    known = {w.get("task_id") for w in f["waiting"]}
    # The last word on a piece of work: it failed, and nothing else asks a person about it.
    lost = [p["title"] for p in f["problems"] if p["kind"] == "task_failed" and p.get("state", "open") == "open"
            and p["task_id"] not in known]
    if lost and not lines:
        lines.append(t(lang, "h_retry", x=work(lost, lang)))
    return list(dict.fromkeys(lines))


def _is_today(f: dict[str, Any], ts: str | None) -> bool:
    today = (f.get("period") or {}).get("today")
    return bool(today and ts and ts >= today)


def _by_day(f: dict[str, Any]) -> bool:
    return bool((f.get("period") or {}).get("today"))


def _problems(f: dict[str, Any], lang: str) -> list[str]:
    """One sentence per day, cause and outcome; a task's repeated failure is one problem."""
    groups: dict[tuple[bool, int, str], list[str]] = {}
    seen = set()
    causes_of: dict[int, set[int]] = {}
    for p in f["problems"]:
        causes_of.setdefault(p["task_id"], set()).add(cause(p))
    vague = len(CAUSES_RX) - 1
    for p in f["problems"]:
        i, today = cause(p), _is_today(f, p.get("ts"))
        if (p["task_id"], i, today) in seen or (i == vague and len(causes_of[p["task_id"]]) > 1):
            continue
        seen.add((p["task_id"], i, today))
        fixed = any(x["task_id"] == p["task_id"] for x in f["fixed"]) and p["kind"] == "verification_failed"
        groups.setdefault((today, i, "solved" if fixed else p.get("state", "open")), []).append(p["title"])
    out = []
    for (today, i, state), titles in sorted(groups.items(), key=lambda g: g[0][0]):
        text = _problem_text(i, titles, lang)
        text = t(lang, "p_t" if today else "p_y", x=text) if _by_day(f) else text[0].upper() + text[1:]
        out.append(f"{text} {t(lang, 'unsolved' if state == 'open' else state)}")
    return out


def waits(f: dict[str, Any], lang: str) -> list[str]:
    """What waits for another agent's work."""
    held = {w["task_id"]: w for w in f["waiting"] if w["waiting_on_type"] == "agent"}
    return [t(lang, "after", x=work([n["title"]], lang), who=held[n["task_id"]].get("waiting_on_name")
              or held[n["task_id"]]["waiting_on"]) for n in f["next"] if n["task_id"] in held]


def _current(f: dict[str, Any], lang: str) -> str:
    lines = []
    for status, key in (("running", "now"), ("paused", "paused"), ("waiting_approval", "ask_wait")):
        titles = [c["title"] for c in f["current"] if c["status"] == status]
        if titles:
            lines.append(t(lang, key, x=work(titles, lang)))
    held = {w["task_id"] for w in f["waiting"] if w["waiting_on_type"] == "agent"}
    free = [n["title"] for n in f["next"] if n["task_id"] not in held]
    if free:
        lines.append(t(lang, "then" if lines else "first", x=work(free, lang)))
    lines += waits(f, lang)
    return " ".join(lines) or t(lang, "now_none")


def agent_sections(f: dict[str, Any], lang: str) -> list[tuple[str, str, list[str]]]:
    """(topic, text, evidence refs) for the four stand-up questions: done, today, problems, help needed."""
    days = _by_day(f)
    today = [c["title"] for c in f["completed"] if _is_today(f, c.get("finished_at"))]
    before = [c["title"] for c in f["completed"] if not _is_today(f, c.get("finished_at"))]
    done = " ".join(([t(lang, "y_done" if days else "p_done", x=work(before, lang))] if before else [])
                    + ([t(lang, "t_done", x=work(today, lang))] if today else []))
    last = f.get("last_done")
    problems, needs = _problems(f, lang), help_lines(f, lang)
    refs = lambda rows: list(dict.fromkeys(f"task:{r['task_id']}" for r in rows))[:20]  # noqa: E731
    return [
        ("completed", done or " ".join([t(lang, "d_none" if days else "d_none_p"), *(
            [t(lang, "l_done", d=last["finished_at"][:10], x=work([last["title"]], lang))] if last else [])]),
         refs(f["completed"] or ([last] if last else []))),
        ("current", _current(f, lang), refs(f["current"] + f["next"])),
        ("problems", " ".join(problems) or t(lang, "p_none" if days else "p_none_p"), refs(f["problems"])),
        ("help", t(lang, "h", x=" ".join(needs)) if needs else t(lang, "h_none"),
         [f"blocker:{w['id']}" for w in f["waiting"]]),
    ]


def estimate(f: dict[str, Any], lang: str) -> str:
    est = f.get("estimate")
    if not est or not est["available"]:
        return t(lang, "est_none")
    return t(lang, "est", n=est["samples"], a=round(est["p25_minutes"]), b=round(est["p75_minutes"]))


def tests(f: dict[str, Any], lang: str) -> str:
    n = f["tests_passed"] + f["tests_failed"]
    return t(lang, "tests", n=n, p=f["tests_passed"], f=f["tests_failed"]) if n else t(lang, "tests_none")


def files(f: dict[str, Any], lang: str) -> str:
    """The manager asked for files, so a few are named."""
    names = f["files_changed"]
    if not names:
        return t(lang, "files_none")
    return t(lang, "files", n=len(names)) + ": " + ", ".join(names[:5]) + (" ..." if len(names) > 5 else ".")


def card(f: dict[str, Any], lang: str) -> str:
    """One line under an agent's name."""
    if help_lines(f, lang):
        return t(lang, "c_help")
    if f["current"]:
        return t(lang, "c_work", x=work([f["current"][0]["title"]], lang))
    if f["waiting"]:
        return t(lang, "c_wait", x=f["waiting"][0].get("waiting_on_name") or f["waiting"][0]["waiting_on"])
    if f["completed"]:
        return t(lang, "c_done", n=len(f["completed"]))
    return t(lang, "c_next", x=work([f["next"][0]["title"]], lang)) if f["next"] else ""


def opening(lang: str, kind_label: str, n: int, *, by_day: bool, last: str | None, earlier: int) -> str:
    text = t(lang, "open", part="morning", title=kind_label.lower() if lang == "en" else kind_label, n=n) if n \
        else t(lang, "open_none")
    when = last[:10] if last else ""
    if not by_day:
        return text + " " + (t(lang, "period", ts=when) if when else t(lang, "baseline"))
    if not when:
        text += " " + t(lang, "baseline")
    if earlier:
        text += " " + (t(lang, "since", ts=when, n=earlier) if when else t(lang, "before", n=earlier))
    return text


def closing(lang: str, stats: dict[str, int], needs: list[str]) -> str:
    out = [t(lang, "close", c=stats["completed"], p=stats["in_progress"]),
           t(lang, "close_help", x=" ".join(needs)) if needs else t(lang, "close_no_help")]
    if stats["action_items"]:
        out.append(t(lang, "close_items", a=stats["action_items"]))
    return " ".join([*out, t(lang, "end")])
