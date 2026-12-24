"""Program code from an approved workflow, for Python, JavaScript and Java, with tests. No language model is involved.

The code uses the runtime of the business rules (rule_code.py) for values and conditions, so both are written together.
``tests/test_workflow_engine.py`` runs all three languages and compares them with the engine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import workflow_runtime as wr
from .rule_code import LANGUAGES, NOTE as _NOTE, _condition, _list, _text, generate as generate_rules
from .rules import input_list
from .workflow import cases_for, conditions, normal

NOTE = _NOTE.replace("business rules", "workflow").replace("change the rule", "change the workflow")


def generate(flow: dict[str, Any], lang: str, rules: dict[str, dict[str, Any]] | None = None, *, package: str = "com.example.rules"
             ) -> dict[str, str]:
    """File name -> content, together with the code of ``rules`` (the approved business rules, possibly none)."""
    files = generate_rules(rules or {}, lang, package=package)
    kinds = {n: s["type"] for n, s in (flow.get("inputs") or {}).items()}
    checks = {n: _condition(c, kinds, lang) for n, c in conditions(flow).items()}
    inputs = input_list({"inputs": flow.get("inputs") or {}})
    data, cases = normal(flow), cases_for(flow)
    if lang == "python":
        body = "".join(f"    {n!r}: lambda d: {c},\n" for n, c in checks.items())
        return files | {
            "workflow.py": f'"""{NOTE}"""\n\nfrom rule_runtime import shift, test  # noqa: F401 - used by conditions\n'
                           f"from workflow_runtime import Refused, Workflow, summary  # noqa: F401\n\nFLOW = {data!r}\nINPUTS = {inputs!r}\n"
                           f"CONDITIONS = {{\n{body}}}\nworkflow = Workflow(FLOW, INPUTS, CONDITIONS)\n",
            "workflow_runtime.py": Path(wr.__file__).read_text(encoding="utf-8"), "test_workflow.py": _python_tests(cases)}
    if lang == "javascript":
        body = "".join(f"  {json.dumps(n)}: (d) => {c},\n" for n, c in checks.items())
        head = (f"const FLOW = {json.dumps(data, ensure_ascii=False, indent=1)};\nconst INPUTS = {json.dumps(inputs, ensure_ascii=False)};\n"
                f"const CONDITIONS = {{\n{body}}};")
        return files | {"workflow.mjs": JAVASCRIPT.replace("NOTE", NOTE).replace("//FLOW", head), "workflow.test.mjs": _javascript_tests(cases)}
    return files | {"Workflow.java": _java(data, inputs, checks, package), "WorkflowTest.java": _java_tests(cases, package)}


def _python_tests(cases: list[dict[str, Any]]) -> str:
    rows = "".join(f"    ({c['name']!r}, {c['steps']!r}, {c['expected']!r}),\n" for c in cases)
    return f'''"""{NOTE}"""

import unittest

from workflow import Refused, summary, workflow

CASES = [
{rows}]


def play(steps):
    record = workflow.start("creator", "2026-06-15T09:00:00")
    for n, step in enumerate(steps, 1):
        try:
            record = workflow.act(record, *step)
        except Refused as e:
            return e.code if n == len(steps) else f"step {{n}}: {{e.code}}"
    return summary(record)


class WorkflowCases(unittest.TestCase):
    def test_cases(self):
        for name, steps, expected in CASES:
            with self.subTest(name):
                self.assertEqual(play(steps), expected)


if __name__ == "__main__":
    unittest.main()
'''


def _javascript_tests(cases: list[dict[str, Any]]) -> str:
    rows = "".join("  " + json.dumps([c["name"], c["steps"], c["expected"]], ensure_ascii=False) + ",\n" for c in cases)
    return f'''// {NOTE}
import test from "node:test";
import assert from "node:assert/strict";
import {{ act, start, summary }} from "./workflow.mjs";

const CASES = [
{rows}];

function play(steps) {{
  let record = start("creator", "2026-06-15T09:00:00");
  for (const [i, step] of steps.entries()) {{
    try {{ record = act(record, ...step); }} catch (e) {{
      if (!e.code) throw e;
      return i + 1 === steps.length ? e.code : `step ${{i + 1}}: ${{e.code}}`;
    }}
  }}
  return summary(record);
}}

for (const [name, steps, expected] of CASES) test(name, () => assert.equal(play(steps), expected));
'''


def _java_step(step: list) -> str:
    action, actor, roles, data, comment, now, to = step
    pairs = ", ".join(f"{_text(k, 'java')}, {_text(v, 'java')}" for k, v in data.items())
    return (f"s({_text(action, 'java')}, {_text(actor, 'java')}, {_list([_text(r, 'java') for r in roles], 'java')}, {_text(comment, 'java')},"
            f" \"{now}\", {_text(to, 'java')}{', ' + pairs if pairs else ''})")


def _java_tests(cases: list[dict[str, Any]], package: str) -> str:
    # Each case is a method of its own: one method with all of them can be larger than Java permits.
    out = "\n".join(f"    @Test // {c['name']}\n    void case{i}() {{\n        assertEquals({_text(c['expected'], 'java')}, play("
                    + ",\n                ".join(_java_step(s) for s in c["steps"]) + "));\n    }\n" for i, c in enumerate(cases, 1))
    return f'''// {NOTE}
package {package};

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class WorkflowTest {{
    record Step(String action, String actor, List<String> roles, String comment, String now, String to, Map<String, Object> data) {{ }}

    static Step s(String action, String actor, List<String> roles, String comment, String now, String to, String... pairs) {{
        Map<String, Object> data = new HashMap<>();
        for (int i = 0; i < pairs.length; i += 2) data.put(pairs[i], pairs[i + 1]);
        return new Step(action, actor, roles, comment, now, to, data);
    }}

    static String play(Step... steps) {{
        Workflow.Rec r = Workflow.start("creator", "2026-06-15T09:00:00");
        for (int i = 0; i < steps.length; i++) {{
            Step s = steps[i];
            try {{
                r = Workflow.act(r, s.action(), s.actor(), s.roles(), s.data(), s.comment(), s.now(), s.to());
            }} catch (Workflow.Refused e) {{
                return i + 1 == steps.length ? e.code : "step " + (i + 1) + ": " + e.code;
            }}
        }}
        return r.summary();
    }}

{out}}}
'''


def _java(flow: dict, inputs: list, checks: dict[str, str], package: str) -> str:
    def names(items: list[str]) -> str:
        return _list([_text(i, "java") for i in items], "java")
    puts = []
    for n, t in flow["transitions"].items():
        steps = _list([f"new Step({_text(s['role'], 'java')}, {s['count']})" for s in t["steps"]], "java")
        puts.append(f'        FLOW.put("{n}", new Transition({names(t["from"])}, "{t["to"]}", {names(t["roles"])}, {str(t["comment"]).lower()},'
                    f' {names(t["not_by"])},\n                {steps}, {str(t["parallel"]).lower()}, "{t["reject_to"]}", "{t["escalate_to"]}",'
                    f' {t["escalate_after"]}));')
    puts += [f'        TIMEOUTS.put("{s}", new Timeout({x["hours"]}, "{x["transition"]}"));' for s, x in flow["timeouts"].items()]
    puts += [f'        CONDITIONS.put("{n}", d -> {c});' for n, c in checks.items()]
    puts += [f'        INPUTS.add(new BusinessRules.Input("{n}", "{k}", {str(req).lower()}, {names(allowed)}));' for n, k, req, allowed in inputs]
    return (JAVA.replace("NOTE", NOTE).replace("PACKAGE", package).replace("INITIAL", flow["initial"])
            .replace("//FLOW", "\n".join(puts)))


JAVASCRIPT = r"""// NOTE
// The state of one record is plain data: keep it as JSON and save it together with the record in ONE transaction.
import { Run, shift, test } from "./businessRules.mjs";

