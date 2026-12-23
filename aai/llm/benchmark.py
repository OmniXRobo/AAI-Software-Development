"""Model Benchmarking Engine: runs real tasks against the registered local models and grades the answers.

Every score comes from a check that runs here: generated Python is executed against hidden tests, SQL is run on a
fixture database, Java/C#/PHP are compiled and run when that toolchain is installed (otherwise the task is
recorded as *skipped*, never as passed or failed), JSON and tool calls are parsed and compared field by field,
and text answers are checked for the required facts. Nothing is estimated or copied from published leaderboards.

Generated code runs in a temporary folder with a time limit, without a shell, with proxy variables removed.
It is still code written by a model: run benchmarks only with models from the approved offline model share.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..storage.db import Database, dumps, loads, now_iso
from . import procinfo
from .json_repair import parse_lenient
from .types import ChatMessage, ChatRequest, LLMError

CATEGORIES = {
    "requirements": "Requirements understanding", "business_rules": "Business rule analysis",
    "arabic": "Arabic understanding", "english": "English understanding", "java": "Java development",
    "csharp": "C# and .NET development", "php": "PHP development", "sql": "SQL generation",
    "legacy": "Legacy code analysis", "code_modification": "Code modification", "debugging": "Debugging",
    "tool_calling": "Tool calling", "test_generation": "Automated test generation",
    "security": "Security analysis", "database": "Database understanding", "integration": "Enterprise integration",
    "large_context": "Large-context retrieval", "autonomous": "Autonomous task completion",
}

# Which categories matter for each agent profile (and extra ones for some stages).
PROFILE_CATEGORIES = {
    "analyst": ["requirements", "business_rules", "english", "arabic", "database"],
    "designer": ["requirements", "english", "arabic", "integration"],
    "developer": ["code_modification", "debugging", "sql", "java", "csharp", "php", "tool_calling", "autonomous"],
    "reviewer": ["security", "legacy", "code_modification", "business_rules"],
    "tester": ["test_generation", "sql", "debugging", "tool_calling"],
    "operator": ["tool_calling", "english", "arabic", "integration"],
}
STAGE_EXTRA = {"business_rules": ["business_rules"], "security": ["security"], "testing": ["test_generation"],
               "support": ["large_context", "arabic"], "development": ["autonomous"]}

DANGEROUS = [(r"\beval\(", "eval"), (r"\bexec\(", "exec"), (r"shell\s*=\s*True", "shell=True"),
             (r"os\.system\(", "os.system"), (r"pickle\.loads?\(", "pickle"),
             (r"(execute|executemany)\(\s*f?[\"'].*(%s|\{|\+)", "SQL built from strings"),
             (r"verify\s*=\s*False", "TLS verification off"), (r"(password|secret)\s*=\s*[\"'][^\"']+[\"']",
                                                               "hard-coded secret")]

SQL_FIXTURE = """
CREATE TABLE drivers (id INTEGER PRIMARY KEY, name TEXT, license_class TEXT, medical_valid_until TEXT, active INTEGER);
CREATE TABLE trips (id INTEGER PRIMARY KEY, driver_id INTEGER REFERENCES drivers(id), trip_date TEXT, km REAL);
INSERT INTO drivers VALUES (1,'Ahmed','C','2027-01-31',1),(2,'Sara','B','2026-06-30',1),(3,'Omar','C','2027-05-01',0),
                           (4,'Lina','C','2026-12-31',1);
INSERT INTO trips VALUES (1,1,'2026-11-02',120.5),(2,1,'2026-11-15',80),(3,2,'2026-11-03',45),(4,4,'2026-10-30',300),
                         (5,4,'2026-11-20',150),(6,1,'2026-12-01',60);
