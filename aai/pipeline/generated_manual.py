"""The user manual and the support runbook of an application that AAI made from a blueprint, written by AAI from that blueprint.

A small model cannot write them: the manual of an application with ninety pages does not fit in its answer, and its attempts held up
the tests behind it for hours. AAI knows every page, field, step and role of the application, so it writes both languages itself. The
names are the ones that the screens show; a name without an Arabic text in the blueprint is English there too."""

from __future__ import annotations

from pathlib import Path
from typing import Any

T: dict[str, tuple[str, str]] = {
    "title": ("user manual", "دليل المستخدم"),
    "intro": ("This manual explains the application for the people who work with it. You see only the pages that your roles allow.",
              "يشرح هذا الدليل التطبيق للأشخاص الذين يعملون به. لا ترى إلا الصفحات التي تسمح بها أدوارك."),
    "start": ("Sign in and find your way", "تسجيل الدخول والتنقل"),
    "start_1": ("Open the address of the application and sign in with your user name and your password. If the application asks for it, choose a password of your own with at least 12 characters.",
                "افتح عنوان التطبيق وسجّل الدخول باسم المستخدم وكلمة المرور. إذا طلب التطبيق ذلك، فاختر كلمة مرور خاصة بك من 12 حرفًا على الأقل."),
    "start_2": ("The menu holds your pages in groups. The search field at the top opens a page by its name or finds a record.",
                "تحتوي القائمة على صفحاتك في مجموعات. يفتح حقل البحث في الأعلى صفحة باسمها أو يجد سجلًا."),
    "start_3": ("At the top you also choose the language and the appearance, read your messages, and open your account.",
                "في الأعلى تختار أيضًا اللغة والمظهر، وتقرأ رسائلك، وتفتح حسابك."),
    "records": ("Tables and records", "الجداول والسجلات"),
    "records_1": ("Each page shows a table. A click on the title of a column sorts it. Filter adds conditions, Columns chooses what is shown, and Saved views keeps both for you.",
                  "تعرض كل صفحة جدولًا. النقر على عنوان العمود يرتّبه. تضيف «تصفية» شروطًا، وتختار «الأعمدة» ما يظهر، وتحفظ «العروض المحفوظة» الاثنين لك."),
    "records_2": ("New makes a record. Fields with a star are needed. Save keeps the record; a field that is not right says why.",
                  "ينشئ «جديد» سجلًا. الحقول ذات النجمة مطلوبة. يحفظ «حفظ» السجل، والحقل غير الصحيح يوضح السبب."),
    "records_3": ("Export makes a file of what the filter shows. Import reads such a file; with Only check, nothing is changed.",
                  "ينشئ «تصدير» ملفًا بما تعرضه التصفية. يقرأ «استيراد» ملفًا كهذا، ومع «فحص فقط دون تغيير» لا يتغير شيء."),
    "records_4": ("If somebody else changed the record in the meantime, open it again. Nothing is overwritten.",
                  "إذا غيّر شخص آخر السجل في هذه الأثناء، فافتحه من جديد. لا يُستبدل أي شيء."),
    "steps": ("Steps and approvals", "الخطوات والموافقات"),
    "steps_1": ("A record with steps shows its state and a button for each step that you may take now. Some steps ask for a comment.",
                "يعرض السجل ذو الخطوات حالته وزرًا لكل خطوة يمكنك اتخاذها الآن. تطلب بعض الخطوات تعليقًا."),
    "steps_2": ("The first page shows what waits for you. Open the record there, then approve or reject it.",
                "تعرض الصفحة الأولى ما ينتظرك. افتح السجل هناك ثم وافق عليه أو ارفضه."),
    "about": ("This part of the application has these pages: {pages}.", "يحتوي هذا الجزء من التطبيق على هذه الصفحات: {pages}."),
    "lists": ("Simple lists", "قوائم بسيطة"),
    "lists_1": ("These pages keep the choices that other pages offer: {pages}. Add a choice with New, and switch one off instead of deleting it when records use it.",
                "تحفظ هذه الصفحات الخيارات التي تعرضها الصفحات الأخرى: {pages}. أضف خيارًا بزر «جديد»، وأوقف الخيار بدل حذفه عندما تستخدمه سجلات."),
    "who_add": ("New records: {roles}.", "السجلات الجديدة: {roles}."),
    "who_read": ("Reading: {roles}.", "القراءة: {roles}."),
    "need": ("Needed: {fields}.", "المطلوب: {fields}."),
    "more": ("Also possible: {fields}.", "ممكن أيضًا: {fields}."),
    "given": ("Filled in by the application: {fields}.", "يملؤه التطبيق: {fields}."),
    "below": ("A record also shows its {pages}.", "يعرض السجل أيضًا: {pages}."),
    "files": ("You can attach files to a record.", "يمكنك إرفاق ملفات بالسجل."),
    "step": ("**{step}**: from {froms} to {to}, by {roles}{more}.", "**{step}**: من {froms} إلى {to}، بواسطة {roles}{more}."),
    "comment": (", with a comment", "، مع تعليق"),
    "another": (", never by the person who made the record", "، ولا يقوم بها أبدًا من أنشأ السجل"),
    "apart": ("One person cannot have two records for the same days.", "لا يمكن أن يكون للشخص الواحد سجلان للأيام نفسها."),
    "limit": ("{what}: {days}. This is counted for each person. The application refuses a record with more days than are left. An administrator can change the number under Settings.",
              "{what}: {days}. يُحسب ذلك لكل شخص. يرفض التطبيق السجل الذي يطلب أيامًا أكثر من المتبقية. يمكن لمسؤول النظام تغيير الرقم في «الإعدادات»."),
    "free": ("These records take no days: {states}.", "هذه السجلات لا تستهلك أيامًا: {states}."),
    "approvals": (", then approvals", "، ثم الموافقات"),
    "reports": ("Dashboards and reports", "لوحات المعلومات والتقارير"),
    "reports_0": ("The first page shows the figures that belong to your roles. A click on a figure opens the records behind it.",
                  "تعرض الصفحة الأولى الأرقام التي تخص أدوارك. النقر على رقم يفتح السجلات التي وراءه."),
    "reports_1": ("Dashboards: {names}.", "لوحات المعلومات: {names}."),
    "reports_2": ("Reports: {names}.", "التقارير: {names}."),
    "roles": ("Roles", "الأدوار"),
    "roles_0": ("An administrator gives the roles under People and units. One person can have several roles.",
                "يمنح مسؤول النظام الأدوار في «المستخدمون والوحدات». يمكن أن يكون للشخص الواحد عدة أدوار."),
    "role_add": ("adds records in {pages}", "يضيف سجلات في {pages}"),
    "role_step": ("takes steps in {pages}", "يتخذ خطوات في {pages}"),
    "role_read": ("reads only", "يقرأ فقط"),
    "faq": ("Questions and answers", "أسئلة وأجوبة"),
    "q1": ("Why do I not see a page?", "لماذا لا أرى صفحة؟"),
    "a1": ("Your roles do not include it. Ask an administrator. An administrator without a role sees only people and settings.",
           "أدوارك لا تشملها. اسأل مسؤول النظام. مسؤول النظام الذي ليس له دور يرى المستخدمين والإعدادات فقط."),
    "q2": ("Why can I not change a record?", "لماذا لا أستطيع تغيير سجل؟"),
    "a2": ("Its state does not allow it, or your roles may only read it.", "حالته لا تسمح بذلك، أو أن أدوارك تسمح بالقراءة فقط."),
    "q3": ("I forgot my password. What do I do?", "نسيت كلمة المرور. ماذا أفعل؟"),
    "a3": ("An administrator sets a new one under People and units.", "يعيّن مسؤول النظام كلمة جديدة في «المستخدمون والوحدات»."),
    "q4": ("Where do I find step by step help?", "أين أجد مساعدة خطوة بخطوة؟"),
    "a4": ("The page Help in the menu explains each task of your roles.", "تشرح صفحة «المساعدة» في القائمة كل مهمة من مهام أدوارك."),
}


