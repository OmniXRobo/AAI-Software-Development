"""What a person wants changed in a redesign: read by the local model as data, checked here, and applied by fixed code.

The model never writes HTML. It chooses from a closed list (colours, menu, spacing, titles, labels, new fields, order, kind of
screen). Whatever is not on the list, or does not fit the screen, is named as not done, so nothing is dropped in silence."""
from __future__ import annotations

import json
import re
from html import escape, unescape
from html.parser import HTMLParser
from typing import Any

from ..llm.json_repair import parse_lenient
from ..llm.types import ChatMessage, ChatRequest, LLMError
from .light_design import WORDS, Asked

LAYOUTS = ("form", "list", "details", "approval", "analytics")
LIMIT = 4000
_MARKED = re.compile(r"\AChanges requested by the person \(screens: ([a-z0-9, -]+)\):\n(.*?)\n\[end of changes\]\s*", re.S)
_STANDARD = "Compose complete requirement-specific application screens"

COLOURS = {"accent", "menu", "header", "page", "card"}
CHOICES = {"theme": ("light", "dark", "premium"), "menu_position": ("side", "other_side", "top"), "spacing": ("normal", "compact", "roomy"),
           "corners": ("soft", "square", "round"), "text_size": ("normal", "small", "large"), "form_columns": ("2", "1", "3")}  # first: as it is
NAMED = {"red": "#b3261e", "green": "#1b7f4b", "blue": "#1f5fbf", "navy": "#10253b", "black": "#111111", "white": "#ffffff", "orange": "#c2570c",
         "yellow": "#f2c230", "purple": "#6b3fa0", "teal": "#176b78", "grey": "#5b6675", "gray": "#5b6675", "gold": "#b8892b", "brown": "#6d4c33",
         "pink": "#c2407a", "maroon": "#7a1f2b"}
INPUTS = ("text", "number", "date", "time", "email", "tel", "checkbox", "file")
TYPES = (*INPUTS, "select", "textarea", "button")

CONTROL = r"(?:<input\b[^>]*>|<select\b[^>]*>.*?</select\s*>|<textarea\b[^>]*>.*?</textarea\s*>)"
LABEL = r"<label\b[^>]*>[^<]*"
FIELD = re.compile(rf"<div\b[^>]*>\s*{LABEL}</label\s*>\s*{CONTROL}\s*</div\s*>|{LABEL}</label\s*>\s*{CONTROL}|{LABEL}{CONTROL}[^<]*</label\s*>", re.I | re.S)


def split(instructions: str) -> tuple[str, str, list[str] | None]:
    """(what the person asked, the standing brief, the screens it is for; None means all)."""
    m = _MARKED.match(instructions or "")
    if m:
        names = [x.strip() for x in m[1].split(",") if x.strip()]
        return m[2].strip()[:LIMIT], instructions[m.end():].strip(), None if names == ["all"] else names
    text = (instructions or "").strip()
    return ("", text, None) if text.startswith(_STANDARD) else (text[:LIMIT], text, None)


def clean(value: Any, limit: int = 80) -> str:
    """One line of plain text from the model, or nothing."""
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return ""
    text = " ".join(str(value).split())
    return "" if len(text) > limit or re.search(r"[<>=]", text) else text


def core(text: str) -> str:
    return " ".join(unescape(text).split()).rstrip(":：*").strip()


def same(a: str, b: str) -> bool:
    a, b = core(a), core(b)
    other = WORDS.get(a) or next((ar for ar, en in WORDS.items() if en.casefold() == a.casefold()), "")
    return bool(a) and b.casefold() in (a.casefold(), other.casefold() or a.casefold())


class _Texts(HTMLParser):
    """The visible texts of the page with their place in the source."""
    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=False)
        self.lines = [0] + [m.end() for m in re.finditer("\n", source)]
        self.quiet = 0
        self.found: list[tuple[int, str]] = []
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.quiet += tag in ("style", "script", "title", "textarea")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title", "textarea") and self.quiet:
            self.quiet -= 1

    def handle_data(self, data):
        if not self.quiet and data.strip():
            line, column = self.getpos()
            self.found.append((self.lines[line - 1] + column, data))


