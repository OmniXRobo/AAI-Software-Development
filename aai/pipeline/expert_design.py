"""What an experienced designer adds to a data model with workflows. Fixed rules, no language model.

A small local model can name tables, fields and steps. It does not think of the rest: that a vehicle cannot be used twice at one
time, that a licence must still be valid when the trip ends, who has to be told next, which lists depend on each other. These things
follow from the design itself and from words of the request, so AAI adds them here. ``complete`` tries every addition by itself: one
that would make the blueprint wrong is left out, and every addition is named, so that a person can see and change it."""

from __future__ import annotations

import copy
import pickle  # nosec B403 - only copies objects of this process
import re
from functools import lru_cache
from typing import Any, Callable

from ..engineering import blueprint, form_review

START = {"from", "start", "starts", "started", "begin", "begins", "departure", "departs", "issue", "issued", "pickup", "opens"}
END = {"to", "until", "end", "ends", "ended", "finish", "arrival", "arrives", "expiry", "expires", "expiration", "return", "returns", "closes"}
_FILL = {"at", "on", "date", "time", "datetime"}
EXPIRY = re.compile(r"expir|valid_(to|until)$|_(ends|end|until)(_on|_date)?$")
GOOD = re.compile(r"^(in_)?(serviceable|usable|active|available|operational|ready|valid|fit|service|working|employed|cleared)$")
FREE = re.compile(r"reject|refus|cancel|withdraw|declin|void|expired")
LATE = re.compile(r"progress|complet|archiv|clos|finish|arriv|record|return|deliver|under_?way|started|running")
BOOKED = re.compile(r"overlap|availab|double|at the same time|same time|twice|\bbusy\b|conflict", re.I)
INSIDE = re.compile(r"\b(inside|within|lie in)\b", re.I)
APART = re.compile(r"follow (each other|one another)|one after (the other|another)|\boverlap", re.I)
BLOCK = re.compile(r"\bblock|refus|eligib|only .*valid|cannot|must not|not permitted|\bcheck\b", re.I)
REPORTERS = re.compile(r"manager|report|admin|supervisor|director|(?<![a-z])hr(?![a-z])|human.?resources", re.I)
ADMIN = re.compile(r"admin", re.I)
KEEPER = re.compile(r"manager|human.?resources|\bhr\b", re.I)  # who keeps the papers of people and things when no other role is named
MAX_REPORTS, MAX_ALERTS = 80, 45


@lru_cache(maxsize=20000)
def _singular(text: str) -> str:
    return " " + " ".join(w[:-3] + "y" if w.endswith("ies") else w[:-1] if w.endswith("s") and not w.endswith("ss") else w for w in re.findall(r"[^\W_]+", text.lower())) + " "


def named(text: str, bp: dict[str, Any]) -> list[str]:
    """The tables that a text names. The longest name wins: "vehicle group" does not also name the vehicle."""
    names: dict[str, str] = {}
    for n in bp["data_model"]["entities"]:
        x = bp.get("entities", {}).get(n, {})
        for name in (n, x.get("label", ""), x.get("plural", "")):
            if name.strip():
                names.setdefault(_singular(name), n)
    left, found = _singular(text), {}
    for name in sorted(names, key=len, reverse=True):
        if (at := left.find(name)) >= 0:
            found[names[name]] = min(at, found.get(names[name], at))
            left = left.replace(name, " " + "_" * (len(name) - 2) + " ")
    return sorted(found, key=lambda n: found[n])


class Design:
    """The blueprint while it grows."""

    def __init__(self, bp: dict[str, Any], text: str, lists: set[str] | None = None) -> None:
        self.bp, self.notes, self.left_out = copy.deepcopy(bp), [], []  # type: ignore[var-annotated]
        for part in ("entities", "fields", "screens", "settings", "workflows", "business_rules"):
            self.bp.setdefault(part, {})
        for part in ("reports", "alerts", "notifications", "dashboards", "manual"):
            self.bp.setdefault(part, [])
        self.text, self.lists = text, lists
        self.lines = [x.strip(" -*\t") for x in re.split(r"\n|(?<=[.;])\s", text) if x.strip(" -*\t")]
        self.about = [(x, named(x, self.bp)) for x in self.lines]

    # --- reading ---
    @property
    def tables(self) -> dict[str, Any]:
        return self.bp["data_model"]["entities"]

    def spec(self, n: str) -> dict[str, Any]:
        return self.tables[n]["fields"]

    def label(self, n: str, f: str = "", ar: bool = False) -> str:
        x = self.bp["fields"].get(n, {}).get(f, {}) if f else self.bp["entities"].get(n, {})
        english = x.get("label") or blueprint.words(f or n)
        return (x.get("label_ar") or english) if ar else english

    def plural(self, n: str, ar: bool = False) -> str:
        x = self.bp["entities"].get(n, {})
        return (x.get("plural_ar") or self.label(n, ar=True)) if ar else x.get("plural") or f"{self.label(n)} list"

    def word(self, name: str, ar: bool = False) -> str:
        """A state or a step in the words of the business."""
        english = blueprint.words(name)
        term = next((t for t in self.bp.get("terminology", []) if t["term"].lower() == english.lower()), {})
        return term.get("term_ar") or english if ar else english

    def flow(self, n: str) -> dict[str, Any]:
        return next((w for w in self.bp["workflows"].values() if w["entity"] == n), {"states": {}, "transitions": {}, "initial": ""})

    def above(self, n: str) -> str:
        """The field that makes this table a line of another one."""
        return next((f for f, s in self.spec(n).items() if s.get("on_delete") == "cascade"), "")

    def refs(self, n: str, to: str) -> list[str]:
        return [f for f, s in self.spec(n).items() if s.get("to") == to]

    def says(self, rx: re.Pattern[str] | str, n: str = "") -> bool:
        rx = re.compile(rx, re.I) if isinstance(rx, str) else rx
        return any(rx.search(line) and (not n or n in names) for line, names in self.about)

    def roles(self, rx: re.Pattern[str]) -> list[str]:
        return [r["key"] for r in self.bp["roles"] if rx.search(f"{r['key']} {r['label']}")]

    def is_list(self, n: str) -> bool:
        if self.lists is not None:
            return n in self.lists
        return len(self.spec(n)) <= 5 and not self.flow(n)["states"] and not any(s["type"] in ("date", "datetime") for s in self.spec(n).values())

    # --- writing ---
    def add(self, note: str, change: Callable[[dict[str, Any]], None]) -> bool:
        new = pickle.loads(pickle.dumps(self.bp, -1))  # nosec B301 - a copy, many times faster than deepcopy with 170 tables
        change(new)
        if wrong := blueprint.problems(new):
            self.left_out.append(f"{note}: {wrong[0]}")
            return False
        self.bp = new
        self.notes.append(note)
        return True

    def option(self, note: str, n: str, key: str, value: Any) -> bool:
        def change(bp: dict[str, Any]) -> None:
            x = bp["entities"].setdefault(n, {})
            x[key] = [*x.get(key, []), *value] if isinstance(value, list) else {**x[key], **value} if isinstance(x.get(key), dict) else value
        return self.add(note, change)

    def item(self, note: str, part: str, value: dict[str, Any]) -> bool:
        return any(x.get("key") == value["key"] for x in self.bp[part]) or self.add(note, lambda bp: bp[part].append(value))

    def setting(self, key: str, label: str, label_ar: str, default: int, low: int, high: int) -> str:
        if key not in self.bp["settings"]:
            self.add(f"Setting: {label}", lambda bp: bp["settings"].update({key: {"label": label, "label_ar": label_ar, "default": default, "minimum": low, "maximum": high}}))
        return key


def _tokens(name: str) -> list[str]:
    return name.split("_")


def periods(fields: dict[str, Any]) -> list[tuple[str, str]]:
    """Pairs of a start and an end: planned_departure and planned_arrival, valid_from and valid_to. A line of something, such as a stop,
    is reached first and left afterwards."""
    stop = any(s.get("on_delete") == "cascade" for s in fields.values())
    out: list[tuple[str, str]] = []
    timed = [f for f, s in fields.items() if s["type"] in ("date", "datetime")]
    for a in timed:
        for b in timed:
            x, y = set(_tokens(a)), set(_tokens(b))
            if a != b and fields[a]["type"] == fields[b]["type"] and x & START and y & END and not x & END - {"to"} and x - START - _FILL == y - END - _FILL:
                if not any(a in p or b in p for p in out):
                    out.append((b, a) if stop and "departure" in x and "arrival" in y else (a, b))
    return out


