"""Program code from an approved workflow, for Python, JavaScript, Java, PHP and C#, with tests. No language model is involved.

The code uses the runtime of the business rules (rule_code.py) for values and conditions, so both are written together.
``tests/test_workflow_engine.py`` runs all languages and compares them with the engine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import workflow_runtime as wr
from .rule_code import LANGUAGES, NOTE as _NOTE, _condition, _list, PACKAGES, _text, generate as generate_rules, php_value
from .rules import input_list
from .workflow import cases_for, conditions, normal

NOTE = _NOTE.replace("business rules", "workflow").replace("change the rule", "change the workflow")


def generate(flow: dict[str, Any], lang: str, rules: dict[str, dict[str, Any]] | None = None, *, package: str = ""
             ) -> dict[str, str]:
    """File name -> content, together with the code of ``rules`` (the approved business rules, possibly none)."""
    package = package or PACKAGES.get(lang, "com.example.rules")
    files = generate_rules(rules or {}, lang, package=package)
    data, checks, inputs = _parts(flow, lang)
    cases = cases_for(flow)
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
    if lang == "php":
        return files | {"Refused.php": PHP_REFUSED.replace("NOTE", NOTE).replace("PACKAGE", package), "Workflow.php": PHP.replace("NOTE", NOTE).replace("PACKAGE", package),
                        "WorkflowDefinition.php": php_flow("WorkflowDefinition", flow, package), "WorkflowTest.php": _php_tests(cases, package)}
    if lang == "csharp":
        return files | {"Workflow.cs": CSHARP.replace("NOTE", NOTE).replace("PACKAGE", package),
                        "WorkflowDefinition.cs": csharp_flow("WorkflowDefinition", flow, package), "WorkflowTest.cs": _csharp_tests(cases, package)}
    return files | {"WorkflowEngine.java": JAVA.replace("NOTE", NOTE).replace("PACKAGE", package), "Workflow.java": java_flow("Workflow", flow, package),
                    "WorkflowTest.java": _java_tests(cases, package)}


def _parts(flow: dict[str, Any], lang: str) -> tuple[dict, dict[str, str], list]:
    kinds = {n: s["type"] for n, s in (flow.get("inputs") or {}).items()}
    return normal(flow), {n: _condition(c, kinds, lang) for n, c in conditions(flow).items()}, input_list({"inputs": flow.get("inputs") or {}})


def php_flow(name: str, flow: dict[str, Any], package: str) -> str:
    """The class of one workflow; an application has one for each."""
    data, checks, inputs = _parts(flow, "php")
    body = "".join(f"            {_text(n, 'php')} => fn (array $d): bool => {c},\n" for n, c in checks.items())
    moves = "".join(f"                {_text(n, 'php')} => {php_value(t)},\n" for n, t in data["transitions"].items())
    return f"""<?php
// {NOTE}

declare(strict_types=1);

namespace {package};

final class {name}
{{
    public static function create(): Workflow
    {{
        return new Workflow([
            'initial' => {_text(data['initial'], 'php')},
            'timeouts' => {php_value(data['timeouts'])},
            'transitions' => [
{moves}            ],
        ], {php_value(inputs)}, [
{body}        ]);
    }}
}}
"""


def csharp_flow(name: str, flow: dict[str, Any], package: str) -> str:
    data, checks, inputs = _parts(flow, "csharp")
    t = lambda v: _text(v, "csharp")  # noqa: E731
    yes = lambda v: str(v).lower()  # noqa: E731
    names = lambda items: _list([t(i) for i in items], "csharp")  # noqa: E731
    moves = "".join(f"            [{t(n)}] = new({names(m['from'])}, {t(m['to'])}, {names(m['roles'])}, {yes(m['comment'])}, {names(m['not_by'])},\n                ["
                    + ", ".join(f"new({t(s['role'])}, {s['count']})" for s in m["steps"])
                    + f"], {yes(m['parallel'])}, {t(m['reject_to'])}, {t(m['escalate_to'])}, {m['escalate_after']}),\n" for n, m in data["transitions"].items())
    limits = "".join(f"            [{t(s)}] = new({x['hours']}, {t(x['transition'])}),\n" for s, x in data["timeouts"].items())
    body = "".join(f"            [{t(n)}] = d => {c},\n" for n, c in checks.items())
    reads = ", ".join(f"new({t(n)}, {t(k)}, {yes(req)}, {names(allowed)})" for n, k, req, allowed in inputs)
    return f"""// {NOTE}