def texts(source: str) -> list[str]:
    return list(dict.fromkeys(core(d) for _, d in _Texts(source).found if core(d)))


def heading(source: str) -> str:
    m = re.search(r"<h[12]\b[^>]*>(.*?)</h[12]\s*>", source, re.I | re.S)
    return core(re.sub(r"<[^>]+>", "", m[1])) if m else ""


# ---------------------------------------------------------------- the question to the model
def _ask(gateway: Any, agent: Any, system: str, user: str, limit: int) -> dict[str, Any]:
    problem = ""
    for _ in range(2):
        try:
            answer = gateway.chat(agent.model_purpose, ChatRequest([ChatMessage("system", system), ChatMessage("user", user)], json_mode=True, max_tokens=limit),
                                  required=agent.required_capabilities)
            data = parse_lenient(answer.content, close=False)
            if isinstance(data, dict):
                return data
            problem = "the answer was not a JSON object"
        except (LLMError, ValueError) as e:
            problem = str(e)
    raise ValueError(problem[:300])


PROMPT = (
    "A person asks for changes to the design of existing screens. Split the request into single changes and return JSON {\"changes\": [...]}, one entry for EVERY"
    " wish in the request, in its order. Never add a change that the person did not ask for. Each entry has quote (the exact words of the request it comes from) and op:\n"
    "colour: part (buttons|menu|top bar|background|panels), value (colour name in English or #rrggbb)\n"
    "theme: value (dark|light|premium; premium also for wishes such as enterprise level, professional or luxurious)\n"
    "icons: for a wish that the entries of the menu have icons\n"
    "menu: value (top|side|other_side)\n"
    "spacing: value (compact|normal|roomy)\n"
    "corners: value (square|soft|round)\n"
    "text_size: value (small|normal|large)\n"
    "form_columns: value (1|2|3)\n"
    "brand: value (name shown above the menu)\n"
    "title: screen, value (new title; for call, name or rename a screen)\n"
    "label: screen, old (text that is on the screen now), value (new text)\n"
    "add: screen, value (name of the new field or button), type (" + "|".join(TYPES) + "), after (name of the field before it), options (only for select)\n"
    "order: screen, labels (field names in the new order)\n"
    "kind: screen, value (form|list|details|approval|analytics)\n"
    "languages: for a wish that the English pages and menu are only in English and the Arabic pages and menu only in Arabic\n"
    "impossible: only for a wish that fits none of the above, for example removing something, a logo, a new rule\n"
    "screen is an id from the list, or all. For new texts add translation: the same text in the other language (English/Arabic).\n"
    "Example request: Make it dark with red buttons. Rename trip-list to My trips and add a phone number after Name. Delete the date.\n"
    'Example answer: {"changes":[{"quote":"Make it dark","op":"theme","value":"dark"},{"quote":"red buttons","op":"colour","part":"buttons","value":"red"},'
    '{"quote":"Rename trip-list to My trips","op":"title","screen":"trip-list","value":"My trips","translation":"رحلاتي"},'
    '{"quote":"add a phone number after Name","op":"add","screen":"trip-list","value":"Phone number","type":"tel","after":"Name","translation":"رقم الهاتف"},'
    '{"quote":"Delete the date","op":"impossible"}]}')
