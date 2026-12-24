"""Business rules that run: check a rule, decide with rules, find test cases and contradictions.

A rule version keeps its logic in ``body["logic"]``::

    {"purpose": "...", "trigger": "submit", "roles": ["employee"], "priority": 10,
     "effective_from": "2026-01-01", "effective_to": "", "depends_on": ["BR-001"],
     "inputs": {"seats": {"type": "number"}, "capacity": {"type": "number", "required": true}},
     "when": {"field": "seats", "op": ">", "other": "capacity", "times": 1, "plus": 0},
     "then": {"decision": "deny", "message": "..."},
     "otherwise": {...}, "exceptions": [{"reason": "...", "when": {...}, "then": {...}}]}

A condition is one comparison, or ``{"all": [...]}``, ``{"any": [...]}``, ``{"not": {...}}``. It is data, never program text, so
a rule cannot run code. An action has a decision (allow, warn, require_approval with "approver", deny), values to set, or both."""

from __future__ import annotations

import itertools
import random
import re
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any

from . import rule_runtime as rt

KINDS = ("number", "text", "date", "datetime", "boolean")
ORDERED = ("<", "<=", ">", ">=", "between")
OPS = ("=", "!=", *ORDERED, "in", "not_in", "is_empty", "is_not_empty")
DECISIONS = ("allow", "warn", "require_approval", "deny")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,59}")
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,59}")
MAX_CONDITIONS, MAX_DEPTH, MAX_INPUTS = 40, 6, 30
TRIED = 4000  # combinations of values that are tried for test cases and contradictions
FIELDS = {"purpose", "trigger", "roles", "priority", "effective_from", "effective_to", "depends_on", "inputs", "when", "then",
          "otherwise", "exceptions"}


class RuleError(ValueError):
    """The rules cannot be used together, for example because they depend on each other in a circle."""


# --- check one rule ---------------------------------------------------------------------------------------------------------
def problems(logic: Any) -> list[str]:
    """What is wrong with the logic of one rule, as sentences with the place. Empty: it can run."""
    if not isinstance(logic, dict):
        return ["The logic of a rule must be an object."]
    out = [f"Unknown part: {k}" for k in sorted(set(map(str, logic)) - FIELDS)]
    inputs = logic.get("inputs")
    if not isinstance(inputs, dict) or not inputs:
        return [*out, "inputs: name at least one field the rule looks at."]
    if len(inputs) > MAX_INPUTS:
        out.append(f"inputs: at most {MAX_INPUTS} fields.")
    kinds: dict[str, str] = {}
    for name, spec in inputs.items():
        if not isinstance(name, str) or not NAME.fullmatch(name):
            out.append(f"inputs: {name!r} is not a usable name (letters, digits and _).")
            continue
        if not isinstance(spec, dict) or spec.get("type") not in KINDS:
            out.append(f"inputs.{name}: the type must be one of {', '.join(KINDS)}.")
            continue
        kinds[name] = spec["type"]
        if not isinstance(spec.get("required", True), bool):
            out.append(f"inputs.{name}.required: must be true or false.")
        allowed = spec.get("values", [])
        if not isinstance(allowed, list):
            out.append(f"inputs.{name}.values: must be a list.")
        else:
            out += [p for v in allowed for p in _value_problem(spec["type"], v, f"inputs.{name}.values")]
    for name in ("purpose", "trigger"):
        if not isinstance(logic.get(name, ""), str) or not _printable(logic.get(name, "")):
            out.append(f"{name}: must be text on one line.")
    for name in ("roles", "depends_on"):
        items = logic.get(name, [])
        if not isinstance(items, list) or not all(isinstance(i, str) and KEY.fullmatch(i) for i in items):
            out.append(f"{name}: must be a list of names.")
    if not isinstance(logic.get("priority", 0), int) or isinstance(logic.get("priority"), bool) or abs(
            logic.get("priority", 0)) > 1_000_000:
        out.append("priority: must be a whole number.")
    ends = []
    for name in ("effective_from", "effective_to"):
        try:
            ends.append(rt.canonical("date", logic.get(name)))
        except ValueError:
            out.append(f"{name}: must be a date such as 2026-12-31.")
    if len(ends) == 2 and all(ends) and ends[0] > ends[1]:
        out.append("effective_to: lies before effective_from.")
    count = [0]
    out += _condition_problems(logic.get("when"), kinds, "when", 1, count)
    out += _action_problems(logic.get("then"), kinds, "then")
    if logic.get("otherwise") is not None:
        out += _action_problems(logic["otherwise"], kinds, "otherwise")
    exceptions = logic.get("exceptions", [])
    if not isinstance(exceptions, list):
        out.append("exceptions: must be a list.")
        exceptions = []
    for i, e in enumerate(exceptions, 1):
        where = f"exceptions {i}"
        if not isinstance(e, dict) or set(e) - {"when", "then", "reason"}:
            out.append(f"{where}: needs \"when\", and can have \"reason\" and \"then\".")
            continue
        if not isinstance(e.get("reason"), str) or not e["reason"].strip() or not _printable(e["reason"]):
            out.append(f"{where}: write the reason of the exception.")
        out += _condition_problems(e.get("when"), kinds, f"{where}.when", 1, count)
        if e.get("then") is not None:
            out += _action_problems(e["then"], kinds, f"{where}.then")
    if count[0] > MAX_CONDITIONS:
        out.append(f"At most {MAX_CONDITIONS} comparisons in one rule; divide it.")
    used = {n for c in _conditions(logic) for leaf in _leaves(c) for n in (leaf["field"], leaf.get("other")) if n} | {
        s["field"] for a in _actions(logic) for s in a.get("set", {}).values() if isinstance(s, dict) and s.get("field")
    } if not out else set(kinds)
    out += [f"inputs.{n}: the rule never uses it." for n in sorted(set(kinds) - used)]
    return out


