"""Workflows: checks, every permitted and forbidden step, and the same answers in three languages."""

from __future__ import annotations

import copy
import json
import random
import shutil
import subprocess
import sys

import pytest
from test_rules_engine import ALL_LANGUAGES, PHPUNIT, dotnet

from aai.engineering import workflow as wf
from aai.engineering import workflow_runtime as wr
from aai.engineering.workflow_code import generate

FLOW = {"entity": "booking", "initial": "draft",
        "inputs": {"price": {"type": "number", "required": False}, "seats": {"type": "number"}},
        "states": {"draft": {}, "submitted": {"timeout": {"hours": 72, "transition": "expire"}}, "approved": {},
                   "done": {"final": True}, "cancelled": {"final": True}},
        "transitions": {
            "submit": {"from": ["draft"], "to": "submitted", "roles": ["employee"], "when": {"field": "seats", "op": "<=", "value": 50}},
            "confirm": {"from": ["submitted"], "to": "approved", "roles": ["clerk"], "not_by": ["submit"], "approvals": {
                "steps": [{"role": "manager"}, {"role": "finance", "count": 2, "when": {"field": "price", "op": ">", "value": 1000}}],
                "reject_to": "draft", "escalate_after": 48, "escalate_to": "director"}},
            "finish": {"from": ["approved"], "to": "done", "roles": ["operations"], "approvals": {
                "mode": "parallel", "steps": [{"role": "safety"}, {"role": "finance"}]}},
            "expire": {"from": ["submitted"], "to": "cancelled", "roles": ["operations"]},
            "cancel": {"from": ["draft", "submitted", "approved"], "to": "cancelled", "roles": ["employee", "operations"], "comment": True},
            "reopen": {"from": ["cancelled"], "to": "draft", "roles": ["manager"]}}}
NOW = "2026-06-15T09:00:00"


class Play:
    def __init__(self, flow=FLOW):
        self.run, self.r = wf.runner(flow), None
        self.r = self.run.start("ali", NOW)

    def do(self, action, actor, *roles, data=None, comment="", now=NOW, to=""):
        self.r = self.run.act(self.r, action, actor, list(roles), {"seats": 10, "price": 50, **(data or {})}, comment, now, to)
        return self

    def no(self, code, *a, **k):
        before = copy.deepcopy(self.r)
        with pytest.raises(wr.Refused) as e:
            self.do(*a, **k)
        assert e.value.code == code and self.r == before
        return self


def test_the_example_is_valid():
    assert wf.problems(FLOW) == []


@pytest.mark.parametrize("change, words", [
    (lambda f: f.update(initial="new"), "initial"),
    (lambda f: f["states"].update(lost={}), "never be reached"),
    (lambda f: f["states"]["done"].pop("final"), "nothing leads out"),
    (lambda f: f["transitions"]["submit"].update(to="moon"), "not one of the states"),
    (lambda f: f["transitions"]["submit"].update(roles=[]), "name who may"),
    (lambda f: f["transitions"]["submit"].update(when={"field": "x", "op": "=", "value": 1}), "not one of the inputs"),
    (lambda f: f["transitions"]["confirm"]["approvals"].pop("escalate_to"), "escalation needs"),
    (lambda f: f["states"]["submitted"]["timeout"].update(transition="confirm"), "need no approval"),
    (lambda f: f["transitions"].update(approve=f["transitions"].pop("finish")), "used by AAI"),
])
def test_a_wrong_workflow_is_explained(change, words):
    flow = copy.deepcopy(FLOW)
    change(flow)
    assert any(words in p for p in wf.problems(flow)), wf.problems(flow)


def test_the_way_of_a_record():
    p = Play().no("not_permitted", "submit", "eve", "guest").no("condition", "submit", "ali", "employee", data={"seats": 51})
    p.no("input", "submit", "ali", "employee", data={"seats": "many"}).no("wrong_state", "finish", "eve", "operations")
    p.do("submit", "ali", "employee").no("same_person", "confirm", "ali", "clerk")
    p.do("confirm", "cem", "clerk", data={"price": 2000})
    assert p.r["state"] == "submitted" and p.r["pending"]
    p.no("waiting", "cancel", "ali", "employee", comment="x").no("same_person", "approve", "cem", "manager")
    p.no("not_permitted", "approve", "fay", "finance")  # in sequence: the manager comes first
    p.do("approve", "mia", "manager").no("already", "approve", "mia", "finance")
    p.do("approve", "fay", "finance").no("already", "approve", "fay", "finance")
    p.do("delegate", "fred", "finance", to="gus").no("not_permitted", "approve", "zoe", "guest").do("approve", "gus")
    assert p.r["state"] == "approved" and p.r["pending"] is None
    p.do("finish", "omar", "operations").do("approve", "fay", "finance").do("approve", "sam", "safety")  # in parallel: any order
    assert p.r["state"] == "done" and [e["action"] for e in p.r["history"]].count("approve") == 5


