"""Business rules that run: checks, decisions, test cases, contradictions, and the same answers in three languages."""

from __future__ import annotations

import copy
import json
import os
import random
import shutil
import subprocess
import sys

import pytest

from aai.engineering import rule_runtime as rt
from aai.engineering.rule_code import generate
from aai.engineering.rules import RuleError, conflicts, decide, describe, problems, cases_for

CAPACITY = {"purpose": "No bus is overbooked", "trigger": "submit", "priority": 5,
            "inputs": {"seats": {"type": "number"}, "capacity": {"type": "number"}},
            "when": {"field": "seats", "op": ">", "other": "capacity"},
            "then": {"decision": "deny", "message": "The bus has fewer seats \"than\" needed."}}
NOTICE = {"trigger": "submit", "inputs": {"trip": {"type": "date"}, "asked": {"type": "date"}, "urgent": {"type": "boolean", "required": False}},
          "when": {"field": "trip", "op": "<", "other": "asked", "plus": 2},
          "then": {"decision": "deny", "message": "Ask two days ahead."},
          "exceptions": [{"reason": "Medical trips", "when": {"field": "urgent", "op": "=", "value": True},
                          "then": {"decision": "require_approval", "message": "Urgent trip", "approver": "operations_manager"}}]}
COST = {"roles": ["employee", "clerk"], "effective_from": "2026-01-01", "effective_to": "2026-12-31",
        "inputs": {"km": {"type": "number"}, "kind": {"type": "text", "values": ["city", "desert"]}},
        "when": {"all": [{"field": "kind", "op": "in", "value": ["desert"]}, {"not": {"field": "km", "op": "between", "value": [0, 50.5]}}]},
        "then": {"set": {"price": {"type": "number", "field": "km", "times": "3.35", "plus": 100}}},
        "otherwise": {"set": {"price": {"type": "number", "value": 100}}}}
BUDGET = {"depends_on": ["COST"], "inputs": {"price": {"type": "number", "required": False}, "start": {"type": "datetime", "required": False}},
          "when": {"any": [{"field": "price", "op": ">=", "value": "1000.10"}, {"field": "start", "op": "<", "value": "2026-06-01T06:00"}]},
          "then": {"decision": "require_approval", "message": "تجاوز الميزانية", "approver": "finance"}}
VIP = {"priority": 10, "inputs": {"kind": {"type": "text"}, "seats": {"type": "number"}},
       "when": {"all": [{"field": "kind", "op": "=", "value": "desert"}, {"field": "seats", "op": "<=", "value": 3}]},
       "then": {"decision": "allow"}}
ALL = {"CAPACITY": CAPACITY, "NOTICE": NOTICE, "COST": COST, "BUDGET": BUDGET, "VIP": VIP}
GOOD = {"seats": 40, "capacity": 50, "trip": "2026-06-10", "asked": "2026-06-01", "km": 10, "kind": "city"}


def ask(data=None, rules=ALL, **over):
    return decide(rules, {**GOOD, **(data or {})}, **{"trigger": "submit", "roles": ["employee"], "today": "2026-06-01", **over})


def test_the_examples_are_valid():
    assert {k: problems(r) for k, r in ALL.items()} == dict.fromkeys(ALL, [])


@pytest.mark.parametrize("change, words", [
    ({"when": {"field": "seats", "op": "exec", "value": 1}}, "must be one of"),
    ({"when": {"field": "size", "op": "=", "value": 1}}, "not one of the inputs"),
    ({"when": {"field": "seats", "op": ">", "value": "many"}}, "not a valid number"),
    ({"when": {"all": []}}, "needs a list"),
    ({"then": {"decision": "deny"}}, "tell the user why"),
    ({"then": {"decision": "require_approval", "message": "x"}}, "name the role"),
    ({"then": {}}, "needs a decision"),
    ({"effective_from": "2026-02-30"}, "must be a date"),
    ({"effective_from": "2026-02-02", "effective_to": "2026-01-01"}, "before effective_from"),
    ({"inputs": {**CAPACITY["inputs"], "colour": {"type": "text"}}}, "never uses it"),
    ({"code": "import os"}, "Unknown part"),
    ({"priority": "high"}, "whole number"),
    ({"exceptions": [{"when": {"field": "seats", "op": "=", "value": 1}}]}, "reason of the exception"),
    ({"then": {"decision": "deny", "message": "a\nb"}}, "one line"),
])
def test_a_wrong_rule_is_explained(change, words):
    assert any(words in p for p in problems({**copy.deepcopy(CAPACITY), **change})), problems({**CAPACITY, **change})


