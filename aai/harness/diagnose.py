"""What is wrong, said first and in one line, found by AAI without a model.

Found in the acceptance run with a real 3-billion-parameter model: a missing bracket took 13 model calls and was still
there at the end. Nobody told the model about it: write_file answered "Wrote", and the decisive line of the test output
came after a page of import machinery. Small models act on what is first and explicit, so AAI now

* checks the syntax of a source file each time it is written, and when it is read;
* names the source files that cannot run at the start of a development task;
* puts the first real error of a failed build or test, with its file and line, at the top of the output.
"""
from __future__ import annotations

import ast
import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import warnings
from pathlib import Path

from .. import proc

CHECKED = (".py", ".json", ".php", ".js", ".mjs", ".cjs")
SKIP = {".git", ".aai", ".aai_deploy", ".aai_human", "node_modules", "vendor", "__pycache__", ".venv", "venv", "target", "bin", "obj", "dist",
        "build", "publish", "docs"}

ERRORS = [re.compile(x, re.M) for x in (
    r"^\[ERROR\]\s+(?P<file>\S+\.java):\[(?P<line>\d+),\d+\]\s+(?P<text>.+)$",                      # Maven
    r"^\s*(?P<file>\S[^\n(]*\.cs)\((?P<line>\d+),\d+\): error (?P<text>\w+: .+?)(?: \[|$)",           # .NET
    r"^(?:PHP )?(?P<text>(?:Parse|Fatal) error:.+?) in (?P<file>\S+?)(?: on line |:)(?P<line>\d+)",   # PHP
    r"^(?P<file>\S+\.[cm]?[jt]sx?):(?P<line>\d+)\n(?:.*\n){1,4}?\n?(?P<text>\w*Error: .+)$",          # Node.js
    r"^(?P<file>\S+\.tsx?)[(:](?P<line>\d+)[,:]\d+\)?:? (?:- )?error (?P<text>TS\d+: .+)$",           # TypeScript
)]
PY_ERROR = re.compile(r"^E\s+(?P<text>\w[\w.]*(?:Error|Exception|Warning)\b.*|assert .+|Failed: .+)$", re.M)
PY_PLACE = re.compile(r"^(?:E\s+)?\s*File \"(?P<file>[^\"]+)\", line (?P<line>\d+)|^(?P<file2>\S+\.py):(?P<line2>\d+): ", re.M)
PY_TRACE = re.compile(r"^(?P<text>\w[\w.]*(?:Error|Exception): .*)$", re.M)


def _tool(name: str, path: Path) -> str:
    """The first error that a language's own syntax check prints ('' when there is none, or the tool is missing)."""
    from .portable_runtime import environment
    env, tools = environment(dict(os.environ))
    exe = tools.get(name) or shutil.which(name, path=env.get("PATH"))
    if not exe:
        return ""
    try:
        r = proc.run([str(exe), "-l" if name == "php" else "--check", str(path)], timeout=15, env=env, cwd=path.parent)
    except (OSError, subprocess.SubprocessError):
        return ""
    if not r.returncode:
        return ""
    out = r.stdout + r.stderr
    if name == "php":
        m = re.search(r"(?:Parse|Fatal) error:\s*(.+?) in .+? on line (\d+)", out)
        return f"line {m.group(2)}: {m.group(1)}" if m else ""
    line, text = re.search(r":(\d+)\r?\n", out), re.search(r"^SyntaxError: (.+)$", out, re.M)
    return f"line {line.group(1)}: {text.group(1)}" if line and text else ""


