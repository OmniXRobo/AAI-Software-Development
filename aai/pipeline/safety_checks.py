"""Checks without which a record with a planned time, such as a trip or a tour, could start with a person or a thing that is not safe.

``expert_design`` gives each use of a person or a thing (trip_driver, tour_boat) its first checks: in service, valid papers, not absent.
What follows here looks one step further, and only at tables and fields that the documents describe: the kind of licence that the
vehicle needs, experience, qualification and courses for the route, hours and rest, open defects, equipment, limits of use, closures,
the sign-in and the inspection. Each addition has a key. What is there already, or what a person rejected, is not added (again), so
the same function completes a new design and one that is in use."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from ..engineering import blueprint
from .expert_design import ABSENT, EXPIRY, FREE, LATE, PAPERS, Design, booked_period, periods

KEY = "AS-SAFE-"
MOVING = re.compile(r"(^|_)(started|transit|under_?way|on_the_way|en_route|moving)$|^(in_progress|running)$")
HALT = re.compile(r"interrupt|break|pause|hold|station|signed_out|stopped|arriv")
RESUMES = re.compile(r"interrupt|hold|pause|stopped")
BACK = re.compile(r"^(take_?back|undo|return|revert|withdraw|cancel)")
FAILED = ["Failed", "FAILED", "failed", "Fail", "FAIL", "Not passed", "NOT_PASSED", "Unfit", "UNFIT", "unfit", "Not fit", "NOT_FIT", "Refused", "REFUSED", "Not good", "NOT_GOOD"]
RESULT = re.compile(r"(^|_)(result|outcome)$")
DUTY = re.compile(r"(^|_)(duty|shift|roster)$")
DEFECT = re.compile(r"(^|_)(defect|fault|damage)$")
EQUIPMENT = re.compile(r"(^|_)equipment$")
RESTRICTION = re.compile(r"(^|_)(restriction|limit)$")
SERIOUS = re.compile(r"safety|danger|serious|critical|major|severe")
INSPECTION = re.compile(r"inspection$")
CLOSURE = re.compile(r"(^|_)(closure|weather_warning|suspension)$")
NO_MORE = re.compile(r"reject|refus|cancel|withdraw|declin|void|missed|deleted")


def steps_to_start(d: Design, n: str) -> list[str]:
    """The steps at which everything must be right: those that bring a record to its start, the start, and going on after an
    interruption. Never a step that stops or ends something: a driver who falls ill must be able to interrupt the trip."""
    flow, out = d.flow(n), []
    for k, t in flow["transitions"].items():
        if BACK.search(k) or FREE.search(t["to"]) or any(FREE.search(s) for s in t["from"]):
            continue
        if t["from"] and all(RESUMES.search(x) for x in t["from"]) and HALT.search(t["to"]) and any(t["to"] in o["from"] and MOVING.search(o["to"]) for o in flow["transitions"].values()):
            out.append(k)  # back to a stop, from which it goes on
        elif MOVING.search(t["to"]):
            if not any(MOVING.search(s) for s in t["from"]) and all(not HALT.search(s) or RESUMES.search(s) for s in t["from"]):
                out.append(k)
        elif not LATE.search(t["to"]) and not HALT.search(t["to"]) and t["to"] != flow["initial"] and not any(MOVING.search(s) or HALT.search(s) for s in t["from"]) and (
                not t.get("comment") or re.search("approv|releas|confirm", t["to"])):
            out.append(k)
    return out


def moving(d: Design, n: str) -> list[str]:
    """The steps after which a record is on its way."""
    return [k for k in steps_to_start(d, n) if (to := d.flow(n)["transitions"][k]["to"]) and (MOVING.search(to) or HALT.search(to))]


class Safety:
    def __init__(self, d: Design, rejected: set[str]) -> None:
        self.d, self.rejected = d, rejected
        self.made: list[tuple[str, str, str]] = []  # key of the assumption, entity, what was added

    def new(self, key: str, n: str, note: str, change: Callable[[dict[str, Any]], None]) -> bool:
        name = f"{KEY}{key}"[:60]
        if name in self.rejected or not self.d.add(note, change):
            return False
        self.made.append((name, n, note))
        return True

    def has(self, n: str, part: str, key: str) -> bool:
        return any(c["key"] == key for c in self.d.bp["entities"].get(n, {}).get(part, []))

    def item(self, n: str, part: str, value: dict[str, Any], note: str) -> None:
        value["key"] = value["key"][:30].rstrip("_")
        if not self.has(n, part, value["key"]):
            self.new(f"{n}-{value['key']}", n, f"{self.d.label(n)}: {note}", lambda bp: bp["entities"].setdefault(n, {}).setdefault(part, []).append(value))

    def check(self, n: str, key: str, note: str, text: str, text_ar: str, **more: Any) -> None:
        if self.room(n):
            self.item(n, "checks", {"key": key, **more, "message": text, "message_ar": text_ar}, note)

    def room(self, n: str) -> bool:
        return len(self.d.bp["entities"].get(n, {}).get("checks", [])) < 60

    def narrow(self, n: str, check: str, key: str, where: list[dict[str, Any]], note: str) -> None:
        """One more condition for a check that is there."""
        mine = next((c for c in self.d.bp["entities"].get(n, {}).get("checks", []) if c["key"] == check[:30]), None)
        if mine is None or all(w in mine.get("where", []) for w in where):
            return

        def change(bp: dict[str, Any]) -> None:
            c = next(c for c in bp["entities"][n]["checks"] if c["key"] == check[:30])
            c["where"] = [*c.get("where", []), *(w for w in where if w not in c.get("where", []))]
        self.new(f"{n}-{key}", n, f"{self.d.label(n)}: {note}", change)

    def setting(self, key: str, label: str, label_ar: str, default: int, low: int, high: int) -> str:
        return self.d.setting(key[:30], label, label_ar, default, low, high)


# --- reading the tables -------------------------------------------------------------------------------------------------------
def passed(d: Design, c: str) -> list[dict[str, Any]]:
    """A paper or a training with a result counts only when the result is not a bad one."""
    out: list[dict[str, Any]] = []
    for f, s in d.spec(c).items():
        if not RESULT.search(f) or not s.get("required"):
            continue
        if s["type"] == "reference":
            if name := next((x for x in ("name_en", "name", "title", "code") if d.spec(s["to"]).get(x, {}).get("type") == "text"), ""):
                out.append({"of": f, "field": name, "op": "in", "value": FAILED, "none": True})
        elif s["type"] == "text" and s.get("values") and (good := [v for v in s["values"] if v not in FAILED]) and len(good) < len(s["values"]):
            out.append({"field": f, "op": "in", "value": good})
    return out


def _required_ref(d: Design, c: str, to: str) -> str:
    return next((f for f in d.refs(c, to) if d.spec(c)[f].get("required")), "")


def _last_day(d: Design, c: str) -> str:
    return next((x for x, s in d.spec(c).items() if s["type"] == "date" and (EXPIRY.search(x) or x == "valid_until")), "")


def _uses(d: Design) -> list[tuple[str, tuple[str, str], str, str, str, str]]:
    """(the record with the planned time, its time, the table of the use, the link up, the person or thing, the field that names it)"""
    out = []
    for owner in d.tables:
        when = booked_period(d, owner)
        if not when or not d.flow(owner)["states"] or d.above(owner):
            continue
        for r in d.tables:
            n = f"{owner}_{r}"
            f = next(iter(d.refs(n, r)), "") if n in d.tables else ""
            link = d.above(n) if f else ""
            papers = any((x := d.above(c)) and d.spec(c)[x]["to"] == r for c in d.tables)  # what has papers of its own is no mere list
            if link and d.spec(n)[link]["to"] == owner and (papers or not d.is_list(r)):
                out.append((owner, when, n, link, r, f))
    return out


def _replaced(s: Safety, owner: str, n: str, r: str) -> None:
    """A driver falls ill after the approval, or a bus breaks down on the way: whoever runs the record may put another one in its place."""
    d = s.d
    entity, flow = d.bp["entities"].get(n, {}), d.flow(owner)["transitions"]
    locked = d.bp["entities"].get(owner, {}).get("locked_states", [])
    go = moving(d, owner)
    if entity.get("replaced_in") or not locked or not go:
        return
    back = {x for k, t in flow.items() if BACK.search(k) and not FREE.search(t["to"]) for x in t["from"]}  # the sign-in is taken back first
    near = [x for k in go for x in flow[k]["from"]]
    states = [x for x in near if x not in back] + [x for t in flow.values() if t["to"] in near and t["to"] in back for x in t["from"] if not MOVING.search(x)]
    states = [x for x in dict.fromkeys(states) if x in locked and not FREE.search(x)]
    may = d.tables[n].get("access", {}).get("update", [])
    who = [x for x in may if any(x in flow[k]["roles"] for k in go)]
    who = [x for x in who if r not in x] or who  # a driver does not choose the next driver when somebody else can
    if states and who:
        s.new(f"{n}-replaced", n, f"{d.label(n)}: {', '.join(who)} may replace it also in the states {', '.join(d.word(x) for x in states)}, with all checks",
              lambda bp: bp["entities"].setdefault(n, {}).update(replaced_in={"states": states, "roles": who}))


# --- the checks ---------------------------------------------------------------------------------------------------------------
def _right_steps(s: Safety, owner: str, n: str) -> None:
    """Up to 2.6.11 the checks ran at steps such as an interruption, and not at the start."""
    d, want = s.d, steps_to_start(s.d, owner)
    flow = d.flow(owner)["transitions"]
    wrong = {k for k, t in flow.items() if BACK.search(k) or HALT.search(t["to"]) or any(MOVING.search(x) or HALT.search(x) and not RESUMES.search(x) for x in t["from"])} - set(want)
    mine = [c["key"] for c in d.bp["entities"].get(n, {}).get("checks", []) if c.get("above") == owner and set(c.get("above_steps", [])) & wrong]
    if not mine or not want:
        return

    def change(bp: dict[str, Any]) -> None:
        for c in bp["entities"][n]["checks"]:
            if c["key"] in mine:
                c["above_steps"] = [*(k for k in c["above_steps"] if k not in wrong), *(k for k in want if k not in c["above_steps"])]
    s.new(f"{n}-steps", n, f"{d.label(n)}: the checks run at every step until the start and before going on ({', '.join(d.word(k) for k in want)}), and never stop an interruption or the end", change)


def _papers(s: Safety, owner: str, n: str, link: str, r: str) -> None:
    d = s.d
    for c in d.tables:
        mine = _required_ref(d, c, r)
        if not mine or c == n or not PAPERS.search(c) or ABSENT.search(c):
            continue
        name = f"{c}_valid"
        for x, spec in d.spec(c).items():
            if spec["type"] != "reference" or not spec.get("required") or spec["to"] in (r, owner):
                continue
            for y, z in d.spec(owner).items():
                if z["type"] == "reference" and z["to"] not in (r, owner):
                    for a in d.refs(z["to"], spec["to"]):
                        if re.search("requir|need", a):
                            s.narrow(n, name, f"{c}-kind", [{"field": x, "op": "=", "path": f"{link}.{y}.{a}"}],
                                     f"the {d.label(c)} must be of the kind that the {d.label(z['to'])} needs ({d.label(z['to'], a)})")
        if good := passed(d, c):
            s.narrow(n, name, f"{c}-result", good, f"a {d.label(c)} with a bad result does not count")
        if (w := d.flow(c))["states"] and (proven := [x for x in w["states"] if re.fullmatch("verified|approved|confirmed|valid", x)]):
            s.narrow(n, name, f"{c}-state", [{"field": "sys_state", "op": "in", "value": proven}], f"only a {d.label(c)} that was checked counts ({', '.join(proven)})")


def _skills(s: Safety, owner: str, when: tuple[str, str], n: str, link: str, r: str, f: str, at: dict[str, Any]) -> None:
    d = s.d
    what, what_ar, start, end = d.label(r), d.label(r, ar=True), f"{link}.{when[0]}", f"{link}.{when[1]}"
    for y, z in d.spec(owner).items():
        if z["type"] != "reference" or z["to"] in (r, owner):
            continue
        kind, kind_ar = d.label(z["to"]), d.label(z["to"], ar=True)
        for m, spec in d.spec(z["to"]).items():
            if spec["type"] == "integer" and "experience" in m and (unit := next((u for u in ("months", "days") if u in m), "")):
                near = set(z["to"].split("_"))
                since = sorted((x for x, v in d.spec(r).items() if v["type"] == "date" and re.search(r"driv|practi[cs]e|experience|qualified|licensed", x) and re.search(r"start|since|from", x)),
                               key=lambda x: (-len(near & set(x.split("_"))), not d.spec(r)[x].get("required")))
                if since:
                    s.check(n, f"{r}_experience", f"the {what} has the experience that the {kind} needs ({d.label(z['to'], m)}, counted from {d.label(r, since[0])} to the day of the start)",
                            f"{what} {{{f}}} has too little experience for {kind} {{{link}.{y}}}: {{{link}.{y}.{m}}} {unit} are needed.", f"خبرة {what_ar} {{{f}}} غير كافية لـ{kind_ar} {{{link}.{y}}}.",
                            table=r, match={"id": f}, when=[{"field": f"{link}.{y}.{m}", "op": ">", "value": 0}],
                            where=[{"field": since[0], "op": "<=", "path": start, "plus": {"path": f"{link}.{y}.{m}", "unit": unit, "before": True}}], **at)
            if spec["type"] == "boolean" and "qualification" in m and "requir" in m:
                for c in d.tables:
                    mine, there = _required_ref(d, c, r), _required_ref(d, c, z["to"])
                    if mine and there and "qualification" in c:
                        last = _last_day(d, c)
                        s.check(n, f"{c}_held", f"where the {kind} asks for it, the {what} needs a {d.label(c)} for it", f"{what} {{{f}}} is not qualified for {kind} {{{link}.{y}}}.",
                                f"{what_ar} {{{f}}} غير مؤهل لـ{kind_ar} {{{link}.{y}}}.", table=c, match={mine: f, there: f"{link}.{y}"}, when=[{"field": f"{link}.{y}.{m}", "op": "=", "value": True}],
                                **({"valid_to": last, "from": start, "to": end} if last else {}), **at)
        for j in d.tables:  # the courses of a route: a table that only joins the two
            up = _required_ref(d, j, z["to"])
            for k, spec in d.spec(j).items():
                if not up or k == up or spec["type"] != "reference" or not re.search("course|training|certificate", spec["to"]) or len([x for x in d.spec(j).values() if x["type"] == "reference"]) != 2:
                    continue
                for c in d.tables:
                    mine, there, last = _required_ref(d, c, r), _required_ref(d, c, spec["to"]), _last_day(d, c)
                    if not mine or not there or not last or periods(d.spec(c)):
                        continue
                    held = [{"field": mine, "op": "=", "path": f}, *passed(d, c)]
                    lacks = [{"of": k, "via": f"{c}.{there}", "all": [*held, {"field": last, "op": ">=", "path": end}], "none": True},
                             {"of": k, "via": f"{c}.{there}", "all": [*held, {"field": last, "op": "is_empty"}], "none": True}]
                    s.check(n, f"{c}_for_{z['to']}", f"the {what} has passed every {d.label(spec['to'])} that the {kind} asks for ({d.label(j)}), and each is still valid at the end",
                            f"{what} {{{f}}} lacks a {d.label(spec['to'])} that {kind} {{{link}.{y}}} needs, or it has ended.", f"ينقص {what_ar} {{{f}}} تدريب مطلوب لـ{kind_ar} {{{link}.{y}}} أو انتهت صلاحيته.",
                            table=j, match={up: f"{link}.{y}"}, where=lacks, at_most=0, **at)


def _hours(s: Safety, owner: str, when: tuple[str, str], n: str, link: str, r: str, f: str, steps: list[str], at: dict[str, Any]) -> None:
    d = s.d
    what, what_ar = d.label(r), d.label(r, ar=True)
    free = [x for x in d.flow(owner)["states"] if NO_MORE.search(x)]
    duties = [(c, mine, p) for c in d.tables if DUTY.search(c) and c != n and (mine := _required_ref(d, c, r)) and not d.refs(c, owner) and (p := booked_period(d, c))]
    if d.says(r"(working|driving|duty|work) (hours|times?)\b|(work|drive)s? longer than") and (duties or re.search("driver|pilot|captain|operator", r)):
        drive = s.setting(f"{r}_most_in_24_hours", f"{what}: most minutes on a {d.label(owner)} in any 24 hours", f"{what_ar}: أقصى دقائق خلال 24 ساعة", 540, 1, 1440)
        s.item(n, "hours", {"key": "in_24_hours", "resource": f, "period_of": link, "from": when[0], "to": when[1], "minutes": 1440, "setting": drive, "free_states": free, "steps": steps,
                            "message": f"{what} {{{f}}} would work {{worked}} hours in 24 hours on a {d.label(owner)}. The limit is {{limit}}.", "message_ar": f"{what_ar} {{{f}}}: {{worked}} ساعة خلال 24 ساعة، والحد {{limit}}."},
               f"the {what} never has more than 9 hours on a {d.label(owner)} in any 24 hours (an administrator can change the number)")
        for c, mine, (a, b) in duties:
            off = [x for x in d.flow(c)["states"] if NO_MORE.search(x)]
            real = {k: x for k, x in (("real_from", next((x for x in d.spec(c) if x == a.replace("planned", "actual") and x != a), "")), ("real_to", next((x for x in d.spec(c) if x == b.replace("planned", "actual") and x != b), ""))) if x}
            pause = next((x for x, v in d.spec(c).items() if v["type"] == "integer" and re.search("break|pause", x) and "min" in x), "")
            for key, days, default, low, name in (("in_a_day", 1, 600, 1, "a day"), ("in_21_days", 21, 8640, 1, "21 days")):
                most = s.setting(f"{r}_most_{key}", f"{what}: most working minutes in {name}", f"{what_ar}: أقصى دقائق العمل في {days} يوم", default, low, 1440 * days)
                s.item(c, "hours", {"key": key, "resource": mine, "from": a, "to": b, **real, **({"less": pause} if pause else {}), "days": days, "setting": most, "free_states": off,
                                    "message": f"{what} {{{mine}}} would work {{worked}} hours in {name}. The limit is {{limit}}.", "message_ar": f"{what_ar} {{{mine}}}: {{worked}} ساعة عمل في {days} يوم، والحد {{limit}}."},
                       f"never more than {default // 60} working hours in {name}, without the breaks (an administrator can change the number)")
    if not d.says(r"\brest\b|\brested\b|\btired\b"):
        return
    for c, mine, (a, b) in duties:
        rest = s.setting(f"{r}_least_rest", f"{what}: least rest between two duties, in minutes", f"{what_ar}: أقل راحة بين مناوبتين بالدقائق", 660, 0, 2880)
        counts = [x for x in d.flow(c)["states"] if not NO_MORE.search(x)]
        real_end = next((x for x in d.spec(c) if x == b.replace("planned", "actual") and x != b), "")
        name, state = d.label(c), [{"field": "sys_state", "op": "in", "value": counts}] if counts else []
        planned, really = [{"field": real_end, "op": "is_empty"}] if real_end else [], real_end
        later, sooner = {"plus": {"setting": rest}}, {"plus": {"setting": rest, "before": True}}
        text, text_ar = f"{what} {{{mine}}} has too little rest between two duties.", f"راحة {what_ar} {{{mine}}} بين مناوبتين غير كافية."
        own = {"table": c, "match": {mine: mine}, "others": True, "at_most": 0, "changed": [mine, a, b]}  # what really happened is always written down
        if alive := counts:
            own["when"] = [{"field": "sys_state", "op": "in", "value": alive}]
        note = "the rest between two duties is never shorter than 11 hours. The documents may name no number: an administrator can change it"
        s.check(c, "rest", f"{note}", text, text_ar, **own, where=[{"field": a, "op": "<", "path": b, **later}, {"field": b, "op": ">", "path": a, **sooner}, *planned, *state])
        if really:
            s.check(c, "rest_after_a_late_end", "when a duty ended later than planned, the rest counts from the real end", text, text_ar, **own,
                    where=[{"field": a, "op": "<", "path": a}, {"field": really, "op": ">", "path": a, **sooner}, *state])
        text, text_ar = f"{what} {{{f}}} has too little rest between this {d.label(owner)} and another {name}.", f"راحة {what_ar} {{{f}}} غير كافية بين هذه المهمة ومناوبة أخرى."
        start, end = f"{link}.{when[0]}", f"{link}.{when[1]}"
        one = {"table": c, "match": {mine: f}, "at_most": 0, **at}
        s.check(n, f"{c}_before", f"enough rest after the {name} before this {d.label(owner)}", text, text_ar, **one, where=[{"field": b, "op": "<", "path": end}, {"field": b, "op": ">", "path": start, **sooner}, *planned, *state])
        if really:
            s.check(n, f"{c}_late_end", f"enough rest after a {name} that ended late", text, text_ar, **one, where=[{"field": b, "op": "<", "path": end}, {"field": really, "op": ">", "path": start, **sooner}, *state])
        s.check(n, f"{c}_after", f"enough rest after this {d.label(owner)} before the next {name}", text, text_ar, **one, where=[{"field": a, "op": ">", "path": start}, {"field": a, "op": "<", "path": end, **later}, *state])


def _things(s: Safety, owner: str, when: tuple[str, str], n: str, link: str, r: str, f: str, at: dict[str, Any]) -> None:
    d = s.d
    what, what_ar, start, end = d.label(r), d.label(r, ar=True), f"{link}.{when[0]}", f"{link}.{when[1]}"
    for c in d.tables:
        mine = next(iter(d.refs(c, r)), "")
        if not mine or c == n or d.spec(c).get(owner):
            continue
        flow, name, name_ar, spec = d.flow(c), d.label(c), d.label(c, ar=True), d.spec(c)
        states = list(flow["states"])
        one = {"table": c, "match": {mine: f}, "at_most": 0, **at}
        if DEFECT.search(c) and states:
            if bad := [x for x in states if x == flow["initial"] or SERIOUS.search(x)]:
                s.check(n, f"{c}_open", f"no {what} with a {name} that is dangerous or that nobody has judged yet ({', '.join(d.word(x) for x in bad)})", f"{what} {{{f}}} has an open {name}.", f"{what_ar} {{{f}}}: {name_ar} غير مغلق.",
                        **one, where=[{"field": "sys_state", "op": "in", "value": bad}])
            small = [x for x in states if re.search("minor|small|low", x)]
            due = next((x for x, v in spec.items() if v["type"] == "date" and re.search("due|repair_by|until", x)), "")
            if small and due:
                s.check(n, f"{c}_due", f"a small {name} must be repaired by its day ({d.label(c, due)})", f"{what} {{{f}}} has a {name} whose last day for the repair is over by then.", f"{what_ar} {{{f}}}: انتهى موعد إصلاح {name_ar}.",
                        **one, where=[{"field": "sys_state", "op": "in", "value": small}, {"field": due, "op": "<", "path": end}])
        elif EQUIPMENT.search(c):
            if gone := [x for x in states if re.search("missing|absent|lost|broken", x)]:
                s.check(n, f"{c}_missing", f"no {what} whose {name} is missing", f"{what} {{{f}}}: {name} is missing.", f"{what_ar} {{{f}}}: {name_ar} مفقود.", **one, where=[{"field": "sys_state", "op": "in", "value": gone}])
            if last := _last_day(d, c):
                s.check(n, f"{c}_expired", f"no {what} whose {name} expires before the end", f"{what} {{{f}}}: {name} expires before the end.", f"{what_ar} {{{f}}}: تنتهي صلاحية {name_ar} قبل النهاية.",
                        **one, where=[{"field": last, "op": "<", "path": end}])
        elif RESTRICTION.search(c) and (pair := next(iter(periods(spec)), None) or next(((a, b) for a in spec for b in spec if a == "start_at" and b == "end_at"), None)):
            yes = next((x for x, v in d.spec(n).items() if v["type"] == "boolean" and re.search("warning.*accept|accept.*warning|limit.*accept", x)), "")
            if yes:
                live = [x for x in states if re.search("force|active", x)]
                s.check(n, f"{c}_seen", f"a {what} with a {name} only after somebody has looked at it and ticked {d.label(n, yes)}", f"{what} {{{f}}} has a {name} in force. Compare it with this {d.label(owner)} and tick {d.label(n, yes)}.",
                        f"{what_ar} {{{f}}}: {name_ar} سارٍ. قارنه ثم أكد الموافقة.", **one, when=[{"field": yes, "op": "=", "value": False}], valid_from=pair[0], valid_to=pair[1], **{"from": end, "to": start},
                        **({"where": [{"field": "sys_state", "op": "in", "value": live}]} if live else {}))
        elif re.search("work_order|repair", c) and states and (pair := next((p for p in periods(spec) if "plan" in p[0]), None)):
            work = [x for x in states if re.search("progress|running|started|under_repair", x)]
            work += [t["to"] for t in flow["transitions"].values() if set(t["from"]) & set(work) and t["to"] not in work and any(t["to"] in o["from"] for o in flow["transitions"].values()) and not NO_MORE.search(t["to"])]
            if work:
                s.check(n, f"{c}_not_ready", f"work on a {what} that takes longer than planned keeps it until it is released ({', '.join(d.word(x) for x in work)})", f"{what} {{{f}}} is still in the {name}.", f"{what_ar} {{{f}}} ما زال قيد {name_ar}.",
                        **one, where=[{"field": "sys_state", "op": "in", "value": work}, {"field": pair[1], "op": "<", "now": {}}])


def _places(s: Safety, owner: str, when: tuple[str, str], steps: list[str]) -> None:
    """The record itself: its route is not closed, and a long one has a break."""
    d = s.d
    for y, z in d.spec(owner).items():
        if z["type"] != "reference" or z["to"] == owner:
            continue
        for c in d.tables:
            mine = _required_ref(d, c, z["to"])
            pair = next(iter(periods(d.spec(c))), None) if mine and CLOSURE.search(c) else None
            if pair:
                live = [x for x in d.flow(c)["states"] if re.search("force|active|approved", x)]
                s.check(owner, f"{c}_none", f"none on a {d.label(z['to'])} that is closed in this time ({d.label(c)}), and none starts there", f"{d.label(z['to'])} {{{y}}} is closed in this time.", f"{d.label(z['to'], ar=True)} {{{y}}} مغلق في هذا الوقت.",
                        table=c, match={mine: y}, valid_from=pair[0], valid_to=pair[1], **{"from": when[1], "to": when[0]}, at_most=0, steps=steps, **({"where": [{"field": "sys_state", "op": "in", "value": live}]} if live else {}))
    rests = next(((c, m) for c in d.tables if re.search("_(break|rest)$", c) and (up := d.above(c)) and d.spec(c)[up]["to"] == owner for m, v in d.spec(c).items() if v["type"] == "integer" and "min" in m and v.get("required")), None)
    if rests and steps and d.says(r"\bbreaks?\b|\brests?\b"):
        c, m = rests
        after = s.setting(f"{owner}_break_after", f"{d.label(owner)}: a break is needed after minutes", f"{d.label(owner, ar=True)}: استراحة مطلوبة بعد دقائق", 300, 1, 1440)
        least = s.setting(f"{owner}_break_minutes", f"{d.label(owner)}: least minutes of this break", f"{d.label(owner, ar=True)}: أقل مدة للاستراحة بالدقائق", 60, 1, 1440)
        missed = [x for x in d.flow(c)["states"] if not NO_MORE.search(x)]
        s.check(owner, f"{c}_planned", f"a {d.label(owner)} of more than 5 hours needs a {d.label(c)} of at least 60 minutes (an administrator can change both)", f"This {d.label(owner)} is long and needs a {d.label(c)}.", "هذه المهمة طويلة وتحتاج إلى استراحة.",
                table=c, match={d.above(c): "id"}, when=[{"field": when[1], "op": ">", "path": when[0], "plus": {"setting": after}}], where=[{"field": m, "op": ">=", "setting": least},
                *([{"field": "sys_state", "op": "in", "value": missed}] if missed else [])], only_steps=True, steps=steps)


def _sign_in(s: Safety, owner: str, n: str, link: str, r: str, f: str) -> None:
    """Who signs in names the thing that stands there, and ticks that everything is right."""
    d = s.d
    for c in d.tables:
        up = _required_ref(d, c, owner)
        if not up or c == n or not re.search("sign_?in|check_?in|hand_?over|confirmation", c):
            continue
        there = next((x for x in d.refs(c, r) if re.search("confirm|present|actual", x)), "")
        if there:
            s.check(c, f"{r}_is_right", f"the {d.label(r)} that is confirmed must be the one of the {d.label(owner)}", f"{d.label(r)} {{{there}}} does not belong to this {d.label(owner)}.", f"{d.label(r, ar=True)} {{{there}}} لا يخص هذه المهمة.",
                    table=n, match={d.above(n): up, f: there})
        ticks = [x for x, v in d.spec(c).items() if v["type"] == "boolean" and re.search("confirmed|declared|checked", x)]
        flow = d.flow(c)
        first = [k for k, t in flow["transitions"].items() if flow["initial"] in t["from"] and not FREE.search(t["to"]) and not BACK.search(k)]
        for x in ticks if first else []:
            s.check(c, f"{x}_yes", f"{d.label(c, x)} must be ticked before {', '.join(d.word(k) for k in first)}", f"{d.label(c, x)} is not ticked.", f"{d.label(c, x, True)}: غير مؤكد.",
                    table=c, match={"id": "id"}, where=[{"field": x, "op": "=", "value": True}], only_steps=True, steps=first)


def _inspection(s: Safety, owner: str, n: str, link: str, r: str, f: str) -> None:
    """A thing that was changed on the way is looked at again before it goes on."""
    d, go = s.d, moving(s.d, owner)
    for c in d.tables if go else ():
        mine, up = next(iter(d.refs(c, r)), ""), next(iter(d.refs(c, owner)), "")
        if not (mine and up and INSPECTION.search(c)):
            continue
        who = sorted({x for k in go for x in d.flow(owner)["transitions"][k]["roles"]})
        result = next((x for x, v in d.spec(c).items() if RESULT.search(x) and v["type"] == "text"), "")

        def change(bp: dict[str, Any], c: str = c, mine: str = mine, up: str = up, result: str = result) -> None:
            access = bp["data_model"]["entities"][c].setdefault("access", {})
            for right in ("create", "read"):
                access[right] = [*access.get(right, []), *(x for x in who if x not in access.get(right, []))]
            bad = [{"field": result, "op": "is_not_empty"}, *({"field": result, "op": "!=", "value": v} for v in FAILED)] if result else passed(d, c)
            bp["entities"].setdefault(n, {}).setdefault("checks", []).append({
                "key": f"{c}_done"[:30].rstrip("_"), "table": c, "match": {up: link, mine: f}, **({"where": bad} if bad else {}), "above": owner, "above_steps": go, "only_steps": True,
                "message": f"{d.label(r)} {{{f}}} was not inspected for this {d.label(owner)}, or the result was not good.", "message_ar": f"لم يتم فحص {d.label(r, ar=True)} {{{f}}} لهذه المهمة أو كانت النتيجة غير جيدة."})
        if not s.has(n, "checks", f"{c}_done"[:30].rstrip("_")) and s.room(n):
            s.new(f"{n}-{c}", n, f"{d.label(n)}: {', '.join(d.word(k) for k in go)} only after a good {d.label(c)} of the {d.label(r)} that is there now; {', '.join(who)} enter it", change)


def _unanswered(s: Safety) -> None:
    """A dangerous event that nobody has taken over after some minutes goes to the next people."""
    d = s.d
    for n in list(d.tables):
        flow = d.flow(n)
        if not re.search("(^|_)(incident|emergency|accident)$", n) or not flow["states"]:
            continue
        at = next((f for f, v in d.spec(n).items() if v["type"] == "datetime" and v.get("required")), "")
        taken = [t for t in flow["transitions"].values() if flow["initial"] in t["from"] and not FREE.search(t["to"])]
        first = list(dict.fromkeys(r for t in taken for r in t["roles"]))
        readers = d.tables[n].get("access", {}).get("read", [])
        next_ = [r for r in readers if re.search("manager|supervisor|safety", r)] or first
        grave = next(([{"field": f, "op": "in", "value": bad}] for f, v in d.spec(n).items() if v.get("values") and (bad := [x for x in v["values"] if re.search("high|emerg|critical|severe", x, re.I)])), [])
        if not at or not first:
            continue
        minutes = s.setting("unanswered_minutes", "Minutes until an open incident goes to the next people", "دقائق حتى ينتقل الحادث المفتوح إلى المسؤول التالي", 5, 1, 1440)
        name, name_ar, open_ = d.label(n), d.label(n, ar=True), {"field": "sys_state", "op": "=", "value": flow["initial"]}
        about = next(iter(d.bp["entities"].get(n, {}).get("title", [])), "")
        tail = f" {{{about}}}" if about else ""
        for key, who, wait, text, text_ar in ((f"open_{n}", first, {}, "waits for you. Take it over.", "بانتظارك."), (f"unanswered_{n}", next_, {"setting": minutes, "before": True}, "is not taken over yet.", "لم يتولَّه أحد بعد.")):
            key = key[:30].rstrip("_")
            if not any(a["key"] == key for a in d.bp["alerts"]) and len(d.bp["alerts"]) < 50:
                value = {"key": key, "label": f"{name}: {'open' if not wait else 'nobody answers'}", "label_ar": f"{name_ar}: {'مفتوح' if not wait else 'دون رد'}", "entity": n, "roles": who,
                         "where": [open_, {"field": at, "op": "<=", "now": wait}, *grave], "text": f"{name}{tail} {text}", "text_ar": f"{name_ar}{tail} {text_ar}"}
                s.new(f"alert-{key}", n, f"{name}: {'everybody who can take it over hears of it at once' if not wait else 'after 5 minutes without an answer it goes to the next people'} ({', '.join(who)})", lambda bp, v=value: bp["alerts"].append(v))


def _verified(s: Safety) -> None:
    """Somebody compares a paper with its document before it counts, when a requirement asks for that."""
    d = s.d
    papers = [c for c in d.tables if PAPERS.search(c) and not d.flow(c)["states"] and _last_day(d, c) and d.above(c) and (not ABSENT.search(c))]
    for line in d.lines:
        if not re.search(r"\b(accept or refuse|compare|verif(y|ies))\b", line, re.I) or not re.search(r"document|original", line, re.I):
            continue
        title = set(re.findall("[a-z]+", re.split(r"[.,]", line)[0].lower()))
        near = [c for c in papers if c.split("_")[-1] in title]
        for c in [c for c in near if set(c.split("_")) <= title] or (near if len(near) == 1 else []):
            if d.flow(c)["states"]:
                continue
            who = next((r["key"] for r in d.bp["roles"] if re.search(rf"\bas an? {re.escape(r['label'])}\b", line, re.I)), "")
            makers = d.tables[c].get("access", {}).get("create", [])
            if not who:
                continue
            same = [f for f, v in d.spec(c).items() if f == _last_day(d, c) or v.get("required") and (re.search(r"(type|kind|_no|number|date)$", f) or v.get("on_delete") == "cascade")][:8]

            def change(bp: dict[str, Any], c: str = c, who: str = who, same: list[str] = same, makers: list[str] = makers) -> None:
                table, entity = bp["data_model"]["entities"][c], bp["entities"].setdefault(c, {})
                ticks = [f"{f[:20].rstrip('_')}_same" for f in same]
                for f, t in zip(same, ticks, strict=True):
                    table["fields"][t] = {"type": "boolean"}
                    bp["fields"].setdefault(c, {})[t] = {"label": f"{d.label(c, f)}: same as on the document", "label_ar": f"{d.label(c, f, True)}: مطابق للوثيقة", "read_only": True}
                for x in table["fields"]:
                    if re.search("verification_status$", x):
                        bp["fields"].setdefault(c, {}).setdefault(x, {})["read_only"] = True
                access = table.setdefault("access", {})
                access["read"] = [*access.get("read", []), *([who] if who not in access.get("read", []) else [])]
                bp["workflows"][f"{c}_check"[:30]] = {"entity": c, "initial": "waiting", "states": {"waiting": {}, "verified": {}, "refused": {}}, "transitions": {
                    "verify": {"from": ["waiting"], "to": "verified", "roles": [who], "not_by": ["start"]}, "refuse": {"from": ["waiting"], "to": "refused", "roles": [who], "comment": True},
                    "check_again": {"from": ["verified", "refused"], "to": "waiting", "roles": sorted({who, *makers})}}}
                entity["steps"] = {**entity.get("steps", {}), "verify": {"fields": ticks, "required": ticks}, "check_again": {"clear": ticks}}
                entity["locked_states"] = [*entity.get("locked_states", []), "verified", "refused"]
                entity["checks"] = [*entity.get("checks", []), *({
                    "key": f"{t}_yes"[:30], "table": c, "match": {"id": "id"}, "where": [{"field": t, "op": "=", "value": True}], "only_steps": True, "steps": ["verify"],
                    "message": f"{d.label(c, f)} is not ticked as the same.", "message_ar": f"{d.label(c, f, True)}: لم يتم تأكيد المطابقة."} for f, t in zip(same, ticks, strict=True))]
            s.new(f"verify-{c}", c, f"{d.label(c)}: counts only after {who} has compared it with its document and ticked {', '.join(d.label(c, f) for f in same)}. Nobody verifies an entry of the own. Entries from before wait for this check too", change)


def _depots(s: Safety) -> None:
    """Rights can be limited to chosen depots, branches or sites. Nobody is limited until an administrator chooses something."""
    d = s.d
    if d.bp.get("data_limits") or not d.says(r"\b(right|permission|scope)\b.*\b(each|every|all|scope|request)|\bscope\b"):
        return
    k = next((n for n in d.tables if re.fullmatch("depot|branch|site|location", n)), "")
    if not k:
        return
    found: dict[str, list[str]] = {}
    for n in d.tables:
        if n == k or d.is_list(n):
            continue
        ways = [f for f in d.refs(n, k) if d.spec(n)[f].get("required")]
        if not ways:
            ways = [f"{f}.{g}" for f, v in d.spec(n).items() if v.get("required") and v.get("to") and v["to"] not in (n, k) for g in d.refs(v["to"], k) if d.spec(v["to"])[g].get("required")]
        if len(ways) == 1:
            found[n] = ways
    if not found:
        return

    def change(bp: dict[str, Any]) -> None:
        bp["data_limits"] = {k: {}}
        for n, ways in found.items():
            bp["entities"].setdefault(n, {})["limits"] = {k: ways}
    s.new("limits", k, f"Administrators can limit each person to chosen records of {d.plural(k)}. Who has no limit sees all, as before. It counts for {len(found)} tables", change)


def add(d: Design, rejected: set[str] | None = None) -> list[tuple[str, str, str]]:
    """Everything that is missing. Returns the key of the assumption, the entity and the sentence for each addition."""
    s = Safety(d, rejected or set())
    uses = _uses(d)
    if uses:
        _verified(s)
    for owner, when, n, link, r, f in uses:
        steps = steps_to_start(d, owner)
        at: dict[str, Any] = {"above": owner, "above_steps": steps} if steps else {}
        _right_steps(s, owner, n)
        _papers(s, owner, n, link, r)
        _skills(s, owner, when, n, link, r, f, at)
        _hours(s, owner, when, n, link, r, f, steps, at)
        _things(s, owner, when, n, link, r, f, at)
        _sign_in(s, owner, n, link, r, f)
        _inspection(s, owner, n, link, r, f)
        _replaced(s, owner, n, r)
    for owner, when in dict((u[0], u[1]) for u in uses).items():
        _places(s, owner, when, steps_to_start(d, owner))
    if uses:
        _unanswered(s)
        _depots(s)
    return s.made


def complete(bp: dict[str, Any], more: str = "") -> tuple[dict[str, Any], list[tuple[str, str, str]]]:
    """A blueprint that is in use, with the checks that it lacks. The given one stays as it is."""
    if blueprint.problems(bp):
        return bp, []
    statements = bp.get("assumptions", [])
    d = Design(bp, "\n".join([*(str(r["text"]).replace(". As a", ", as a") for r in bp.get("requirements", []) if r.get("status") != "rejected"), more]))
    made = add(d, {a["id"] for a in statements if a.get("status") == "rejected"})
    if not made:
        return bp, []
    for part in list(d.bp):
        if d.bp[part] in ({}, []) and part not in bp:
            del d.bp[part]
    return d.bp, made