#nullable enable
namespace {package};

public static class {name}
{{
    public static Workflow Create() => new({t(data['initial'])},
        new()
        {{
{moves}        }},
        new()
        {{
{limits}        }},
        [{reads}],
        new()
        {{
{body}        }});
}}
"""


def java_flow(name: str, flow: dict[str, Any], package: str) -> str:
    data, checks, inputs = _parts(flow, "java")
    names = lambda items: _list([_text(i, "java") for i in items], "java")  # noqa: E731
    puts = []
    for n, t in data["transitions"].items():
        steps = _list([f"new WorkflowEngine.Step({_text(s['role'], 'java')}, {s['count']})" for s in t["steps"]], "java")
        puts.append(f'        ENGINE.transition("{n}", new WorkflowEngine.Transition({names(t["from"])}, "{t["to"]}", {names(t["roles"])},'
                    f' {str(t["comment"]).lower()}, {names(t["not_by"])},\n                {steps}, {str(t["parallel"]).lower()}, "{t["reject_to"]}",'
                    f' "{t["escalate_to"]}", {t["escalate_after"]}));')
    puts += [f'        ENGINE.timeout("{s}", new WorkflowEngine.Timeout({x["hours"]}, "{x["transition"]}"));' for s, x in data["timeouts"].items()]
    puts += [f'        ENGINE.condition("{n}", d -> {c});' for n, c in checks.items()]
    puts += [f'        ENGINE.input(new BusinessRules.Input("{n}", "{k}", {str(req).lower()}, {names(allowed)}));' for n, k, req, allowed in inputs]
    lines = "\n".join(puts)
    return f"""// {NOTE}
package {package};

import static {package}.BusinessRules.shift;
import static {package}.BusinessRules.test;

import java.util.Arrays;
import java.util.List;

/** The states, transitions and conditions of one workflow. */
public final class {name} {{
    public static final WorkflowEngine ENGINE = new WorkflowEngine("{data["initial"]}");

    static {{
{lines}
    }}

    private {name}() {{ }}
}}
"""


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
        WorkflowEngine.Rec r = Workflow.ENGINE.start("creator", "2026-06-15T09:00:00");
        for (int i = 0; i < steps.length; i++) {{
            Step s = steps[i];
            try {{
                r = Workflow.ENGINE.act(r, s.action(), s.actor(), s.roles(), s.data(), s.comment(), s.now(), s.to());
            }} catch (WorkflowEngine.Refused e) {{
                return i + 1 == steps.length ? e.code : "step " + (i + 1) + ": " + e.code;
            }}
        }}
        return r.summary();
    }}

{out}}}
'''


def _php_tests(cases: list[dict[str, Any]], package: str) -> str:
    rows = "".join("            " + php_value([c["name"], c["steps"], c["expected"]]) + ",\n" for c in cases)
    return f"""<?php
// {NOTE}

declare(strict_types=1);

namespace Tests\\Unit;

use {package}\\Refused;
use {package}\\Workflow;
use {package}\\WorkflowDefinition;
use PHPUnit\\Framework\\TestCase;