def _printable(text: str) -> bool:
    return len(text) <= 500 and all(c.isprintable() for c in text)


def _value_problem(kind: str, value: Any, where: str) -> list[str]:
    try:
        if rt.canonical(kind, value) is None:
            return [f"{where}: a value is empty."]
    except ValueError:
        return [f"{where}: {value!r} is not a valid {kind}."]
    return [] if _printable(str(value)) else [f"{where}: control characters are not permitted."]


def _shift_problems(spec: dict, kind: str, where: str) -> list[str]:
    out = []
    for name in ("times", "plus"):
        if name in spec:
            try:
                number = Decimal(rt.canonical("number", spec[name]) or "x")
            except (ValueError, ArithmeticError):
                out.append(f"{where}.{name}: must be a number.")
                continue
            if kind not in ("number", "date", "datetime") or (name == "times" and kind != "number"):
                out.append(f"{where}.{name}: not possible with a {kind}.")
            elif kind != "number" and (number != int(number) or abs(number) > 10_000_000):
                out.append(f"{where}.{name}: must be a whole number of {'days' if kind == 'date' else 'minutes'}.")
    return out


def _condition_problems(c: Any, kinds: dict[str, str], where: str, depth: int, count: list[int]) -> list[str]:
    if not isinstance(c, dict):
        return [f"{where}: a condition is missing."]
    if depth > MAX_DEPTH:
        return [f"{where}: more than {MAX_DEPTH} levels."]
    for group in ("all", "any"):
        if group in c:
            if set(c) != {group} or not isinstance(c[group], list) or not c[group]:
                return [f"{where}: \"{group}\" needs a list of conditions and nothing else beside it."]
            return [p for i, x in enumerate(c[group], 1)
                    for p in _condition_problems(x, kinds, f"{where}.{group} {i}", depth + 1, count)]
    if "not" in c:
        return _condition_problems(c["not"], kinds, f"{where}.not", depth + 1, count) if set(c) == {"not"} else [
            f"{where}: \"not\" must stand alone."]
    count[0] += 1
    kind, op = kinds.get(str(c.get("field"))), c.get("op")
    out = [f"{where}: unknown part {k}" for k in sorted(set(map(str, c)) - {"field", "op", "value", "other", "times", "plus"})]
    if kind is None:
        return [*out, f"{where}: the field {c.get('field')!r} is not one of the inputs."]
    if op not in OPS:
        return [*out, f"{where}: the comparison must be one of {' '.join(OPS)}."]
    if op in ORDERED and kind in ("text", "boolean"):
        return [*out, f"{where}: {op} is not possible with a {kind}."]
    if op in ("is_empty", "is_not_empty"):
        return out + ([f"{where}: {op} takes no value."] if set(c) - {"field", "op"} else [])
    if ("value" in c) == ("other" in c):
        return [*out, f"{where}: give either a value or another field to compare with."]
    if "other" in c:
        if op in ("in", "not_in", "between"):
            out.append(f"{where}: {op} needs values.")
        if kinds.get(str(c["other"])) != kind:
            out.append(f"{where}: {c['other']!r} is not an input of the type {kind}.")
        return out + _shift_problems(c, kind, where)
    if "times" in c or "plus" in c:
        out.append(f"{where}: times and plus need another field.")
    if op in ("in", "not_in", "between"):
        values = c["value"]
        if not isinstance(values, list) or not values or (op == "between" and len(values) != 2) or len(values) > 200:
            return [*out, f"{where}: {op} needs " + ("two values." if op == "between" else "a list of 1 to 200 values.")]
        bad = [p for v in values for p in _value_problem(kind, v, where)]
        if not bad and op == "between" and rt.order(kind, *(rt.canonical(kind, v) for v in values)) > 0:
            bad.append(f"{where}: the first value is larger than the second.")
        return out + bad
    return out + _value_problem(kind, c["value"], where)