//FLOW

export class Refused extends Error {
  constructor(code) { super(code); this.code = code; }
}

function holds(name, data) {
  if (!Object.hasOwn(CONDITIONS, name)) return true;
  const read = new Run(data, "", [], "").read(INPUTS);
  if (!read) throw new Refused("input");
  return CONDITIONS[name](read);
}

const event = (r, actor, action, to, comment, at) => ({ at, actor, action, from: r.state, to, comment });
const move = (r, action, actor, to, comment, now) => ({ state: to, since: now, pending: null, history: [...r.history, event(r, actor, action, to, comment, now)] });
const note = (r, action, actor, comment, now) => ({ ...r, history: [...r.history, event(r, actor, action, r.state, comment, now)] });
const have = (roles, list) => roles.some((x) => list.includes(x));

export function start(actor, now) {
  return { state: FLOW.initial, since: now, pending: null, history: [{ at: now, actor, action: "start", from: "", to: FLOW.initial, comment: "" }] };
}

export function act(r, action, actor, roles, data, comment, now, to = "") {
  if (["approve", "reject", "withdraw", "delegate"].includes(action)) return decide(r, action, actor, roles, comment, now, to);
  const t = Object.hasOwn(FLOW.transitions, action) ? FLOW.transitions[action] : null;
  if (!t) throw new Refused("unknown");
  if (r.pending) throw new Refused("waiting");
  if (!t.from.includes(r.state)) throw new Refused("wrong_state");
  if (!have(roles, t.roles)) throw new Refused("not_permitted");
  if (r.history.some((e) => e.actor === actor && t.not_by.includes(e.action))) throw new Refused("same_person");
  if (t.comment && !comment.trim()) throw new Refused("comment");
  if (!holds(action, data)) throw new Refused("condition");
  const steps = t.steps.filter((s, i) => holds(`${action}#${i + 1}`, data)).map((s) => ({ role: s.role, need: s.count, given: [], delegates: [] }));
  if (!steps.length) return move(r, action, actor, t.to, comment, now);
  return note({ ...r, pending: { action, by: actor, at: now, steps, escalated: false } }, action, actor, comment, now);
}