STACKS = {"aspnet": "ASP.NET Core (C#)", "spring": "Spring Boot (Java)", "laravel": "Laravel (PHP)"}


def applies(ws: Path) -> bool:
    from ..generators import output
    return output.record(Path(ws)) is not None and output.last_blueprint(Path(ws)) is not None


def _simple(e: dict[str, Any]) -> bool:
    return not e["workflow"] and not e["children"] and len([f for f in e["fields"].values() if not f["given"]]) <= 3


def _one(app: dict[str, Any], arabic: bool, others: dict[str, set[str]]) -> str:
    """``others``: the steps of each workflow that the person who made the record may not take."""
    entities, roles = app["entities"], app["roles"]

    def t(key: str, **values: str) -> str:
        return T[key][arabic].format(**values)

    def name(of: dict[str, Any], key: str = "label") -> str:
        text = str((of.get(f"{key}_ar") if arabic else "") or of[key])
        return " ".join(text.split())

    def names(of: list[str]) -> str:
        return ("، " if arabic else ", ").join(dict.fromkeys(of))

    def of_roles(keys: list[str]) -> str:
        return names([name(roles[k]) for k in keys if k in roles])

    def page(e: dict[str, Any]) -> list[str]:
        fields = [f for f in e["fields"].values()]
        kinds = (("need", [f for f in fields if f["required"] and not f["given"]]), ("more", [f for f in fields if not f["required"] and not f["given"]]),
                 ("given", [f for f in fields if f["given"]]))
        lines = [t(key, fields=names([name(f) for f in some])) for key, some in kinds if some]
        lines += [t(key, roles=of_roles(e["access"][right])) for key, right in (("who_add", "create"), ("who_read", "read")) if of_roles(e["access"][right])]
        below = [name(entities[c["entity"]], "plural") for c in e["children"] if c["entity"] in entities]
        if below:
            lines.append(t("below", pages=names(below)))
        if e["attachments"]:
            lines.append(t("files"))
        flow = e["workflow"]
        if days := e.get("person_days"):
            lines += [t("apart")] if days["apart"] else []
            lines += [t("limit", what=name(app["settings"][x["setting"]]), days=str(app["settings"][x["setting"]]["default"])) for x in days["limits"]]
            if flow and days["free_states"]:
                lines.append(t("free", states=names([name(flow["states"][x]) for x in days["free_states"]])))
        out = [f"### {name(e, 'plural')}", "", *(f"- {x}" for x in lines)]
        for key, s in (flow["transitions"].items() if flow else []):
            more = (t("approvals") if s["approvals"] else "") + (t("comment") if s["comment"] else "") + (t("another") if key in others.get(flow["key"], ()) else "")
            out.append("- " + t("step", step=name(s), froms=names([name(flow["states"][x]) for x in s["from"]]), to=name(flow["states"][s["to"]]),
                                roles=of_roles(s["roles"]), more=more))
        return [*out, ""]

    title = (app["name_ar"] if arabic else "") or app["name"]
    md = [f"# {title}: {t('title')}", "", t("intro"), ""]
    for key, count in (("start", 3), ("records", 4), ("steps", 2)):
        md += [f"## {t(key)} {{#{key}}}", "", *(f"- {t(f'{key}_{i}')}" for i in range(1, count + 1)), ""]
    simple: list[str] = []
    for m in app["modules"]:
        seen = [n for n in m["entities"] if n in entities and not entities[n]["screen"]["hidden"]]
        simple += [name(entities[n], "plural") for n in seen if _simple(entities[n])]
        real = [entities[n] for n in seen if not _simple(entities[n])]
        if real:
            md += [f"## {name(m)} {{#part-{m['key'].lower().replace('_', '-')}}}", "", t("about", pages=names([name(e, "plural") for e in real])), ""]
            for e in real:
                md += page(e)
    if simple:
        md += [f"## {t('lists')} {{#lists}}", "", t("lists_1", pages=names(simple)), ""]
    reports = [name(r) for r in app["reports"].values() if not (r["dashboard"] and r["chart"] == "figure")]
    md += [f"## {t('reports')} {{#reports}}", "", t("reports_0"), ""]
    md += [f"- {t(key, names=names(some))}" for key, some in (("reports_1", [name(d) for d in app.get("dashboards") or []]), ("reports_2", reports)) if some]
    md += ["", f"## {t('roles')} {{#roles}}", "", t("roles_0"), ""]
    for key, r in roles.items():
        adds = [name(e, "plural") for e in entities.values() if key in e["access"]["create"] and not _simple(e)]
        acts = [name(e, "plural") for e in entities.values() if e["workflow"] and any(key in s["roles"] for s in e["workflow"]["transitions"].values())]
        does = [t(what, pages=names(some)) for what, some in (("role_add", adds), ("role_step", acts)) if some]
        md.append(f"- **{name(r)}**: {'; '.join(does) or t('role_read')}.")
    md += ["", f"## {t('faq')} {{#faq}}", ""]
    for i in range(1, 5):
        if i < 4 or app.get("manual"):
            md += [f"### {t(f'q{i}')}", "", t(f"a{i}"), ""]
    return "\n".join(md).rstrip() + "\n"