def booked_period(d: Design, n: str) -> tuple[str, str] | None:
    """The time for which a record needs its resources: the planned one, not what really happened."""
    pairs = [p for p in periods(d.spec(n)) if d.spec(n)[p[0]]["type"] == "datetime" and not re.search(r"actual|real", p[0])]
    return next((p for p in pairs if "plan" in p[0] or "schedul" in p[0]), pairs[0] if pairs else None)


def roots(d: Design) -> dict[str, tuple[str, str]]:
    """Tables with a planned time of their own that do not only report about another such record."""
    timed = {n: p for n in d.tables if (p := booked_period(d, n))}
    return {n: p for n, p in timed.items() if not any(s.get("to") in timed and s["to"] != n and s.get("required") for s in d.spec(n).values())}


def holders(d: Design) -> list[dict[str, Any]]:
    """Which record uses which resource for which time."""
    out: list[dict[str, Any]] = []
    times = roots(d)
    names = [r for r in d.tables if not d.above(r) and not d.is_list(r) and r not in times and d.says(BOOKED, r)]
    for r in names:
        for n, (a, b) in times.items():
            own = [f for f in d.refs(n, r)]
            for f in own if len(own) == 1 else ():  # two links, such as from and to, are places and not something that is used up
                out.append({"table": n, "field": f, "resource": r, "from": a, "to": b, "owner": n, "link": ""})
            if own:
                continue
            for line in d.tables:
                link = d.above(line)
                if link and d.spec(line)[link]["to"] == n and d.spec(line)[link].get("required") and d.refs(line, r):
                    out.append({"table": line, "field": d.refs(line, r)[0], "resource": r, "from": a, "to": b, "owner": n, "link": link})
                    break
    return out


def _before_start(d: Design, n: str) -> list[str]:
    """The steps at which everything must still be right: those that bring the record closer to its start."""
    flow = d.flow(n)
    return [k for k, t in flow["transitions"].items() if not FREE.search(t["to"]) and not LATE.search(t["to"]) and t["to"] != flow["initial"] and not t.get("comment")]


# --- the additions, in this order ---------------------------------------------------------------------------------------------
def names_and_forms(d: Design) -> None:
    used = {x.get("number") for x in d.bp["entities"].values()}
    for n in list(d.tables):
        if "ar" in d.bp.get("localization", {}).get("languages", []) and d.is_list(n) and "name" in d.spec(n) and "name_ar" not in d.spec(n):
            def arabic_name(bp: dict[str, Any], n: str = n) -> None:
                old = bp["data_model"]["entities"][n]["fields"]
                bp["data_model"]["entities"][n]["fields"] = {k: v for f, s in old.items() for k, v in ([(f, s), ("name_ar", {"type": "text", "length": s.get("length", 100)})] if f == "name" else [(f, s)])}
                bp["fields"].setdefault(n, {})["name_ar"] = {"label": "Name (Arabic)", "label_ar": "الاسم بالعربية"}
            d.add(f"{d.label(n)}: also a name in Arabic", arabic_name)
        fields, x = d.spec(n), d.bp["entities"].get(n, {})
        if not x.get("title"):
            title = [f for f, s in fields.items() if re.search(r"(^|_)(code|number|no|plate|reference)$", f) and s["type"] == "text" and s.get("required")][:1]
            title += [f for f, s in fields.items() if re.search(r"(^|_)name$|^title$", f) and s["type"] == "text"][:1]
            places = [f for f, s in fields.items() if s["type"] == "reference" and s.get("required") and f != d.above(n)]
            title = title or [f for f in places if re.search(r"origin|dest|(^|_)(from|to)(_|$)", f)][-1:] or places[:1] or [f for f in fields if f != d.above(n)][:1] or [next(iter(fields))]
            d.option(f"{d.label(n)}: people recognise it by {', '.join(d.label(n, f) for f in title)}", n, "title", title)
            if arabic := [f for f in fields if f == "name_ar"]:
                d.option(f"{d.label(n)}: the Arabic name for people who read Arabic", n, "title_ar", arabic)
        if d.flow(n)["states"] and not d.above(n) and not x.get("number") and not any(re.search(r"(^|_)(code|plate|employee)", f) for f in fields):
            base = re.sub(r"[^A-Z]", "", d.label(n).upper())
            number = next((c for c in (base[:3], base[:4], base[:2] + base[-1:]) if len(c) >= 2 and c not in used), "")
            if number:
                used.add(number)
                d.option(f"{d.label(n)}: every record gets a number such as {number}-00001", n, "number", number)
        if d.above(n) and "hidden" not in d.bp["screens"].get(n, {}):
            d.add(f"{d.label(n)}: entered below its {d.label(d.spec(n)[d.above(n)]['to'])}, not in the menu", lambda bp, n=n: bp["screens"].setdefault(n, {}).update(hidden=True))
        for f, s in fields.items():
            shown = d.bp["fields"].get(n, {}).get(f, {})
            kind = "expiry" if s["type"] == "date" and EXPIRY.search(f) else "birthday" if s["type"] == "date" and "birth" in f else ""
            if kind and not shown.get("format"):
                d.add(f"{d.label(n)}, {d.label(n, f)}: shown as {kind}", lambda bp, n=n, f=f, kind=kind: bp["fields"].setdefault(n, {}).setdefault(f, {}).update(format=kind))
            if s["type"] == "integer" and d.above(n) and re.search(r"^(sequence|position|sort_order|line)(_no|_number)?$|_(sequence|no)$", f) and not s.get("unique"):
                d.add(f"{d.label(n)}: {d.label(n, f)} counts by itself", lambda bp, n=n, f=f: bp["fields"].setdefault(n, {}).setdefault(f, {}).update(numbered=d.above(n)))  # noqa: B023
        for change in form_review.review(d.bp, n)["changes"]:
            new, refused = form_review.apply(d.bp, [change])
            if not refused:
                d.bp = new
                if change["kind"] == "data":
                    d.notes.append(f"{d.label(n)}, {change['title']}")


def papers(d: Design) -> None:
    """The request speaks of an insurance that expires, and the car has only the text "insurance": the date is missing."""
    for n in d.tables:
        if any("expir" in f and s["type"] == "date" and len(_tokens(f)) < 2 or f == "expiry_date" for f, s in d.spec(n).items()):
            continue
        for f, s in list(d.spec(n).items()):
            word = _tokens(f)[0]
            if s["type"] != "text" or s.get("values") or len(word) < 5 or any(x.startswith(f"{word}_") and y["type"] == "date" for x, y in d.spec(n).items()):
                continue
            if any(re.search(rf"\b{word}\w*\b[^.;,]{{0,30}}\bexpir", x, re.I) and (n in m or not m) for x, m in d.about):
                def date(bp: dict[str, Any], n: str = n, f: str = f, new: str = f"{word}_expiry") -> None:
                    old = bp["data_model"]["entities"][n]["fields"]
                    bp["data_model"]["entities"][n]["fields"] = {k: v for g, y in old.items() for k, v in ([(g, y), (new, {"type": "date"})] if g == f else [(g, y)])}
                    bp["fields"].setdefault(n, {})[new] = {"label": f"{d.label(n, f)} expiry", "label_ar": f"انتهاء {d.label(n, f, True)}"}
                d.add(f"{d.label(n)}: the date on which {d.label(n, f)} ends", date)


def times_in_order(d: Design) -> None:
    for n in d.tables:
        for a, b in periods(d.spec(n)):
            kind = d.spec(n)[a]["type"]
            if any({a, b} == {w.get("field"), w.get("other")} for r in d.bp["business_rules"].values() if r["entity"] == n and isinstance(w := r["logic"].get("when"), dict)):
                continue  # the documents say it themselves
            rule = {"name": f"{d.label(n, b)} after {d.label(n, a)}", "entity": n, "logic": {
                "inputs": {a: {"type": kind, "required": False}, b: {"type": kind, "required": False}}, "when": {"field": b, "op": "<" if kind == "date" else "<=", "other": a},
                "then": {"decision": "deny", "message": f"{d.label(n, b)} must be after {d.label(n, a)}."}}}
            d.add(f"{d.label(n)}: {d.label(n, b)} must be after {d.label(n, a)}", lambda bp, n=n, b=b, rule=rule: bp["business_rules"].setdefault(f"TIME-{n}-{b}"[:60], rule))


