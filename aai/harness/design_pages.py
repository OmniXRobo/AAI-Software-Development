"""A redesign of screens that AAI described itself (see screen_batches): every screen stays an English page and an Arabic page.

AAI draws the pages again from the saved descriptions, with the wishes of the person in them. The local model is asked only for the
wishes and for words that one of the two languages lacks, so many screens take minutes and not hours. Found with 33 screens of the
driver module: the older way put both languages and two menus into every page."""
from __future__ import annotations

import hashlib
import json
import re
import time
from copy import deepcopy
from pathlib import Path
from typing import Any

from ..pipeline.artifacts import quality_checks, validate
from ..security.redaction import redact_text
from ..storage.files import write_whole
from . import design_request as wishes
from . import design_master, screen_batches, screen_html
from .java_ui import app_names
from .light_design import WORDS

ARABIC = screen_html.ARABIC
CACHE = "docs/aai/.design_cache_v20/words.json"
SIZES, SAMPLES = (20, 6, 1), 120
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
OTHER_LETTERS = re.compile(r"[à-öø-ÿœ\u0370-\u05ff\u0900-\u0dff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", re.I)
OTHER_WORDS = re.compile(r"\b(?:des|les|du|de la|une|et|pour|avec|aux|dans|liste|nouveau|nouvelle|los|las|del|para|und|der|das|für)\b", re.I)
STATES = {"active": "نشط", "inactive": "غير نشط", "draft": "مسودة", "pending": "قيد الانتظار", "pending approval": "بانتظار الموافقة", "submitted": "مقدّم", "approved": "معتمد",
          "rejected": "مرفوض", "completed": "مكتمل", "in progress": "قيد التنفيذ", "open": "مفتوح", "closed": "مغلق", "cancelled": "ملغى", "expired": "منتهي الصلاحية",
          "expiring soon": "تنتهي صلاحيته قريباً", "valid": "ساري", "suspended": "موقوف", "yes": "نعم", "no": "لا", "male": "ذكر", "female": "أنثى", "failed": "فشل",
          "returned": "مُعاد", "new": "جديد", "all": "الكل"}
PLACES = {"depot": "المستودع", "shift": "الوردية", "driver": "السائق", "al quoz": "القوز", "jebel ali": "جبل علي", "al qusais": "القصيص", "al khawaneej": "الخوانيج",
          "deira": "ديرة", "bur dubai": "بر دبي", "dubai": "دبي", "abu dhabi": "أبوظبي", "sharjah": "الشارقة"}  # small models get these wrong
COMMON = {**{ar: en.capitalize() for en, ar in {**STATES, **PLACES}.items()}, **{en.casefold(): ar for ar, en in WORDS.items()}, **WORDS, **STATES, **PLACES}
GROUPS = (("fields", "label"), ("columns", "label"), ("actions", "label"), ("messages", "text"))


def covered(ws: Path, originals: dict[str, str], chosen: list[str] | None) -> list[dict[str, Any]]:
    """The saved descriptions of the approved screens; empty when this redesign is about pages that AAI did not describe, or that were changed since."""
    specs = [s for s in screen_batches._saved_specs(ws)[0] if {s["id"], s["id"] + "-ar"} <= set(originals)]
    ids = {s["id"] for s in specs}
    if not specs or chosen and any(c.removesuffix("-ar") not in ids for c in chosen) or len(specs) * 4 < len(originals):
        return []
    try:
        for s in specs:
            drawn(s, specs, theme_of(ws), app_names(ws), {}, originals)
    except (ValueError, KeyError, TypeError):
        return []
    return specs


