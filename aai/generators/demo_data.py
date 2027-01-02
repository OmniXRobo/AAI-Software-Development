"""Fills a running generated application with demo data that fits together: lists to choose from, master data, and transactions with
their lines, papers and steps.

It works only through the addresses of the application, as people do, so every check, permission and workflow applies and every record
has its history. What a table is and which tables need which is read from the definition of the application. The same application gets
the same data on the same day, and no model is needed. Only empty tables are filled: what people entered stays as it is."""

from __future__ import annotations

import json
import re
from collections import Counter, deque
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from ..engineering import rules
from . import definition
from . import demo_words as words
from .conformance import Client
from .demo_values import ACTIVE, BEGUN, NAMED, NEGATIVE, OTHER, SKIPPED, VEHICLE, Row, Values, distance, stable, text_of

STAFF = {"demo.officer": "Demo Officer", "demo.manager": "Demo Manager", "demo.director": "Demo Director", "demo.auditor": "Demo Auditor"}  # one enters, the others approve
BACK, AHEAD = 30, 14  # the days around today in which the transactions take place
TRIES, MOST = 8, 100
HAPPENED = re.compile(r"(^|_)(run|sign_in|sign_out|event|incident|feedback|completion|interruption|lost|departure|arrival|receipt|delivery|result|visit|usage|reading|count|break)(_|$)")
SELDOM = re.compile(r"incident|interruption|lost|replacement|change|correction|transfer|request|exception|deviation|block|restrict|closure|complaint|deci|error|archive")
LINE = re.compile(r"_(line|stop|station|item|weekday|weekda|hours|platform|service|equipment|departure|note|language|depot|course|check|reason|point|detail|member|odometer|measure)s?$")
DECIDED = re.compile(r"approv|reject|return|releas|authori|endorse|activat")  # steps of a second person
PAPER_FOR_VEHICLE = re.compile(r"registration|insurance|inspection", re.I)
PAPER = {"licence": "licen", "license": "licen", "medical": "medical", "permit": "permit|licen", "inspection": "inspection", "sickness": "medical", "experience": "contract"}


class Stopped(Exception):
    """A person stopped the work."""


class CannotFill(Exception):
    """Nothing can be filled, with the reason as a sentence."""


def _date_orders(bp: dict[str, Any], entity: str) -> list[tuple[str, str]]:
    """Pairs of times in this order, from the rules that refuse the other order."""
    out = []
    for r in definition.merged_rules(bp, entity).values():
        logic = r["logic"]
        if logic.get("then", {}).get("decision") != "deny":
            continue
        for leaf in rules._leaves(logic["when"]):
            if leaf.get("other") and leaf.get("op") in ("<", "<=", ">", ">=") and logic["inputs"].get(leaf["field"], {}).get("type") in ("date", "datetime"):
                pair = (leaf["other"], leaf["field"])
                out.append(pair if leaf["op"] in ("<", "<=") else pair[::-1])
    return out


