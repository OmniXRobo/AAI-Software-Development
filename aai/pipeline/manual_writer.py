"""The user manual and the support runbook, written by AAI from the delivered application (fix v30).

Found on the intranet PC (#88, "Write the user manual"): the model wrote an English manual, then sent its own
shortened history ("[955 chars; read the saved file if needed]") as the Arabic manual three times, looped on
list_files for a folder that does not exist, and on its second attempt wrote docs/aai/user_manual.md, which on
Windows is USER_MANUAL.md: the 151-line manual became 40 lines about one screen. Both versions described things the
application does not have ("maximum 10 trips", a "Number of Seats" field, archiving and rescheduling).

Now AAI writes both manuals itself, with no model: one section per approved screen (anchor = the screen's
data-help-id) from what the application really has - the screen's name in each language, its fields (labels,
required, filled by the application), its buttons (Save, View, Edit, Delete, Approve, Reject), the search and
status filter, the business rules' own messages, the screen's messages, and the roles allowed to use it (from
docs/aai/access_matrix.json). A screen that is not built says so. The screenshots are the ones the app
verification took. Then sections for the home page and language switch, common tasks, roles and permissions, and
questions and answers. The production support runbook is written the same way from the workspace.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from ..harness.app_words import ARABIC, Words, readable

TYPE_EN = {"String": "text", "Long": "a whole number", "Integer": "a whole number", "BigDecimal": "a number",
           "Boolean": "yes or no (a tick box)", "LocalDate": "a date", "LocalDateTime": "a date and time"}
TYPE_AR = {"String": "نص", "Long": "رقم صحيح", "Integer": "رقم صحيح", "BigDecimal": "رقم",
           "Boolean": "نعم أو لا (مربع اختيار)", "LocalDate": "تاريخ", "LocalDateTime": "تاريخ ووقت"}
ROLE_AR = {"admin": "مسؤول النظام", "user": "المستخدم"}


def applies(ws: Path) -> bool:
    from ..harness import java_app
    try:
        return java_app.applies(Path(ws)) and (Path(ws) / "docs/aai/mockups").is_dir()
    except OSError:
        return False


def _load(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _role_name(role: str, words: Words, lang: str) -> str:
    en = readable(role)
    if lang == "en":
        return en
    return ROLE_AR.get(role) or words.ar(en) or en


def _matrix(ws: Path) -> list[dict[str, Any]]:
    m = _load(ws / "docs/aai/access_matrix.json", [])
    return [r for r in m if isinstance(r, dict)] if isinstance(m, list) else []


def _roles_for(matrix: list[dict[str, Any]], method: str, path: str) -> list[str]:
    r = next((x for x in matrix if x.get("method") == method and x.get("path") == path), None)
    return [str(x) for x in (r or {}).get("roles") or []]


def _rules(ws: Path, entity: str) -> list[str]:
    """The messages of the entity's business rules (the AAI:RULES blocks of its services)."""
    out: list[str] = []
    root = ws / "src/main/java"
    for f in sorted(root.rglob("*Service.java")) if root.is_dir() else []:
        text = f.read_text(encoding="utf-8", errors="replace")
        if not re.search(rf"import [\w.]+\.model\.{re.escape(entity)};", text) or "AAI:RULES" not in text:
            continue
        block = text[text.find("AAI:RULES"):text.rfind("AAI:RULES")]
        for msg in re.findall(r'problems\.add\("((?:[^"\\]|\\.){3,200})"\)', block):
            msg = msg.replace('\\"', '"')
            if msg not in out:
                out.append(msg)
    return out[:12]


