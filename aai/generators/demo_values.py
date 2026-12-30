"""Values for demo records: what a field means is read from its name, its kind and its limits, and one record fits together.

``Row`` is a record with what is known about it, ``Values`` writes the values of the next one. Nothing here talks to the application."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from . import demo_words as words

LISTED = re.compile(r"^(name|title|label|name_en|name_ar|description|code)$")
NAMED = re.compile(r"(^|_)(name|title|label|subject)(_en|_ar)?$|^(code|plate_code|plate_no)$")
PERSON = re.compile(r"^(full_name|first_name|last_name|emirates_id|passport_no|date_of_birth|birth_date|nationality|gender|marital_status)")
COMPANY = re.compile(r"supplier|vendor|customer|client|company|contractor|agency|employer|partner|insurer|merchant")
PLACE = re.compile(r"station|depot|terminal|branch|site|location|area|district|address|hotel|property|venue|pickup|landmark|stop$")
VEHICLE = re.compile(r"(bus|vehicle|car|truck|fleet|van)")
FUTURE = re.compile(r"expir|valid_(until|to)|_until$|until$|contract_end|effective_to|licen[cs]e_end|due_")
PAST = re.compile(r"(^|_)(issue|issued|granted|hire|hired|joined|join|registered|in_service|valid_from|effective_from|driving|since|opened|founded|completed_on|exam|purchase|created|submitted|read|found|inspected|assessed)")
REAL = re.compile(r"actual|(^|_)real_|^(ended|completed|closed|sent|reviewed|confirmed|approved|decided|signed_\w+|started)_at$")
SKIPPED = re.compile(r"^(previous|second|parallel|old|former|replaced|original|copy|new_stop|new_destination|change)_?|^parent$")
OTHER = re.compile(r"^(new|to|other|replacement|destination)_")
NEGATIVE = re.compile(r"cancel|reject|refus|declin|delet|withdraw|return|retire|inactive|fail|suspend|expir|block|miss|interrupt|not_|taken_back|void|lost|resign|dismiss|terminat")
BEGUN = re.compile(r"^(?!.*(valid|review|check|approv)).*(start|transit|sign|progress|station|break|arriv|complet|done|finish|clos|ended|archiv|issued|order|sent|posted|paid|deliver|receiv|releas|solved|used|return|fixed)")
ACTIVE = re.compile(r"^(active|approved|valid|in_force|available|enabled|present|free_for_use|open|open_record|employed|published|confirmed|accepted)$")


def stable(text: str) -> int:
    return int(hashlib.sha1(text.encode()).hexdigest()[:8], 16)


@dataclass
class Row:
    entity: str
    id: int
    values: dict[str, Any]
    state: str = ""
    version: int = 1
    ours: bool = True  # made in this run
    mine: bool = False  # made in the run before, which was stopped
    goal: str = ""
    start: datetime | None = None  # when it takes place, on the clock of the people
    end: datetime | None = None
    person: dict[str, str] | None = None
    places: list[tuple] = field(default_factory=list)  # English, Arabic, latitude, longitude
    parent: Row | None = None
    k: int = 0
    birth: datetime | None = None
    leg: tuple[float, int] | None = None  # kilometres and minutes from the stop before
    spot: tuple | None = None  # the one place at which it happens


def distance(a: tuple, b: tuple) -> float:
    """Kilometres by road between two places, about a quarter more than the straight line."""
    x = math.radians(b[3] - a[3]) * math.cos(math.radians((a[2] + b[2]) / 2))
    return round(max(3.0, 6371 * math.hypot(x, math.radians(b[2] - a[2])) * 1.25), 1)


def text_of(row: Row, spec: dict[str, Any]) -> str:
    """What names a record in English."""
    order = [*(f for f in ("name_en", "full_name_en", "name", "full_name") if f in spec["fields"]), *spec["title"]]
    return next((str(row.values[f]) for f in order if spec["fields"].get(f, {}).get("type") == "text" and row.values.get(f)), "")


class Values:
    """Writes one record. ``row_of`` gives a record by table and id; ``now`` is the clock of the people who use the application."""

    def __init__(self, app: dict[str, Any], orders: dict[str, list[tuple[str, str]]], row_of: Any, now: datetime, lists: dict[str, list[words.Pair]]) -> None:
        self.app, self.orders, self.row_of, self.now, self.lists = app, orders, row_of, now, lists
        self.zone = ZoneInfo(app["timezone"])
        self.used: dict[tuple[str, str], set[str]] = {}
        self.people = 0

    # --- what a table is ----------------------------------------------------------------------------------------------------
    def theme(self, entity: str) -> str:
        """person, company, city, place, route, vehicle_type, vehicle_model, list or empty."""
        fields = self.app["entities"][entity]["fields"]
        refs = [s["to"] for s in fields.values() if s["type"] == "reference"]
        if sum(bool(PERSON.search(f)) for f in fields) >= 2 or "full_name" in fields:
            return "person"
        if entity in self.lists:
            return "list"
        if re.search(r"(^|_)(city|cities|town)$", entity):
            return "city"
        if any(refs.count(t) == 2 and re.search("city|station|place|area|port|location|stop|site", t) for t in refs) and any(NAMED.search(f) for f in fields):
            return "route"
        if "latitude" in fields and any(NAMED.search(f) for f in fields) or PLACE.search(entity) and any(NAMED.search(f) for f in fields) and not self.parent(entity):
            return "place"
        if COMPANY.search(entity):
            return "company"
        if VEHICLE.search(entity) and entity.endswith("_type"):
            return "vehicle_type"
        if VEHICLE.search(entity) and re.search("model|version|variant", entity):
            return "vehicle_model"
        return ""

    def parent(self, entity: str) -> str:
        """The field that names the record to which this one belongs."""
        return next((f for f, s in self.app["entities"][entity]["fields"].items() if s["type"] == "reference" and s["cascade"]), "")

    # --- the record that is being written -----------------------------------------------------------------------------------
    def begin(self, entity: str, k: int, parent: Row | None, start: datetime, end: datetime | None, refs: dict[str, Row], siblings: list[Row]) -> Row:
        row = Row(entity, 0, {f: r.id for f, r in refs.items()}, start=start, end=end, parent=parent, k=k)
        row.spot = next((r.spot or r.places[0] for f, r in refs.items()
                         if r is not parent and (r.spot or len(r.places) == 1) and (self.theme(r.entity) in ("place", "city") or parent and r.parent is parent)), None)
        theme = self.theme(entity)
        if theme == "person":
            row.person = words.person(self.people)
            self.people += 1
        # Where it takes place: the city of a station, the two ends of a route, the route of a trip.
        above = [r for f, r in sorted(refs.items(), key=lambda x: bool(re.search("destination|(^|_)(to|end|arrival|last|drop)(_|$)", x[0]))) if r.places and not SKIPPED.search(f)]
        if theme == "city":
            c = words.CITIES[k % len(words.CITIES)]
            row.places = [(c[0], c[1], c[3], c[4])]
        elif theme == "place":
            home = next((r.places[0][0] for r in above), "")
            inside = [a for a in words.AREAS if a[2] == home] or ([] if home else list(words.AREAS))
            taken = self.used.setdefault((entity, "place"), set())
            a = next((a for a in inside if a[0] not in taken), None)
            if a:
                taken.add(a[0])
                row.places = [(a[0], a[1], a[3], a[4], a[5])]
            elif above:
                p = above[0].places[0]
                n = next(n for n in range(2, 999) if f"{p[0]} {n}" not in taken)
                taken.add(f"{p[0]} {n}")
                row.places = [(f"{p[0]} {n}", f"{p[1]} {n}", p[2] + n * .011, p[3] + n * .013, f"Main Road {n}, {p[0]}")]
        elif theme == "route" and len(above) >= 2:
            row.places = [above[0].places[0], above[-1].places[-1]]
        else:
            two = next((r for r in above if len(r.places) > 1), None)
            row.places = list((two or (above[0] if above else parent) or Row("", 0, {})).places)
        if theme in ("city", "place") and row.places:
            row.spot = row.places[0]
        if row.end is None and len(row.places) > 1 and row.start and row.start.hour + row.start.minute:
            km = distance(row.places[0], row.places[-1])
            row.end = row.start + timedelta(minutes=5 * round((km / 75 * 60 + 15) / 5))
        return row

    def write(self, row: Row, refs: dict[str, Row], siblings: list[Row], variant: int, extra: Iterable[str] = ()) -> dict[str, Any]:
        """The values of the fields that are not references. ``variant`` grows after every refusal."""
        e = self.app["entities"][row.entity]
        out: dict[str, Any] = dict(row.values)
        past = bool(row.start and row.start <= self.now) and not (row.goal and NEGATIVE.search(row.goal))
        ended = past and (row.end or row.start or self.now) <= self.now
        todo = [f for f, s in e["fields"].items() if s["type"] != "reference" and not s["given"] and not s.get("numbered") and f not in out]
        todo.sort(key=lambda f: bool(re.match("end|final|new", f)))  # the last mileage follows the first
        if shift := next((h for r in refs.values() for w, h in (("Morning", 6), ("Evening", 14), ("Night", 21)) if text_of(r, self.app["entities"][r.entity]).startswith(w)), None):
            row.start = row.start.replace(hour=shift, minute=0) if row.start and not row.end else row.start
        times = {f: v for f, v in self._times(row, e, [f for f in todo if e["fields"][f]["type"] in ("date", "datetime")], past, ended, refs, variant).items()}
        for f in todo:
            s = e["fields"][f]
            if s["write_roles"] == []:
                continue
            if s["type"] in ("date", "datetime"):
                v = times.get(f)
                out[f] = None if v is None else v.strftime("%Y-%m-%d") if s["type"] == "date" else self.stored(v)
            elif s["type"] == "boolean":
                out[f] = self._yes(f, s, row)
            elif s["type"] in ("integer", "decimal") and not s["required"] and row.leg and row.leg[0] == 0 and re.search("distance|driving", f):
                continue  # the first stop has no way before it
            elif s["type"] in ("integer", "decimal"):
                out[f] = self._number(f, s, row, refs, siblings, out, times)
            else:
                out[f] = self._text(f, s, row, refs, e, variant, out)
        return {f: v for f, v in out.items() if v is not None and v != ""}

    def stored(self, v: datetime) -> str:
        """A time of the people's clock as the application takes it, which is UTC."""
        return v.replace(tzinfo=self.zone).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:00")

    def clock(self, v: str) -> datetime:
        """A time or a day of the application on the clock of the people."""
        return datetime.fromisoformat(v[:10]) if len(v) == 10 else datetime.fromisoformat(v[:19]).replace(tzinfo=timezone.utc).astimezone(self.zone).replace(tzinfo=None)

    # --- times --------------------------------------------------------------------------------------------------------------
    def _times(self, row: Row, e: dict[str, Any], names: list[str], past: bool, ended: bool, refs: dict[str, Row], variant: int) -> dict[str, datetime | None]:
        out: dict[str, datetime | None] = {}
        start = (row.start or self.now) + timedelta(days=(variant % 5) * (1 if not past else -1))
        end = (row.end + (start - (row.start or start))) if row.end else None
        k = row.k + variant
        later = {b: a for a, b in self.orders.get(row.entity, [])} | {f: s["after"] for f, s in e["fields"].items() if s.get("after")}
        birth = row.birth = self.now - timedelta(days=int(365.25 * (28 + (k * 11) % 27)) + (k * 37) % 300)
        before = {a for a, _ in self.orders.get(row.entity, [])}
        arrives = any(re.search("departure|leave", b) and re.search("arriv", a) for a, b in self.orders.get(row.entity, []))
        checked = bool(re.search("validat|approv|evaluat", row.entity))
        hired = next((self.clock(str(v)) for f, v in (row.parent.values if row.parent else {}).items() if re.search("hire|joined", f) and v), None)
        holiday = words.holiday(row.k, self.now) if (words.choices(row.entity) or [("", "")])[0][0] == "New Year's Day" else None
        career = birth + timedelta(days=int(365.25 * 22) + (k * 53) % 700)
        long = self._lasting(row.entity)
        for f in sorted(names, key=lambda f: (f in later, names.index(f))):
            s = e["fields"][f]
            clock = 8 + (k * 3) % 9
            if s["format"] == "birthday" or re.search("birth", f):
                v = birth
            elif holiday and s["type"] == "date":
                v = holiday[0] + timedelta(days=holiday[1] - 1 if f in later else 0)
            elif not s["required"] and re.match("block|cancel|clos(?!ed_from|ed_to)|reject", f) and not (row.goal and f[:4] in row.goal):
                v = None
            elif re.search("sign(ed)?_in|check_in", f):
                v = start - timedelta(minutes=20 + k % 10) if past else None
            elif re.search("confirmed_at", f) or checked and f not in later and not re.search("period", f):
                v = start - timedelta(days=2, minutes=(k * 7) % 60)
                v = v if v <= self.now else None if not s["required"] else self.now - timedelta(hours=1)
            elif re.search("experience|previous_|former_", row.entity) and f not in later:
                v = (hired or self.now - timedelta(days=1500)) - timedelta(days=1300 + (k * 71) % 300)
            elif f in later and out.get(later[f]) is not None:
                a = out[later[f]]
                v = a + self._length(row, f, s, long, end if not checked or "period" in f else None, start, k)
                if re.search("expir|valid|effective|licen|permit|certif|contract", f"{row.entity}.{f}") and s["type"] == "date":
                    v = max(a + timedelta(days=30), self.now + timedelta(days=20 + k % 9 if k % 9 == 4 else 200 + (k * 97) % 700))
                if REAL.search(f) and v > self.now:
                    v = None
            elif f in later:
                v = None
            elif REAL.search(f) and not re.search("start|from", f):
                v = min(end or start + timedelta(minutes=30), self.now) if ended else None
            elif REAL.search(f):
                v = start + timedelta(minutes=(k * 3) % 9) if past else None
            elif s["format"] == "expiry" or FUTURE.search(f) or re.search("passport_until", f):
                v = self.now + timedelta(days=20 + k % 9 if k % 9 == 4 and long else 200 + (k * 97) % 700)
                if not long and not re.search("expir|valid", f):
                    v = (end or start) + timedelta(days=2 + k % 4)
            elif row.person and not row.parent:
                first = career + timedelta(days=200)
                span = max(200, (self.now - first).days - 400)
                steps = sorted((x for x in names if e["fields"][x]["format"] != "expiry" and not re.search("birth", x)), key=lambda x: (0 if re.search("driving_start|licen", x) and "bus" not in x else 1 if "driving" in x else 2))
                v = first + timedelta(days=int(span * (steps.index(f) + .5) / (len(steps) + .5)) + k % 20)
            elif re.search("(^|_)(valid|effective|mandatory|in_force)_?(from)?", f) or PAST.search(f) and long:
                v = self.now - timedelta(days=60 + (k * 173) % (1700 if re.search("service|register|open|found", f) else 800))
            elif PAST.search(f) and not past:
                v = self.now - timedelta(days=1 + k % 20, hours=k % 5)
            elif s["type"] == "date" and re.search("return|back_on", f):
                v = start + timedelta(days=3)
            elif re.search("needed|requested|wanted|deliver", f):
                v = start + timedelta(days=5 + k % 10)
            elif s["type"] == "datetime" and f not in before and not (arrives and "arriv" in f) and re.search("(^|_)(arrival|end|to|until|finish)(_|$)", f):
                v = end or start + timedelta(hours=2)
            else:
                v = start
            if v is not None and s["type"] == "datetime" and (v.hour, v.minute) == (0, 0):
                v = v.replace(hour=clock)
            out[f] = v
        return out

    def _lasting(self, entity: str) -> bool:
        """Papers and master data last for years, orders and plans for hours or days."""
        e = self.app["entities"][entity]
        kinds = [s["type"] for s in e["fields"].values()]
        return "datetime" not in kinds and not (e["workflow"] and "date" in kinds and not any(NAMED.search(f) for f in e["fields"]))

    def _length(self, row: Row, f: str, s: dict[str, Any], long: bool, end: datetime | None, start: datetime, k: int) -> timedelta:
        about = f"{row.entity}.{f}"
        if s["type"] == "datetime":
            if "break" in about:
                return timedelta(minutes=[15, 30, 45][row.k % 3])
            if end and end > start and (not REAL.search(f) or not re.search("validat|interrupt", about)):
                return end - start
            hours = 9 if "duty" in about or "shift" in about else 72 if re.search("sick|block|closure|restrict|limit", about) else 6 if re.search("maint|work|train|stop", about) else 0
            return timedelta(hours=hours) if hours else timedelta(minutes=10 + (k * 5) % 25)
        if re.search("experience|employ", about):
            return timedelta(days=700 + (k * 71) % 900)
        if re.search("period|run|month", about):
            return timedelta(days=6)
        if re.search("calendar|holiday|event", about):
            return timedelta(days=k % 3)
        return timedelta(days=2 + (k * 3) % 9)

    # --- numbers and yes or no ----------------------------------------------------------------------------------------------
    def _yes(self, f: str, s: dict[str, Any], row: Row) -> bool:
        if re.search("(confirmed|declared|_ok|complete)$|^is_(active|confirmed)", f):
            return True
        if f == "paid" and self.lists.get(row.entity):
            return not self.lists[row.entity][row.k % len(self.lists[row.entity])][0].startswith("Unpaid")
        if s["default"] is not None:
            return bool(s["default"])
        if re.search("needed|closed|block|urgent|empty|parallel|delet|warning|disab|late|damag|replacement", f):
            return False
        if re.search("active|_ok$|confirm|declared|has_|valid|enabled|agree|available|paid", f):
            return True
        return (stable(row.entity + f) + row.k) % 3 == 0

    def _seats(self, row: Row | None, seen: int = 0) -> tuple[int, int] | None:
        """Seats and standing places of the vehicle type that a record leads to."""
        if row is None or seen > 3:
            return None
        if self.theme(row.entity) == "vehicle_type":
            v = words.VEHICLES[row.k % len(words.VEHICLES)]
            return v[3], v[4]
        for f, s in self.app["entities"][row.entity]["fields"].items():
            if s["type"] == "reference" and (r := self.row_of(s["to"], row.values.get(f))) and (got := self._seats(r, seen + 1)):
                return got
        return None

    def _number(self, f: str, s: dict[str, Any], row: Row, refs: dict[str, Row], siblings: list[Row], out: dict[str, Any], times: dict[str, datetime | None]) -> Any:
        k, about = row.k, f"{row.entity}.{f}"
        low = float(s["min"]) if s["min"] is not None else 0.0
        high = float(s["max"]) if s["max"] is not None else math.inf
        roll = stable(f"{about}.{k}")
        v: float
        km = distance(row.places[0], row.places[-1]) if len(row.places) > 1 else 0
        spot = row.spot or (row.places[0] if row.places else None)
        machine = next((r for r in [*refs.values(), row.parent, *siblings] if r is not None and VEHICLE.search(r.entity) and any(re.search("odometer|mileage", x) for x in r.values)), None)
        if machine is None:
            machine = next((x for r in siblings for g, y in self.app["entities"][r.entity]["fields"].items() if y["type"] == "reference" and not SKIPPED.search(g)
                            and (x := self.row_of(y["to"], r.values.get(g))) and any(re.search("odometer|mileage", z) for z in x.values)), None)
        seats = next((x for r in [*refs.values(), row.parent] if (x := self._seats(r))), None)
        if s["values"]:
            return s["values"][roll % len(s["values"])]["value"]
        if f.startswith("lat") and spot:
            v = spot[2]
        elif f.startswith(("lon", "lng")) and spot:
            v = spot[3]
        elif row.leg and re.search("distance|driving", f):
            v = row.leg[0] if "distance" in f else max(1, row.leg[1])
        elif "break" in about and re.search("minutes|_min$|duration", f):
            v = 60 if "duty" in about else [15, 30, 45][k % 3]
        elif re.search("extra|expected|visitors", f) and not seats and high >= 10000:
            v = 500 + 250 * (roll % 14)
        elif f.startswith("lat"):
            v = 25.1 + (roll % 200) / 1000
        elif f.startswith(("lon", "lng")):
            v = 55.2 + (roll % 200) / 1000
        elif self.theme(row.entity) == "vehicle_type" and "experience" in f:
            v = words.VEHICLES[k % len(words.VEHICLES)][5]
        elif re.search("seats", f) and seats:
            v = seats[0]
        elif "standing" in f and seats:
            v = seats[1]
        elif re.search("permitted|capacity", f) and seats:
            v = sum(seats)
        elif re.search("passenger|on_board|boarded|alighted|people|guests|persons", f):
            top = seats[0] if seats else 45
            v = 2 + roll % max(1, top // 4) if re.search("alighted|boarded", f) else top * 2 // 5 + roll % max(1, top // 2)
        elif re.search("year$", f):
            days = [t for t in times.values() if t and t <= self.now]
            v = min(days).year - roll % 2 if days else self.now.year - 1 - roll % 7
        elif re.match("(end|final|new)_.*(km|mileage|odometer)", f) and (a := next((out[x] for x in out if re.match("(start|old)_.*(km|mileage|odometer)", x)), None)) is not None:
            v = float(a) + round(km or 80)
        elif re.search("extra_km|deviation", f):
            v = 2 + roll % 9 + .5
        elif re.search("distance", f):
            v = km or 12 + roll % 60
        elif re.search("interval_km|range_km", f):
            v = [10000, 15000, 20000][roll % 3] if "interval" in f else 450 + 50 * (roll % 5)
        elif re.search("km|mileage|odometer", f):
            if re.search("initial|registration", f):
                v = 40 + (roll % 90) * 12
            else:
                day = row.start or self.now
                v = 60000 + (stable(f"{machine.entity}{machine.id}") % 900 if machine else roll % 900) * 150 + 170 * ((day - self.now).days + 60) + 9 * day.hour
                v += 5000 if "due" in f else 0
        elif re.search("percent|weight", f):
            v = [25, 25, 20, 15, 15][k % 5]
        elif re.search("score|rating", f):
            v = (4 if high <= 5 else 78) + (roll % (2 if high <= 5 else 20))
        elif re.search("break_minutes", f):
            v = 60
        elif re.search("minutes|_min$|duration", f) and re.search("total|planned|duration|driving", f) and "wait" not in f and row.end and row.start and row.end > row.start:
            minutes = (row.end - row.start).total_seconds() / 60
            v = minutes if minutes < 1000 else 30
        elif re.search("minutes|_min$|duration|wait|delay", f):
            v = ([10, 10, 15, 5][roll % 4] if "stop" in f or "wait" in f else [0, 0, 5, 10, 0][roll % 5]) if low < 5 else low
        elif re.search("interval_days|validity_days", f):
            v = [90, 180, 365][roll % 3]
        elif re.search("months", f):
            v = [12, 24, 36, 60][roll % 4]
        elif f == "days" and (told := re.search(r"(\d+) days", (words.choices(row.entity) or [("", "")])[k % len(words.choices(row.entity) or [0])][0])):
            v = int(told[1])
        elif f == "days" and (span := [t for t in times.values() if t]) and len(span) > 1:
            v = (max(span) - min(span)).days + 1
        elif re.search("yearly_days|days", f):
            v = [30, 15, 10, 5, 90][k % 5]
        elif re.search("salary|wage", f):
            v = 4500 + 250 * (roll % 40)
        elif re.search("fee", f):
            v = 100 + 50 * (roll % 9)
        elif re.search("price|cost", f) and (known := next((words.PRICES[x] for x in out.values() if isinstance(x, str) and x in words.PRICES), None)):
            v = known
        elif re.search("price|cost", f):
            v = [45, 120, 260, 780, 1450, 2300][roll % 6]
        elif s["format"] == "currency" or re.search("amount|total|budget|value$|sum", f):
            v = 500 + 125 * (roll % 40)
        elif re.search("quantity|qty|present|required_number", f):
            v = 1 + roll % (3 if row.parent else 12)
        elif re.search("injured", f):
            v = 0
        elif re.search("version", f):
            v = 1
        elif re.search("wheelchair|camera|floor|level", f):
            v = 1 + roll % 4
        elif re.search("length_m", f):
            v = [12, 15, 18][roll % 3]
        else:
            v = 1 + roll % 20 if s["type"] == "integer" else 10 + (roll % 80) / 2
        if s["unique"]:
            taken = self.used.setdefault((row.entity, f), set())
            while str(v) in taken:
                v += 1
            taken.add(str(v))
        v = min(max(v, low), high)
        if s["type"] == "integer":
            return round(v)
        if s["precision"] and v >= 10 ** (s["precision"] - s["scale"]):
            v = 1
        return f"{v:.{s['scale']}f}"

    # --- texts --------------------------------------------------------------------------------------------------------------
    def _text(self, f: str, s: dict[str, Any], row: Row, refs: dict[str, Row], e: dict[str, Any], variant: int, out: dict[str, Any]) -> Any:
        if s["values"]:
            good = [v["value"] for v in s["values"]]
            if s["default"] is not None and row.k % 5:
                return s["default"]
            return good[(row.k // 3) % len(good)] if row.k % 3 == 0 else good[0]
        v = self._words(f, s, row, refs, e, variant, out)
        if v is None:
            return None
        length = s["length"] or 4000
        unique = s["unique"] or [f] in e["unique"] or any(f in u for u in e["unique"]) and self.theme(row.entity) not in ("list",) and NAMED.search(f)
        if unique or e["title"][0] == f and NAMED.search(f) and not row.parent and self.theme(row.entity) in ("route", "company", "person", "") and not re.search("subject|^title$", f):
            taken = self.used.setdefault((row.entity, f), set())
            base, n = v, 2
            while v in taken:
                v = f"{base[:length - 5]}{'' if len(base) <= 4 else ' '}{n}"
                n += 1
            taken.add(v)
        return v[:length].rstrip()

    def _name(self, row: Row, refs: dict[str, Row], e: dict[str, Any]) -> words.Pair:
        """What the record is called, in English and Arabic."""
        k, theme = row.k, self.theme(row.entity)
        if row.person:
            return row.person["en"], row.person["ar"]
        if theme == "list":
            return self.lists[row.entity][k % len(self.lists[row.entity])]
        if theme == "company":
            return words.COMPANIES[k % len(words.COMPANIES)]
        if theme in ("city", "place") and row.places:
            p, kind, kind_ar = row.places[0], e["label"], e["label_ar"]
            return (p[0], p[1]) if theme == "city" or re.search("area|district", row.entity) else (f"{p[0]} {kind}", f"{kind_ar if kind_ar != kind else next((a for w, a in words.KINDS.items() if w in row.entity), '')} {p[1]}".strip())
        if theme == "vehicle_type":
            v = words.VEHICLES[k % len(words.VEHICLES)]
            return v[0], v[1]
        if theme == "vehicle_model":
            above = next((text_of(r, self.app["entities"][r.entity]) for r in refs.values() if self.theme(r.entity) == "vehicle_model"), "")
            fuel = next((text_of(r, self.app["entities"][r.entity]) for f, r in refs.items() if "fuel" in f), "")
            m = words.MODELS[k % len(words.MODELS)]
            return (f"{above} {fuel}".strip(), above) if above else m
        if len(row.places) > 1:
            a, b = row.places[0], row.places[-1]
            time = f", {row.start:%H:%M}" if row.start and theme != "route" and (row.start.hour or row.start.minute) else ""
            return f"{a[0]} to {b[0]}{time}", f"{a[1]} إلى {b[1]}{time}"
        if found := words.choices(row.entity):
            return found[k % len(found)]
        pool = words.CASES if re.search("investigat|case|complaint|audit|incident|review", row.entity) else words.SUBJECTS
        return pool[k % len(pool)]

    def _words(self, f: str, s: dict[str, Any], row: Row, refs: dict[str, Row], e: dict[str, Any], variant: int, out: dict[str, Any]) -> str | None:
        k, person, length = row.k + variant * 31, row.person, s["length"] or 4000
        arabic = f.endswith("_ar") or f == "arabic_name"
        pick = 1 if arabic else 0
        roll = stable(f"{row.entity}.{f}") + k
        other = words.person(stable(row.entity) % 90 + k)
        place = row.spot or (row.places[0] if row.places else None)
        if not s["required"] and (re.search("_by$|_note$", f) and k % 9 or "disagree" in f):
            return None
        code = re.sub(r"[^A-Z]", "", "".join(w[0] for w in row.entity.upper().split("_"))) if "_" in row.entity else row.entity[:3].upper()
        if s["format"] == "email" or "email" in f:
            who = person or other
            return f"{who['first']}.{who['last']}{'' if k < 60 else k}@example.com".lower().replace(" ", "")
        if s["format"] == "url" or re.search("website|url", f):
            return "https://www.example.com/"
        if s["format"] == "phone" or re.search("phone|mobile|contact_no|fax", f):
            return f"+97150{(5550000 + (roll * 7919) % 9999):07d}" if length >= 13 else f"050{(5550000 + (roll * 7919) % 9999):07d}"[:length]
        if "emirates_id" in f:
            year = row.birth.year if row.birth else 1972 + k % 28
            return f"784-{year}-{(1234567 + k * 90173) % 9999999:07d}-{k % 9 + 1}"[:length] if length >= 18 else f"784{year}{(1234567 + k * 90173) % 9999999:07d}{k % 9 + 1}"[:length]
        if "passport" in f:
            return f"{'ABCDEFGHJK'[k % 10]}{(2045000 + k * 7919) % 9999999:07d}"
        if "first_name" in f and person:
            return person["first_ar" if arabic else "first"]
        if re.search("last_name|family_name|surname", f) and person:
            return person["last_ar" if arabic else "last"]
        if re.search("emergency|contact_(name|person)|user$|_by$|inspector|assessor|employer_contact|manager_name|signed_name", f) and not f.endswith("_no"):
            return other["ar" if arabic else "en"]
        if re.search("employer|company", f):
            firms = [c for c in words.COMPANIES if not VEHICLE.search(" ".join(self.app["entities"])) or re.search("Transport|Logistics|Tourism", c[0])]
            return firms[roll % len(firms)][pick]
        if re.search("chassis|vin$", f):
            return f"LGC{'ABCDEFGHJK'[k % 10]}D4{100 + k * 7 % 900}{2 + k % 7}N{(1000000 + k * 6151) % 9999999:07d}"[:length]
        if "engine" in f:
            return f"EN{(100000 + k * 7717) % 999999:06d}"
        if "plate_code" in f or f == "plate_letter":
            return "ABCDEFGHJKLMNPRSTUVW"[k % 20]
        if "plate" in f:
            return str(10000 + (k * 3571) % 89999)[:length]
        if re.search("iban|bank_account", f):
            return f"AE07033{(1234567890 + k * 7919):016d}"[:length]
        if re.search("trade_licen", f):
            return f"CN-{100000 + (k * 7919) % 899999}"
        if length <= 8 and re.search("time|from|_to$|opens|closes|_at$|hour", f):
            closing = re.search("close|_to$|until|end", f)
            return ("22:00" if closing else "06:00") if re.search("open|close|service|hour", f) or closing else f"{6 + (k * 2) % 15:02d}:{(k % 2) * 30:02d}"
        if theme_code := (re.search("(^|_)code$", f) and self.theme(row.entity) in ("city", "vehicle_type")):
            return (words.CITIES[k % len(words.CITIES)][2] if self.theme(row.entity) == "city" else words.VEHICLES[k % len(words.VEHICLES)][2])[:length] if theme_code else None
        if re.search("status|_state$", f):
            return ("VERIFIED" if "verif" in f else "ACTIVE" if self._lasting(row.entity) else "DONE" if row.start and row.start < self.now else "PLANNED")[:length]
        if re.search("decision", f):
            return "APPROVED"[:length]
        if re.search("result", f) and length <= 60:
            return ["PASSED", "PASSED", "PASSED", "WARNING"][k % 4][:length]
        if re.search("trigger", f):
            return ["SUBMIT", "CHANGE", "DAILY_RUN"][k % 3][:length]
        if re.search("source", f) and length <= 40:
            return ["DEVICE", "MANUAL", "WORKSHOP"][k % 3][:length]
        if "severity" in f:
            return ["LOW", "WARNING", "HIGH"][k % 3][:length]
        if "event_type" in f:
            return ["DEPARTURE", "ARRIVAL", "BOARDING", "DELAY"][k % 4][:length]
        if re.search("check_code|reason_code|_code$", f) and row.parent:
            return ["TIME", "DOCUMENTS", "REST_TIME", "CAPACITY", "ROUTE"][k % 5][:length]
        if f.endswith("_json"):
            return '{"planned": "08:00", "found": "08:10"}'
        if re.search("error", f):
            return None if k % 4 else "NO_CONNECTION"[:length]
        if re.search("field_name", f):
            return [("mobile_no", "home_address", "email") if not VEHICLE.search(row.entity) else ("plate_no", "engine_no", "remarks")][0][k % 3][:length]
        if re.search("new_value", f):
            told = {"mobile_no": f"+97150555{1000 + k % 8999}", "home_address": f"Building {k + 21}, {words.AREAS[k % len(words.AREAS)][5]}", "email": f"{((row.parent.person if row.parent else None) or other)['last']}.new@example.com".lower().replace(" ", ""),
                    "plate_no": str(24000 + k * 37), "engine_no": f"EN{710000 + k * 77}", "remarks": "Second key is at the depot."}
            return told.get(out.get("field_name", ""), f"{8 + k % 9:02d}:{k * 5 % 60:02d}")[:length]
        if "platform" in f or re.search("gate|bay", f):
            return str(k % 12 + 1)
        if re.search("position", f):
            return (f"{place[2]:.4f}, {place[3]:.4f}" if place else f"{25.1 + (roll % 90) / 1000:.4f}, {55.2 + (roll % 90) / 1000:.4f}")[:length]
        if re.search("address", f):
            if person:
                area = words.AREAS[k % len(words.AREAS)]
                return f"Building {k % 40 + 2}, {area[5]}"[:length]
            return (place[4] if place and len(place) > 4 else f"Main Road, {place[0]}" if place else words.AREAS[roll % len(words.AREAS)][5])[:length]
        if re.search("place", f):
            return place[0] if place else words.AREAS[roll % len(words.AREAS)][0]
        if re.search("restriction_value|limit_value", f):
            kind = next((r.k for g, r in refs.items() if re.search("kind|type|restriction", g)), k)
            return ["80 km/h", "City area", "05:00 to 22:00", "30 passengers"][kind % 4]
        if re.search("part_text|item|product|article", f):
            goods = (words.sentences("lost", "found_item") if re.search("lost", row.entity) else words.SPARE_PARTS if re.search("work_order|mainten|repair|workshop", row.entity) else words.choices("product")) or []
            title = text_of(row.parent, self.app["entities"][row.parent.entity]) if row.parent else ""
            if bought := next((g for (en, _), g in zip(words.SUBJECTS, words.GOODS, strict=True) if en == title), None):
                return bought[k % len(bought)][pick]
            return goods[roll % len(goods)][pick]
        if re.search("passenger_info|informed", f):
            return ["Message and station display", "Station staff", "Mobile application"][k % 3]
        if "purpose" in f:
            return words.sentences(row.entity, "purpose")[roll % 4][pick]
        if NAMED.search(f) and not f.endswith("code") or f.startswith("name") or re.search("(^|_)name", f):
            got = self._name(row, refs, e)
            return got[pick] or got[0]
        if re.search(r"(^|_)(code|no|number|reference|ref|serial|imei|sku|barcode)$", f) or re.search("certificate", f):
            stem = code
            if self.theme(row.entity) == "place" and place:
                stem = re.sub("[^A-Z]", "", place[0].upper())[:3]
            elif re.search("staff|employee", f):
                stem = "S"
            elif re.search("licen", f):
                stem = "L"
            elif self.theme(row.entity) == "route":
                return f"E{101 + k}"
            digits = max(2, min(5, length - len(stem) - 1))
            number = (k + 1 if re.search("code|staff|employee", f) else 1000 + (stable(row.entity) % 700 + k * 37) % 8999)
            return f"{stem}-{number:0{min(3, digits)}d}"[:length] if length > len(stem) + 2 else str(number)[-length:]
        if s["format"] == "multiline" or length >= 100 or s["required"]:
            if not s["required"] and k % 2 and not re.search("text|description|question", f) and any(x["required"] and x["type"] != "boolean" for x in e["fields"].values()):
                return None
            told = words.sentences(row.entity, f)
            # The two languages of one text belong together.
            at = stable(row.entity + re.sub("_(ar|en)$", "", f)) + k
            return told[at % len(told)][pick]
        return None
