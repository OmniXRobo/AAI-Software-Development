"""Make the reference screens of the UI kit: aai/ui_kit/examples/*.html.

    python tools/ui_examples.py

Ten screens of seven different businesses, each a complete HTML page in English and Arabic with a light, a dark and a premium theme.
The parts between "pattern" comments are what agents look up (aai/ui_kit/__init__.py), so a screen here is also the source of a
pattern. All names and figures are invented."""

from __future__ import annotations

import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from aai.ui_kit import design  # noqa: E402

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "aai/ui_kit/examples"


def t(en: str, ar: str, tag: str = "span", more: str = "") -> str:
    """One text in both languages. aai-ui.js shows the Arabic from data-ar."""
    return f'<{tag}{" " + more if more else ""} data-ar="{escape(ar, quote=True)}">{escape(en)}</{tag}>'


def icon(name: str, more: str = "") -> str:
    return f'<i class="i i-{name}{" " + more if more else ""}" aria-hidden="true"></i>'


def chip(kind: str, en: str, ar: str) -> str:
    return t(en, ar, "span", f'class="chip{" " + kind if kind else ""}"')


def button(en: str, ar: str, kind: str = "", sign: str = "", more: str = "") -> str:
    return f'<button type="button" class="btn{" " + kind if kind else ""}"{" " + more if more else ""}>{icon(sign) if sign else ""}{t(en, ar)}</button>'


def said(en: str, ar: str) -> str:
    return f'data-toast="{escape(en)}" data-toast-ar="{escape(ar)}"'


def pattern(name: str, use: str, html: str) -> str:
    return f"\n<!-- pattern: {name} | {use} -->\n{html.strip()}\n<!-- /pattern -->\n"


def kpi(en: str, ar: str, sign: str, value: str, unit: str, note: str, lead: bool = False) -> str:
    return (f'  <article class="card kpi{" lead" if lead else ""}"><span class="name">{icon(sign)}{t(en, ar)}</span>'
            f'<strong class="num">{value}{f" <small>{unit}</small>" if unit else ""}</strong><span class="delta">{note}</span></article>\n')


def field(fid: str, en: str, ar: str, control: str, must: bool = False, help_: tuple[str, str] | None = None, wide: bool = False) -> str:
    """``control`` holds {id}, which ties the label and the help to it."""
    about = f'id="{fid}"' + (f' aria-describedby="{fid}-help"' if help_ else "") + (" required" if must else "")
    return (f'  <div class="field{" must" if must else ""}{" wide" if wide else ""}">{t(en, ar, "label", f"for={chr(34)}{fid}{chr(34)}")}{control.replace("{id}", about)}'
            + (t(*help_, "small", f'id="{fid}-help"') if help_ else "") + "</div>\n")


def options(*pairs: tuple[str, str]) -> str:
    return "".join(t(en, ar, "option", f'value="{escape(en) if i else ""}"') for i, (en, ar) in enumerate(pairs))