PARTS = {"buttons": "accent", "button": "accent", "menu": "menu", "top bar": "header", "header": "header", "background": "page", "panels": "card", "panel": "card"}
BOTH = re.compile(r"(?=.*(?:engl?ish|إنجليزي|انجليزي|إنكليزي))(?=.*(?:arabic|عربي))", re.I | re.S)
ABOUT = re.compile(r"menu|pages?\b|screens?\b|language|قائمة|قوائم|القائمة|صفح|شاش|لغة|اللغ", re.I)
# Wishes that small models call impossible or too general, although there is an answer to them.
PREMIUM = re.compile(r"\b(premium|enterprise|professional|luxur\w*|executive)\b|فاخر|احترافي|مؤسسي", re.I)
LOOK = re.compile(r"theme|look|style|design|level|class\b|pages?\b|screens?\b|مظهر|تصميم|صفح|شاش|مستوى", re.I)
ICONS = re.compile(r"\bicons?\b|أيقون|ايقون", re.I)
SMALL = {"the", "a", "an", "and", "to", "of", "in", "on", "it", "is", "please", "make", "with", "i", "want", "for", "all", "be", "my", "should", "أريد", "في", "من", "على", "إلى", "و"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[^\W_]+", str(text).casefold()) if w not in SMALL}


def missed(request: str, changes: list[dict[str, Any]]) -> list[str]:
    """The parts of the request that no change speaks about."""
    known = [_words(c.get("quote")) for c in changes]
    out = []
    for part in re.split(r"[.;,،؛\n]+(?=\s|$)", request):
        mine = _words(part)
        if mine and not any(len(mine & k) * 2 >= min(len(mine), len(k)) for k in known if k):
            out.append(part.strip())
    return out


def separate(text: str) -> bool:
    """Whether the text asks for pages or menus that keep English and Arabic apart."""
    return bool(BOTH.search(text) and ABOUT.search(text))


def _parts(request: str) -> list[str]:
    """The single wishes of a request that has no commas: "add icons and make the pages premium"."""
    return [x.strip() for x in re.split(r"[.;,،؛\n]+(?=\s|$)|\s+(?:and|then|also)\s+|\s+و(?=\w)", request) if x.strip()]


def premium(text: str) -> bool:
    return bool(PREMIUM.search(text) and LOOK.search(text))


def menu_icons(text: str) -> bool:
    return bool(ICONS.search(text) and re.search(r"menu|navigation|side ?bar|قائمة|القائمة|قوائم", text, re.I)) and not re.search(r"\b(no|without|remove|delete|hide)\b|بدون|احذف|إزالة", text, re.I)


def understand(gateway: Any, agent: Any, wrap: Any, request: str, screens: dict[str, Any]) -> dict[str, Any]:
    """The request as changes of the look, of titles and of single screens. ``screens`` holds the approved pages by name, each as its source
    or as {"title", "fields", "texts"}."""
    known = {n: s if isinstance(s, dict) else {"title": heading(s), "fields": [f["label"] for f in fields(s)], "texts": texts(s)} for n, s in screens.items()}
    shown: dict[str, Any] = {n: {"title": s["title"], "fields": s["fields"][:15]} for n, s in known.items()}
    if len(json.dumps(shown, ensure_ascii=False)) > 5000:
        shown = {n: s["title"] for n, s in known.items()}
    where = "\nScreens:\n" + wrap(json.dumps(shown, ensure_ascii=False)[:8000])

    def ask(text: str) -> list[dict[str, Any]]:
        found = _ask(gateway, agent, PROMPT, "Request:\n" + wrap(text) + where, 1500).get("changes")
        # What the person did not write is not a wish, however useful the model finds it.
        return [c for c in (found if isinstance(found, list) else [])[:40] if isinstance(c, dict) and len(_words(c.get("quote")) & _words(request)) * 2 >= max(1, len(_words(c.get("quote"))))]

    changes = ask(request)
    left = missed(request, changes)
    if left:  # small models skip parts of a long request: ask once more for those only
        try:
            changes += ask(". ".join(left))
        except ValueError:
            pass
    look: dict[str, str] = {}
    icons = any(menu_icons(x) for x in _parts(request))
    if any(premium(x) for x in _parts(request)) and not any(str(c.get("op")).lower() == "theme" and str(c.get("value")).lower() == "dark" for c in changes):
        look["theme"] = "premium"

    def known_wish(text: str) -> bool:
        return separate(text) or icons and menu_icons(text) or "theme" in look and premium(text)

    languages = separate(request)  # small models call this wish impossible or put it into other words
    refused = [{"text": x[:200], "why": "not_understood"} for x in missed(request, changes) if not known_wish(x)]
    titles: dict[str, str] = {}
    spoken: dict[str, str] = {}
    pages: dict[str, dict[str, Any]] = {}
    for c in changes:
        op, value, quote = str(c.get("op") or "").strip().lower(), c.get("value"), clean(c.get("quote"), 200) or str(c.get("quote"))[:200]
        spoken.update(words({str(value): c.get("translation")}))
        if op == "languages" or op in ("impossible", "") and separate(quote):
            languages = True
            continue
        if op == "icons":
            icons = True
            continue
        # Small models put these wishes into any operation, for example a new field "Icons" on every screen.
        if menu_icons(quote) and op != "colour" and not (op == "menu" and value in CHOICES["menu_position"]) or known_wish(quote) and op in ("impossible", "", "theme", "kind", "label", "add"):
            continue
        if op == "impossible":
            refused.append({"text": quote, "why": "not_possible"})
            continue
        key = PARTS.get(str(c.get("part") or "").strip().lower()) if op == "colour" else "menu_position" if op == "menu" else op
        if op in ("colour", "menu", "brand") or op in CHOICES:
            good, bad = check_look({key or "colour": value})
            look.update(good)
            refused += [{"text": quote, "why": "not_understood"}] if bad else []
            continue
        name = str(c.get("screen") or "all").strip()
        name = name if name in screens else name.removesuffix("-ar")
        if name != "all" and name not in screens:
            refused.append({"text": quote, "why": "unknown_screen"})
            continue
        # A change beside a named text belongs to the screens that have this text.
        near = c.get("old") if op == "label" else c.get("after") if op == "add" else None
        on = [name] if name != "all" else [n for n in screens if near and any(same(str(near), x) for x in known[n]["texts"])] or list(screens)
        if op == "title" and clean(value) and len(on) == 1:
            titles[on[0]] = clean(value)
        elif op in ("label", "add", "order", "kind"):
            for n in on:
                page = pages.setdefault(n, {})
                if op == "label":
                    page.setdefault("labels", {})[str(c.get("old") or "")] = value
                elif op == "add":
                    page.setdefault("add", []).append({"label": value, "type": c.get("type"), "after": c.get("after"), "options": c.get("options")})
                elif op == "order":
                    page["order"] = c.get("labels")
                else:
                    page["layout"] = value
        else:
            refused.append({"text": quote, "why": "not_understood"})
    return {"look": look, "titles": titles, "words": spoken, "refused": refused, "pages": pages, "languages": languages, "icons": icons}


def words(data: Any) -> dict[str, str]:
    """Translations in the direction Arabic to English, as the renderer wants them."""
    out = {}
    for a, b in (data.items() if isinstance(data, dict) else ()):
        a, b = clean(a), clean(b)
        arabic = [bool(re.search(r"[\u0600-\u06ff]", x)) for x in (a, b)]
        if a and b and arabic[0] != arabic[1]:
            out[a if arabic[0] else b] = b if arabic[0] else a
    return out


# ---------------------------------------------------------------- the look
def colour(value: Any) -> str:
    text = str(value).strip().lower()
    text = NAMED.get(text, text)
    if re.fullmatch(r"#[0-9a-f]{3}", text):
        text = "#" + "".join(c * 2 for c in text[1:])
    return text if re.fullmatch(r"#[0-9a-f]{6}", text) else ""


def luminance(c: str) -> float:
    parts = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (p / 12.92 if p <= .03928 else ((p + .055) / 1.055) ** 2.4 for p in parts)
    return .2126 * r + .7152 * g + .0722 * b


def ink(background: str) -> str:
    """Black or white, whichever can be read better on it (always at least 4.5 to 1)."""
    light = luminance(background)
    return "#ffffff" if 1.05 / (light + .05) >= (light + .05) / .05 else "#000000"


def check_look(data: Any) -> tuple[dict[str, str], list[dict[str, str]]]:
    look, refused = {}, []
    for key, value in (data.items() if isinstance(data, dict) else ()):
        if value in (None, "", [], {}):
            continue
        if key in COLOURS:
            good = colour(value)
        elif key in CHOICES:
            good = str(value).strip().lower()
            if good == CHOICES[key][0]:
                continue  # as it is already
            good = good if good in CHOICES[key] else ""
        else:
            good = clean(value, 40) if key == "brand" else ""
        if good:
            look[key] = good
        else:
            refused.append({"text": f"{key}: {value}"[:200], "why": "not_understood"})
    return look, refused


def look_css(look: dict[str, str]) -> str:
    out = []

    def rule(selectors: str, body: str) -> None:
        # In front of every selector: the page and its frame, so these rules are stronger than those of the shared design.
        out.append(",".join("html body .aai-shell" + ("" if s == "&" else " " + s) for s in selectors.split("|"))
                   + "{" + ";".join(p + "!important" for p in body.split(";")) + "}")

    box = "input:not([type=checkbox]):not([type=radio])"
    fields_ = f".aai-panel {box}|.aai-panel select|.aai-panel textarea"
    if look.get("theme") == "dark":
        look = {"page": "#0f1722", "card": "#182334", "header": "#182334", **look}
    elif look.get("theme") == "premium":
        look = {"page": "#f6f3ec", "card": "#ffffff", "header": "#ffffff", "menu": "#10253b", "accent": "#10253b", **look}
    if "page" in look:
        p = look["page"]
        out.append(f"html body{{background:{p}!important}}")
        rule("&|.aai-work|.aai-content", f"background:{p}")
        rule(".aai-panel h1|.aai-panel>p|.aai-panel>h2", f"color:{ink(p)}")
    if "card" in look:
        c = look["card"]
        i, line = ink(c), "#ffffff40" if ink(c) == "#ffffff" else "#00000026"
        shade = "#ffffff14" if i == "#ffffff" else "#0000000a"
        cards = ".aai-context|.aai-panel form"
        rule(cards, f"background:{c};color:{i};border-color:{line}")
        rule("|".join(f"{a} {b}" for a in cards.split("|") for b in ("h1", "h2", "h3", "p", "label", "small", "dt", "dd", "strong", "span:not(button span)", "legend")), f"color:{i}")
        rule(".aai-panel table|.aai-panel td|.aai-panel tr:nth-child(even) td|.aai-panel tbody tr:hover td", f"background:{c};color:{i};border-color:{line}")
        rule(".aai-panel th|.aai16-detail|.aai16-metric", f"background:linear-gradient({shade},{shade}),{c};color:{i};border-color:{line}")
        rule(fields_, f"background:{c};color:{i};border-color:{'#ffffff80' if i == '#ffffff' else '#00000080'}")
    if "header" in look:
        c = look["header"]
        rule(".aai-top|.aai-top span", f"background:{c};color:{ink(c)}")
        out.append(f"html body .aai-language.aai-language,html body .aai-language.aai-language label{{background:{c}!important;color:{ink(c)}!important}}")
    if "menu" in look:
        c = look["menu"]
        i = ink(c)
        rule(".aai-rail", f"background:{c};color:{i}")
        rule(".aai-rail .aai-brand|.aai-rail small|.aai-rail nav a|.aai-rail nav a span", f"color:{i}")
        rule(".aai-rail nav a:hover|.aai-rail nav a[aria-current]", f"background:{c};box-shadow:inset 0 0 0 1px {i}")
    if "accent" in look:
        c = look["accent"]
        rule(".aai-panel button|.aai-panel input[type=submit]|.aai-panel .btn", f"background:{c};color:{ink(c)}")
        rule(".aai-panel button span", f"color:{ink(c)}")
        rule(".aai16-metric", f"border-block-start-color:{c}")
        out.append(f"html body .aai-language input:checked{{background:{c}!important}}html body .aai-shell meter::-webkit-meter-optimum-value{{background:{c}!important}}")
    if look.get("menu_position") == "top":
        rule("&", "grid-template-columns:minmax(0,1fr);grid-template-rows:auto 1fr")
        rule(".aai-rail", "flex-direction:row;flex-wrap:wrap;align-items:center;padding:10px 24px;gap:8px 20px")
        rule(".aai-rail small", "display:none")
        rule(".aai-rail nav", "display:flex;flex-wrap:wrap;gap:4px")
    elif look.get("menu_position") == "other_side":
        out.append("@media(min-width:801px){html body .aai-shell.aai-shell{grid-template-columns:minmax(0,1fr) 224px!important}html body .aai-shell .aai-rail{order:2}}")
    if "spacing" in look:
        tight = look["spacing"] == "compact"
        rule(".aai-content", f"padding:{'12px' if tight else '40px'}")
        rule(".aai-context|.aai-panel form", f"padding:{'12px' if tight else '32px'};gap:{'8px 14px' if tight else '26px 32px'}")
        rule(fields_, f"min-height:{'34px' if tight else '52px'};padding:{'5px 9px' if tight else '14px 16px'}")
        rule(".aai-panel td|.aai-panel th", f"padding:{'5px 8px' if tight else '16px'}")
    if "corners" in look:
        big, small = ("0", "0") if look["corners"] == "square" else ("22px", "14px")
        rule(".aai-context|.aai-panel form|.aai16-metric|.aai16-detail|.aai-panel table", f"border-radius:{big}")
        rule(fields_ + "|.aai-panel button|.aai-rail nav a", f"border-radius:{small}")
    if "text_size" in look:
        out.append(f"html body .aai-shell{{zoom:{'.9' if look['text_size'] == 'small' else '1.15'}}}")
    if "form_columns" in look:
        out.append(f"@media(min-width:801px){{html body .aai-shell .aai-panel form{{grid-template-columns:repeat({look['form_columns']},minmax(0,1fr))!important}}}}")
    return "".join(out)


def dress(html: str, look: dict[str, str], titles: dict[str, str]) -> str:
    """The new look and the new titles in the menu, on a composed screen."""
    def menu(m: re.Match) -> str:
        return re.sub(r'(<a\b[^>]*href="([a-z0-9-]+)"[^>]*>(?:<svg\b.*?</svg>)?)([^<]*)(</a>)',
                      lambda a: a[1] + (escape(titles[a[2]]) if a[2] in titles else a[3]) + a[4], m[0], flags=re.S)
    if titles:
        html = re.sub(r"<nav\b[^>]*>.*?</nav>", menu, html, count=1, flags=re.S)
    if look.get("brand"):
        brand = escape(look["brand"])
        html = re.sub(r'(<div class="aai-brand">)[^<]*', lambda m: m[1] + brand, html, count=1)
        html = re.sub(r'(<div class="aai-top"><span>)[^</]*( / )', lambda m: m[1] + brand + m[2], html, count=1)
    css = look_css(look)
    if css:
        html = re.sub(r'<style id="aai-asked">.*?</style>', "", html, flags=re.S)
        html = re.sub(r"</head\s*>", lambda m: '<style id="aai-asked">' + css + "</style>" + m[0], html, count=1, flags=re.I)
    return html


# ---------------------------------------------------------------- the content of one screen
def fields(source: str) -> list[dict[str, Any]]:
    """Every field that has a label, in its order, with its place in the source."""
    return [{"label": core(re.search(r"<label\b[^>]*>([^<]*)", m[0], re.I)[1]), "start": m.start(), "end": m.end()} for m in FIELD.finditer(source)]


def retitle(source: str, title: str) -> str:
    out, n = re.subn(r"(<h([12])\b[^>]*>).*?(</h\2\s*>)", lambda m: m[1] + escape(title) + m[3], source, count=1, flags=re.I | re.S)
    return out if n else re.sub(r"<body\b[^>]*>", lambda m: m[0] + "<h1>" + escape(title) + "</h1>", source, count=1, flags=re.I)


def _rename(source: str, old: str, new: str) -> str:
    hits = [(at, d) for at, d in _Texts(source).found if same(old, d)]
    for at, d in reversed(hits):
        body = d.strip()
        tail = re.search(r"\s*[:：*]*$", body)[0]
        lead = d[:len(d) - len(d.lstrip())]
        rest = d[len(d.rstrip()):]
        source = source[:at] + lead + escape(new) + tail + rest + source[at + len(d):]
    return source if hits else ""


def _control(source: str, label: str, kind: str, options: list[str]) -> str:
    stem = "new-" + (re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") or "field")
    name, n = stem, 1
    while f'"{name}"' in source:
        n += 1
        name = f"{stem}-{n}"
    ids = f'id="{name}" name="{name}" data-testid="{name}"'
    if kind == "button":
        return f'<button type="button" data-testid="{name}">{escape(label)}</button>'
    if kind == "select":
        control = f"<select {ids}>" + "".join(f"<option>{escape(o)}</option>" for o in options) + "</select>"
    elif kind == "textarea":
        control = f'<textarea {ids} rows="3"></textarea>'
    else:
        control = f'<input type="{kind}" {ids}>'
    return f'<label for="{name}">{escape(label)}</label>{control}'


def _add(source: str, item: dict[str, Any], label: str, kind: str, options: list[str]) -> str:
    """The page with one more field or button; nothing when the screen has no form for it."""
    new, have = _control(source, label, kind, options), fields(source)
    after = next((f for f in have if same(str(item.get("after") or ""), f["label"])), None)
    form = re.search(r"</form\s*>", source, re.I)
    if kind == "button":
        last = [m for m in re.finditer(r"</button\s*>", source, re.I)]
        at = last[-1].end() if last else form.start() if form else None
    else:
        at = after["end"] if after else have[-1]["end"] if have else None
        if at is None and form:
            at = re.search(r"<form\b[^>]*>", source, re.I).end()
    return "" if at is None else source[:at] + new + source[at:]


def _reorder(source: str, wanted: list[str]) -> str:
    """The fields of the largest form in the wanted order; those that are not named follow as they were."""
    forms = [(m.start(), m.end()) for m in re.finditer(r"<form\b.*?</form\s*>", source, re.I | re.S)] or [(0, len(source))]
    start, end = max(forms, key=lambda f: sum(f[0] <= x["start"] < f[1] for x in fields(source)))
    slots = [f for f in fields(source) if start <= f["start"] < end]
    first = []
    for label in wanted:
        hit = next((f for f in slots if f not in first and same(label, f["label"])), None)
        if hit:
            first.append(hit)
    order = first + [f for f in slots if f not in first]
    if len(first) == 0 or order == slots:
        return ""
    blocks = [source[f["start"]:f["end"]] for f in order]
    for slot, block in reversed(list(zip(slots, blocks))):
        source = source[:slot["start"]] + block + source[slot["end"]:]
    return source


def change_screen(source: str, data: dict[str, Any]) -> tuple[str, Any, list[dict[str, str]], list[dict[str, str]]]:
    """(the screen with the changes, another kind of screen or None, what was done, what was not)."""
    done: list[dict[str, str]] = []
    refused: list[dict[str, str]] = []

    def no(text: Any, why: str) -> None:
        refused.append({"text": str(text)[:200], "why": why})

    labels = data.get("labels")
    for old, new in list(labels.items() if isinstance(labels, dict) else ())[:40]:
        text = clean(new)
        if not text or core(str(old)) == text:
            continue
        out = _rename(source, str(old), text)
        if out:
            source = out
            done.append({"what": "label", "value": f"{core(str(old))} → {text}"})
        else:
            no(f"{old} → {text}", "not_on_screen")
    for item in [x for x in (data.get("add") if isinstance(data.get("add"), list) else []) if isinstance(x, dict)][:12]:
        label, kind = clean(item.get("label")), str(item.get("type") or "text").strip().lower()
        if not label:
            continue
        options = [clean(o) for o in item.get("options") or [] if clean(o)][:20] if isinstance(item.get("options"), list) else []
        kind = kind if kind in TYPES else "text"
        kind = "text" if kind == "select" and not options else kind
        if any(same(label, x) for x in (texts(source) if kind == "button" else [f["label"] for f in fields(source)])):
            no(label, "already_there")
            continue
        out = _add(source, item, label, kind, options)
        if out:
            source = out
            done.append({"what": "button" if kind == "button" else "field", "value": label})
        else:
            no(label, "no_form")
    order = data.get("order")
    if isinstance(order, list) and order:
        out = _reorder(source, [str(x) for x in order])
        if out:
            source = out
            done.append({"what": "order", "value": ", ".join(f["label"] for f in fields(source))[:300]})
    layout = data.get("layout")
    if layout in LAYOUTS:
        done.append({"what": "layout", "value": layout})
        return source, Asked(layout), done, refused
    return source, None, done, refused