def test_rejection_withdrawal_and_comment():
    p = Play().do("submit", "ali", "employee").do("confirm", "cem", "clerk").no("comment", "reject", "mia", "manager")
    p.do("reject", "mia", "manager", comment="too late")
    assert p.r["state"] == "draft" and p.r["history"][-1]["comment"] == "too late"
    p.no("nothing_pending", "approve", "mia", "manager").no("comment", "cancel", "ali", "employee").do("submit", "ali", "employee")
    p.do("confirm", "cem", "clerk").no("not_permitted", "withdraw", "mia", "manager").do("withdraw", "cem")
    assert p.r["state"] == "submitted" and p.r["pending"] is None


def test_time():
    p = Play().do("submit", "ali", "employee")
    assert p.run.tick(p.r, "2026-06-18T08:59:59")["state"] == "submitted"
    assert p.run.tick(p.r, "2026-06-18T09:00:00")["state"] == "cancelled"
    p.do("confirm", "cem", "clerk").no("not_permitted", "approve", "dan", "director")
    p.r = p.run.tick(p.r, "2026-06-17T09:00:00")
    assert p.r["pending"]["escalated"] and p.r["history"][-1]["action"] == "escalate"
    assert p.do("approve", "dan", "director").r["state"] == "approved"


def test_every_transition_has_permitted_and_forbidden_cases():
    c = wf.coverage(FLOW)
    assert not c["never"] and c["permitted"] > 20 and c["refused"] > 150
    names = " ".join(x["name"] for x in c["cases"])
    assert all(f"{s}: {t} as stranger" in names for s in FLOW["states"] for t in FLOW["transitions"])
    never = copy.deepcopy(FLOW)
    never["transitions"]["finish"]["when"] = {"all": [{"field": "seats", "op": ">", "value": 9}, {"field": "seats", "op": "<", "value": 9}]}
    assert wf.coverage(never)["never"] == ["finish"]


def _walks():
    pick, out = random.Random(3), []
    people = {"ali": ["employee"], "cem": ["clerk"], "mia": ["manager"], "fay": ["finance"], "fred": ["finance", "safety"], "dan": ["director"],
              "omar": ["operations"], "sam": ["safety"], "gus": []}
    for _ in range(400):
        day, steps = 15, []
        for _ in range(25):
            day += pick.random() < .15
            who, now = pick.choice(list(people)), f"2026-06-{day:02d}T{pick.randint(0, 23):02d}:00:00"
            if pick.random() < .1:
                steps.append(["tick", now])
            else:
                steps.append([pick.choice([*FLOW["transitions"], "approve", "approve", "approve", "reject", "delegate", "withdraw", "fly"]), who, people[who],
                              {"seats": pick.choice([10, "50", 51, "x"]), "price": pick.choice([None, 1000, "1000.01"])}, pick.choice(["", " ", "why", "سبب"]),
                              now, pick.choice(["", "gus", "ali"])])
        out.append(steps)
    large = {"seats": 10, "price": "1000.01"}
    out.append([[a, who, people[who], large, "", NOW, ""] for a, who in (("submit", "ali"), ("confirm", "cem"), ("approve", "mia"), ("approve", "fay"),
                                                                         ("approve", "fay"), ("approve", "fred"))])
    return out


def _engine():
    run, out = wf.runner(FLOW), []
    for steps in _walks():
        r = run.start("ali", NOW)
        for s in steps:
            try:
                r = run.tick(r, s[1]) if s[0] == "tick" else run.act(r, *s)
                out.append(wr.summary(r))
            except wr.Refused as e:
                out.append(e.code)
        out.append(json.dumps([e["comment"] for e in r["history"]], ensure_ascii=False, separators=(",", ":")))
    return out