def _action_problems(a: Any, kinds: dict[str, str], where: str) -> list[str]:
    if not isinstance(a, dict):
        return [f"{where}: say what happens."]
    out = [f"{where}: unknown part {k}" for k in sorted(set(map(str, a)) - {"decision", "message", "approver", "set"})]
    decision, sets = a.get("decision"), a.get("set", {})
    if decision is None and not sets:
        out.append(f"{where}: needs a decision or values to set.")
    if decision is not None and decision not in DECISIONS:
        out.append(f"{where}.decision: must be one of {', '.join(DECISIONS)}.")
    message = a.get("message", "")
    if not isinstance(message, str) or not _printable(message):
        out.append(f"{where}.message: must be text on one line.")
    elif decision in ("warn", "deny", "require_approval") and not message.strip():
        out.append(f"{where}.message: tell the user why.")
    if (decision == "require_approval") != bool(a.get("approver")):
        out.append(f"{where}.approver: name the role that approves, only together with require_approval.")
    elif a.get("approver") and not (isinstance(a["approver"], str) and KEY.fullmatch(a["approver"])):
        out.append(f"{where}.approver: must be the name of a role.")
    if not isinstance(sets, dict):
        return [*out, f"{where}.set: must be an object of fields."]
    for name, s in sets.items():
        at = f"{where}.set.{name}"
        if not isinstance(name, str) or not NAME.fullmatch(name):
            out.append(f"{at}: not a usable name.")
        if not isinstance(s, dict) or s.get("type") not in KINDS or set(s) - {"type", "value", "field", "times", "plus"}:
            out.append(f"{at}: needs a type and a value, or a type and a field with times and plus.")
        elif ("value" in s) == ("field" in s):
            out.append(f"{at}: give either a value or a field.")
        elif "value" in s:
            out += _value_problem(s["type"], s["value"], at) + (
                [f"{at}: times and plus need a field."] if {"times", "plus"} & set(s) else [])
        elif kinds.get(str(s["field"])) != s["type"]:
            out.append(f"{at}: {s['field']!r} is not an input of the type {s['type']}.")
        else:
            out += _shift_problems(s, s["type"], at)
    return out


# --- run --------------------------------------------------------------------------------------------------------------------
def _conditions(logic: dict) -> list[dict]:
    return [logic["when"], *(e["when"] for e in logic.get("exceptions", []))]


def _actions(logic: dict) -> list[dict]:
    return [a for a in (logic.get("then"), logic.get("otherwise"), *(e.get("then") for e in logic.get("exceptions", []))) if a]


def _leaves(c: dict) -> Iterator[dict]:
    if "not" in c:
        yield from _leaves(c["not"])
    elif "all" in c or "any" in c:
        for x in c.get("all") or c["any"]:
            yield from _leaves(x)
    else:
        yield c


def operands(leaf: dict, kind: str, data: dict[str, str | None]) -> list[str | None]:
    if "other" in leaf:
        return [shifted(leaf, kind, data[leaf["other"]])]
    if "value" not in leaf:
        return []
    values = leaf["value"] if isinstance(leaf["value"], list) else [leaf["value"]]
    return [rt.canonical(kind, v) for v in values]


