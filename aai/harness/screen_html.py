"""A screen's specification (see screen_batches) as a mock-up: one English and one Arabic page, static HTML and CSS.

AAI writes the HTML with the UI kit (aai/ui_kit), so every page has the look of the finished application, the organisation's colours, labels, a data-testid on every control and the same
navigation, whatever the size of the model that described the screen."""

from __future__ import annotations

import json
import re
from functools import cache
from html import escape
from typing import Any

from .. import ui_kit
from ..ui_kit import design

WORDS = {
    "note": ("Design preview with sample data. Nothing is saved.", "معاينة تصميم ببيانات توضيحية. لا يتم حفظ أي شيء."),
    "search": ("Search", "بحث"), "all": ("All", "الكل"), "messages": ("Messages of this screen", "رسائل هذه الشاشة"),
    "screens": ("Screens", "الشاشات"), "required": ("Required", "إلزامي"), "records": ("Records", "السجلات"),
    "theme": ("Appearance", "المظهر"), "light": ("Light", "فاتح"), "dark": ("Dark", "داكن"), "premium": ("Premium", "مميز"), "choose": ("Choose", "اختر"), "other": ("العربية", "English"),
}
INPUTS = {"text", "number", "date", "time", "datetime", "email", "tel", "file", "password"}
# What a person may ask for on every page, besides colours and font (see screen_batches). The rest of the look comes from aai/ui_kit.
LOOK = {"buttons": ("start", "end"), "button_size": ("normal", "large"), "density": design.DENSITY, "navigation": design.NAVIGATION, "corners": design.CORNERS,
        "theme": design.THEMES}
OWN_CSS = {("buttons", "end"): ".acts{justify-content:flex-end}", ("button_size", "large"): ".btn{min-block-size:3.2rem;padding-inline:1.6rem;font-size:1.05rem}"}
ARABIC = re.compile(r"[\u0600-\u06ff]")
_STATUS = re.compile(r"^(?:\w+ )?(?:status|state)$|الحالة", re.I)
_AMOUNT = re.compile(r"-?[\d,. ]*\d[\d,. ]*(?:%| ?[A-Z]{3})?|[A-Z]{3} ?-?[\d,.]+")

def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def give_test_ids(spec: dict[str, Any]) -> None:
    """Give every field and action its data-testid: <screen>-<label>, unique on the screen. One that it has already stays, because tests use it."""
    seen: set[str] = {f"{spec['id']}-{own}" for own in ("search", "status-filter", "language", *(f"theme-{t}" for t in design.THEMES))}  # of the page itself
    for item in [*spec["fields"], *spec["actions"]]:
        if item.get("testid") in seen:
            del item["testid"]
        elif item.get("testid"):
            seen.add(item["testid"])
    for part, name in (("fields", "field"), ("actions", "action")):
        for n, item in enumerate(spec[part], 1):
            if item.get("testid"):
                continue
            base = f"{spec['id']}-{slug(item['label'])[:40].strip('-') or f'{name}-{n}'}"
            value, i = base, 1
            while value in seen:
                i += 1
                value = f"{base}-{i}"
            seen.add(value)
            item["testid"] = value


@cache
def _system(name: str, about: str, theme: str) -> dict[str, Any]:
    wish = json.loads(theme)
    return design.system(name, wish.get("domain") or design.choose(about), wish)


def system(app: str, screens: list[dict[str, Any]], theme: dict[str, Any]) -> dict[str, Any]:
    """The design system of the pages: the organisation's colours and what was chosen for this kind of business."""
    return _system(app, " ".join([app, *(f"{s['title']} {s['purpose']}" for s in screens)])[:6000], json.dumps(theme, sort_keys=True, default=str))


def _icon(name: str, more: str = "") -> str:
    return f'<i class="i i-{name}{more}" aria-hidden="true"></i>'


def _amount(value: str) -> float | None:
    """The number in a sample value such as "AED 1,250.00", otherwise None."""
    if not _AMOUNT.fullmatch(value.strip()):
        return None
    try:
        return float(re.sub(r"[^\d.-]", "", value))
    except ValueError:
        return None


