"""What a generated application needs to know, worked out from its blueprint. The same for every language."""

from __future__ import annotations

import copy
from typing import Any

from ..engineering import blueprint, datamodel, rules, work_pages, workflow

SYSTEM_TABLES: dict[str, Any] = {
    "sys_org": {"description": "Companies, their branches and departments", "fields": {
        "kind": {"type": "text", "length": 20, "required": True, "values": ["company", "branch", "department"]},
        "code": {"type": "text", "length": 30, "required": True, "unique": True}, "name": {"type": "text", "length": 120, "required": True},
        "name_ar": {"type": "text", "length": 120}, "parent": {"type": "reference", "to": "sys_org"}}},
    "sys_users": {"description": "People who sign in", "fields": {
        "username": {"type": "text", "length": 60, "required": True, "unique": True}, "name": {"type": "text", "length": 120, "required": True},
        "password": {"type": "text", "length": 250, "required": True}, "active": {"type": "boolean", "required": True, "default": True},
        "admin": {"type": "boolean", "required": True, "default": False}, "must_change": {"type": "boolean", "required": True, "default": False},
        "org": {"type": "reference", "to": "sys_org"}, "failures": {"type": "integer", "required": True, "default": 0},
        "locked_until": {"type": "datetime"}}},
    "sys_user_roles": {"description": "Which person has which role, and until when", "fields": {
        "member": {"type": "reference", "to": "sys_users", "required": True, "on_delete": "cascade"},
        "role": {"type": "text", "length": 60, "required": True}, "valid_until": {"type": "datetime"},
        "granted_by": {"type": "text", "length": 60, "required": True}}},
    "sys_sessions": {"description": "Open sessions; only a hash of the token is kept", "fields": {
        "token": {"type": "text", "length": 64, "required": True, "unique": True},
        "member": {"type": "reference", "to": "sys_users", "required": True, "on_delete": "cascade"},
        "expires": {"type": "datetime", "required": True}}},
    "sys_audit": {"description": "Who changed what; the application only adds lines", "fields": {
        "at": {"type": "datetime", "required": True}, "username": {"type": "text", "length": 60, "required": True},
        "entity": {"type": "text", "length": 60, "required": True}, "record_id": {"type": "integer"},
        "action": {"type": "text", "length": 60, "required": True}, "changes": {"type": "text", "required": True}},
        "indexes": [["entity", "record_id"]]},
    "sys_notes": {"description": "Messages for people in the application", "fields": {
        "member": {"type": "reference", "to": "sys_users", "required": True, "on_delete": "cascade"}, "at": {"type": "datetime", "required": True},
        "entity": {"type": "text", "length": 60, "required": True}, "record_id": {"type": "integer", "required": True},
        "message": {"type": "text", "required": True}, "message_ar": {"type": "text"}, "seen": {"type": "boolean", "required": True, "default": False}}},
    "sys_views": {"description": "Saved views of a table", "fields": {
        "member": {"type": "reference", "to": "sys_users", "required": True, "on_delete": "cascade"},
        "entity": {"type": "text", "length": 60, "required": True}, "name": {"type": "text", "length": 80, "required": True},
        "settings": {"type": "text", "required": True}}, "unique": [["member", "entity", "name"]]},
    "sys_files": {"description": "Versions of attached files; the content is in the storage folder", "fields": {
        "entity": {"type": "text", "length": 60, "required": True}, "record_id": {"type": "integer", "required": True},
        "name": {"type": "text", "length": 200, "required": True}, "version": {"type": "integer", "required": True},
        "bytes": {"type": "integer", "required": True}, "sha256": {"type": "text", "length": 64, "required": True},
        "username": {"type": "text", "length": 60, "required": True}, "at": {"type": "datetime", "required": True}},
        "unique": [["entity", "record_id", "name", "version"]]},
    "sys_requests": {"description": "Answers to requests with an Idempotency-Key, so a repeated request does nothing twice", "fields": {
        "member": {"type": "reference", "to": "sys_users", "required": True, "on_delete": "cascade"},
        "request_key": {"type": "text", "length": 100, "required": True}, "digest": {"type": "text", "length": 64, "required": True},
        "at": {"type": "datetime", "required": True}, "status": {"type": "integer", "required": True}, "answer": {"type": "text", "required": True}},
        "unique": [["member", "request_key"]]},
    "sys_numbers": {"description": "The last document number of each series", "fields": {
        "series": {"type": "text", "length": 20, "required": True, "unique": True}, "last_number": {"type": "integer", "required": True, "default": 0}}},
}