def test_decisions():
    assert ask()["outcome"] == "allow" and ask()["values"] == {"price": "100"}
    assert ask({"seats": 50})["outcome"] == "allow" and ask({"seats": 51})["outcome"] == "deny"  # the limit itself is permitted
    assert ask({"seats": 51}, trigger="cancel")["outcome"] == "allow"  # another event
    assert ask({"trip": "2026-06-02"})["reasons"] == [{"rule": "NOTICE", "message": "Ask two days ahead."}]
    assert ask({"trip": "2026-06-02", "urgent": True})["approvers"] == ["operations_manager"]
    r = ask({"kind": "desert", "km": 300})  # COST sets the price that BUDGET reads
    assert r["values"]["price"] == "1105" and r["outcome"] == "require_approval" and r["approvers"] == ["finance"]
    assert ask({"kind": "desert", "km": 300}, today="2027-01-01")["outcome"] == "allow"  # COST has ended
    # Only a permission of a higher priority overrules a refusal, and the refusal stays visible.
    r = ask({"kind": "desert", "seats": 3, "capacity": 2})
    assert r["outcome"] == "allow" and "CAPACITY" in r["overruled"]


def test_wrong_input_is_reported_not_guessed():
    assert ask({"seats": None, "km": "ten", "kind": "moon"})["problems"] == [
        "seats: missing", "km: not a valid number", "kind: not one of the permitted values"] and \
        ask({"seats": None})["outcome"] == "invalid_input"
    assert ask({"trip": "2026-02-30"})["problems"] == ["trip: not a valid date"]


def test_numbers_are_exact():
    rule = {"inputs": {"a": {"type": "number"}, "b": {"type": "number"}}, "when": {"field": "a", "op": "=", "other": "b", "times": "1.1"},
            "then": {"decision": "deny", "message": "equal"}}
    assert decide({"R": rule}, {"a": 3.3, "b": 3})["outcome"] == "deny"  # 3 * 1.1 is 3.3000000000000003 with binary numbers


def test_dependencies():
    with pytest.raises(RuleError, match="not one of the rules"):
        decide({"BUDGET": BUDGET}, {})
    with pytest.raises(RuleError, match="circle"):
        decide({"A": {**CAPACITY, "depends_on": ["B"]}, "B": {**CAPACITY, "depends_on": ["A"]}}, {})


def test_cases_meet_the_limits():
    found = cases_for("CAPACITY", CAPACITY)
    signs = {rt.order("number", c["given"]["seats"], c["given"]["capacity"]): c["outcome"] for c in found["cases"]}
    assert signs == {-1: "allow", 0: "allow", 1: "deny"} and found["complete"] and not found["findings"]
    never = {**CAPACITY, "inputs": {"seats": {"type": "number"}}, "when": {"all": [
        {"field": "seats", "op": ">", "value": 10}, {"field": "seats", "op": "<", "value": 5}]}}
    assert any("never did anything" in f for f in cases_for("N", never)["findings"])


def test_contradictions_and_doubles():
    allow = {**CAPACITY, "when": {"field": "seats", "op": ">=", "other": "capacity"}, "then": {"decision": "allow"}}
    found = conflicts({"A": CAPACITY, "B": allow})
    assert [c["kind"] for c in found] == ["contradiction"]
    assert int(found[0]["example"]["seats"]) > int(found[0]["example"]["capacity"])
    assert not conflicts({"A": CAPACITY, "B": {**allow, "priority": 6}})  # the priority settles it
    assert not conflicts({"A": CAPACITY, "B": {**allow, "trigger": "cancel"}})
    turned = {**CAPACITY, "when": {"not": {"field": "seats", "op": "<=", "other": "capacity"}}}
    assert [c["kind"] for c in conflicts({"A": CAPACITY, "B": turned})] == ["duplicate"]
    assert conflicts({"A": CAPACITY, "B": {**CAPACITY, "inputs": {"seats": {"type": "text"}},
                                           "when": {"field": "seats", "op": "=", "value": "x"}}})[0]["kind"] == "type"