def page(spec: dict[str, Any], screens: list[dict[str, Any]], theme: dict[str, Any], app: dict[str, str], arabic: bool, words: dict[str, str] | None = None) -> str:
    """``words`` holds the other language of options and sample values; a text that is not in it is shown as it is."""
    look = system(app["en"], screens, theme)

    def word(key: str) -> str:
        return escape(WORDS[key][arabic])

    def name(item: dict[str, Any], key: str = "label") -> str:
        return escape(str((item.get(f"{key}_ar") if arabic else "") or item[key]))

    def say(value: str) -> str:
        return words[value] if words and value in words and bool(ARABIC.search(value)) != arabic else value

    def option(value: str) -> str:
        shown = say(value)
        return f"<option>{escape(value)}</option>" if shown == value else f'<option value="{escape(value, quote=True)}">{escape(shown)}</option>'

    def field(f: dict[str, Any]) -> str:
        fid = f'f-{f["testid"]}'
        attrs = f'id="{fid}" data-testid="{f["testid"]}"' + (" required" if f["required"] else "")
        value = escape(say(f["sample"]), quote=True)
        if f["type"] == "checkbox":
            return f'<label class="check"><input type="checkbox" {attrs}> <span>{name(f)}</span></label>'
        if f["type"] == "select":
            options = "".join(option(o) for o in f["options"])
            control = f"<select {attrs}><option value=\"\">{word('choose')}</option>{options}</select>"
        elif f["type"] == "textarea":
            control = f'<textarea rows="3" {attrs}>{value}</textarea>'
        else:
            kind = {"datetime": "datetime-local"}.get(f["type"], f["type"])
            shown = f' value="{value}"' if value and (
                f["type"] in ("text", "email", "tel", "number") or f["type"] == "date" and re.fullmatch(r"\d{4}-\d\d-\d\d", f["sample"])) else ""
            control = f'<input type="{kind}"{shown} {attrs}>'
        hint = f'<small>{escape(f["validation"])}</small>' if f["validation"] and not arabic else ""
        classes = "field" + (" must" if f["required"] else "") + (" wide" if f["type"] == "textarea" else "")
        return f'<div class="{classes}"><label for="{fid}">{name(f)}</label>{control}{hint}</div>'

    def cell(n: int, value: str) -> str:
        shown = f'<span class="chip {design.tone(value)}">{escape(say(value))}</span>' if n == status and value else escape(say(value))
        return f'<td data-label="{name(columns[n])}"{" class=" + chr(34) + "end" + chr(34) if n in amounts else ""}>{shown}</td>'

    suffix = "-ar" if arabic else ""
    title, sid = name(spec, "title"), spec["id"]
    nav = "".join(f'<li><a href="{s["id"]}{suffix}" data-testid="nav-{s["id"]}"' + (' aria-current="page"' if s["id"] == sid else "")
                  + f'>{_icon(design.icon(s["title"]))}{name(s, "title")}</a></li>' for s in screens)
    body = []
    columns, rows = spec["columns"], spec["rows"]
    status = next((i for i, c in enumerate(columns) if _STATUS.search(c["label"])), None)
    amounts = [i for i in range(1, len(columns)) if rows and all(_amount(r[i]) is not None for r in rows)]
    bar = "".join(f'<button type="button" class="btn {a["kind"]}" data-testid="{a["testid"]}">{name(a)}</button>' for a in spec["actions"])
    on_top = bool(bar) and (not spec["fields"] or spec["layout"] == "details" and not any(f["editable"] for f in spec["fields"]))
    if columns:
        if spec["layout"] == "analytics" and amounts:
            most = max(abs(_amount(r[amounts[0]]) or 0) for r in rows) or 1
            lines = "".join(f'<span>{escape(say(r[0]))}</span><span class="track"><i style="inline-size:{abs(_amount(r[amounts[0]]) or 0) / most * 100:.0f}%"></i></span>'
                            f"<b>{escape(r[amounts[0]])}</b>" for r in rows)
            body.append(f'<section class="card"><header><h2>{name(columns[amounts[0]])}</h2></header><div class="bars">{lines}</div></section>')
        find = ""
        if spec["layout"] in ("list", "approval"):
            find = (f'<div class="field grow"><label for="find">{word("search")}</label><span class="with">{_icon("search")}'
                    f'<input id="find" type="search" data-testid="{sid}-search"></span></div>')
            if status is not None:
                options = "".join(option(v) for v in dict.fromkeys(r[status] for r in rows))
                find += (f'<div class="field"><label for="only">{name(columns[status])}</label><select id="only" data-testid="{sid}-status-filter"><option value="">{word("all")}</option>'
                         f"{options}</select></div>")
            find = f'<div class="toolbar">{find}</div>'
        head = "".join(f'<th scope="col"{" class=" + chr(34) + "end" + chr(34) if n in amounts else ""}>{name(c)}</th>' for n, c in enumerate(columns))
        lines = "".join("<tr>" + "".join(cell(n, v) for n, v in enumerate(r)) + "</tr>" for r in rows)
        body.append(f'<section class="card flush" aria-label="{word("records")}">{find}<div class="scroll"><table class="cards"><thead><tr>{head}</tr></thead>'
                    f"<tbody>{lines}</tbody></table></div></section>")
    if spec["fields"] and spec["layout"] == "details" and not any(f["editable"] for f in spec["fields"]):
        shown = "".join(f'<div><dt>{name(f)}</dt><dd data-testid="{f["testid"]}">{escape(say(f["sample"])) or "—"}</dd></div>' for f in spec["fields"])
        body.insert(0, f'<section class="card"><dl class="facts">{shown}</dl></section>')
    elif spec["fields"]:
        body.insert(0 if spec["layout"] == "form" else len(body), f'<form class="card"><div class="fields">{"".join(field(f) for f in spec["fields"])}</div>'
                    + (f'<footer class="acts">{bar}</footer>' if bar else "") + "</form>")
    if spec["messages"]:
        kinds = {"error": ("bad", "error"), "success": ("good", "done")}
        body.append(f'<section class="card stack"><h2>{word("messages")}</h2>' + "".join(
            f'<div class="banner {kinds.get(m["kind"], ("", "info"))[0]}">{_icon(kinds.get(m["kind"], ("", "info"))[1])}<div>{name(m, "text")}</div></div>' for m in spec["messages"]) + "</section>")
    lead = "" if arabic else f"<p>{escape(spec['purpose'])}</p>"
    organisation = f'<small>{escape(str(theme["organization"]))}</small>' if theme.get("organization") else ""
    # The three themes can be compared without a script: a chosen button changes the colours of the page.
    themes = "".join(f'<label class="check"><input type="radio" name="theme" id="t-{t}" data-testid="{sid}-theme-{t}"{" checked" if t == look["theme"] else ""}>{word(t)}</label>' for t in design.THEMES)
    content = (f'<body>\n<div class="app{" top" if look["navigation"] == "top" else ""}">\n<div class="rail"><span class="brand"><span class="mark">{_icon(look["icon"])}</span>'
               f'<span>{escape(app["ar" if arabic else "en"])}{organisation}</span></span><nav aria-label="{word("screens")}"><ul>{nav}</ul></nav></div>\n'
               f'<div>\n<header class="topbar"><fieldset class="row themes"><legend class="sr">{word("theme")}</legend>{themes}</fieldset>'
               f'<a class="btn plain" href="{sid}{"" if arabic else "-ar"}" data-testid="{sid}-language" lang="{"en" if arabic else "ar"}">{_icon("language")}{word("other")}</a></header>\n'
               f'<main class="page">\n<header class="head"><div><h1>{title}</h1>{lead}</div>{f"<div class={chr(34)}row acts{chr(34)}>{bar}</div>" if on_top else ""}</header>\n' + "\n".join(body)
               + f'\n<p class="quiet">{word("note")}</p>\n</main>\n</div>\n</div>\n</body>')
    style = (ui_kit.style(look, content) + "".join(OWN_CSS.get((k, theme.get(k)), "") for k in LOOK) + ".themes{margin-inline-end:auto}.themes .check{min-block-size:2.6rem}"
             + "@media (max-width:62rem){.rail{position:static;display:flex;block-size:auto;inline-size:auto;box-shadow:none}}"  # there is no script to open a drawer
             + "".join(f"\n:root:has(#t-{t}:checked){{{design.variables(look, t)}color-scheme:{'dark' if t == 'dark' else 'light'}}}" for t in design.THEMES))
    return (f'<!DOCTYPE html>\n<html lang="{"ar" if arabic else "en"}" dir="{"rtl" if arabic else "ltr"}" data-theme="{look["theme"]}">\n<head>\n<meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>{title}</title>\n<style>{style}</style>\n</head>\n{content}\n</html>\n')


def dressed(spec: dict[str, Any], screens: list[dict[str, Any]], theme: dict[str, Any], app: dict[str, str], arabic: bool, words: dict[str, str] | None = None) -> str:
    """The page with the look that a person chose for this screen in a redesign (see design_pages)."""
    html = page(spec, screens, {**theme, **(spec.get("look") or {})}, app, arabic, words)
    return html.replace("</style>", spec["css"] + "</style>", 1) if spec.get("css") else html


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
           "- On a narrow window the navigation moves above the content, the fields use one column and the rows of a table become cards.",
           "- Every mock-up can be seen in the light, the dark and the premium theme: choose one at the top of the page.", ""]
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