LIMIT_TABLE: dict[str, Any] = {"description": "Which records of a data limit a person may use; 0 is all of them", "fields": {
    "member": {"type": "reference", "to": "sys_users", "required": True, "on_delete": "cascade"},
    "entity": {"type": "text", "length": 60, "required": True}, "record_id": {"type": "integer", "required": True}},
    "unique": [["member", "entity", "record_id"]]}

ALERT_TABLE: dict[str, Any] = {"description": "Things that did not happen in time; an alert is open until it is closed", "fields": {
    "name": {"type": "text", "length": 60, "required": True}, "record_id": {"type": "integer", "required": True},
    "opened_at": {"type": "datetime", "required": True}, "closed_at": {"type": "datetime"}}, "unique": [["name", "record_id"]]}

CODE_TABLE: dict[str, Any] = {"description": "Employee number and authentication code of a person; only a hash of the code is kept", "fields": {
    "member": {"type": "reference", "to": "sys_users", "required": True, "unique": True, "on_delete": "cascade"},
    "employee_no": {"type": "text", "length": 20, "required": True, "unique": True}, "code": {"type": "text", "length": 250},
    "failures": {"type": "integer", "required": True, "default": 0}, "locked_until": {"type": "datetime"}}}
DEFECT_TABLE: dict[str, Any] = {"description": "Errors of the application; the same error counts in its open defect", "fields": {
    "open_print": {"type": "text", "length": 64, "unique": True}, "kind": {"type": "text", "length": 20, "required": True}, "severity": {"type": "text", "length": 20, "required": True},
    "state": {"type": "text", "length": 20, "required": True}, "place": {"type": "text", "length": 200}, "title": {"type": "text", "length": 200, "required": True}, "detail": {"type": "text"},
    "times": {"type": "integer", "required": True, "default": 1}, "first_at": {"type": "datetime", "required": True}, "last_at": {"type": "datetime", "required": True},
    "told_by": {"type": "text", "length": 60}, "program": {"type": "text", "length": 20}, "solved_in": {"type": "text", "length": 60}, "solved_by": {"type": "text", "length": 60},
    "note": {"type": "text", "length": 400}, "analysis": {"type": "text"}, "analysis_by": {"type": "text", "length": 80}, "analysis_at": {"type": "datetime"}}}
ASSISTANT_TABLE: dict[str, Any] = {"description": "What the assistant did: request without codes, result, and the summary that waited for a confirmation", "fields": {
    "at": {"type": "datetime", "required": True}, "username": {"type": "text", "length": 60, "required": True}, "model": {"type": "text", "length": 80}, "request": {"type": "text", "length": 500},
    "action": {"type": "text", "length": 20, "required": True}, "result": {"type": "text", "length": 20, "required": True}, "entity": {"type": "text", "length": 60}, "record_id": {"type": "integer"},
    "title": {"type": "text", "length": 200}, "proposal": {"type": "text"}}}
RIGHTS_TABLE: dict[str, Any] = {"description": "Rights of roles that administrators changed; all others are those of the blueprint", "fields": {
    "role": {"type": "text", "length": 60, "required": True}, "name": {"type": "text", "length": 160, "required": True}, "allowed": {"type": "boolean", "required": True}},
    "unique": [["role", "name"]]}
SETTING_TABLE: dict[str, Any] = {"description": "Settings that differ from their first value, and changes that wait for a second person", "fields": {
    "name": {"type": "text", "length": 60, "required": True, "unique": True}, "chosen": {"type": "integer"}, "source": {"type": "text", "length": 400},
    "wanted": {"type": "integer"}, "wanted_source": {"type": "text", "length": 400}, "wanted_by": {"type": "text", "length": 60}}}


def coded(bp: dict[str, Any]) -> bool:
    return any(s.get("code") for x in bp.get("entities", {}).values() for s in x.get("steps", {}).values())


