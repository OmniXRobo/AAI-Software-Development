"""English and Arabic names for the generated application's screens (fix v29).

The screens show one language at a time. Names come, in this order, from the project's own translations
(docs/aai/translations.json, which a person or the model can complete), from the English/Arabic pairs of the
project's design drafts (the UI/UX stage translated every label there), from AAI's glossary of business words, and
from composing a name word by word ("Trip Date" -> "تاريخ الرحلة"). Everything works offline. A name AAI cannot put
in both languages is reported by verification, never shown mixed without notice.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

ARABIC = re.compile(r"[\u0600-\u06FF]")
TRANSLATIONS = "docs/aai/translations.json"

# English word -> Arabic noun (indefinite). Composition adds the article where Arabic needs it.
GLOSSARY = {
    "trip": "رحلة", "trips": "رحلات", "bus": "حافلة", "buses": "حافلات", "driver": "سائق", "drivers": "سائقون",
    "route": "مسار", "routes": "مسارات", "vehicle": "مركبة", "vehicles": "مركبات", "passenger": "راكب",
    "passengers": "ركاب", "seat": "مقعد", "seats": "مقاعد", "booking": "حجز", "bookings": "حجوزات", "book": "حجز",
    "reservation": "حجز", "ticket": "تذكرة", "tickets": "تذاكر", "station": "محطة", "stop": "محطة", "stops": "محطات",
    "schedule": "جدول", "schedules": "جداول", "maintenance": "صيانة", "fuel": "وقود", "mileage": "المسافة المقطوعة",
    "distance": "مسافة", "capacity": "سعة", "plate": "لوحة", "license": "رخصة", "licence": "رخصة",
    "approval": "موافقة", "approvals": "موافقات", "approver": "معتمد", "approved": "معتمد", "approve": "اعتماد",
    "reject": "رفض", "rejection": "رفض", "rejected": "مرفوض", "request": "طلب", "requests": "طلبات",
    "requester": "مقدم الطلب", "id": "رقم", "number": "رقم", "no": "رقم", "code": "رمز", "ref": "مرجع",
    "reference": "مرجع", "name": "اسم", "title": "عنوان", "date": "تاريخ", "time": "وقت", "datetime": "تاريخ ووقت",
    "day": "يوم", "month": "شهر", "year": "سنة", "start": "بدء", "end": "انتهاء", "from": "من", "to": "إلى",
    "departure": "مغادرة", "arrival": "وصول", "origin": "نقطة الانطلاق", "destination": "وجهة", "location": "موقع",
    "address": "عنوان", "city": "مدينة", "country": "دولة", "budget": "ميزانية", "cost": "تكلفة", "price": "سعر",
    "amount": "مبلغ", "total": "إجمالي", "fare": "أجرة", "fee": "رسوم", "currency": "عملة", "notes": "ملاحظات",
    "note": "ملاحظة", "comment": "تعليق", "comments": "تعليقات", "remarks": "ملاحظات", "description": "وصف",
    "details": "تفاصيل", "detail": "تفاصيل", "reason": "سبب", "purpose": "غرض", "status": "حالة", "type": "نوع",
    "category": "فئة", "priority": "أولوية", "level": "مستوى", "count": "عدد", "quantity": "كمية", "duration": "مدة",
    "email": "بريد إلكتروني", "phone": "هاتف", "mobile": "جوال", "user": "مستخدم", "users": "مستخدمون",
    "employee": "موظف", "employees": "موظفون", "manager": "مدير", "supervisor": "مشرف", "dispatcher": "منسق الرحلات",
    "customer": "عميل", "department": "قسم", "company": "شركة", "organization": "جهة", "created": "إنشاء",
    "updated": "تحديث", "modified": "تعديل", "by": "بواسطة", "history": "سجل", "archive": "أرشيف",
    "archiving": "أرشفة", "cancellation": "إلغاء", "cancel": "إلغاء", "cancelled": "ملغى", "rescheduling": "إعادة جدولة",
    "reschedule": "إعادة جدولة", "notification": "إشعار", "notifications": "إشعارات", "message": "رسالة",
    "statistics": "إحصائيات", "report": "تقرير", "reports": "تقارير", "dashboard": "لوحة المعلومات",
    "search": "بحث", "verification": "تحقق", "validation": "تحقق", "recording": "تسجيل", "record": "سجل",
    "records": "سجلات", "registration": "تسجيل", "planning": "تخطيط", "plan": "خطة", "list": "قائمة",
    "summary": "ملخص", "overview": "نظرة عامة", "assignment": "إسناد", "assigned": "مسند", "confirmation": "تأكيد",
    "confirmed": "مؤكد", "completed": "مكتمل", "completion": "إكمال", "active": "نشط", "enabled": "مفعل",
    "required": "مطلوب", "approval_date": "تاريخ الموافقة", "rating": "تقييم", "feedback": "ملاحظات",
    "attachment": "مرفق", "document": "مستند", "documents": "مستندات", "file": "ملف", "group": "مجموعة",
    "team": "فريق", "role": "دور", "permission": "صلاحية", "settings": "إعدادات", "application": "تطبيق",
    "app": "تطبيق", "web": "ويب", "system": "نظام", "management": "إدارة", "transport": "نقل",
    "transportation": "نقل", "fleet": "أسطول", "school": "مدرسة", "student": "طالب", "students": "طلاب",
    "employee_id": "رقم الموظف", "km": "كم", "hired": "تعيين", "hire": "تعيين", "joined": "انضمام", "birth": "ميلاد",
    "gender": "جنس", "nationality": "جنسية", "salary": "راتب", "shift": "وردية", "image": "صورة", "photo": "صورة",
    "first": "أول", "last": "أخير", "full": "كامل", "national": "وطني", "passport": "جواز سفر", "expiry": "انتهاء",
    "issue": "إصدار", "valid": "صالح", "model": "طراز", "make": "صنع", "color": "لون", "colour": "لون", "speed": "سرعة", "odometer": "عداد المسافة",
}
STOP = {"of", "the", "a", "an", "for", "and", "in", "on", "at"}
# Status codes the scaffold and the transitions write, by English and Arabic display name
STATUS = {
    "DRAFT": ("Draft", "مسودة"), "NEW": ("New", "جديد"), "PENDING": ("Pending", "قيد الانتظار"),
    "SUBMITTED": ("Submitted", "مقدم"), "IN_REVIEW": ("In review", "قيد المراجعة"),
    "APPROVED": ("Approved", "معتمد"), "REJECTED": ("Rejected", "مرفوض"), "AUTHORIZED": ("Authorized", "مصرح"),
    "CANCELLED": ("Cancelled", "ملغى"), "CANCELED": ("Cancelled", "ملغى"), "COMPLETED": ("Completed", "مكتمل"),
    "CLOSED": ("Closed", "مغلق"), "OPEN": ("Open", "مفتوح"), "ASSIGNED": ("Assigned", "مسند"),
    "CONFIRMED": ("Confirmed", "مؤكد"), "ARCHIVED": ("Archived", "مؤرشف"), "ACTIVE": ("Active", "نشط"),
    "INACTIVE": ("Inactive", "غير نشط"), "SCHEDULED": ("Scheduled", "مجدول"),
    "RESCHEDULED": ("Rescheduled", "معاد جدولتها"), "IN_PROGRESS": ("In progress", "قيد التنفيذ"),
    "DONE": ("Done", "منجز"), "FAILED": ("Failed", "فشل"),
    # fix v33: the trip lifecycle (aai/harness/java_lifecycle.py)
    "RECORDED": ("Recorded", "مسجلة"), "PLANNED": ("Planned", "مخطط لها"), "CREATED": ("Created", "أُنشئت"),
}
# Transition verbs (java_scaffold.TRANSITIONS) as buttons, and the message after them
VERBS = {
    "approve": ("Approve", "اعتماد"), "reject": ("Reject", "رفض"), "authorize": ("Authorize", "تفويض"),
    "authorise": ("Authorise", "تفويض"), "submit": ("Submit", "تقديم"), "close": ("Close", "إغلاق"),
    "cancel": ("Cancel", "إلغاء"), "complete": ("Complete", "إكمال"), "assign": ("Assign", "إسناد"),
    "confirm": ("Confirm", "تأكيد"), "archive": ("Archive", "أرشفة"),
}


def words_of(name: str) -> list[str]:
    """camelCase, snake_case and kebab-case names as words."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name.replace("_", " ").replace("-", " "))
    return [w for w in spaced.split() if w]


