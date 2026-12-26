"""Three complete blueprints. They prove the generators (tests/test_generators.py), and a person can start from one of them."""

from __future__ import annotations

from typing import Any

from .stacks import STANDARD


def ref(to: str, required: bool = True, **more: Any) -> dict:
    return {"type": "reference", "to": to, "required": required, **more}


def text(length: int = 120, required: bool = True, **more: Any) -> dict:
    return {"type": "text", "length": length, "required": required, **more}


def money(required: bool = True, **more: Any) -> dict:
    return {"type": "decimal", "precision": 14, "scale": 2, "required": required, **more}


def may(read: list[str], write: list[str], delete: list[str] | None = None) -> dict:
    return {"read": read, "create": write, "update": write, "delete": delete if delete is not None else write}


def _places(admin: str) -> tuple[dict, dict, dict]:
    """Country, emirate, city and area: four lists, each depending on the one before."""
    entities, fields, labels = {}, {}, {}
    chain = [("country", "Country", "الدولة", "Countries", "الدول"), ("emirate", "Emirate", "الإمارة", "Emirates", "الإمارات"),
             ("city", "City", "المدينة", "Cities", "المدن"), ("area", "Area", "المنطقة", "Areas", "المناطق")]
    before = ""
    for name, en, ar, many, many_ar in chain:
        own = {"name": text(80), "name_ar": text(80, False)}
        if before:
            own = {before: ref(before)} | own
        entities[name] = {"fields": own, "access": may(["*"], [admin]), "unique": [[before, "name"] if before else ["name"]]}
        labels[name] = {"label": en, "label_ar": ar, "plural": many, "plural_ar": many_ar, "title": ["name"]}
        fields[name] = {"name": {"label": "Name", "label_ar": "الاسم"}, "name_ar": {"label": "Arabic name", "label_ar": "الاسم بالعربية"}}
        before = name
    return entities, fields, labels


ADDRESS = {"country": ref("country"), "emirate": ref("emirate"), "city": ref("city"), "area": ref("area", False)}
CASCADE = {"country": {"label": "Country", "label_ar": "الدولة"}, "emirate": {"label": "Emirate", "label_ar": "الإمارة", "filter_by": {"country": "country"}},
           "city": {"label": "City", "label_ar": "المدينة", "filter_by": {"emirate": "emirate"}},
           "area": {"label": "Area", "label_ar": "المنطقة", "filter_by": {"city": "city"}}}
LOCAL = {"languages": ["en", "ar"], "currency": "AED", "timezone": "Asia/Dubai"}


def _story(key: str, words: str, *covers: str) -> dict:
    return {"id": key, "text": words, "origin": "user", "status": "approved", "priority": "must", "covers": list(covers)}