def _own(entity: str, numbered: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "sys_version": {"type": "integer", "required": True, "default": 1}, "sys_owner": {"type": "reference", "to": "sys_users", "required": True},
        "sys_org": {"type": "reference", "to": "sys_org"}, "sys_created_at": {"type": "datetime", "required": True},
        "sys_updated_at": {"type": "datetime", "required": True}, "sys_updated_by": {"type": "text", "length": 60, "required": True},
        "sys_state": {"type": "text", "length": 60}, "sys_flow": {"type": "text"}, "sys_waiting": {"type": "text"},
        "sys_reverses": {"type": "reference", "to": entity, "unique": True}}
    if numbered:
        out["sys_number"] = {"type": "text", "length": 40, "unique": True}
    return out


def database(bp: dict[str, Any]) -> dict[str, Any]:
    """The data model with the tables and columns that every generated application has."""
    model = {"entities": copy.deepcopy(SYSTEM_TABLES | ({"sys_limits": LIMIT_TABLE} if bp.get("data_limits") else {})
                                       | ({"sys_codes": CODE_TABLE} if coded(bp) else {}) | ({"sys_settings": SETTING_TABLE} if bp.get("settings") else {})
                                       | ({"sys_alerts": ALERT_TABLE} if bp.get("alerts") else {}) | ({"sys_defects": DEFECT_TABLE} if "defects" in bp else {})
                                       | ({"sys_assistant": ASSISTANT_TABLE} if "assistant" in bp else {}) | ({"sys_rights": RIGHTS_TABLE} if "rights" in bp else {}))}
    for name, e in bp["data_model"]["entities"].items():
        e = copy.deepcopy(e)
        e["fields"] |= _own(name, bool(bp.get("entities", {}).get(name, {}).get("number")))
        if name in {w["entity"] for w in bp.get("workflows", {}).values()}:
            e["indexes"] = [*e.get("indexes", []), ["sys_state"]]
        model["entities"][name] = e
    return model


# Words that workflows often use. A term of the blueprint (terminology) with an Arabic word comes first.
ARABIC = {
    "draft": "مسودة", "new": "جديد", "open": "مفتوح", "submitted": "مقدَّم", "in check": "قيد الفحص", "in review": "قيد المراجعة", "in progress": "قيد التنفيذ", "pending": "قيد الانتظار",
    "approved": "معتمد", "rejected": "مرفوض", "refused": "مرفوض", "cancelled": "ملغى", "closed": "مغلق", "completed": "مكتمل", "done": "منجز", "ordered": "تم الطلب", "posted": "مرحَّل",
    "ready": "جاهز", "sent": "مرسل", "issued": "صادر", "paid": "مدفوع", "active": "نشط", "inactive": "غير نشط", "on leave": "في إجازة", "left": "غادر", "expired": "منتهي",
    "submit": "تقديم", "confirm": "تأكيد", "approve": "موافقة", "authorize": "اعتماد", "reject": "رفض", "send back": "إعادة", "give back": "إعادة", "return": "إعادة", "cancel": "إلغاء",
    "reopen": "إعادة فتح", "expire": "إنهاء المهلة", "close": "إغلاق", "complete": "إكمال", "order": "إصدار أمر شراء", "post": "ترحيل", "release": "إجازة", "send": "إرسال", "issue": "إصدار",
    "refuse": "رفض", "start": "بدء", "pay": "دفع", "resubmit": "إعادة تقديم", "normal": "عادي", "urgent": "عاجل", "low": "منخفض", "high": "مرتفع", "medium": "متوسط"}


def _word(bp: dict[str, Any], name: str) -> dict[str, str]:
    """A state, a step or a value that has no texts of its own."""
    label = blueprint.words(name)
    own = {t["term"].lower(): t["term_ar"] for t in bp.get("terminology", []) if t.get("term_ar")}
    return {"label": label, "label_ar": own.get(label.lower()) or ARABIC.get(label.lower(), label)}


def _told(x: dict[str, Any]) -> dict[str, str]:
    """The texts that a state or a step has of its own, such as Pre-approval with its hyphen."""
    return {k: x[k] for k in ("label", "label_ar") if x.get(k)}


def _labels(x: dict, name: str) -> dict[str, str]:
    return {"label": x.get("label") or blueprint.words(name), "label_ar": x.get("label_ar") or x.get("label") or blueprint.words(name)}