function decide(r, action, actor, roles, comment, now, to) {
  if (!r.pending) throw new Refused("nothing_pending");
  const p = structuredClone(r.pending), t = FLOW.transitions[p.action];
  if (action === "withdraw") {
    if (actor !== p.by) throw new Refused("not_permitted");
    return note({ ...r, pending: null }, action, actor, comment, now);
  }
  if (actor === p.by) throw new Refused("same_person");
  let steps = p.steps.filter((s) => s.given.length < s.need);
  if (!t.parallel) steps = steps.slice(0, 1);
  const mine = steps.find((s) => roles.includes(s.role) || s.delegates.includes(actor) || (p.escalated && roles.includes(t.escalate_to)));
  if (!mine) throw new Refused("not_permitted");
  if (action === "reject") {
    if (!comment.trim()) throw new Refused("comment");
    return t.reject_to ? move(r, action, actor, t.reject_to, comment, now) : note({ ...r, pending: null }, action, actor, comment, now);
  }
  if (p.steps.some((s) => s.given.includes(actor))) throw new Refused("already");
  if (action === "delegate") {
    if (!to || to === p.by || to === actor) throw new Refused("same_person");
    mine.delegates.push(to);
    return note({ ...r, pending: p }, action, actor, comment ? `${to}: ${comment}` : to, now);
  }
  mine.given.push(actor);
  const next = note({ ...r, pending: p }, action, actor, comment, now);
  return p.steps.every((s) => s.given.length >= s.need) ? move(next, p.action, p.by, t.to, "", now) : next;
}

const passed = (since, hours, now) => now >= (shift("datetime", since, "1", String(hours * 60)) ?? "~");

// Call it regularly, for example every hour: what happens when nobody acts in time.
export function tick(r, now) {
  const p = r.pending;
  if (p) {
    const t = FLOW.transitions[p.action];
    if (!t.escalate_to || p.escalated || !passed(p.at, t.escalate_after, now)) return r;
    return note({ ...r, pending: { ...p, escalated: true } }, "escalate", "system", t.escalate_to, now);
  }
  const limit = Object.hasOwn(FLOW.timeouts, r.state) ? FLOW.timeouts[r.state] : null;
  return limit && passed(r.since, limit.hours, now) ? move(r, limit.transition, "system", FLOW.transitions[limit.transition].to, "", now) : r;
}

