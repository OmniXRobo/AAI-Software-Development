"""The design system of an application that AAI makes: its own look, worked out from its business.

``choose`` finds the kind of business in the words of a blueprint or of the requirements and gives the design direction for it.
``system`` makes every colour of the three themes (light, dark, premium) from two brand colours. It corrects a colour until text on
it can be read, so neither a person nor a small local model can choose a combination that fails; ``problems`` measures the result.
``css`` writes it as CSS variables, the only place of an application with colours in it. No language model is needed here. The design
stage may let the model choose among the directions (see ``question`` and ``answer``), because that is a small task it does well."""

from __future__ import annotations

import colorsys
import hashlib
import json
import re
from pathlib import Path
from typing import Any

THEMES = ("light", "dark", "premium")
NAVIGATION, DENSITY, CORNERS = ("side", "top"), ("comfortable", "compact"), ("soft", "round", "square")
DOMAINS: dict[str, dict[str, Any]] = json.loads(Path(__file__).with_name("domains.json").read_text(encoding="utf-8"))
_HEX = re.compile(r"#[0-9a-fA-F]{6}")

# Four colours for charts in a fixed order, for a light and a dark ground. Each row was measured for people with colour blindness
# (neighbours differ by more than 8 in OKLab x 100 under protanopia and deuteranopia). The row whose first colour is nearest to the brand is taken.
CHARTS = {
    "blue": (("#257de0", "#f47230", "#00b894", "#f2a600"), ("#338ced", "#e76624", "#00a888", "#d28e05")),
    "green": (("#0f8a70", "#d9822b", "#3f74d1", "#c2477f"), ("#25a688", "#cf8a2e", "#5b8def", "#d9659a")),
    "violet": (("#6a4ce2", "#f2a600", "#257de0", "#f47230"), ("#9887ef", "#d28e05", "#338ced", "#e76624")),
    "rose": (("#c2477f", "#3f74d1", "#d9822b", "#0f8a70"), ("#d9659a", "#5b8def", "#cf8a2e", "#25a688")),
}
_HUES = {"blue": 212, "green": 167, "violet": 252, "rose": 333}
# Status colours mean the same in every application, so they do not follow the brand.
_STATUS = {
    "light": {"good": "#14713d", "good-soft": "#e2f4e9", "warn": "#8a5200", "warn-soft": "#fdf0d8", "bad": "#b3261e", "bad-soft": "#fce9e7", "info": "#1a5a9e", "info-soft": "#e4effa"},
    "dark": {"good": "#6fd598", "good-soft": "#173324", "warn": "#f0bd62", "warn-soft": "#3a2d14", "bad": "#ff9c93", "bad-soft": "#42211f", "info": "#8cc2f5", "info-soft": "#1a3047"},
}
# Text on ground that a person must be able to read (4.5), and lines and marks that must be visible (3).
READ = (("ink", "page"), ("ink", "card"), ("ink", "soft"), ("quiet", "page"), ("quiet", "card"), ("quiet", "soft"), ("main", "card"), ("main", "page"), ("main", "soft"), ("main-ink", "main"),
        ("main-ink", "main-hover"), ("rail-ink", "rail"), ("rail-quiet", "rail"), ("rail-on-ink", "rail-on"), ("rail-ink", "rail-on"),
        *((s, g) for s in ("good", "warn", "bad", "info") for g in (f"{s}-soft", "card")), *(("ink", f"{s}-soft") for s in ("good", "warn", "bad", "info")))
SEE = (("field", "card"), ("field", "page"), ("accent", "card"), ("accent", "page"), ("rail-on-ink", "rail"))