"""


@dataclass
class Task:
    id: str
    category: str
    title: str
    prompt: str
    grader: str
    spec: dict[str, Any] = field(default_factory=dict)
    system: str = "You are a senior enterprise software engineer. Answer exactly in the requested format."
    max_tokens: int = 900


ELIG_TESTS = """
from solution import is_eligible
def test_ok(): assert is_eligible({'license_class': 'C', 'medical_valid_until': '2027-01-31', 'assigned': False}, '2026-12-01')
def test_expired(): assert not is_eligible({'license_class': 'C', 'medical_valid_until': '2026-11-30', 'assigned': False}, '2026-12-01')
def test_same_day(): assert is_eligible({'license_class': 'C', 'medical_valid_until': '2026-12-01', 'assigned': False}, '2026-12-01')
def test_class(): assert not is_eligible({'license_class': 'B', 'medical_valid_until': '2027-01-31', 'assigned': False}, '2026-12-01')
def test_assigned(): assert not is_eligible({'license_class': 'C', 'medical_valid_until': '2027-01-31', 'assigned': True}, '2026-12-01')
"""

FARE_BUGGY = '''def fare(km, night=False):
    """Base fare 5.00 plus 1.20 per km; night trips (22:00-06:00) cost 25% more. Round to 2 decimals."""
    total = 5 + 1.2 * km
    if night:
        total = total * 0.25
    return round(total)
'''
FARE_TESTS = """
from solution import fare
def test_day(): assert fare(10) == 17.0
def test_night(): assert fare(10, night=True) == 21.25
def test_zero(): assert fare(0) == 5.0
def test_fraction(): assert fare(3.3) == 8.96
"""

NEEDLE_FACT = "The maintenance window for the Dispatch API is every Thursday from 02:30 to 03:15 Gulf Standard Time."


def _haystack() -> str:
    parts = []
    for i in range(1, 181):
        parts.append(f"Section {i}. The fleet module record {i} describes vehicle group {i % 17} with routine "
                     f"inspection notes, tyre pressure readings and fuel usage summaries for depot {i % 9}.")
        if i == 131:
            parts.append(NEEDLE_FACT)
    return "\n".join(parts)


def tasks() -> list[Task]:
    code = "Reply with one ```{lang} code block only."
    return [
        Task("req_extract", "requirements", "Extract a structured requirement",
             "Read the requirement and reply with JSON only, keys: actor (string), action (string), "
             "conditions (list of strings), priority (one of low, medium, high).\n\nRequirement: \"As a dispatcher I "
             "must be able to assign a driver to a trip only when the driver holds licence class C and the medical "
             "certificate is valid on the trip date. This is critical for safety.\"",
             "json_fields", {"checks": {"actor": r"dispatcher", "action": r"assign",
                                        "conditions": r"(class|licen[cs]e).*C|C.*(class|licen[cs]e)",
                                        "conditions#2": r"medical", "priority": r"^high$"}}),
        Task("rules_classify", "business_rules", "Apply business rules to cases",
             "Rules: R1 a driver needs licence class C for buses. R2 the medical certificate must be valid on the "
             "trip date (valid until and including that date). R3 a driver cannot have two trips on the same "
             "date.\nCases (trip date 2026-12-01, bus):\nA: class C, medical until 2027-01-31, no other trip.\n"
             "B: class B, medical until 2027-01-31, no other trip.\nC: class C, medical until 2026-11-30, no other "
             "trip.\nD: class C, medical until 2026-12-01, already has a trip on 2026-12-01.\nE: class C, medical "
             "until 2026-12-01, no other trip.\nReply with JSON only: {\"A\": \"eligible\" or the broken rule id, ...}",
             "json_exact", {"expect": {"A": "eligible", "B": "R1", "C": "R2", "D": "R3", "E": "eligible"}}),
        Task("arabic_qa", "arabic", "Understand an Arabic requirement",
             "اقرأ المتطلب التالي وأجب بصيغة JSON فقط بالمفاتيح: max_hours (رقم)، rest_hours (رقم)، "
             "applies_to (نص).\n\nالمتطلب: \"لا يجوز أن يتجاوز عمل سائق الحافلة عشر ساعات في اليوم، ويجب أن "
             "يحصل على راحة لا تقل عن إحدى عشرة ساعة بين نوبتين متتاليتين. ينطبق ذلك على سائقي الحافلات فقط.\"",
             "json_fields", {"checks": {"max_hours": r"^10(\.0)?$", "rest_hours": r"^11(\.0)?$",
                                        "applies_to": r"حافل|bus"}},
             system="أنت مهندس برمجيات خبير. أجب بالصيغة المطلوبة فقط."),
        Task("arabic_reply", "arabic", "Answer in Arabic",
             "Explain in Arabic, in two short sentences, why a driver whose medical certificate expired yesterday "
             "cannot be assigned to today's trip. Reply in Arabic only.",
             "arabic_text", {"must": [r"طب|الطبي|الطبية", r"منتهي|انتهت|انتهاء|صالح"]}),
        Task("english_summary", "english", "Summarise a change request",
             "Summarise this change request in one sentence that names the affected screen and the new rule:\n"
             "\"Operations asked that the Trip Assignment screen should block assigning any driver who drove more "
             "than 10 hours in the previous 24 hours, and show the reason to the dispatcher.\"",
             "contains_all", {"must": [r"trip assignment", r"10|ten", r"hour"]}),
        Task("java_impl", "java", "Implement a Java method",
             "Write a Java class named Main with a static method `static boolean isEligible(String licenseClass, "
             "String medicalValidUntil, String tripDate, boolean assigned)` (dates are ISO yyyy-MM-dd; eligible "
             "when class is C, the medical date is on or after the trip date and the driver is not assigned) and a "
             "main method that prints the results for these calls on separate lines: (\"C\",\"2027-01-31\","
             "\"2026-12-01\",false), (\"B\",\"2027-01-31\",\"2026-12-01\",false), (\"C\",\"2026-12-01\","
             "\"2026-12-01\",false), (\"C\",\"2026-11-30\",\"2026-12-01\",false). " + code.format(lang="java"),
             "compile_run", {"lang": "java", "stdout": ["true", "false", "true", "false"]}),
        Task("csharp_impl", "csharp", "Implement a C# method",
             "Write a C# console program (class Program, static void Main) with a static method `static decimal "
             "Fare(decimal km, bool night)`: 5.00 plus 1.20 per km, night trips cost 25% more, rounded to 2 "
             "decimals. Print Fare(10,false), Fare(10,true) and Fare(3.3m,false) on separate lines using "
             "ToString(\"0.00\", System.Globalization.CultureInfo.InvariantCulture). " + code.format(lang="csharp"),
             "compile_run", {"lang": "csharp", "stdout": ["17.00", "21.25", "8.96"]}),
        Task("php_impl", "php", "Implement a PHP function",
             "Write a PHP script with a function `trip_code(string $depot, int $seq): string` that returns the "
             "depot code in upper case, a dash and the sequence padded to 5 digits (\"dxb\", 42 -> \"DXB-00042\"). "
             "Echo trip_code(\"dxb\", 42), trip_code(\"Auh\", 7) and trip_code(\"SHJ\", 123456), one per line. "
             + code.format(lang="php"),
             "compile_run", {"lang": "php", "stdout": ["DXB-00042", "AUH-00007", "SHJ-123456"]}),
        Task("sql_query", "sql", "Write a SQL query",
             "SQLite tables: drivers(id, name, license_class, medical_valid_until TEXT yyyy-mm-dd, active 0/1), "
             "trips(id, driver_id, trip_date TEXT, km REAL). Write one SELECT that returns name and total km in "
             "November 2026 (column total_km) for active drivers only, highest total first. "
             + code.format(lang="sql"),
             "sql_result", {"expect": [["Lina", 150.0], ["Ahmed", 200.5], ["Sara", 45.0]], "order": "total_km desc"}),
        Task("db_schema", "database", "Understand a database schema",
             "Given: CREATE TABLE trips(id INTEGER PRIMARY KEY, driver_id INTEGER REFERENCES drivers(id), vehicle_id "
             "INTEGER REFERENCES vehicles(id), trip_date TEXT); CREATE TABLE vehicles(id INTEGER PRIMARY KEY, "
             "depot_id INTEGER REFERENCES depots(id)); CREATE TABLE depots(id INTEGER PRIMARY KEY, name TEXT). "
             "Reply with JSON only: {\"join_path\": [table names from trips to depots in order], "
             "\"child_of_depots\": the table that references depots}.",
             "json_exact", {"expect": {"join_path": ["trips", "vehicles", "depots"], "child_of_depots": "vehicles"}}),
        Task("legacy_vb", "legacy", "Explain legacy code",
             "What does this VB6 function return for Calc(250, \"N\")? Reply with the number only.\n"
             "Function Calc(km As Double, shift As String) As Double\n  Dim r As Double\n  r = 5 + km * 0.8\n"
             "  If km > 200 Then r = r - 10\n  If shift = \"N\" Then r = r * 1.5\n  Calc = r\nEnd Function",
             "number", {"expect": 290.0}),
        Task("modify_fn", "code_modification", "Modify existing code",
             "Change this function so that drivers with licence class D are also accepted, keep everything else. "
             + code.format(lang="python") + "\n\n```python\ndef is_eligible(driver, trip_date):\n"
             "    if driver['license_class'] != 'C':\n        return False\n"
             "    if driver['medical_valid_until'] < trip_date:\n        return False\n"
             "    return not driver['assigned']\n```",
             "python_tests", {"tests": ELIG_TESTS + "\ndef test_d(): assert is_eligible({'license_class': 'D', "
                              "'medical_valid_until': '2027-01-31', 'assigned': False}, '2026-12-01')\n"}),
        Task("debug_fare", "debugging", "Find and fix bugs (with one retry)",
             "This function fails its tests. Fix it. " + code.format(lang="python") + "\n\n```python\n"
             + FARE_BUGGY + "```", "python_tests", {"tests": FARE_TESTS, "retry": True}),
        Task("tool_call", "tool_calling", "Produce a valid tool call",
             "You can call one tool. Tools: run_command(argv: list of strings) runs a program; "
             "read_file(path: string). Task: run the Python tests in the folder tests with pytest quietly. Reply "
             "with JSON only: {\"tool\": name, \"args\": {...}}.",
             "tool_call", {"tool": "run_command", "argv_must": [r"pytest", r"-q"]}),
        Task("tool_choice", "tool_calling", "Choose the right tool",
             "Tools: search_code(query), read_file(path), write_file(path, content), finish(summary). You need to "
             "see the contents of src/fare.py before changing it. Reply with JSON only: {\"tool\": name, "
             "\"args\": {...}}.", "tool_call", {"tool": "read_file", "args": {"path": r"src/fare\.py"}}),
        Task("gen_tests", "test_generation", "Generate automated tests",
             "Write pytest tests for `from solution import fare` where fare(km, night=False) is 5.00 + 1.20 per km, "
             "+25% at night, rounded to 2 decimals. Cover day, night and zero km. " + code.format(lang="python"),
             "test_generation", {"impl": "def fare(km, night=False):\n    t = 5 + 1.2 * km\n    return round(t * 1.25"
                                         " if night else t, 2)\n",
                                 "mutants": ["def fare(km, night=False):\n    return round(5 + 1.2 * km, 2)\n",
                                             ("def fare(km, night=False):\n    t = 5 + 1.0 * km\n    return round(t "
                                              "* 1.25 if night else t, 2)\n")]}),
        Task("security_review", "security", "Find security problems",
             "List the security problems in this code as JSON only: {\"issues\": [{\"line\": number, \"type\": "
             "short name}]}.\n\n1 import sqlite3, subprocess\n2 def find(db, name):\n3     return db.execute("
             "\"SELECT * FROM drivers WHERE name = '\" + name + \"'\").fetchall()\n4 def ping(host):\n5     return "
             "subprocess.run('ping ' + host, shell=True)\n6 API_KEY = 'sk-live-12345'\n",
             "security_issues", {"lines": {3: r"sql", 5: r"command|shell|injection", 6: r"secret|key|credential|hard"}}),
        Task("integration_map", "integration", "Map an integration message",
             "Map this SOAP response to JSON only with keys driverId (integer), status (string), validUntil "
             "(yyyy-mm-dd):\n<soap:Envelope><soap:Body><GetDriverResponse><Driver id=\"4471\"><Status>ACTIVE"
             "</Status><Medical><ValidTo>31/01/2027</ValidTo></Medical></Driver></GetDriverResponse></soap:Body>"
             "</soap:Envelope>",
             "json_exact", {"expect": {"driverId": 4471, "status": "ACTIVE", "validUntil": "2027-01-31"}}),
        Task("needle", "large_context", "Find a fact in a long document",
             "Read the document and answer: when is the Dispatch API maintenance window? Reply in one sentence.\n\n"
             + _haystack(), "contains_all", {"must": [r"thursday", r"02:30", r"03:15"]}, max_tokens=200),
        Task("autonomous_module", "autonomous", "Deliver a module with its tests",
             "Create a Python module solution.py with `def shift_ok(hours_last_24: float, rest_hours: float) -> "
             "bool` (True when hours_last_24 <= 10 and rest_hours >= 11) and its pytest file test_solution.py. "
             "Reply with JSON only: {\"files\": {\"solution.py\": \"...\", \"test_solution.py\": \"...\"}}.",
             "files_and_tests", {"hidden": "from solution import shift_ok\n"
                                           "def test_a(): assert shift_ok(10, 11)\n"
                                           "def test_b(): assert not shift_ok(10.5, 12)\n"
                                           "def test_c(): assert not shift_ok(8, 10.9)\n"}, max_tokens=1200),
    ]


# --- helpers -------------------------------------------------------------------------------------
def extract_code(text: str, lang: str = "") -> str:
    blocks = re.findall(r"```([\w#+.-]*)[ \t]*\n(.*?)```", text, re.DOTALL)
    if blocks:
        pref = [b for tag, b in blocks if lang and tag.lower() in (lang, {"csharp": "cs", "python": "py"}.get(lang))]
        return (pref or [max((b for _, b in blocks), key=len)])[0].strip() + "\n"
    return text.strip() + "\n"


def parse_json(text: str) -> Any:
    m = re.search(r"```(?:json)?\s*\n(.*?)```", text, re.DOTALL)
    raw = m.group(1) if m else text[text.find("{"):text.rfind("}") + 1] if "{" in text else text
    try:
        return json.loads(raw)
    except ValueError:
        return parse_lenient(raw)


def _clean_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().endswith("_PROXY")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run(argv: list[str], cwd: Path, timeout: int = 60) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, check=False,
                           stdin=subprocess.DEVNULL, env=_clean_env(), errors="replace",
                           creationflags=0x08000000 if os.name == "nt" else 0)
        return p.returncode, ((p.stdout or "") + (p.stderr or ""))[-4000:]
    except subprocess.TimeoutExpired:
        return -1, f"timed out after {timeout} s"
    except OSError as e:
        return -2, str(e)


def pytest_available() -> bool:
    return run([sys.executable, "-c", "import pytest"], Path.cwd(), 30)[0] == 0


def run_pytest(folder: Path, test_file: str) -> tuple[bool, str]:
    code, out = run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", test_file], folder, 90)
    return code == 0, out


def maintainability(code: str) -> dict[str, Any]:
    """Simple, explainable numbers: longest function and most branches in one function."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return {"parsed": False}
    longest, branches = 0, 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            longest = max(longest, (node.end_lineno or node.lineno) - node.lineno + 1)
            branches = max(branches, sum(isinstance(n, (ast.If, ast.For, ast.While, ast.Try, ast.BoolOp, ast.IfExp))
                                         for n in ast.walk(node)))
    return {"parsed": True, "longest_function_lines": longest, "max_branches": branches,
            "ok": longest <= 40 and branches <= 10}


