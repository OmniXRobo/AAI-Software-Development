"""Workflows of an application: checks, transition matrix, diagram, trial run and test cases. No language model is involved.

A workflow version keeps this in its body::

    {"entity": "booking", "initial": "draft",
     "inputs": {"price": {"type": "number", "required": false}},
     "states": {"draft": {}, "submitted": {"timeout": {"hours": 72, "transition": "expire"}}, "closed": {"final": true}},
     "transitions": {"submit": {"from": ["draft"], "to": "submitted", "roles": ["employee"], "when": {...}, "comment": false,
        "not_by": ["create"], "approvals": {"mode": "sequential", "steps": [{"role": "manager", "count": 1, "when": {...}}],
        "reject_to": "draft", "escalate_after": 48, "escalate_to": "director"}, "notify": ["manager"]}}}

A condition has the form of business rules. While approvals are missing, the record stays in its state and waits."""

from __future__ import annotations

from typing import Any

from . import rules, workflow_runtime as wr
from .rules import NAME, _condition_problems, _rows, _candidates, describe, holds, input_list

RESERVED = {"approve", "reject", "withdraw", "delegate", "start", "escalate"}
REASONS = {"unknown": "This action does not exist.", "waiting": "The record waits for an approval.", "wrong_state": "Not possible in this state.",
           "not_permitted": "The role is not permitted to do this.", "same_person": "Another person must do this.",
           "comment": "A comment is required.", "condition": "The condition is not met.", "input": "A needed value is missing or not valid.",
           "nothing_pending": "Nothing waits for an approval.", "already": "This person has already approved."}


def problems(flow: Any) -> list[str]:
    """What is wrong, with the place. Empty: it can run."""
    if not isinstance(flow, dict) or not isinstance(flow.get("states"), dict) or not isinstance(flow.get("transitions"), dict):
        return ["A workflow needs states and transitions."]
    states, moves = flow["states"], flow["transitions"]
    out = [f"Unknown part: {k}" for k in sorted(set(map(str, flow)) - {"entity", "initial", "inputs", "states", "transitions"})]
    if not states or len(states) > 100 or len(moves) > 300:
        out.append("A workflow has 1 to 100 states and at most 300 transitions.")
    inputs = flow.get("inputs") or {}
    if inputs:  # the same checks as for a rule
        first = next(iter(inputs)) if isinstance(inputs, dict) else ""
        shell = {"inputs": inputs, "when": {"field": first, "op": "is_empty"}, "then": {"decision": "allow"}}
        out += [p for p in rules.problems(shell) if "never uses it" not in p]
    if out:
        return out
    kinds = {n: s["type"] for n, s in inputs.items()}
    for name in [*states, *moves]:
        if not isinstance(name, str) or not NAME.fullmatch(name):
            out.append(f"{name!r}: a name has letters, digits and _.")
    out += [f"{n}: this name is used by AAI itself." for n in sorted(RESERVED & set(map(str, moves)))]
    if flow.get("initial") not in states:
        out.append("initial: is not one of the states.")
    count = [0]
    for name, t in moves.items():
        out += _transition_problems(name, t, states, moves, kinds, count)
    for name, s in states.items():
        if not isinstance(s, dict) or set(s) - {"final", "description", "timeout", "label", "label_ar"} or not isinstance(s.get("final", False), bool):
            out.append(f"{name}: a state can have final, label, label_ar, description and timeout.")
            continue
        if (limit := s.get("timeout")) is not None:
            t = moves.get(limit.get("transition")) if isinstance(limit, dict) else None
            if t is None or not _whole(limit.get("hours"), 1, 87600):
                out.append(f"{name}.timeout: needs whole hours and an existing transition.")
            elif isinstance(t, dict) and (name not in (t.get("from") or []) or t.get("approvals")):
                out.append(f"{name}.timeout: {limit['transition']} must start in {name} and need no approval.")
    if out:
        return out
    seen, todo = {flow["initial"]}, [flow["initial"]]
    while todo:
        here = todo.pop()
        for t in moves.values():
            targets = [t["to"], (t.get("approvals") or {}).get("reject_to")] if here in t["from"] else []
            for to in targets:
                if to and to not in seen:
                    seen.add(to)
                    todo.append(to)
    out += [f"{s}: can never be reached." for s in states if s not in seen]
    out += [f"{s}: nothing leads out of it. Add a transition or mark it as final." for s, d in states.items()
            if not d.get("final") and not any(s in t["from"] for t in moves.values())]
    return out


