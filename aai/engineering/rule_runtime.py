"""What a business rule does when it runs. Python only, no other file needed: AAI uses it itself and writes it next to the
Python code it generates. The JavaScript and Java versions (rule_code.py) must give the same answers.

Values are compared as canonical text: numbers as plain decimals ("1100.5"), dates as 2026-12-24, times as
2026-12-24T09:30:00, yes/no as "true" and "false". None means empty. A comparison with an empty value is never true."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal, localcontext

NUMBER = re.compile(r"[+-]?[0-9]{1,30}(\.[0-9]{1,30})?")
DATE = re.compile(r"[1-9][0-9]{3}-[0-9]{2}-[0-9]{2}")
TIME = re.compile(r"([1-9][0-9]{3}-[0-9]{2}-[0-9]{2})[T ]([0-9]{2}:[0-9]{2})(:[0-9]{2})?")
STRICT = {"allow": 0, "require_approval": 1, "deny": 2}


def plain(number: Decimal) -> str:
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def canonical(kind: str, value: object) -> str | None:
    """The value as canonical text, None for an empty one. ValueError when it is not of this kind."""
    if value is None or value == "":
        return None
    if kind == "boolean":
        text = str(value).lower()
        if text in ("true", "false"):
            return text
    elif kind == "number" and not isinstance(value, bool):
        text = format(Decimal(repr(value)), "f") if isinstance(value, float) else str(value).strip()
        if NUMBER.fullmatch(text):
            return plain(Decimal(text))
    elif kind == "date" and DATE.fullmatch(str(value)):
        return datetime.strptime(str(value), "%Y-%m-%d").strftime("%Y-%m-%d")
    elif kind == "datetime" and (m := TIME.fullmatch(str(value))):
        text = f"{m[1]}T{m[2]}{m[3] or ':00'}"
        datetime.strptime(text, "%Y-%m-%dT%H:%M:%S")
        return text
    elif kind == "text" and isinstance(value, str):
        return value
    raise ValueError(kind)


def shift(kind: str, value: str | None, times: str, plus: str) -> str | None:
    """value * times + plus. ``plus`` counts days for a date and minutes for a time."""
    if value is None:
        return None
    if kind == "number":
        with localcontext() as c:
            c.prec = 200
            return plain(Decimal(value) * Decimal(times) + Decimal(plus))
    form = "%Y-%m-%d" if kind == "date" else "%Y-%m-%dT%H:%M:%S"
    step = timedelta(days=int(plus)) if kind == "date" else timedelta(minutes=int(plus))
    try:
        moved = datetime.strptime(value, form) + step
    except OverflowError:
        return None
    return moved.strftime(form) if moved.year >= 1000 else None


def order(kind: str, a: str, b: str) -> int:
    x, y = (Decimal(a), Decimal(b)) if kind == "number" else (a, b)
    return (x > y) - (x < y)


def test(kind: str, value: str | None, op: str, others: list[str | None]) -> bool:
    if op == "is_empty":
        return value is None
    if op == "is_not_empty":
        return value is not None
    if value is None or any(o is None for o in others):
        return False
    signs = [order(kind, value, o) for o in others]
    if op == "in":
        return 0 in signs
    if op == "not_in":
        return 0 not in signs
    if op == "between":
        return signs[0] >= 0 and signs[1] <= 0
    return {"=": signs[0] == 0, "!=": signs[0] != 0, "<": signs[0] < 0, "<=": signs[0] <= 0, ">": signs[0] > 0,
            ">=": signs[0] >= 0}[op]


class Run:
    """One decision: the data, who asks, when, and what the rules said so far."""

    def __init__(self, data: dict, trigger: str, roles: list[str], today: str) -> None:
        self.data, self.trigger, self.roles, self.today = data, trigger, roles, today
        self.values: dict[str, str | None] = {}
        self.fired: list[tuple[str, int, str, str, str]] = []
        self.problems: list[str] = []
        self.overruled: list[str] = []

    def applies(self, trigger: str, roles: list[str], start: str, end: str) -> bool:
        return ((not trigger or trigger == self.trigger) and (not roles or any(r in roles for r in self.roles))
                and (not start or self.today >= start) and (not end or self.today <= end))

    def read(self, inputs: list[tuple[str, str, bool, list[str]]]) -> dict[str, str | None] | None:
        out: dict[str, str | None] = {}
        good = True
        for name, kind, required, allowed in inputs:
            problem = ""
            try:
                value = canonical(kind, self.values[name] if name in self.values else self.data.get(name))
            except ValueError:
                value, problem = None, f"{name}: not a valid {kind}"
            if not problem and value is None and required:
                problem = f"{name}: missing"
            if not problem and value is not None and allowed and value not in allowed:
                problem = f"{name}: not one of the permitted values"
            if problem:
                good = False
                if problem not in self.problems:
                    self.problems.append(problem)
            out[name] = value
        return out if good else None

    def act(self, key: str, priority: int, decision: str, message: str, approver: str,
            sets: list[tuple[str, str | None]]) -> None:
        self.fired.append((key, priority, decision, message, approver))
        for name, value in sets:
            if name not in self.values:
                self.values[name] = value
            elif self.values[name] != value:
                self.overruled.append(f"{key}.{name}")

    def result(self) -> dict:
        """The strictest decision counts. Only an "allow" with a higher priority overrules a stricter one."""
        if self.problems:
            return {"outcome": "invalid_input", "rules": [], "reasons": [], "approvers": [], "warnings": [], "values": {},
                    "overruled": [], "problems": self.problems}
        allowed = [f[1] for f in self.fired if f[2] == "allow"]
        active = [f for f in self.fired if f[2] in STRICT and not (allowed and f[1] < max(allowed))]
        lost = [f[0] for f in self.fired if f[2] in STRICT and f not in active]
        outcome = max((f[2] for f in active), key=STRICT.__getitem__, default="allow")
        return {"outcome": outcome, "rules": [f[0] for f in self.fired],
                "reasons": [{"rule": f[0], "message": f[3]} for f in active if f[2] == outcome],
                "approvers": sorted({f[4] for f in active if f[2] == outcome == "require_approval"}),
                "warnings": [{"rule": f[0], "message": f[3]} for f in self.fired if f[2] == "warn"],
                "values": self.values, "overruled": lost + self.overruled, "problems": []}


def summary(result: dict) -> str:
    """One line that is the same in every language; the generated tests compare it."""
    values = ",".join(f"{k}={'' if v is None else v}" for k, v in sorted(result["values"].items()))
    return (f"{result['outcome']} | rules {','.join(result['rules'])} | approvers {','.join(result['approvers'])}"
            f" | values {values} | overruled {','.join(result['overruled'])} | problems {'; '.join(result['problems'])}")