def _python(folder):
    (folder / "ask.py").write_text("""import json,sys
from workflow import workflow as w, Refused, summary
for steps in json.load(open('walks.json',encoding='utf-8')):
    r=w.start('ali','2026-06-15T09:00:00')
    for s in steps:
        try:
            r=w.tick(r,s[1]) if s[0]=='tick' else w.act(r,*s); t=summary(r)
        except Refused as e: t=e.code
        sys.stdout.buffer.write((t+'\\n').encode())
    sys.stdout.buffer.write((json.dumps([e['comment'] for e in r['history']],ensure_ascii=False,separators=(',',':'))+'\\n').encode())
""", "utf-8")
    subprocess.run([sys.executable, "-m", "unittest", "-q", "test_workflow"], cwd=folder, check=True, capture_output=True)
    return [sys.executable, "ask.py"]


def _javascript(folder):
    (folder / "ask.mjs").write_text("""import fs from 'node:fs'; import {act,start,summary,tick} from './workflow.mjs';
const out=[];
for (const steps of JSON.parse(fs.readFileSync('walks.json','utf8'))) {
  let r=start('ali','2026-06-15T09:00:00');
  for (const s of steps) { try { r=s[0]==='tick'?tick(r,s[1]):act(r,...s); out.push(summary(r)); } catch(e) { if(!e.code) throw e; out.push(e.code); } }
  out.push(JSON.stringify(r.history.map((e)=>e.comment)));
}
process.stdout.write(out.join('\\n')+'\\n');""", "utf-8")
    done = subprocess.run(["node", "--test", "workflow.test.mjs"], cwd=folder, capture_output=True, encoding="utf-8")
    assert done.returncode == 0 and "fail 0" in done.stdout, done.stdout[-2000:]
    return ["node", "ask.mjs"]


# A stand-in for the two JUnit names the generated tests use, so that they really run here without a download.
JUNIT = {"org/junit/jupiter/api/Test.java": "package org.junit.jupiter.api;@java.lang.annotation.Retention(java.lang.annotation.RetentionPolicy.RUNTIME)"
                                            "public @interface Test{}",
         "org/junit/jupiter/api/Assertions.java": "package org.junit.jupiter.api;public class Assertions{public static void assertEquals(Object a,"
                                                  "Object b){if(!a.equals(b))throw new AssertionError(a+\" but was \"+b);}}",
         "com/example/rules/RunTests.java": "package com.example.rules;public class RunTests{public static void main(String[] a)throws Exception{int n=0;"
                                            "for(String c:a){Class<?> k=Class.forName(c);var made=k.getDeclaredConstructor();made.setAccessible(true);Object o="
                                            "made.newInstance();for(var m:k.getDeclaredMethods())if(m.isAnnotationPresent(org.junit.jupiter.api.Test.class)){"
                                            "m.setAccessible(true);m.invoke(o);n++;}}System.out.println(n);}}"}