def define(bp: dict[str, Any]) -> dict[str, Any]:
    entities, where = bp["data_model"]["entities"], blueprint.inherited(bp)
    flows = {w["entity"]: (k, w) for k, w in bp.get("workflows", {}).items()}
    places = bp.get("localization", {})
    out: dict[str, Any] = {
        "name": bp["project"]["name"], "name_ar": bp["project"].get("name_ar") or bp["project"]["name"], "blueprint": blueprint.digest(bp),
        "languages": places.get("languages", ["en"]), "currency": places.get("currency", "AED"), "timezone": places.get("timezone", "Asia/Dubai"),
        "roles": {r["key"]: {**_labels(r, r["key"]), "includes": where[r["key"]]} for r in bp["roles"]}, "entities": {}}
    if bp.get("data_limits"):  # only then, because not every back end knows them
        out["data_limits"] = [{"entity": n, "required": x.get("required", False)} for n, x in bp["data_limits"].items()]
    if coded(bp):
        out["codes"] = True
    if bp.get("exports"):
        out["exports"] = bp["exports"]
    if bp.get("settings"):
        out["settings"] = {k: {**_labels(s, k), "help": s.get("help", ""), "help_ar": s.get("help_ar") or s.get("help", ""), "default": s["default"],
                               "minimum": s["minimum"], "maximum": s["maximum"], "second_person": s.get("second_person", False)} for k, s in bp["settings"].items()}
    if bp.get("settings_access"):
        out["settings_access"] = {"read": [], "change": [], "confirm": [], **bp["settings_access"]}
    if "defects" in bp:
        out["defects"] = {"see": [], "work": [], **bp["defects"]}
    if bp.get("manual"):
        out["manual"] = [{"key": m["key"], "title": m["title"], "title_ar": m.get("title_ar") or m["title"], "steps": m["steps"], "steps_ar": m.get("steps_ar") or m["steps"], "words": m.get("words", []), "roles": m.get("roles", [])}
                         for m in bp["manual"]]
    if "rights" in bp:
        out["rights"] = {"conflicts": [{"rights": x["rights"], "message": x["message"], "message_ar": x.get("message_ar") or x["message"]} for x in bp["rights"].get("conflicts", [])]}
    if a := bp.get("assistant"):
        asked = {"after": [], "words": [], "count_field": "", "count_words": [], "offer": False, "optional": False, "choices": {}}
        line = {"words": [], "from": "", "to": "", "number": "", "place": "", "offer": False, "set": {}}
        out["assistant"] = {"roles": a["roles"], "see": a.get("see", []), "name": a.get("name", ""), "name_ar": a.get("name_ar") or a.get("name", ""), "avatar": a.get("avatar", "star"), "voice": a.get("voice", False), "words": a.get("words", {}), "examples": [{"text": x["text"], "text_ar": x.get("text_ar") or x["text"]} for x in a.get("examples", [])], "prepare": {"entity": a["prepare"]["entity"], "ready": a["prepare"].get("ready", ""), **({"as": _made_as(bp, a["prepare"]["as"])} if a["prepare"].get("as") else {}),
                            "fields": [asked | f for f in a["prepare"]["fields"]], "lines": [line | x for x in a["prepare"].get("lines", [])]}}
    if bp.get("dashboards"):
        out["dashboards"] = [{"key": d["key"], **_labels(d, d["key"]), "roles": d.get("roles", ["*"]), **{k: d[k] for k in ("about", "facts") if d.get(k)},
                              **({"show": [{"columns": [], **s} for s in d["show"]]} if d.get("show") else {})} for d in bp["dashboards"]]
    if bp.get("report_filters"):
        out["report_filters"] = bp["report_filters"]
    if bp.get("alerts"):
        out["alerts"] = [{"key": a["key"], **_labels(a, a["key"]), "entity": a["entity"], "where": a["where"], "roles": a.get("roles", []), "people": a.get("people", []),
                          "text": a["text"], "text_ar": a.get("text_ar") or a["text"]} for a in bp["alerts"]]
    out |= _pages(bp)
    placed = {n for m in bp.get("modules", []) for n in m["entities"]}
    out["modules"] = [{"key": m["key"], **_labels(m, m["key"]), "entities": m["entities"]} for m in bp.get("modules", [])]
    if rest := [n for n in entities if n not in placed]:
        out["modules"].append({"key": "more", "label": "More", "label_ar": "المزيد", "entities": rest})
    for name, e in entities.items():
        out["entities"][name] = _entity(bp, name, e, flows.get(name))
    for name in entities:  # which totals a change of this table touches, and which tables belong below a record
        for n, x in out["entities"].items():
            for f, s in x["fields"].items():
                if (r := s.get("rollup")) and r["entity"] == name:
                    out["entities"][name]["totals"].append({"entity": n, "field": f, "link": r["link"]})
                if s.get("to") == name and s["cascade"]:
                    out["entities"][name]["children"].append({"entity": n, "field": f})
    out["reports"] = {r["key"]: {**_labels(r, r["key"]), "entity": r["entity"], "group_by": r.get("group_by", ""), "measure": r["measure"],
                                 "field": r.get("field", ""), "where": r.get("where", []), "roles": r.get("roles", ["*"]),
                                 "chart": r.get("chart", "bar" if r.get("group_by") else "figure"), "dashboard": r.get("dashboard", False),
                                 **({"columns": r["columns"], "sort": r.get("sort", ""), "descending": r.get("descending", False)} if r.get("chart") == "list" else {}),
                                 **{k: r[k] for k in ("on", "by", "period") if r.get(k)}, **({"every": r["every"]} if "every" in r else {})}
                      for r in bp.get("reports", [])}
    out["reports"] |= _standard_reports(out)
    out["notifications"] = [{"event": x["event"], "roles": x.get("roles", []), **({"people": x["people"]} if x.get("people") else {}), "text": x["text"], "text_ar": x.get("text_ar") or x["text"]}
                            for x in bp.get("notifications", [])]
    for name, (_, w) in flows.items():
        out["notifications"] += [{"event": f"{name}.{t}", "roles": s["notify"], "text": f"{out['entities'][name]['label']}: {blueprint.words(t)}",
                                  "text_ar": f"{out['entities'][name]['label_ar']}: {_word(bp, t)['label_ar']}"}
                                 for t, s in w["transitions"].items() if s.get("notify")]
    return out