class Filler:
    """``say(done, of, sentence)`` tells the progress; ``stopped()`` is asked between records; ``ask(tables)`` may give entries for lists that no word list knows.
    ``resume``: the run before was stopped, so the lines and steps that are missing in its own records are made as well."""

    def __init__(self, base: str, bp: dict[str, Any], admin: tuple[str, str], *, now: datetime | None = None, say: Callable[[int, int, str], None] = lambda *_: None,
                 stopped: Callable[[], bool] = lambda: False, ask: Callable[[dict[str, str]], dict[str, list[words.Pair]]] | None = None, resume: bool = False) -> None:
        self.resume = resume
        self.base, self.bp, self.app, self.admin = base, bp, definition.define(bp), admin
        self.entities: dict[str, dict[str, Any]] = self.app["entities"]
        self.now = now or datetime.now(ZoneInfo(self.app["timezone"])).replace(tzinfo=None, second=0, microsecond=0)
        self.say, self.stopped, self.ask = say, stopped, ask
        self.rows: dict[str, list[Row]] = {n: [] for n in self.entities}
        self.by_id: dict[tuple[str, int], Row] = {}
        self.kids: dict[tuple[str, int], list[Row]] = {}
        self.uses: Counter[tuple[str, str, int]] = Counter()
        self.moment: datetime | None = None  # when the record that is being written takes place
        self.links: dict[tuple[str, int], set[tuple[str, int]]] = {}  # records that one record names together
        self.had: dict[str, int] = {}
        self.why: dict[str, str] = {}
        self.steps: Counter[str] = Counter()
        self.stuck: dict[str, str] = {}
        self.lists = self._lists()
        self.values = Values(self.app, {n: _date_orders(bp, n) for n in self.entities}, lambda t, i: self.by_id.get((t, i)) if i else None, self.now, self.lists)
        self.automatic = {(e["fields"][m["link"]]["to"], m["action"]) for e in self.entities.values() for m in e.get("moves", []) if m.get("action")}
        self.automatic |= {(n, a) for e in self.entities.values() for s in e.get("steps", {}).values() for n, a in (s.get("below") or {}).items()}
        self.initial = {w["entity"]: w["initial"] for w in bp.get("workflows", {}).values()}
        # What other tables ask of a table before they take one of its records: present, or absent.
        self.needed: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        self.blocks: set[str] = set()
        self.shunned: dict[str, set[str]] = {}
        for n, e in self.entities.items():
            for c in e.get("checks", []):
                if c.get("at_least"):
                    self.needed.setdefault(c["table"], []).append((n, c))
                elif c["table"] != n and not any(w.get("plus") for w in c["where"]) and not re.search("equipment$", c["table"]):
                    self.blocks.add(c["table"])
                elif c["table"] != n:  # only some states of it are in the way
                    self.shunned.setdefault(c["table"], set()).update(v for w in c["where"] if w.get("field") == "sys_state" and w["op"] == "in" and not any(x.get("plus") for x in c["where"]) for v in w["value"])

    # --- what the tables are ------------------------------------------------------------------------------------------------
    def _lists(self) -> dict[str, list[words.Pair]]:
        out, open_ = {}, {}
        for n, e in self.entities.items():
            named = [f for f, s in e["fields"].items() if s["type"] == "text" and re.match(r"(name|title|label)(_en)?$|description$", f)]
            rest = [f for f, s in e["fields"].items() if f not in named and not (s["type"] in ("boolean", "integer") or re.search(r"_ar$|^code$|remark|description|color|colour|icon", f))]
            if not named or any(s["cascade"] for s in e["fields"].values()):
                continue
            if found := words.choices(n):
                if len(rest) <= 1 and not e["workflow"]:
                    out[n] = found
            elif not rest and not e["workflow"] and not re.search(r"(^|_)(city|area|station|depot|bus_type|vehicle_type)$", n):
                open_[n] = e["label"]
        got = (self.ask(open_) if self.ask and open_ else {}) or {}
        return out | {n: got.get(n) or words.unknown(n, label) for n, label in open_.items()}

    def _master(self, n: str) -> bool:
        e = self.entities[n]
        if n in self.lists or self.values.theme(n):
            return True
        return bool(NAMED.search(e["title"][0])) and not any(s["type"] == "datetime" and s["required"] for s in e["fields"].values()) and not re.search("subject|^title$", e["title"][0])

    def _count(self, n: str) -> int:
        theme = self.values.theme(n)
        if theme == "list":
            return len(self.lists[n])
        if theme:
            return {"city": 8, "place": 14 if "latitude" in self.entities[n]["fields"] else 6, "route": 8, "vehicle_type": len(words.VEHICLES), "vehicle_model": 7, "company": 12, "person": 16}[theme]
        if found := words.choices(n):
            return min(8, len(found))
        whole = [len(self.rows[s["to"]]) for s in self.entities[n]["fields"].values() if s["type"] == "reference" and s["required"] and s["to"] not in self.lists]
        if whole and not self.entities[n]["workflow"] and not self._about(n):
            return min(10, *whole)  # one rule or plan for each of them
        if self._master(n):
            return 16 if self.entities[n]["workflow"] else 8
        if re.search("subject|^title$", self.entities[n]["title"][0]) and not any(self.values.theme(s["to"]) == "route" for s in self.entities[n]["fields"].values() if s["type"] == "reference"):
            return 16
        return 24 if self.entities[n]["workflow"] and (self.entities[n]["children"] or self.entities[n]["number"]) and not self._about(n) else 10

    def _about(self, n: str) -> str:
        """The field that names the transaction with which this record deals, without being a part of it."""
        fields = self.entities[n]["fields"]
        return next((f for f, s in fields.items() if s["type"] == "reference" and not s["cascade"] and s["to"] != n and not SKIPPED.search(f) and not self._master(s["to"])
                     and self.entities[s["to"]]["workflow"] and any(x["type"] == "datetime" for x in self.entities[s["to"]]["fields"].values())), "")

    # --- the order ----------------------------------------------------------------------------------------------------------
    def order(self) -> list[tuple[str, str]]:
        """First what others need. A record goes through its workflow after its lines are there, and before another table needs it in a later state."""
        hard: dict[tuple[str, str], set[tuple[str, str]]] = {}
        soft: dict[tuple[str, str], set[tuple[str, str]]] = {}
        for n, e in self.entities.items():
            make, go = ("make", n), ("go", n)
            hard[make], soft[make], hard[go], soft[go] = set(), set(), {make}, set()
        for n, e in self.entities.items():
            up = self.values.parent(n)
            for f, s in e["fields"].items():
                if s["type"] != "reference" or s["to"] == n or s["write_roles"] == []:
                    continue
                if s["required"] and not s["given"]:
                    hard["make", n].add(("make", s["to"]))
                elif not SKIPPED.search(f):
                    soft["make", n].add(("make", s["to"]))
                if f == up:
                    soft["go", s["to"]] |= {("make", n), ("go", n)}
                    if n in self.needed or s["to"] in self._guarded(n):
                        hard["go", s["to"]].add(("make", n))
                elif self.entities[s["to"]]["workflow"] and not SKIPPED.search(f):
                    asks = any(c.get("field") == "sys_state" for c in s["choices"]) or any(c["table"] == s["to"] for c in e.get("checks", []))
                    (hard if asks and s["required"] else soft)["make", n].add(("go", s["to"]))
            for c in e.get("checks", []):
                if c["table"] != n:
                    soft["make", n] |= {("make", c["table"]), ("go", c["table"])}
            # A sheet that names the same driver as another sheet of the same journey waits for the assignment.
            for c in self.entities[self._of(n)]["children"] if up else []:
                other = c["entity"]
                if self.entities[other].get("bookings") and other != n and not e.get("bookings"):
                    soft["make", n].add(("make", other))
                if LINE.search(other) and not LINE.search(n):  # what happens at a stop comes after the stops
                    soft["make", n].add(("make", other))
                if e["fields"].get(up) and any(s["type"] == "reference" and s["to"] == other for s in e["fields"].values()):
                    soft["make", n].add(("make", other))
        out: list[tuple[str, str]] = []
        left, done, place = set(hard), set(), {x: i for i, x in enumerate(hard)}
        while left:
            free = [x for x in left if hard[x] <= done]
            pool = free or list(left)
            best = min(pool, key=lambda x: (len(hard[x] - done), len(soft[x] - done), place[x]))
            left.remove(best)
            done.add(best)
            out.append(best)
        return out

    def _guarded(self, n: str) -> set[str]:
        """The records above a line whose steps look at this line."""
        return {c["above"] for c in self.entities[n].get("checks", []) if c.get("above")}

    def _of(self, n: str) -> str:
        up = self.values.parent(n)
        return self.entities[n]["fields"][up]["to"] if up else ""

    # --- people -------------------------------------------------------------------------------------------------------------
    def _people(self) -> None:
        try:
            health = httpx.get(self.base + "/api/health", timeout=20, trust_env=False).json()
        except (httpx.HTTPError, ValueError) as e:
            raise CannotFill(f"The application does not answer at {self.base}. Deploy it to the test server first ({type(e).__name__}).") from e
        if str(health.get("blueprint") or "")[:12] != self.app["blueprint"][:12]:
            raise CannotFill("The application that runs was made from another version of the blueprint. Deploy it to the test server again, then fill it.")
        admin = Client(self.base, *self.admin)
        if not admin.token:
            raise CannotFill("The first password of the administrator does not work any more. The demo data agent uses only the trial password of the test server.")
        there = {u["username"]: u for u in admin.ask("GET", "users")[1]}
        roles = [{"role": k, "until": None} for k, r in admin.ask("GET", "meta")[1]["roles"].items() if not r.get("closed")]
        unit = None
        if any(e["scopes"] for e in self.entities.values()):
            units = admin.ask("GET", "units")[1]
            for kind, code, name, arabic in (("company", "DEMO", "Demo Company", "شركة تجريبية"), ("department", "DEMO-OPS", "Operations", "العمليات")):
                found = next((u for u in units if u["code"] == code), None)
                if not found:
                    status, units = admin.ask("POST", "units", {"kind": kind, "code": code, "name": name, "name_ar": arabic, "parent": unit})
                    if status != 200:
                        raise CannotFill(f"The unit of the demo people cannot be made: {units}")
                    found = next(u for u in units if u["code"] == code)
                unit = found["id"]
        limits = {"limits": {k["entity"]: [0] for k in self.app["data_limits"]}} if self.app.get("data_limits") else {}
        self.staff = []
        for i, (username, name) in enumerate(STAFF.items()):
            if username not in there:
                own = {"employee_no": f"DEMO{i + 1}"} if self.app.get("codes") else {}
                status, got = admin.ask("POST", "users", {"username": username, "name": name, "password": self.admin[1], "must_change": False, "active": True, "admin": False, "org": unit,
                                                          "roles": roles, **limits, **own})
                if status >= 300:
                    raise CannotFill(f"The account {username} cannot be made: {json.dumps(got, ensure_ascii=False)[:300]}")
            c = Client(self.base, username, self.admin[1])
            if not c.token:
                raise CannotFill(f"The account {username} is there, but the trial password does not open it.")
            self.staff.append(c)

    def _load(self) -> None:
        """What is in the application already. These records may be named by new ones."""
        c = self.staff[0]
        for n, e in self.entities.items():
            status, got = c.ask("GET", f"records/{n}", params={"size": 200})
            if status != 200:
                self.why[n] = "No role may read this table."
                continue
            self.had[n] = got["total"]
            if self.values.theme(n) == "person":
                self.values.people += got["total"]  # new people get other names
            for k, r in enumerate(sorted(got["items"], key=lambda r: r["id"])):
                row = Row(n, r["id"], r["values"], r["state"], r["version"], False, k=k)
                row.mine = self.resume and r.get("updated_by") in STAFF
                times = sorted(self.values.clock(v) for f, v in r["values"].items() if e["fields"][f]["type"] == "datetime" and v)
                if times:
                    row.start, row.end = times[0], times[-1]
                self._keep(row)
        for n in self.entities:
            for row in self.rows[n]:
                name = text_of(row, self.entities[n]).lower()
                at = next((p for p in [*((c[0], c[1], c[3], c[4]) for c in words.CITIES), *((a[0], a[1], a[3], a[4], a[5]) for a in words.AREAS)] if p[0].lower() in name), None)
                if at and self.values.theme(n) in ("city", "place"):
                    row.places = [at]
                if row.mine and self.entities[n]["workflow"]:
                    row.goal = self.goal(n, row.k, None if self._master(n) else row.start, row.end, row.parent)

    def _keep(self, row: Row) -> None:
        self.rows[row.entity].append(row)
        self.by_id[row.entity, row.id] = row
        up = self.values.parent(row.entity)
        if up and row.values.get(up):
            row.parent = self.by_id.get((self._of(row.entity), row.values[up]))
            self.kids.setdefault((self._of(row.entity), row.values[up]), []).append(row)
        for f, s in self.entities[row.entity]["fields"].items():
            if s["type"] == "reference" and row.values.get(f):
                self.uses[row.entity, f, row.values[f]] += 1
        named = {(s["to"], row.values[f]) for f, s in self.entities[row.entity]["fields"].items() if s["type"] == "reference" and row.values.get(f) and s["to"] not in self.lists and not SKIPPED.search(f)}
        for x in named:
            self.links.setdefault(x, set()).update(named - {x})

    # --- workflows ----------------------------------------------------------------------------------------------------------
    def _ways(self, n: str, start: str) -> dict[str, list[str]]:
        """Every state that people can reach and the steps to it. A state such as cancelled is an end and never on the way."""
        flow, out = self.entities[n]["workflow"], {start: []}
        todo = deque([start])
        while todo:
            at = todo.popleft()
            if NEGATIVE.search(at) and at != start:
                continue
            for t, s in sorted(flow["transitions"].items(), key=lambda x: bool(NEGATIVE.search(x[0]))):
                if at in s["from"] and s["to"] not in out and (n, t) not in self.automatic:
                    out[s["to"]] = [*out[at], t]
                    todo.append(s["to"])
        return out

    def _states_on(self, n: str, start: str, way: list[str]) -> list[str]:
        return [self.entities[n]["workflow"]["transitions"][t]["to"] for t in way]

    def goal(self, n: str, k: int, start: datetime | None, end: datetime | None, parent: Row | None) -> str:
        """The state in which this record shall end: by its time, and now and then a cancelled or refused one."""
        flow = self.entities[n]["workflow"]
        if not flow:
            return ""
        first = self.initial.get(n) or next(iter(flow["states"]))
        ways = {s: w for s, w in self._ways(n, first).items() if s not in self.shunned.get(n, ())}
        good = [s for s in ways if not NEGATIVE.search(s)] or [first]
        bad = sorted((s for s in ways if NEGATIVE.search(s) and s != first), key=lambda s: "cancel" not in s)
        turn = k // 6
        odd = lambda states: states[0 if turn % 2 == 0 else 1 + turn // 2 % (len(states) - 1) if len(states) > 1 else 0]  # noqa: E731
        if "cancel" in n and parent and not re.search("cancel", parent.goal):
            return next((s for s in bad if "refus" in s or "reject" in s), first)
        asked = [v for m, c in self.needed.get(n, []) for w in c["where"] if w.get("field") == "sys_state" for v in (w["value"] if isinstance(w.get("value"), list) else [w.get("value")])]
        asked += [v for e in self.entities.values() for s in e["fields"].values() if s["type"] == "reference" and s["to"] == n for w in s["choices"] if w.get("field") == "sys_state"
                  for v in (w["value"] if isinstance(w.get("value"), list) else [w.get("value")])]
        wanted = next((s for s in asked if s in ways), None) or next((s for s in good if ACTIVE.search(s) and not re.match("open", s)), None)
        unusual = k % 6 == 5
        if self._master(n) and not (start and start > self.now and n in self.blocks):
            if unusual and bad:
                return odd(bad)
            return first if k % 16 == 14 and first != wanted else wanted or good[-1]
        begun = {s for s, way in ways.items() if any(BEGUN.search(x) for x in self._states_on(n, first, way))}
        if parent and NEGATIVE.search(parent.goal) and not self._master(parent.entity) and not re.search("cancel|refus|reject", n):
            return first
        if start and start > self.now:
            bad, good = [s for s in bad if s not in begun], [s for s in good if s not in begun]
            if unusual and bad:
                return odd(bad)
            return good[-1] if k % 3 else good[(k // 3) % len(good)]
        if unusual and bad:
            return odd(bad)
        if not start:
            return good[k % len(good)]
        if end and end > self.now and len(good) > 2:
            going = [s for s in good if s in begun] or good
            return going[len(going) // 2]
        if end and end > self.now and len(good) == 2:
            return good[0]
        late = [s for s in good if not re.search("archiv", s)]
        return good[-1] if k % 4 == 0 and start < self.now - timedelta(days=7) else late[-1]

    def advance(self, row: Row) -> None:
        """Takes a record step by step to its goal. The officer makes the step, the manager approves. What is refused leaves it where it is."""
        n, flow = row.entity, self.entities[row.entity]["workflow"]
        way = self._ways(n, row.state).get(row.goal, [])
        for t in way:
            self._pause()
            self._inspected(row, t)
            step, spec = flow["transitions"][t], self.entities[n].get("steps", {}).get(t) or {}
            comment = self._remark(n, t, row.k)
            body: dict[str, Any] = {"comment": comment if step["comment"] or step["approvals"] else ""}
            if wanted := [f for f in {*spec.get("fields", []), *spec.get("required", [])} if row.values.get(f) in (None, "")]:
                got = self._write(row.entity, row, wanted)
                body["values"] = {f: v for f, v in got.items() if f in wanted}
                # A step asks only for ticks that mean yes: "same as on the document".
                body["values"] |= {f: True for f in wanted if self.entities[n]["fields"][f]["type"] == "boolean"}
            status, got = 0, {}
            for c in self.staff[1:] + self.staff[:1] if DECIDED.search(t) else self.staff:
                status, got = self._act(c, row, t, body)
                if status != 403:
                    break
            for _ in range(6):
                if status != 200 or not got.get("pending") or got.get("state") == step["to"]:
                    break
                for c in reversed(self.staff):
                    status, got = self._act(c, row, "approve", {"comment": "Approved."})
                    if status == 200:
                        break
            if status != 200 or got.get("state") != step["to"]:
                self.stuck.setdefault(f"{n}: {t}", _told(got))
                return
            self.steps[n] += 1

    def _inspected(self, row: Row, t: str) -> None:
        """What a step asks for about this record and one of its lines: the inspection of the vehicle that is there now."""
        for line in list(self.kids.get((row.entity, row.id), [])):
            for c in self.entities[line.entity].get("checks", []):
                up = self.values.parent(line.entity)
                mine = [f for f, x in c["match"].items() if x == up]
                if c.get("above") != row.entity or t not in c.get("above_steps", []) or not c.get("only_steps") or not mine or len(c["match"]) != 2:
                    continue
                other = next(f for f in c["match"] if f not in mine)
                about = self.by_id.get((self.entities[c["table"]]["fields"][other]["to"], line.values.get(c["match"][other])))
                if about and not any(r.values.get(mine[0]) == row.id and r.values.get(other) == about.id for r in self.rows[c["table"]]):
                    self.create(c["table"], row.k, None, row.start, None, {mine[0]: row, other: about})

    def _act(self, c: Client, row: Row, action: str, body: dict[str, Any]) -> tuple[int, Any]:
        status, got = c.ask("POST", f"records/{row.entity}/{row.id}/actions/{action}", {"version": row.version, "to": "", **body})
        if status == 409 and _code(got) == "conflict":  # a step of another record changed it
            status, seen = c.ask("GET", f"records/{row.entity}/{row.id}")
            if status == 200:
                row.version, row.state, row.values = seen["version"], seen["state"], seen["values"]
                status, got = c.ask("POST", f"records/{row.entity}/{row.id}/actions/{action}", {"version": row.version, "to": "", **body})
        if status == 200:
            row.version, row.state = got["version"], got["state"]
            row.values = got.get("values") or row.values
        return status, got

    def _remark(self, n: str, t: str, k: int) -> str:
        if NEGATIVE.search(t) or re.search("block|deact|correct", t):
            return ["Planned at the wrong time, a new record follows.", "Not needed any more.", "The information is not complete.", "Changed after a talk with the department."][k % 4]
        return ["Checked and complete.", "Everything is in order.", "Agreed with the supervisor."][k % 3]

    # --- records ------------------------------------------------------------------------------------------------------------
    def _write(self, n: str, row: Row, only: list[str]) -> dict[str, Any]:
        refs = {f: self.by_id[s["to"], row.values[f]] for f, s in self.entities[n]["fields"].items() if s["type"] == "reference" and (s["to"], row.values.get(f)) in self.by_id}
        blank = Row(n, row.id, {}, row.state, goal="", start=row.start, end=row.end, person=row.person, places=row.places, parent=row.parent, k=row.k)
        out = self.values.write(blank, refs, [], 0)
        for f in only:
            s = self.entities[n]["fields"][f]
            if s["type"] == "reference" and (found := self._choose(n, f, s, refs, row.parent, row.k, 0, {f: r.id for f, r in refs.items()})):
                out[f] = found.id
        return out

    def _allowed(self, r: Row, s: dict[str, Any]) -> bool:
        for c in s["choices"]:
            if c.get("path") or c.get("value") is None and c["op"] in ("=", "!=", "in", "not_in"):
                continue
            v, w = r.state if c["field"] == "sys_state" else r.values.get(c["field"]), c.get("value")
            if c["op"] == "=" and v != w or c["op"] == "!=" and v == w or c["op"] == "in" and v not in w or c["op"] == "not_in" and v in w:
                return False
        return True

    def _around(self, r: Row | None, depth: int = 2) -> dict[str, set[int]]:
        """The records to which a record leads, by table: the depot, the vehicle and its type. Plain lists say nothing about what belongs together."""
        out: dict[str, set[int]] = {}
        if r is None or depth < 0:
            return out
        out[r.entity] = {r.id}
        for f, s in self.entities[r.entity]["fields"].items():
            if s["type"] == "reference" and r.values.get(f) and s["to"] not in self.lists and not SKIPPED.search(f):
                for t, ids in self._around(self.by_id.get((s["to"], r.values[f])), depth - 1).items():
                    out.setdefault(t, set()).update(ids)
        return out

    def _choose(self, n: str, f: str, s: dict[str, Any], refs: dict[str, Row], parent: Row | None, k: int, variant: int, values: dict[str, Any], offered: set[int] | None = None,
                person: dict[str, str] | None = None, avoid: set[int] = frozenset()) -> Row | None:
        fields, to = self.entities[n]["fields"], s["to"]
        pool = [r for r in self.rows[to] if (offered is None or r.id in offered) and r.id not in avoid and self._allowed(r, s)
                and all(values.get(a) and r.values.get(b) == values[a] for a, b in s["filter_by"].items())]
        # Another field of this form is chosen from what belongs to this one, so take one that has some.
        for g, x in fields.items():
            if x["type"] == "reference" and f in x["filter_by"] and (x["required"] or to not in self.lists) and g not in refs:
                have = {r.values.get(x["filter_by"][f]) for r in self.rows[x["to"]] if self._allowed(r, x)}
                pool = [r for r in pool if r.id in have] or (pool if not x["required"] else [])
        if not pool:
            return None
        theme = self.values.theme(to)
        spec = self.entities[to]
        if theme == "list":
            return self._from_list(n, f, pool, spec, k + variant, person, parent, refs)
        around: dict[str, set[int]] = {}
        near = [parent, *refs.values(), *(self.kids.get((parent.entity, parent.id), []) if parent else [])]
        for r in near:
            if r is not None and r.entity != n:
                for t, ids in self._around(r).items():
                    around.setdefault(t, set()).update(ids)
        own = {r.id for g, r in refs.items() if r.entity == to and g != f}
        other = OTHER.search(f) and any(self.entities[n]["fields"][g]["to"] == to for g in fields if g != f and fields[g]["type"] == "reference") or re.match("(new|to|other|replacement)_", f)
        happened = (HAPPENED.search(n) or SELDOM.search(n)) and not self.values.parent(n)
        cancelling = re.search("cancel", n)
        stops = [r for r in (self.kids.get((parent.entity, parent.id), []) if parent else []) if r.entity != n and r.spot and r.start and LINE.search(r.entity)] if self.moment and theme == "place" else []
        here = min(stops, key=lambda r: abs(r.start - self.moment)) if stops else None
        anchors = [r for r in [parent, *refs.values()] if r is not None and r.entity != to and r.entity not in self.lists and not (self._master(to) and self._master(r.entity))]
        ends = near_ends = None
        if theme in ("place", "city") and (two := next((r.places for r in near if r is not None and len(r.places) > 1), None)):
            ends = two
            near_ends = two[0] if re.search("origin|start|departure|first", f) else two[-1] if re.search("destination|end|arrival|last", f) else None
        beside = {i for r in (self.kids.get((parent.entity, parent.id), []) if parent else []) if r.entity != n for g, i in r.values.items() if self.entities[r.entity]["fields"].get(g, {}).get("to") == to}
        words_ = PAPER.get(next((w for w in PAPER if w in n), ""), "")

        def score(r: Row) -> float:
            v = 0.0
            if r.id in around.get(to, ()):
                v += -6 if other else 8
            v -= 20 if r.id in own or r.id in beside and "replacement" in n else 0
            if ends and r.places:
                v -= (distance(near_ends, r.places[0]) if near_ends else min(distance(p, r.places[0]) for p in ends)) / (3 if near_ends else 10)
            if theme == "vehicle_type" and self.values.theme(n) == "vehicle_model" and not any(self.values.theme(s["to"]) == "vehicle_model" for s in fields.values() if s["type"] == "reference"):
                v += 9 if r.k == k % len(words.VEHICLES) else 0
            for t, ids in self._around(r).items():
                if t != to and t in around:
                    v += 2 if ids & around[t] else -1
            v += 6 if here and r.id in here.values.values() and r.spot == here.spot else 0
            for a in anchors:
                beside_ = self.links.get((to, r.id), set())
                if (a.entity, a.id) in beside_:
                    v += -6 if other else 6
                elif any(t == a.entity for t, _ in beside_):
                    v -= 3
            v -= 8 if NEGATIVE.search(r.state) and not cancelling else 0
            v += 2 if ACTIVE.search(r.state) else 0
            if happened and r.start:
                v += 3 if r.start <= self.now and not NEGATIVE.search(r.goal) else -5
            if words_ and any(re.search(words_, text_of(x, self.entities[x.entity]), re.I) for g, i in r.values.items() if spec["fields"].get(g, {}).get("type") == "reference" and (x := self.by_id.get((spec["fields"][g]["to"], i)))):
                v += 5
            return v - self.uses[n, f, r.id] * (1.5 if n in self.needed or self.entities[n].get("bookings") else .8)

        ranked = sorted(pool, key=lambda r: (-round(score(r), 1), (stable(f"{n}.{f}.{r.id}") + k * 7919) % 101, r.id))
        return ranked[(variant if variant < len(ranked) else variant % len(ranked))]

    def _from_list(self, n: str, f: str, pool: list[Row], spec: dict[str, Any], k: int, person: dict[str, str] | None, parent: Row | None, refs: dict[str, Row]) -> Row:
        def find(pattern: str) -> Row | None:
            return next((r for r in pool if re.search(pattern, text_of(r, spec), re.I)), None)

        if person and re.search("gender|sex$", f) and (r := find(f"^{person['gender']}$")):
            return r
        if person and re.search("nation|citizen", f) and (r := find(person["nation"])):
            return r
        if person and "language" in f and (r := find({"India": "Hindi", "Pakistan": "Urdu", "Philippines": "Filipino", "Bangladesh": "Bengali"}.get(person["nation"], "Arabic"))):
            return r
        place = next((r.spot or r.places[0] for r in [*refs.values(), parent] if r is not None and (r.spot or r.places)), None)
        if self.values.theme(n) == "city":
            c = words.CITIES[len(self.rows[n]) % len(words.CITIES)]
            place = (c[0], c[1], c[3], c[4])
        if "emirate" in f and place and (r := find(words.near(place)[6] or "-")):
            return r
        if re.search("countr", f) and (r := find(words.near(place)[5] if place else "United Arab Emirates")):
            return r
        above = " ".join(text_of(r, self.entities[r.entity]) for r in refs.values())
        if "fuel" in f:
            r = find("electric") if "Electric" in above else pool[k % len(pool)]
            return r if r and ("Electric" in above or "lectric" not in text_of(r, spec)) else find("diesel") or pool[0]
        if "transmission" in f:
            return (find("single speed") if "Electric" in above else find("automatic")) or pool[k % len(pool)]
        if "department" in f and re.search("driver|crew|operator", n) and (r := find("operation|transport")):
            return r
        if "purpose" in f:
            return pool[0] if k % 4 else pool[(k // 4) % len(pool)]
        if "weekday" in pool[0].entity or "day_of_week" in f or "employment" in f and k % 4:
            return pool[0]
        if re.search("licen[cs]e_type|licen[cs]e_class", f) and VEHICLE.search(" ".join(self.entities)) and (r := find("heavy bus")):
            return find("light bus") or r if k % len(words.VEHICLES) == 2 and self.values.theme(n) == "vehicle_type" else r
        if re.search("document_type|paper", f):
            about = self._of(n) or n
            fit = [r for r in pool if bool(PAPER_FOR_VEHICLE.search(text_of(r, spec))) == bool(VEHICLE.search(about) and self.values.theme(about) != "person")]
            return (fit or pool)[k % len(fit or pool)]
        if re.search("result|decision|outcome|fitness", f):
            return pool[0] if k % 9 != 5 else pool[1 % len(pool)]
        if re.search("severity|priority", f):
            return pool[[1, 0, 1, 2, 1, 0][k % 6] % len(pool)]
        if re.search("status|state$", f):
            return pool[0] if k % 6 else pool[k % len(pool)]
        return pool[k % len(pool)]

    def create(self, n: str, k: int, parent: Row | None = None, start: datetime | None = None, end: datetime | None = None, fixed: dict[str, Row] | None = None, leg: tuple[float, int] | None = None) -> Row | None:
        """One record. After a refusal it tries other times and other records, and says in the end why there is none."""
        e, up = self.entities[n], self.values.parent(n)
        about = self._about(n)
        for variant in range(TRIES):
            self._pause()
            self.moment = start
            refs: dict[str, Row] = {up: parent} if up and parent else {}
            refs |= fixed or {}
            theme = self.values.theme(n)
            person = words.person(self.values.people) if theme == "person" else (parent.person if parent else None)
            fields = {f: s for f, s in e["fields"].items() if s["type"] == "reference" and f not in refs and s["write_roles"] != [] and not s["given"]}
            late = [f for f, s in fields.items() if s.get("period")]
            waiting = [f for f in fields if f not in late]
            missing = ""
            while waiting:
                f = next((f for f in waiting if not any(a in waiting for a in fields[f]["filter_by"])), waiting[0])
                waiting.remove(f)
                s = fields[f]
                if not s["required"] and (s["to"] == n or SKIPPED.search(f) or variant == TRIES - 1 or f == about and k % 7 == 6 or re.search("reason", f) and not re.search("cancel|replace|correct|incident|interrupt|defect", n)):
                    continue
                avoid = self._taken(n, f, s, up, parent, refs)
                found = self._choose(n, f, s, refs, parent, k, variant if f != about else variant // 2, {g: r.id for g, r in refs.items()}, None, person, avoid)
                if found:
                    refs[f] = found
                elif s["required"]:
                    missing = f"{s['label']}: there is no record of {self.entities[s['to']]['plural']} to choose"
                    break
            if missing:
                self.why.setdefault(n, missing)
                if not s["filter_by"]:
                    return None
                continue
            deal = refs.get(about) if about else None
            began, ends = (deal.start, deal.end) if deal and deal.start and (not start or parent and self._master(parent.entity) and n not in self.blocks) else (start, end)
            if stop := next((r for r in refs.values() if parent and r.parent is parent and r.start), None):  # it happens at this stop
                began, ends = stop.start + timedelta(minutes=5), None
            some = (self.now - timedelta(days=1 + (k * 5) % BACK)).replace(hour=6 + (k * 5) % 14, minute=(k % 2) * 30)
            row = self.values.begin(n, k, parent, began or some, ends, refs, [])
            row.leg = leg
            row.goal = self.goal(n, k, None if self._master(n) and not start else began, row.end, parent)
            row.values = {f: r.id for f, r in refs.items()}
            values = self.values.write(row, refs, self.kids.get((parent.entity, parent.id), []) if parent else [], variant)
            for f in late:
                s = fields[f]
                if not s["required"] and (SKIPPED.search(f) or variant == TRIES - 1):
                    continue
                status, got = self.staff[0].ask("GET", f"options/{n}/{f}", params={"parents": json.dumps(values)})
                offered = {o["id"] for o in got} if status == 200 and isinstance(got, list) else set()
                if found := self._choose(n, f, s, refs, parent, k, variant, values, offered, person, self._taken(n, f, s, up, parent, refs)):
                    refs[f], values[f] = found, found.id
            for m, c in self.needed.get(n, []):  # what a later step asks of this record itself
                if m == n and c["match"] == {"id": "id"}:
                    values |= {w["field"]: True for w in c["where"] if w.get("value") is True and w.get("field") in e["fields"] and e["fields"][w["field"]]["write_roles"] != []}
            if variant == TRIES - 1:
                values = {f: v for f, v in values.items() if e["fields"][f]["required"]}
            who = self.staff[(k + variant) % len(self.staff)] if e.get("person_days") else self.staff[0]  # nobody is away twice at the same time
            status, got = who.ask("POST", f"records/{n}", {"values": values})
            if status == 201:
                row.id, row.version, row.state, row.values = got["id"], got["version"], got["state"], got["values"]
                if self._master(n) and not start:
                    row.start = row.end = None  # it lasts, so its lines have times of their own
                self._keep(row)
                self.why.pop(n, None)
                return row
            self.why[n] = _told(got)
            if status == 403 or _code(got) == "locked":
                return None
        return None

    def _taken(self, n: str, f: str, s: dict[str, Any], up: str, parent: Row | None, refs: dict[str, Row]) -> set[int]:
        """What the lines beside this one have already: a journey does not stop twice at one station."""
        out: set[int] = set()
        if parent and (any(f in u for u in self.entities[n]["unique"]) or s["to"] in self.lists or LINE.search(n)):
            out = {r.values.get(f) for r in self.kids.get((parent.entity, parent.id), []) if r.entity == n and r.values.get(f)}
            if len(out) >= len(self.rows[s["to"]]):
                out = set()
        if not parent and self._count(n) == len(self.rows[s["to"]]) and s["required"] and s["to"] not in self.lists:
            out = {r.values.get(f) for r in self.rows[n]}
        for u in self.entities[n]["unique"]:
            if f in u and not (up and up in u):
                rest = [g for g in u if g != f]
                if all(self.entities[n]["fields"][g]["type"] == "reference" and g in refs for g in rest):
                    out |= {r.values.get(f) for r in self.rows[n] if all(r.values.get(g) == refs[g].id for g in rest)}
        return out

    # --- how many, and for which record above ------------------------------------------------------------------------------
    def make(self, n: str) -> None:
        e = self.entities[n]
        if n not in self.had or self.had[n] and not (self.resume and self.values.parent(n)):
            return
        if not e["access"]["create"]:
            self.why[n] = "No role may enter records here: the application fills this table itself."
            return
        if up := self.values.parent(n):
            self._lines(n, e["fields"][up]["to"])
            return
        count, master = self._count(n), self._master(n)
        pairs = self._pairs(n) if self.values.theme(n) == "route" else []
        for k in range(count):
            start = None
            if not master and not self._about(n) or n in self.blocks:
                at = self._day(k, count)
                if n in self.blocks:  # a vehicle in the workshop or a person on leave is not needed on a journey at that time
                    at = self.now + timedelta(days=(AHEAD + 5 + k) if k % 3 else -(BACK + 15 + k))
                start = at.replace(hour=6 + (k * 5) % 14, minute=(k % 2) * 30)
            if self.create(n, k, start=start, fixed=pairs[k] if k < len(pairs) else None) is None and k - len(self.rows[n]) >= 4:
                break

    def _pairs(self, n: str) -> list[dict[str, Row]]:
        """The two ends of each route: between the first cities and there and back, no way twice."""
        fields = [f for f, s in self.entities[n]["fields"].items() if s["type"] == "reference" and self.values.theme(s["to"]) in ("city", "place")]
        ends = sorted(fields, key=lambda f: bool(re.search("destination|(^|_)(to|end|arrival|last|drop)(_|$)", f)))
        if len(ends) < 2 or self.entities[n]["fields"][ends[0]]["to"] != self.entities[n]["fields"][ends[-1]]["to"]:
            return []
        good = [r for r in self.rows[self.entities[n]["fields"][ends[0]]["to"]] if r.places and not NEGATIVE.search(r.state)]
        found = [(i + j, i, a, b) for i, a in enumerate(good) for j, b in enumerate(good) if i < j and distance(a.places[0], b.places[0]) > 20]
        return [{ends[0]: x, ends[-1]: y} for *_, a, b in sorted(found, key=lambda x: x[:2]) for x, y in ((a, b), (b, a))]

    def _day(self, k: int, count: int) -> datetime:
        """Spread over the days around today, today included."""
        return self.now + timedelta(days=round(-BACK + (BACK + AHEAD) * ((k * 7) % count) / max(1, count - 1))) if k else self.now

    def _lines(self, n: str, above: str) -> None:
        e = self.entities[n]
        parents = [p for p in self.rows[above] if p.state not in self.entities[above]["locked_states"] and (p.ours or p.mine)]
        if not parents:
            self.why[n] = f"There is no record of {self.entities[above]['plural']} that takes lines in its state."
            return
        needs = [c for m, c in self.needed.get(n, []) if c["table"] == n]
        tail = n.removeprefix(above)
        always = bool(needs) or bool(e.get("bookings")) or any(
            s["required"] and s["to"] == n for m in (c["entity"] for c in self.entities[above]["children"]) if self.needed.get(m) for s in self.entities[m]["fields"].values() if s["type"] == "reference")
        cover = next((w["field"] for c in needs for w in c["where"] if w.get("path") and e["fields"].get(w["field"], {}).get("type") == "reference"), "")
        made = 0
        limit = max(MOST, 5 * len(parents)) if always else MOST
        chosen = [p for i, p in enumerate(parents) if always or self._fits(n, tail, p, i)]
        if len(chosen) < 3:
            calm = [p for p in parents if p not in chosen and not NEGATIVE.search(p.goal) and (not HAPPENED.search(tail) or p.start is None or p.start <= self.now)]
            chosen += (calm or [p for p in parents if p not in chosen])[:3 - len(chosen)]
        if self.had[n]:  # only where the run before stopped
            chosen = [p for p in chosen if not any(r.entity == n for r in self.kids.get((above, p.id), []))]
        failed = 0
        for p in chosen:
            for i, (start, end, fixed, *leg) in enumerate(self._shape(n, tail, p, cover, made)):
                if made >= limit:
                    return
                if self.create(n, made if not cover else i, p, start, end, fixed, leg[0] if leg else None):
                    made += 1
                else:
                    failed += 1
            if failed >= 6 and not made:
                return

    def _fits(self, n: str, tail: str, p: Row, i: int) -> bool:
        past = p.start is None or p.start <= self.now
        off = bool(NEGATIVE.search(p.goal))
        if re.search("cancel", tail):
            return bool(re.search("cancel", p.goal))
        if n in self.blocks:
            return i % 5 == 3
        if self.entities[p.entity]["workflow"] and not self._master(p.entity):
            begun = bool(BEGUN.search(p.goal))
            if HAPPENED.search(tail) and not (past and begun and not off):
                return False
            if re.search("archive", tail):
                return bool(re.search("archiv", p.goal))
            flow = self._ways(p.entity, self.initial.get(p.entity, ""))
            passed = " ".join([p.goal, *self._states_on(p.entity, p.goal, flow.get(p.goal, []))])
            if re.search("approv|authoriz|permit", tail) and not re.search("(^| )(approved|authori[sz]ed|rejected)", passed) or re.search("validation|review", tail) and p.goal == self.initial.get(p.entity):
                return False
        if LINE.search(n) and "lost" not in tail:
            return True
        if SELDOM.search(tail):
            return i % 4 == 1
        if HAPPENED.search(tail):
            return True
        return self._master(p.entity) or i % 2 == 0 or not off and re.search("approv|validation|authoriz", tail) is not None

    def _shape(self, n: str, tail: str, p: Row, cover: str, made: int) -> list[tuple[datetime | None, datetime | None, dict[str, Row]]]:
        """The lines of one record: when each takes place and what is certain about it."""
        e = self.entities[n]
        start, end = p.start, p.end
        if n in self.blocks:
            sudden = re.search("sick|stop|breakdown|accident|defect|block", n)
            day = self.now + timedelta(days=-1 if made % 3 == 1 else (AHEAD + 4 + made * 2) if made % 3 and not sudden else -(BACK + 12 + made * 2))
            day = day.replace(hour=8, minute=0)
            return [(day, day + timedelta(days=3) if sudden else None, {})]
        if cover:
            return [(start, end, {cover: r}) for r in self.rows[e["fields"][cover]["to"]] if not NEGATIVE.search(r.state)][:8]
        if places := self._stops(n, p):
            return places
        if any("document_type" in f for f in e["fields"]):
            kinds = self.rows[next(s["to"] for f, s in e["fields"].items() if "document_type" in f)]
            vehicle = bool(VEHICLE.search(p.entity)) and self.values.theme(p.entity) != "person"
            fit = [r for r in kinds if bool(PAPER_FOR_VEHICLE.search(text_of(r, self.entities[r.entity]))) == vehicle] or kinds
            field = next(f for f in e["fields"] if "document_type" in f)
            return [(start, end, {field: r}) for r in fit[:5]]
        count = 1
        if LINE.search(n) and not re.search("depot|note|check_$|lost", tail):
            count = 2 + (made + p.k) % 2
            if re.search("hours", tail):
                count = 7
        if "event" in tail:
            count = 2
        if not start and re.search("clos|restrict|limit|block", tail):
            day = (self.now - timedelta(days=1 + (made * 11) % BACK)).replace(hour=8, minute=0)
            return [(day, day + timedelta(days=3), {})]
        if not start:
            return [(self.now.replace(hour=7 + (made + i) % 12, minute=0) - timedelta(days=2 + (made * 11) % BACK + 25 * i), None, {}) for i in reversed(range(count))]
        long = (end - start) if end else timedelta(hours=1)
        return [(start + long * (i / count), start + long * ((i + 1) / count), {}) for i in range(count)]

    def _stops(self, n: str, p: Row) -> list[tuple[datetime | None, datetime | None, dict[str, Row]]]:
        """The places on the way from one end to the other: as the route has them, or the first, one between and the last."""
        fields = self.entities[n]["fields"]
        f = next((f for f, s in fields.items() if s["type"] == "reference" and s["required"] and not s["cascade"] and self.values.theme(s["to"]) in ("place", "city")), "")
        if not f or len(p.places) < 2 or not (LINE.search(n) or any(s.get("numbered") for s in fields.values())) or not re.search("stop|station|city|place|leg", n.removeprefix(p.entity)):
            return []
        to = fields[f]["to"]
        rows: list[Row] = []
        for g, s in self.entities[p.entity]["fields"].items():
            route = self.by_id.get((s["to"], p.values.get(g))) if s["type"] == "reference" else None
            for x in self.kids.get((route.entity, route.id), []) if route else []:
                h = next((h for h, y in self.entities[x.entity]["fields"].items() if y["type"] == "reference" and y["to"] == to and y["required"] and not y["cascade"]), "")
                if h and x.values.get(h) and re.search("stop|station|city|place|leg", x.entity.removeprefix(route.entity)):
                    rows.append(self.by_id[to, x.values[h]])
            if rows:
                break
        good = [r for r in self.rows[to] if r.places and not NEGATIVE.search(r.state)]
        if not rows and len(good) >= 2:
            first = min(good, key=lambda r: (distance(r.places[0], p.places[0]), r.id))
            last = min((r for r in good if r is not first), key=lambda r: (distance(r.places[0], p.places[-1]), r.id))
            whole = distance(first.places[0], last.places[0])
            between = [r for r in good if r not in (first, last) and min(distance(first.places[0], r.places[0]), distance(r.places[0], last.places[0])) > 12
                       and distance(first.places[0], r.places[0]) + distance(r.places[0], last.places[0]) < whole * 1.15]
            rows = [first, *sorted(between, key=lambda r: distance(first.places[0], r.places[0]))[:1 + p.k % 2], last]
        out, whole = [], sum(distance(a.places[0], b.places[0]) for a, b in zip(rows, rows[1:], strict=False) if a.places and b.places) or 1
        gone = back = 0.0
        full = (p.end - p.start).total_seconds() / 60 if p.start and p.end else whole / 75 * 60 + 15
        for i, r in enumerate(rows):
            if i and r.places and rows[i - 1].places:
                gone += distance(rows[i - 1].places[0], r.places[0])
            at = p.start + (p.end - p.start) * (gone / whole) if p.start and p.end else None
            out.append((at, at + timedelta(minutes=10) if at else None, {f: r}, (round(gone - back, 1), round((gone - back) / whole * full))))
            back = gone
        return out

    # --- the whole ----------------------------------------------------------------------------------------------------------
    def _pause(self) -> None:
        if self.stopped():
            raise Stopped

    def run(self) -> dict[str, Any]:
        self._people()
        self._load()
        todo, stopped = self.order(), False
        try:
            for i, (what, n) in enumerate(todo):
                if what == "make":
                    self.make(n)
                    if self.rows[n] and not self.had.get(n):
                        self.say(i + 1, len(todo), f"{self.entities[n]['plural']}: {len(self.rows[n])}")
                elif self.entities[n]["workflow"]:
                    for row in [r for r in self.rows[n] if (r.ours or r.mine) and r.goal and r.goal != r.state]:
                        self.advance(row)
        except Stopped:
            stopped = True
        return self.report(stopped)

    def report(self, stopped: bool = False) -> dict[str, Any]:
        tables = {}
        for n, e in self.entities.items():
            made = [r for r in self.rows[n] if r.ours]
            tables[n] = {"label": e["plural"], "label_ar": e["plural_ar"], "before": self.had.get(n, 0), "made": len(made), "states": dict(Counter(r.state for r in made if r.state)),
                         "why": "" if made or self.had.get(n) else self.why.get(n, "Not reached.")}
        return {"stopped": stopped, "at": self.now.isoformat(), "blueprint": self.app["blueprint"], "made": sum(t["made"] for t in tables.values()), "steps": sum(self.steps.values()),
                "filled": sum(bool(t["made"]) for t in tables.values()), "kept": sum(bool(t["before"]) for t in tables.values()), "empty": [n for n, t in tables.items() if not t["made"] and not t["before"]],
                "tables": tables, "refused_steps": self.stuck}


def _code(got: Any) -> str:
    return got.get("error", {}).get("code", "") if isinstance(got, dict) else ""


def _told(got: Any) -> str:
    error = got.get("error", {}) if isinstance(got, dict) else {}
    fields = ", ".join(f"{f}: {c}" for f, c in (error.get("fields") or {}).items())
    return f"{error.get('code', '')}: {error.get('message', '')}{f' ({fields})' if fields else ''}"[:300] if error else str(got)[:300]