def _java(folder):
    for name, text in JUNIT.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, "utf-8")
    lines = [json.dumps(s, ensure_ascii=False) for w in _walks() for s in [["new"], *w, ["end"]]]
    # One action in a line, parts divided by a tab: Java has no JSON reader of its own.
    flat = []
    for line in lines:
        s = json.loads(line)
        flat.append("\t".join(s) if len(s) < 3 else "\t".join([s[0], s[1], ",".join(s[2]), str(s[3]["seats"]), "" if s[3]["price"] is None else
                                                              str(s[3]["price"]), s[4], s[5], s[6] + "."]))
    (folder / "walks.txt").write_text("\n".join(flat), "utf-8")
    (folder / "Ask.java").write_text("""package com.example.rules; import java.util.*; import java.nio.file.*;
public class Ask { public static void main(String[] a) throws Exception { var out=new java.io.PrintStream(System.out,false,"UTF-8"); WorkflowEngine.Rec r=null;
 for (String line : Files.readAllLines(Path.of("walks.txt"))) { String[] s=line.split("\\t",-1);
  if (s[0].equals("new")) { r=Workflow.ENGINE.start("ali","2026-06-15T09:00:00"); continue; }
  if (s[0].equals("end")) { List<String> c=new ArrayList<>(); for (var e : r.history()) c.add("\\""+e.comment()+"\\""); out.print("["+String.join(",",c)+"]\\n"); continue; }
  try { if (s[0].equals("tick")) r=Workflow.ENGINE.tick(r,s[1]); else { Map<String,Object> d=new HashMap<>(); d.put("seats",s[3]); d.put("price",s[4]);
    r=Workflow.ENGINE.act(r,s[0],s[1],s[2].isEmpty()?List.of():List.of(s[2].split(",")),d,s[5],s[6],s[7].substring(0,s[7].length()-1)); } out.print(r.summary()+"\\n");
  } catch (WorkflowEngine.Refused e) { out.print(e.code+"\\n"); } } out.flush(); } }""", "utf-8")
    done = subprocess.run(["javac", "-encoding", "UTF-8", "-d", ".", *(str(p.relative_to(folder)) for p in folder.rglob("*.java"))], cwd=folder,
                          capture_output=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr[-3000:]
    ran = subprocess.run(["java", "-cp", ".", "com.example.rules.RunTests", "com.example.rules.WorkflowTest", "com.example.rules.BusinessRulesTest"],
                         cwd=folder, capture_output=True, encoding="utf-8")
    assert ran.returncode == 0 and int(ran.stdout) > 200, ran.stderr[-2000:]
    return ["java", "-cp", ".", "com.example.rules.Ask"]


def _php(folder):
    (folder / "phpunit.php").write_text(PHPUNIT, "utf-8")
    (folder / "ask.php").write_text("""<?php
foreach (['phpunit', 'RuleRuntime', 'Run', 'BusinessRules', 'Refused', 'Workflow', 'WorkflowDefinition', 'WorkflowTest'] as $f) { require "$f.php"; }
(new Tests\\Unit\\WorkflowTest())->test_cases();
$w = App\\Rules\\WorkflowDefinition::create();
foreach (json_decode(file_get_contents('walks.json'), true) as $steps) {
  $r = $w->start('ali', '2026-06-15T09:00:00');
  foreach ($steps as $s) {
    try { $r = $s[0] === 'tick' ? $w->tick($r, $s[1]) : $w->act($r, ...$s); echo App\\Rules\\Workflow::summary($r), "\\n"; }
    catch (App\\Rules\\Refused $e) { echo $e->reason, "\\n"; }
  }
  echo json_encode(array_column($r['history'], 'comment'), JSON_UNESCAPED_UNICODE), "\\n";
}""", "utf-8")
    return ["php", "ask.php"]


def _csharp(folder):
    return dotnet(folder, """using System; using System.IO; using System.Linq; using System.Text.Json; using System.Collections.Generic; using Example.Rules;
if (Xunit.All.Run(typeof(WorkflowTest)) < 50) throw new Exception("no cases");
var o = new StreamWriter(Console.OpenStandardOutput(), new System.Text.UTF8Encoding(false)); var w = WorkflowDefinition.Create();
foreach (var steps in JsonDocument.Parse(File.ReadAllText("walks.json")).RootElement.EnumerateArray()) {
 var r = w.Start("ali", "2026-06-15T09:00:00");
 foreach (var s in steps.EnumerateArray()) { string T(int i) => s[i].GetString()!;
  try { r = T(0) == "tick" ? w.Tick(r, T(1)) : w.Act(r, T(0), T(1), s[2].EnumerateArray().Select(x => x.GetString()!).ToList(),
    s[3].EnumerateObject().ToDictionary(p => p.Name, p => (object?)(p.Value.ValueKind == JsonValueKind.Null ? null : p.Value.ToString())), T(4), T(5), T(6));
   o.Write(r.Summary() + "\\n"); } catch (Refused e) { o.Write(e.Code + "\\n"); } }
 o.Write("[" + string.Join(",", r.History.Select(e => "\\"" + e.Comment + "\\"")) + "]\\n"); }
o.Flush();""")


@pytest.mark.parametrize("language, tool, run", [
    (name, tool, run) for (name, tool), run in zip(ALL_LANGUAGES, (_python, _javascript, _java, _php, _csharp), strict=True)])
def test_generated_code_answers_like_the_engine(tmp_path, language, tool, run):
    if not shutil.which(tool):
        pytest.skip(f"{tool} is not installed")
    from test_rules_engine import NAMED
    for name, text in generate(FLOW, language, NAMED).items():
        (tmp_path / name).write_text(text, "utf-8")
    (tmp_path / "walks.json").write_text(json.dumps(_walks()), "utf-8")
    done = subprocess.run(run(tmp_path), cwd=tmp_path, capture_output=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr[-2000:]
    got, expected = done.stdout.splitlines(), _engine()
    wrong = [(i, g, e) for i, (g, e) in enumerate(zip(got, expected)) if g != e]
    assert not wrong and len(got) == len(expected), wrong[:3]
    said = {e for e in expected if e.isidentifier()}
    assert said >= set(wf.REASONS), set(wf.REASONS) - said