def table(heads: list[tuple[str, str]], rows: list[list[str]], more: str = "", ends: tuple[int, ...] = ()) -> str:
    head = "".join(t(en, ar, "th", 'scope="col"' + (' class="end"' if i in ends else "")) for i, (en, ar) in enumerate(heads))
    body = "\n".join("  <tr>" + "".join(c if c.startswith("<td") else f"<td{' class=' + chr(34) + 'end' + chr(34) if i in ends else ''}>{c}</td>" for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f"<table{' ' + more if more else ''}>\n <thead><tr>{head}</tr></thead>\n <tbody>\n{body}\n </tbody>\n</table>"


def chart(kind: str, label: tuple[str, str], heads: list[tuple[str, str]], rows: list[list[str]], more: str = "") -> str:
    return (f'<figure class="chart" data-chart="{kind}" aria-label="{escape(label[0])}" data-ar-label="{escape(label[1])}"{" " + more if more else ""}>\n'
            + table(heads, rows, ends=tuple(range(1, len(heads)))) + "\n</figure>")


def head(title: tuple[str, str], lead: tuple[str, str], actions: str = "", crumbs: tuple[tuple[str, str], ...] = ()) -> str:
    way = f'<nav aria-label="Path" data-ar-label="المسار"><ol class="crumbs">{"".join(f"<li>{t(*c)}</li>" for c in crumbs)}</ol></nav>' if crumbs else ""
    return f'<div class="head"><div>{way}{t(*title, "h1")}{t(*lead, "p")}</div>{f"<div class={chr(34)}row{chr(34)}>{actions}</div>" if actions else ""}</div>'


def card(title: tuple[str, str], body: str, note: tuple[str, str] | None = None, side: str = "", cls: str = "card") -> str:
    return f'<section class="{cls}"><header><div>{t(*title, "h2")}{t(*note, "p") if note else ""}</div>{side}</header>\n{body}\n</section>'


THEMES = (("light", "Light", "فاتح"), ("dark", "Dark", "داكن"), ("premium", "Premium", "مميز"))
SWITCHES = pattern("theme-and-language", "Theme and language menus for the top bar; aai-ui.js remembers the choice", f"""
<details class="menu"><summary class="btn icon plain" aria-label="Theme" data-ar-label="المظهر">{icon("theme")}</summary><div class="panel">
{"".join(f'<button type="button" class="item" data-set-theme="{k}"><i class="swatch {k}" aria-hidden="true"></i>{t(en, ar)}</button>' for k, en, ar in THEMES)}</div></details>
<details class="menu"><summary class="btn icon plain" aria-label="Language" data-ar-label="اللغة">{icon("language")}</summary><div class="panel">
<button type="button" class="item" data-set-lang="en"><span lang="en">English</span></button><button type="button" class="item" data-set-lang="ar"><span lang="ar">العربية</span></button></div></details>""")


def frame(app: dict, page: str, body: str) -> str:
    def entry(e: tuple) -> str:
        key, sign, en, ar, *rest = e
        inside = next((r for r in rest if isinstance(r, list)), None)
        count = next((f'<span class="count">{r}</span>' for r in rest if isinstance(r, int)), "")
        if inside:
            return f'<li><details{" open" if any(i[0] == page for i in inside) else ""}><summary>{icon(sign)}{t(en, ar)}{icon("down")}</summary><ul>{"".join(entry(i) for i in inside)}</ul></details></li>'
        return f'<li><a href="{key if key.endswith(".html") else "#" + key}"{" aria-current=" + chr(34) + "page" + chr(34) if key == page else ""}>{icon(sign) if sign else ""}{t(en, ar)}{count}</a></li>'
    groups = "".join((t(*g["title"], "h2") if g.get("title") else "") + "<ul>\n" + "\n".join(entry(e) for e in g["entries"]) + "\n</ul>" for g in app["menu"])
    rail = pattern("menu", "The side menu with groups, icons, a folded submenu, counters and the current page (class 'app top' puts it across the top)", f"""
<aside class="rail" id="rail"><a class="brand" href="#top"><span class="mark">{icon(app["icon"])}</span><span>{t(*app["name"])}{t(*app["unit"], "small")}</span></a>
<nav aria-label="Main menu" data-ar-label="القائمة الرئيسية">{groups}</nav>
{t("Sample data", "بيانات توضيحية", "p", 'class="foot"')}</aside>""")
    person = app["person"]
    bar = pattern("top-bar", "The bar above every page: search, theme, language, notifications, help, person", f"""
<header class="topbar"><button type="button" class="btn icon plain burger" aria-label="Menu" data-ar-label="القائمة" aria-expanded="false" aria-controls="rail">{icon("menu")}</button>
<form class="search" role="search"><label class="with">{icon("search")}<input class="input" type="search" aria-label="{app["find"][0]}" placeholder="{app["find"][0]}" data-ar-label="{app["find"][1]}" data-ar-placeholder="{app["find"][1]}"></label></form>
{SWITCHES}
<details class="menu"><summary class="btn icon plain" aria-label="Notifications: 2 new" data-ar-label="الإشعارات: 2 جديد">{icon("bell")}<span class="dot"></span></summary><div class="panel wide">{t("Notifications", "الإشعارات", "h2")}
<ul class="list">{"".join(f"<li>{icon(s)}<div>{t(en, ar)}{t(wen, war, 'small', 'style=display:block')}</div></li>" for s, en, ar, wen, war in app["notes"])}</ul></div></details>
<details class="menu"><summary class="btn plain who"><span class="avatar" aria-hidden="true">{person[2]}</span><span>{t(person[0], person[1])}</span></summary><div class="panel"><a class="item" href="#account">{icon("user")}{t("My account", "حسابي")}</a><a class="item" href="#help">{icon("help")}{t("Help", "المساعدة")}</a><hr><a class="item" href="sign-in.html">{icon("logout")}{t("Sign out", "تسجيل الخروج")}</a></div></details></header>""")
    return (f'<a class="skip" href="#content" data-ar="انتقل إلى المحتوى">Skip to the content</a>\n<div class="app{" top" if app.get("top") else ""}" id="top">{rail}<div>{bar}<main class="page" id="content" tabindex="-1">\n{body}\n</main></div></div>')


def page(title: tuple[str, str], look: str, theme: str, body: str) -> str:
    text = f"""<!DOCTYPE html>
<html lang="en" dir="ltr" data-theme="{theme}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title[0])}</title>
<link rel="stylesheet" href="../fonts.css">
<link rel="stylesheet" href="{look}.css">
<link rel="stylesheet" href="../aai-ui.css">
<script src="../aai-ui.js"></script>
</head>
<body>
{body}
</body>
</html>
"""
    return "\n".join(line.rstrip() for line in text.splitlines() if line.strip()) + "\n"


# ---------- The businesses ----------
TRANSPORT = {
    "domain": "transport", "look": 1, "icon": "bus", "name": ("Masar Fleet", "مسار للأسطول"), "unit": ("Bus operations", "عمليات الحافلات"), "person": ("Noura Saif", "نورة سيف", "NS"),
    "find": ("Search trips, buses, drivers", "ابحث عن رحلة أو حافلة أو سائق"),
    "notes": [("warn", "Bus 118 needs a replacement", "الحافلة 118 تحتاج إلى بديل", "12 minutes ago", "قبل 12 دقيقة"), ("done", "Trip T-2041 was approved", "تمت الموافقة على الرحلة T-2041", "1 hour ago", "قبل ساعة")],
    "menu": [{"entries": [("transport-dashboard.html", "dashboard", "Overview", "نظرة عامة"), ("transport-trips.html", "route", "Trips", "الرحلات", 7), ("schedule", "calendar", "Timetable", "جدول المواعيد")]},
             {"title": ("Resources", "الموارد"), "entries": [("fleet", "bus", "Fleet", "الأسطول", [("buses", "", "Buses", "الحافلات"), ("workshop", "", "Workshop", "الورشة")]), ("drivers", "users", "Drivers", "السائقون"), ("depots", "map", "Depots", "المستودعات")]},
             {"title": ("Administration", "الإدارة"), "entries": [("reports", "report", "Reports", "التقارير"), ("settings", "settings", "Settings", "الإعدادات")]}]}
HOSPITAL = {
    "domain": "healthcare", "look": 0, "icon": "shield", "name": ("Rahma Hospital", "مستشفى الرحمة"), "unit": ("Patient services", "خدمات المرضى"), "person": ("Dr. Salem Nasser", "د. سالم ناصر", "SN"),
    "find": ("Search patients by name or file number", "ابحث عن مريض بالاسم أو رقم الملف"),
    "notes": [("warn", "Ward 3 has one free bed", "الجناح 3 فيه سرير شاغر واحد", "5 minutes ago", "قبل 5 دقائق"), ("file", "Laboratory result for F-30418", "نتيجة مختبر للملف F-30418", "20 minutes ago", "قبل 20 دقيقة")],
    "menu": [{"entries": [("hospital-dashboard.html", "dashboard", "Today", "اليوم"), ("appointments", "calendar", "Appointments", "المواعيد", 64), ("hospital-registration.html", "user", "Register patient", "تسجيل مريض")]},
             {"title": ("Care", "الرعاية"), "entries": [("admissions", "building", "Admissions", "الدخول"), ("beds", "box", "Beds", "الأسرّة"), ("orders", "file", "Orders and results", "الطلبات والنتائج", 9)]},
             {"title": ("Office", "المكتب"), "entries": [("reports", "report", "Reports", "التقارير"), ("staff", "users", "Staff", "الموظفون")]}]}
ERP = {
    "domain": "erp", "look": 0, "icon": "box", "name": ("Noor Industries", "صناعات النور"), "unit": ("Purchasing", "المشتريات"), "person": ("Huda Karim", "هدى كريم", "HK"),
    "find": ("Search documents, suppliers, items", "ابحث عن مستند أو مورد أو صنف"),
    "notes": [("clock", "PO-1187 waits for you", "أمر الشراء PO-1187 بانتظارك", "30 minutes ago", "قبل 30 دقيقة"), ("box", "Goods received for PO-1179", "تم استلام بضاعة PO-1179", "2 hours ago", "قبل ساعتين")],
    "menu": [{"entries": [("overview", "dashboard", "Overview", "نظرة عامة"), ("work", "inbox", "Work list", "قائمة العمل", 5)]},
             {"title": ("Purchasing", "المشتريات"), "entries": [("requests", "file", "Requests", "الطلبات"), ("erp-purchase-order.html", "cart", "Purchase orders", "أوامر الشراء"), ("receipts", "box", "Goods receipts", "استلام البضائع"), ("suppliers", "building", "Suppliers", "الموردون")]},
             {"title": ("Finance", "المالية"), "entries": [("invoices", "money", "Invoices", "الفواتير", [("open", "", "Open invoices", "فواتير مفتوحة"), ("paid", "", "Paid invoices", "فواتير مدفوعة")]), ("budgets", "report", "Budgets", "الميزانيات")]}]}
CRM = {
    "domain": "crm", "look": 0, "icon": "users", "top": True, "name": ("Wasl CRM", "وصل للعملاء"), "unit": ("Sales", "المبيعات"), "person": ("Omar Aziz", "عمر عزيز", "OA"),
    "find": ("Search customers and opportunities", "ابحث عن عميل أو فرصة"),
    "notes": [("phone", "Call Palm Foods today", "اتصل بشركة نخيل للأغذية اليوم", "Due at 14:00", "الموعد 14:00"), ("star", "New lead from the web site", "عميل محتمل جديد من الموقع", "1 hour ago", "قبل ساعة")],
    "menu": [{"entries": [("today", "home", "Today", "اليوم"), ("crm-pipeline.html", "flag", "Pipeline", "مسار المبيعات"), ("customers", "users", "Customers", "العملاء"), ("activities", "calendar", "Activities", "الأنشطة", 4), ("reports", "report", "Reports", "التقارير")]}]}
BOOKING = {
    "domain": "booking", "look": 0, "icon": "calendar", "name": ("Shams Resorts", "منتجعات شمس"), "unit": ("Reservations", "الحجوزات"), "person": ("Layla Hassan", "ليلى حسن", "LH"),
    "find": ("Search guests or booking numbers", "ابحث عن ضيف أو رقم حجز"),
    "notes": [("calendar", "New booking B-7712", "حجز جديد B-7712", "3 minutes ago", "قبل 3 دقائق"), ("file", "Passport copy is missing for B-7698", "نسخة الجواز ناقصة للحجز B-7698", "1 hour ago", "قبل ساعة")],
    "menu": [{"entries": [("booking-calendar.html", "calendar", "Calendar", "التقويم"), ("bookings", "file", "Bookings", "الحجوزات"), ("guests", "users", "Guests", "الضيوف")]},
             {"title": ("House", "المنشأة"), "entries": [("rooms", "building", "Rooms", "الغرف"), ("services", "star", "Services", "الخدمات"), ("prices", "money", "Prices", "الأسعار")]}]}
BANK = {
    "domain": "banking", "look": 0, "icon": "building", "name": ("Amana Bank", "مصرف الأمانة"), "unit": ("Corporate banking", "الخدمات المصرفية للشركات"), "person": ("Yousef Rashid", "يوسف راشد", "YR"),
    "find": ("Search accounts and payments", "ابحث عن حساب أو دفعة"),
    "notes": [("shield", "Two payments wait for a second approval", "دفعتان بانتظار موافقة ثانية", "15 minutes ago", "قبل 15 دقيقة"), ("info", "Statement for November is ready", "كشف نوفمبر جاهز", "Yesterday", "أمس")],
    "menu": [{"entries": [("accounts", "money", "Accounts", "الحسابات"), ("payments", "send", "Payments", "المدفوعات", 2), ("limits", "shield", "Limits", "الحدود")]},
             {"title": ("Analysis", "التحليل"), "entries": [("bank-report.html", "report", "Cash flow", "التدفق النقدي"), ("statements", "file", "Statements", "كشوف الحساب")]}]}
GENERAL = {
    "domain": "general", "look": 0, "icon": "copy", "name": ("UI kit", "عناصر الواجهة"), "unit": ("Components", "المكونات"), "person": ("Sample Person", "مستخدم تجريبي", "SP"), "find": ("Search", "بحث"),
    "notes": [("info", "A message", "رسالة", "Now", "الآن"), ("done", "Another message", "رسالة أخرى", "Now", "الآن")],
    "menu": [{"entries": [("components.html", "copy", "Components", "المكونات"), ("sign-in.html", "lock", "Sign-in", "تسجيل الدخول")]},
             {"title": ("Reference screens", "شاشات مرجعية"), "entries": [("transport-dashboard.html", "bus", "Transport", "النقل"), ("hospital-dashboard.html", "shield", "Hospital", "المستشفى"), ("erp-purchase-order.html", "box", "ERP", "تخطيط الموارد"), ("crm-pipeline.html", "users", "CRM", "العملاء"), ("booking-calendar.html", "calendar", "Booking", "الحجوزات"), ("bank-report.html", "money", "Banking", "المصارف")]}]}


# ---------- The screens ----------
def sign_in() -> str:
    scene = """<svg viewBox="0 0 800 900" preserveAspectRatio="xMidYMax slice" aria-hidden="true"><defs><linearGradient id="sky" x2="0" y2="1"><stop stop-color="#0b3a32"/><stop offset="1" stop-color="#1d6a58"/></linearGradient></defs>
<path fill="url(#sky)" d="M0 0h800v900H0z"/><circle cx="600" cy="395" r="92" fill="#d5b26b"/><path fill="#15574a" d="M0 640v-90h50v-70h64v44h42V400h22v-60h10v60h22v150h58v-96h74v66h40V360l34-34 34 34v220h62v-90h82v52h46v-80h70v96h50v140z"/>
<path fill="#0f473c" d="M0 720v-96h86v-52h70v78h80v-110h62v80h96v-54h88v70h74v-104h60v92h84v-46h100v142z"/><path fill="#082c26" d="M0 716h800v184H0z"/><path stroke="#d5b26b" stroke-width="6" stroke-dasharray="54 38" d="M0 838h800"/>
<path fill="#04201b" d="M250 806h396v14H250z"/><path fill="#f3f5f2" d="M262 652q0-24 24-24h318q22 0 28 22l14 62v80H262z"/><path fill="#cfd9d3" d="M262 742h384v50H262z"/><path fill="#d5b26b" d="M262 730h384v12H262z"/><path fill="#14443a" d="M280 646h62v56h-62zm72 0h62v56h-62zm72 0h62v56h-62zm72 0h54v56h-54z"/><path fill="#1f5d50" d="M562 646h48q6 0 8 8l12 58h-68z"/><path fill="#fff" opacity=".16" d="M296 646h20l-20 56h-16v-16zm72 0h20l-20 56h-16v-16zm72 0h20l-20 56h-16v-16z"/>
<g fill="#04201b"><circle cx="342" cy="794" r="29"/><circle cx="566" cy="794" r="29"/></g><g fill="#9dbab0"><circle cx="342" cy="794" r="12"/><circle cx="566" cy="794" r="12"/></g><path fill="#ffe9b8" d="M634 752h12v16h-12z"/></svg>"""
    body = f"""<main class="door"><section class="scene">{scene}<div class="brand"><span class="mark">{icon("bus")}</span><span>{t("Masar Fleet", "مسار للأسطول")}</span></div>
{t("Every bus where it should be, on time.", "كل حافلة في مكانها وفي موعدها.", "h1")}</section>
<section class="entry"><form data-check data-toast="Signed in." data-toast-ar="تم تسجيل الدخول."><div>{t("Sign in", "تسجيل الدخول", "h2", 'style="font-size:1.6rem"')}{t("With your staff account", "بحساب الموظف الخاص بك", "p", 'class="quiet"')}</div>
{field("user", "User name", "اسم المستخدم", '<span class="with">' + icon("user") + '<input {id} type="text" autocomplete="username"></span>', True)}{field("password", "Password", "كلمة المرور", '<span class="with">' + icon("lock") + '<input {id} type="password" autocomplete="current-password"></span>', True)}
<label class="check"><input type="checkbox" id="stay">{t("Keep me signed in on this computer", "إبقاء تسجيل الدخول على هذا الجهاز")}</label>
<button class="btn primary">{t("Sign in", "تسجيل الدخول")}</button><div class="row apart"><a href="#forgot" data-ar="نسيت كلمة المرور؟">Forgot your password?</a><div class="row">{SWITCHES}</div></div></form></section></main>"""
    return pattern("sign-in", "The sign-in page with a picture of the business on one side", body)


def transport_dashboard() -> str:
    week = [("Mon", "الاثنين", 440, 431), ("Tue", "الثلاثاء", 452, 441), ("Wed", "الأربعاء", 448, 440), ("Thu", "الخميس", 455, 446), ("Fri", "الجمعة", 430, 418), ("Sat", "السبت", 310, 305), ("Sun", "الأحد", 298, 292)]
    depots = [("Al Noor", "النور", 812), ("Harbour", "الميناء", 684), ("Airport", "المطار", 597), ("Desert Road", "طريق الصحراء", 421), ("University", "الجامعة", 259)]
    kpis = "".join([kpi("Trips completed", "رحلات مكتملة", "route", "2,773", "", '<b class="up">+3.1%</b> ' + t("against last week", "مقارنة بالأسبوع الماضي"), True),
                    kpi("Of the planned trips", "من الرحلات المخططة", "done", "97.9%", "", t("2,833 were planned", "كان المخطط 2,833")),
                    kpi("Buses on the road", "حافلات في الخدمة", "bus", "186", "/ 204", t("11 in the workshop", "11 في الورشة")),
                    kpi("Waiting for approval", "بانتظار الموافقة", "clock", "7", "", '<b class="down">2</b> ' + t("start today", "تبدأ اليوم"))])
    wait = [("T-2048", "Al Noor to Airport", "النور إلى المطار", "Today, 14:30", "اليوم، 14:30", "bad", "Urgent", "عاجل"), ("T-2051", "Harbour to University", "الميناء إلى الجامعة", "Today, 17:00", "اليوم، 17:00", "warn", "Due today", "مستحق اليوم"),
            ("T-2057", "Desert Road to Al Noor", "طريق الصحراء إلى النور", "Tomorrow, 06:15", "غداً، 06:15", "info", "New", "جديد")]
    return "\n".join([
        head(("Good morning, Noura", "صباح الخير يا نورة"), ("Week of 14 to 20 December 2026", "الأسبوع من 14 إلى 20 ديسمبر 2026"), button("Export", "تصدير", "", "download", said("The report was exported.", "تم تصدير التقرير.")) + f'<a class="btn primary" href="transport-trips.html">{icon("plus")}{t("Plan a trip", "تخطيط رحلة")}</a>'),
        pattern("key-figures", "Three to five figures at the top of a dashboard; the most important one has the class 'lead'", f'<section class="kpis" aria-label="Key figures" data-ar-label="المؤشرات الرئيسية">\n{kpis}</section>'),
        '<div class="cols wide-start even">',
        pattern("chart-card", "A chart: write the table, aai-ui.js draws it. data-chart is line, column, bar or share", card(("Planned and completed trips", "الرحلات المخططة والمكتملة"), chart(
            "column", ("Planned and completed trips for each day", "الرحلات المخططة والمكتملة لكل يوم"), [("Day", "اليوم"), ("Planned", "مخططة"), ("Completed", "مكتملة")], [[t(en, ar), str(a), str(b)] for en, ar, a, b in week]), ("Thursday was the busiest day", "كان الخميس أكثر الأيام ازدحاماً"))),
        pattern("work-list", "What waits for the person who signed in, with one action for each entry", card(("Waiting for you", "بانتظارك"), '<ul class="list">' + "".join(
            f'<li>{icon("route")}<div><b>{no}</b> {chip(k, s, sar)}{t(en, ar, "span", "style=display:block")}{t(w, war, "small")}</div><a class="btn small" href="transport-trips.html" data-ar="مراجعة" aria-label="Review {no}" data-ar-label="مراجعة {no}">Review</a></li>' for no, en, ar, w, war, k, s, sar in wait) + "</ul>", None, '<span class="count">7</span>')),
        "</div>", '<div class="cols even">',
        card(("Completed trips by depot", "الرحلات المكتملة حسب المستودع"), chart("bar", ("Completed trips by depot", "الرحلات المكتملة حسب المستودع"), [("Depot", "المستودع"), ("Trips", "الرحلات")], [[t(en, ar), str(v)] for en, ar, v in depots])),
        pattern("share-of-a-whole", "How a whole divides into three or four parts", card(("The fleet now", "حالة الأسطول الآن"), chart("share", ("State of 204 buses", "حالة 204 حافلات"), [("State", "الحالة"), ("Buses", "الحافلات")], [[t("On the road", "في الخدمة"), "186"], [t("In the workshop", "في الورشة"), "11"], [t("Ready", "جاهزة"), "7"]]), ("204 buses", "204 حافلات"))),
        "</div>"])


def transport_trips() -> str:
    data = [("T-2048", "Al Noor", "النور", "Airport", "المطار", "20 Dec 2026, 14:30", "Bus 118", "Salem Omar", "سالم عمر", "pending"), ("T-2047", "Harbour", "الميناء", "Al Noor", "النور", "20 Dec 2026, 13:10", "Bus 042", "Khalid Fares", "خالد فارس", "late"),
            ("T-2046", "University", "الجامعة", "Harbour", "الميناء", "20 Dec 2026, 12:45", "Bus 077", "Rami Adel", "رامي عادل", "road"), ("T-2045", "Airport", "المطار", "Al Noor", "النور", "20 Dec 2026, 12:00", "Bus 131", "Majid Tariq", "ماجد طارق", "road"),
            ("T-2044", "Desert Road", "طريق الصحراء", "Harbour", "الميناء", "20 Dec 2026, 11:20", "Bus 009", "Adnan Bilal", "عدنان بلال", "done"), ("T-2043", "Al Noor", "النور", "University", "الجامعة", "20 Dec 2026, 10:40", "Bus 056", "Samir Haddad", "سمير حداد", "done"),
            ("T-2042", "Harbour", "الميناء", "Airport", "المطار", "20 Dec 2026, 09:15", "Bus 163", "Nabil Yasin", "نبيل ياسين", "off"), ("T-2041", "Airport", "المطار", "Desert Road", "طريق الصحراء", "20 Dec 2026, 08:30", "Bus 024", "Fadi Mansour", "فادي منصور", "done"),
            ("T-2040", "University", "الجامعة", "Al Noor", "النور", "20 Dec 2026, 07:50", "Bus 098", "Hani Jaber", "هاني جابر", "done"), ("T-2039", "Al Noor", "النور", "Harbour", "الميناء", "20 Dec 2026, 07:10", "Bus 115", "Bassam Reda", "بسام رضا", "done")]
    states = {"pending": ("warn", "Waiting for approval", "بانتظار الموافقة"), "late": ("bad", "Late", "متأخرة"), "road": ("info", "On the road", "في الطريق"), "done": ("good", "Completed", "مكتملة"), "off": ("", "Cancelled", "ملغاة")}

    def sort(en: str, ar: str) -> str:
        return f'<th scope="col"><button type="button" data-sort>{t(en, ar)}{icon("sort")}</button></th>'
    rows = "\n".join(
        f'  <tr><td><input type="checkbox" aria-label="Select {no}" data-ar-label="تحديد {no}"></td><td><a href="#{no}"><b>{no}</b></a></td><td><span>{t(a, aar)} {icon("next", "turn")} {t(b, bar_)}</span></td><td class="num"><span class="ltr">{when}</span></td>'
        f'<td>{t(bus, "الحافلة " + bus[4:])}</td><td>{t(who, whar)}</td><td data-key="{st}">{chip(*states[st])}</td><td class="end"><button type="button" class="btn icon small plain" data-open="trip" aria-label="Details of {no}" data-ar-label="تفاصيل {no}">{icon("eye")}</button></td></tr>'
        for no, a, aar, b, bar_, when, bus, who, whar, st in data)
    grid = f"""<section class="card flush"><div class="toolbar">
<div class="field grow">{t("Search", "بحث", "label", 'for="find"')}<span class="with">{icon("search")}<input id="find" type="search" data-search="trips"></span></div>
<div class="field">{t("State", "الحالة", "label", 'for="state"')}<select id="state" data-filter="trips" data-col="6">{t("All", "الكل", "option", 'value=""')}{"".join(t(v[1], v[2], "option", f'value="{k}"') for k, v in states.items())}</select></div>
<div class="field">{t("From", "من تاريخ", "label", 'for="from"')}<input id="from" type="date" value="2026-12-20"></div>{button("Save this view", "حفظ هذا العرض", "", "save", said("The view was saved.", "تم حفظ العرض."))}</div>
<div class="bulk" data-bulk="trips" hidden><b data-chosen></b>{button("Approve", "موافقة", "small primary", "check", said("The trips were approved.", "تمت الموافقة على الرحلات."))}{button("Export", "تصدير", "small", "download", said("The trips were exported.", "تم تصدير الرحلات."))}</div>
<div class="scroll"><table class="cards" id="trips" data-table data-page-size="8">
 <thead><tr><th scope="col"><input type="checkbox" aria-label="Select all" data-ar-label="تحديد الكل"></th>{sort("Trip", "الرحلة")}{sort("Route", "المسار")}{sort("Start", "الانطلاق")}{sort("Bus", "الحافلة")}{sort("Driver", "السائق")}{sort("State", "الحالة")}<th scope="col"><span class="sr" data-ar="إجراءات">Actions</span></th></tr></thead>
 <tbody>
{rows}
 </tbody>
</table></div>
<div class="empty" data-empty="trips" hidden>{icon("search")}{t("No trip fits", "لا توجد رحلة مطابقة", "h2")}{t("Change the search or choose another state.", "غيّر البحث أو اختر حالة أخرى.", "p")}</div>
<div class="pager"><span role="status" data-count="trips"></span><div class="row" data-pages="trips">{button("Previous", "السابق", "small")}{button("Next", "التالي", "small")}</div></div></section>"""
    drawer = f"""<dialog class="drawer" id="trip" aria-labelledby="trip-title"><header><div>{t("Trip T-2048", "الرحلة T-2048", "h2", 'id="trip-title"')}{chip("warn", "Waiting for approval", "بانتظار الموافقة")}</div><button type="button" class="btn icon plain" data-close aria-label="Close" data-ar-label="إغلاق">{icon("close")}</button></header>
<dl class="facts"><div>{t("From", "من", "dt")}{t("Al Noor", "النور", "dd")}</div><div>{t("To", "إلى", "dt")}{t("Airport", "المطار", "dd")}</div><div>{t("Start", "الانطلاق", "dt")}<dd><span class="ltr">20 Dec 2026, 14:30</span></dd></div><div>{t("Passengers", "الركاب", "dt")}<dd>38 / 45</dd></div></dl>
<footer>{button("Send back", "إعادة", "", "", 'data-close')}{button("Approve", "موافقة", "primary", "check", 'data-close ' + said("Trip T-2048 was approved.", "تمت الموافقة على الرحلة T-2048."))}</footer></dialog>"""
    return "\n".join([head(("Trips", "الرحلات"), ("10 trips on 20 December 2026", "10 رحلات في 20 ديسمبر 2026"), button("Import", "استيراد", "", "upload", said("Choose a file to import.", "اختر ملفاً للاستيراد.")) + button("Plan a trip", "تخطيط رحلة", "primary", "plus", 'data-open="trip"'), (("Overview", "نظرة عامة"), ("Trips", "الرحلات"))),
                      pattern("data-table", "A table with search, filter, sorting, selection, bulk actions, pages and cards on a phone", grid), pattern("drawer", "Details at the side without leaving the list", drawer)])


def hospital_dashboard() -> str:
    beds = [("Internal medicine", "الباطنية", 34, 40), ("Surgery", "الجراحة", 27, 30), ("Children", "الأطفال", 15, 24), ("Maternity", "الولادة", 17, 18)]
    visits = [("09:00", "F-30418", "Mariam Adel", "مريم عادل", "Dr. Salem Nasser", "د. سالم ناصر", "good", "Arrived", "وصل"), ("09:20", "F-28871", "Hassan Omar", "حسن عمر", "Dr. Reem Tariq", "د. ريم طارق", "info", "With the doctor", "عند الطبيب"),
              ("09:40", "F-31005", "Aisha Karim", "عائشة كريم", "Dr. Salem Nasser", "د. سالم ناصر", "warn", "Allergy: penicillin", "حساسية: بنسلين"), ("10:00", "F-29530", "Yasin Fares", "ياسين فارس", "Dr. Reem Tariq", "د. ريم طارق", "", "Expected", "متوقع")]
    hours = [("08", 6, 5), ("09", 11, 10), ("10", 14, 12), ("11", 12, 11), ("12", 7, 6), ("13", 5, 4), ("14", 9, 0)]
    meters = "".join(f'<div><div class="row apart">{t(en, ar)}<b class="num">{b - a} {t("free", "شاغر")}</b></div><span class="meter" role="img" aria-label="{en}: {a} of {b} beds in use" data-ar-label="{ar}: {a} من {b} سريراً مشغولة"><i style="inline-size:{a / b * 100:.0f}%"></i></span></div>' for en, ar, a, b in beds)
    return "\n".join([
        head(("Today in the hospital", "اليوم في المستشفى"), ("Sunday, 20 December 2026, 13:30", "الأحد 20 ديسمبر 2026، 13:30"), f'<a class="btn primary" href="hospital-registration.html">{icon("plus")}{t("Register patient", "تسجيل مريض")}</a>'),
        pattern("banner", "A message that concerns the whole page: class info (none), good, warn or bad", f'<div class="banner warn" role="status">{icon("warn")}<div><b data-ar="الولادة: سرير شاغر واحد">Maternity has one free bed</b> {t("Two admissions are planned before 18:00.", "هناك حالتا دخول مخططتان قبل الساعة 18:00.")}</div><a class="btn small" href="#beds" data-ar="عرض الأسرّة">See beds</a></div>'),
        '<section class="kpis" aria-label="Key figures" data-ar-label="المؤشرات الرئيسية">' + kpi("Appointments", "المواعيد", "calendar", "64", "", t("48 have arrived", "وصل 48")) + kpi("Admissions", "حالات الدخول", "building", "12", "", t("9 discharges", "9 حالات خروج")) + kpi("Free beds", "أسرّة شاغرة", "box", "19", "/ 112", t("93 in use", "93 مشغولة")) + kpi("Results to read", "نتائج للمراجعة", "file", "9", "", '<b class="down">3</b> ' + t("urgent", "عاجلة")) + "</section>",
        '<div class="cols wide-start even">', card(("Next appointments", "المواعيد القادمة"), '<ul class="list">' + "".join(
            f'<li><b class="num">{h}</b><div class="who"><span class="avatar" aria-hidden="true">{en.split()[0][0]}{en.split()[1][0]}</span><span>{t(en, ar)}<small>{no} · {t(d, dar)}</small></span></div>{chip(k, s, sar)}</li>' for h, no, en, ar, d, dar, k, s, sar in visits) + "</ul>", None, f'<a href="#appointments" data-ar="كل المواعيد">All appointments</a>'),
        pattern("meters", "How full or how far something is, for a few things of the same kind", card(("Beds by ward", "الأسرّة حسب الجناح"), f'<div class="stack">{meters}</div>')), "</div>",
        card(("Appointments by hour", "المواعيد حسب الساعة"), chart("column", ("Planned appointments and arrivals by hour", "المواعيد المخططة والوصول حسب الساعة"), [("Hour", "الساعة"), ("Planned", "مخططة"), ("Arrived", "وصلوا")], [[h, str(a), str(b)] for h, a, b in hours]), ("Most patients come at 10", "أكثر المرضى يصلون الساعة 10"))])


def hospital_registration() -> str:
    text, tel = '<input {id} type="text" autocomplete="off">', '<input {id} type="tel" inputmode="tel" dir="ltr">'
    steps = pattern("steps", "Where a person is in a form with several steps", f'<ol class="steps" tabindex="0" aria-label="Steps" data-ar-label="الخطوات"><li class="done">{t("Identity", "الهوية")}</li><li aria-current="step">{t("Contact and insurance", "التواصل والتأمين")}</li><li>{t("Medical notes", "ملاحظات طبية")}</li><li>{t("Check and save", "مراجعة وحفظ")}</li></ol>')
    form = f"""<form class="stack" data-check data-toast="Saved. Next: medical notes." data-toast-ar="تم الحفظ. التالي: الملاحظات الطبية.">
<section class="card"><header>{t("Contact", "بيانات التواصل", "h2")}<p>{t("Fields with * are needed", "الحقول المميزة بعلامة * مطلوبة")}</p></header><div class="fields">
{field("phone", "Mobile phone", "الهاتف المتحرك", tel, True, ("With the country code, e.g. +971 50 555 0134", "مع رمز الدولة، مثال: ‎+971 50 555 0134"))}{field("mail", "E-mail", "البريد الإلكتروني", '<input {id} type="email" dir="ltr" autocomplete="off">')}{field("city", "City", "المدينة", "<select {id}>" + options(("Choose…", "اختر…"), ("Dubai", "دبي"), ("Sharjah", "الشارقة"), ("Abu Dhabi", "أبوظبي")) + "</select>", True)}{field("language", "Preferred language", "اللغة المفضلة", "<select {id}>" + options(("Choose…", "اختر…"), ("Arabic", "العربية"), ("English", "الإنجليزية")) + "</select>")}{field("address", "Address", "العنوان", '<textarea {id} rows="2"></textarea>', wide=True)}</div></section>
<section class="card"><header>{t("Insurance", "التأمين", "h2")}</header><div class="fields">
  <fieldset class="field wide"><legend class="label sr" data-ar="طريقة الدفع">How the patient pays</legend><div class="choices"><label class="choice"><input type="radio" name="pays" value="insurance" checked><span><b data-ar="شركة تأمين">Insurance company</b>{t("We send the invoice", "نرسل الفاتورة إليها", "small")}</span></label><label class="choice"><input type="radio" name="pays" value="self"><span><b data-ar="المريض">The patient</b>{t("Payment at the desk", "الدفع عند الاستقبال", "small")}</span></label><label class="choice"><input type="radio" name="pays" value="employer"><span><b data-ar="جهة العمل">The employer</b>{t("With a letter", "برسالة من جهة العمل", "small")}</span></label></div></fieldset>
{field("policy", "Policy number", "رقم الوثيقة", text, True)}{field("until", "Valid until", "صالح حتى", '<input {id} type="date">', True)}{field("share", "Share of the patient", "نسبة تحمّل المريض", '<span class="with"><input {id} type="number" min="0" max="100" value="20"><span class="unit">%</span></span>')}
  <div class="field"><span class="label" data-ar="بطاقة التأمين">Insurance card</span><label class="drop">{icon("upload")}<span data-ar="اختر ملفاً أو أفلته هنا">Choose a file or drop it here</span>{t("PDF or picture, at most 10 MB", "PDF أو صورة، 10 ميغابايت كحد أقصى", "small")}<input class="sr" type="file" accept=".pdf,image/*"></label></div>
  <label class="switch wide"><input type="checkbox" role="switch" checked>{t("Send reminders by text message", "إرسال التذكيرات برسالة نصية")}</label></div>
<footer><a class="btn" href="hospital-dashboard.html" data-ar="رجوع">Back</a>{button("Save as a draft", "حفظ كمسودة", "", "", said("The draft was saved.", "تم حفظ المسودة."))}<button class="btn primary">{t("Save and continue", "حفظ ومتابعة")}</button></footer></section></form>"""
    side = card(("Patient", "المريض"), f'<div class="stack"><div class="who"><span class="avatar" aria-hidden="true">AK</span><span>{t("Aisha Karim", "عائشة كريم")}<small>F-31005 · <span class="ltr">4 Mar 1988</span></small></span></div><div class="banner bad">{icon("warn")}<div><b data-ar="حساسية: بنسلين">Allergy: penicillin</b></div></div>{t("Name, birth date and warnings stay in view during the whole registration.", "يبقى الاسم وتاريخ الميلاد والتحذيرات ظاهرة أثناء التسجيل.", "p", "class=quiet")}</div>')
    return "\n".join([head(("Register patient", "تسجيل مريض"), ("Step 2 of 4", "الخطوة 2 من 4"), "", (("Today", "اليوم"), ("Register patient", "تسجيل مريض"))), steps, '<div class="cols wide-start">',
                      pattern("form", "A form in groups: labels, needed fields, help, choices, upload, switch; data-check shows what is wrong at each field", form), side, "</div>"])


def erp_order() -> str:
    lines = [("Steel pipe 40 mm", "أنبوب فولاذ 40 مم", "120", "85.00", "10,200.00"), ("Valve DN50", "صمام DN50", "24", "310.00", "7,440.00"), ("Seal set", "طقم موانع تسرب", "60", "18.50", "1,110.00")]
    flow = [("Draft", "مسودة", "done"), ("Submitted", "مقدَّم", "done"), ("Manager", "المدير", "done"), ("Finance", "المالية", "now"), ("Approved", "معتمد", ""), ("Issued", "صادر", ""), ("Completed", "مكتمل", "")]
    way = "".join(f"<li{' class=done' if s == 'done' else ' aria-current=step' if s else ''}>{t(en, ar)}</li>" for en, ar, s in flow)
    trail = [("done", "Approved by the manager", "وافق المدير", "Faisal Amer", "فيصل عامر", "19 Dec 2026, 16:05", "Needed for the pump station.", "مطلوب لمحطة الضخ."), ("done", "Submitted", "تم التقديم", "Rana Sami", "رنا سامي", "19 Dec 2026, 11:20", "", ""), ("done", "Created", "تم الإنشاء", "Rana Sami", "رنا سامي", "19 Dec 2026, 10:42", "", "")]
    return "\n".join([
        head(("Purchase order PO-1187", "أمر الشراء PO-1187"), ("Gulf Pipe Trading, for the pump station", "شركة الخليج لتجارة الأنابيب، لمحطة الضخ"), button("Print", "طباعة", "", "print", said("Use the print window of the browser.", "استخدم نافذة الطباعة في المتصفح.")) + button("Send back", "إعادة", "", "", 'data-open="back"') + button("Approve", "موافقة", "primary", "check", said("PO-1187 was approved and goes to issue.", "تمت الموافقة على PO-1187 وسيتم إصداره.")), (("Purchasing", "المشتريات"), ("Purchase orders", "أوامر الشراء"), ("PO-1187", "PO-1187"))),
        pattern("workflow", "All states of a process with the current one; show only the actions that this person may take now", f'<section class="card"><ol class="flow" tabindex="0" aria-label="State of the order" data-ar-label="حالة الأمر">{way}</ol></section>'),
        '<div class="cols wide-start">', '<div class="stack" style="gap:1.2rem">',
        pattern("record-facts", "The fields of one record for reading", card(("Order", "الأمر"), f'<dl class="facts"><div>{t("Supplier", "المورد", "dt")}{t("Gulf Pipe Trading", "الخليج لتجارة الأنابيب", "dd")}</div><div>{t("Cost centre", "مركز التكلفة", "dt")}<dd>4100</dd></div><div>{t("Delivery", "التسليم", "dt")}<dd><span class="ltr">12 Jan 2027</span></dd></div><div>{t("Payment", "الدفع", "dt")}{t("30 days", "30 يوماً", "dd")}</div></dl>', None, chip("warn", "Waits for finance", "بانتظار المالية"))),
        '<section class="card flush"><header>' + t("Lines", "البنود", "h2") + '</header><div class="scroll">' + table([("Item", "الصنف"), ("Quantity", "الكمية"), ("Price, AED", "السعر، درهم"), ("Amount, AED", "المبلغ، درهم")], [[t(en, ar), q, p, a] for en, ar, q, p, a in lines] + [[t("Total", "الإجمالي", "b"), "", "", "<b>18,750.00</b>"]], 'class="cards" id="lines" data-table', (1, 2, 3)) + "</div></section>", "</div>",
        '<div class="stack" style="gap:1.2rem">', card(("Budget of 4100", "ميزانية 4100"), f'<div class="stack"><strong class="num" style="font-size:1.6rem">AED 61,250</strong><span class="meter" role="img" aria-label="69 percent used" data-ar-label="تم استخدام 69 بالمئة"><i style="inline-size:69%"></i></span>{t("Left of 200,000 for the year. This order takes 18,750.", "المتبقي من 200,000 لهذا العام. هذا الأمر يستهلك 18,750.", "p", "class=quiet")}</div>'),
        pattern("history", "Who did what and when, newest first", card(("Approval history", "سجل الموافقات"), '<ol class="trail">' + f'<li class="now"><b data-ar="بانتظار المالية">Waits for finance</b><small style="display:block">{t("Huda Karim, since 19 Dec 2026", "هدى كريم، منذ 19 ديسمبر 2026")}</small></li>' + "".join(
            f'<li class="{k}">{t(en, ar, "b")}<small style="display:block">{t(w, war)} · <span class="ltr">{at}</span></small>{t(c, car, "p") if c else ""}</li>' for k, en, ar, w, war, at, c, car in trail) + "</ol>")), "</div></div>",
        pattern("dialog", "A question before something happens that others notice; the safe button stands first", f"""<dialog id="back" aria-labelledby="back-title"><header>{t("Send PO-1187 back?", "إعادة الأمر PO-1187؟", "h2", 'id="back-title"')}<button type="button" class="btn icon plain" data-close aria-label="Close" data-ar-label="إغلاق">{icon("close")}</button></header>
{field("why", "What must change", "ما الذي يجب تغييره", '<textarea {id} rows="3"></textarea>', True, ("Rana Sami gets this text.", "سيصل هذا النص إلى رنا سامي."))}<footer>{button("Cancel", "إلغاء", "", "", "data-close")}{button("Send back", "إعادة", "danger", "", "data-close " + said("PO-1187 was sent back.", "تمت إعادة PO-1187."))}</footer></dialog>""")])


def crm_pipeline() -> str:
    lanes = [("New", "جديد", "46,000", [("Palm Foods", "نخيل للأغذية", "Cold store", "مخزن تبريد", "28,000", "Call today", "اتصال اليوم", "warn"), ("Blue Dune Hotels", "فنادق الكثبان الزرقاء", "Linen service", "خدمة البياضات", "18,000", "Mail on Monday", "رسالة يوم الاثنين", "")]),
             ("Qualified", "مؤهل", "95,500", [("Majlis Interiors", "مجلس للديكور", "Show room", "صالة عرض", "61,500", "Visit on 22 Dec", "زيارة 22 ديسمبر", "info"), ("Sahra Clinics", "عيادات صحراء", "Waiting area", "منطقة الانتظار", "34,000", "No next step", "لا توجد خطوة تالية", "bad")]),
             ("Offer sent", "تم إرسال العرض", "120,000", [("Qamar Schools", "مدارس القمر", "Class rooms", "قاعات دراسية", "120,000", "Answer due 23 Dec", "الرد متوقع 23 ديسمبر", "info")]),
             ("Won in December", "تم الفوز في ديسمبر", "74,000", [("Reef Logistics", "ريف للخدمات اللوجستية", "Office", "مكتب", "74,000", "Contract signed", "تم توقيع العقد", "good")])]
    board = "".join(f'<section class="lane"><header>{t(en, ar, "h2")}<b class="num">{s}</b></header>' + "".join(
        f'<a class="card" href="#{en2.split()[0].lower()}"><b data-ar="{ar2}">{en2}</b>{t(what, whar, "small")}<span class="row apart"><b class="num">AED {v}</b>{chip(k, n, nar)}</span></a>' for en2, ar2, what, whar, v, n, nar, k in cards) + "</section>" for en, ar, s, cards in lanes)
    return "\n".join([
        head(("Pipeline", "مسار المبيعات"), ("Six opportunities, one without a next step", "ست فرص، إحداها بلا خطوة تالية"), f'<div class="group"><button type="button" class="btn" aria-pressed="true">{t("Board", "لوحة")}</button><button type="button" class="btn" aria-pressed="false">{t("Table", "جدول")}</button></div>' + button("New opportunity", "فرصة جديدة", "primary", "plus", said("The form for a new opportunity opens here.", "هنا يفتح نموذج فرصة جديدة."))),
        '<section class="kpis" aria-label="Key figures" data-ar-label="المؤشرات الرئيسية">' + kpi("Open pipeline", "الفرص المفتوحة", "flag", "261,500", "AED", t("5 opportunities", "5 فرص"), True) + kpi("New leads", "عملاء محتملون جدد", "star", "18", "", '<b class="up">+5</b> ' + t("against November", "مقارنة بنوفمبر")) + kpi("Won of decided", "نسبة الفوز", "trend", "32%", "", t("last 90 days", "آخر 90 يوماً")) + kpi("Follow-ups today", "متابعات اليوم", "phone", "4", "", t("1 is late", "واحدة متأخرة")) + "</section>",
        pattern("board", "Records as cards in columns, one column for each state (kanban)", f'<div class="board">{board}</div>'),
        '<div class="cols even">', card(("From lead to contract", "من العميل المحتمل إلى العقد"), chart("bar", ("Opportunities that reached each stage in 90 days", "الفرص التي وصلت إلى كل مرحلة خلال 90 يوماً"), [("Stage", "المرحلة"), ("Opportunities", "الفرص")], [[t("New", "جديد"), "56"], [t("Qualified", "مؤهل"), "38"], [t("Offer sent", "عرض مرسل"), "25"], [t("Won", "فوز"), "8"]]), ("Last 90 days", "آخر 90 يوماً")),
        card(("Latest contacts", "آخر جهات التواصل"), '<ul class="list">' + "".join(f'<li>{icon(s)}<div><b data-ar="{ar}">{en}</b>{t(w, war, "small", "style=display:block")}</div><small>{t(at, atar)}</small></li>' for s, en, ar, w, war, at, atar in [("phone", "Qamar Schools", "مدارس القمر", "Asked for a second offer", "طلبوا عرضاً ثانياً", "11:40", "11:40"), ("mail", "Majlis Interiors", "مجلس للديكور", "Sent the floor plan", "أرسلوا مخطط الطابق", "09:15", "09:15"), ("users", "Reef Logistics", "ريف للخدمات اللوجستية", "Meeting about the contract", "اجتماع بشأن العقد", "Yesterday", "أمس")]) + "</ul>"), "</div>"])


def booking_calendar() -> str:
    days = [("Sun", "الأحد"), ("Mon", "الاثنين"), ("Tue", "الثلاثاء"), ("Wed", "الأربعاء"), ("Thu", "الخميس"), ("Fri", "الجمعة"), ("Sat", "السبت")]
    events = {13: [("Group, 12 rooms", "مجموعة، 12 غرفة", "")], 15: [("Wedding hall", "قاعة أفراح", " two")], 17: [("Conference", "مؤتمر", "")], 18: [("Conference", "مؤتمر", "")], 20: [("Haddad family", "عائلة حداد", ""), ("Spa day", "يوم السبا", " two")], 22: [("Tour bus arrives", "وصول حافلة سياحية", "")], 24: [("Dinner, 80 guests", "عشاء، 80 ضيفاً", " two")], 26: [("Group, 20 rooms", "مجموعة، 20 غرفة", "")]}
    cells = ""
    for week in range(5):
        cells += "<tr>"
        for day in range(7):
            n = week * 7 + day - 1  # December 2026 starts on a Tuesday
            inside = f'<b>{n}</b>' + "".join(f'<a class="event{c}" href="#d{n}" data-ar="{ar}">{en}</a>' for en, ar, c in events.get(n, [])) if 1 <= n <= 31 else ""
            cells += f'<td{" class=today" if n == 20 else ""}>{inside}</td>'
        cells += "</tr>\n"
    month = f'<div class="scroll"><table class="month" style="min-inline-size:44rem"><thead><tr>{"".join(t(en, ar, "th", "scope=col") for en, ar in days)}</tr></thead><tbody>\n{cells}</tbody></table></div>'
    arrivals = [("Haddad family", "عائلة حداد", "Sea view, 3 nights", "إطلالة بحرية، 3 ليالٍ", "good", "Room ready", "الغرفة جاهزة"), ("Lina Farah", "لينا فرح", "Garden room, 1 night", "غرفة حديقة، ليلة واحدة", "warn", "Passport missing", "الجواز ناقص"), ("Tariq Aziz", "طارق عزيز", "Suite, 5 nights", "جناح، 5 ليالٍ", "info", "Arrives 18:00", "الوصول 18:00")]
    return "\n".join([
        head(("December 2026", "ديسمبر 2026"), ("Bookings and events of the house", "حجوزات وفعاليات المنشأة"), f'<button type="button" class="btn icon" aria-label="Month before" data-ar-label="الشهر السابق">{icon("back", "turn")}</button><button type="button" class="btn icon" aria-label="Next month" data-ar-label="الشهر التالي">{icon("next", "turn")}</button>' + button("New booking", "حجز جديد", "primary", "plus", 'data-open="new-booking"')),
        '<div class="cols wide-start">', pattern("calendar", "A month with events; the second kind of event has the class 'two'", f'<section class="card flush">{month}</section>'),
        '<div class="stack" style="gap:1.2rem">' + card(("Arrivals today", "الوصول اليوم"), '<ul class="list">' + "".join(f'<li><span class="avatar" aria-hidden="true">{en.split()[0][0]}{en.split()[1][0].upper()}</span><div><b data-ar="{ar}">{en}</b>{t(r, rar, "small", "style=display:block")}</div>{chip(k, s, sar)}</li>' for en, ar, r, rar, k, s, sar in arrivals) + "</ul>", None, '<span class="count">3</span>'),
        card(("Rooms tonight", "الغرف الليلة"), chart("share", ("State of 96 rooms", "حالة 96 غرفة"), [("State", "الحالة"), ("Rooms", "الغرف")], [[t("Occupied", "مشغولة"), "71"], [t("Reserved", "محجوزة"), "14"], [t("Free", "شاغرة"), "11"]])) + "</div></div>",
        f'<dialog id="new-booking" aria-labelledby="nb"><form data-check data-toast="The booking was saved." data-toast-ar="تم حفظ الحجز."><header>{t("New booking", "حجز جديد", "h2", "id=nb")}<button type="button" class="btn icon plain" data-close aria-label="Close" data-ar-label="إغلاق">{icon("close")}</button></header><div class="fields">'
        + field("arrive", "Arrival", "الوصول", '<input {id} type="date">', True) + field("nights", "Nights", "الليالي", '<input {id} type="number" min="1" max="60" value="2">', True) + field("guest", "Guest", "الضيف", '<input {id} type="text">', True, None, True)
        + f'</div><footer>{button("Cancel", "إلغاء", "", "", "data-close")}<button class="btn primary">{t("Save booking", "حفظ الحجز")}</button></footer></form></dialog>'])


def bank_report() -> str:
    months = [("Jul", "يوليو", 4.2, 3.6), ("Aug", "أغسطس", 4.0, 3.9), ("Sep", "سبتمبر", 4.6, 3.8), ("Oct", "أكتوبر", 5.1, 4.2), ("Nov", "نوفمبر", 4.8, 4.5), ("Dec", "ديسمبر", 5.3, 4.1)]
    rows = [("18 Dec 2026", "Harbour Contracting", "الميناء للمقاولات", "Invoice 2291", "الفاتورة 2291", "+640,000.00", "good", "Booked", "مقيّدة"), ("18 Dec 2026", "Payroll December", "رواتب ديسمبر", "214 payments", "214 دفعة", "−1,120,000.00", "warn", "Second approval", "موافقة ثانية"),
            ("17 Dec 2026", "Desert Solar", "الصحراء للطاقة الشمسية", "Invoice 2288", "الفاتورة 2288", "+385,500.00", "good", "Booked", "مقيّدة"), ("16 Dec 2026", "City Utilities", "مرافق المدينة", "November", "نوفمبر", "−72,340.00", "good", "Booked", "مقيّدة"), ("15 Dec 2026", "Unknown receiver", "مستفيد غير معروف", "Stopped by the limit", "أوقفها الحد", "−250,000.00", "bad", "Refused", "مرفوضة")]
    total_in, total_out = sum(m[2] for m in months), sum(m[3] for m in months)
    return "\n".join([
        head(("Cash flow", "التدفق النقدي"), ("July to December 2026, all accounts in AED", "من يوليو إلى ديسمبر 2026، جميع الحسابات بالدرهم"), button("Export", "تصدير", "", "download", said("The report was exported.", "تم تصدير التقرير.")) + button("Schedule", "جدولة", "", "calendar", said("The report comes every Monday.", "سيصل التقرير كل يوم اثنين.")), (("Analysis", "التحليل"), ("Cash flow", "التدفق النقدي"))),
        pattern("filter-row", "Filters in one row above everything they change", f'<section class="card"><div class="fields three"><div class="field">{t("Period", "الفترة", "label", "for=period")}<select id="period">{t("Last six months", "آخر ستة أشهر", "option")}{t("This year", "هذا العام", "option")}</select></div><div class="field">{t("Account", "الحساب", "label", "for=account")}<select id="account">{t("All accounts", "جميع الحسابات", "option")}{t("Operations", "العمليات", "option")}{t("Payroll", "الرواتب", "option")}</select></div><div class="field">{t("Compare with", "المقارنة مع", "label", "for=compare")}<select id="compare">{t("Nothing", "بدون", "option")}{t("The year before", "العام السابق", "option")}</select></div></div></section>'),
        '<section class="kpis" aria-label="Key figures" data-ar-label="المؤشرات الرئيسية">' + kpi("Received", "المقبوضات", "download", f"{total_in:.1f}", "M", t("six months", "ستة أشهر")) + kpi("Paid", "المدفوعات", "upload", f"{total_out:.1f}", "M", t("six months", "ستة أشهر")) + kpi("Left over", "الفائض", "money", f"{total_in - total_out:.1f}", "M", t("highest in December: 1.2 M", "الأعلى في ديسمبر: 1.2 مليون"), True) + "</section>",
        card(("More came in than went out in every month", "المقبوضات أعلى من المدفوعات في كل شهر"), chart("line", ("Money received and paid by month, in million AED", "المقبوضات والمدفوعات حسب الشهر بملايين الدراهم"), [("Month", "الشهر"), ("Received", "المقبوضات"), ("Paid", "المدفوعات")], [[t(en, ar), f"{a:.1f}", f"{b:.1f}"] for en, ar, a, b in months], 'data-digits="1"'), ("Million AED", "مليون درهم")),
        '<section class="card flush"><header>' + t("Latest movements", "آخر الحركات", "h2") + '</header><div class="scroll">' + table([("Date", "التاريخ"), ("Partner", "الطرف"), ("Reference", "المرجع"), ("State", "الحالة"), ("Amount, AED", "المبلغ، درهم")], [[f'<span class="ltr">{d}</span>', t(en, ar, "b"), t(r, rar), chip(k, s, sar), f'<span class="ltr">{a}</span>'] for d, en, ar, r, rar, a, k, s, sar in rows], 'class="cards" id="moves" data-table', (4,)) + "</div></section>"])


def components() -> str:
    buttons = pattern("buttons", "One primary button on a page; danger for what destroys; plain for minor actions", f"""<div class="row">{button("Save", "حفظ", "primary", "save", said("Saved.", "تم الحفظ."))}{button("Secondary", "ثانوي")}{button("Quiet", "هادئ", "plain")}{button("Delete", "حذف", "danger", "trash", 'data-open="sure"')}{button("Not possible", "غير متاح", "", "", "disabled")}<button type="button" class="btn primary" aria-busy="true" data-ar="جارٍ الحفظ…">Saving…</button>{button("Small", "صغير", "small")}<button type="button" class="btn icon hint" aria-label="Copy" data-ar-label="نسخ">{icon("copy")}<span role="tooltip" data-ar="نسخ الرابط">Copy the link</span></button></div>""")
    fields = pattern("fields", "Every kind of field, and how a field looks when it is wrong, closed or only for reading", '<form class="fields three" data-check data-toast="All fields are fine." data-toast-ar="جميع الحقول صحيحة.">\n' + "".join([
        field("f-text", "Text", "نص", '<input {id} type="text" placeholder="e.g. Al Noor" data-ar-placeholder="مثال: النور">', True, ("Help stands below the field.", "نص المساعدة أسفل الحقل.")), field("f-number", "Number", "رقم", '<span class="with"><input {id} type="number" min="1" max="60" value="12"><span class="unit">kg</span></span>'),
        field("f-pass", "Password", "كلمة المرور", '<input {id} type="password" autocomplete="new-password">'), field("f-date", "Date", "التاريخ", '<input {id} type="date" value="2026-12-20">'), field("f-time", "Time", "الوقت", '<input {id} type="time" value="14:30">'),
        field("f-select", "Choice", "اختيار", "<select {id}>" + options(("Choose…", "اختر…"), ("First", "الأول"), ("Second", "الثاني")) + "</select>", True), field("f-search", "Suggestions", "اقتراحات", '<input {id} type="text" list="places"><datalist id="places"><option value="Al Noor"><option value="Airport"></datalist>'),
        '<div class="field"><label for="f-wrong" data-ar="خطأ">Wrong value</label><input id="f-wrong" type="email" value="noura@" aria-invalid="true" aria-describedby="f-wrong-wrong"><small class="wrong" id="f-wrong-wrong">' + icon("error") + '<span data-ar="أدخل بريداً مثل name@example.com">Enter an address like name@example.com</span></small></div>\n',
        field("f-read", "Only for reading", "للقراءة فقط", '<input {id} type="text" value="PO-1187" readonly>'), field("f-long", "Long text", "نص طويل", '<textarea {id} rows="2"></textarea>', wide=True)])
        + f"""<fieldset class="field"><legend class="label" data-ar="عدة خيارات">Several choices</legend><div class="checks"><label class="check"><input type="checkbox" checked>{t("Morning", "صباحاً")}</label><label class="check"><input type="checkbox">{t("Evening", "مساءً")}</label></div></fieldset>
<fieldset class="field"><legend class="label" data-ar="خيار واحد">One choice</legend><div class="checks"><label class="check"><input type="radio" name="one" checked>{t("Yes", "نعم")}</label><label class="check"><input type="radio" name="one">{t("No", "لا")}</label></div></fieldset>
<label class="switch"><input type="checkbox" role="switch" checked>{t("On or off", "تشغيل أو إيقاف")}</label><div class="wide"><button class="btn primary">{t("Check the form", "فحص النموذج")}</button></div></form>""")
    states = pattern("states", "Status words with a colour: good, warn, bad, info or none", f'<div class="row">{chip("good", "Completed", "مكتمل")}{chip("warn", "Waiting", "بانتظار")}{chip("bad", "Refused", "مرفوض")}{chip("info", "On the way", "في الطريق")}{chip("", "Draft", "مسودة")}<span class="chip tag" data-ar="وسم">Tag</span><span class="count">12</span></div>')
    banners = "".join(f'<div class="banner {k}">{icon(s)}<div>{t(en, ar)}</div></div>' for k, s, en, ar in [("", "info", "The timetable changes on 1 January.", "يتغير جدول المواعيد في 1 يناير."), ("good", "done", "All changes were saved.", "تم حفظ جميع التغييرات."), ("warn", "warn", "The licence ends in 12 days.", "تنتهي الرخصة خلال 12 يوماً."), ("bad", "error", "The server did not answer. Your text is still here.", "لم يستجب الخادم. النص الذي كتبته ما زال هنا.")])
    tabs = pattern("tabs", "Two to six views of the same thing", f"""<div class="stack"><div class="tabs" role="tablist" aria-label="Record" data-ar-label="السجل"><button type="button" role="tab" id="t1" aria-controls="p1" aria-selected="true" data-ar="تفاصيل">Details</button><button type="button" role="tab" id="t2" aria-controls="p2" aria-selected="false" data-ar="ملفات">Files</button><button type="button" role="tab" id="t3" aria-controls="p3" aria-selected="false" data-ar="السجل">History</button></div>
<div role="tabpanel" id="p1" aria-labelledby="t1">{t("The first tab shows what people need most.", "تعرض علامة التبويب الأولى ما يحتاجه الناس أكثر.", "p")}</div><div role="tabpanel" id="p2" aria-labelledby="t2" hidden>{t("Two files.", "ملفان.", "p")}</div><div role="tabpanel" id="p3" aria-labelledby="t3" hidden>{t("Created on 19 December.", "أُنشئ في 19 ديسمبر.", "p")}</div></div>""")
    folds = pattern("folded-text", "Text that few people need (accordion)", "".join(f'<details class="fold"{" open" if i == 0 else ""}><summary>{t(q, qar)}{icon("down")}</summary><div>{t(a, aar)}</div></details>' for i, (q, qar, a, aar) in enumerate([("Who can approve a trip?", "من يمكنه الموافقة على رحلة؟", "The head of the depot, or the substitute.", "رئيس المستودع أو من ينوب عنه."), ("Can a trip be moved?", "هل يمكن تأجيل رحلة؟", "Yes, until one hour before it starts.", "نعم، حتى ساعة واحدة قبل انطلاقها.")])))
    empty = pattern("empty-state", "A place without data: say why and offer the next step", f'<div class="empty">{icon("inbox")}{t("No messages yet", "لا توجد رسائل بعد", "h2")}{t("Messages about your trips appear here.", "تظهر هنا الرسائل المتعلقة برحلاتك.", "p")}{button("Plan a trip", "تخطيط رحلة", "primary", "plus", said("Here the form opens.", "هنا يفتح النموذج."))}</div>')
    loading = pattern("loading", "While data is on its way: the shape of what comes", '<div class="stack" role="status" aria-label="Loading" data-ar-label="جارٍ التحميل"><i class="bone" style="inline-size:40%"></i><i class="bone"></i><i class="bone" style="inline-size:85%"></i><i class="bone" style="inline-size:60%"></i></div>')
    sure = pattern("confirm", "Before something is deleted: name it, say what happens, no default on the dangerous button", f'<dialog id="sure" aria-labelledby="sure-title"><header>{t("Delete trip T-2042?", "حذف الرحلة T-2042؟", "h2", "id=sure-title")}</header>{t("The trip and its passenger list are removed. This cannot be undone.", "ستُحذف الرحلة وقائمة ركابها. لا يمكن التراجع عن ذلك.", "p")}<footer>{button("Keep it", "الإبقاء عليها", "", "", "data-close autofocus")}{button("Delete trip", "حذف الرحلة", "danger", "trash", "data-close " + said("The trip was deleted.", "تم حذف الرحلة."))}</footer></dialog>')
    colours = "".join(f'<div class="who"><i style="inline-size:2.4rem;block-size:2.4rem;border-radius:var(--corner);border:1px solid var(--line);background:var(--{k});flex:none"></i><span><code>--{k}</code>{t(en, ar, "small")}</span></div>' for k, en, ar in [("main", "Main actions", "الإجراءات الرئيسية"), ("accent", "Accent", "لون التمييز"), ("page", "Page", "الصفحة"), ("card", "Card", "البطاقة"), ("ink", "Text", "النص"), ("quiet", "Quiet text", "نص ثانوي"), ("line", "Lines", "الخطوط"), ("soft", "Chosen", "المحدد"), ("rail", "Menu", "القائمة"), ("c1", "Chart 1", "رسم 1"), ("c2", "Chart 2", "رسم 2"), ("c3", "Chart 3", "رسم 3")])
    return "\n".join([head(("Components", "المكونات"), ("Every part of the kit, in three themes and two languages", "جميع عناصر الواجهة بثلاثة مظاهر ولغتين")), card(("Colours", "الألوان"), f'<div class="facts">{colours}</div>'), card(("Buttons", "الأزرار"), buttons), card(("Fields", "الحقول"), fields),
                      '<div class="cols">', card(("States", "الحالات"), states), card(("Messages", "الرسائل"), f'<div class="stack">{banners}</div>'), "</div>", '<div class="cols">', card(("Tabs", "علامات التبويب"), tabs), card(("Folded text", "نص مطوي"), folds), "</div>",
                      '<div class="cols">', card(("Nothing there", "لا توجد بيانات"), empty), card(("Loading", "جارٍ التحميل"), loading), "</div>", sure])


SCREENS = [("sign-in", ("Sign in", "تسجيل الدخول"), TRANSPORT, "premium", sign_in), ("transport-dashboard", ("Operations overview", "نظرة عامة على العمليات"), TRANSPORT, "premium", transport_dashboard), ("transport-trips", ("Trips", "الرحلات"), TRANSPORT, "light", transport_trips),
           ("hospital-dashboard", ("Hospital today", "المستشفى اليوم"), HOSPITAL, "light", hospital_dashboard), ("hospital-registration", ("Register patient", "تسجيل مريض"), HOSPITAL, "light", hospital_registration), ("erp-purchase-order", ("Purchase order", "أمر الشراء"), ERP, "premium", erp_order),
           ("crm-pipeline", ("Pipeline", "مسار المبيعات"), CRM, "light", crm_pipeline), ("booking-calendar", ("Booking calendar", "تقويم الحجوزات"), BOOKING, "premium", booking_calendar), ("bank-report", ("Cash flow", "التدفق النقدي"), BANK, "dark", bank_report), ("components", ("Components", "المكونات"), GENERAL, "light", components)]


def files() -> dict[str, str]:
    out = {}
    for name, title, app, theme, body in SCREENS:
        look = "look-" + app["domain"]
        out[f"{look}.css"] = design.css(design.system(app["name"][0], app["domain"], {"look": app["look"]}))
        out[f"{name}.html"] = page(title, look, theme, body() if name == "sign-in" else frame(app, f"{name}.html", body()))
    return out


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.iterdir():
        old.unlink()
    for name, text in files().items():
        (OUT / name).write_text(text, encoding="utf-8", newline="\n")
    print(f"{len(files())} files in {OUT}")