def _pages(bp: dict[str, Any]) -> dict[str, Any]:
    """The pages for daily work. Only when the blueprint has them, because not every back end knows them."""
    entities, out = bp["data_model"]["entities"], {}

    def both(x: dict, name: str) -> dict[str, str]:
        return {name: x.get(name, ""), f"{name}_ar": x.get(f"{name}_ar") or x.get(name, "")}

    def lines(x: dict, above: str) -> dict[str, Any]:
        return {"entity": x["entity"], "link": work_pages.link(entities, x["entity"], above), "order": x.get("order", ""), "minimum": x.get("minimum", 0), "follow": x.get("follow", {}),
                "fields": x["fields"], "lines": [lines(y, x["entity"]) for y in x.get("lines", [])], **({"facts": x["facts"]} if x.get("facts") else {}),
                **({"each": {**x["each"], "link": work_pages.link(entities, x["each"]["entity"], entities[above]["fields"][x["each"]["of"]]["to"])}} if x.get("each") else {})}
    if bp.get("compose"):
        out["compose"] = {n: {**both(c, "title"), "step": c.get("step", ""), "parts": [
            {"key": p["key"], **both(p, "title"), **both(p, "note"), **({"fields": p["fields"]} if p.get("fields") else {}), **({"lines": lines(p["lines"], n)} if p.get("lines") else {}),
             **({"facts": p["facts"]} if p.get("facts") else {})} for p in c["parts"]]} for n, c in bp["compose"].items()}
    if bp.get("desks"):
        out["desks"] = [{"key": d["key"], **_labels(d, d["key"]), "icon": d.get("icon", ""), **both(d, "note"), **both(d, "group"), "roles": d["roles"], "entity": d["entity"], "where": d.get("where", []),
                         "columns": d.get("columns", []), "actions": d.get("actions", []), "facts": d.get("facts", []), "compare": d.get("compare", False), "map": d.get("map", False),
                         "above": d.get("above", {}),
                         "show": [{"entity": s["entity"], "of": s.get("of", ""), "link": work_pages.link(entities, s["entity"], entities[d["entity"]]["fields"][s["of"]]["to"] if s.get("of") else d["entity"]), "columns": s.get("columns", [])} for s in d.get("show", [])],
                         "record": {**d["record"], "label_ar": d["record"].get("label_ar") or d["record"]["label"]} if d.get("record") else None} for d in bp["desks"]]
    if m := bp.get("map"):
        out["map"] = {"label": m.get("label", "Map"), "label_ar": m.get("label_ar", "الخريطة"), "roles": m.get("roles", ["*"]), "active": m.get("active", []), **{k: m[k] for k in ("entity", "station", "latitude", "longitude")},
                      "legs": {**m["legs"], "link": work_pages.link(entities, m["legs"]["entity"], m["entity"])},
                      "stops": {"kind": "", **m["stops"], "link": work_pages.link(entities, m["stops"]["entity"], m["legs"]["entity"])} if m.get("stops") else None}
    if bp.get("compare"):
        out["compare"] = [{"entity": c["entity"], "lines": c["lines"], "link": work_pages.link(entities, c["lines"], c["entity"]), "order": c.get("order", ""), "title": c["title"], "late": c.get("late", 0),
                           "columns": [{"label_ar": x["label"], **x} for x in c["columns"]]} for c in bp["compare"]]
    if bp.get("library"):
        out["library"] = True
    return out


