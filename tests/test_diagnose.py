"""AAI names the decisive error itself. Found with a real 3B model: a missing bracket took 13 calls and stayed."""
import shutil
import subprocess

import pytest

from aai.harness import diagnose
from aai.harness.policy import Policy
from aai.harness.tools import ToolContext, _git_diff, _read_file, _write_file, run_argv

BROKEN = "from app.util import round2\n\ndef total(items):\n    return round2(sum(i for i in items)\n"


@pytest.fixture
def ctx(tmp_path):
    tools = {"read_file", "write_file", "edit_file", "run_command", "git_diff"}
    return ToolContext(Policy(tmp_path, tools, {"python", "git"}, 60, 4000))


def test_a_broken_file_is_named_when_written_when_read_and_at_the_start(ctx):
    r = _write_file(ctx, {"path": "app/pricing.py", "content": BROKEN})
    assert r.ok and "SYNTAX ERROR in app/pricing.py, line 4: '(' was never closed" in r.output
    assert "SYNTAX ERROR" in _read_file(ctx, {"path": "app/pricing.py"}).output
    assert diagnose.broken_sources(ctx.policy.workspace)[0].startswith("app/pricing.py: line 4: '(' was never closed")
    fixed = BROKEN.replace("items)\n", "items))\n")
    assert "SYNTAX" not in _write_file(ctx, {"path": "app/pricing.py", "content": fixed}).output
    assert diagnose.broken_sources(ctx.policy.workspace) == []
    assert diagnose.source_files(ctx.policy.workspace) == "app/pricing.py"


def test_the_first_error_of_a_failed_test_run_is_on_top(ctx):
    ws = ctx.policy.workspace
    (ws / "app").mkdir()
    (ws / "app/pricing.py").write_text(BROKEN)
    (ws / "test_a.py").write_text("from app.pricing import total\ndef test(): assert total([]) == 0\n")
    out = run_argv(ctx.policy, ["python", "-m", "pytest", "-q"]).output
    assert out.splitlines()[1] == "FIRST ERROR: app/pricing.py line 4: SyntaxError: '(' was never closed"
    (ws / "app/pricing.py").write_text("def total(items):\n    return 1\n")
    out = run_argv(ctx.policy, ["python", "-m", "pytest", "-q"]).output
    assert out.splitlines()[1].startswith("FIRST ERROR: test_a.py line 2: assert 1 == 0")


@pytest.mark.parametrize("output,want", [
    ("[INFO] x\n[ERROR] /w/src/A.java:[12,5] cannot find symbol\n[ERROR] /w/src/B.java:[1,1] other", "/w/src/A.java line 12: cannot find symbol"),
    ("src/Items.cs(7,9): error CS1002: ; expected [/w/src/App.csproj]", "src/Items.cs line 7: CS1002: ; expected"),
    ("PHP Parse error:  syntax error, unexpected token \"}\" in /w/a.php on line 3", "/w/a.php line 3: Parse error:  syntax error, unexpected token \"}\""),
    ("/w/src/a.js:2\nconst x = ;\n          ^\n\nSyntaxError: Unexpected token ';'\n    at x", "/w/src/a.js line 2: SyntaxError: Unexpected token ';'"),
    ("Traceback (most recent call last):\n  File \"main.py\", line 3, in <module>\n    x()\nNameError: name 'x' is not defined", "main.py line 3: NameError: name 'x' is not defined"),
    ("everything is fine", "")])
def test_errors_of_every_language(output, want):
    assert diagnose.first_error(output) == want


def test_syntax_of_other_languages():
    assert diagnose.syntax_problem("a.json", '{"a": 1,}') and not diagnose.syntax_problem("tsconfig.json", '{\n // note\n "a": 1}')
    assert diagnose.syntax_problem("a.txt", "((") == ""
    if shutil.which("node"):
        assert diagnose.syntax_problem("a.js", "const x = 1;\nconst y = (;\n").startswith("line 2: Unexpected token")
        assert diagnose.syntax_problem("a.js", "import x from 'node:fs';\nexport default x;\n") == ""
        assert diagnose.syntax_problem("a.js", "const fs = require('fs');\nmodule.exports = fs;\n") == ""
    if shutil.which("php"):
        assert diagnose.syntax_problem("a.php", "<?php\n$a = (1;\n").startswith("line 2:")
        assert diagnose.syntax_problem("a.php", "<?php\necho 1;\n") == ""