final class WorkflowTest extends TestCase
{{
    /** @param list<array<int, mixed>> $steps */
    private function play(array $steps): string
    {{
        $workflow = WorkflowDefinition::create();
        $record = $workflow->start('creator', '2026-06-15T09:00:00');
        foreach ($steps as $i => $step) {{
            try {{
                $record = $workflow->act($record, ...$step);
            }} catch (Refused $e) {{
                return $i + 1 === count($steps) ? $e->reason : 'step ' . ($i + 1) . ": $e->reason";
            }}
        }}
        return Workflow::summary($record);
    }}

    public function test_cases(): void
    {{
        foreach ([
{rows}        ] as [$name, $steps, $expected]) {{
            $this->assertSame($expected, $this->play($steps), $name);
        }}
    }}
}}
"""


def _csharp_tests(cases: list[dict[str, Any]], package: str) -> str:
    t = lambda v: _text(v, "csharp")  # noqa: E731

    def step(s: list) -> str:
        action, actor, roles, data, comment, now, to = s
        values = ", ".join(f"[{t(k)}] = {t(v)}" for k, v in data.items())
        return f"new({t(action)}, {t(actor)}, {_list([t(r) for r in roles], 'csharp')}, new() {{ {values} }}, {t(comment)}, {t(now)}, {t(to)})"

    rows = "".join(f"        yield return [{t(c['name'])}, new Step[] {{ {', '.join(step(s) for s in c['steps'])} }}, {t(c['expected'])}];\n" for c in cases)
    return f"""// {NOTE}
#nullable enable
using System.Collections.Generic;
using Xunit;

namespace {package};

public class WorkflowTest
{{
    public record Step(string Action, string Actor, string[] Roles, Dictionary<string, object?> Data, string Comment, string Now, string To);

    public static IEnumerable<object[]> Cases()
    {{
{rows}    }}

    private static string Play(Step[] steps)
    {{
        var workflow = WorkflowDefinition.Create();
        var record = workflow.Start("creator", "2026-06-15T09:00:00");
        for (var i = 0; i < steps.Length; i++)
        {{
            var s = steps[i];
            try
            {{
                record = workflow.Act(record, s.Action, s.Actor, s.Roles, s.Data, s.Comment, s.Now, s.To);
            }}
            catch (Refused e)
            {{
                return i + 1 == steps.Length ? e.Code : $"step {{i + 1}}: {{e.Code}}";
            }}
        }}
        return record.Summary();
    }}

    [Theory]
    [MemberData(nameof(Cases))]
    public void Case(string name, Step[] steps, string expected)
    {{
        Assert.False(string.IsNullOrEmpty(name));
        Assert.Equal(expected, Play(steps));
    }}
}}
"""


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

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Predicate;

/** Keep the state of a record together with the record, and save both in ONE transaction. */
public final class WorkflowEngine {
    public record Step(String role, int count) { }

    public record Transition(List<String> from, String to, List<String> roles, boolean comment, List<String> notBy, List<Step> steps,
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

    private final Map<String, Transition> flow = new HashMap<>();
    private final Map<String, Timeout> timeouts = new HashMap<>();
    private final Map<String, Predicate<Map<String, String>>> conditions = new HashMap<>();
    private final List<BusinessRules.Input> inputs = new ArrayList<>();
    private final String initial;

    WorkflowEngine(String initial) {
        this.initial = initial;
    }

    void transition(String name, Transition t) {
        flow.put(name, t);
    }

    /** One step as the workflow defines it, null for approve, reject and the like. */
    public Transition find(String name) {
        return flow.get(name);
    }

    void timeout(String state, Timeout t) {
        timeouts.put(state, t);
    }

    void condition(String name, Predicate<Map<String, String>> test) {
        conditions.put(name, test);
    }

    void input(BusinessRules.Input in) {
        inputs.add(in);
    }

    private boolean holds(String name, Map<String, ?> data) {
        if (!conditions.containsKey(name)) return true;
        Map<String, String> read = new BusinessRules.Run(data, "", List.of(), "").read(inputs);
        if (read == null) throw new Refused("input");
        return conditions.get(name).test(read);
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

    public Rec start(String actor, String now) {
        return new Rec(initial, now, null, List.of(new Event(now, actor, "start", "", initial, "")));
    }

    public Rec act(Rec r, String action, String actor, List<String> roles, Map<String, ?> data, String comment, String now, String to) {
        if (List.of("approve", "reject", "withdraw", "delegate").contains(action)) return decide(r, action, actor, roles, comment, now, to);
        Transition t = flow.get(action);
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

    private Rec decide(Rec r, String action, String actor, List<String> roles, String comment, String now, String to) {
        Pending p = r.pending();
        if (p == null) throw new Refused("nothing_pending");
        Transition t = flow.get(p.action());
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
    public Rec tick(Rec r, String now) {
        Pending p = r.pending();
        if (p != null) {
            Transition t = flow.get(p.action());
            if (t.escalateTo().isEmpty() || p.escalated() || !passed(p.at(), t.escalateAfter(), now)) return r;
            return note(r, "escalate", "system", new Pending(p.action(), p.by(), p.at(), p.steps(), true), t.escalateTo(), now);
        }
        Timeout limit = timeouts.get(r.state());
        return limit != null && passed(r.since(), limit.hours(), now)
                ? move(r, limit.transition(), "system", flow.get(limit.transition()).to(), "", now) : r;
    }
}
"""