export function summary(r) {
  const p = r.pending, last = r.history.at(-1);
  const waits = p ? `${p.action}${p.escalated ? "!" : ""}:${p.steps.map((s) => `${s.role} ${s.given.length}/${s.need}`).join(",")}` : "";
  return `${r.state} | ${waits} | ${r.history.length} | ${last.actor} ${last.action}`;
}

export { test };
"""

JAVA = r"""// NOTE
package PACKAGE;

import static PACKAGE.BusinessRules.shift;
import static PACKAGE.BusinessRules.test;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Predicate;

/** Keep the state of a record together with the record, and save both in ONE transaction. */
public final class Workflow {
    record Step(String role, int count) { }

    record Transition(List<String> from, String to, List<String> roles, boolean comment, List<String> notBy, List<Step> steps,
                      boolean parallel, String rejectTo, String escalateTo, int escalateAfter) { }

    record Timeout(int hours, String transition) { }

    /** One line of the history. */
    public record Event(String at, String actor, String action, String from, String to, String comment) { }

    /** An approval step that waits: who has approved, and who may do it for somebody else. */
    public record Vote(String role, int need, List<String> given, List<String> delegates) {
        boolean open() {
            return given.size() < need;
        }
    }

    /** A transition that waits for approvals. */
    public record Pending(String action, String by, String at, List<Vote> steps, boolean escalated) { }

    /** The state of one record. It is never changed; each action gives a new one. */
    public record Rec(String state, String since, Pending pending, List<Event> history) {
        public String summary() {
            List<String> votes = new ArrayList<>();
            if (pending != null) for (Vote v : pending.steps()) votes.add(v.role() + " " + v.given().size() + "/" + v.need());
            String waits = pending == null ? "" : pending.action() + (pending.escalated() ? "!" : "") + ":" + String.join(",", votes);
            Event last = history.get(history.size() - 1);
            return state + " | " + waits + " | " + history.size() + " | " + last.actor() + " " + last.action();
        }
    }

    /** The action is not permitted; the code says why. */
    public static final class Refused extends RuntimeException {
        public final String code;

        Refused(String code) {
            super(code);
            this.code = code;
        }
    }

    private static final Map<String, Transition> FLOW = new HashMap<>();
    private static final Map<String, Timeout> TIMEOUTS = new HashMap<>();
    private static final Map<String, Predicate<Map<String, String>>> CONDITIONS = new HashMap<>();
    private static final List<BusinessRules.Input> INPUTS = new ArrayList<>();

    static {
//FLOW
    }

    private Workflow() { }

    private static boolean holds(String name, Map<String, ?> data) {
        if (!CONDITIONS.containsKey(name)) return true;
        Map<String, String> read = new BusinessRules.Run(data, "", List.of(), "").read(INPUTS);
        if (read == null) throw new Refused("input");
        return CONDITIONS.get(name).test(read);
    }

    private static Rec next(Rec r, String action, String actor, String to, Pending pending, String comment, String now, boolean moved) {
        List<Event> history = new ArrayList<>(r.history());
        history.add(new Event(now, actor, action, r.state(), to, comment));
        return new Rec(to, moved ? now : r.since(), pending, List.copyOf(history));
    }

    private static Rec move(Rec r, String action, String actor, String to, String comment, String now) {
        return next(r, action, actor, to, null, comment, now, true);
    }

    private static Rec note(Rec r, String action, String actor, Pending pending, String comment, String now) {
        return next(r, action, actor, r.state(), pending, comment, now, false);
    }

    public static Rec start(String actor, String now) {
        return new Rec("INITIAL", now, null, List.of(new Event(now, actor, "start", "", "INITIAL", "")));
    }