def _made_as(bp: dict[str, Any], x: dict[str, Any]) -> dict[str, Any]:
    legs = {**x["legs"], "link": work_pages.link(bp["data_model"]["entities"], x["legs"]["entity"], x["entity"])}
    return {"entity": x["entity"], "values": x["values"], "legs": legs, "back": x.get("back", []), "onward": x.get("onward", []), "step": bp.get("compose", {}).get(x["entity"], {}).get("step", "")}


def _ways(entities: dict, here: str, path: str) -> list[tuple[str, str, dict]]:
    """Each step of a way with the table in which it starts."""
    out = []
    for part in path.split("."):
        fields = entities[here]["fields"]
        out.append((part, here, fields))
        here = fields[part].get("to", "") if part in fields else part
    return out


def _standard_reports(app: dict[str, Any]) -> dict[str, Any]:
    """A first page needs real figures. Where the blueprint names none, it counts the records and shows how many are in each state.
    The server still asks for the right to read the table and counts only the records that a person may see."""
    given, out = app["reports"].values(), {}
    standard = {"field": "", "where": [], "dashboard": True, "measure": "count"}
    seen = [(n, e) for n, e in app["entities"].items() if not e["screen"]["hidden"]]
    figures = [r for r in given if r["dashboard"] and r["chart"] == "figure"]
    if len(figures) < 3:  # what people work with counts more than lists of cities: tables with a workflow, then those with the most fields
        counted = {r["entity"] for r in figures if r["measure"] == "count"}
        first = sorted((x for x in seen if x[0] not in counted), key=lambda x: (not x[1]["workflow"], -len(x[1]["fields"])))[:4 - len(figures)]
        out |= {f"{n}_total": {**standard, "label": e["plural"], "label_ar": e["plural_ar"], "entity": n, "group_by": "", "chart": "figure", "roles": e["access"]["read"]} for n, e in first}
    for n, e in [x for x in seen if x[1]["workflow"]][:2]:
        if not any(r["entity"] == n and r["group_by"] == "sys_state" for r in given):
            out[f"{n}_states"] = {**standard, "label": f"{e['plural']} by state", "label_ar": f"{e['plural_ar']} حسب الحالة", "entity": n, "group_by": "sys_state", "chart": "bar", "roles": e["access"]["read"]}
    return {k: r for k, r in out.items() if k not in app["reports"]}