def _tells(d: Design, rx: re.Pattern[str], n: str) -> bool:
    """Like ``says``, also when the request uses only the last word: "a valid licence" for the worker licence."""
    return d.says(rx, n) or any(rx.search(x) and re.search(rf"\b{re.escape(d.label(n).split()[-1])}", x, re.I) for x, _ in d.about)


def lines_in_time(d: Design) -> None:
    """The stops of a journey lie inside the journey and follow each other, when the request says so."""
    used = {h["table"] for h in holders(d)}
    for n in d.tables:
        own = booked_period(d, n) if n not in used else None  # a car of the journey is needed for the whole journey
        for o in {s["to"] for s in d.spec(n).values() if s["type"] == "reference" and s.get("required") and s.get("on_delete") == "cascade"} if own else ():
            whole, (a, b), link = booked_period(d, o), own, d.refs(n, o)[0]
            if not whole or whole[0] in d.spec(n) and whole[1] in d.spec(n):
                continue
            name, name_ar = d.label(n), d.label(n, ar=True)
            if _tells(d, INSIDE, n):
                d.option(f"{name}: lies inside the time of the {d.label(o)}", n, "checks", [{"key": "inside", "table": o, "match": {"id": link}, "where": [
                    {"field": whole[0], "op": "<=", "path": a}, {"field": whole[1], "op": ">=", "path": b}],
                    "message": f"{name}: the time must lie inside the time of the {d.label(o)}.", "message_ar": f"{name_ar}: يجب أن يقع الوقت ضمن وقت {d.label(o, ar=True)}."}])
            if _tells(d, APART, n):
                d.option(f"{name}: one after the other", n, "checks", [{"key": "apart", "table": n, "match": {link: link}, "others": True, "at_most": 0, "where": [
                    {"field": a, "op": "<", "path": b}, {"field": b, "op": ">", "path": a}],
                    "message": f"{name}: the time overlaps another one.", "message_ar": f"{name_ar}: يتداخل الوقت مع وقت آخر."}])


def bookings(d: Design) -> None:
    for h in holders(d):
        flow, r = d.flow(h["owner"]), h["resource"]
        gap = d.setting(f"{r}_gap"[:30], f"Minutes between two uses: {d.label(r)}", f"الدقائق بين استخدامين: {d.label(r, ar=True)}", 0, 0, 2880)
        d.option(f"{d.label(r)}: never used twice at the same time ({d.label(h['table'])})", h["table"], "bookings", [{
            "resource": h["field"], "from": h["from"], "to": h["to"], "gap_setting": gap, **({"period_of": h["link"]} if h["link"] else {}),
            **({"free_states": free} if (free := [s for s in flow["states"] if FREE.search(s)]) else {}), **({"draft_states": [flow["initial"]]} if flow["initial"] else {})}])


TWICE = re.compile(r"overlap|same (days?|dates?|period|time)|already (has|have|booked)", re.I)
A_YEAR = re.compile(r"\b(\d{1,3})\s+(?:[\w-]+\s+){0,3}?days?\b(?!\s+(?:before|after|ago|in advance))[^.;\n]{0,40}?\b(?:a|per|each|every|in a|in one)\s+(?:calendar\s+)?year\b", re.I)
TEAM = re.compile(r"under (my|his|her|their|the) (supervision|responsibility)|\b(my|his|her|their|own) (team|department|drivers|people|staff|employees)\b|\b(assigned|supervised) (drivers?|employees?|people|staff|supervisor|requests)\b|\bsees assigned\b", re.I)
COUNTED_BY_HAND = re.compile(r"(^|_)(balances?|entitlements?|quotas?|allowances?)$")


def _without(d: Design, n: str, note: str) -> bool:
    def gone(bp: dict[str, Any]) -> None:
        del bp["data_model"]["entities"][n]
        for part in ("entities", "fields", "screens"):
            bp[part].pop(n, None)
        for m in bp.get("modules", []):
            m["entities"] = [x for x in m["entities"] if x != n]
        bp["modules"] = [m for m in bp.get("modules", []) if m["entities"]]
        bp["business_rules"] = {k: r for k, r in bp["business_rules"].items() if r["entity"] != n}
    done = d.add(note, gone)
    if done:
        d.about = [(line, [x for x in names if x != n]) for line, names in d.about]
    return done


def days_of_people(d: Design) -> None:
    """Whole days that people ask for themselves, such as leave. Found with a request for driver leave: a local model wrote "no two requests for the same days" and "30 days a year"
    in its documents, and the design had neither; it even had a table in which somebody would keep the days that are left by hand."""
    for n in list(d.tables):
        if n not in d.tables:
            continue  # it went with a table before
        pair = next((p for p in periods(d.spec(n)) if all(d.spec(n)[f]["type"] == "date" and d.spec(n)[f].get("required") for f in p)), None)
        makers = [r for r in d.tables[n].get("access", {}).get("create", []) if r != "*"]
        if not pair or not makers or d.is_list(n) or d.above(n):
            continue
        flow, fields = d.flow(n), d.spec(n)
        kind = next((f for f, s in fields.items() if s.get("values") and re.search(r"(^|_)(type|kind|category)$", f)), "")
        about = [line for line, names in d.about if n in names]
        apart = any(TWICE.search(line) for line in about)
        limits: dict[str, int] = {}
        for line in d.lines:
            values = [v for v in fields.get(kind, {}).get("values", []) if re.search(rf"\b{re.escape(blueprint.words(v.lower()))}\b", line, re.I)]
            if (m := A_YEAR.search(line)) and (len(values) == 1 or line in about and not values):
                limits.setdefault(values[0] if values else "", int(m[1]))
        if not apart and not limits:
            continue
        for f, s in list(fields.items()):  # the driver who asks is the person who is signed in, and no record to choose
            if s.get("to") in makers and len(makers) == 1:
                def signed_in(bp: dict[str, Any], f: str = f, n: str = n) -> None:
                    del bp["data_model"]["entities"][n]["fields"][f]
                    bp["fields"].get(n, {}).pop(f, None)
                    x = bp["entities"].get(n, {})
                    if f in x.get("title", []):
                        x["title"] = [t for t in x["title"] if t != f] or [kind or pair[0]]  # noqa: B023
                d.add(f"{d.label(n)}: belongs to the person who enters it; {d.label(n, f)} is not chosen", signed_in)
        made = []
        for value, most in limits.items():
            word = d.bp["fields"].get(n, {}).get(kind, {}).get("values", {}).get(value, {}) if value else {}
            english, arabic = word.get("label") or blueprint.words(value or n), word.get("label_ar") or d.label(n, ar=True)
            made.append({"setting": d.setting(f"{(value or n).lower()}_days_a_year"[:30], f"{d.label(n)}, {english}: days a year", f"{d.label(n, ar=True)}، {arabic}: أيام في السنة", most, 0, 366), **({"value": value} if value else {})})
        free = [s for s in flow["states"] if FREE.search(s)]
        if not d.option(f"{d.label(n)}: " + " and ".join([*(["nobody has two for the same day"] if apart else []), *([f"not more days in a year than the settings say ({', '.join(f'{k or chr(97) + chr(108) * 2}: {v}' for k, v in limits.items())})"] if limits else [])])
                        + "; days that wait for a decision count, and so do weekends", n, "person_days", {"from": pair[0], "to": pair[1], **({"apart": True} if apart else {}), **({"free_states": free} if free else {}),
                                                                                                             **({"kind": kind} if kind else {}), **({"limits": made} if made else {})}):
            continue
        for t in [t for t in d.tables if made and COUNTED_BY_HAND.search(t) and not d.flow(t)["states"] and not any(d.refs(x, t) for x in d.tables)]:
            chosen = [s["to"] for s in d.spec(t).values() if s.get("to") in makers]
            if _without(d, t, f"{d.label(t)}: no table to keep by hand, because the application counts the days itself"):
                for c in chosen:
                    if c in d.tables and not any(d.refs(x, c) for x in d.tables) and len([f for f in d.spec(c) if not re.match(r"name|is_active|code", f)]) == 0:
                        _without(d, c, f"{d.label(c)}: these are the people who sign in, and no second list of them")
        deciders = {r for t in flow["transitions"].values() for r in t.get("roles", [])}
        others = [r for r in d.tables[n]["access"].get("read", []) if r not in makers]
        if others and (own := [r for r in makers if r not in deciders]):
            d.option(f"{d.label(n)}: {', '.join(own)} sees only the own ones", n, "scopes", dict.fromkeys(own, "own"))
        names = {r["key"]: r["label"] for r in d.bp["roles"]}
        team = [r for r in others if r in deciders and any(re.search(rf"\b{re.escape(names[r])}s?\b", line, re.I) and TEAM.search(line) for line in d.lines)]
        if team:  # who belongs to whom is the department of the accounts
            d.option(f"{d.label(n)}: {', '.join(names[r] for r in team)} sees and decides only requests of people in the same department. An administrator puts the accounts into departments", n, "scopes", dict.fromkeys(team, "department"))