def test_words():
    assert describe(NOTICE["when"]) == "trip < asked + 2"
    assert describe(COST["when"]) == "kind in desert and not (km between 0 and 50.5)"


def _samples() -> list[list]:
    pick = random.Random(7)
    pool = {"seats": [3, 50, 51, "50.0", None, "x", 1e-7], "capacity": [2, 50, "+50"], "trip": ["2026-06-02", "2026-06-03", "2026-02-30", "9999-12-31"],
            "asked": ["2026-06-01", "9999-12-31"], "urgent": [True, False, "TRUE", None], "km": [0, 50.5, "50.51", 268.7, -1, "268.68656716417910447761"],
            "kind": ["city", "desert", "moon", "الصحراء", ""], "start": [None, "2026-06-01 05:59", "2026-06-01T06:00:00", "2026-06-01T25:00"]}
    return [[{k: pick.choice(v) for k, v in pool.items()}, pick.choice(["submit", ""]), pick.choice([[], ["clerk"], ["guest", "employee"]]),
             pick.choice(["2025-12-31", "2026-01-01", "2026-12-31", "2027-01-01"])] for _ in range(1500)]


NAMED = {k: {"logic": r, "name": f"Rule {k}", "version": 1} for k, r in ALL.items()}


def _python(folder):
    (folder / "ask.py").write_text("import json,sys\nfrom business_rules import decide\nfrom rule_runtime import summary\n"
                                   "for a in json.load(open('samples.json',encoding='utf-8')): sys.stdout.buffer.write((summary(decide(*a))+'\\n').encode())", "utf-8")
    subprocess.run([sys.executable, "-m", "unittest", "-q", "test_business_rules"], cwd=folder, check=True, capture_output=True)
    return [sys.executable, "ask.py"]