def test_a_project_without_git_is_not_an_error(ctx):
    r = _git_diff(ctx, {})
    assert r.ok and "no git history" in r.output
    subprocess.run(["git", "init", "-q", str(ctx.policy.workspace)], check=True)
    assert "no git history" not in _git_diff(ctx, {}).output


def test_names_that_are_not_defined(ctx):
    r = _write_file(ctx, {"path": "app/pricing.py", "content": "def total(items):\n    return round2(sum(items))\n"})
    assert r.ok and "NOT DEFINED in app/pricing.py: round2." in r.output
    good = """from __future__ import annotations
import os.path as osp
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from x import Y
COUNT = 0
class A:
    size = 3
    def f(self, n: Y) -> A:
        global LATER
        LATER = [k for k in range(n) if (m := k)]
        def g():
            nonlocal n
            n += 1
            return __file__, __class__, LATER
        return osp, g, COUNT, lambda q: q
try:
    import json
except ImportError as e:
    print(e)
with open("a") as fh:
    print(fh, json)
"""
    assert diagnose.undefined_names(good) == []
    assert diagnose.undefined_names("from x import *\nprint(y)\n") == []


def test_no_false_alarm_in_real_code():
    from pathlib import Path
    root = Path(diagnose.__file__).parents[1]
    texts = {f: f.read_text(encoding="utf-8") for f in root.rglob("*.py")}
    assert {f.name: n for f, text in texts.items() if (n := diagnose.undefined_names(text))} == {}
    repo = root.parent
    assert {f.name: n for f, text in texts.items() if (n := diagnose.missing_imports(str(f.relative_to(repo)), text, repo))} == {}


def test_pytest_in_the_wrong_folder(ctx):
    (ctx.policy.workspace / "app").mkdir()
    out = run_argv(ctx.policy, ["python", "-m", "pytest", "-q"], cwd="app").output
    assert "FIRST ERROR: pytest found no tests in the folder app. Run it in the project folder" in out


def test_the_missing_import_is_named(ctx):
    ws = ctx.policy.workspace
    (ws / "app").mkdir()
    (ws / "app" / "util.py").write_text("def round2(x):\n    return round(x, 2)\n")
    code = "def total(items):\n    return round2(sum(items))\n"
    r = _write_file(ctx, {"path": "app/pricing.py", "content": code})
    assert "Add this at the top of app/pricing.py: from app.util import round2" in r.output
    (ws / "other.py").write_text("round2 = None\n")  # two candidates: no guess
    r = _write_file(ctx, {"path": "app/pricing2.py", "content": code})
    assert "Add the missing import or definition" in r.output


def test_a_module_of_the_project_is_not_found_from_a_subfolder(ctx):
    ws = ctx.policy.workspace
    (ws / "app").mkdir()
    (ws / "tests").mkdir()
    (ws / "tests" / "test_a.py").write_text("import app.x\n")
    (ws / "app" / "x.py").write_text("")
    out = run_argv(ctx.policy, ["python", "-m", "pytest", "-q"], cwd="tests").output
    assert "'app' is in the project folder, and the command ran in the folder tests" in out


def test_a_name_that_is_written_almost_the_same(ctx):
    ws = ctx.policy.workspace
    (ws / "app").mkdir()
    (ws / "app" / "util.py").write_text("def round_2(x):\n    return round(x, 2)\n")
    body = "def total(items):\n    return round2(sum(items))\n"
    r = _write_file(ctx, {"path": "app/a.py", "content": "from app.util import round2\n\n" + body})
    assert "WRONG IMPORT in app/a.py: app/util.py has no round2; it has round_2" in r.output
    r = _write_file(ctx, {"path": "app/b.py", "content": body})
    assert "from app.util import round_2 (it is written round_2, not round2)" in r.output
    r = _write_file(ctx, {"path": "app/c.py", "content": "from app import util\nfrom app.util import round_2\nprint(util, round_2)\n"})
    assert "WRONG" not in r.output and "NOT DEFINED" not in r.output