def factors(spec: dict) -> tuple[str, str]:
    return rt.canonical("number", spec.get("times", 1)), rt.canonical("number", spec.get("plus", 0))


def shifted(spec: dict, kind: str, value: str | None) -> str | None:
    return rt.shift(kind, value, *factors(spec)) if "times" in spec or "plus" in spec else value


def holds(c: dict, kinds: dict[str, str], data: dict[str, str | None]) -> bool:
    if "all" in c:
        return all(holds(x, kinds, data) for x in c["all"])
    if "any" in c:
        return any(holds(x, kinds, data) for x in c["any"])
    if "not" in c:
        return not holds(c["not"], kinds, data)
    kind = kinds[c["field"]]
    return rt.test(kind, data[c["field"]], c["op"], operands(c, kind, data))


def input_list(logic: dict) -> list[tuple[str, str, bool, list[str]]]:
    return [(n, s["type"], s.get("required", True), [rt.canonical(s["type"], v) for v in s.get("values", [])])
            for n, s in logic["inputs"].items()]


def ordered(rules: dict[str, dict]) -> list[str]:
    """A rule comes after the rules it depends on; otherwise the higher priority first."""
    for key, logic in rules.items():
        for need in logic.get("depends_on", []):
            if need not in rules:
                raise RuleError(f"{key} depends on {need}, which is not one of the rules in effect.")
    out: list[str] = []
    waiting = sorted(rules, key=lambda k: (-rules[k].get("priority", 0), k))
    while waiting:
        ready = next((k for k in waiting if set(rules[k].get("depends_on", [])) <= set(out)), None)
        if ready is None:
            raise RuleError("These rules depend on each other in a circle: " + ", ".join(sorted(waiting)))
        out.append(ready)
        waiting.remove(ready)
    return out


def decide(rules: dict[str, dict], data: dict[str, Any], *, trigger: str = "", roles: list[str] | None = None,
           today: str | None = None) -> dict[str, Any]:
    """What the rules say about this data. Missing or wrong input is reported and never guessed."""
    run = rt.Run(data, trigger, roles or [], rt.canonical("date", today) or date.today().isoformat())
    for key in ordered(rules):
        logic = rules[key]
        if not run.applies(logic.get("trigger", ""), logic.get("roles", []), logic.get("effective_from") or "",
                           logic.get("effective_to") or ""):
            continue
        read = run.read(input_list(logic))
        if read is None:
            continue
        action = _chosen(logic, read)
        if action:
            run.act(key, logic.get("priority", 0), action.get("decision") or "", action.get("message", ""),
                    action.get("approver", ""), [(n, _set_value(s, read)) for n, s in action.get("set", {}).items()])
    return run.result()


def _chosen(logic: dict, data: dict[str, str | None]) -> dict | None:
    kinds = {n: s["type"] for n, s in logic["inputs"].items()}
    if not holds(logic["when"], kinds, data):
        return logic.get("otherwise")
    for e in logic.get("exceptions", []):
        if holds(e["when"], kinds, data):
            return e.get("then")
    return logic["then"]


def _set_value(s: dict, data: dict[str, str | None]) -> str | None:
    return rt.canonical(s["type"], s["value"]) if "value" in s else shifted(s, s["type"], data[s["field"]])


# --- test cases and contradictions ------------------------------------------------------------------------------------------
def _step(kind: str, value: str, by: int) -> str | None:
    if kind == "number":
        places = len(value.partition(".")[2])
        return rt.plain(Decimal(value) + Decimal(by).scaleb(-places))
    return rt.shift(kind, value, "1", str(by))


