"""A screen's specification (see screen_batches) as a mock-up: one English and one Arabic page, static HTML and CSS.

AAI writes the HTML, so every page has the organisation's colours, labels, a data-testid on every control and the same
navigation, whatever the size of the model that described the screen."""

from __future__ import annotations

import re
from html import escape
from typing import Any

WORDS = {
    "note": ("Design preview with sample data. Nothing is saved.", "معاينة تصميم ببيانات توضيحية. لا يتم حفظ أي شيء."),
    "search": ("Search", "بحث"), "all": ("All", "الكل"), "messages": ("Messages of this screen", "رسائل هذه الشاشة"),
    "screens": ("Screens", "الشاشات"), "required": ("Required", "إلزامي"), "records": ("Records", "السجلات"),
    "choose": ("Choose", "اختر"), "other": ("العربية", "English"),
}
INPUTS = {"text", "number", "date", "time", "datetime", "email", "tel", "file", "password"}
# What a person may ask for on every page, besides colours and font (see screen_batches)
LOOK = {"buttons": ("start", "end"), "button_size": ("normal", "large"), "density": ("comfortable", "compact"), "navigation": ("side", "top")}
LOOK_CSS = {
    ("buttons", "end"): ".bar{justify-content:flex-end}", ("button_size", "large"): "button{min-height:52px;padding:13px 26px;font-size:17px}",
    ("density", "compact"): "main{padding:18px}.card{padding:12px}.grid{gap:8px 14px}th,td{padding:6px 10px}input:not([type=checkbox]),select{min-height:34px;padding:5px 10px}",
    ("navigation", "top"): ".shell{grid-template-columns:1fr;min-height:0}nav{display:flex;flex-wrap:wrap;border:0;border-bottom:1px solid #dbe3ed}",
}
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
_STATUS = re.compile(r"^(?:\w+ )?status$|الحالة", re.I)

CSS = """*{box-sizing:border-box}body{margin:0;font-family:FONT;background:#f3f6fa;color:#172b43;line-height:1.5}
.top{background:PRIMARY;color:ONPRIMARY;padding:14px 24px;display:flex;justify-content:space-between;gap:16px;align-items:center}
.top a{color:inherit}.brand{font-size:19px;font-weight:700}.shell{display:grid;grid-template-columns:240px minmax(0,1fr);min-height:92vh}
nav{background:#fff;border-inline-end:1px solid #dbe3ed;padding:16px 12px}nav a{display:block;padding:9px 12px;border-radius:8px;color:#33465e;
text-decoration:none;font-size:14px;overflow-wrap:anywhere}nav a[aria-current]{background:#e8eef6;color:#172b43;font-weight:700;
border-inline-start:4px solid ACCENT}main{padding:28px;min-width:0;max-width:1240px}h1{margin:0 0 16px;font-size:26px}h2{font-size:17px;margin:0 0 14px}
.lead{margin:-10px 0 20px;color:#4a5d75}.card{background:#fff;border:1px solid #dbe3ed;border-radius:12px;padding:20px;margin:0 0 20px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px 20px}.wide{grid-column:1/-1}
label{display:block;font-weight:600;font-size:14px}label.check{display:flex;gap:8px;align-items:center}
input:not([type=checkbox]),select,textarea{display:block;width:100%;min-height:42px;margin-top:6px;padding:9px 12px;border:1px solid #8b9db3;border-radius:8px;
font:inherit;font-weight:400;background:#fff;color:inherit}.req{color:#b42318}.hint{display:block;font-weight:400;margin-top:4px;font-size:13px;color:#4a5d75}
.bar{display:flex;flex-wrap:wrap;gap:12px;margin-top:20px}button{min-height:42px;padding:9px 18px;border-radius:8px;border:1px solid #8b9db3;background:#fff;
color:#172b43;font:inherit;font-weight:600;cursor:pointer}button.primary{background:PRIMARY;color:ONPRIMARY;border-color:PRIMARY}
button.danger{color:#b42318;border-color:#b42318}:focus-visible{outline:3px solid ACCENT;outline-offset:2px}.scroll{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:14px}th{text-align:start;background:#e8eef6}th,td{padding:11px 12px;border-bottom:1px solid #dbe3ed}
dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;margin:0}dt{font-size:13px;color:#4a5d75}dd{margin:2px 0 0;font-weight:600}
.msg{border-inline-start:4px solid #8b9db3;padding:8px 12px;margin:0 0 10px;background:#f7f9fc}.msg.error{border-color:#b42318}.msg.success{border-color:#18794e}
.note{color:#4a5d75;font-size:13px}@media(max-width:760px){.shell{grid-template-columns:1fr}nav{border:0;border-bottom:1px solid #dbe3ed}main{padding:16px}}"""


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def give_test_ids(spec: dict[str, Any]) -> None:
    """Give every field and action its data-testid: <screen>-<label>, unique on the screen."""
    seen: set[str] = {f"{spec['id']}-search", f"{spec['id']}-status-filter"}
    for part, name in (("fields", "field"), ("actions", "action")):
        for n, item in enumerate(spec[part], 1):
            base = f"{spec['id']}-{slug(item['label'])[:40].strip('-') or f'{name}-{n}'}"
            value, i = base, 1
            while value in seen:
                i += 1
                value = f"{base}-{i}"
            seen.add(value)
            item["testid"] = value