def hrms() -> dict[str, Any]:
    places, fields, labels = _places("hr_officer")
    staff = ["employee", "manager", "hr_officer"]
    return {
        "format": 1, "stack": dict(STANDARD), "project": {"name": "HR Management", "name_ar": "إدارة الموارد البشرية", "domain": "Human resources",
                                 "summary": "Employee files, leave requests with approvals, and reports.", "objectives": ["No leave request on paper"]},
        "localization": LOCAL,
        "requirements": [_story("HR-1", "HR keeps one file for each employee; only HR sees the salary.", "employee"),
                         _story("HR-2", "An employee asks for leave; the manager and then HR approve it.", "leave_request"),
                         _story("HR-3", "Leave of more than 30 days in one request is refused.", "leave_request.days")],
        "assumptions": [{"id": "A-1", "text": "A manager sees the requests of the own department.", "origin": "ai", "status": "proposed"}],
        "roles": [{"key": "employee", "label": "Employee", "label_ar": "موظف"}, {"key": "manager", "label": "Manager", "label_ar": "مدير", "inherits": ["employee"]},
                  {"key": "hr_officer", "label": "HR officer", "label_ar": "موظف الموارد البشرية"},
                  {"key": "hr_director", "label": "HR director", "label_ar": "مدير الموارد البشرية", "inherits": ["hr_officer"]}],
        "personas": [{"name": "Employee", "role": "employee", "goals": ["Ask for leave in a minute"], "journey": ["Sign in", "New leave request", "Submit"]}],
        "modules": [{"key": "people", "label": "People", "label_ar": "الموظفون", "entities": ["employee", "leave_request"]},
                    {"key": "setup", "label": "Basic data", "label_ar": "البيانات الأساسية", "entities": ["leave_type", *places]}],
        "data_model": {"entities": places | {
            "employee": {"description": "The file of one employee", "fields": {
                "code": text(20, unique=True), "full_name": text(120), "email": text(160, False, personal=True), "hired_on": {"type": "date", "required": True},
                "status": text(20, values=["active", "on_leave", "left"], default="active"), "salary": money(False, min=0, personal=True), **ADDRESS},
                "access": may(["manager", "hr_officer"], ["hr_officer"], ["hr_director"])},
            "leave_type": {"fields": {"name": text(60, unique=True), "paid": {"type": "boolean", "required": True, "default": True},
                                      "yearly_days": {"type": "integer", "min": 0, "max": 365, "required": True}}, "access": may(["*"], ["hr_officer"])},
            "leave_request": {"description": "A request for days off", "fields": {
                "leave_type": ref("leave_type"), "starts_on": {"type": "date", "required": True}, "ends_on": {"type": "date", "required": True},
                "days": {"type": "integer", "min": 1, "max": 365, "required": True}, "reason": text(500, False)},
                "access": {"create": ["employee"], "read": staff, "update": ["employee"], "delete": ["employee"]}}}},
        "entities": labels | {
            "employee": {"label": "Employee", "label_ar": "موظف", "plural": "Employees", "plural_ar": "الموظفون", "title": ["code", "full_name"],
                         "scopes": {"manager": "department", "hr_officer": "company"}, "attachments": True},
            "leave_type": {"label": "Leave type", "label_ar": "نوع الإجازة", "plural": "Leave types", "plural_ar": "أنواع الإجازات", "title": ["name"]},
            "leave_request": {"label": "Leave request", "label_ar": "طلب إجازة", "plural": "Leave requests", "plural_ar": "طلبات الإجازة", "number": "LV",
                              "title": ["starts_on"], "scopes": {"employee": "own", "manager": "department", "hr_officer": "company"},
                              "locked_states": ["submitted", "approved", "cancelled"], "attachments": True}},
        "fields": fields | {
            "employee": CASCADE | {"code": {"label": "Code", "label_ar": "الرمز"}, "full_name": {"label": "Full name", "label_ar": "الاسم الكامل"},
                                   "email": {"label": "E-mail", "label_ar": "البريد الإلكتروني", "format": "email", "hint": "name@company.com"},
                                   "hired_on": {"label": "Hired on", "label_ar": "تاريخ التعيين"}, "status": {"label": "Status", "label_ar": "الحالة"},
                                   "salary": {"label": "Salary", "label_ar": "الراتب", "format": "currency", "read_roles": ["hr_officer"], "write_roles": ["hr_director"]}},
            "leave_type": {"name": {"label": "Name", "label_ar": "الاسم"}, "paid": {"label": "Paid", "label_ar": "مدفوعة", "widget": "switch"},
                           "yearly_days": {"label": "Days in a year", "label_ar": "الأيام في السنة"}},
            "leave_request": {"leave_type": {"label": "Type", "label_ar": "النوع", "choices": {"sort": "yearly_days", "descending": True}}, "starts_on": {"label": "First day", "label_ar": "اليوم الأول"},
                              "ends_on": {"label": "Last day", "label_ar": "اليوم الأخير"}, "days": {"label": "Days", "label_ar": "الأيام"},
                              "reason": {"label": "Reason", "label_ar": "السبب", "format": "multiline"}}},
        "workflows": {"leave": {
            "entity": "leave_request", "initial": "draft", "inputs": {"days": {"type": "number"}},
            "states": {"draft": {}, "submitted": {"timeout": {"hours": 240, "transition": "expire"}}, "approved": {}, "cancelled": {"final": True}},
            "transitions": {
                "submit": {"from": ["draft"], "to": "submitted", "roles": ["employee"]},
                "confirm": {"from": ["submitted"], "to": "approved", "roles": ["manager"], "not_by": ["submit"], "approvals": {
                    "steps": [{"role": "hr_officer"}, {"role": "hr_director", "when": {"field": "days", "op": ">", "value": 14}}], "reject_to": "draft",
                    "escalate_after": 48, "escalate_to": "hr_director"}, "notify": ["hr_officer"]},
                "send_back": {"from": ["submitted"], "to": "draft", "roles": ["manager"], "comment": True},
                "expire": {"from": ["submitted"], "to": "draft", "roles": ["hr_director"]},
                "cancel": {"from": ["draft", "submitted", "approved"], "to": "cancelled", "roles": ["employee"], "comment": True},
                "reopen": {"from": ["cancelled"], "to": "draft", "roles": ["hr_director"], "comment": True}}}},
        "business_rules": {
            "LEAVE-MAX": {"name": "At most 30 days in one request", "entity": "leave_request", "logic": {
                "inputs": {"days": {"type": "number"}}, "when": {"field": "days", "op": ">", "value": 30},
                "then": {"decision": "deny", "message": "One request has at most 30 days."}}},
            "LEAVE-ORDER": {"name": "The last day is not before the first", "entity": "leave_request", "logic": {
                "inputs": {"starts_on": {"type": "date"}, "ends_on": {"type": "date"}}, "when": {"field": "ends_on", "op": "<", "other": "starts_on"},
                "then": {"decision": "deny", "message": "The last day is before the first day."}}}},
        "screens": {"employee": {"layout": "steps", "columns": ["code", "full_name", "status", "hired_on", "salary"], "sort": "code", "sections": [
            {"title": "Person", "title_ar": "الشخص", "fields": ["code", "full_name", "email", "status", "hired_on", "salary"]},
            {"title": "Address", "title_ar": "العنوان", "fields": ["country", "emirate", "city", "area"]}]}},
        "reports": [{"key": "leave_by_state", "label": "Leave requests by state", "label_ar": "الطلبات حسب الحالة", "entity": "leave_request",
                     "group_by": "sys_state", "measure": "count", "dashboard": True},
                    {"key": "salary_total", "label": "Salaries in total", "label_ar": "إجمالي الرواتب", "entity": "employee", "measure": "sum", "field": "salary",
                     "roles": ["hr_officer"], "dashboard": True}],
        "notifications": [{"event": "leave_request.submit", "roles": ["manager"], "text": "A leave request waits for you.", "text_ar": "يوجد طلب إجازة بانتظارك."}]}