def _entity(bp: dict, name: str, e: dict, flow: tuple[str, dict] | None) -> dict[str, Any]:
    x, texts, screen = bp.get("entities", {}).get(name, {}), bp.get("fields", {}).get(name, {}), bp.get("screens", {}).get(name, {})
    fields: dict[str, Any] = {}
    facts = {k: r for k, r in bp.get("business_rules", {}).items() if r["entity"] == name}
    for f, s in e["fields"].items():
        t = texts.get(f, {})
        fields[f] = {
            "type": s["type"], **_labels(t, f.removesuffix("_id")), "help": t.get("help", ""), "help_ar": t.get("help_ar") or t.get("help", ""),
            "required": bool(s.get("required")), "length": s.get("length", 0), "min": s.get("min"), "max": s.get("max"),
            "precision": s.get("precision", 18 if s["type"] == "decimal" else 0), "scale": s.get("scale", 2 if s["type"] == "decimal" else 0),
            "values": [{"value": v, **_word(bp, str(v)), **{k: w for k, w in t.get("values", {}).get(str(v), {}).items() if w}} for v in s.get("values", [])],
            "default": s.get("default"), "unique": bool(s.get("unique")), "to": s.get("to", ""), "cascade": s.get("on_delete") == "cascade",
            "read_roles": t.get("read_roles", ["*"]), "write_roles": [] if t.get("read_only") else t.get("write_roles", ["*"]), "filter_by": t.get("filter_by", {}),
            "choices": t.get("choices", {}).get("where", []), "sort": t.get("choices", {}).get("sort", ""), "descending": t.get("choices", {}).get("descending", False),
            "compute": t.get("compute"), "rollup": t.get("rollup"), "format": t.get("format", ""),
            "given": blueprint._given(bp, name, f)}
        if t.get("series"):
            fields[f] |= {"series": {"digits": 4, **t["series"]}, "required": False}
        if t.get("numbered"):
            fields[f] |= {"numbered": t["numbered"], "required": False}  # an empty number is the next one
    texted = [f for f, s in fields.items() if s["type"] == "text" and not s["values"]]
    title = x.get("title") or texted[:1] or list(fields)[:1]
    access = e.get("access") or {}
    columns = screen.get("columns") or [f for f in fields if fields[f]["format"] != "multiline"][:7]
    sections = [{"title": s["title"], "title_ar": s.get("title_ar") or s["title"], "columns": s.get("columns", 2), "fields": s["fields"]}
                for s in screen.get("sections", [])] or [{"title": "", "title_ar": "", "columns": 2, "fields": list(fields)}]
    out = {
        **_labels(x, name), "plural": x.get("plural") or x.get("label") or blueprint.words(name),
        "plural_ar": x.get("plural_ar") or x.get("label_ar") or x.get("label") or blueprint.words(name),
        "title": title, "number": x.get("number", ""), "fields": fields, "unique": e.get("unique", []),
        "access": {op: access.get(op, []) for op in datamodel.OPERATIONS}, "scopes": x.get("scopes", {}), "filters": x.get("filters", {}),
        "locked_states": x.get("locked_states", []), "attachments": x.get("attachments", False), "reversal": x.get("reversal"),
        "sources": {n: place for r in facts.values() for n, place in r.get("sources", {}).items()}, "rules": bool(facts),
        "screen": {"columns": columns, "sections": sections, "sort": screen.get("sort", ""), "descending": screen.get("descending", not screen.get("sort")),
                   "hidden": screen.get("hidden", False)},
        "totals": [], "children": [], "workflow": None}
    if x.get("number_by"):
        out["number_by"] = x["number_by"]
    if x.get("steps"):
        out["steps"] = {k: {"code": s.get("code", False), "fields": s.get("fields", []), "required": s.get("required", []), "clear": s.get("clear", []), "stamp": s.get("stamp", {}), **({"below": s["below"]} if s.get("below") else {}), **({"records": s["records"]} if s.get("records") else {}),
                            "opens": {"minutes": 0, "setting": "", **s["opens"]} if s.get("opens") else None} for k, s in x["steps"].items()}
    if x.get("checks"):
        out["checks"] = [{"where": [], "latest": "", "valid_from": "", "valid_to": "", "from": "", "to": "", "steps": [], "above_steps": [], **c,
                          "message_ar": c.get("message_ar") or c["message"], **dict(zip(("link", "above"), blueprint._above(bp["data_model"]["entities"], name, c), strict=True))} for c in x["checks"]]
        for c in out["checks"]:
            c.setdefault("at_least", 0 if "at_most" in c else 1)
    if x.get("replaced_in"):
        out["replaced_in"] = x["replaced_in"]
    if d := x.get("person_days"):
        out["person_days"] = {"free_states": [], "apart": False, "kind": "", **d, "limits": [{"value": "", **limit} for limit in d.get("limits", [])]}
        fields[d["to"]]["after"] = d["from"]
    if x.get("hours"):
        out["hours"] = [{"period_of": "", "real_from": "", "real_to": "", "less": "", "minutes": 0, "days": 0, "free_states": [], "steps": [], **h, "message_ar": h.get("message_ar") or h["message"]} for h in x["hours"]]
    if x.get("attachment_roles"):
        out["attachment_roles"] = x["attachment_roles"]
    if x.get("title_ar"):
        out["title_ar"] = x["title_ar"]
    if x.get("creates"):
        out["creates"] = x["creates"]
    if "available" in x:
        out["available"] = [{**a, "message_ar": a.get("message_ar") or a["message"]} for a in x["available"]]
    if x.get("copies"):
        out["copies"] = {"lines": [], **x["copies"]}
    if x.get("own_changes"):
        out["own_changes"] = x["own_changes"]
    for f, t in texts.items():
        if t.get("take"):
            fields[f]["take"] = {"from": t["take"]["from"], "always": t["take"].get("always", False)}
        if t.get("choices", {}).get("offer_only"):
            fields[f]["offer_only"] = True
        if paths := _paths(t.get("choices", {}).get("where", [])):  # the choices depend on these values of the form
            fields[f]["period"] = sorted({*fields[f].get("period", []), *(p.split(".")[0] for p in paths)})
    if x.get("moves"):
        out["moves"] = [{"on": "create", "action": "", "when": [], "every": [], "unless_states": [], "set": {}, **m} for m in x["moves"]]
    if x.get("reach"):
        out["reach"] = {k: [[{"name": p, "link": work_pages.link(bp["data_model"]["entities"], p, here) if p not in fs else ""} for p, here, fs in _ways(bp["data_model"]["entities"], name, way)] for way in ways]
                        for k, ways in x["reach"].items()}
    if x.get("limits"):
        out["limits"] = x["limits"]
    if x.get("bookings"):  # only then, because not every back end knows them
        out["bookings"] = [{"resource": b["resource"], "from": b["from"], "to": b["to"], "period_of": b.get("period_of", ""), "free_states": b.get("free_states", []),
                            "draft_states": b.get("draft_states", []), "gap_minutes": b.get("gap_minutes", 0), **({"gap_setting": b["gap_setting"]} if b.get("gap_setting") else {}),
                            **({"over": {"label_ar": b["over"]["label"], "roles": [], "people": [], "text_ar": b["over"]["text"], **b["over"]}} if b.get("over") else {})} for b in x["bookings"]]
        for b in out["bookings"]:  # the form asks again for free ones when these values change
            fields[b["resource"]]["period"] = sorted({*fields[b["resource"]].get("period", []), *([b["period_of"]] if b["period_of"] else [b["from"], b["to"]])})
            if not b["period_of"]:
                fields[b["to"]]["after"] = b["from"]
    if flow:
        w = flow[1]
        out["workflow"] = {
            "key": flow[0], "states": {s: {**_word(bp, s), **_told(d), "final": bool(d.get("final")), "hours": (d.get("timeout") or {}).get("hours", 0)}
                                       for s, d in w["states"].items()},
            "transitions": {t: {**_word(bp, t), **_told(d), "from": d["from"], "to": d["to"], "roles": d["roles"], "comment": bool(d.get("comment")),
                                "approvals": bool(d.get("approvals"))} for t, d in w["transitions"].items()}}
    return out


def _paths(conditions: list[dict[str, Any]]) -> set[str]:
    return {c["path"] for c in conditions if "path" in c} | {p for c in conditions for p in _paths(c.get("all", []))}


def merged_rules(bp: dict[str, Any], entity: str) -> dict[str, dict[str, Any]]:
    return {k: {"logic": r["logic"], "name": r.get("name", ""), "version": r.get("version", 1)}
            for k, r in bp.get("business_rules", {}).items() if r["entity"] == entity}


def rule_cases(bp: dict[str, Any], entity: str) -> list[dict[str, Any]]:
    """The test cases of the rules of one entity, answered by all its rules together."""
    from ..engineering.rule_code import _joint
    found = merged_rules(bp, entity)
    order = rules.ordered({k: r["logic"] for k, r in found.items()})
    return [c for k in order for c in rules.cases_for(k, found[k]["logic"])["cases"]] if len(order) == 1 else _joint(found, order)


def flow_cases(bp: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    return {k: workflow.cases_for(w) for k, w in bp.get("workflows", {}).items()}