def syntax_problem(path: str, content: str) -> str:
    """Why this source file cannot run ('' when it can, or when AAI cannot tell)."""
    suffix = Path(path).suffix.lower()
    if suffix not in CHECKED or not content.strip() or len(content) > 1_000_000:
        return ""
    if suffix == ".py":
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                compile(content, Path(path).name, "exec", dont_inherit=True)
        except SyntaxError as e:
            shown = (e.text or "").strip()
            return f"line {e.lineno}: {e.msg}" + (f", at: {shown[:120]}" if shown else "")
        except ValueError as e:
            return str(e)
        return ""
    if suffix == ".json":
        if re.search(r"^\s*(//|/\*)", content, re.M):  # settings with comments (tsconfig.json) are read by their tools
            return ""
        try:
            json.loads(content)
        except ValueError as e:
            return str(e)
        return ""
    with tempfile.TemporaryDirectory(prefix="aai-syntax-") as td:
        if suffix == ".php":
            f = Path(td) / "check.php"
            f.write_text(content, encoding="utf-8")
            return _tool("php", f)
        # A .js file can be a module or not, and only its project knows: it is wrong when it is neither.
        found = ""
        for kind in ((".mjs", ".cjs") if suffix == ".js" else (suffix,)):
            f = Path(td) / f"check{kind}"
            f.write_text(content, encoding="utf-8")
            found = _tool("node", f)
            if not found:
                return ""
        return found


def undefined_names(content: str) -> list[str]:
    """Names that a Python file uses but neither defines nor imports. Small models drop the import lines when they write
    a file again."""
    import builtins
    import symtable
    try:
        top = symtable.symtable(content, "file", "exec")
    except (SyntaxError, ValueError):
        return []
    if re.search(r"^\s*from\s+\S+\s+import\s+\*|\b(?:globals|exec|__getattr__)\b", content, re.M):
        return []  # names can come from anywhere
    known = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    known |= set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__path__", "__annotations__", "__class__", "WindowsError"}
    used: set[str] = set()
    scopes = [top]
    while scopes:
        scope = scopes.pop()
        scopes += scope.get_children()
        for s in scope.get_symbols():
            if s.is_global() and s.is_assigned():
                known.add(s.get_name())  # "global x" in a function
            elif s.is_referenced() and (s.is_global() or scope is top):
                used.add(s.get_name())
    return sorted(used - known)


def _top_names(content: str) -> set[str]:
    """What another file can import from this Python file (empty when that cannot be known)."""
    import symtable
    try:
        top = symtable.symtable(content, "file", "exec")
    except (SyntaxError, ValueError):
        return set()
    names = {x.get_name() for x in top.get_symbols() if x.is_assigned() or x.is_imported() or x.is_namespace()}
    return set() if "__getattr__" in names or re.search(r"^\s*from\s+\S+\s+import\s+\*", content, re.M) else names


def _plain(name: str) -> str:
    return name.replace("_", "").lower()


def _import_line(name: str, path: str, workspace: Path) -> str:
    """The import that brings in a name which exactly one other Python file of the project defines, or a name that is
    written almost the same ('' if unsure)."""
    same, alike = [], []
    files = [f for f in source_files(workspace, 400).splitlines()
             if f.endswith(".py") and f != Path(path).as_posix() and not Path(f).name.startswith("test_")]
    for f in files[:200]:
        module = f[:-3].removesuffix("/__init__").replace("/", ".")
        if not all(part.isidentifier() for part in module.split(".")):
            continue
        with contextlib.suppress(OSError, UnicodeDecodeError):
            text = (workspace / f).read_text(encoding="utf-8")
            for found in re.findall(r"^(?:(?:async )?def|class) (\w+)|^(\w+)\s*=[^=]", text, re.M):
                other = found[0] or found[1]
                if other == name:
                    same.append((module, other))
                elif _plain(other) == _plain(name):
                    alike.append((module, other))
    found = same or alike
    if len(found) != 1:
        return ""
    module, other = found[0]
    return f"from {module} import {other}" + ("" if other == name else f" (it is written {other}, not {name})")


def missing_imports(path: str, content: str, workspace: Path) -> list[str]:
    """Names imported from a file of this project that does not have them."""
    out = []
    with contextlib.suppress(SyntaxError, ValueError, OSError, UnicodeDecodeError):
        for node in ast.walk(ast.parse(content)):
            if not isinstance(node, ast.ImportFrom) or node.level or not node.module:
                continue
            target = workspace.joinpath(*node.module.split("."))
            file = target.with_suffix(".py")
            if not file.is_file() or file == workspace / path:
                continue
            has = _top_names(file.read_text(encoding="utf-8"))
            for alias in node.names:
                if has and alias.name != "*" and alias.name not in has:
                    near = [n for n in sorted(has) if _plain(n) == _plain(alias.name)]
                    out.append(f"{file.relative_to(workspace).as_posix()} has no {alias.name}" + (
                        f"; it has {near[0]}. Import and use {near[0]}." if near else
                        "; it has: " + ", ".join(sorted(n for n in has if not n.startswith("__"))[:12]) + "."))
    return out