def procurement() -> dict[str, Any]:
    everyone = ["requester", "buyer", "finance", "auditor"]
    number = {"type": "number"}
    return {
        "format": 1, "stack": dict(STANDARD), "project": {"name": "Procurement", "name_ar": "المشتريات", "domain": "Purchasing",
                                 "summary": "Purchase requests with lines, approvals by amount, suppliers and posted payments."},
        "localization": LOCAL,
        "requirements": [_story("PR-1", "Whoever needs something writes a purchase request with lines; the total is worked out.", "purchase_request", "request_line"),
                         _story("PR-2", "More than 10,000 needs finance, more than 50,000 also the director.", "purchase_request.total"),
                         _story("PR-3", "A posted payment never changes; a mistake is corrected by a reversal.", "payment")],
        "roles": [{"key": "requester", "label": "Requester", "label_ar": "مقدم الطلب"}, {"key": "manager", "label": "Department manager", "label_ar": "مدير القسم", "inherits": ["requester"]},
                  {"key": "buyer", "label": "Buyer", "label_ar": "مسؤول المشتريات"}, {"key": "finance", "label": "Finance", "label_ar": "المالية"},
                  {"key": "director", "label": "Director", "label_ar": "المدير العام", "inherits": ["manager"]}, {"key": "auditor", "label": "Auditor", "label_ar": "المدقق"}],
        "modules": [{"key": "buying", "label": "Purchasing", "label_ar": "الشراء", "entities": ["purchase_request", "request_line", "payment"]},
                    {"key": "setup", "label": "Basic data", "label_ar": "البيانات الأساسية", "entities": ["supplier"]}],
        "data_model": {"entities": {
            "supplier": {"fields": {"name": text(120, unique=True), "trade_licence": text(40), "licence_until": {"type": "date", "required": True},
                                    "bank_account": text(40, False, personal=True), "blocked": {"type": "boolean", "required": True, "default": False}},
                         "access": may(everyone, ["buyer"])},
            "purchase_request": {"fields": {"subject": text(160), "supplier": ref("supplier", False), "needed_on": {"type": "date", "required": True},
                                            "total": money(True, default=0, min=0), "priority": text(20, False, values=["normal", "urgent"], default="normal"), "note": text(500, False)},
                                 "access": may(everyone, ["requester"])},
            "request_line": {"fields": {"purchase_request": ref("purchase_request", on_delete="cascade"), "item": text(160),
                                        "quantity": {"type": "integer", "min": 1, "max": 100000, "required": True}, "unit_price": money(min=0), "amount": money(False)},
                             "access": may(everyone, ["requester"])},
            "payment": {"fields": {"supplier": ref("supplier"), "reference": text(60), "amount": money(), "paid_on": {"type": "date", "required": True}},
                        "access": may(["finance", "director", "auditor"], ["finance"])}}},
        "entities": {
            "supplier": {"label": "Supplier", "label_ar": "المورد", "plural": "Suppliers", "plural_ar": "الموردون", "title": ["name"], "attachments": True},
            "purchase_request": {"label": "Purchase request", "label_ar": "طلب شراء", "plural": "Purchase requests", "plural_ar": "طلبات الشراء", "title": ["subject"],
                                 "number": "PR", "scopes": {"requester": "own", "manager": "department", "director": "company", "buyer": "company", "finance": "company", "auditor": "all"},
                                 "locked_states": ["submitted", "approved", "ordered", "cancelled"], "attachments": True},
            "request_line": {"label": "Line", "label_ar": "بند", "plural": "Lines", "plural_ar": "البنود", "title": ["item"],
                             "scopes": {"requester": "own", "manager": "department", "director": "company", "buyer": "company", "finance": "company", "auditor": "all"}},
            "payment": {"label": "Payment", "label_ar": "دفعة", "plural": "Payments", "plural_ar": "الدفعات", "title": ["reference"], "number": "PAY",
                        "scopes": {"finance": "company", "director": "company", "auditor": "all"}, "locked_states": ["posted"],
                        "reversal": {"states": ["posted"], "roles": ["director"], "negate": ["amount"]}}},
        "fields": {
            "supplier": {"name": {"label": "Name", "label_ar": "الاسم"}, "trade_licence": {"label": "Trade licence", "label_ar": "الرخصة التجارية"},
                         "licence_until": {"label": "Licence valid until", "label_ar": "صلاحية الرخصة"},
                         "bank_account": {"label": "Bank account", "label_ar": "الحساب البنكي", "read_roles": ["finance", "buyer"], "write_roles": ["buyer"]},
                         "blocked": {"label": "Blocked", "label_ar": "محظور", "widget": "switch"}},
            "purchase_request": {"subject": {"label": "Subject", "label_ar": "الموضوع"}, "supplier": {"label": "Supplier", "label_ar": "المورد"},
                                 "needed_on": {"label": "Needed on", "label_ar": "مطلوب في"}, "priority": {"label": "Priority", "label_ar": "الأولوية", "widget": "buttons"},
                                 "total": {"label": "Total", "label_ar": "الإجمالي", "format": "currency",
                                           "rollup": {"entity": "request_line", "link": "purchase_request", "field": "amount", "fn": "sum"}},
                                 "note": {"label": "Note", "label_ar": "ملاحظة", "format": "multiline"}},
            "request_line": {"item": {"label": "Item", "label_ar": "الصنف"}, "quantity": {"label": "Quantity", "label_ar": "الكمية"},
                             "unit_price": {"label": "Unit price", "label_ar": "سعر الوحدة", "format": "currency"},
                             "amount": {"label": "Amount", "label_ar": "المبلغ", "format": "currency", "compute": {"op": "multiply", "fields": ["quantity", "unit_price"]}}},
            "payment": {"supplier": {"label": "Supplier", "label_ar": "المورد", "choices": {"where": [{"field": "blocked", "op": "=", "value": False}]}}, "reference": {"label": "Reference", "label_ar": "المرجع"},
                        "amount": {"label": "Amount", "label_ar": "المبلغ", "format": "currency"}, "paid_on": {"label": "Paid on", "label_ar": "تاريخ الدفع"}}},
        "workflows": {
            "purchase": {"entity": "purchase_request", "initial": "draft", "inputs": {"total": number},
                         "states": {"draft": {}, "submitted": {}, "approved": {}, "ordered": {"final": True}, "cancelled": {"final": True}},
                         "transitions": {
                             "submit": {"from": ["draft"], "to": "submitted", "roles": ["requester"], "when": {"field": "total", "op": ">", "value": 0}},
                             "authorize": {"from": ["submitted"], "to": "approved", "roles": ["buyer"], "not_by": ["submit"], "approvals": {
                                 "steps": [{"role": "manager"}, {"role": "finance", "when": {"field": "total", "op": ">", "value": 10000}},
                                           {"role": "director", "when": {"field": "total", "op": ">", "value": 50000}}],
                                 "reject_to": "draft", "escalate_after": 24, "escalate_to": "director"}, "notify": ["manager"]},
                             "order": {"from": ["approved"], "to": "ordered", "roles": ["buyer"], "notify": ["finance"]},
                             "cancel": {"from": ["draft", "submitted", "approved"], "to": "cancelled", "roles": ["requester", "buyer"], "comment": True}}},
            "payment": {"entity": "payment", "initial": "draft", "states": {"draft": {}, "posted": {"final": True}},
                        "transitions": {"post": {"from": ["draft"], "to": "posted", "roles": ["finance"], "approvals": {"steps": [{"role": "finance"}]}}}}},
        "business_rules": {
            "SUP-BLOCK": {"name": "Nothing from a blocked supplier", "entity": "purchase_request", "sources": {"supplier_blocked": "supplier.blocked"}, "logic": {
                "inputs": {"supplier_blocked": {"type": "boolean", "required": False}}, "when": {"field": "supplier_blocked", "op": "=", "value": True},
                "then": {"decision": "deny", "message": "This supplier is blocked."}}},
            "PR-URGENT": {"name": "An urgent request is marked", "entity": "purchase_request", "logic": {
                "inputs": {"priority": {"type": "text", "required": False}}, "when": {"field": "priority", "op": "=", "value": "urgent"},
                "then": {"decision": "warn", "message": "An urgent request needs a reason in the note."}}}},
        "screens": {"purchase_request": {"columns": ["subject", "supplier", "needed_on", "priority", "total"]}, "request_line": {"hidden": True}, "supplier": {"layout": "tabs", "sections": [
            {"title": "Company", "title_ar": "الشركة", "fields": ["name", "trade_licence", "licence_until"]},
            {"title": "Payment", "title_ar": "الدفع", "fields": ["bank_account", "blocked"], "note": "Nobody can request from or pay a blocked supplier.", "note_ar": "لا يمكن الطلب من مورد محظور أو الدفع له."}]}},
        "reports": [{"key": "spend_by_supplier", "label": "Requests by supplier", "label_ar": "الطلبات حسب المورد", "entity": "purchase_request", "group_by": "supplier",
                     "measure": "sum", "field": "total", "dashboard": True},
                    {"key": "open_requests", "label": "Requests that wait", "label_ar": "الطلبات المنتظرة", "entity": "purchase_request", "measure": "count",
                     "where": [{"field": "sys_state", "op": "=", "value": "submitted"}], "dashboard": True}],
        "notifications": [{"event": "payment.create", "roles": ["director"], "text": "A new payment was entered.", "text_ar": "تم إدخال دفعة جديدة."}]}