def _whole(n: Any, low: int, high: int) -> bool:
    return isinstance(n, int) and not isinstance(n, bool) and low <= n <= high


def _names(items: Any, *, some: bool = False) -> bool:
    return isinstance(items, list) and (bool(items) or not some) and all(isinstance(i, str) and rules.KEY.fullmatch(i) for i in items)


def _transition_problems(name: str, t: Any, states: dict, moves: dict, kinds: dict, count: list[int]) -> list[str]:
    if not isinstance(t, dict):
        return [f"{name}: must be an object."]
    out = [f"{name}: unknown part {k}" for k in sorted(set(map(str, t)) - {"from", "to", "roles", "when", "label", "label_ar", "comment", "not_by", "approvals",
                                                                           "notify", "description"})]
    if not _names(t.get("from"), some=True) or set(t["from"]) - set(states):
        out.append(f"{name}.from: must be a list of states.")
    if t.get("to") not in states:
        out.append(f"{name}.to: is not one of the states.")
    if not _names(t.get("roles"), some=True):
        out.append(f"{name}.roles: name who may do it.")
    if not isinstance(t.get("comment", False), bool):
        out.append(f"{name}.comment: must be true or false.")
    if not _names(t.get("notify", [])):
        out.append(f"{name}.notify: must be a list of roles.")
    if not _names(t.get("not_by", [])) or set(t.get("not_by", [])) - set(moves) - RESERVED:
        out.append(f"{name}.not_by: must be a list of transitions, start or approve.")
    if t.get("when") is not None:
        out += _condition_problems(t["when"], kinds, f"{name}.when", 1, count)
    a = t.get("approvals")
    if a is None:
        return out
    if not isinstance(a, dict) or not isinstance(a.get("steps"), list) or not a["steps"] or len(a["steps"]) > 20 or set(a) - {
            "mode", "steps", "reject_to", "escalate_after", "escalate_to"}:
        return [*out, f"{name}.approvals: needs 1 to 20 steps."]
    if a.get("mode", "sequential") not in ("sequential", "parallel"):
        out.append(f"{name}.approvals.mode: must be sequential or parallel.")
    if a.get("reject_to") is not None and a["reject_to"] not in states:
        out.append(f"{name}.approvals.reject_to: is not one of the states.")
    if ("escalate_to" in a) != ("escalate_after" in a) or ("escalate_to" in a and not (
            _names([a["escalate_to"]]) and _whole(a["escalate_after"], 1, 87600))):
        out.append(f"{name}.approvals: escalation needs a role (escalate_to) and whole hours (escalate_after).")
    for i, s in enumerate(a["steps"], 1):
        if not isinstance(s, dict) or not _names([s.get("role")]) or not _whole(s.get("count", 1), 1, 20) or set(s) - {"role", "count", "when"}:
            out.append(f"{name}.approvals step {i}: needs a role, and can have a count from 1 to 20 and a condition.")
        elif s.get("when") is not None:
            out += _condition_problems(s["when"], kinds, f"{name}.approvals step {i}.when", 1, count)
    return out


def normal(flow: dict) -> dict:
    """The form the runtime reads: every part is there, conditions are only named."""
    moves = {}
    for name, t in flow["transitions"].items():
        a = t.get("approvals") or {}
        moves[name] = {"from": t["from"], "to": t["to"], "roles": t["roles"], "comment": t.get("comment", False), "not_by": t.get("not_by", []),
                       "steps": [{"role": s["role"], "count": s.get("count", 1)} for s in a.get("steps", [])],
                       "parallel": a.get("mode") == "parallel", "reject_to": a.get("reject_to") or "",
                       "escalate_to": a.get("escalate_to", ""), "escalate_after": a.get("escalate_after", 0)}
    return {"initial": flow["initial"], "transitions": moves,
            "timeouts": {n: s["timeout"] for n, s in flow["states"].items() if s.get("timeout")}}