    public static Rec act(Rec r, String action, String actor, List<String> roles, Map<String, ?> data, String comment, String now, String to) {
        if (List.of("approve", "reject", "withdraw", "delegate").contains(action)) return decide(r, action, actor, roles, comment, now, to);
        Transition t = FLOW.get(action);
        if (t == null) throw new Refused("unknown");
        if (r.pending() != null) throw new Refused("waiting");
        if (!t.from().contains(r.state())) throw new Refused("wrong_state");
        if (roles.stream().noneMatch(t.roles()::contains)) throw new Refused("not_permitted");
        if (r.history().stream().anyMatch(e -> e.actor().equals(actor) && t.notBy().contains(e.action()))) throw new Refused("same_person");
        if (t.comment() && comment.isBlank()) throw new Refused("comment");
        if (!holds(action, data)) throw new Refused("condition");
        List<Vote> steps = new ArrayList<>();
        for (int i = 0; i < t.steps().size(); i++) {
            if (holds(action + "#" + (i + 1), data)) steps.add(new Vote(t.steps().get(i).role(), t.steps().get(i).count(), List.of(), List.of()));
        }
        if (steps.isEmpty()) return move(r, action, actor, t.to(), comment, now);
        return note(r, action, actor, new Pending(action, actor, now, steps, false), comment, now);
    }

    private static List<String> plus(List<String> names, String name) {
        List<String> out = new ArrayList<>(names);
        out.add(name);
        return List.copyOf(out);
    }

    private static Rec decide(Rec r, String action, String actor, List<String> roles, String comment, String now, String to) {
        Pending p = r.pending();
        if (p == null) throw new Refused("nothing_pending");
        Transition t = FLOW.get(p.action());
        if (action.equals("withdraw")) {
            if (!actor.equals(p.by())) throw new Refused("not_permitted");
            return note(r, action, actor, null, comment, now);
        }
        if (actor.equals(p.by())) throw new Refused("same_person");
        int mine = -1;
        for (int i = 0; i < p.steps().size() && mine < 0; i++) {
            Vote v = p.steps().get(i);
            if (!v.open()) continue;
            if (roles.contains(v.role()) || v.delegates().contains(actor) || (p.escalated() && roles.contains(t.escalateTo()))) mine = i;
            else if (!t.parallel()) break;
        }
        if (mine < 0) throw new Refused("not_permitted");
        if (action.equals("reject")) {
            if (comment.isBlank()) throw new Refused("comment");
            return t.rejectTo().isEmpty() ? note(r, action, actor, null, comment, now) : move(r, action, actor, t.rejectTo(), comment, now);
        }
        if (p.steps().stream().anyMatch(v -> v.given().contains(actor))) throw new Refused("already");
        Vote v = p.steps().get(mine);
        List<Vote> steps = new ArrayList<>(p.steps());
        if (action.equals("delegate")) {
            if (to == null || to.isEmpty() || to.equals(p.by()) || to.equals(actor)) throw new Refused("same_person");
            steps.set(mine, new Vote(v.role(), v.need(), v.given(), plus(v.delegates(), to)));
            return note(r, action, actor, new Pending(p.action(), p.by(), p.at(), steps, p.escalated()), comment.isEmpty() ? to : to + ": " + comment, now);
        }
        steps.set(mine, new Vote(v.role(), v.need(), plus(v.given(), actor), v.delegates()));
        Rec next = note(r, action, actor, new Pending(p.action(), p.by(), p.at(), steps, p.escalated()), comment, now);
        return steps.stream().noneMatch(Vote::open) ? move(next, p.action(), p.by(), t.to(), "", now) : next;
    }

    private static boolean passed(String since, int hours, String now) {
        String end = shift("datetime", since, "1", String.valueOf(hours * 60));
        return end != null && now.compareTo(end) >= 0;
    }

    /** Call it regularly, for example every hour: what happens when nobody acts in time. */
    public static Rec tick(Rec r, String now) {
        Pending p = r.pending();
        if (p != null) {
            Transition t = FLOW.get(p.action());
            if (t.escalateTo().isEmpty() || p.escalated() || !passed(p.at(), t.escalateAfter(), now)) return r;
            return note(r, "escalate", "system", new Pending(p.action(), p.by(), p.at(), p.steps(), true), t.escalateTo(), now);
        }
        Timeout limit = TIMEOUTS.get(r.state());
        return limit != null && passed(r.since(), limit.hours(), now)
                ? move(r, limit.transition(), "system", FLOW.get(limit.transition()).to(), "", now) : r;
    }
}
"""