def build(ws: Path) -> dict[str, str]:
    from ..generators import definition, output
    bp = output.last_blueprint(Path(ws)) or {}
    app = definition.define(bp)
    others = {k: {n for n, s in w["transitions"].items() if "start" in s.get("not_by", [])} for k, w in bp.get("workflows", {}).items()}
    return {"en": _one(app, False, others), "ar": _one(app, True, others)}


def runbook(ws: Path, production_url: str = "") -> str:
    """docs/aai/SUPPORT_RUNBOOK.md: what AAI knows of the application, and the instructions that were made with it."""
    from ..generators import definition, output
    ws = Path(ws)
    app, stack = definition.define(output.last_blueprint(ws) or {}), str((output.record(ws) or {}).get("stack") or "")
    tables = app["entities"].values()
    lines = [f"# {app['name']}: production support runbook", "", "## Application", "",
             f"- Live at: {production_url or '(see the deployment record)'}",
             f"- Technology: {STACKS.get(stack, stack)}, with a React user interface.",
             f"- {len(app['entities'])} tables, {sum(1 for e in tables if e['workflow'])} workflows, {len(app['roles'])} roles. Who may do what: docs/ACCESS.md. The steps: docs/WORKFLOWS.md.",
             "", "## How to monitor", "", "- `GET /api/health` answers HTTP 200 when the application is up.",
             "- The page Defects under Administration lists errors that people met. The Activity log says who changed what.",
             "- The application writes its log to standard output. Keep it with the service.", "",
             "## Common incidents", "",
             "- **The application does not start.** Read the end of the log. Check the address of the database, its password and whether another program uses the port.",
             "- **Somebody cannot sign in.** Look under People and units: the account must be active and not locked. An administrator can set a new password.",
             "- **Somebody does not see a page.** The person has no role that reads it. A role can also have ended at its date.",
             "- **A record is refused.** The message names the field or the rule. This is right when the data breaks a rule.",
             "- **A step is missing on a record.** The state of the record or the roles of the person do not allow it.", ""]
    guide = ws / "docs/DEPLOYMENT.md"
    if guide.is_file():
        text = guide.read_text(encoding="utf-8", errors="replace").split("\n", 1)[-1]
        lines += ["## Installation, settings, backup and return", "", *("#" + x if x.startswith("## ") else x for x in text.strip().splitlines()), ""]
    return "\n".join(lines).rstrip() + "\n"