def visa() -> dict[str, Any]:
    places, fields, labels = _places("operations")
    team = ["agent", "team_lead", "compliance", "finance", "operations"]
    scopes = {"agent": "own", "team_lead": "branch", "compliance": "company", "finance": "company", "operations": "company"}
    return {
        "format": 1, "stack": dict(STANDARD), "project": {"name": "Visa Processing CRM", "name_ar": "نظام معالجة التأشيرات", "domain": "Travel and visa services",
                                 "summary": "Applicants, visa applications with documents, checks by compliance and finance at the same time, and time limits."},
        "localization": LOCAL,
        "requirements": [_story("VC-1", "An agent sees only the own applicants; a team lead those of the branch.", "applicant"),
                         _story("VC-2", "Compliance and finance check an application at the same time.", "visa_application"),
                         _story("VC-3", "A passport must be valid for six months after the travel date.", "visa_application.travel_on")],
        "roles": [{"key": "agent", "label": "Agent", "label_ar": "موظف التأشيرات"}, {"key": "team_lead", "label": "Team lead", "label_ar": "قائد الفريق", "inherits": ["agent"]},
                  {"key": "compliance", "label": "Compliance", "label_ar": "الامتثال"}, {"key": "finance", "label": "Finance", "label_ar": "المالية"},
                  {"key": "operations", "label": "Operations", "label_ar": "العمليات"}],
        "modules": [{"key": "cases", "label": "Cases", "label_ar": "المعاملات", "entities": ["applicant", "visa_application"]},
                    {"key": "setup", "label": "Basic data", "label_ar": "البيانات الأساسية", "entities": ["visa_type", *places]}],
        "data_model": {"entities": places | {
            "applicant": {"fields": {"full_name": text(120, personal=True), "passport_no": text(20, unique=True, personal=True),
                                     "passport_until": {"type": "date", "required": True}, "nationality": ref("country"), "phone": text(30, False, personal=True), **ADDRESS},
                          "access": may(team, ["agent"], ["team_lead"])},
            "visa_type": {"fields": {"name": text(80, unique=True), "fee": money(min=0), "days": {"type": "integer", "min": 1, "max": 3650, "required": True}},
                          "access": may(["*"], ["operations"])},
            "visa_application": {"fields": {"applicant": ref("applicant"), "visa_type": ref("visa_type"), "travel_on": {"type": "date", "required": True},
                                            "service_fee": money(min=0, default=0), "government_fee": money(min=0, default=0), "fee_total": money(False),
                                            "risk": text(10, False, values=["low", "high"], default="low"), "remark": text(1000, False)},
                                 "access": may(team, ["agent"], [])}}},
        "entities": labels | {
            "applicant": {"label": "Applicant", "label_ar": "مقدم الطلب", "plural": "Applicants", "plural_ar": "مقدمو الطلبات", "title": ["full_name"], "scopes": scopes, "attachments": True},
            "visa_type": {"label": "Visa type", "label_ar": "نوع التأشيرة", "plural": "Visa types", "plural_ar": "أنواع التأشيرات", "title": ["name"]},
            "visa_application": {"label": "Visa application", "label_ar": "طلب تأشيرة", "plural": "Visa applications", "plural_ar": "طلبات التأشيرة", "title": ["travel_on"],
                                 "number": "VISA", "scopes": scopes, "locked_states": ["in_check", "ready", "sent", "issued", "refused"], "attachments": True}},
        "fields": fields | {
            "applicant": CASCADE | {"full_name": {"label": "Full name", "label_ar": "الاسم الكامل"},
                                    "passport_no": {"label": "Passport number", "label_ar": "رقم الجواز", "read_roles": ["agent", "compliance", "operations"]},
                                    "passport_until": {"label": "Passport valid until", "label_ar": "صلاحية الجواز"},
                                    "nationality": {"label": "Nationality", "label_ar": "الجنسية"}, "phone": {"label": "Phone", "label_ar": "الهاتف", "format": "phone"}},
            "visa_type": {"name": {"label": "Name", "label_ar": "الاسم"}, "fee": {"label": "Fee", "label_ar": "الرسوم", "format": "currency"}, "days": {"label": "Days", "label_ar": "الأيام"}},
            "visa_application": {"applicant": {"label": "Applicant", "label_ar": "مقدم الطلب"}, "visa_type": {"label": "Visa type", "label_ar": "نوع التأشيرة"},
                                 "travel_on": {"label": "Travels on", "label_ar": "تاريخ السفر"}, "risk": {"label": "Risk", "label_ar": "المخاطر", "widget": "radio"},
                                 "service_fee": {"label": "Service fee", "label_ar": "رسوم الخدمة", "format": "currency"},
                                 "government_fee": {"label": "Government fee", "label_ar": "الرسوم الحكومية", "format": "currency"},
                                 "fee_total": {"label": "Fees in total", "label_ar": "إجمالي الرسوم", "format": "currency",
                                               "compute": {"op": "add", "fields": ["service_fee", "government_fee"]}},
                                 "remark": {"label": "Remark", "label_ar": "ملاحظة", "format": "multiline", "show_if": [{"field": "risk", "op": "=", "value": "high"}]}}},
        "workflows": {"visa": {
            "entity": "visa_application", "initial": "draft", "inputs": {"risk": {"type": "text", "required": False}},
            "states": {"draft": {}, "in_check": {"timeout": {"hours": 72, "transition": "give_back"}}, "ready": {}, "sent": {}, "issued": {"final": True}, "refused": {"final": True}},
            "transitions": {
                "submit": {"from": ["draft"], "to": "in_check", "roles": ["agent"], "notify": ["compliance", "finance"]},
                "release": {"from": ["in_check"], "to": "ready", "roles": ["operations"], "approvals": {"mode": "parallel", "steps": [
                    {"role": "compliance"}, {"role": "finance"}, {"role": "team_lead", "when": {"field": "risk", "op": "=", "value": "high"}}], "reject_to": "draft"}},
                "give_back": {"from": ["in_check"], "to": "draft", "roles": ["operations"], "comment": True},
                "send": {"from": ["ready"], "to": "sent", "roles": ["operations"]},
                "issue": {"from": ["sent"], "to": "issued", "roles": ["operations"], "notify": ["agent"]},
                "refuse": {"from": ["sent"], "to": "refused", "roles": ["operations"], "comment": True}}}},
        "business_rules": {"PASSPORT-6M": {"name": "The passport is valid six months after travel", "entity": "visa_application",
                                           "sources": {"passport_until": "applicant.passport_until"}, "logic": {
                                               "inputs": {"travel_on": {"type": "date"}, "passport_until": {"type": "date"}},
                                               "when": {"field": "passport_until", "op": "<", "other": "travel_on", "plus": 180},
                                               "then": {"decision": "deny", "message": "The passport must be valid for 180 days after the travel date."}}}},
        "screens": {"applicant": {"columns": ["full_name", "passport_no", "passport_until", "nationality"], "sort": "full_name"}},
        "reports": [{"key": "cases_by_state", "label": "Applications by state", "label_ar": "الطلبات حسب الحالة", "entity": "visa_application", "group_by": "sys_state",
                     "measure": "count", "dashboard": True},
                    {"key": "fees_by_type", "label": "Fees by visa type", "label_ar": "الرسوم حسب النوع", "entity": "visa_application", "group_by": "visa_type",
                     "measure": "sum", "field": "fee_total", "dashboard": True}]}


REFERENCES = {"hrms": hrms, "procurement": procurement, "visa": visa}