PHP_REFUSED = r"""<?php
// NOTE

declare(strict_types=1);

namespace PACKAGE;

/** The action is not permitted; the reason is a short code. */
final class Refused extends \RuntimeException
{
    public function __construct(public readonly string $reason)
    {
        parent::__construct($reason);
    }
}
"""

PHP = r"""<?php
// NOTE
// The state of one record is a plain array: keep it as JSON and save it together with the record in ONE transaction.

declare(strict_types=1);

namespace PACKAGE;

final class Workflow
{
    /**
     * @param array<string, mixed> $flow
     * @param list<array{string, string, bool, list<string>}> $inputs
     * @param array<string, \Closure> $conditions
     */
    public function __construct(private array $flow, private array $inputs, private array $conditions)
    {
    }

    /** One step as the workflow defines it, null for approve, reject and the like. @return ?array<string, mixed> */
    public function transition(string $name): ?array
    {
        return $this->flow['transitions'][$name] ?? null;
    }

    /** @return array<string, mixed> */
    public function start(string $actor, string $now): array
    {
        $state = $this->flow['initial'];
        return ['state' => $state, 'since' => $now, 'pending' => null,
            'history' => [['at' => $now, 'actor' => $actor, 'action' => 'start', 'from' => '', 'to' => $state, 'comment' => '']]];
    }

    /** @param array<string, mixed> $data */
    private function holds(string $name, array $data): bool
    {
        if (!isset($this->conditions[$name])) {
            return true;
        }
        $read = (new Run($data, '', [], ''))->read($this->inputs);
        if ($read === null) {
            throw new Refused('input');
        }
        return $this->conditions[$name]($read);
    }

    /**
     * The record after the action; the given one is not changed. $to: who gets the vote, for "delegate".
     *
     * @param array<string, mixed> $r @param list<string> $roles @param array<string, mixed> $data @return array<string, mixed>
     */
    public function act(array $r, string $action, string $actor, array $roles, array $data, string $comment, string $now, string $to = ''): array
    {
        if (in_array($action, ['approve', 'reject', 'withdraw', 'delegate'], true)) {
            return $this->decide($r, $action, $actor, $roles, $comment, $now, $to);
        }
        $t = $this->flow['transitions'][$action] ?? throw new Refused('unknown');
        if ($r['pending']) {
            throw new Refused('waiting');
        }
        if (!in_array($r['state'], $t['from'], true)) {
            throw new Refused('wrong_state');
        }
        if (!array_intersect($roles, $t['roles'])) {
            throw new Refused('not_permitted');
        }
        foreach ($r['history'] as $e) {
            if ($e['actor'] === $actor && in_array($e['action'], $t['not_by'], true)) {
                throw new Refused('same_person');
            }
        }
        if ($t['comment'] && trim($comment) === '') {
            throw new Refused('comment');
        }
        if (!$this->holds($action, $data)) {
            throw new Refused('condition');
        }
        $steps = [];
        foreach ($t['steps'] as $i => $s) {
            if ($this->holds($action . '#' . ($i + 1), $data)) {
                $steps[] = ['role' => $s['role'], 'need' => $s['count'], 'given' => [], 'delegates' => []];
            }
        }
        if (!$steps) {
            return $this->move($r, $action, $actor, $t['to'], $comment, $now);
        }
        $r['pending'] = ['action' => $action, 'by' => $actor, 'at' => $now, 'steps' => $steps, 'escalated' => false];
        return $this->note($r, $action, $actor, $comment, $now);
    }

    /** @param array<string, mixed> $r @return array<string, mixed> */
    private function move(array $r, string $action, string $actor, string $to, string $comment, string $now): array
    {
        $r['history'][] = ['at' => $now, 'actor' => $actor, 'action' => $action, 'from' => $r['state'], 'to' => $to, 'comment' => $comment];
        return ['state' => $to, 'since' => $now, 'pending' => null] + $r;
    }

    /** @param array<string, mixed> $r @return array<string, mixed> */
    private function note(array $r, string $action, string $actor, string $comment, string $now): array
    {
        $r['history'][] = ['at' => $now, 'actor' => $actor, 'action' => $action, 'from' => $r['state'], 'to' => $r['state'], 'comment' => $comment];
        return $r;
    }

    /** @param array<string, mixed> $r @param list<string> $roles @return array<string, mixed> */
    private function decide(array $r, string $action, string $actor, array $roles, string $comment, string $now, string $to): array
    {
        $p = $r['pending'] ?? throw new Refused('nothing_pending');
        $t = $this->flow['transitions'][$p['action']];
        if ($action === 'withdraw') {
            if ($actor !== $p['by']) {
                throw new Refused('not_permitted');
            }
            return $this->note(['pending' => null] + $r, $action, $actor, $comment, $now);
        }
        if ($actor === $p['by']) {
            throw new Refused('same_person');
        }
        $mine = null;
        foreach ($p['steps'] as $i => $s) {
            if (count($s['given']) >= $s['need']) {
                continue;
            }
            if (in_array($s['role'], $roles, true) || in_array($actor, $s['delegates'], true) || ($p['escalated'] && in_array($t['escalate_to'], $roles, true))) {
                $mine = $i;
                break;
            }
            if (!$t['parallel']) {
                break;
            }
        }
        if ($mine === null) {
            throw new Refused('not_permitted');
        }
        if ($action === 'reject') {
            if (trim($comment) === '') {
                throw new Refused('comment');
            }
            return $t['reject_to'] !== '' ? $this->move($r, $action, $actor, $t['reject_to'], $comment, $now)
                : $this->note(['pending' => null] + $r, $action, $actor, $comment, $now);
        }
        foreach ($p['steps'] as $s) {
            if (in_array($actor, $s['given'], true)) {
                throw new Refused('already');
            }
        }
        if ($action === 'delegate') {
            if ($to === '' || $to === $p['by'] || $to === $actor) {
                throw new Refused('same_person');
            }
            $p['steps'][$mine]['delegates'][] = $to;
            return $this->note(['pending' => $p] + $r, $action, $actor, $comment !== '' ? "$to: $comment" : $to, $now);
        }
        $p['steps'][$mine]['given'][] = $actor;
        $r = $this->note(['pending' => $p] + $r, $action, $actor, $comment, $now);
        foreach ($p['steps'] as $s) {
            if (count($s['given']) < $s['need']) {
                return $r;
            }
        }
        return $this->move($r, $p['action'], $p['by'], $t['to'], '', $now);
    }

    private static function passed(string $since, int $hours, string $now): bool
    {
        $end = RuleRuntime::shift('datetime', $since, '1', (string) ($hours * 60));
        return $end !== null && strcmp($now, $end) >= 0;
    }

    /** Call it regularly, for example every hour: what happens when nobody acts in time. @param array<string, mixed> $r @return array<string, mixed> */
    public function tick(array $r, string $now): array
    {
        if ($p = $r['pending']) {
            $t = $this->flow['transitions'][$p['action']];
            if ($t['escalate_to'] === '' || $p['escalated'] || !self::passed($p['at'], $t['escalate_after'], $now)) {
                return $r;
            }
            return $this->note(['pending' => ['escalated' => true] + $p] + $r, 'escalate', 'system', $t['escalate_to'], $now);
        }
        $limit = $this->flow['timeouts'][$r['state']] ?? null;
        return $limit && self::passed($r['since'], $limit['hours'], $now)
            ? $this->move($r, $limit['transition'], 'system', $this->flow['transitions'][$limit['transition']]['to'], '', $now) : $r;
    }

    /** @param array<string, mixed> $r */
    public static function summary(array $r): string
    {
        $p = $r['pending'];
        $waits = $p ? $p['action'] . ($p['escalated'] ? '!' : '') . ':'
            . implode(',', array_map(fn ($s) => $s['role'] . ' ' . count($s['given']) . '/' . $s['need'], $p['steps'])) : '';
        $last = $r['history'][count($r['history']) - 1];
        return "{$r['state']} | $waits | " . count($r['history']) . " | {$last['actor']} {$last['action']}";
    }
}
"""