# ---------- Colours ----------
def _rgb(colour: str) -> tuple[float, float, float]:
    return tuple(int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def _hex(rgb: tuple[float, ...]) -> str:
    return "#" + "".join(f"{round(max(0.0, min(1.0, v)) * 255):02x}" for v in rgb)


def mix(one: str, other: str, share: float) -> str:
    """``share`` of the first colour in the second one."""
    return _hex(tuple(a * share + b * (1 - share) for a, b in zip(_rgb(one), _rgb(other), strict=True)))


def contrast(one: str, other: str) -> float:
    def light(colour: str) -> float:
        r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in _rgb(colour))
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    a, b = sorted((light(one), light(other)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def readable(colour: str, grounds: list[str], needed: float) -> str:
    """The colour itself, or the nearest lighter or darker one that stands out enough on every ground."""
    towards = "#ffffff" if contrast("#ffffff", grounds[0]) > contrast("#000000", grounds[0]) else "#000000"
    for n in range(51):
        tried = mix(towards, colour, n / 50)
        if min(contrast(tried, g) for g in grounds) >= needed:
            return tried
    return towards


def _hue(colour: str) -> float:
    return colorsys.rgb_to_hls(*_rgb(colour))[0] * 360


def _chart(colour: str) -> str:
    h = _hue(colour)
    return min(_HUES, key=lambda k: min(abs(h - _HUES[k]), 360 - abs(h - _HUES[k])))


def _light(brand: str, ground: str = "#f6f6f7") -> dict[str, str]:
    page, card = mix(brand, ground, .015), "#ffffff"
    soft = mix(brand, card, .1)
    main = readable(brand, [card, page, soft], 4.6)
    return {"page": page, "card": card, "raised": card, "ink": mix(brand, "#16181c", .06), "quiet": readable(mix(brand, "#5c616b", .08), [page, card, soft], 4.6),
            "line": mix(brand, "#e2e4e8", .04), "field": readable("#868c97", [card, page], 3.1), "main": main, "main-hover": mix("#000000", main, .15), "main-ink": "#ffffff", "soft": soft,
            **_STATUS["light"]}


def _themes(primary: str, deep: str, accent: str) -> dict[str, dict[str, str]]:
    light = _light(primary)
    light |= {"accent": light["main"], "rail": "#ffffff", "rail-ink": mix(primary, "#3b404a", .06), "rail-quiet": light["quiet"], "rail-line": light["line"],
              "rail-on": light["soft"], "rail-on-ink": light["main"], "shadow": "0 1px 2px rgb(20 24 32 / .06)", "lift": "0 12px 32px rgb(20 24 32 / .16)"}

    page, card = mix(primary, "#111215", .04), mix(primary, "#1a1c20", .06)
    soft = mix(primary, card, .2)
    main = readable(primary, [card, page, soft], 7)
    dark = {"page": page, "card": card, "raised": mix("#ffffff", card, .05), "ink": "#eceef2", "quiet": readable("#a2a8b3", [card, soft], 5), "line": mix("#ffffff", card, .1),
            "field": readable("#737a86", [card, page], 3.2), "main": main, "main-hover": mix("#ffffff", main, .25), "main-ink": mix(primary, "#0c0e12", .15), "soft": soft, "accent": main,
            "rail": mix(primary, "#141619", .05), "rail-ink": "#cdd2da", "rail-quiet": "#9aa1ad", "rail-line": mix("#ffffff", card, .07), "rail-on": soft, "rail-on-ink": mix("#ffffff", main, .3),
            "shadow": "none", "lift": "0 14px 36px rgb(0 0 0 / .55)", **_STATUS["dark"]}

    premium = _light(deep, "#f5f4f1")
    on = mix("#ffffff", deep, .12)
    premium |= {"accent": readable(accent, [premium["card"], premium["page"]], 3.1), "rail": deep, "rail-ink": readable(mix("#ffffff", deep, .85), [deep, on], 4.6),
                "rail-quiet": readable(mix("#ffffff", deep, .62), [deep], 4.6), "rail-line": mix("#ffffff", deep, .14), "rail-on": on, "rail-on-ink": readable(mix("#ffffff", accent, .35), [on], 4.6),
                "shadow": "0 1px 3px rgb(20 20 20 / .07)", "lift": "0 16px 40px rgb(20 20 20 / .2)"}
    for theme, dark_ground, colour in ((light, 0, primary), (dark, 1, primary), (premium, 0, deep if max(_rgb(deep)) - min(_rgb(deep)) > .15 else primary)):
        theme.update({f"c{i}": c for i, c in enumerate(CHARTS[_chart(colour)][dark_ground], 1)})
    return {"light": light, "dark": dark, "premium": premium}


# ---------- Direction ----------
def choose(text: str) -> str:
    """The kind of business that most words of the text belong to; "general" when none does. The first lines (name, domain) count more."""
    low = text.lower()
    head = low[:300]
    score = {k: sum(len(re.findall(rf"(?<!\w){w}", low)) + 4 * len(re.findall(rf"(?<!\w){w}", head)) for w in d["words"]) for k, d in DOMAINS.items()}
    best = max(score, key=lambda k: score[k])
    return best if score[best] else "general"


def describe(bp: dict[str, Any]) -> str:
    """The words of a blueprint that say what the application is for."""
    p = bp["project"]
    return " ".join([p.get("domain", ""), p["name"], p.get("summary", ""), *p.get("objectives", []), *(m["label"] for m in bp.get("modules", [])),
                     *(n.replace("_", " ") for n in bp["data_model"]["entities"])])


def system(name: str, domain: str, wish: dict[str, Any] | None = None) -> dict[str, Any]:
    """The whole design system. ``wish``: what a person, the organisation or the model asked for; what is not valid counts as not given."""
    d, wish = DOMAINS.get(domain) or DOMAINS["general"], wish or {}
    # Two applications of the same kind of business still get different colours, and the same application always the same.
    looks = d["looks"]
    look = wish.get("look") if isinstance(wish.get("look"), int) and not isinstance(wish.get("look"), bool) and 0 <= wish["look"] < len(looks) else hashlib.sha256(name.encode()).digest()[0] % len(looks)

    def colour(key: str, own: str) -> str:
        return str(wish[key]).lower() if _HEX.fullmatch(str(wish.get(key) or "")) else own

    def one_of(key: str, allowed: tuple[str, ...]) -> str:
        return str(wish[key]) if wish.get(key) in allowed else str(d[key])
    primary = colour("primary_color", looks[look]["primary"])
    given = primary != looks[look]["primary"]
    # A brand colour of the organisation also makes the premium theme.
    deep = mix(primary, "#0c0d10", .35) if given else looks[look]["deep"]
    accent = colour("accent_color", colour("secondary_color", looks[look]["accent"]))
    font = re.sub(r"[^\w ,-]", "", str(wish.get("font") or "")).strip(" ,")[:60]
    return {"name": name, "domain": domain if domain in DOMAINS else "general", "look": look, "label": d["label"], "direction": d["direction"], "primary": primary, "deep": deep, "accent": accent,
            "navigation": one_of("navigation", NAVIGATION), "density": one_of("density", DENSITY), "corners": one_of("corners", CORNERS), "font": font,
            "theme": wish["theme"] if wish.get("theme") in THEMES else "light", "icon": d["icon"], "reason": str(wish.get("reason") or "")[:300],
            "themes": _themes(primary, deep, accent)}


def problems(s: dict[str, Any]) -> list[str]:
    """Every pair of colours that a person could not read or see. Empty for whatever ``system`` makes."""
    out = []
    for theme, t in s["themes"].items():
        for pairs, needed in ((READ, 4.5), (SEE, 3.0)):
            out += [f"{theme}: {a} on {b} has a contrast of {contrast(t[a], t[b]):.1f}, it needs {needed}." for a, b in pairs if contrast(t[a], t[b]) < needed - .005]
    return out


# ---------- What is written ----------
_RADIUS = {"soft": ("9px", "14px"), "round": ("14px", "22px"), "square": ("3px", "4px")}


def variables(s: dict[str, Any], theme: str) -> str:
    return "".join(f"--{k}: {v}; " for k, v in s["themes"][theme].items()).strip()


def css(s: dict[str, Any]) -> str:
    small, large = _RADIUS[s["corners"]]
    font = (f"'{s['font']}', " if s["font"] else "") + "'Plex', 'Segoe UI', Tahoma, 'Noto Sans Arabic', sans-serif"
    out = [f"/* The look of this application ({s['label']}), made by AAI. All colours are here and nowhere else.\n   Direction: {s['direction']} */",
           f":root {{ --font: {font}; --corner: {small}; --corner-large: {large}; --space: {'.8' if s['density'] == 'compact' else '1'}; --brand-deep: {s['deep']}; --brand-accent: {s['accent']}; }}"]
    for theme in THEMES:
        where = ":root, [data-theme='light']" if theme == "light" else f"[data-theme='{theme}']"
        out.append(f"{where} {{ color-scheme: {'dark' if theme == 'dark' else 'light'}; {variables(s, theme)} }}")
    return "\n".join(out) + "\n"


def document(s: dict[str, Any], level: int = 1) -> str:
    """The design system for people: what was decided, why, and the colours with their measured contrast."""
    d, h = DOMAINS[s["domain"]], "#" * level
    out = [f"{h} Design system: {s['name']}", "", f"Kind of business: **{s['label']}**. {s['direction']}", *(["", f"Why: {s['reason']}"] if s["reason"] else []), "",
           f"{h}# Principles", "", *(f"- {p}" for p in d["principles"]), "",
           f"{h}# Decisions", "", "| Part | Decision |", "|---|---|", f"| Brand colours | primary {s['primary']}, premium {s['deep']} with {s['accent']} |",
           f"| Navigation | {'menu at the side, groups can be folded' if s['navigation'] == 'side' else 'menu across the top'}; on a phone a drawer |",
           f"| Density | {s['density']} |", f"| Corners | {s['corners']}: {' and '.join(_RADIUS[s['corners']])} |",
           f"| Type | {s['font'] or 'IBM Plex Sans Arabic (Latin and Arabic in one family)'}, 15px text, titles 27px, weights 400 and 600 |",
           "| Spacing | steps of 4px; 20px between cards |", "| Icons | Lucide, 1.8px line, in the colour of the text |",
           "| Breakpoints | 1200px, 992px (menu becomes a drawer), 704px (one column, tables become cards) |", "",
           f"{h}# Colours", "", "| Role | " + " | ".join(THEMES) + " |", "|---|---|---|---|"]
    out += [f"| {k} | " + " | ".join(s["themes"][t][k] for t in THEMES) + " |" for k in s["themes"]["light"] if k not in ("shadow", "lift")]
    out += ["", f"{h}# Contrast (WCAG 2.2 AA: text 4.5, controls 3)", "", "| Pair | " + " | ".join(THEMES) + " |", "|---|---|---|---|"]
    out += [f"| {a} on {b} | " + " | ".join(f"{contrast(s['themes'][t][a], s['themes'][t][b]):.1f}" for t in THEMES) + " |" for a, b in (*READ[:11], *SEE)]
    return "\n".join(out) + "\n"


# ---------- The small task for the model ----------
def question(name: str, about: str, limit: int = 2500) -> str:
    """One choice among checked directions. A model of any size can answer it, and a wrong answer cannot harm the result."""
    kinds = "\n".join(f"{k}: {d['label']}. {d['direction']}" for k, d in DOMAINS.items())
    looks = "\n".join(f"{k}: " + "; ".join(f"{i} = {x['name']}" for i, x in enumerate(d["looks"])) for k, d in DOMAINS.items())
    return ("Choose the design direction for one business application. Return exactly one JSON object"
            ' {"domain": "one key of KINDS", "look": 0, "navigation": "side|top", "density": "comfortable|compact", "corners": "soft|round|square", "theme": "light|dark|premium",'
            ' "reason": "one sentence about the people who use it and their work"}. Use "compact" for people who work in large tables all day and "top" only for fewer than seven menu entries.'
            f"\nKINDS\n{kinds}\nLOOKS\n{looks}\nAPPLICATION\n{name}\n{about[:limit]}")


def valid(data: Any) -> dict[str, Any]:
    """What of this the blueprint and ``system`` accept: from a model, a configuration or a request for a change."""
    data = data if isinstance(data, dict) else {}
    out = {k: data[k] for k, allowed in (("domain", tuple(DOMAINS)), ("navigation", NAVIGATION), ("density", DENSITY), ("corners", CORNERS), ("theme", THEMES)) if data.get(k) in allowed}
    if isinstance(data.get("look"), int) and not isinstance(data["look"], bool) and 0 <= data["look"] < 3:
        out["look"] = data["look"]
    out |= {k: data[k].lower() for k in ("primary_color", "secondary_color", "accent_color") if _HEX.fullmatch(str(data.get(k) or ""))}
    if font := re.sub(r"[^\w ,-]", "", str(data.get("font") or "")).strip(" ,")[:60]:
        out["font"] = font
    if isinstance(data.get("reason"), str) and data["reason"].strip():
        out["reason"] = " ".join(data["reason"].split())[:300]
    return out


def answer(data: Any, about: str) -> dict[str, Any]:
    """The valid part of the reply of the model. What it left out or invented is decided by the words of the text."""
    got = valid(data if not isinstance(data, dict) else {**data, "domain": str(data.get("domain") or "").strip().lower()})
    if "domain" in got:
        return got
    got.pop("look", None)  # it belonged to another kind of business
    return {"domain": choose(about), **got}


# The first that fits decides. "Not approved" and "inactive" get no colour, "pending approval" waits.
TONES = [("", re.compile(r"^(?:un|not |non|in(?!( |voic)))(?!der)")), ("warn", re.compile(r"^(?:pending|await|waiting|under|to be|in )")),
         ("bad", re.compile(r"reject|refus|cancel|expir|fail|overdue|delay|block|suspend|lost|terminat|declin|void")),
         ("good", re.compile(r"approv|complet|paid|done|issued|posted|active$|closed|deliver|won|accept|ready|resolved|settled|confirm|order")),
         ("warn", re.compile(r"submit|pending|review|check|wait|hold|leave|progress|sent|process|open"))]


def tone(state: str) -> str:
    """The colour class of a state by its name: good, warn, bad or none."""
    low = state.strip().lower().replace("_", " ")
    return next((name for name, rx in TONES if rx.search(low)), "")


def icon(words: str) -> str:
    """An icon of the kit for a menu entry, by its words."""
    low = words.lower().replace("_", " ")
    return next((name for name, rx in ICONS if rx.search(low)), "folder")


ICONS = [(n, re.compile(rf"\b(?:{w})")) for n, w in (
    ("calendar", "appoint|leave|booking|reservation|schedul|calendar|event|attendance|shift|holiday"), ("route", "trip|route|journey|deliver|shipment|dispatch"),
    ("bus", "bus|vehicle|fleet|truck|car\\b|cars\\b|driver"), ("cart", "purchase|order|cart|sale|requisition"), ("money", "payment|salary|payroll|invoice|account|expense|budget|fee|loan|transaction|price|tax|cost"),
    ("box", "product|item|stock|inventory|warehouse|material|asset|goods|equipment"), ("flag", "lead|opportunit|campaign|goal|milestone|project"), ("tool", "maintenance|repair|work order|service|job"),
    ("file", "document|contract|application|request|claim|certificate|licen[cs]e|permit|visa|report|policy|quotation|case"), ("map", "country|emirate|city|area|location|address|site|region|branch|station|depot"),
    ("building", "supplier|vendor|compan|department|bank|hotel|school|hospital|ward|room|bed|organi[sz]ation|unit"), ("star", "rating|review|grade|exam|course|class|subject|training"),
    ("user", "patient|student|employee|customer|client|applicant|member|guest|person|staff|contact|doctor|teacher|user|people|passenger|candidate"),
    ("settings", "setup|setting|type|categor|status|kind|config"), ("mail", "mail|message|notice"), ("shield", "role|permission|security|audit|risk|inspection|compliance"),
    # what a screen is for, when its words name no thing from above
    ("bell", "alert|warning|notif|alarm|remind"), ("warn", "incident|breakdown|accident|problem|error|fault|emergenc"), ("lock", "sign[ -]?(in|out|on)|password|log ?(in|out)|session|access|identity|code"),
    ("trend", "performance|statistic|analy|trend|compar|indicator|kpi|result|score"), ("dashboard", "overview|dashboard|home|today|summary|board"), ("save", "backup|back up|retention|restore|recover"),
    ("history", "histor|archiv|log\\b|logs\\b|previous|earlier|correct|version"), ("done", "approv|decision|decid|confirm|accept|refus|reject|validat|queue|check|verif"),
    ("clock", "hour|time|dut(y|ies)|break|rest\\b|start|arriv|depart|delay|period|days?\\b|limit|wait"), ("link", "interface|integration|system|channel|connect|api\\b"), ("upload", "import|upload"),
    ("download", "export|download|file"), ("help", "help|manual|guide|question"), ("search", "search|find|look"), ("info", "detail|information|about"), ("edit", "create|propose|change|edit|plan|entr(y|ies)|record|new\\b|add\\b"),
    ("inbox", "list|task|work|open|take"))]