def _good(d: Design, r: str) -> tuple[str, list[Any]] | None:
    """The field or state that says whether a resource may be used, with the values that permit it."""
    if good := [s for s in d.flow(r)["states"] if GOOD.match(s)]:
        return "sys_state", good
    for f, s in d.spec(r).items():
        if s["type"] == "boolean" and form_review.OPEN.match(f):
            return f, [True]
        if s.get("values") and re.search(r"stat(us|e)(_value)?$|serviceab|condition|usab|eligib", f) and (good := [v for v in s["values"] if GOOD.match(str(v).lower())]):
            return f, good
    return None


def _qualified(d: Design, h: dict[str, Any], c: str) -> list[dict[str, Any]] | None:
    """A record such as a qualification of a driver must fit to the category of the trip: driver -> qualification -> category."""
    used = {x["resource"] for x in holders(d)}
    for j in d.tables:  # the licence names what it is good for in a table of its own: licence -> category <- trip
        if j not in (h["table"], h["owner"]) and d.refs(j, c):
            for f, s in d.spec(j).items():
                if s.get("to") and s["to"] not in (c, h["resource"], h["owner"], *used) and (mine := d.refs(h["owner"], s["to"])):
                    path = f"{h['link']}.{mine[0]}" if h["link"] else mine[0]
                    return [{"via": f"{j}.{d.refs(j, c)[0]}", "all": [{"field": f, "op": "=", "path": path}]}]
    for q in sorted({s["to"] for s in d.spec(c).values() if s["type"] == "reference"} - {h["resource"], h["owner"]}):
        for j in sorted(d.tables, key=lambda x: len(d.spec(x))):  # a table that only says what belongs together comes first
            if j in (c, h["owner"], h["table"]) or j in used or not d.refs(j, q) or d.refs(j, h["owner"]):  # where a car stands says nothing about what its driver may drive
                continue
            for f, s in d.spec(j).items():
                if s.get("to") and s["to"] not in (q, h["resource"]) and (mine := d.refs(h["owner"], s["to"])):
                    path = f"{h['link']}.{mine[0]}" if h["link"] else mine[0]
                    return [{"of": d.refs(c, q)[0], "via": f"{j}.{d.refs(j, q)[0]}", "all": [{"field": f, "op": "=", "path": path}]}]
    return None


def fitness(d: Design) -> None:
    """What is used must be usable: in the right state, with papers that are valid until the end. Only for work that is planned and
    decided; a maintenance or an absence is just for what cannot be used."""
    for h in holders(d):
        if not d.flow(h["owner"])["states"]:
            continue
        n, f, r, at = h["table"], h["field"], h["resource"], f"{h['link']}." if h["link"] else ""
        steps = _before_start(d, h["owner"])
        when = {"above_steps": steps, "above": h["link"]} if h["link"] else {"steps": steps}
        when = when if steps else {}
        span = {"from": at + h["from"], "to": at + h["to"]}
        what, what_ar, asked = d.label(r), d.label(r, ar=True), []

        def check(key: str, note: str, more: dict[str, Any], text: str, text_ar: str) -> None:
            d.option(note, n, "checks", [{"key": key[:30], **more, **when, "message": text, "message_ar": text_ar}])  # noqa: B023
        if good := _good(d, r):
            where = [{"field": good[0], "op": "in", "value": good[1]} if len(good[1]) > 1 else {"field": good[0], "op": "=", "value": good[1][0]}]
            check(f"{r}_usable", f"{d.label(n)}: only a {what} that may be used ({', '.join(map(str, good[1]))})", {"table": r, "match": {"id": f}, "where": where},
                  f"{what} {{{f}}} may not be used at present.", f"{what_ar} {{{f}}} غير متاح للاستخدام حالياً.")
            asked.append((where, f"The {what} may not be used at present.", f"{what_ar} غير متاح للاستخدام حالياً."))
        for x, s in d.spec(r).items():
            if s["type"] == "date" and EXPIRY.search(x):
                check(f"{r}_{x}", f"{d.label(n)}: {d.label(r, x)} of the {what} must reach the end", {"table": r, "match": {"id": f}, "valid_to": x, **span},
                      f"{what} {{{f}}}: {d.label(r, x)} is {{{f}.{x}}}, too early.", f"{what_ar} {{{f}}}: {d.label(r, x, True)} هو {{{f}.{x}}}، وهو مبكر جداً.")
                asked.append(([{"field": x, "op": ">=", "now": {}}], f"{d.label(r, x)}: {{{x}}}.", f"{d.label(r, x, True)}: {{{x}}}."))
        for c in d.tables:
            until = next((x for x, s in d.spec(c).items() if s["type"] == "date" and EXPIRY.search(x)), None)
            if c in (n, h["owner"], r) or not until or not d.refs(c, r) or not _tells(d, BLOCK, c):
                continue
            since = next((a for a, b in periods(d.spec(c)) if b == until), None)
            link = d.refs(c, r)[0]
            value = next(({"field": x, "op": "=", "value": v} for x, s in d.spec(c).items() for v in s.get("values", []) if GOOD.match(str(v).lower())), None)
            fits = _qualified(d, h, c)
            if fits:  # without it nobody could say whether the paper fits
                asks = fits[0]["all"][0]["path"].split(".")[-1]
                d.add(f"{d.label(h['owner'])}: {d.label(h['owner'], asks)} is always needed, because the {d.label(c)} must fit to it",
                      lambda bp, o=h["owner"], a=asks: bp["data_model"]["entities"][o]["fields"][a].update(required=True))
            where = [*([value] if value else []), *(fits or [])]
            check(f"{c}_valid", f"{d.label(n)}: the {what} needs a valid {d.label(c)}" + (" that fits" if fits else ""),
                  {"table": c, "match": {link: f}, "valid_to": until, **({"valid_from": since} if since else {}), **({"where": where} if where else {}), **({"latest": since} if since and not fits else {}), **span},
                  f"{what} {{{f}}} is not eligible." if not fits else f"{what} {{{f}}} has no valid {d.label(c)} for this.",
                  f"{what_ar} {{{f}}} غير مؤهل." if not fits else f"لا يملك {what_ar} {{{f}}} {d.label(c, ar=True)} صالحاً لذلك.")
            if not fits:
                inside = [*([value] if value else []), *([{"field": since, "op": "<=", "now": {}}] if since else []), {"field": until, "op": ">=", "now": {}}]
                asked.append(([{"via": f"{c}.{link}", "all": inside}], f"The {what} is not eligible.", f"{what_ar} غير مؤهل."))
        if "available" not in d.bp["entities"].get(r, {}):
            d.option(f"{what}: a calendar that says when and why it is not available", r, "available", [{"where": w, "message": m, "message_ar": a} for w, m, a in asked])
        if good:
            def offer(bp: dict[str, Any], where: list[dict[str, Any]] = where, n: str = n, f: str = f) -> None:
                x = bp["fields"].setdefault(n, {}).setdefault(f, {}).setdefault("choices", {})
                have = [c for c in x.get("where", []) if c.get("field") != good[0]]  # noqa: B023
                x.update(where=[*have, {"field": good[0], "op": "in", "value": good[1]}], offer_only=True)  # noqa: B023
            d.add(f"{d.label(n)}: the list offers only a {what} that may be used", offer)