def _javascript(folder):
    (folder / "ask.mjs").write_text("import fs from 'node:fs';import {decide,summary} from './businessRules.mjs';\n"
                                    "for (const a of JSON.parse(fs.readFileSync('samples.json','utf8'))) process.stdout.write(summary(decide(...a))+'\\n');", "utf-8")
    done = subprocess.run(["node", "--test", "businessRules.test.mjs"], cwd=folder, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0 and "fail 0" in done.stdout, done.stdout[-2000:]
    return ["node", "ask.mjs"]


def _java(folder):
    lit = lambda v: "null" if v is None else json.dumps(v, ensure_ascii=False)  # noqa: E731
    calls = [f'one(new Object[]{{{",".join(f"{lit(k)},{lit(v)}" for k, v in d.items())}}},{lit(t)},List.of({",".join(map(lit, r))}),{lit(day)});'
             for d, t, r, day in _samples()]
    parts = [calls[i:i + 300] for i in range(0, len(calls), 300)]
    lines = [f"static void p{i}(){{{''.join(p)}}}" for i, p in enumerate(parts)]
    (folder / "Ask.java").write_text(
        "package com.example.rules;import java.util.*;public class Ask{static java.io.PrintStream out;static void one(Object[] kv,String t,List<String> r,"
        "String d){Map<String,Object> m=new HashMap<>();for(int i=0;i<kv.length;i+=2)m.put((String)kv[i],kv[i+1]);out.print(BusinessRules.decide(m,t,r,d)"
        ".summary()+\"\\n\");}" + "\n".join(lines) + "public static void main(String[] a)throws Exception{out=new java.io.PrintStream(System.out,true,\"UTF-8\");"
        + "".join(f"p{i}();" for i in range(len(parts))) + "}}", "utf-8")
    subprocess.run(["javac", "-encoding", "UTF-8", "-d", ".", "BusinessRules.java", "Ask.java"], cwd=folder, check=True, capture_output=True)
    return ["java", "-cp", ".", "com.example.rules.Ask"]


PHPUNIT = """<?php
namespace PHPUnit\\Framework { class TestCase { public function assertSame($a, $b, $m = '') { if ($a !== $b) { throw new \\Exception("$m: $a but was $b"); } } } }
"""
XUNIT = """using System; using System.Collections.Generic; using System.Reflection;
namespace Xunit { public class FactAttribute : Attribute {} public class TheoryAttribute : Attribute {}
[AttributeUsage(AttributeTargets.All)] public class MemberDataAttribute(string name) : Attribute { public string Name = name; }
public static class Assert { public static void False(bool b) { if (b) throw new Exception("not false"); }
public static void Equal(object a, object b) { if (!a.Equals(b)) throw new Exception(a + " but was " + b); } }
public static class All { public static int Run(Type t) { var n = 0; foreach (var m in t.GetMethods()) { var d = m.GetCustomAttribute<MemberDataAttribute>();
if (d == null) continue; foreach (var row in (IEnumerable<object[]>)t.GetMethod(d.Name)!.Invoke(null, null)!) { m.Invoke(Activator.CreateInstance(t), row); n++; } } return n; } } }
"""
PROJECT = """<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net%s.0</TargetFramework>
<Nullable>annotations</Nullable><TreatWarningsAsErrors>true</TreatWarningsAsErrors></PropertyGroup></Project>"""


def dotnet(folder, main):
    """Compile the folder and give the command that runs it."""
    version = subprocess.run(["dotnet", "--version"], capture_output=True, text=True).stdout.split(".")[0]
    (folder / "ask.csproj").write_text(PROJECT % version, "utf-8")
    (folder / "Xunit.cs").write_text(XUNIT, "utf-8")
    (folder / "Ask.cs").write_text(main, "utf-8")
    done = subprocess.run(["dotnet", "build", "-c", "Release", "-o", "out", "--nologo"], cwd=folder, capture_output=True, encoding="utf-8",
                          env={**os.environ, "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1"})
    assert done.returncode == 0, done.stdout[-3000:]
    return ["dotnet", "out/ask.dll"]


def _php(folder):
    (folder / "phpunit.php").write_text(PHPUNIT, "utf-8")
    (folder / "ask.php").write_text("""<?php foreach (['phpunit', 'RuleRuntime', 'Run', 'BusinessRules', 'BusinessRulesTest'] as $f) { require "$f.php"; }
(new Tests\\Unit\\BusinessRulesTest())->test_cases();
foreach (json_decode(file_get_contents('samples.json'), true) as $a) { echo App\\Rules\\RuleRuntime::summary(App\\Rules\\BusinessRules::decide(...$a)), "\\n"; }""", "utf-8")
    return ["php", "ask.php"]


def _csharp(folder):
    return dotnet(folder, """using System; using System.Collections.Generic; using System.IO; using System.Linq; using System.Text.Json; using Example.Rules;
if (Xunit.All.Run(typeof(BusinessRulesTest)) < 10) throw new Exception("no cases");
var o = new StreamWriter(Console.OpenStandardOutput(), new System.Text.UTF8Encoding(false));
foreach (var a in JsonDocument.Parse(File.ReadAllText("samples.json")).RootElement.EnumerateArray()) {
 var d = a[0].EnumerateObject().ToDictionary(p => p.Name, p => (object?)(p.Value.ValueKind switch { JsonValueKind.String => p.Value.GetString(), JsonValueKind.True => true,
  JsonValueKind.False => false, JsonValueKind.Null => null, _ => p.Value.GetDouble() }));
 o.Write(BusinessRules.Decide(d, a[1].GetString()!, a[2].EnumerateArray().Select(r => r.GetString()!).ToList(), a[3].GetString()).Summary() + "\\n"); }
o.Flush();""")


ALL_LANGUAGES = [("python", sys.executable), ("javascript", "node"), ("java", "javac"), ("php", "php"), ("csharp", "dotnet")]
RUNS = [(name, tool, run) for (name, tool), run in zip(ALL_LANGUAGES, (_python, _javascript, _java, _php, _csharp), strict=True)]


@pytest.mark.parametrize("language, tool, run", RUNS)
def test_generated_code_answers_like_the_engine(tmp_path, language, tool, run):
    if not shutil.which(tool):
        pytest.skip(f"{tool} is not installed")
    for name, text in generate(NAMED, language).items():
        (tmp_path / name).write_text(text, "utf-8")
    (tmp_path / "samples.json").write_text(json.dumps(_samples()), "utf-8")
    done = subprocess.run(run(tmp_path), cwd=tmp_path, capture_output=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr[-2000:]
    got, expected = done.stdout.splitlines(), [rt.summary(decide(ALL, d, trigger=t, roles=r, today=day)) for d, t, r, day in _samples()]
    assert len(got) == len(expected)
    wrong = [(s, g, e) for s, g, e in zip(_samples(), got, expected) if g != e]
    assert not wrong, "\n".join([f"{len(wrong)} differ", *map(str, wrong[0])])
    assert len({e.split(" ")[0] for e in expected}) == 4


def test_text_of_a_rule_never_becomes_program_code():
    trick = "x \\u000a System.exit(1); // */ \"\"\" ${1}"
    rule = {**NOTICE, "then": {"decision": "deny", "message": trick},
            "exceptions": [{**NOTICE["exceptions"][0], "reason": trick}]}
    java = generate({"R": {"logic": rule, "name": trick, "version": 1}}, "java")["BusinessRules.java"]
    assert not problems(rule)
    assert all("\\\\u000a" in line for line in java.splitlines() if "\\u000a" in line)  # only as an escaped text
    assert problems({**rule, "then": {"decision": "deny", "message": "a\u2028b"}})


# --- saving, approving, trying and downloading ----------------------------------------------------------------------------
@pytest.fixture
def site(factory):
    from tests.test_enterprise_core import PW, project, user
    from aai.web.server import create_app
    from fastapi.testclient import TestClient
    pid = project(factory)
    user(factory, "writer", "business_analyst")
    user(factory, "owner", "product_owner")
    app = create_app(factory)

    def sign_in(name):
        c = TestClient(app)
        c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": name, "password": PW}).json()["csrf"]
        return c
    return factory, pid, sign_in("writer"), sign_in("owner")


def save(c, pid, key, logic):
    r = c.post(f"/api/projects/{pid}/rules", json={"rule_key": key, "name": key, "description": "d", "body": {"logic": logic}})
    return r.json()["id"]


def test_a_rule_from_draft_to_code(site):
    f, pid, writer, owner = site
    assert writer.post("/api/rules/check", json={"logic": {**CAPACITY, "when": {}}}).json()["problems"]
    assert len(writer.post("/api/rules/check", json={"logic": CAPACITY}).json()["cases"]) >= 3
    bad = save(writer, pid, "BAD", {**CAPACITY, "then": {}})
    r = owner.post(f"/api/rules/{bad}/status", json={"status": "approved"})
    assert r.status_code == 409 and "cannot run yet" in r.json()["detail"]
    price, budget = save(writer, pid, "COST", COST), save(writer, pid, "BUDGET", BUDGET)
    assert "depends on COST" in owner.post(f"/api/rules/{budget}/status", json={"status": "approved"}).json()["detail"]
    ask_for = {"data": {"km": 300, "kind": "desert"}, "roles": ["clerk"], "today": "2026-05-05"}
    assert owner.post(f"/api/projects/{pid}/rules/try", json=ask_for).json()["rules"] == []  # drafts do not count
    assert owner.post(f"/api/projects/{pid}/rules/try", json={**ask_for, "drafts": True}).json()["outcome"] == "require_approval"
    assert owner.get(f"/api/projects/{pid}/rules/code?language=java").status_code == 409
    for rid in (price, budget):
        assert owner.post(f"/api/rules/{rid}/status", json={"status": "approved"}).status_code == 200
    assert owner.post(f"/api/projects/{pid}/rules/try", json=ask_for).json()["values"] == {"price": "1105"}
    assert "depend on it" in owner.post(f"/api/rules/{price}/status", json={"status": "retired"}).json()["detail"]
    r = owner.get(f"/api/projects/{pid}/rules/code?language=java")
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert f.db.one("SELECT details FROM audit WHERE action='rules.code'")
    save(writer, pid, "FREE", {**COST, "then": {"set": {"price": {"type": "number", "value": 0}}}})
    assert owner.get(f"/api/projects/{pid}/rules/contradictions").json()[0]["rules"] == ["COST", "FREE"]


def test_an_agent_gets_the_reason_when_its_logic_is_wrong(site):
    from types import SimpleNamespace
    from aai.harness.tools import _propose_business_rule
    f, pid, *_ = site
    ctx = SimpleNamespace(services={"knowledge": f.knowledge}, project_id=pid, task_id=1)
    args = {"rule_key": "BR-1", "name": "n", "description": "d"}
    r = _propose_business_rule(ctx, {**args, "logic": {"when": "seats > 5"}})
    assert not r.ok and "Example" in r.output and not f.knowledge.rules(pid)
    assert _propose_business_rule(ctx, {**args, "logic": CAPACITY, "details": "seats"}).ok
    assert list(f.knowledge.runnable_rules(pid, drafts=True)) == ["BR-1"]