def _purpose(ws: Path, sid: str) -> str:
    """The screen's description in the requirements ({"id": "<screen>", "description": "..."}), if any."""
    for rel in ("docs/aai/REQUIREMENTS.md", "docs/aai/UI_UX_DESIGN.md"):
        try:
            text = (ws / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        m = re.search(r'"id"\s*:\s*"' + re.escape(sid) + r'"[^{}]{0,400}?"description"\s*:\s*"([^"]{10,300})"', text)
        if m and not ARABIC.search(m.group(1)):
            return m.group(1).strip()
    return ""


def _stories(ws: Path, items: list[str]) -> list[dict[str, Any]]:
    plan = {str(i.get("id")): i for i in _load(ws / "docs/aai/dev_plan.json", []) if isinstance(i, dict)}
    stories = {str(s.get("id")): s for s in _load(ws / "docs/aai/user_stories.json", []) if isinstance(s, dict)}
    out = []
    for it in items:
        for sid in (plan.get(it) or {}).get("stories") or []:
            s = stories.get(str(sid))
            if s and s not in out and str(s.get("title") or "").strip():
                out.append(s)
    return out[:4]


def screenshots(ws: Path, ids: list[str]) -> dict[str, str]:
    """The verification's screenshot of each screen, copied to docs/aai/screenshots/<id>.png (kept when there)."""
    src = ws / "docs/aai/evidence/screenshots"
    dst = ws / "docs/aai/screenshots"
    out: dict[str, str] = {}
    for sid in ids:
        target = dst / f"{sid}.png"
        shot = src / ("_.png" if sid == "home" else "_screens_" + re.sub(r"[^a-z0-9]+", "_", sid) + "_html.png")
        if not target.is_file() and shot.is_file():
            dst.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(shot, target)
        if target.is_file():
            out[sid] = f"screenshots/{sid}.png"
    return out


T = {
    "en": {
        "title": "{app}: user manual",
        "intro": "This manual explains every screen of {app}: what it is for, its fields and buttons, the rules it"
                 " checks and the messages it shows. Press F1 on a screen to open its part of the manual.",
        "home": "Home, signing in and language",
        "home_text": ["Sign in with your user name and password. The home page lists every screen; the menu on the"
                      " side shows the same screens on every page.",
                      "A screen marked \"Not built yet\" is not available in this version.",
                      "The switch \"English / العربية\" at the top changes the language of every screen. The choice is"
                      " kept for the next visit.",
                      "\"Sign out\" at the top ends your session."],
        "notbuilt": "This screen is not available in this version yet. The menu shows it with the mark \"Not built yet\".",
        "fields": "Fields", "buttons": "Buttons", "rules": "Rules", "messages": "Messages", "who": "Who can use it",
        "steps": "Steps", "search": "Finding a record",
        "req": "required", "derived": "filled in by the application from the approval when the record is saved;"
                                     " you cannot change it on this screen",
        "list_purpose": "The table shows the saved records, newest last.",
        "create_purpose": "Use the form to add a new record.",
        "decide_purpose": "A person allowed to decide approves or rejects each pending record here.",
        "details_purpose": "Enter a record's number to see it.",
        "b_save": "**Save** saves the form as a new record. The form is checked first; a missing or wrong value"
                  " shows a message and nothing is saved.",
        "b_view": "**View** in a row shows that record in the \"Selected record\" panel above the table.",
        "b_edit": "**Edit** fills the form with the record; change it and press **Save changes**.",
        "b_del": "**Delete** removes the record after you confirm.",
        "b_show": "**Show** loads the record with the number you entered.",
        "b_verb": "**{verb}** (on a pending record's row and in the \"Selected record\" panel) {what}.",
        "approve_what": "approves the record: its status becomes Approved",
        "reject_what": "rejects the record: its status becomes Rejected",
        "verb_what": "changes the record's status",
        "search_text": "Type in **Search** to show only the rows that contain the text. **Filter by status** shows only"
                       " the records with that status.",
        "r_required": "These fields must be filled in: {fields}.",
        "r_rule": "The application refuses a record that breaks a business rule and shows the rule's message: {msgs}.",
        "r_pending": "Only a pending record (Draft, New, Pending, Submitted or In review) can be approved or rejected."
                     " A decided record keeps its status.",
        "r_link": "A record is accepted only when its {key} has an approved {approval}: approve it on the"
                  " {approval} screen first.",
        "m_saved": "\"Saved.\" after a record is saved.",
        "m_decided": "\"Status changed to …\" after Approve or Reject.",
        "m_denied": "\"You are not allowed to do this.\" when your role may not do the action.",
        "m_notpending": "\"This record has already been decided; …\" when the record is no longer pending.",
        "m_none": "\"No records yet.\" when the table is empty.",
        "w_create": "Add records: {roles}.", "w_list": "See the records: {roles}.", "w_decide": "{verb}: {roles}.",
        "s_open": "Open **{screen}** from the menu.",
        "s_fill": "Fill in the form{req}.", "s_req": " (the fields marked * are required)",
        "s_save": "Press **Save**. The message \"Saved.\" appears and the record is in the table.",
        "s_pick": "In the table, press **View** on a pending record.",
        "s_decide": "Press **Approve** or **Reject** in the \"Selected record\" panel. The status changes.",
        "tasks": "Common tasks", "roles": "Roles and permissions", "faq": "Questions and answers",
        "task_add": "Add a record on {screen}", "task_decide": "Approve or reject on {screen}",
        "task_link": "Record after approval ({screen})",
        "roles_intro": "What each role may do, as the application checks it:",
        "role_line": "**{role}**: {can}.", "can_create": "add on {s}", "can_list": "see {s}", "can_decide": "{verb} on {s}",
        "nothing": "nothing on the built screens",
        "q_save": "Why is my record not saved?",
        "a_save": "The message under the screen's title says why: a required field is empty, a value is too long, or a"
                  " business rule refuses the record. Correct it and press Save again.",
        "q_denied": "Why do I see \"You are not allowed to do this\"?",
        "a_denied": "Your role may not do that action. See \"Roles and permissions\" above, or ask an administrator.",
        "q_notbuilt": "Why is a screen marked \"Not built yet\"?",
        "a_notbuilt": "It is part of the approved design but is not in this version of the application.",
        "q_lang": "How do I change the language?",
        "a_lang": "Use the switch \"English / العربية\" at the top of any screen.",
        "q_decide": "Who can approve or reject?",
        "a_decide": "{roles}. Only a pending record can be decided.",
        "type": "{t}",
    },
    "ar": {
        "title": "{app}: دليل المستخدم",
        "intro": "يشرح هذا الدليل كل شاشة في {app}: الغرض منها، وحقولها وأزرارها، والقواعد التي تتحقق منها، والرسائل التي"
                 " تعرضها. اضغط F1 في أي شاشة لفتح الجزء الخاص بها من الدليل.",
        "home": "الصفحة الرئيسية وتسجيل الدخول واللغة",
        "home_text": ["سجّل الدخول باسم المستخدم وكلمة المرور. تعرض الصفحة الرئيسية كل الشاشات، وتعرض القائمة الجانبية الشاشات"
                      " نفسها في كل صفحة.",
                      "الشاشة التي تحمل علامة «لم يتم بناؤها بعد» غير متاحة في هذا الإصدار.",
                      "يغيّر المفتاح «English / العربية» في أعلى الصفحة لغة كل الشاشات، ويُحفظ اختيارك للزيارة التالية.",
                      "يُنهي «تسجيل الخروج» في أعلى الصفحة جلستك."],
        "notbuilt": "هذه الشاشة غير متاحة في هذا الإصدار بعد، وتظهر في القائمة بعلامة «لم يتم بناؤها بعد».",
        "fields": "الحقول", "buttons": "الأزرار", "rules": "القواعد", "messages": "الرسائل", "who": "من يمكنه استخدامها",
        "steps": "الخطوات", "search": "البحث عن سجل",
        "req": "مطلوب", "derived": "يملؤه التطبيق من الموافقة عند حفظ السجل، ولا يمكن تغييره في هذه الشاشة",
        "list_purpose": "يعرض الجدول السجلات المحفوظة، والأحدث في آخره.",
        "create_purpose": "استخدم النموذج لإضافة سجل جديد.",
        "decide_purpose": "يعتمد الشخص المخوّل كل سجل قيد الانتظار أو يرفضه هنا.",
        "details_purpose": "أدخل رقم السجل لعرضه.",
        "b_save": "**حفظ** يحفظ النموذج سجلاً جديداً. يُتحقق من النموذج أولاً؛ وإذا كانت قيمة ناقصة أو خاطئة تظهر رسالة"
                  " ولا يُحفظ شيء.",
        "b_view": "**عرض** في أي صف يعرض ذلك السجل في لوحة «السجل المحدد» أعلى الجدول.",
        "b_edit": "**تعديل** يملأ النموذج بالسجل؛ غيّره ثم اضغط **حفظ التعديلات**.",
        "b_del": "**حذف** يحذف السجل بعد التأكيد.",
        "b_show": "**عرض** يحمّل السجل بالرقم الذي أدخلته.",
        "b_verb": "**{verb}** (في صف السجل قيد الانتظار وفي لوحة «السجل المحدد») {what}.",
        "approve_what": "يعتمد السجل فتصبح حالته «معتمد»",
        "reject_what": "يرفض السجل فتصبح حالته «مرفوض»",
        "verb_what": "يغيّر حالة السجل",
        "search_text": "اكتب في **بحث** لعرض الصفوف التي تحتوي النص فقط. ويعرض **تصفية حسب الحالة** السجلات التي لها تلك"
                       " الحالة فقط.",
        "r_required": "يجب تعبئة هذه الحقول: {fields}.",
        "r_rule": "يرفض التطبيق السجل الذي يخالف قاعدة عمل ويعرض رسالة القاعدة كما هي في التطبيق: {msgs}.",
        "r_pending": "لا يمكن اعتماد أو رفض إلا سجل قيد الانتظار (مسودة، جديد، قيد الانتظار، مقدم، قيد المراجعة)."
                     " يحتفظ السجل الذي بُتّ فيه بحالته.",
        "r_link": "لا يُقبل السجل إلا إذا كان لـ«{key}» موافقة معتمدة في «{approval}»: اعتمدها في شاشة «{approval}» أولاً.",
        "m_saved": "«تم الحفظ.» بعد حفظ السجل.",
        "m_decided": "«تم تغيير الحالة إلى …» بعد الاعتماد أو الرفض.",
        "m_denied": "«ليس لديك صلاحية لهذا الإجراء.» عندما لا يسمح دورك بالإجراء.",
        "m_notpending": "«تم البت في هذا السجل من قبل؛ …» عندما لا يعود السجل قيد الانتظار.",
        "m_none": "«لا توجد سجلات بعد.» عندما يكون الجدول فارغاً.",
        "w_create": "إضافة السجلات: {roles}.", "w_list": "عرض السجلات: {roles}.", "w_decide": "{verb}: {roles}.",
        "s_open": "افتح **{screen}** من القائمة.",
        "s_fill": "املأ النموذج{req}.", "s_req": " (الحقول المعلّمة بـ * مطلوبة)",
        "s_save": "اضغط **حفظ**. تظهر رسالة «تم الحفظ.» ويظهر السجل في الجدول.",
        "s_pick": "في الجدول، اضغط **عرض** على سجل قيد الانتظار.",
        "s_decide": "اضغط **اعتماد** أو **رفض** في لوحة «السجل المحدد». تتغير الحالة.",
        "tasks": "المهام الشائعة", "roles": "الأدوار والصلاحيات", "faq": "أسئلة وأجوبة",
        "task_add": "إضافة سجل في {screen}", "task_decide": "الاعتماد أو الرفض في {screen}",
        "task_link": "التسجيل بعد الموافقة ({screen})",
        "roles_intro": "ما يمكن لكل دور فعله، كما يتحقق منه التطبيق:",
        "role_line": "**{role}**: {can}.", "can_create": "الإضافة في {s}", "can_list": "عرض {s}",
        "can_decide": "{verb} في {s}", "nothing": "لا شيء في الشاشات المبنية",
        "q_save": "لماذا لم يُحفظ سجلي؟",
        "a_save": "توضح الرسالة أسفل عنوان الشاشة السبب: حقل مطلوب فارغ، أو قيمة أطول من المسموح، أو قاعدة عمل ترفض السجل."
                  " صحّح ذلك واضغط حفظ مرة أخرى.",
        "q_denied": "لماذا تظهر رسالة «ليس لديك صلاحية لهذا الإجراء»؟",
        "a_denied": "دورك لا يسمح بهذا الإجراء. راجع «الأدوار والصلاحيات» أعلاه، أو اطلب ذلك من مسؤول النظام.",
        "q_notbuilt": "لماذا تحمل شاشة علامة «لم يتم بناؤها بعد»؟",
        "a_notbuilt": "هي جزء من التصميم المعتمد لكنها ليست في هذا الإصدار من التطبيق.",
        "q_lang": "كيف أغيّر اللغة؟",
        "a_lang": "استخدم المفتاح «English / العربية» في أعلى أي شاشة.",
        "q_decide": "من يمكنه الاعتماد أو الرفض؟",
        "a_decide": "{roles}. ولا يمكن البت إلا في سجل قيد الانتظار.",
        "type": "{t}",
    },
}


def _join(items: list[str], lang: str) -> str:
    items = [i for i in items if i]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return (", ".join(items[:-1]) + " and " + items[-1]) if lang == "en" else ("، ".join(items[:-1]) + " و" + items[-1])


def build(ws: Path) -> dict[str, str]:
    """{"en": markdown, "ar": markdown} of the delivered application's user manual."""
    from ..harness import java_app, java_ui
    from ..harness.app_words import VERBS
    ws = Path(ws)
    words = Words(ws)
    names = java_ui.app_names(ws)
    screens = java_ui.screens(ws)
    matrix = _matrix(ws)
    every = java_app.roles(ws)
    shots = screenshots(ws, ["home"] + [s["id"] for s in screens])
    by_entity = {s.get("entity"): s for s in screens if s.get("built")}
    out: dict[str, str] = {}
    for lang in ("en", "ar"):
        t = T[lang]
        app = names[lang] if lang == "en" or ARABIC.search(names["ar"]) else names["en"]
        title = (lambda s: s["title"]) if lang == "en" else (lambda s: s.get("title_ar") or s["title"])  # noqa: E731
        label = (lambda f: f["label"]) if lang == "en" else (lambda f: f.get("label_ar") or f["label"])  # noqa: E731
        verb = lambda v: VERBS.get(v, (readable(v), readable(v)))[0 if lang == "en" else 1]  # noqa: E731
        rn = lambda rs: _join([_role_name(r, words, lang) for r in rs], lang)  # noqa: E731
        md = [f"# {t['title'].format(app=app)}", "", t["intro"].format(app=app), "",
              f"## {t['home']} {{#home}}", ""]
        if "home" in shots:
            md += [f"![{app}]({shots['home']})", ""]
        md += [f"- {x}" for x in t["home_text"]] + [""]
        tasks: list[str] = []
        can: dict[str, list[str]] = {r: [] for r in every}
        deciders: list[str] = []
        for s in screens:
            name = title(s)
            md += [f"## {name} {{#{s['id']}}}", ""]
            if not s.get("built"):
                md += [t["notbuilt"], ""]
                continue
            if s["id"] in shots:
                md += [f"![{name}]({shots[s['id']]})", ""]
            if s.get("lifecycle"):  # fix v33: cancel, reschedule, archive, history, statistics, notifications
                from ..harness import java_lifecycle
                md += java_lifecycle.manual(ws, s, lang, name, rn, every)
                for r in every:
                    if r == "admin" and s["lifecycle"] in ("change", "archive"):
                        can.setdefault(r, []).append(t["can_decide"].format(
                            verb=("cancel or reschedule" if s["lifecycle"] == "change" else "archive") if lang == "en"
                            else ("الإلغاء أو إعادة الجدولة" if s["lifecycle"] == "change" else "الأرشفة"), s=name))
                    else:
                        can.setdefault(r, []).append(t["can_list"].format(s=name))
                continue
            ops, verbs, fields = s.get("ops") or [], s.get("verbs") or [], s.get("fields") or []
            purpose = []
            if lang == "en" and (p := _purpose(ws, s["id"])):
                purpose.append(p if p.endswith(".") else p + ".")
            if "list" in ops:
                purpose.append(t["list_purpose"])
            if "create" in ops:
                purpose.append(t["create_purpose"])
            if verbs:
                purpose.append(t["decide_purpose"])
            if "details" in ops and "list" not in ops:
                purpose.append(t["details_purpose"])
            if lang == "en":
                for st in _stories(ws, s.get("items") or []):
                    purpose.append(f"As a {readable(role) if (role := java_app.role_id(st.get('as_a') or '')) else 'user'}:"
                                   f" {str(st['title']).strip().rstrip('.')}.")
            md += [" ".join(purpose), ""]
            if fields and ("create" in ops or "list" in ops):
                md += [f"### {t['fields']}", ""]
                for f in fields:
                    kind = (TYPE_EN if lang == "en" else TYPE_AR).get(f["type"], f["type"])
                    extra = [t["req"]] if f.get("required") and not f.get("derived") else []
                    if f.get("derived"):
                        extra.append(t["derived"])
                    md.append(f"- **{label(f)}**: {kind}" + (f" ({'; '.join(extra)})" if extra else ""))
                md.append("")
            md += [f"### {t['buttons']}", ""]
            if "create" in ops:
                md.append("- " + t["b_save"])
            if "list" in ops:
                md.append("- " + t["b_view"])
            if "update" in ops:
                md.append("- " + t["b_edit"])
            if "delete" in ops:
                md.append("- " + t["b_del"])
            if "details" in ops and "list" not in ops:
                md.append("- " + t["b_show"])
            for v in verbs:
                what = t.get(f"{v}_what") or t["verb_what"]
                md.append("- " + t["b_verb"].format(verb=verb(v), what=what))
            md.append("")
            if "list" in ops:
                md += [f"### {t['search']}", "", t["search_text"], ""]
            rules = []
            req = [label(f) for f in fields if f.get("required") and not f.get("derived")]
            if req and "create" in ops:
                rules.append(t["r_required"].format(fields=_join(req, lang)))
            msgs = _rules(ws, s["entity"])
            if msgs and "create" in ops:
                rules.append(t["r_rule"].format(msgs=_join([f"\"{m}\"" for m in msgs], lang)))
            if verbs:
                rules.append(t["r_pending"])
            link = s.get("link")
            if link:
                a = next((x for x in screens if x.get("entity") == link["approval"]), None)
                kf = next((f for f in fields if f["name"] == link["key"]), {"label": readable(link["key"])})
                rules.append(t["r_link"].format(key=label(kf), approval=title(a) if a else readable(link["approval"])))
            if rules:
                md += [f"### {t['rules']}", ""] + [f"- {r}" for r in rules] + [""]
            msg = ([t["m_saved"]] if "create" in ops else []) + ([t["m_decided"], t["m_notpending"]] if verbs else []) \
                + [t["m_denied"]] + ([t["m_none"]] if "list" in ops else [])
            md += [f"### {t['messages']}", ""] + [f"- {m}" for m in msg] + [""]
            root = s.get("root") or ""
            who = []
            if "create" in ops and (rs := _roles_for(matrix, "POST", root)):
                who.append(t["w_create"].format(roles=rn(rs)))
                for r in rs:
                    can.setdefault(r, []).append(t["can_create"].format(s=name))
            if "list" in ops and (rs := _roles_for(matrix, "GET", root)):
                who.append(t["w_list"].format(roles=rn(rs)))
                for r in rs:
                    can.setdefault(r, []).append(t["can_list"].format(s=name))
            for v in verbs:
                if rs := _roles_for(matrix, "POST", f"{root}/{{id}}/{v}"):
                    who.append(t["w_decide"].format(verb=verb(v), roles=rn(rs)))
                    for r in rs:
                        can.setdefault(r, []).append(t["can_decide"].format(verb=verb(v), s=name))
                        if r not in deciders:
                            deciders.append(r)
            if who:
                md += [f"### {t['who']}", ""] + [f"- {w}" for w in who] + [""]
            steps = []
            if "create" in ops:
                steps = [t["s_open"].format(screen=name), t["s_fill"].format(req=t["s_req"] if req else ""), t["s_save"]]
                tasks.append(f"**{t['task_add'].format(screen=name)}**: " + " ".join(
                    f"{i}. {x}" for i, x in enumerate(steps, 1)))
            if verbs:
                dsteps = [t["s_open"].format(screen=name), t["s_pick"], t["s_decide"]]
                tasks.append(f"**{t['task_decide'].format(screen=name)}**: " + " ".join(
                    f"{i}. {x}" for i, x in enumerate(dsteps, 1)))
                steps = steps or dsteps
            if link and rules:
                tasks.append(f"**{t['task_link'].format(screen=name)}**: {rules[-1]}")
            if steps:
                md += [f"### {t['steps']}", ""] + [f"{i}. {x}" for i, x in enumerate(steps, 1)] + [""]
        md += [f"## {t['tasks']} {{#common-tasks}}", ""] + [f"- {x}" for x in tasks or [t["home_text"][0]]] + [""]
        md += [f"## {t['roles']} {{#roles}}", "", t["roles_intro"], ""]
        md += ["- " + t["role_line"].format(role=_role_name(r, words, lang), can=_join(c, lang) or t["nothing"])
               for r, c in can.items()] + [""]
        faq = [("q_save", "a_save"), ("q_denied", "a_denied"), ("q_lang", "a_lang")]
        if any(not s.get("built") for s in screens):
            faq.insert(2, ("q_notbuilt", "a_notbuilt"))
        md += [f"## {t['faq']} {{#faq}}", ""]
        for q, a in faq:
            md += [f"### {t[q]}", "", t[a], ""]
        if deciders:
            md += [f"### {t['q_decide']}", "", t["a_decide"].format(roles=rn(deciders)), ""]
        out[lang] = "\n".join(md).rstrip() + "\n"
    del by_entity
    return out


def problems_of(docs: dict[str, str]) -> list[str]:
    """What the checks of the stage find in both manuals."""
    from .artifacts import validate
    from .manual import section_ids
    problems = validate("user_manual", docs["en"]) + validate("user_manual_ar", docs["ar"])
    if set(section_ids(docs["en"])) != set(section_ids(docs["ar"])):
        problems.append("the English and Arabic manuals have different sections")
    return problems


def write(ws: Path, docs: dict[str, str] | None = None) -> list[str]:
    """Write docs/aai/USER_MANUAL.md and USER_MANUAL.ar.md. Returns the problems the stage's checks find (empty when
    both are valid)."""
    from .artifacts import ARTIFACTS
    ws = Path(ws)
    docs = docs or build(ws)
    problems = problems_of(docs)
    if problems:
        return problems
    for kind, lang in (("user_manual", "en"), ("user_manual_ar", "ar")):
        p = ws / ARTIFACTS[kind]
        p.parent.mkdir(parents=True, exist_ok=True)
        for other in p.parent.iterdir():  # a file of the same name in other letters (user_manual.md) is the same on Windows
            if other.name.lower() == p.name.lower() and other.name != p.name:
                other.unlink()
        p.write_text(docs[lang], encoding="utf-8")
    return []


# -- support runbook -----------------------------------------------------------------------------------------------

SECRET = re.compile(r"pass|secret|token|key|credential", re.I)


def runbook(ws: Path, production_url: str = "") -> str:
    """docs/aai/SUPPORT_RUNBOOK.md from the workspace."""
    from ..harness import java_app, java_ui
    ws = Path(ws)
    names = java_ui.app_names(ws)
    pom = (ws / "pom.xml").read_text(encoding="utf-8", errors="replace") if (ws / "pom.xml").is_file() else ""
    boot = re.search(r"spring-boot-starter-parent\s*</artifactId>\s*<version>([^<]+)", pom)
    java = re.search(r"<java\.version>([^<]+)", pom)
    run = _load(ws / "docs/aai/run.json", {})
    props = ws / "src/main/resources/application.properties"
    conf = []
    for ln in (props.read_text(encoding="utf-8", errors="replace").splitlines() if props.is_file() else []):
        if "=" in ln and not ln.lstrip().startswith("#"):
            k, v = ln.split("=", 1)
            conf.append(f"- `{k.strip()}` = " + ("(set on the server, not shown)" if SECRET.search(k) else f"`{v.strip()}`"))
    screens = java_ui.screens(ws)
    matrix = _matrix(ws)
    ev = _load(ws / "docs/aai/evidence/EVIDENCE.json", {})
    known = [f for f in ev.get("findings") or [] if isinstance(f, dict)]
    lines = [f"# {names['en']}: production support runbook", ""]
    lines += ["## Application", "",
              f"- Live at: {production_url or '(see the deployment record)'}",
              f"- Technology: Java {java.group(1).strip() if java else '17'}, Spring Boot"
              f" {boot.group(1).strip() if boot else ''}, Maven; one executable jar (target/app.jar).",
              f"- Screens: {len([s for s in screens if s.get('built')])} built, "
              f"{len([s for s in screens if not s.get('built')])} not built yet"
              + (f" ({', '.join(s['title'] for s in screens if not s.get('built'))})" if any(not s.get('built') for s in screens) else "")
              + ".",
              f"- Roles: {', '.join(java_app.roles(ws))}. Sign-in is a form at /login; sign-out at /logout.", ""]
    lines += ["## Starting and stopping", "",
              "- Start: `" + " ".join(str(x) for x in (run.get("start") or ["java", "-jar", "target/app.jar"])).replace(
                  "{port}", "<port>") + "`",
              "- Build: `" + " ".join(str(x) for x in (run.get("build") or ["mvn", "package", "-DskipTests"])) + "`",
              "- The test accounts (`<role>.test`) exist only when AAI_TEST_USERS=true; production must not set it.",
              "- Stop: end the java process (or the service that runs it).", ""]
    lines += ["## Configuration", ""] + (conf or ["- (application.properties has no settings)"]) + [""]
    lines += ["## How to monitor", "",
              "- The sign-in page (`/login`) answers HTTP 200 when the application is up.",
              "- The application writes its log to standard output; keep it (for example in server.log).",
              "- Each screen loads its data from the API below: an HTTP 500 there is an application error; the log"
              " shows its cause.", ""]
    lines += ["## API and permissions", ""] + [
        f"- `{r.get('method')} {r.get('path')}`: {', '.join(r.get('roles') or [])}" for r in matrix] + [""]
    lines += ["## Common incidents", "",
              "### The application does not start (exits with code 1)", "",
              "Read the end of the log. \"Cannot load driver class\": the database driver is missing from the build;"
              " \"Port ... already in use\": another program uses the port; a database connection error: check the"
              " spring.datasource settings and that the database is reachable.", "",
              "### Users cannot sign in", "",
              "Check that the user exists with the right role. A 403 after sign-in means the role may not open that"
              " API (see API and permissions).", "",
              "### A record is refused", "",
              "The screen shows the business rule's message. It is the expected behaviour when the data breaks a"
              " rule; see the user manual's Rules for each screen.", ""]
    if known:
        lines += ["## Known issues (from the last verification)", ""] + [
            f"- {str(f.get('message'))[:300]}" for f in known[:15]] + [""]
    lines += ["## FAQ for the support chat", "",
              "- How do I change the language? The switch \"English / العربية\" at the top of every screen.",
              "- Why is a screen marked \"Not built yet\"? It is in the approved design but not in this version.",
              "- Who can approve? See API and permissions (POST .../approve)."]
    return "\n".join(lines) + "\n"