def keepers(d: Design) -> None:
    """Who plans the work does not keep the papers that it is checked against, and nobody keeps the own ones."""
    for h in holders(d):
        makers = {r for t in (h["owner"], h["table"]) for r in d.tables[t].get("access", {}).get("create", [])}
        for c in {c["table"] for c in d.bp["entities"].get(h["table"], {}).get("checks", []) if c.get("valid_to") and c["table"] in d.tables} - {h["resource"], h["owner"], h["table"]}:
            now = d.tables[c].get("access", {})
            wrong = {r for r in (*now.get("create", []), *now.get("update", [])) if r in makers and not ADMIN.search(r) or r == h["resource"]}
            others = [r for r in dict.fromkeys((*now.get("create", []), *d.roles(ADMIN), *d.roles(KEEPER))) if r not in makers and r not in (h["resource"], "*")]
            if not wrong or not others:
                continue
            below = [x for x in d.tables if d.above(x) and d.spec(x)[d.above(x)]["to"] == c]

            def keep(bp: dict[str, Any], others: list[str] = others, tables: tuple[str, ...] = (c, *below)) -> None:
                for t in tables:
                    may = bp["data_model"]["entities"][t]["access"] = dict(bp["data_model"]["entities"][t]["access"])
                    may.update({k: others for k in ("create", "update", "delete") if may.get(k) or k != "delete"})
                    may["read"] = may["read"] if "*" in may.get("read", []) else list(dict.fromkeys([*may.get("read", []), *others]))
            d.add(f"{d.label(c)}: kept by {', '.join(others)}, not by the one who plans the {d.label(h['owner'])} or whom it is about", keep)


def data_limits(d: Design) -> None:
    kinds: list[str] = []
    for line, names in d.about:
        if re.search(r"\blimit", line, re.I) and re.search(r"\busers?\b|\bperson|\bpeople", line, re.I):
            kinds += [n for n in names if n not in kinds and not d.above(n)]
    kinds = [k for k in d.tables if k in kinds]
    places = {k for k in kinds if any(len(d.refs(n, k)) > 1 for n in d.tables)}
    if not kinds:
        return
    if not d.add(f"Administrators limit each person to chosen records of {', '.join(d.plural(k) for k in kinds)}",
                 lambda bp: bp.update(data_limits={k: {"required": True} if any(re.search(r"only .*(assigned|permitted)|outside", x, re.I) and k in m for x, m in d.about) and k not in places and k == kinds[0] else {} for k in kinds})):
        return
    for n in d.tables:
        found: dict[str, list[str]] = {}
        for k in kinds:
            if n == k:
                if k not in places and not any(k in {s.get("to") for s in d.spec(p).values()} for p in places):
                    found[k] = ["id"]
                continue
            if n in kinds and k in places:
                continue
            direct = d.refs(n, k)
            hops = [f"{f}.{g}" for f, s in d.spec(n).items() if s.get("required") and s.get("to") and s["to"] != n for g in d.refs(s["to"], k)]
            if direct or hops:
                found[k] = (direct or hops)[:10]
        if found:
            d.option(f"{d.label(n)}: people see only records inside their limits ({', '.join(found)})", n, "limits", found)


def _verb(step: str) -> str:
    """The stem of what a step does: approve_trip, approval and approver are one."""
    w = _tokens(step)[0]
    return w[:max(4, len(w) - 2)] if len(w) > 4 else w


def _object(d: Design, n: str, step: str) -> str:
    """What a step decides about, when it is not the record itself: the report of a visit in "approve_report"."""
    word = step.split("_", 1)[1] if "_" in step else ""
    return word if word and word != n and any(t == word or t.endswith(f"_{word}") for t in d.tables) else ""


def decisions(d: Design) -> None:
    """A cancellation, another person for each decision, and a code where a person must prove who it is: as the request says."""
    for key, w in list(d.bp["workflows"].items()):
        n, first = w["entity"], w["initial"]
        if d.above(n):
            continue
        makers = sorted({r for t in w["transitions"].values() if first in t["from"] and not t.get("comment") for r in t["roles"]}) or [r for r in d.tables[n].get("access", {}).get("create", []) if r != "*"]
        begun = [s for s in w["states"] if LATE.search(s) or w["states"][s].get("final")]
        if d.says(r"\bcancel", n) and not any(re.search("cancel", x) for x in (*w["states"], *w["transitions"])) and makers:
            early = [s for s in w["states"] if s not in begun or re.search("reject", s) and not w["states"][s].get("final")]

            def cancel(bp: dict[str, Any], key: str = key, n: str = n, early: list[str] = early, makers: list[str] = makers) -> None:
                bp["workflows"][key]["states"]["cancelled"] = {"final": True}
                bp["workflows"][key]["transitions"][f"cancel_{n}"[:30]] = {"from": early, "to": "cancelled", "roles": makers, "comment": True}
                bp.setdefault("terminology", []).extend(t for t in ({"term": "Cancelled", "term_ar": "ملغى", "meaning": "Cancelled"}, {"term": blueprint.words(f"cancel_{n}"[:30]), "term_ar": "إلغاء", "meaning": "Cancel"})
                                                        if not any(x["term"].lower() == t["term"].lower() for x in bp["terminology"]))
            if early:
                d.add(f"{d.label(n)}: can be cancelled with a reason until it begins", cancel)
        for k, t in w["transitions"].items():  # a report that is not right goes back to the one who wrote it; the visit itself does not start again
            come = [x for x in w["transitions"].values() if x["to"] in t["from"] and not x.get("comment")]
            if t.get("comment") and FREE.search(t["to"]) and _object(d, n, k) and len(come) == 1 and first not in t["from"]:
                def one_back(bp: dict[str, Any], key: str = key, k: str = k, to: str = come[0]["from"][0], old: str = t["to"]) -> None:
                    flow = bp["workflows"][key]
                    flow["transitions"][k]["to"] = to
                    if not any(old in (x["to"], *x["from"]) for x in flow["transitions"].values()):
                        del flow["states"][old]
                d.add(f"{d.label(n)}: {d.word(k)} returns it to the step before", one_back)
        w = d.bp["workflows"][key]
        ends = [s for s, x in w["states"].items() if x.get("final") and re.search("reject|return|refus", s)]
        if ends and makers and any(re.search(r"(reject|refus|return)\w*\b.*\b(correct\w*|creator|maker)\b", x, re.I) and (n in m or not m) for x, m in d.about):
            def back(bp: dict[str, Any], key: str = key, n: str = n, ends: list[str] = ends, makers: list[str] = makers) -> None:
                flow = bp["workflows"][key]
                for s in ends:
                    flow["states"][s] = {}
                flow["transitions"][f"correct_{n}"[:30]] = {"from": ends, "to": flow["initial"], "roles": makers}
                word = blueprint.words(f"correct_{n}"[:30])
                bp.setdefault("terminology", []).append({"term": word, "term_ar": "تصحيح", "meaning": "Correct"})
            d.add(f"{d.label(n)}: comes back to its maker for correction", back)
        for k, t in d.bp["workflows"][key]["transitions"].items():
            if t.get("comment") or FREE.search(t["to"]):
                continue
            verb, wanted, about = _verb(k), list(t.get("not_by", [])), _object(d, n, k)
            if about:  # another person than the one who handed the report in
                wanted = [o for o, y in d.bp["workflows"][key]["transitions"].items() if y["to"] in t["from"] and not y.get("comment") and o != k] if d.says(r"separation of duties|different (people|persons)|four[- ]eyes") or wanted else []
            for x, _ in d.about:
                if about or not re.search(rf"\b{verb}", x, re.I):
                    continue
                each = re.search(r"separation of duties|different (people|persons)|four[- ]eyes", x, re.I)
                if each or re.search(r"\b(refus|never|not|nobody|no one)\w*\b.*\b(creator|maker|same person|own|who (created|made|entered))\b", x, re.I):
                    wanted.append("start")
                    others = [o for o, y in d.bp["workflows"][key]["transitions"].items() if o != k and _verb(o) != verb and not y.get("comment") and first not in y["from"] and _before(d.bp["workflows"][key], o, k)]
                    wanted += [o for o in others if re.search(rf"\b{_verb(o)}\w*" if each else rf"\b{_verb(o)}\w*[eo]r\b", x, re.I)]
            wanted = [x for x in dict.fromkeys(wanted) if x != k]
            if (first not in t["from"] or set(t["roles"]) - set(makers)) and wanted != t.get("not_by", []):
                d.add(f"{d.label(n)}: {d.word(k)} is done by another person than {', '.join('the creation' if x == 'start' else d.word(x) for x in wanted)}",
                      lambda bp, key=key, k=k, wanted=wanted: bp["workflows"][key]["transitions"][k].update(not_by=wanted))
            coded = any(re.search(r"authenti\w+ code|\bpin\b|personal code|one[- ]time code", x, re.I) and (re.match(verb, x, re.I) or re.search(rf"\b(before|when|to|for)\s+{verb}", x, re.I)) for x, _ in d.about)
            if coded and not d.bp["entities"].get(n, {}).get("steps", {}).get(k, {}).get("code"):
                d.option(f"{d.label(n)}: {d.word(k)} asks for the personal code", n, "steps", {k: {"code": True}})