def _candidates(logics: list[dict]) -> dict[str, list[str | None]]:
    """For each field the values at which a comparison can change: the limit itself and its neighbours on both sides."""
    inputs: dict[str, dict] = {}
    for logic in logics:
        for n, s in logic["inputs"].items():
            inputs.setdefault(n, s)
    found: dict[str, dict[str | None, None]] = {n: {} for n in inputs}
    leaves = [leaf for logic in logics for c in _conditions(logic) for leaf in _leaves(c)]

    def around(name: str, kind: str, value: str | None) -> None:
        if value is not None:
            found[name][value] = None
            if kind in ("number", "date", "datetime"):
                for by in (-1, 1):
                    found[name][_step(kind, value, by)] = None

    for leaf in leaves:
        kind = inputs[leaf["field"]]["type"]
        for v in operands(leaf, kind, {}) if "value" in leaf else []:
            around(leaf["field"], kind, v)
    usual = {"number": "100", "text": "sample", "date": "2026-06-15", "datetime": "2026-06-15T09:00:00"}
    for name, spec in inputs.items():
        kind = spec["type"]
        if spec.get("values"):
            found[name] = {rt.canonical(kind, v): None for v in spec["values"]}
        elif kind == "boolean":
            found[name] = {"true": None, "false": None}
        elif not found[name] or kind == "text":
            found[name][usual[kind]] = None
    for leaf in leaves:  # one field against another: limits that follow from the values of the other one
        if "other" in leaf and not inputs[leaf["field"]].get("values"):
            kind = inputs[leaf["field"]]["type"]
            for v in list(found[leaf["other"]])[:6]:
                around(leaf["field"], kind, shifted(leaf, kind, v))
    for name, spec in inputs.items():
        if not spec.get("required", True):
            found[name][None] = None
    return {n: [v for v in vs if v is not None or not inputs[n].get("required", True)] for n, vs in found.items()}


def _rows(candidates: dict[str, list[str | None]]) -> tuple[list[dict[str, str | None]], bool]:
    """Combinations of the values, and whether these are all."""
    names, total = list(candidates), 1
    for vs in candidates.values():
        total *= len(vs)
    if total <= TRIED:
        return [dict(zip(names, row)) for row in itertools.product(*candidates.values())], True
    pick = random.Random(1)  # the same cases each time
    return [{n: pick.choice(vs) for n, vs in candidates.items()} for _ in range(TRIED)], False


def _example_context(logic: dict) -> tuple[str, list[str], str]:
    return (logic.get("trigger", ""), logic.get("roles", [])[:1],
            logic.get("effective_from") or logic.get("effective_to") or "2026-06-15")


def cases_for(key: str, logic: dict) -> dict[str, Any]:
    """Few cases that together show each comparison below, at and above its limit, and each result of the rule.

    ``expected`` comes from the approved rule itself. It proves that program code follows the rule, not that the rule is what
    the business wants: a person checks that when approving it."""
    kinds = {n: s["type"] for n, s in logic["inputs"].items()}
    leaves = [leaf for c in _conditions(logic) for leaf in _leaves(c)]
    trigger, roles, today = _example_context(logic)
    alone = {**logic, "depends_on": []}
    rows, complete = _rows(_candidates([logic]))
    covered: set[tuple] = set()
    seen: set[tuple[int, bool]] = set()
    cases = []
    for row in rows:
        result = decide({key: alone}, row, trigger=trigger, roles=roles, today=today)
        goals = {("result", rt.summary(result)) if not result["values"] else ("result", result["outcome"], len(result["rules"]))}
        for i, leaf in enumerate(leaves):
            truth = holds(leaf, kinds, row)
            seen.add((i, truth))
            others, value = operands(leaf, kinds[leaf["field"]], row), row[leaf["field"]]
            signs = tuple(rt.order(kinds[leaf["field"]], value, o) if None not in (value, o) else None for o in others[:4])
            goals.add((i, truth, signs, result["outcome"], len(result["rules"])))
        if not goals <= covered:
            covered |= goals
            cases.append({"name": f"{key} case {len(cases) + 1}", "given": row, "trigger": trigger, "roles": roles, "today": today,
                          "expected": rt.summary(result), "outcome": result["outcome"]})
    findings = [f"The comparison \"{describe(leaf)}\" was {'never' if (i, False) in seen else 'always'} true"
                f" in {len(rows)} tried combinations." for i, leaf in enumerate(leaves) if len({t for n, t in seen if n == i}) < 2]
    if not any(_chosen(logic, r) is not logic.get("otherwise") or logic.get("otherwise") for r in rows):
        findings.append("The rule never did anything in the tried combinations.")
    return {"cases": cases, "findings": findings, "complete": complete, "tried": len(rows)}