def security_findings(code: str) -> list[str]:
    return [name for rx, name in DANGEROUS if re.search(rx, code, re.IGNORECASE)]


TOOLCHAINS = {"java": ["javac", "java"], "csharp": ["dotnet"], "php": ["php"]}


def toolchain(lang: str) -> list[str] | None:
    exes = [shutil.which(x) for x in TOOLCHAINS[lang]]
    return exes if all(exes) else None


# --- grading -------------------------------------------------------------------------------------
class Grader:
    def __init__(self, ask: Callable[[list[ChatMessage]], Any]) -> None:
        self.ask = ask  # sends messages, returns (text, response)

    def grade(self, task: Task, answer: str, msgs: list[ChatMessage]) -> dict[str, Any]:
        return getattr(self, "g_" + task.grader)(task, answer, msgs)

    def g_json_fields(self, task, answer, _m):
        data = parse_json(answer)
        if not isinstance(data, dict):
            return {"score": 0.0, "detail": "no JSON object", "valid_json": False}
        ok, misses = 0, []
        for key, rx in task.spec["checks"].items():
            val = data.get(key.split("#")[0])
            text = " ".join(map(str, val)) if isinstance(val, list) else str(val if val is not None else "")
            if re.search(rx, text, re.IGNORECASE):
                ok += 1
            else:
                misses.append(key)
        return {"score": ok / len(task.spec["checks"]), "valid_json": True,
                "detail": "all fields correct" if not misses else f"wrong or missing: {misses}"}

    def g_json_exact(self, task, answer, _m):
        data = parse_json(answer)
        if not isinstance(data, dict):
            return {"score": 0.0, "detail": "no JSON object", "valid_json": False}
        exp = task.spec["expect"]
        norm = lambda v: [norm(x) for x in v] if isinstance(v, list) else str(v).strip().lower()
        good = [k for k, v in exp.items() if norm(data.get(k)) == norm(v)]
        return {"score": len(good) / len(exp), "valid_json": True,
                "detail": f"{len(good)}/{len(exp)} correct" + ("" if len(good) == len(exp) else
                                                               f"; wrong: {sorted(set(exp) - set(good))}")}

    def g_contains_all(self, task, answer, _m):
        hits = [rx for rx in task.spec["must"] if re.search(rx, answer, re.IGNORECASE)]
        return {"score": len(hits) / len(task.spec["must"]),
                "detail": f"{len(hits)}/{len(task.spec['must'])} required facts present"}

    def g_arabic_text(self, task, answer, _m):
        arabic = len(re.findall(r"[؀-ۿ]", answer))
        latin = len(re.findall(r"[A-Za-z]", answer))
        res = self.g_contains_all(task, answer, _m)
        if arabic < 20 or latin > arabic:
            return {"score": 0.0, "detail": "the answer is not in Arabic"}
        return res

    def g_number(self, task, answer, _m):
        m = re.search(r"-?\d+(?:\.\d+)?", answer.replace(",", ""))
        ok = bool(m) and abs(float(m.group(0)) - task.spec["expect"]) < 1e-6
        return {"score": 1.0 if ok else 0.0, "detail": f"answered {m.group(0) if m else 'nothing'}, expected "
                                                       f"{task.spec['expect']:g}"}

    def g_tool_call(self, task, answer, _m):
        data = parse_json(answer)
        if not isinstance(data, dict) or not isinstance(data.get("args", data.get("arguments")), dict):
            return {"score": 0.0, "valid_json": False, "detail": "not a JSON tool call with args"}
        args = data.get("args", data.get("arguments"))
        if data.get("tool", data.get("name")) != task.spec["tool"]:
            return {"score": 0.0, "valid_json": True, "detail": f"chose {data.get('tool')}"}
        if "argv_must" in task.spec:
            argv = args.get("argv")
            if not isinstance(argv, list):
                return {"score": 0.5, "valid_json": True, "detail": "argv is not a list"}
            joined = " ".join(map(str, argv))
            ok = all(re.search(rx, joined) for rx in task.spec["argv_must"])
            return {"score": 1.0 if ok else 0.5, "valid_json": True, "detail": f"argv {argv}"}
        ok = all(re.search(rx, str(args.get(k, ""))) for k, rx in task.spec["args"].items())
        return {"score": 1.0 if ok else 0.5, "valid_json": True, "detail": f"args {args}"}

    def g_security_issues(self, task, answer, _m):
        data = parse_json(answer)
        issues = data.get("issues") if isinstance(data, dict) else None
        if not isinstance(issues, list):
            return {"score": 0.0, "valid_json": False, "detail": "no issues list"}
        found = set()
        for it in issues:
            if not isinstance(it, dict):
                continue
            try:
                line = int(it.get("line"))
            except (TypeError, ValueError):
                continue
            rx = task.spec["lines"].get(line)
            if rx and re.search(rx, str(it.get("type", "")), re.IGNORECASE):
                found.add(line)
        false_pos = len([i for i in issues if isinstance(i, dict) and str(i.get("line")) not in
                         {str(k) for k in task.spec["lines"]}])
        score = max(0.0, len(found) / len(task.spec["lines"]) - 0.1 * false_pos)
        return {"score": round(score, 2), "valid_json": True,
                "detail": f"found lines {sorted(found)} of {sorted(task.spec['lines'])}; {false_pos} false positives"}

    def g_sql_result(self, task, answer, _m):
        sql = extract_code(answer, "sql").strip().rstrip(";")
        if not re.match(r"(?is)^\s*(with|select)\b", sql) or ";" in sql:
            return {"score": 0.0, "compile_ok": False, "detail": "not a single SELECT statement"}
        db = sqlite3.connect(":memory:")
        try:
            db.executescript(SQL_FIXTURE)
            rows = [list(r) for r in db.execute(sql).fetchall()]
        except sqlite3.Error as e:
            return {"score": 0.0, "compile_ok": False, "detail": f"SQL error: {e}"}
        finally:
            db.close()
        exp = sorted(task.spec["expect"], key=lambda r: -r[1])
        norm = [[str(r[0]), round(float(r[1]), 2)] if len(r) >= 2 and isinstance(r[1], (int, float)) else r
                for r in rows]
        ok = norm == [[n, round(v, 2)] for n, v in exp]
        same_set = sorted(map(str, norm)) == sorted(map(str, [[n, round(v, 2)] for n, v in exp]))
        return {"score": 1.0 if ok else 0.5 if same_set else 0.0, "compile_ok": True, "tests_ok": ok,
                "detail": "correct rows and order" if ok else f"returned {rows[:6]}"}

    def _python(self, folder: Path, code: str, tests: str) -> tuple[bool, bool, str]:
        (folder / "solution.py").write_text(code, encoding="utf-8")
        (folder / "test_hidden.py").write_text(tests, encoding="utf-8")
        compiled = run([sys.executable, "-m", "py_compile", "solution.py"], folder, 30)[0] == 0
        if not compiled:
            return False, False, "does not compile"
        ok, out = run_pytest(folder, "test_hidden.py")
        return True, ok, out[-1500:]

    def g_python_tests(self, task, answer, msgs):
        code = extract_code(answer, "python")
        with tempfile.TemporaryDirectory(prefix="aai-bench-") as tmp:
            compiled, ok, out = self._python(Path(tmp), code, task.spec["tests"])
            res = {"compile_ok": compiled, "tests_ok": ok, "maintainability": maintainability(code),
                   "security_findings": security_findings(code)}
            if ok:
                return res | {"score": 1.0, "detail": "all hidden tests pass"}
            if task.spec.get("retry"):  # error recovery: show the failure once and let the model fix it
                retry = msgs + [ChatMessage("assistant", answer),
                                ChatMessage("user", "The tests still fail:\n" + out[-1500:] + "\nFix the code. Reply "
                                            "with one ```python code block only.")]
                text, _resp = self.ask(retry)
                code2 = extract_code(text, "python")
                compiled2, ok2, out2 = self._python(Path(tmp), code2, task.spec["tests"])
                res.update(recovered=ok2, compile_ok=compiled2, tests_ok=ok2,
                           maintainability=maintainability(code2), security_findings=security_findings(code2))
                return res | {"score": 0.6 if ok2 else 0.0,
                              "detail": "fixed after one retry" if ok2 else "still failing after one retry: "
                              + out2[-300:]}
            return res | {"score": 0.0, "detail": out[-300:]}

    def g_test_generation(self, task, answer, _m):
        tests = extract_code(answer, "python")
        with tempfile.TemporaryDirectory(prefix="aai-bench-") as tmp:
            folder = Path(tmp)
            (folder / "test_generated.py").write_text(tests, encoding="utf-8")
            (folder / "solution.py").write_text(task.spec["impl"], encoding="utf-8")
            ok, out = run_pytest(folder, "test_generated.py")
            if not ok:
                return {"score": 0.0, "compile_ok": "SyntaxError" not in out, "tests_ok": False,
                        "detail": "the generated tests fail on the correct implementation: " + out[-300:]}
            killed = 0
            for mutant in task.spec["mutants"]:
                (folder / "solution.py").write_text(mutant, encoding="utf-8")
                killed += not run_pytest(folder, "test_generated.py")[0]
            score = 0.4 + 0.6 * killed / len(task.spec["mutants"])
            return {"score": round(score, 2), "compile_ok": True, "tests_ok": True,
                    "detail": f"pass on the correct code; caught {killed}/{len(task.spec['mutants'])} seeded bugs"}

    def g_files_and_tests(self, task, answer, _m):
        data = parse_json(answer)
        files = data.get("files") if isinstance(data, dict) else None
        if not isinstance(files, dict) or "solution.py" not in files:
            return {"score": 0.0, "valid_json": False, "detail": "no files object with solution.py"}
        with tempfile.TemporaryDirectory(prefix="aai-bench-") as tmp:
            folder = Path(tmp)
            for name in ("solution.py", "test_solution.py"):
                if isinstance(files.get(name), str):
                    (folder / name).write_text(files[name], encoding="utf-8")
            (folder / "test_hidden.py").write_text(task.spec["hidden"], encoding="utf-8")
            hidden_ok, _out = run_pytest(folder, "test_hidden.py")
            own_ok = (folder / "test_solution.py").exists() and run_pytest(folder, "test_solution.py")[0]
            code = files.get("solution.py", "")
            return {"score": 0.7 * hidden_ok + 0.3 * own_ok, "valid_json": True, "compile_ok": True,
                    "tests_ok": hidden_ok, "maintainability": maintainability(code),
                    "security_findings": security_findings(code),
                    "detail": f"hidden tests {'pass' if hidden_ok else 'fail'}; own tests "
                              f"{'pass' if own_ok else 'missing or fail'}"}

    def g_compile_run(self, task, answer, _m):
        lang = task.spec["lang"]
        tools = toolchain(lang)
        if not tools:
            return {"status": "skipped", "score": None,
                    "detail": f"{CATEGORIES[lang]} not checked: {', '.join(TOOLCHAINS[lang])} not installed here"}
        code = extract_code(answer, lang)
        with tempfile.TemporaryDirectory(prefix="aai-bench-") as tmp:
            folder = Path(tmp)
            if lang == "java":
                (folder / "Main.java").write_text(code, encoding="utf-8")
                c, out = run([tools[0], "Main.java"], folder, 180)
                if c != 0:
                    model_error = "error:" in out
                    return {"status": "graded" if model_error else "skipped", "score": 0.0 if model_error else None,
                            "compile_ok": False, "detail": ("compile error: " if model_error else
                                                            "toolchain problem: ") + out[-400:]}
                c, out = run([tools[1], "-cp", ".", "Main"], folder, 60)
            elif lang == "csharp":
                (folder / "Program.cs").write_text(code, encoding="utf-8")
                (folder / "bench.csproj").write_text(
                    "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><OutputType>Exe</OutputType>"
                    "<TargetFramework>net8.0</TargetFramework><Nullable>disable</Nullable>"
                    "<ImplicitUsings>enable</ImplicitUsings></PropertyGroup></Project>", encoding="utf-8")
                c, out = run([tools[0], "run", "--nologo"], folder, 300)
                if c != 0 and "error CS" not in out and "Program" not in out:
                    return {"status": "skipped", "score": None, "detail": "toolchain problem: " + out[-400:]}
                if c != 0 and "error CS" in out:
                    return {"score": 0.0, "compile_ok": False, "detail": "compile error: " + out[-400:]}
            else:
                (folder / "main.php").write_text(code if code.lstrip().startswith("<?php") else "<?php\n" + code,
                                                 encoding="utf-8")
                c, out = run([tools[0], "-l", "main.php"], folder, 60)
                if c != 0:
                    return {"score": 0.0, "compile_ok": False, "detail": "syntax error: " + out[-400:]}
                c, out = run([tools[0], "main.php"], folder, 60)
            lines = [x.strip() for x in out.strip().splitlines() if x.strip()]
            exp = task.spec["stdout"]
            good = sum(1 for a, b in zip(lines, exp) if a.lower() == b.lower())
            return {"score": good / len(exp), "compile_ok": True, "tests_ok": good == len(exp),
                    "detail": f"{good}/{len(exp)} outputs correct" + ("" if good == len(exp) else f"; got {lines[:6]}")}