def described(specs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The screens as design_request.understand wants them."""
    return {s["id"]: {"title": s["title"], "fields": [f["label"] for f in s["fields"]],
                      "texts": [t for item, key in _texts([s], {}) for t in _say(item, key) if t]} for s in specs}


def single(originals: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """For the older way, which puts both languages into one page: (each screen once and without the menu of its page, Arabic to English titles)."""
    out, titles = {}, {}
    for name, html in originals.items():
        if name.endswith("-ar") and name[:-3] in originals:
            titles[wishes.heading(html)] = wishes.heading(originals[name[:-3]])
            continue
        if f'data-testid="{name}-language"' in html and name + "-ar" in originals:
            html = re.sub(r'<header class="top(?:bar)?">.*?</header>|<div class="rail">.*?</nav></div>|<nav\b.*?</nav>', "", html, flags=re.S)
        out[name] = html
    return out, {ar: en for ar, en in titles.items() if ARABIC.search(ar) and en}


# ---------------------------------------------------------------- words that one language lacks
def _say(item: dict[str, Any], key: str) -> tuple[str, str]:
    return str(item.get(key) or ""), str(item.get(f"{key}_ar") or "")


def _texts(specs: list[dict[str, Any]], app: dict[str, str]) -> list[tuple[dict[str, Any], str]]:
    return [(app, "label"), *((s, "title") for s in specs), *((i, k) for s in specs for part, k in GROUPS for i in s[part])]


def foreign(text: str) -> bool:
    """Whether a text that should be English is in a third language. Small models change into French or Chinese now and then."""
    return bool(OTHER_LETTERS.search(text) or OTHER_WORDS.search(text))


def usable(text: str, arabic: bool) -> bool:
    """Whether a text can stand on an Arabic (or an English) page."""
    if arabic:
        return bool(ARABIC.search(text)) and not CJK.search(text)
    return bool(re.search(r"[A-Za-z]", text)) and not ARABIC.search(text) and not foreign(text)


def _has_words(text: str) -> bool:
    return bool(re.search(r"[^\W\d_]{2}", text)) and not re.fullmatch(r"[A-Z]{2,5}", text)  # PDF, SMS and AED are the same in both


def not_english(specs: list[dict[str, Any]], app: dict[str, str]) -> list[str]:
    """Every text of the English pages that is in another language, each once."""
    out = [_say(item, key)[0] for item, key in _texts(specs, app_item(app))]
    out += [s["purpose"] for s in specs] + [f["validation"] for s in specs for f in s["fields"]]
    return [t for t in dict.fromkeys(out) if _has_words(t) and not usable(t, False)]


def lacking(specs: list[dict[str, Any]], app: dict[str, str]) -> list[str]:
    """Every text that the Arabic pages lack, and the states and choices that one of the languages lacks, each once."""
    out: list[str] = []
    for item, key in _texts(specs, app_item(app)):
        en, ar = _say(item, key)
        if not usable(ar, True):
            out.append(en)
    for s in specs:
        at = next((n for n, c in enumerate(s["columns"]) if screen_html._STATUS.search(c["label"])), None)
        out += [o for f in s["fields"] for o in f["options"]] + ([r[at] for r in s["rows"]] if at is not None else [])
    return [t for t in dict.fromkeys(out) if _has_words(t)]


def found(text: str, known: dict[str, str]) -> bool:
    """Whether ``known`` has the text in the language that it lacks."""
    return usable(known.get(text, ""), not (ARABIC.search(text) or foreign(text)))


def app_item(app: dict[str, str]) -> dict[str, str]:
    return {"label": app["en"], "label_ar": app["ar"]}


def samples(specs: list[dict[str, Any]]) -> list[str]:
    """The words among the sample values; numbers, dates, codes and addresses are the same in both languages."""
    values = [f["sample"] for s in specs for f in s["fields"]] + [v for s in specs for r in s["rows"] for v in r]
    return [v for v in dict.fromkeys(values) if re.search(r"[^\W\d_]{2}", v) and not re.search(r"[\d@/]", v)]


def pairs(specs: list[dict[str, Any]], app: dict[str, str]) -> dict[str, str]:
    """What the descriptions already say in both languages, in both directions."""
    out: dict[str, str] = {}
    for item, key in _texts(specs, app_item(app)):
        en, ar = _say(item, key)
        if usable(ar, True) and usable(en, False):
            out.setdefault(en, ar)
            out.setdefault(ar, en)
    return out


def translate(gateway: Any, agent: Any, wrap: Any, needed: list[str], known: dict[str, str], hooks: Any, sizes: tuple[int, ...] = SIZES) -> str:
    """Add the missing words to ``known``: a text to the same text in the other language. What the model left out is asked for again in smaller
    parts (``sizes``). A word that it does not give stays out. Returns "pause" or "cancel" when a person asked for that."""
    for text in needed:
        if not found(text, known) and (word := COMMON.get(text.casefold())):
            known[text] = word
    for size in sizes:
        missing = [t for t in needed if not found(t, known)]
        done = 0
        for arabic in (False, True):
            texts = [t for t in missing if bool(ARABIC.search(t) or foreign(t)) != arabic]
            system = ('Translate short texts of a business application into ' + ("Modern Standard Arabic" if arabic else "English")
                      + '. You get a JSON object of numbers and texts. Return a JSON object {"translations": {"1": "translation", ...}} with every number.'
                      " Write names of people and places in the letters of that language. Give only the translation.")
            while texts:
                if (control := hooks.control()) in ("pause", "cancel"):
                    return control
                hooks.emit("design_words", {"done": done, "total": len(missing)})
                part = [t for n, t in enumerate(texts[:size]) if not n or sum(map(len, texts[:n + 1])) < 1500]
                texts = texts[len(part):]
                done += len(part)
                try:
                    got = wishes._ask(gateway, agent, system, wrap(json.dumps(dict(enumerate(part, 1)), ensure_ascii=False)), 3000)
                except ValueError:
                    continue
                got = got["translations"] if isinstance(got.get("translations"), dict) else got
                for n, text in enumerate(part, 1):
                    word = wishes.clean(got.get(str(n)), 600)
                    if usable(word, arabic):
                        known[text] = word
    return ""


def english(specs: list[dict[str, Any]], app: dict[str, str], known: dict[str, str]) -> None:
    """Take every other language out of the English texts, as far as the words are known."""
    named = app_item(app)
    for item, key in _texts(specs, named):
        en, ar = _say(item, key)
        if not en or usable(en, False) or not _has_words(en):
            continue
        if ARABIC.search(en) and not usable(ar, True):
            item[f"{key}_ar"] = en
        if found(en, known):
            item[key] = known[en]
        elif "layout" in item:  # a screen: its id is English
            item[key] = item["id"].replace("-", " ").capitalize()
    for s in specs:
        for item, key in [(s, "purpose"), *((f, "validation") for f in s["fields"])]:
            if item[key] and _has_words(item[key]) and not usable(item[key], False):
                item[key] = known[item[key]] if found(item[key], known) else ""  # better no hint than one in the wrong language
    app.update(en=named["label"], ar=named["label_ar"] or named["label"])


def complete(specs: list[dict[str, Any]], app: dict[str, str], known: dict[str, str]) -> None:
    """Put the found Arabic words where they are missing."""
    named = app_item(app)
    for item, key in _texts(specs, named):
        en, ar = _say(item, key)
        if not usable(ar, True):
            item[f"{key}_ar"] = known[en] if found(en, known) else ""
    app.update(en=named["label"], ar=named["label_ar"] or named["label"])


# ---------------------------------------------------------------- the wishes
def _put(item: dict[str, Any], key: str, text: str, spoken: dict[str, str]) -> None:
    """A new text; ``spoken`` holds what the model gave for the other language (Arabic to English)."""
    if ARABIC.search(text):
        item[f"{key}_ar"] = text
        item[key] = spoken.get(text) or item.get(key) or text  # "the Arabic for Depot is ..." leaves the English word
    else:
        item[key] = text
        item[f"{key}_ar"] = next((ar for ar, en in spoken.items() if en.casefold() == text.casefold()), "")


def _is(item: dict[str, Any], key: str, text: str) -> bool:
    return any(t and wishes.same(text, t) for t in _say(item, key))


def change(spec: dict[str, Any], data: dict[str, Any], spoken: dict[str, str]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Make the wished changes in the description of one screen: (done, not done). A data-testid never changes, because tests use it."""
    done: list[dict[str, str]] = []
    refused: list[dict[str, str]] = []
    labels = data.get("labels")
    for old, new in list(labels.items() if isinstance(labels, dict) else ())[:40]:
        text, hits = wishes.clean(new), [(i, k) for part, k in GROUPS for i in spec[part] if _is(i, k, old)]
        if _is(spec, "title", old):
            hits.append((spec, "title"))
        if text and hits:
            for item, key in hits:
                _put(item, key, text, spoken)
            done.append({"what": "label", "value": f"{old} → {text}"})
        else:
            refused.append({"text": f"{old} → {new}"[:200], "why": "not_on_screen"})
    taken = {i["testid"] for part in ("fields", "actions") for i in spec[part]}
    for item in [x for x in data.get("add") or [] if isinstance(x, dict)][:12]:
        label, kind = wishes.clean(item.get("label")), str(item.get("type") or "text").strip().lower()
        if not label:
            continue
        part = "actions" if kind == "button" else "fields"
        if any(_is(i, "label", label) for i in spec[part]):
            refused.append({"text": label, "why": "already_there"})
            continue
        options = [o for x in (item.get("options") if isinstance(item.get("options"), list) else []) if (o := wishes.clean(x))][:12]
        new: dict[str, Any] = {}
        _put(new, "label", label, spoken)
        base = f"{spec['id']}-new-{screen_html.slug(new['label'])[:30].strip('-') or 'item'}"
        new["testid"] = next(t for t in (base, *(f"{base}-{n}" for n in range(2, 99))) if t not in taken)
        taken.add(new["testid"])
        if kind == "button":
            spec["actions"].append({**new, "kind": "secondary", "story": ""})
        else:
            kind = kind if kind in screen_batches.KNOWN_TYPES and (kind != "select" or options) else "text"
            at = next((n + 1 for n, f in enumerate(spec["fields"]) if item.get("after") and _is(f, "label", str(item["after"]))), len(spec["fields"]))
            spec["fields"].insert(at, {**new, "type": kind, "required": False, "options": options if kind == "select" else [], "validation": "", "sample": "", "editable": True})
        done.append({"what": "button" if part == "actions" else "field", "value": label})
    order = data.get("order")
    for part, key in GROUPS[:1] if isinstance(order, list) else ():
        first = list({id(i): i for text in order for i in spec[part] if _is(i, key, str(text))}.values())
        wanted = first + [i for i in spec[part] if not any(i is x for x in first)]
        if first and [id(i) for i in wanted] != [id(i) for i in spec[part]]:
            spec[part] = wanted
            done.append({"what": "order", "value": ", ".join(i[key] for i in wanted)[:300]})
        elif not first:
            refused.append({"text": ", ".join(map(str, order))[:200], "why": "not_on_screen"})
    layout = data.get("layout")
    if layout in screen_batches.LAYOUTS and layout != spec["layout"]:
        if layout in ("list", "approval", "analytics") and (len(spec["columns"]) < 2 or not spec["rows"]) or layout in ("form", "details") and not spec["fields"]:
            refused.append({"text": str(layout), "why": "breaks_screen"})
        else:
            spec["layout"] = layout
            done.append({"what": "layout", "value": layout})
    return done, refused


def themed(theme: dict[str, Any], look: dict[str, str]) -> tuple[dict[str, Any], str]:
    """(the theme with the wished look, the rules for what a theme does not know)."""
    out, css, ink = dict(theme), [], wishes.ink
    for wish, key in (("accent", "primary_color"), ("theme", "theme"), ("corners", "corners")):
        if wish in look:
            out[key] = look[wish]
    if look.get("menu_position") == "top":
        out["navigation"] = "top"
    elif look.get("menu_position") == "other_side":
        out["navigation"] = "side"
        css.append("@media (min-width:62.01rem){.app{grid-template-columns:minmax(0,1fr) 16rem}.app>.rail{order:2}}")
    if look.get("spacing") == "compact":
        out["density"] = "compact"
    elif look.get("spacing") == "roomy":
        css.append(":root{--space:1.4!important}")
    if c := look.get("menu"):
        css.append(f".rail{{--rail:{c};--rail-ink:{ink(c)};--rail-quiet:{ink(c)};--rail-on:{ink(c)};--rail-on-ink:{c};--rail-line:{ink(c)}33}}.rail li>a:hover{{color:{c};background:{ink(c)}}}")
    for wish, where in (("header", ".topbar"), ("card", ".card")):
        if c := look.get(wish):
            i = ink(c)
            css.append(f"{where}{{--card:{c};--ink:{i};--quiet:{i};--field:{i}99;--line:{i}33;--soft:color-mix(in srgb,{i} 8%,{c});background:{c};color:{i}}}")
    if c := look.get("page"):  # the cards keep their own colours
        css.append(f"body{{background:{c}}}.head h1,.head p,.page>.quiet{{color:{ink(c)}}}")
    if "text_size" in look:
        css.append(f".app{{zoom:{'.9' if look['text_size'] == 'small' else '1.15'}}}")
    if "form_columns" in look:
        css.append(f"@media (min-width:44.01rem){{.fields{{grid-template-columns:repeat({look['form_columns']},minmax(0,1fr))}}}}")
    return out, "".join(css)


# ---------------------------------------------------------------- the work
def theme_of(ws: Path) -> dict[str, Any]:
    try:
        own = json.loads((ws / "docs/aai/design_inputs/THEME.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        own = {}
    return {**(screen_batches._direction(ws) or {}), **(own if isinstance(own, dict) else {}), **screen_batches._saved_specs(ws)[1]}


def drawn(spec: dict[str, Any], specs: list[dict[str, Any]], theme: dict[str, Any], app: dict[str, str], known: dict[str, str],
          originals: dict[str, str]) -> dict[str, str]:
    """The English and the Arabic page of a screen by name; ValueError when a page lost a control of the approved one or fails a check."""
    pages = {}
    for arabic in (False, True):
        name = spec["id"] + ("-ar" if arabic else "")
        html = screen_html.dressed(spec, specs, theme, app, arabic, known)
        controls = [set(re.findall(r'data-testid="([^"]+)"', x)) for x in (originals[name], html)]
        lost = sorted(x for x in controls[0] - controls[1] if not x.startswith("nav-"))
        if problems := validate("mockup", html) + quality_checks(html) + ([f"Original selectors lost: {', '.join(lost[:5])}"] if lost else []):
            raise ValueError(f"{name}: " + "; ".join(problems[:5]))
        pages[name] = html
    return pages


def dress(s: dict[str, Any], base: dict[str, Any], look: dict[str, str]) -> None:
    """Give a screen the wished look, on top of the one that it has."""
    now = {**base, **(s.get("look") or {})}
    theme, css = themed(now, look)
    s["look"] = {**(s.get("look") or {}), **{k: v for k, v in theme.items() if now.get(k) != v}}
    s["css"] = str(s.get("css") or "") + css


def with_wishes(spec: dict[str, Any], state: dict[str, Any], base: dict[str, Any], app: dict[str, str]) -> tuple[dict[str, Any], dict[str, str]]:
    """(the first screen of a new design with what a person asked for, the name of the application); see design_master."""
    asked, one = state.get("understood"), deepcopy(spec)
    if not asked:
        return one, dict(app)
    if asked["look"]:
        dress(one, base, asked["look"])
    if title := asked["titles"].get(one["id"]):
        _put(one, "title", title, asked["words"])
    done, refused = change(one, asked["pages"].get(one["id"]) or {}, asked["words"])
    state["request"].update(done=state["told"]["done"] + done, refused=state["told"]["refused"] + refused)
    named = app_item(app)
    if asked["look"].get("brand"):
        _put(named, "label", asked["look"]["brand"], asked["words"])
    return one, {"en": named["label"], "ar": named["label_ar"]}


def speak(runner: Any, agent: Any, ctx: Any, hooks: Any, wrap: Any, specs: list[dict[str, Any]], app: dict[str, str], known: dict[str, str]) -> str:
    """Every text of these screens in both languages, each word asked for once. "pause" or "cancel" when a person asked for that."""
    stopped = translate(runner.gateway, agent, wrap, not_english(specs, app), known, hooks)
    if not stopped:
        english(specs, app, known)
        stopped = translate(runner.gateway, agent, wrap, lacking(specs, app), known, hooks)
        complete(specs, app, known)
    write_whole(ctx.policy.resolve(CACHE, for_write=True), json.dumps(known, ensure_ascii=False, indent=1))
    return stopped


def redraw(runner: Any, agent: Any, ctx: Any, hooks: Any, state: dict[str, Any], specs: list[dict[str, Any]], originals: dict[str, str],
           chosen: list[str] | None, tell: Any, progress: Any, wrap: Any) -> str:
    """Write every page of the draft and note it in ``state["completed"]``. Returns "pause" or "cancel" when a person asked for that, and "master"
    when a person has to look at the first page before the others are made (see design_master)."""
    ws, start = ctx.policy.workspace, time.monotonic()
    specs, app = deepcopy(specs), screen_batches.shown_names(ws)
    asked = state.get("understood") or {}
    wanted = [s["id"] for s in specs if asked and (chosen is None or {s["id"], s["id"] + "-ar"} & set(chosen))]
    base, spoken = theme_of(ws), asked.get("words") or {}
    look = asked.get("look") or {}
    for s in specs:
        if s["id"] in wanted and look:
            dress(s, base, look)
    if look.get("brand"):
        name: dict[str, Any] = {}
        _put(name, "label", look["brand"], spoken)
        app = {"en": name["label"], "ar": name["label_ar"]}
    request, done, refused = state.get("request"), [], []
    if asked.get("languages") or request and wishes.separate(request["text"]):
        done.append({"what": "languages", "value": "English menu and pages in English, Arabic menu and pages in Arabic"})
    for n, s in enumerate(specs):
        if s["id"] not in wanted:
            continue
        if s["id"] in asked["titles"]:
            _put(s, "title", asked["titles"][s["id"]], spoken)
        if data := asked["pages"].get(s["id"]):
            new = deepcopy(s)
            good, bad = change(new, data, spoken)
            try:
                drawn(new, specs, base, app, {}, originals)
                specs[n] = new
            except ValueError as e:  # the draft still gets the screen, and the person is told
                hooks.emit("design_change_refused", {"screen": s["id"], "reason": redact_text(str(e))[:300]})
                good, bad = [], bad + [{"text": d["value"], "why": "breaks_screen"} for d in good]
            done += [{**d, "screen": s["id"]} for d in good]
            refused += [{**d, "screen": s["id"]} for d in bad]
    for item in list(refused):  # one line, not 33, for a text that no screen has
        if len(wanted) > 1 and item in refused and sum(x["text"] == item["text"] and x["why"] == item["why"] for x in refused) == len(wanted):
            refused = [x for x in refused if (x["text"], x["why"]) != (item["text"], item["why"])] + [{"text": item["text"], "why": item["why"]}]

    known = {**pairs(specs, app), **known_words(ws), **{t: w for ar, en in spoken.items() for t, w in ((ar, en), (en, ar))}}
    first = state.get("master")
    if first is None and design_master.enabled(ctx) and (len(wanted) if asked else len(specs)) >= design_master.MIN:
        can = [s for s in specs if s["id"] in wanted] or specs  # the one that shows most
        first = state["master"] = design_master.new(max(can, key=lambda s: min(len(s["fields"]), 8) + min(len(s["columns"]), 8))["id"])
    menu = [s if first and s["id"] == first["screen"] else {**s, **dict.fromkeys(("fields", "columns", "rows", "actions", "messages"), [])} for s in specs]
    waits = bool(first and not first["approved"])
    if waits:  # only the words of this page and of its menu
        specs = menu
    foreigners = not_english(specs, app)
    needed: list[str] = []
    stopped = translate(runner.gateway, agent, wrap, foreigners, known, hooks)
    if not stopped:
        english(specs, app, known)
        needed = lacking(specs, app)
        stopped = (translate(runner.gateway, agent, wrap, needed, known, hooks)
                   or translate(runner.gateway, agent, wrap, samples(specs)[:SAMPLES], known, hooks, SIZES[:1]))
    write_whole(ctx.policy.resolve(CACHE, for_write=True), json.dumps(known, ensure_ascii=False, indent=1))  # a paused draft goes on from here
    if stopped:
        return stopped
    state["untranslated"] = [t for t in dict.fromkeys(foreigners + needed) if not found(t, known)]
    complete(specs, app, known)
    if request:
        told = state.get("told") or request  # after a pause this starts again
        request["done"] = told["done"] + done
        request["refused"] = told["refused"] + refused + [{"text": t, "why": "no_translation"} for t in state["untranslated"][:30]]
        tell(state, hooks)

    def save(name: str, html: str, stories: list[str], note: str) -> None:
        nonlocal start
        saved = runner.registry.execute(ctx, "save_artifact", {"kind": "mockup", "name": name, "content": html})
        if not saved.ok:
            raise ValueError(saved.output)
        state["completed"][name] = {"sha256": hashlib.sha256(html.encode()).hexdigest(), "story_ids": stories, "notes": note, "seconds": round(time.monotonic() - start, 3)}
        start = time.monotonic()

    if waits:
        one = next(s for s in specs if s["id"] == first["screen"])
        for name, html in drawn(one, specs, base, app, known, originals).items():
            save(name, html, [str(x) for x in one["stories"]], "The first page, for the decision of a person.")
        first["ready"] = True
        progress(state, hooks)
        return "master"
    for s in specs:
        if (control := hooks.control()) in ("pause", "cancel"):
            return control
        for name, html in drawn(s, specs, base, app, known, originals).items():
            changes = "".join(f" {d['what']}: {d['value']}." for d in done if d.get("screen") == s["id"])
            save(name, html, [str(x) for x in s["stories"]], ("Arabic" if name != s["id"] else "English") + f" page, drawn from AAI's description of the screen. Layout: {s['layout']}.{changes}")
        state["step"] += 1
        hooks.checkpoint(state["step"], state)
        progress(state, hooks)
    # What a person approves with this draft (see design_approval): the next design and the next redesign start from it.
    file = f"docs/aai/design_drafts/{ctx.task_id}/{Path(screen_batches.SPECS).name}"
    write_whole(ctx.policy.resolve(file, for_write=True), json.dumps(
        {**screen_batches._design(ws), "screens": specs, "app": app, "approved": None}, ensure_ascii=False, indent=1) + "\n")
    for name in originals:  # AAI has no description of these
        if name not in state["completed"]:
            save(name, originals[name], [], "Copied from the approved design without a change: AAI has no description of this page.")
    progress(state, hooks)
    return ""


def known_words(ws: Path) -> dict[str, str]:
    try:
        data = json.loads((ws / CACHE).read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if isinstance(v, str)}
    except (OSError, ValueError, AttributeError):
        return {}