def readable(name: str) -> str:
    """tripId -> "Trip Id", trip-approval -> "Trip Approval"."""
    return " ".join(w[:1].upper() + w[1:] for w in words_of(name))


def _al(word: str) -> str:
    if any(w.startswith("ال") for w in word.split()):
        return word
    if " " in word:  # "بريد إلكتروني" -> "البريد الإلكتروني"
        return " ".join(_al(w) for w in word.split())
    return "ال" + word


def compose_ar(english: str) -> str | None:
    """English name -> Arabic, word by word: the last English word leads, the words before it follow with the
    article ("Trip Approval Date" -> "تاريخ موافقة الرحلة"). None when a word is not known."""
    ws = [w.lower() for w in words_of(english) if w.lower() not in STOP]
    if not ws:
        return None
    ar = [GLOSSARY.get(w) or (GLOSSARY.get(w[:-1]) if w.endswith("s") else None) for w in ws]
    if any(a is None for a in ar):
        return None
    if len(ar) == 1:
        return _al(ar[0])  # type: ignore[arg-type]
    head, rest = ar[-1], list(reversed(ar[:-1]))
    # "تاريخ موافقة الرحلة": every word but the last of the construct stays without the article
    return " ".join([head] + rest[:-1] + [_al(rest[-1])])  # type: ignore[list-item]