def _before(w: dict[str, Any], a: str, b: str) -> bool:
    """Does step a lead to the state in which step b is done?"""
    seen, todo = set(), [w["transitions"][a]["to"]]
    while todo:
        s = todo.pop()
        if s in w["transitions"][b]["from"]:
            return True
        if s not in seen:
            seen.add(s)
            todo += [t["to"] for t in w["transitions"].values() if s in t["from"] and not t.get("comment")]
    return False


def steps(d: Design) -> None:
    for w in list(d.bp["workflows"].values()):
        n, moves, first = w["entity"], w["transitions"], w["initial"]
        makers = set(d.tables[n].get("access", {}).get("create", []))
        actors = {tuple(sorted(t["roles"])) for t in moves.values()}
        if len(actors) < 2 or not any(set(t["roles"]) - makers for t in moves.values()):
            continue
        open_ = {first} | {t["to"] for t in moves.values() if t.get("comment") and any(t["to"] in o["from"] and set(o["roles"]) & makers for o in moves.values())}
        if closed := [s for s in w["states"] if s not in open_]:
            d.option(f"{d.label(n)}: nobody changes it after it was handed in, unless it comes back", n, "locked_states", closed)
        if d.says(r"separation of duties|by the (person who|creator)|same person|never approve"):
            for k, t in moves.items():
                if "start" in t.get("not_by", []):
                    d.add(f"{d.label(n)}: one role should not both create and decide ({d.word(k)})", lambda bp, n=n, k=k: bp.setdefault("rights", {}).setdefault("conflicts", []).append(
                        {"rights": [f"{n}:create", f"{n}:step:{k}"], "message": f"Creating and deciding belong to different people: {d.label(n)}, {d.word(k)}."[:200],
                         "message_ar": f"الإنشاء والقرار لشخصين مختلفين: {d.label(n, ar=True)}، {d.word(k, True)}."[:200]}))
    if any(s.get("code") for x in d.bp["entities"].values() for s in x.get("steps", {}).values()):
        d.setting("code_attempts", "Wrong codes until the code is locked", "الرموز الخاطئة قبل القفل", 3, 1, 10)
        d.setting("code_lock_minutes", "Minutes of the lock after wrong codes", "دقائق القفل بعد الرموز الخاطئة", 15, 1, 1440)
    d.setting("sign_in_attempts", "Wrong passwords until the account is locked", "كلمات المرور الخاطئة قبل قفل الحساب", 5, 1, 20)
    d.setting("sign_in_lock_minutes", "Minutes of the lock after wrong passwords", "دقائق القفل بعد كلمات المرور الخاطئة", 15, 1, 1440)


def _next(d: Design, n: str, state: str) -> list[str]:
    """Who has to act when a record is in this state."""
    return sorted({r for t in d.flow(n)["transitions"].values() if state in t["from"] and not FREE.search(t["to"]) for r in t["roles"]})


def messages(d: Design) -> None:
    for w in list(d.bp["workflows"].values()):
        n, have = w["entity"], {x["event"] for x in d.bp["notifications"]}
        makers = set(d.tables[n].get("access", {}).get("create", []))
        for k, t in w["transitions"].items():
            if f"{n}.{k}" in have or d.above(n):
                continue
            back = t.get("comment") or FREE.search(t["to"])
            roles = [] if back else [r for r in _next(d, n, t["to"]) if r not in t["roles"]]
            if not back and (not roles or set(roles) <= makers):
                continue
            state, state_ar = d.word(t["to"]).lower(), d.word(t["to"], True)
            text = {"text": f"{d.label(n)} {{number}}: {state}. {{comment}}" if t.get("comment") else f"{d.label(n)} {{number}}: {state}." + (" It waits for you." if roles else ""),
                    "text_ar": f"{d.label(n, ar=True)} {{number}}: {state_ar}." + (" {comment}" if t.get("comment") else " بانتظارك." if roles else "")}
            d.add(f"Message after {d.word(k).lower()} ({d.label(n)})", lambda bp, n=n, k=k, text=text, roles=roles: bp["notifications"].append(
                {"event": f"{n}.{k}", **text, **({"roles": roles} if roles else {"people": [{"creator": True}]})}))


def alerts(d: Design) -> None:
    if d.says(r"alert|warn|remind|expir"):
        for n in d.tables:
            for f, s in d.spec(n).items():
                if s["type"] != "date" or not EXPIRY.search(f) or len(d.bp["alerts"]) >= MAX_ALERTS:
                    continue
                days = d.setting("warning_days", "Warning before papers end, in days", "التنبيه قبل انتهاء الوثائق بالأيام", 30, 1, 365)
                who = d.tables[n].get("access", {}).get("update") or d.roles(ADMIN)
                good = _good(d, n)
                name = next(iter(d.bp["entities"].get(n, {}).get("title", [])), f)
                d.item(f"Warning before {d.label(n, f)} ({d.label(n)})", "alerts", {
                    "key": f"end_{n}_{f}"[:30], "label": f"{d.label(n)}: {d.label(n, f)}", "label_ar": f"{d.label(n, ar=True)}: {d.label(n, f, True)}", "entity": n, "roles": who,
                    "where": [{"field": f, "op": "<=", "now": {"setting": days}}, *([{"field": good[0], "op": "in", "value": good[1]}] if good and good[0] != "is_active" else [])],
                    "text": f"{d.label(n)} {{{name}}}: {d.label(n, f)} is {{{f}}}.", "text_ar": f"{d.label(n, ar=True)} {{{name}}}: {d.label(n, f, True)} هو {{{f}}}."})
    for n, (a, b) in roots(d).items():
        flow = d.flow(n)
        waiting = [s for s in flow["states"] if s != flow["initial"] and not FREE.search(s) and not LATE.search(s) and not flow["states"][s].get("final")]
        running = [s for s in flow["states"] if re.search(r"progress|under_?way|running|started", s)]
        if not d.says(r"delay|late\b|overdue"):
            continue
        minutes = d.setting("delay_minutes", "Late after minutes", "متأخر بعد دقائق", 10, 0, 600)
        for key, states, f, text, text_ar in (("late_start", waiting, a, "should have started at", "كان يجب أن تبدأ في"), ("late_end", running, b, "should have ended at", "كان يجب أن تنتهي في")):
            if states:
                who = sorted({r for s in states for r in _next(d, n, s)} | set(d.roles(re.compile("manager", re.I))))
                d.item(f"Alert: {d.label(n)} {text} its planned time", "alerts", {
                    "key": f"{key}_{n}"[:30], "label": f"{d.label(n)}: late", "label_ar": f"{d.label(n, ar=True)}: تأخير", "entity": n, "roles": who,
                    "where": [{"field": "sys_state", "op": "in", "value": states}, {"field": f, "op": "<", "now": {"setting": minutes, "before": True}}],
                    "text": f"{d.label(n)} {{number}} {text} {{{f}}}.", "text_ar": f"{d.label(n, ar=True)} {{number}} {text_ar} {{{f}}}."})