def conditions(flow: dict) -> dict[str, dict]:
    """Name in the runtime -> condition. ``submit`` for the transition, ``submit#2`` for its second approval step."""
    out = {}
    for name, t in flow["transitions"].items():
        if t.get("when"):
            out[name] = t["when"]
        for i, s in enumerate((t.get("approvals") or {}).get("steps", []), 1):
            if s.get("when"):
                out[f"{name}#{i}"] = s["when"]
    return out


def runner(flow: dict) -> wr.Workflow:
    kinds = {n: s["type"] for n, s in (flow.get("inputs") or {}).items()}
    checks = {n: (lambda d, c=c: holds(c, kinds, d)) for n, c in conditions(flow).items()}
    return wr.Workflow(normal(flow), input_list({"inputs": flow.get("inputs") or {}}), checks)


def roles_of(flow: dict) -> list[str]:
    out = {r for t in flow["transitions"].values() for r in t["roles"]}
    for t in flow["transitions"].values():
        a = t.get("approvals") or {}
        out |= {s["role"] for s in a.get("steps", [])} | ({a["escalate_to"]} if a.get("escalate_to") else set())
    return sorted(out)


# --- documents ---------------------------------------------------------------------------------------------------------------
def matrix(flow: dict) -> list[dict[str, Any]]:
    """One line for each transition from each state."""
    out = []
    for name, t in flow["transitions"].items():
        a = t.get("approvals") or {}
        steps = [f"{s.get('count', 1)} x {s['role']}" + (f" if {describe(s['when'])}" if s.get("when") else "") for s in a.get("steps", [])]
        for state in t["from"]:
            out.append({"from": state, "transition": name, "to": t["to"], "roles": t["roles"], "condition": describe(t["when"]) if t.get("when") else "",
                        "approvals": (" and " if a.get("mode") == "parallel" else ", then ").join(steps), "rejected_to": a.get("reject_to") or "",
                        "notify": t.get("notify", [])})
    return out


def diagram(flow: dict) -> str:
    lines = ["stateDiagram-v2", f"    [*] --> {flow['initial']}"]
    for name, t in flow["transitions"].items():
        a = t.get("approvals") or {}
        for s in t["from"]:
            lines.append(f"    {s} --> {t['to']} : {name}{' (approval)' if a else ''}")
            if a.get("reject_to"):
                lines.append(f"    {s} --> {a['reject_to']} : {name} rejected")
    lines += [f"    {n} --> [*]" for n, s in flow["states"].items() if s.get("final")]
    return "\n".join(lines) + "\n"


# --- test cases --------------------------------------------------------------------------------------------------------------
def _data(flow: dict) -> list[dict]:
    """A few sets of values that together make each condition true and false."""
    inputs, found = flow.get("inputs") or {}, conditions(flow)
    if not inputs:
        return [{}]
    kinds = {n: s["type"] for n, s in inputs.items()}
    rows, _ = _rows(_candidates([{"inputs": inputs, "when": {"any": list(found.values())} if found else {"all": []}, "then": {}}]
                                ) if found else {n: [None] for n in inputs})
    out, seen = [], set()
    for row in rows:
        new = {(n, holds(c, kinds, row)) for n, c in found.items()} - seen
        if new or not out:
            out.append(row)
            seen |= new
    return out


def cases_for(flow: dict) -> list[dict[str, Any]]:
    """Every state with every action and every role: permitted and forbidden. ``steps`` is a list of actions from the start;
    ``expected`` is the line of ``workflow_runtime.summary`` or the reason of the refusal of the last one."""
    run, sets = runner(flow), _data(flow)
    now = "2026-06-15T09:00:00"
    paths = _paths(flow, run, sets, now)
    out: dict[tuple, dict] = {}
    everyone = [*roles_of(flow), "stranger"]
    for state, (record, steps) in paths.items():
        for action in flow["transitions"]:
            for role in everyone:
                for data in sets:
                    # Another person each time, so that only the case itself decides.
                    step = [action, f"{role}_new", [role], data, "a reason", now, ""]
                    got = _try(run, record, step)
                    key = (state, action, role, got if len(got.split()) > 1 else got)
                    if key not in out:
                        out[key] = {"name": f"{state}: {action} as {role}: {got.split(' |')[0]}", "steps": [*steps, step], "expected": got}
        for action, t in flow["transitions"].items():
            if state not in t["from"]:
                continue
            for i, data in enumerate(sets):
                _approval_cases(out, run, record, steps, action, t, data, now, f"{state}: {action} with data {i + 1}")
    return list(out.values())