def _dark(colour: str) -> bool:
    def linear(v: int) -> float:
        c = v / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (linear(int(colour[i:i + 2], 16)) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.18  # white text has the better contrast below this


def style(theme: dict[str, Any]) -> str:
    def colour(key: str, default: str) -> str:
        return str(theme[key]) if _COLOUR.fullmatch(str(theme.get(key) or "")) else default
    primary = colour("primary_color", "#173456")
    font = re.sub(r"[^\w ,-]", "", str(theme.get("font") or "")).strip(" ,")
    return (CSS.replace("ONPRIMARY", "#ffffff" if _dark(primary) else "#101828").replace("PRIMARY", primary)
            .replace("ACCENT", colour("accent_color", colour("secondary_color", "#2463b5")))
            .replace("FONT", (font + "," if font else "") + "'Segoe UI',Tahoma,Arial,sans-serif")
            + "".join(LOOK_CSS.get((k, theme.get(k)), "") for k in LOOK))


def page(spec: dict[str, Any], screens: list[dict[str, Any]], theme: dict[str, Any], app: dict[str, str], arabic: bool) -> str:
    def word(key: str) -> str:
        return escape(WORDS[key][arabic])

    def name(item: dict[str, Any], key: str = "label") -> str:
        return escape(str((item.get(f"{key}_ar") if arabic else "") or item[key]))

    def field(f: dict[str, Any]) -> str:
        attrs = f'data-testid="{f["testid"]}"' + (" required" if f["required"] else "")
        value = escape(f["sample"], quote=True)
        text = name(f) + (f' <span class="req" title="{word("required")}">*</span>' if f["required"] else "")
        if f["type"] == "checkbox":
            return f'<label class="check"><input type="checkbox" {attrs}> <span>{text}</span></label>'
        if f["type"] == "select":
            options = "".join(f"<option>{escape(o)}</option>" for o in f["options"])
            control = f"<select {attrs}><option value=\"\">{word('choose')}</option>{options}</select>"
        elif f["type"] == "textarea":
            control = f'<textarea rows="3" {attrs}>{value}</textarea>'
        else:
            kind = {"datetime": "datetime-local"}.get(f["type"], f["type"])
            shown = f' value="{value}"' if value and (
                f["type"] in ("text", "email", "tel", "number") or f["type"] == "date" and re.fullmatch(r"\d{4}-\d\d-\d\d", f["sample"])) else ""
            control = f'<input type="{kind}"{shown} {attrs}>'
        hint = f'<span class="hint">{escape(f["validation"])}</span>' if f["validation"] and not arabic else ""
        return f'<label{" class=" + chr(34) + "wide" + chr(34) if f["type"] == "textarea" else ""}>{text}{control}{hint}</label>'

    suffix = "-ar" if arabic else ""
    title, sid = name(spec, "title"), spec["id"]
    nav = "".join(f'<a href="{s["id"]}{suffix}" data-testid="nav-{s["id"]}"' + (' aria-current="page"' if s["id"] == sid else "")
                  + f'>{name(s, "title")}</a>' for s in screens)
    body = []
    columns, rows = spec["columns"], spec["rows"]
    if columns:
        find = ""
        if spec["layout"] in ("list", "approval"):
            find = f'<label>{word("search")}<input type="search" data-testid="{sid}-search"></label>'
            status = next((i for i, c in enumerate(columns) if _STATUS.search(c["label"])), None)
            if status is not None:
                options = "".join(f"<option>{escape(v)}</option>" for v in dict.fromkeys(r[status] for r in rows))
                find += (f'<label>{name(columns[status])}<select data-testid="{sid}-status-filter"><option value="">{word("all")}</option>'
                         f'{options}</select></label>')
            find = f'<div class="grid" style="margin-bottom:16px">{find}</div>'
        head = "".join(f'<th scope="col">{name(c)}</th>' for c in columns)
        lines = "".join("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in r) + "</tr>" for r in rows)
        body.append(f'<section class="card"><h2>{word("records")}</h2>{find}<div class="scroll"><table><thead><tr>{head}</tr></thead>'
                    f'<tbody>{lines}</tbody></table></div></section>')
    buttons = "".join(f'<button type="button" class="{a["kind"]}" data-testid="{a["testid"]}">{name(a)}</button>' for a in spec["actions"])
    bar = f'<div class="bar">{buttons}</div>' if buttons else ""
    if spec["fields"] and spec["layout"] == "details" and not any(f["editable"] for f in spec["fields"]):
        shown = "".join(f'<div><dt>{name(f)}</dt><dd data-testid="{f["testid"]}">{escape(f["sample"]) or "—"}</dd></div>' for f in spec["fields"])
        body.insert(0, f'<section class="card"><dl>{shown}</dl>{bar}</section>')
    elif spec["fields"]:
        body.insert(0 if spec["layout"] == "form" else len(body), f'<form class="card"><div class="grid">{"".join(field(f) for f in spec["fields"])}</div>{bar}</form>')
    elif bar:
        body.append(f'<section class="card">{bar}</section>')
    if spec["messages"]:
        body.append(f'<section class="card"><h2>{word("messages")}</h2>' + "".join(
            f'<p class="msg {m["kind"]}">{name(m, "text")}</p>' for m in spec["messages"]) + "</section>")
    lead = "" if arabic else f'<p class="lead">{escape(spec["purpose"])}</p>'
    brand = escape(" · ".join(x for x in (str(theme.get("organization") or ""), app["ar" if arabic else "en"]) if x))
    other = f'<a href="{sid}{"" if arabic else "-ar"}" data-testid="{sid}-language" lang="{"en" if arabic else "ar"}">{word("other")}</a>'
    return (f'<!DOCTYPE html>\n<html lang="{"ar" if arabic else "en"}" dir="{"rtl" if arabic else "ltr"}">\n<head>\n<meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>{title}</title>\n<style>{style(theme)}</style>\n'
            f'</head>\n<body>\n<header class="top"><span class="brand">{brand}</span>{other}</header>\n<div class="shell">\n'
            f'<nav aria-label="{word("screens")}">{nav}</nav>\n<main>\n<h1>{title}</h1>{lead}\n' + "\n".join(body)
            + f'\n<p class="note">{word("note")}</p>\n</main>\n</div>\n</body>\n</html>\n')


def _cell(value: Any) -> str:
    return " ".join(str(value).replace("|", "/").split())


def document(title: str, specs: list[dict[str, Any]], stories: list[dict[str, Any]], no_screen: list[str], theme: dict[str, Any],
             kept: list[str], notes: list[str], hidden: dict[str, list[str]], feedback: str) -> str:
    """docs/aai/UI_UX_DESIGN.md: what a person approves and what development builds."""
    look = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in theme.items()) or "AAI's standard look (no organisation theme is configured)"
    out = [f"# Screen design: {title}", "", "AAI wrote this document from the approved user stories, in small groups. The mock-ups show sample data.",
           "", "## Look and accessibility", "", f"- Theme: {_cell(look)}",
           "- Every screen has an English page and an Arabic page (`-ar`, right to left) with the same controls and the same data-testid.",
           "- Every control has a visible label, required fields are marked with *, and the keyboard focus is visible.",
           "- On a narrow window the navigation moves above the content and the fields use one column.", ""]
    if notes or hidden:
        out += ["## Check before you approve", "", *(f"- {n}" for n in notes),
                *(f"- {sid}: the stories name data that the screen does not show: {', '.join(names)}" for sid, names in hidden.items()), ""]
    if feedback:
        out += ["## Changes asked for", "", *(f"> {line}" for line in feedback.strip().splitlines()), ""]
    out += ["## Screens", ""]
    for s in specs:
        out += [f"### {s['id']}: {s['title']} / {s['title_ar'] or s['title']}", "", s["purpose"], "",
                f"- Files: `mockups/{s['id']}.html`, `mockups/{s['id']}-ar.html`", f"- Layout: {s['layout']}",
                f"- Roles: {', '.join(s['roles']) or 'not named in the stories'}", *(f"- {k}: {v}" for k, v in s["covers"].items()), ""]
        if s["fields"]:
            out += ["| Field | Arabic | Type | Required | Validation | data-testid |", "|---|---|---|---|---|---|",
                    *(f"| {_cell(f['label'])} | {_cell(f['label_ar'])} | {f['type']}{': ' + _cell(', '.join(f['options'])) if f['options'] else ''} |"
                      f" {'yes' if f['required'] else 'no'} | {_cell(f['validation'])} | {f['testid']} |" for f in s["fields"]), ""]
        if s["columns"]:
            out += ["Table columns: " + ", ".join(f"{c['label']} / {c['label_ar'] or c['label']}" for c in s["columns"]), ""]
        if s["actions"]:
            out += ["| Action | Arabic | Story | data-testid |", "|---|---|---|---|",
                    *(f"| {_cell(a['label'])} | {_cell(a['label_ar'])} | {a['story']} | {a['testid']} |" for a in s["actions"]), ""]
        if s["messages"]:
            out += ["Messages:", "", *(f"- {m['kind']}: {m['text']} / {m['text_ar'] or m['text']}" for m in s["messages"]), ""]
    where: dict[str, list[str]] = {}
    for s in specs:
        for sid in s["stories"]:
            where.setdefault(sid, []).append(s["id"])
    out += ["## Stories and their screens", "", "| Story | Title | Screen |", "|---|---|---|",
            *(f"| {s['id']} | {_cell(s.get('title', ''))} | {', '.join(where.get(str(s['id']), [])) or 'none: works without a screen'} |"
              for s in stories), ""]
    if no_screen:
        out += ["The model found that these stories need no screen. Ask for a change if one of them does: " + ", ".join(no_screen) + ".", ""]
    if kept:
        out += ["## Screens of the earlier design, kept unchanged", "", *(f"- {k}" for k in kept), ""]
    return "\n".join(out)