def reports(d: Design) -> None:
    def add(key: str, label: str, label_ar: str, n: str, **more: Any) -> None:
        if len(d.bp["reports"]) < MAX_REPORTS:
            readers = d.tables[n].get("access", {}).get("read", [])
            roles = more.pop("roles", None) or [r for r in d.roles(REPORTERS) if r in readers] or [r for r in readers if r != "*"] or d.roles(REPORTERS)
            d.item(f"Report: {label}", "reports", {"key": key[:30], "label": label, "label_ar": label_ar, "entity": n, "measure": "count", **({"roles": roles} if roles else {}), **more})
    timed = roots(d)
    for w in d.bp["workflows"].values():  # what waits for me
        n = w["entity"]
        when = {"period": timed[n][0]} if n in timed else {}
        for s in w["states"]:
            if who := _next(d, n, s):
                add(f"wait_{n[:10]}_{s}", f"{d.plural(n)}: {d.word(s)}", f"{d.plural(n, True)}: {d.word(s, True)}", n, where=[{"field": "sys_state", "op": "=", "value": s}], roles=who, dashboard=True, chart="figure", **when)
    for title in {m[1].strip().lower(): m[1] for m in re.finditer(r"^[\s\d.#*-]*([\w /]{2,40}?) dashboard\b", d.text, re.I | re.M)}.values():
        n = next(iter(named(title, d.bp)), None)
        if not n or any(x["key"] == f"board_{n}"[:30] for x in d.bp["dashboards"]):
            continue
        key = f"board_{n}"[:30]
        d.item(f"Dashboard: {d.plural(n)}", "dashboards", {"key": key, "label": f"{d.label(n)} dashboard", "label_ar": f"لوحة {d.plural(n, True)}", "roles": [r for r in d.roles(REPORTERS)]})
        here = {"on": key, "dashboard": True, **({"period": timed[n][0]} if n in timed else {})}
        add(f"all_{n}", f"{d.plural(n)}: all", f"{d.plural(n, True)}: الكل", n, chart="figure", **here)
        groups = (["sys_state"] if d.flow(n)["states"] else []) + [f for f, s in d.spec(n).items() if s["type"] == "reference" and d.is_list(s["to"]) or s.get("values")]
        for g in groups[:6]:
            name, name_ar = ("status", "الحالة") if g == "sys_state" else (d.label(n, g).lower(), d.label(n, g, True))
            add(f"{n[:12]}_by_{g}", f"{d.plural(n)} by {name}", f"{d.plural(n, True)} حسب {name_ar}", n, group_by=g, chart="bar", **here)
        if n in timed:
            add(f"{n[:18]}_per_month", f"{d.plural(n)} per month", f"{d.plural(n, True)} شهرياً", n, group_by=timed[n][0], by="month", chart="bar", **here)
        for f, s in d.spec(n).items():
            if s["type"] == "date" and EXPIRY.search(f):
                add(f"{n[:10]}_due_{f}", f"{d.plural(n)}: {d.label(n, f)} soon", f"{d.plural(n, True)}: {d.label(n, f, True)} قريباً", n, chart="figure",
                    where=[{"field": f, "op": "<=", "now": {"setting": "warning_days"}}] if "warning_days" in d.bp["settings"] else [{"field": f, "op": "<=", "now": {"add": 30}}], **here)
    for n in d.tables:  # registers
        if d.is_list(n) or d.above(n) and not d.flow(n)["states"]:
            continue
        columns = [f for f, s in d.spec(n).items() if d.bp["fields"].get(n, {}).get(f, {}).get("format") != "multiline"][:8]
        if not columns:
            continue
        add(f"list_{n}", f"{d.label(n)} register", f"سجل {d.plural(n, True)}", n, chart="list", columns=columns, sort=columns[0], **({"period": timed[n][0]} if n in timed else {}))
    for n, x in d.bp["entities"].items():
        if x.get("person_days"):
            add(f"days_{n}", f"{d.label(n)}: days of each person", f"{d.label(n, ar=True)}: أيام كل شخص", n, measure="person_days", chart="table", roles=d.tables[n].get("access", {}).get("read", []))
            if own := [r for r, s in x.get("scopes", {}).items() if s == "own"]:
                add(f"my_days_{n}", f"{d.label(n)}: my days", f"{d.label(n, ar=True)}: أيامي", n, measure="person_days", chart="table", dashboard=True, roles=own)
    for h in holders(d):
        add(f"use_{h['resource']}", f"Use of {d.plural(h['resource'])}", f"استخدام {d.plural(h['resource'], True)}", h["table"], group_by=h["field"], chart="table", every=[],
            period=f"{h['link']}.{h['from']}" if h["link"] else h["from"])
    if d.says(r"\bpdf\b") and "exports" not in d.bp:
        d.add("Lists and reports also as PDF", lambda bp: bp.update(exports=["pdf"]))
    if d.bp["dashboards"] and "report_filters" not in d.bp:
        lists = [n for n in d.tables if any(n in m for x, m in d.about if re.search(r"\bfilter", x, re.I))][:6]
        if lists:
            d.add("Filters above dashboards and reports", lambda bp: bp.update(report_filters=lists))


def files_and_copies(d: Design) -> None:
    for n in list(d.tables):
        if d.bp["entities"].get(n, {}).get("attachments") is None and not d.above(n) and not d.is_list(n) and any(n in m and re.search(r"attach|upload|\bdocuments?\b", x, re.I) for x, m in d.about):
            d.option(f"{d.label(n)}: documents can be attached", n, "attachments", True)
    for n, (a, _b) in roots(d).items():
        if any(re.search(r"\bcop(y|ies)\b", x, re.I) and n in m for x, m in d.about):
            lines = [x for x in d.tables if d.above(x) and d.spec(x)[d.above(x)]["to"] == n]
            d.option(f"{d.label(n)}: can be copied to another time", n, "copies", {"from": a, **({"lines": lines[:3]} if lines else {})})


def own_numbers(d: Design) -> None:
    """A reference per group with a format that people change, when the request asks for it."""
    line = next((x for x, _ in d.about if re.search(r"(reference|number).{0,80}(format|sequence).{0,60}\bper\b", x, re.I)), "")
    if not line:
        return
    after = re.split(r"\bper\b", line, flags=re.I)[-1]
    for n in roots(d):
        for f, s in d.spec(n).items():
            if s.get("required") and s["type"] == "reference" and d.bp["entities"].get(n, {}).get("number") and any(w in after.lower() for w in _tokens(s["to"])):
                def change(bp: dict[str, Any], n: str = n, f: str = f, to: str = s["to"]) -> None:
                    bp["data_model"]["entities"][to]["fields"].setdefault("reference_format", {}).update({"type": "text", "length": 30, "required": True, "default": f"{bp['entities'][n]['number']}-{{year}}-{{number}}"})
                    bp["fields"].setdefault(to, {})["reference_format"] = {"label": "Format of the reference", "label_ar": "صيغة المرجع", "help": "Letters, {year}, {month} and {number}; {number:4} has four digits.",
                                                                           "help_ar": "أحرف و {year} و {month} و {number}؛ تعني {number:4} أربع خانات."}
                    if sections := bp["screens"].get(to, {}).get("sections"):
                        sections[-1]["fields"].append("reference_format")
                    bp["entities"][n]["number_by"] = {"link": f, "format": "reference_format"}
                d.add(f"{d.label(n)}: the number follows a format of its {d.label(n, f)}", change)
                return


def assistant(d: Design) -> None:
    if not d.says(r"assistant|chat ?bot"):
        return
    use = holders(d)
    for n, (a, b) in roots(d).items():
        mine = [h for h in use if h["owner"] == n]
        flow = d.flow(n)
        if not mine or "assistant" in d.bp or not flow["states"]:
            continue
        spec, chosen = d.spec(n), {h["field"] for h in mine if not h["link"]}
        asked: list[dict[str, Any]] = []
        for f, s in spec.items():
            if f in chosen or blueprint._given(d.bp, n, f) or s.get("default") is not None or not s.get("required") or s["type"] not in ("reference", "integer"):
                continue
            side = {"after": ["from", "من"]} if re.search(r"origin|from|pickup", f) else {"after": ["to", "إلى", "الى"]} if re.search(r"dest|(^|_)to(_|$)|drop", f) else {}
            asked.append({"field": f, **side})
        asked += [{"field": a}, {"field": b}, *({"field": f, "offer": True} for f in chosen)]
        lines = [{"entity": h["table"], "field": h["field"], "offer": True, **({"set": first} if (first := {f: s["values"][0] for f, s in d.spec(h["table"]).items() if s.get("values") and s.get("required")}) else {})}
                 for h in mine if h["link"]]
        ready = next((k for k, t in flow["transitions"].items() if flow["initial"] in t["from"] and not FREE.search(t["to"])), None)
        people = sorted({r for t in flow["transitions"].values() for r in t["roles"]} | set(d.tables[n].get("access", {}).get("create", [])))
        for s in spec.values():  # a choice that a sentence does not name starts with its first value
            if s.get("values") and s.get("required") and s.get("default") is None:
                s["default"] = s["values"][0]
        d.add(f"Assistant: prepares a {d.label(n)} from a sentence, never decides", lambda bp, n=n: bp.update(assistant={
            "roles": people, "see": d.roles(ADMIN), "prepare": {"entity": n, "fields": asked, **({"ready": ready} if ready else {}), **({"lines": lines} if lines else {})}}))  # noqa: B023