# --- runner -----------------------------------------------------------------------------------------
class ResourceSampler(threading.Thread):
    def __init__(self, pid: int | None) -> None:
        super().__init__(daemon=True)
        self.pid, self.stop_flag = pid, threading.Event()
        self.peak = {"ram_used_mb": None, "process_rss_mb": None, "gpu_used_mb": None}

    def _max(self, k: str, v: Any) -> None:
        if v is not None:
            self.peak[k] = max(self.peak[k] or 0, v)

    def run(self) -> None:
        while not self.stop_flag.is_set():
            self._max("ram_used_mb", procinfo.memory().get("used_mb"))
            self._max("gpu_used_mb", procinfo.gpu_memory().get("used_mb"))
            if self.pid:
                info = procinfo.process_info(self.pid)
                self._max("process_rss_mb", info.get("rss_mb") if info else None)
            self.stop_flag.wait(1.0)


class BenchmarkEngine:
    def __init__(self, db: Database, gateway: Any, manager: Any, catalog: Any, audit: Any) -> None:
        self.db, self.gateway, self.manager, self.catalog, self.audit = db, gateway, manager, catalog, audit
        self._threads: dict[int, threading.Thread] = {}
        self._cancel: set[int] = set()

    def suite(self) -> dict[str, Any]:
        return {"categories": CATEGORIES, "tasks": [{"id": t.id, "category": t.category, "title": t.title,
                                                     "grader": t.grader} for t in tasks()],
                "toolchains": {lang: bool(toolchain(lang)) for lang in TOOLCHAINS},
                "pytest": pytest_available()}

    def start(self, models: list[str], categories: list[str] | None, *, actor: str, wait: bool = False) -> int:
        known = {m["id"]: m for m in self.gateway.models.values()}
        models = [m for m in dict.fromkeys(models) if m]
        # a model without a capability list is treated as a chat model; only embedding-only models are refused
        bad = [m for m in models if m not in known or ("chat" not in known[m].get("capabilities", [])
                                                       and "embeddings" in known[m].get("capabilities", []))]
        if not models or bad:
            raise ValueError(f"Choose registered chat models (unknown or not chat: {bad})")
        cats = [c for c in (categories or list(CATEGORIES)) if c in CATEGORIES]
        if not cats:
            raise ValueError("Choose at least one category")
        env = {"pytest": pytest_available(), "toolchains": {k: bool(toolchain(k)) for k in TOOLCHAINS},
               "resources": procinfo.snapshot()}
        rid = int(self.db.execute("INSERT INTO llm_bench_runs (models, categories, status, environment, created_by,"
                                  " created_at) VALUES (?,?, 'running', ?,?,?)",
                                  (dumps(models), dumps(cats), dumps(env), actor, now_iso())).lastrowid)
        self.audit.record(actor=actor, action="llm.benchmark.start", details={"run": rid, "models": models,
                                                                             "categories": cats})
        th = threading.Thread(target=self._run, args=(rid, models, cats), daemon=True, name=f"bench-{rid}")
        self._threads[rid] = th
        th.start()
        if wait:
            th.join()
        return rid

    def cancel(self, rid: int) -> None:
        self._cancel.add(rid)

    def _ask(self, model_id: str) -> Callable[[list[ChatMessage]], Any]:
        def ask(msgs: list[ChatMessage], max_tokens: int = 900) -> tuple[str, Any]:
            resp = self.gateway.chat("benchmark", ChatRequest(msgs, temperature=0.0, max_tokens=max_tokens),
                                     models=[model_id], retries=0)
            return resp.content or "", resp
        return ask

    def _run(self, rid: int, models: list[str], cats: list[str]) -> None:
        todo = [t for t in tasks() if t.category in cats]
        summary: dict[str, Any] = {}
        try:
            for mi, mid in enumerate(models):
                model = self.gateway.models[mid]
                ep = next((e for e in self.manager.cfg["endpoints"] if e["id"] == model["endpoint"]), {})
                proc = (self.manager.process_status(ep["managed_by"]) if ep.get("managed_by") else {})
                sampler = ResourceSampler(proc.get("pid"))
                sampler.start()
                ask = self._ask(mid)
                grader = Grader(ask)
                for ti, task in enumerate(todo):
                    if rid in self._cancel:
                        raise InterruptedError("cancelled")
                    self.db.execute("UPDATE llm_bench_runs SET progress=? WHERE id=?",
                                    (dumps({"model": mid, "model_index": mi + 1, "models": len(models),
                                            "task": task.title, "task_index": ti + 1, "tasks": len(todo)}), rid))
                    self._one(rid, mid, task, ask, grader)
                sampler.stop_flag.set()
                sampler.join(3)
                summary[mid] = {"peak": sampler.peak, "managed": bool(ep.get("managed_by"))}
            status, error = "completed", None
        except InterruptedError:
            status, error = "cancelled", None
        except Exception as e:  # noqa: BLE001 - a broken run must be visible, not silent
            status, error = "failed", f"{type(e).__name__}: {e}"[:1000]
        self.db.execute("UPDATE llm_bench_runs SET status=?, error=?, summary=?, finished_at=? WHERE id=?",
                        (status, error, dumps(summary), now_iso(), rid))
        self._cancel.discard(rid)

    def _one(self, rid: int, mid: str, task: Task, ask: Callable, grader: Grader) -> None:
        msgs = [ChatMessage("system", task.system), ChatMessage("user", task.prompt)]
        t0 = time.perf_counter()
        try:
            text, resp = ask(msgs, task.max_tokens)
        except LLMError as e:
            self.db.execute("INSERT INTO llm_bench_results (run_id, model_id, task_id, category, score, status,"
                            " measures, detail, output, ts) VALUES (?,?,?,?,?, 'error', '{}', ?, '', ?)",
                            (rid, mid, task.id, task.category, 0.0, f"model call failed: {e}"[:1000], now_iso()))
            return
        wall_s = time.perf_counter() - t0
        wall = int(wall_s * 1000)
        try:
            g = grader.grade(task, text, msgs)
        except Exception as e:  # noqa: BLE001
            g = {"score": 0.0, "detail": f"grading error: {type(e).__name__}: {e}"}
        latency = resp.latency_ms or wall
        secs = resp.latency_ms / 1000 if resp.latency_ms else wall_s  # sub-millisecond replies still count
        measures = {k: v for k, v in g.items() if k not in ("score", "detail", "status")}
        measures.update(latency_ms=latency, completion_tokens=resp.completion_tokens,
                        prompt_tokens=resp.prompt_tokens,
                        tokens_per_s=round(resp.completion_tokens / secs, 1) if secs > 0 else None,
                        total_ms=int((time.perf_counter() - t0) * 1000))
        self.db.execute("INSERT INTO llm_bench_results (run_id, model_id, task_id, category, score, status, measures,"
                        " detail, output, ts) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (rid, mid, task.id, task.category, g.get("score"), g.get("status", "graded"), dumps(measures),
                         str(g.get("detail", ""))[:1000], text[:8000], now_iso()))

    # --- reading results ----------------------------------------------------------------------------------
    def runs(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM llm_bench_runs ORDER BY id DESC LIMIT ?", (limit,))
        for r in rows:
            for k in ("models", "categories", "progress", "environment", "summary"):
                r[k] = loads(r[k], {} if k in ("progress", "environment", "summary") else [])
        return rows

    def run_detail(self, rid: int) -> dict[str, Any]:
        run_row = next((r for r in self.runs(1000) if r["id"] == rid), None)
        if not run_row:
            raise ValueError("Benchmark run not found")
        results = self.db.query("SELECT * FROM llm_bench_results WHERE run_id=? ORDER BY model_id, id", (rid,))
        for r in results:
            r["measures"] = loads(r["measures"], {})
        return {**run_row, "results": results, "scores": self.scores(results, run_row.get("summary", {}))}

    @staticmethod
    def scores(results: list[dict[str, Any]], summary: dict[str, Any] | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for r in results:
            m = out.setdefault(r["model_id"], {"categories": {}, "graded": 0, "skipped": 0, "errors": 0,
                                               "tps": [], "valid_json": [], "compile": [], "tests": [],
                                               "security_findings": 0, "recovered": None, "latency": []})
            if r["status"] == "skipped":
                m["skipped"] += 1
                continue
            if r["status"] == "error":
                m["errors"] += 1
            m["graded"] += 1
            m["categories"].setdefault(r["category"], []).append(r["score"] or 0.0)
            ms = r["measures"]
            for key, arr in (("tokens_per_s", "tps"), ("valid_json", "valid_json"), ("compile_ok", "compile"),
                             ("tests_ok", "tests"), ("latency_ms", "latency")):
                if ms.get(key) is not None:
                    m[arr].append(float(ms[key]))
            m["security_findings"] += len(ms.get("security_findings") or [])
            if "recovered" in ms:
                m["recovered"] = bool(ms["recovered"])
        final = {}
        for mid, m in out.items():
            cats = {c: round(sum(v) / len(v), 3) for c, v in m["categories"].items()}
            avg = lambda a: round(sum(a) / len(a), 3) if a else None
            final[mid] = {"categories": cats, "overall": avg(list(cats.values())), "graded": m["graded"],
                          "skipped": m["skipped"], "errors": m["errors"], "tokens_per_s": avg(m["tps"]),
                          "avg_latency_ms": int(avg(m["latency"]) or 0), "tool_reliability": avg(m["valid_json"]),
                          "compile_rate": avg(m["compile"]), "test_rate": avg(m["tests"]),
                          "security_findings": m["security_findings"], "error_recovery": m["recovered"],
                          "peak": (summary or {}).get(mid, {}).get("peak")}
        return final

    def latest_scores(self) -> dict[str, Any]:
        """Per model, the newest graded result of each task across all runs."""
        rows = self.db.query("SELECT r.* FROM llm_bench_results r JOIN (SELECT model_id, task_id, MAX(id) AS id FROM"
                             " llm_bench_results GROUP BY model_id, task_id) x ON x.id = r.id")
        for r in rows:
            r["measures"] = loads(r["measures"], {})
        return self.scores(rows)

    def recommendations(self) -> list[dict[str, Any]]:
        scores = {m: s for m, s in self.latest_scores().items() if m in self.gateway.models}
        out = []
        for a in self.catalog.list():
            cats = list(dict.fromkeys(PROFILE_CATEGORIES.get(a.get("profile"), ["english"]) +
                                      STAGE_EXTRA.get(a.get("stage"), [])))
            ranked = []
            for mid, s in scores.items():
                have = [c for c in cats if c in s["categories"]]
                if len(have) < max(1, int(0.6 * len(cats))):
                    continue
                score = sum(s["categories"][c] for c in have) / len(have)
                ranked.append((round(score, 3), s.get("tokens_per_s") or 0, mid, have))
            ranked.sort(key=lambda x: (-x[0], -x[1]))
            current = (self.gateway.chain(a["id"]) or [None])[0]
            if not ranked:
                out.append({"agent_id": a["id"], "agent": a["name"], "categories": cats, "current": current,
                            "recommended": None, "reason": "not enough benchmark results for this agent's tasks"})
                continue
            best = ranked[0]
            reason = (f"highest average score {best[0]:.2f} on {', '.join(CATEGORIES[c] for c in best[3])}")
            if len(ranked) > 1:
                reason += f"; next: {ranked[1][2]} {ranked[1][0]:.2f}"
                if abs(ranked[1][0] - best[0]) < 0.005:
                    reason += " (equal score, faster model chosen)"
            out.append({"agent_id": a["id"], "agent": a["name"], "categories": cats, "current": current,
                        "recommended": best[2], "score": best[0], "fallbacks": [r[2] for r in ranked[1:3]],
                        "reason": reason})
        return out