CSHARP = r"""// NOTE
// The state of one record is plain data: keep it as JSON and save it together with the record in ONE transaction.
#nullable enable
using System;
using System.Collections.Generic;
using System.Linq;

namespace PACKAGE;

public record WorkflowStep(string Role, int Count);

public record Transition(string[] From, string To, string[] Roles, bool Comment, string[] NotBy, WorkflowStep[] Steps, bool Parallel,
    string RejectTo, string EscalateTo, int EscalateAfter);

public record StateTimeout(int Hours, string Transition);

/// <summary>One line of the history.</summary>
public record WorkflowEvent(string At, string Actor, string Action, string From, string To, string Comment);

/// <summary>An approval step that waits: who has approved, and who may do it for somebody else.</summary>
public record Vote(string Role, int Need, List<string> Given, List<string> Delegates)
{
    internal bool Open => Given.Count < Need;
}

/// <summary>A transition that waits for approvals.</summary>
public record Pending(string Action, string By, string At, List<Vote> Steps, bool Escalated);

/// <summary>The state of one record. It is never changed; each action gives a new one.</summary>
public record WorkflowRecord(string State, string Since, Pending? Pending, List<WorkflowEvent> History)
{
    public string Summary()
    {
        var waits = Pending is null ? "" : Pending.Action + (Pending.Escalated ? "!" : "") + ":"
            + string.Join(",", Pending.Steps.Select(s => $"{s.Role} {s.Given.Count}/{s.Need}"));
        return $"{State} | {waits} | {History.Count} | {History[^1].Actor} {History[^1].Action}";
    }
}

/// <summary>The action is not permitted; the code says why.</summary>
public sealed class Refused(string code) : Exception(code)
{
    public string Code { get; } = code;
}

public sealed class Workflow(string initial, Dictionary<string, Transition> flow, Dictionary<string, StateTimeout> timeouts, RuleInput[] inputs,
    Dictionary<string, Func<Dictionary<string, string?>, bool>> conditions)
{
    /// <summary>One step as the workflow defines it, null for approve, reject and the like.</summary>
    public Transition? Find(string name) => flow.GetValueOrDefault(name);

    public WorkflowRecord Start(string actor, string now) => new(initial, now, null, [new(now, actor, "start", "", initial, "")]);

    private bool Holds(string name, IReadOnlyDictionary<string, object?> data)
    {
        if (!conditions.TryGetValue(name, out var test)) return true;
        return test(new Run(data, "", [], "").Read(inputs) ?? throw new Refused("input"));
    }

    private static WorkflowRecord Move(WorkflowRecord r, string action, string actor, string to, string comment, string now) =>
        new(to, now, null, [.. r.History, new(now, actor, action, r.State, to, comment)]);

    private static WorkflowRecord Note(WorkflowRecord r, string action, string actor, string comment, string now) =>
        r with { History = [.. r.History, new(now, actor, action, r.State, r.State, comment)] };

    public WorkflowRecord Act(WorkflowRecord r, string action, string actor, IReadOnlyList<string> roles, IReadOnlyDictionary<string, object?> data,
        string comment, string now, string to = "")
    {
        if (action is "approve" or "reject" or "withdraw" or "delegate") return Decide(r, action, actor, roles, comment, now, to);
        if (!flow.TryGetValue(action, out var t)) throw new Refused("unknown");
        if (r.Pending is not null) throw new Refused("waiting");
        if (!t.From.Contains(r.State)) throw new Refused("wrong_state");
        if (!roles.Any(t.Roles.Contains)) throw new Refused("not_permitted");
        if (r.History.Any(e => e.Actor == actor && t.NotBy.Contains(e.Action))) throw new Refused("same_person");
        if (t.Comment && string.IsNullOrWhiteSpace(comment)) throw new Refused("comment");
        if (!Holds(action, data)) throw new Refused("condition");
        var steps = t.Steps.Where((_, i) => Holds($"{action}#{i + 1}", data)).Select(s => new Vote(s.Role, s.Count, [], [])).ToList();
        if (steps.Count == 0) return Move(r, action, actor, t.To, comment, now);
        return Note(r with { Pending = new Pending(action, actor, now, steps, false) }, action, actor, comment, now);
    }

    private WorkflowRecord Decide(WorkflowRecord r, string action, string actor, IReadOnlyList<string> roles, string comment, string now, string to)
    {
        var p = r.Pending ?? throw new Refused("nothing_pending");
        var t = flow[p.Action];
        if (action == "withdraw")
        {
            if (actor != p.By) throw new Refused("not_permitted");
            return Note(r with { Pending = null }, action, actor, comment, now);
        }
        if (actor == p.By) throw new Refused("same_person");
        var open = p.Steps.Where(s => s.Open).Take(t.Parallel ? int.MaxValue : 1);
        var mine = open.FirstOrDefault(s => roles.Contains(s.Role) || s.Delegates.Contains(actor) || (p.Escalated && roles.Contains(t.EscalateTo)))
            ?? throw new Refused("not_permitted");
        if (action == "reject")
        {
            if (string.IsNullOrWhiteSpace(comment)) throw new Refused("comment");
            return t.RejectTo != "" ? Move(r, action, actor, t.RejectTo, comment, now) : Note(r with { Pending = null }, action, actor, comment, now);
        }
        if (p.Steps.Any(s => s.Given.Contains(actor))) throw new Refused("already");
        List<Vote> Changed(Vote vote) => p.Steps.Select(s => ReferenceEquals(s, mine) ? vote : s).ToList();
        if (action == "delegate")
        {
            if (to == "" || to == p.By || to == actor) throw new Refused("same_person");
            return Note(r with { Pending = p with { Steps = Changed(mine with { Delegates = [.. mine.Delegates, to] }) } }, action, actor,
                comment != "" ? $"{to}: {comment}" : to, now);
        }
        var steps = Changed(mine with { Given = [.. mine.Given, actor] });
        var next = Note(r with { Pending = p with { Steps = steps } }, action, actor, comment, now);
        return steps.Any(s => s.Open) ? next : Move(next, p.Action, p.By, t.To, "", now);
    }

    private static bool Passed(string since, int hours, string now) =>
        RuleRuntime.Shift("datetime", since, "1", (hours * 60).ToString(System.Globalization.CultureInfo.InvariantCulture)) is { } end
        && string.CompareOrdinal(now, end) >= 0;

    /// <summary>Call it regularly, for example every hour: what happens when nobody acts in time.</summary>
    public WorkflowRecord Tick(WorkflowRecord r, string now)
    {
        if (r.Pending is { } p)
        {
            var t = flow[p.Action];
            if (t.EscalateTo == "" || p.Escalated || !Passed(p.At, t.EscalateAfter, now)) return r;
            return Note(r with { Pending = p with { Escalated = true } }, "escalate", "system", t.EscalateTo, now);
        }
        return timeouts.TryGetValue(r.State, out var limit) && Passed(r.Since, limit.Hours, now)
            ? Move(r, limit.Transition, "system", flow[limit.Transition].To, "", now) : r;
    }
}
"""