def _try(run: wr.Workflow, record: dict, step: list) -> str:
    try:
        return wr.summary(run.act(record, step[0], step[1], step[2], step[3], step[4], step[5], step[6]))
    except wr.Refused as e:
        return e.code


def _paths(flow: dict, run: wr.Workflow, sets: list[dict], now: str) -> dict[str, tuple[dict, list]]:
    """A way from the start to each state that can be reached by people."""
    first = run.start("creator", now)
    out, todo = {first["state"]: (first, [])}, [first["state"]]
    while todo:
        record, steps = out[todo.pop(0)]
        for action, t in flow["transitions"].items():
            for data in sets:
                n = len(steps) + 1
                step = [action, f"person{n}", [t["roles"][0]], data, "a reason", now, ""]
                try:
                    r, done = run.act(record, *step), [*steps, step]
                    refused = None
                    if r["pending"] and (t.get("approvals") or {}).get("reject_to"):
                        no = ["reject", f"boss{n}", [r["pending"]["steps"][0]["role"]], {}, "no", now, ""]
                        refused = (run.act(r, *no), [*done, no])
                    while r["pending"]:
                        k = len(done) + 1
                        role = next(s["role"] for s in r["pending"]["steps"] if len(s["given"]) < s["need"])
                        yes = ["approve", f"approver{k}", [role], {}, "", now, ""]
                        r, done = run.act(r, *yes), [*done, yes]
                except wr.Refused:
                    continue
                for record2, way in [(r, done), *([refused] if refused else [])]:
                    if record2["state"] not in out:
                        out[record2["state"]] = (record2, way)
                        todo.append(record2["state"])
    return out


def _approval_cases(out: dict, run: wr.Workflow, record: dict, steps: list, action: str, t: dict, data: dict, now: str, title: str) -> None:
    ask = [action, "asker", [t["roles"][0]], data, "a reason", now, ""]
    try:
        r = run.act(record, *ask)
    except wr.Refused:
        return
    if not r["pending"]:
        return
    first = r["pending"]["steps"][0]["role"]
    done = [*steps, ask]

    def add(what: str, *more: list) -> str:
        now_at = r
        for s in more[:-1]:
            now_at = run.act(now_at, *s)
        got = _try(run, now_at, more[-1])
        out.setdefault((title, what), {"name": f"{title}: {what}", "steps": [*done, *more], "expected": got})
        return got

    add("the asker cannot approve", ["approve", "asker", [first], {}, "", now, ""])
    add("a stranger cannot approve", ["approve", "stranger", ["stranger"], {}, "", now, ""])
    add("nothing else while it waits", ask)
    add("a rejection needs a reason", ["reject", "boss", [first], {}, " ", now, ""])
    add("rejected", ["reject", "boss", [first], {}, "no", now, ""])
    add("withdrawn", ["withdraw", "asker", [], {}, "", now, ""])
    add("a delegate approves", ["delegate", "boss", [first], {}, "", now, "deputy"], ["approve", "deputy", [], {}, "", now, ""])
    given, current = [], r
    while current["pending"]:
        role = next(s["role"] for s in current["pending"]["steps"] if len(s["given"]) < s["need"])
        given.append(["approve", f"approver{len(given) + 1}", [role], {}, "", now, ""])
        current = run.act(current, *given[-1])
    add("approved by all", *given)
    if len(given) > 1:
        add("nobody approves twice", given[0], ["approve", "approver1", [given[1][2][0]], {}, "", now, ""])


def coverage(flow: dict) -> dict[str, Any]:
    """The cases, and which transitions no case could complete (their condition is never true, or only a timeout leads there)."""
    cases = cases_for(flow)
    done = {c["steps"][-1][0] if c["steps"][-1][0] in flow["transitions"] else "" for c in cases if " | " in c["expected"]}
    return {"cases": cases, "permitted": sum(" | " in c["expected"] for c in cases), "refused": sum(" | " not in c["expected"] for c in cases),
            "never": sorted(set(flow["transitions"]) - done)}