def _overlap(a: dict, b: dict) -> tuple[str, list[str], str] | None:
    """Trigger, roles and day on which both rules apply."""
    if a.get("trigger") and b.get("trigger") and a["trigger"] != b["trigger"]:
        return None
    ra, rb = a.get("roles", []), b.get("roles", [])
    start = max(a.get("effective_from") or "", b.get("effective_from") or "")
    end = min(a.get("effective_to") or "9999-12-31", b.get("effective_to") or "9999-12-31")
    if start and start > end:
        return None
    # A person can have several roles, so rules for different roles can meet in one person.
    return a.get("trigger") or b.get("trigger", ""), [*ra[:1], *rb[:1]], start or min(end, "2026-06-15")


def conflicts(rules: dict[str, dict]) -> list[dict[str, Any]]:
    """Rules that contradict or repeat each other, each with an example. Tried with values around the limits of both rules:
    no finding is a good sign, not a proof (``complete`` says whether all combinations were tried)."""
    out = []
    for a, b in itertools.combinations(sorted(rules), 2):
        x, y = rules[a], rules[b]
        shared = set(x["inputs"]) & set(y["inputs"])
        out += [{"rules": [a, b], "kind": "type", "field": n, "issue": f"{n} is a {x['inputs'][n]['type']} in {a} and a"
                 f" {y['inputs'][n]['type']} in {b}."} for n in sorted(shared) if x["inputs"][n]["type"] != y["inputs"][n]["type"]]
        where = _overlap(x, y)
        sets = [{n for act in _actions(r) for n in act.get("set", {})} for r in (x, y)]
        if where is None or (not shared and not sets[0] & sets[1]) or any(
                x["inputs"][n]["type"] != y["inputs"][n]["type"] for n in shared):
            continue
        rows, complete = _rows(_candidates([x, y]))
        same = set(x["inputs"]) == set(y["inputs"])
        effects = set()
        for row in rows:
            try:
                parts = []
                for r in (x, y):
                    kinds = {n: rt.canonical(s["type"], row[n]) for n, s in r["inputs"].items()}
                    act = _chosen(r, kinds) or {}
                    parts.append((act.get("decision"), act.get("approver"), {n: _set_value(s, kinds)
                                                                              for n, s in act.get("set", {}).items()}))
            except (ValueError, ArithmeticError):
                continue
            (da, pa, va), (db, pb, vb) = parts
            same = same and parts[0] == parts[1]
            effects.add(da or bool(va))
            clash = next((n for n in va if n in vb and va[n] != vb[n]), None)
            issue = ""
            if {da, db} in ({"allow", "deny"}, {"allow", "require_approval"}) and x.get("priority", 0) == y.get("priority", 0):
                issue = f"{a} says {da} and {b} says {db}, with the same priority. The stricter one counts."
            elif clash and x.get("priority", 0) == y.get("priority", 0):
                issue = f"Both set {clash}: {a} to {va[clash]}, {b} to {vb[clash]}, with the same priority."
            if issue:
                out.append({"rules": [a, b], "kind": "contradiction", "issue": issue, "example": row, "complete": complete})
                break
        else:
            if same and effects - {None, False}:
                out.append({"rules": [a, b], "kind": "duplicate", "complete": complete,
                            "issue": f"{a} and {b} gave the same result in all {len(rows)} tried combinations."})
    return out


# --- words ------------------------------------------------------------------------------------------------------------------
def describe(c: dict) -> str:
    if "not" in c:
        return f"not ({describe(c['not'])})"
    for group, word in (("all", " and "), ("any", " or ")):
        if group in c:
            return word.join(f"({describe(x)})" if "all" in x or "any" in x else describe(x) for x in c[group])
    if c["op"] in ("is_empty", "is_not_empty"):
        return f"{c['field']} {c['op'].replace('_', ' ')}"
    if "other" in c:
        times, plus = factors(c)
        right = c["other"] + (f" * {times}" if times != "1" else "") + (
            "" if plus == "0" else f" - {plus[1:]}" if plus.startswith("-") else f" + {plus}")
    elif isinstance(c["value"], list):
        right = (" and " if c["op"] == "between" else ", ").join(map(str, c["value"]))
    else:
        right = str(c["value"])
    return f"{c['field']} {c['op'].replace('_', ' ')} {right}"