class Words:
    """The project's English <-> Arabic pairs."""

    def __init__(self, ws: Path | None = None):
        self.to_ar: dict[str, str] = {}
        self.to_en: dict[str, str] = {}
        self.app: dict[str, str] = {}
        from .light_design import WORDS  # Arabic -> English phrases of the design drafts
        for ar, en in WORDS.items():
            self._pair(en, ar)
        if ws is not None:
            self._drafts(Path(ws))
            self._project(Path(ws))

    def _pair(self, en: str, ar: str, strong: bool = False) -> None:
        en, ar = re.sub(r"\s+", " ", en).strip(), re.sub(r"\s+", " ", ar).strip()
        if not en or not ar or ARABIC.search(en) or not ARABIC.search(ar) or len(en) > 80 or len(ar) > 80:
            return
        if strong or en.lower() not in self.to_ar:
            self.to_ar[en.lower()] = ar
        if strong or ar not in self.to_en:
            self.to_en[ar] = en

    def _drafts(self, ws: Path) -> None:
        span = re.compile(r'<span class="aai-en"[^>]*>(.*?)</span><span class="aai-ar"[^>]*>(.*?)</span>', re.S)
        root = ws / "docs/aai/design_drafts"
        for f in sorted(root.rglob("*.html"))[:400] if root.is_dir() else []:
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for en, ar in span.findall(text):
                clean = [html.unescape(re.sub(r"<[^>]+>", "", x)).strip().rstrip(":：").strip() for x in (en, ar)]
                self._pair(clean[0], clean[1])

    def _project(self, ws: Path) -> None:
        try:
            data = json.loads((ws / TRANSLATIONS).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        app = data.get("app")
        if isinstance(app, dict):
            self.app = {k: str(v).strip() for k, v in app.items() if k in ("en", "ar") and str(v).strip()}
        terms = data.get("terms") if isinstance(data.get("terms"), dict) else data
        for k, v in terms.items():
            if not isinstance(k, str) or not isinstance(v, str):
                continue
            if ARABIC.search(k) and not ARABIC.search(v):
                self._pair(v, k, strong=True)
            else:
                self._pair(k, v, strong=True)

    def ar(self, english: str) -> str | None:
        """Arabic for an English name, or None."""
        e = re.sub(r"\s+", " ", english).strip()
        if not e:
            return None
        if ARABIC.search(e):
            return e
        return self.to_ar.get(e.lower()) or self.to_ar.get(readable(e).lower()) or compose_ar(e)

    def en(self, arabic: str) -> str | None:
        a = re.sub(r"\s+", " ", arabic).strip()
        return a if a and not ARABIC.search(a) else self.to_en.get(a)


def status_words(codes: list[str] | None = None) -> dict[str, dict[str, str]]:
    out = {k: {"en": en, "ar": ar} for k, (en, ar) in STATUS.items()}
    for c in codes or []:
        if c not in out:
            out[c] = {"en": readable(c.lower()).capitalize(), "ar": ""}
    return out


def verb_words() -> dict[str, dict[str, str]]:
    return {k: {"en": en, "ar": ar} for k, (en, ar) in VERBS.items()}


def missing(texts: list[tuple[str, Any]]) -> list[str]:
    """The English names of pairs whose Arabic is missing (texts: (english, arabic-or-None))."""
    return [en for en, ar in texts if not (isinstance(ar, str) and ARABIC.search(ar))]