def syntax_note(path: str, content: str, workspace: Path | None = None) -> str:
    """What to add to the answer of read_file and write_file ('' when the file is fine)."""
    problem = syntax_problem(path, content)
    if not problem and path.endswith(".py"):
        gone = missing_imports(path, content, workspace) if workspace else []
        if gone:
            return "\nWRONG IMPORT in " + path + ": " + " ".join(gone[:4])
        names = undefined_names(content)
        if names:
            lines = [ln for n in names[:4] if workspace and (ln := _import_line(n, path, workspace))]
            hint = f" Add this at the top of {path}: {'; '.join(lines)}" if lines else ""
            return (f"\nNOT DEFINED in {path}: {', '.join(names[:8])}. The file uses them but does not import or define"
                    " them, so it fails when it runs." + (hint or " Add the missing import or definition."))
    return f"\nSYNTAX ERROR in {path}, {problem}. The program cannot run until this is fixed: fix it now." if problem else ""


def broken_sources(workspace: Path, limit: int = 3000) -> list[str]:
    """Python files that cannot run, with the reason. Only Python: it is checked without starting a program."""
    out, seen = [], 0
    for folder, folders, files in os.walk(workspace):
        folders[:] = sorted(d for d in folders if d not in SKIP)
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            seen += 1
            if seen > limit or len(out) >= 5:
                return out
            f = Path(folder, name)
            try:
                problem = syntax_problem(name, f.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if problem:
                out.append(f"{f.relative_to(workspace).as_posix()}: {problem}")
    return out


def _short(path: str, workspace: Path | None) -> str:
    if workspace is not None:
        try:
            return Path(path).resolve().relative_to(Path(workspace).resolve()).as_posix()
        except (ValueError, OSError):
            pass
    return path.removeprefix("./")


def _place(path: str, workspace: Path | None) -> str:
    """The file in the project's spelling: with / and without a leading ./, on Windows too."""
    return _short(path, workspace).replace("\\", "/").removeprefix("./")


def first_error(output: str, workspace: Path | None = None) -> str:
    """The first real error of a build or test output as "file line N: message" ('' when none is recognised)."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", output)
    found = [m for rx in ERRORS for m in [rx.search(text)] if m]
    if found:
        m = min(found, key=lambda x: x.start())
        return f"{_place(m.group('file').strip(), workspace)} line {m.group('line')}: {m.group('text').strip()[:300]}"
    m = PY_ERROR.search(text) or PY_TRACE.search(text)
    if not m:
        return ""
    # The place is the last one named before the error that is in the project itself, not in a library.
    places = [(p.group("file") or p.group("file2"), p.group("line") or p.group("line2")) for p in PY_PLACE.finditer(text, 0, m.end())]
    after = PY_PLACE.search(text, m.end(), m.end() + 400)  # pytest names a failing assertion's place after it
    if after and m.group("text").startswith(("assert", "Failed", "AssertionError")):
        places.append((after.group("file") or after.group("file2"), after.group("line") or after.group("line2")))
    own = [(_place(f, workspace), n) for f, n in places if "site-packages" not in f and "/lib/python" not in f.replace("\\", "/").lower()]
    where = f"{own[-1][0]} line {own[-1][1]}: " if own else ""
    return where + m.group("text").strip()[:300]


def source_files(workspace: Path, limit: int = 80) -> str:
    """The files of the project, for the first message of a development task."""
    out: list[str] = []
    more = 0
    for folder, folders, files in os.walk(workspace):
        folders[:] = sorted(d for d in folders if d not in SKIP and not d.startswith("."))
        for name in sorted(files):
            if name.startswith("."):
                continue
            if len(out) < limit:
                out.append(Path(folder, name).relative_to(workspace).as_posix())
            else:
                more += 1
    return "\n".join(out) + (f"\n... and {more} more (use list_files)" if more else "")