def manual(d: Design) -> None:
    for n in d.tables:
        if d.above(n) or len(d.bp["manual"]) >= 90:
            continue
        who = [r for r in d.tables[n].get("access", {}).get("create", []) if r != "*"]
        name, many, name_ar, many_ar = d.label(n), d.plural(n), d.label(n, ar=True), d.plural(n, True)
        d.item(f"Manual: add {name}", "manual", {
            "key": f"add_{n}"[:30], "title": f"Add: {name}", "title_ar": f"إضافة: {name_ar}", "roles": who, "steps": [f"Open {many} in the menu and choose New.", "Fill in the fields. Fields with a star are needed.", "Choose Save. A field that is not right says why."],
            "steps_ar": [f"افتح {many_ar} من القائمة واختر جديد.", "املأ الحقول. الحقول ذات النجمة مطلوبة.", "اختر حفظ. الحقل غير الصحيح يوضح السبب."]})
        for k, t in d.flow(n)["transitions"].items():
            d.item(f"Manual: {d.word(k)} ({name})", "manual", {
                "key": f"{k}_{n}"[:30], "title": f"{d.word(k)}: {name}"[:120], "title_ar": f"{d.word(k, True)}: {name_ar}"[:120], "roles": t["roles"],
                "steps": [f"Open the record in {many}. Its state must be: {', '.join(d.word(s) for s in t['from'])}."[:400], f"Choose {d.word(k)}." + (" Write the reason." if t.get("comment") else ""),
                          f"The new state is: {d.word(t['to'])}."],
                "steps_ar": [f"افتح السجل في {many_ar}. يجب أن تكون حالته: {'، '.join(d.word(s, True) for s in t['from'])}."[:400], f"اختر {d.word(k, True)}." + (" اكتب السبب." if t.get("comment") else ""),
                             f"الحالة الجديدة: {d.word(t['to'], True)}."]})


def administration(d: Design) -> None:
    admins = d.roles(ADMIN)
    if admins and "defects" not in d.bp and d.says(r"\bdefects?\b|application error"):
        d.add("Errors of the application become defects with a number", lambda bp: bp.update(defects={"see": admins, "work": admins}))
    if admins and d.bp["settings"] and "settings_access" not in d.bp:
        d.add("Administrators change the settings", lambda bp: bp.update(settings_access={"read": admins, "change": admins, "confirm": admins}))


PAPERS = re.compile(r"licen[cs]e|permit|medical|certificate|qualification|inspection|insurance|document")
ABSENT = re.compile(r"leave|sick|block|absence|vacation|training|_stop$|closure|work_order|repair")


def stated_use(d: Design) -> None:
    """For a design that the documents describe table by table. The nurse and the car of a visit (visit_nurse, visit_car) are not used
    twice at one time, are in a state in which they may be used, have valid papers and are not absent. Other tables that name a nurse
    are no use of the nurse, so nothing is added there."""
    for owner in d.tables:
        when = booked_period(d, owner)
        if not when or not d.flow(owner)["states"] or d.above(owner):
            continue
        flow, steps = d.flow(owner), _before_start(d, owner)
        for r in d.tables:
            n = f"{owner}_{r}"
            f = next(iter(d.refs(n, r)), "") if n in d.tables else ""
            link = d.above(n) if f else ""
            if not link or d.spec(n)[link]["to"] != owner or d.is_list(r):
                continue
            what, what_ar = d.label(r), d.label(r, ar=True)
            gap = d.setting(f"{r}_gap"[:30], f"Minutes between two uses: {what}", f"الدقائق بين استخدامين: {what_ar}", 0, 0, 2880)
            d.option(f"{what}: never used twice at the same time ({d.label(n)})", n, "bookings", [{
                "resource": f, "from": when[0], "to": when[1], "gap_setting": gap, "period_of": link, "draft_states": [flow["initial"]],
                **({"free_states": free} if (free := [s for s in flow["states"] if FREE.search(s) or s == "deleted"]) else {})}])
            at = {"above_steps": steps, "above": link} if steps else {}

            def check(key: str, note: str, more: dict[str, Any], text: str, text_ar: str) -> None:
                d.option(f"{d.label(n)}: {note}", n, "checks", [{"key": key[:30], **more, **at, "message": text, "message_ar": text_ar}])  # noqa: B023
            if good := [s for s in d.flow(r)["states"] if GOOD.match(s)]:
                check(f"{r}_usable", f"only a {what} that may be used ({', '.join(good)})", {"table": r, "match": {"id": f}, "where": [{"field": "sys_state", "op": "in", "value": good}]},
                      f"{what} {{{f}}} may not be used at present.", f"{what_ar} {{{f}}} غير متاح للاستخدام حالياً.")
            start, end = f"{link}.{when[0]}", f"{link}.{when[1]}"
            for c in d.tables:
                mine = next(iter(d.refs(c, r)), "")
                if not mine or c == n or d.spec(c).get(owner):
                    continue
                name, name_ar, spec = d.label(c), d.label(c, ar=True), d.spec(c)
                until = next((x for x, s in spec.items() if s["type"] == "date" and (EXPIRY.search(x) or x == "valid_until")), "")
                if ABSENT.search(c):
                    pair = next((x for x in periods(spec) if not re.search("actual|real|expected", x[0])), None) or next(((a, b) for a in spec for b in spec if a == "start_at" and b == "return_at"), None)
                    if not pair:
                        continue
                    states = list(d.flow(c)["states"])
                    counts = [s for s in states if re.search("approved|in_force|active", s)] or [s for s in states if not FREE.search(s) and not re.search(r"^(refus|clos|ended|done|releas)", s)]
                    check(f"{r}_{c.removeprefix(f'{r}_')}", f"not during a {name}", {"table": c, "match": {mine: f}, "valid_from": pair[0], "valid_to": pair[1], "from": end, "to": start, "at_most": 0,
                                                                                    **({"where": [{"field": "sys_state", "op": "in", "value": counts}]} if counts else {})},
                          f"{what} {{{f}}} is not available: {name}.", f"{what_ar} {{{f}}} غير متاح: {name_ar}.")
                elif until and PAPERS.search(c):
                    # A certificate for a kind of work must be the one that the visit needs.
                    fits = [{"field": x, "op": "=", "path": f"{link}.{y}"} for x, s in spec.items() for y, z in d.spec(owner).items()
                            if s["type"] == z["type"] == "reference" and s["to"] == z["to"] and s["to"] != r and s.get("required") and z.get("required")]
                    check(f"{c}_valid", f"the {what} needs a valid {name}{' that fits' if fits else ''}", {"table": c, "match": {mine: f}, "valid_to": until, "from": start, "to": end, **({"where": fits} if fits else {})},
                          f"{what} {{{f}}} has no valid {name} for this time.", f"لا يوجد لـ{what_ar} {{{f}}} {name_ar} صالح لهذا الوقت.")


STATED = (names_and_forms, times_in_order, stated_use, steps, messages, alerts, reports, files_and_copies, assistant, manual, administration)
PATTERNS = (papers, names_and_forms, times_in_order, lines_in_time, decisions, bookings, days_of_people, fitness, keepers, data_limits, steps, own_numbers, messages, alerts, reports, files_and_copies, assistant, manual, administration)


def complete(bp: dict[str, Any], text: str, lists: set[str] | None = None, stated: bool = False) -> tuple[dict[str, Any], list[str], list[str]]:
    """(the blueprint with everything that could be added, what was added, what did not fit and why). The given one stays as it is.
    ``stated``: the documents describe the tables themselves, so only what follows surely from them is added."""
    if blueprint.problems(bp):
        return bp, [], []
    d = Design(bp, text, lists)
    for pattern in STATED if stated else PATTERNS:
        pattern(d)
    if stated:
        from . import safety_checks
        safety_checks.add(d)
    for part in ("entities", "fields", "screens", "settings", "workflows", "business_rules", "reports", "alerts", "notifications", "dashboards", "manual"):
        if not d.bp[part]:
            del d.bp[part]
    return d.bp, d.notes, d.left_out
