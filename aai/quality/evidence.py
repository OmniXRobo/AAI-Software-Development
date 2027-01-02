"""Evidence-based completion gate: AAI checks what an agent claims instead of believing it.

Found in the Bus Trip acceptance test: every item of the development plan was marked "done" and the unit tests
passed, yet three mandatory pages answered HTTP 500, an approval endpoint needed no sign-in and most stories had no
code. A finish message, a "done" status and a green unit test run are claims. This gate collects evidence that does
not depend on the model:

* claimed files: every plan item marked done names its files, and they exist and hold real code;
* traceability: story -> plan item -> files -> tests -> test result, per story, with coverage;
* the application starts (from docs/aai/run.json), every page is opened (HTTP, then a real browser with Playwright:
  status, console errors, JavaScript errors, failed requests, screenshot) and every approved screen is reachable;
* sign-in works for every test account and is refused with a wrong password;
* every rule of docs/aai/access_matrix.json holds: allowed roles reach the endpoint, other roles and anonymous
  callers are refused (positive and negative authorisation tests), and every write endpoint has a rule;
* the security foundation kit is used by the application;
* compared with the previous run: which findings were reproduced and are now gone, which remain, which are new.

The application runs from a temporary copy of the workspace, so the checks never change the agent's files or its
development database. Nothing here calls a language model.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from .. import proc
from ..limits import Limits

RUN_CONFIG = "docs/aai/run.json"
ACCESS_MATRIX = "docs/aai/access_matrix.json"
EVIDENCE_DIR = "docs/aai/evidence"
EVIDENCE_JSON = EVIDENCE_DIR + "/EVIDENCE.json"
REPORT_MD = EVIDENCE_DIR + "/VERIFICATION_REPORT.md"
STORIES = "docs/aai/user_stories.json"
TEST_CASES = "docs/aai/test_cases.json"
PLAN = "docs/aai/dev_plan.json"
MOCKUPS = "docs/aai/mockups"

COPY_SKIP = {".git", ".aai", ".aai_deploy", ".aai_human", "__pycache__", ".pytest_cache", "node_modules", "target", "bin", "obj", ".venv"}
TEST_FILE = re.compile(r"(^test_.*\.py$|.*_test\.py$|.*Tests?\.java$|.*Tests?\.cs$|.*Test\.php$|.*\.(test|spec)\.[jt]sx?$)")
CODE_EXT = {".py", ".java", ".cs", ".php", ".js", ".ts", ".jsx", ".tsx", ".html", ".cshtml", ".jsp", ".sql",
            ".twig", ".blade.php", ".vue", ".kt", ".go", ".rb", ".xml", ".json", ".css", ".yml", ".yaml"}
DENIED = {401, 403}
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# What the tools print when tests passed, with the number of tests (Node.js, Jest and Vitest, Mocha, PHPUnit, Pest and
# Laravel, .NET), and what a test file of these languages contains.
PASSED_TESTS = [re.compile(x, re.M) for x in (
    r"^(?:#|\u2139) pass (\d+)", r"^\s*Tests:?\s[^\n]*?(\d+) passed", r"^\s*(\d+) passing\b", r"^OK \((\d+) tests?",
    r"^Tests: (\d+), Assertions:", r"\bPassed:\s+(\d+)")]
PASS_LINE = re.compile(r"^PASS \S", re.M)
HAS_TEST = re.compile(r"\b(?:test|it|check)\s*\(|\[(?:Fact|Theory|Test|TestMethod)\b|function\s+test\w|#\[Test\]|@test\b", re.I)
COMMANDS = {"php": [["php", "tests/run.php"]], "javascript": [["npm", "test"]], "dotnet": [["dotnet", "test"]]}
INSTALLED = {"npm": "node_modules", "composer": "vendor"}

# Marker of each security foundation kit (aai/kits); the gate checks that the application really uses it.
KIT_MARKERS = {"python": "aai_security", "php": "AaiSecurity"}


# ---------------------------------------------------------------------------------------------- helpers
def _load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _finding(check: str, key: str, message: str, *, severity: str = "blocker", **extra: Any) -> dict[str, Any]:
    return {"check": check, "key": f"{check}:{key}", "severity": severity, "message": message, **extra}


def _real_code(text: str) -> bool:
    """More than a stub: a few lines that are not blank, comments, 'pass', '...' or TODO."""
    lines = [ln.strip() for ln in text.splitlines()]
    body = [ln for ln in lines if ln and not ln.startswith(("#", "//", "/*", "*", "<!--")) and ln not in ("pass", "...")
            and "TODO" not in ln and "NotImplemented" not in ln]
    return len(body) >= 3


def _source_files(ws: Path) -> list[Path]:
    out = []
    for p in ws.rglob("*"):
        rel = p.relative_to(ws)
        if p.is_file() and not (set(rel.parts) & COPY_SKIP) and rel.parts[:2] != ("docs", "aai"):
            if p.suffix in CODE_EXT:
                out.append(p)
    return sorted(out)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _fill_path(path: str, params: dict[str, Any] | None = None) -> str:
    params = params or {}
    return re.sub(r"\{([^}/]+)\}", lambda m: str(params.get(m.group(1).split(":")[0], 1)), path)


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.help_ids: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self.links.append(a["href"] or "")
        if a.get("data-help-id"):
            self.help_ids.append(a["data-help-id"] or "")


# ---------------------------------------------------------------------------------------------- static checks
WRITE_DECORATORS = {"post", "put", "patch", "delete"}


def _constant(node: Any) -> bool:
    import ast
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.Dict,)):
        return all(k is None or _constant(k) for k in node.keys) and all(_constant(v) for v in node.values)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return all(_constant(e) for e in node.elts)
    return False


def stub_endpoints(ws: Path) -> list[dict[str, Any]]:
    """Python write endpoints that only return fixed values and call nothing (no database, no service).

    Found in the Bus Trip rebuild: module 5 passed its own tests with POST /trip/create returning
    {"id": 1, "status": "draft"} and storing nothing."""
    import ast
    out = []
    for path in _source_files(ws):
        rel = path.relative_to(ws).as_posix()
        if path.suffix != ".py" or TEST_FILE.match(path.name) or rel.startswith(("aai_security/", "tests/")):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            verbs = [d.func.attr for d in fn.decorator_list if isinstance(d, ast.Call)
                     and isinstance(d.func, ast.Attribute) and d.func.attr in WRITE_DECORATORS]
            if not verbs:
                continue
            body = [n for stmt in fn.body for n in ast.walk(stmt)]  # not the decorators
            returns = [n for n in body if isinstance(n, ast.Return) and n.value is not None]
            # Calls on the request data itself (payload.get(...)) and builtins do not count as work; calls on
            # injected dependencies (db=Depends(...)) or to any other function do.
            args = fn.args.args + fn.args.kwonlyargs
            defaults = [None] * (len(fn.args.args) - len(fn.args.defaults)) + list(fn.args.defaults) + list(
                fn.args.kw_defaults)
            payload = {a.arg for a, d in zip(args, defaults) if not (isinstance(d, ast.Call) and isinstance(
                d.func, ast.Name) and d.func.id == "Depends")}
            harmless = {"HTTPException", "dict", "len", "str", "int", "float", "bool", "list", "isinstance"}
            calls = [n for n in body if isinstance(n, ast.Call)
                     and not (isinstance(n.func, ast.Name) and n.func.id in harmless)
                     and not (isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                              and n.func.value.id in payload)]
            writes = [n for n in body if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete))
                      and any(isinstance(t, (ast.Subscript, ast.Attribute))
                              for t in (n.targets if isinstance(n, (ast.Assign, ast.Delete)) else [n.target]))]
            if returns and all(_constant(r.value) for r in returns) and not calls and not writes:
                out.append({"file": rel, "function": fn.name, "method": verbs[0].upper(), "line": fn.lineno})
    return out


def check_claims(ws: Path, plan: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every plan item marked done must name its files, and they must exist and hold real code."""
    findings, rows = [], []
    for item in plan:
        if not isinstance(item, dict) or item.get("status") != "done":
            continue
        iid = str(item.get("id"))
        files = [str(f) for f in item.get("files") or [] if isinstance(f, str)]
        row = {"item": iid, "title": item.get("title"), "files": [], "ok": True}
        if not files:
            findings.append(_finding("claim", f"{iid}:nofiles", f"Plan item {iid} ({item.get('title')}) is marked"
                                     " done but names no files: list the files that implement it in 'files'.",
                                     item_id=iid))
            row["ok"] = False
        for f in files:
            p = (ws / f).resolve()
            ok = p.is_file() and str(p).startswith(str(ws.resolve())) and _real_code(
                p.read_text(encoding="utf-8", errors="replace"))
            row["files"].append({"path": f, "ok": ok})
            if not ok:
                row["ok"] = False
                findings.append(_finding("claim", f"{iid}:{f}", f"Plan item {iid} is marked done and names {f},"
                                         " but that file " + ("does not exist" if not p.is_file() else
                                                              "holds no real code (empty or a stub)") + ".",
                                         item_id=iid))
        stubs = [st for st in stub_endpoints(ws) if st["file"] in files]
        for st in stubs:
            row["ok"] = False
            findings.append(_finding("claim", f"{iid}:stub:{st['file']}:{st['function']}", f"Plan item {iid} is"
                                     f" marked done, but its {st['method']} handler {st['function']} in {st['file']}"
                                     " only returns fixed values and stores nothing (a stub).", item_id=iid))
        rows.append(row)
    return findings, rows


def _test_files(ws: Path) -> list[Path]:
    return [p for p in _source_files(ws) if TEST_FILE.match(p.name)]


def run_python_tests(work: Path, timeout: int = 600) -> dict[str, Any]:
    """Run pytest once with a JUnit report; return the outcome per test file (real results only)."""
    junit = work / ".aai_junit.xml"
    try:
        r = proc.run([_python(), "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={junit}"],
                     cwd=work, timeout=timeout, env=_env(), limits=Limits.of({}))
    except subprocess.TimeoutExpired:
        return {"ran": False, "error": f"pytest did not finish in {timeout} s", "files": {}}
    files: dict[str, dict[str, int]] = {}
    if junit.exists():
        for tc in ET.parse(junit).getroot().iter("testcase"):
            f = tc.get("file") or ""
            if not f:
                parts = (tc.get("classname") or "").split(".")
                while parts and not (work / ("/".join(parts) + ".py")).exists():
                    parts = parts[:-1]
                f = "/".join(parts) + ".py" if parts else "(unknown)"
            st = files.setdefault(f.replace("\\", "/"), {"passed": 0, "failed": 0, "skipped": 0})
            if tc.find("failure") is not None or tc.find("error") is not None:
                st["failed"] += 1
            elif tc.find("skipped") is not None:
                st["skipped"] += 1
            else:
                st["passed"] += 1
    return {"ran": True, "exit_code": r.returncode, "tail": (r.stdout + r.stderr)[-1500:], "files": files}


def _portable(env: dict[str, str], argv: list[str]) -> tuple[dict[str, str], list[str]]:
    """Java, Maven and the others from AAI's portable runtime, offline, as the agents' commands get them."""
    try:
        from ..harness.build_recovery import maven_argv
        from ..harness.portable_runtime import environment, resolve_command
        env2, paths = environment(env)
        return env2, resolve_command(maven_argv(list(argv)), env2, paths)
    except (ImportError, FileNotFoundError, ValueError, OSError):
        return env, list(argv)


def run_java_tests(work: Path, timeout: int = 1200) -> dict[str, Any]:
    """Run the Maven tests once (offline) and read the Surefire reports; the outcome per test file."""
    env, argv = _portable(_env(), ["mvn", "-q", "test"])
    try:
        r = proc.run(argv, cwd=work, timeout=timeout, env=env, limits=Limits.of({}))
    except subprocess.TimeoutExpired:
        return {"ran": False, "error": f"mvn test did not finish in {timeout} s", "files": {}}
    except OSError as e:
        return {"ran": False, "error": f"mvn could not run: {e}", "files": {}}
    files: dict[str, dict[str, int]] = {}
    for rep in sorted((work / "target/surefire-reports").glob("TEST-*.xml")):
        try:
            root = ET.parse(rep).getroot()
        except ET.ParseError:
            continue
        for tc in root.iter("testcase"):
            cls = (tc.get("classname") or "").split("$")[0]
            f = "src/test/java/" + cls.replace(".", "/") + ".java"
            st = files.setdefault(f, {"passed": 0, "failed": 0, "skipped": 0})
            if tc.find("failure") is not None or tc.find("error") is not None:
                st["failed"] += 1
            elif tc.find("skipped") is not None:
                st["skipped"] += 1
            else:
                st["passed"] += 1
    return {"ran": True, "exit_code": r.returncode, "tail": (r.stdout + r.stderr)[-1500:], "files": files}


def language_of(ws: Path) -> str:
    """The language of an application, from the build files in its workspace."""
    if any((ws / f).is_file() for f in ("pom.xml", "build.gradle", "build.gradle.kts")):
        return "java"
    if next(ws.glob("*.sln"), None) or next(ws.glob("*.csproj"), None) or next(ws.glob("*/*.csproj"), None):
        return "dotnet"
    if (ws / "composer.json").is_file() or (ws / "public/index.php").is_file() or next(ws.glob("*.php"), None):
        return "php"
    return "javascript" if (ws / "package.json").is_file() else "python"


def run_other_tests(work: Path, commands: list[list[str]], timeout: int = 1200) -> dict[str, Any]:
    """Run the build and test commands of a PHP, Node.js or .NET application. These tools have no common report, so
    the result is that of the whole suite: it counts for a test file only when every command succeeded, the tools said
    that tests ran, and the file holds tests. After a failure the files named in the output failed, or all of them."""
    out, code = "", 0
    if not commands:
        return {"ran": False, "error": "no build and test commands are set for this technology", "files": {}}
    for command in commands:
        if command[1:2] == ["install"] and command[0] in INSTALLED and (work / INSTALLED[command[0]]).is_dir():
            continue  # the packages came with the workspace; AAI downloads nothing here
        env, argv = _portable(_env(), command)
        try:
            r = proc.run(argv, cwd=work, timeout=timeout, env=env, limits=Limits.of({}))
        except subprocess.TimeoutExpired:
            return {"ran": False, "error": f"{' '.join(command)} did not finish in {timeout} s", "files": {}}
        except OSError as e:
            return {"ran": False, "error": f"{command[0]} could not run: {e}", "files": {}}
        out += re.sub(r"\x1b\[[0-9;]*m", "", r.stdout + r.stderr)
        code = r.returncode
        if code:
            break
    passed = max([int(m.group(1)) for x in PASSED_TESTS for m in x.finditer(out)] + [len(PASS_LINE.findall(out))])
    tests = [p for p in _test_files(work) if HAS_TEST.search(p.read_text(encoding="utf-8", errors="replace"))]
    named = {p for p in tests if p.name in out} or set(tests)
    files = {p.relative_to(work).as_posix(): {"passed": int(not code), "failed": int(code != 0 and p in named), "skipped": 0}
             for p in tests} if passed or code else {}
    return {"ran": True, "exit_code": code, "tail": out[-1500:], "files": files, "passed_tests": passed, "per_file": False}


def _copy_application(ws: Path, dest: Path) -> None:
    """A copy to test in, without what the tools make. ``bin`` and ``obj`` are build output only beside a .NET project;
    elsewhere they are source (Symfony's bin/console). Packages of Node.js are used in place: they are large."""
    def skip(folder: str, names: list[str]) -> set[str]:
        output = any(n.endswith((".csproj", ".fsproj", ".vbproj")) for n in names)
        return {n for n in names if n in COPY_SKIP and (output or n not in ("bin", "obj"))}
    shutil.copytree(ws, dest, ignore=skip)
    packages = ws / "node_modules"
    if packages.is_dir():
        try:
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(packages), str(dest / "node_modules"))  # needs no administrator
            else:
                (dest / "node_modules").symlink_to(packages, target_is_directory=True)
        except OSError:
            shutil.copytree(packages, dest / "node_modules")


def traceability(ws: Path, stories: list[dict[str, Any]], cases: list[dict[str, Any]], plan: list[dict[str, Any]],
                 claim_rows: list[dict[str, Any]], test_results: dict[str, Any] | None,
                 matrix_results: list[dict[str, Any]], rule_gaps: dict[str, str] | None = None
                 ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Requirement -> story -> acceptance criteria -> plan item -> code -> tests -> result, per story."""
    tests = {p.relative_to(ws).as_posix(): p.read_text(encoding="utf-8", errors="replace") for p in _test_files(ws)}
    claims = {r["item"]: r for r in claim_rows}
    cases_by_story: dict[str, list[str]] = {}
    for c in cases:
        if isinstance(c, dict):
            cases_by_story.setdefault(str(c.get("story_id")), []).append(str(c.get("id")))
    rows, findings = [], []
    for s in stories:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id"))
        items = [i for i in plan if isinstance(i, dict) and sid in [str(x) for x in i.get("stories") or []]]
        done = [i for i in items if i.get("status") == "done" and claims.get(str(i.get("id")), {}).get("ok")]
        code = sorted({f for i in done for f in i.get("files") or [] if isinstance(f, str)})
        ids = [sid] + cases_by_story.get(sid, [])
        pat = re.compile("|".join(re.escape(x) + r"(?![0-9])" for x in ids)) if ids else None
        tfiles = sorted({f for f, txt in tests.items() if pat and pat.search(txt)}
                        | {t for i in done for t in i.get("tests") or [] if isinstance(t, str) and t in tests})
        result = "not run"
        if test_results and test_results.get("ran") and tfiles:
            outcomes = [test_results["files"].get(f) for f in tfiles]
            if any(o and o["failed"] for o in outcomes):
                result = "failed"
            elif any(o and o["passed"] for o in outcomes):
                result = "passed"
            else:
                result = "no tests collected"
        access = [m for m in matrix_results if m.get("story_id") == sid]
        if any(not m["ok"] for m in access):
            result = "failed" if result != "not run" else "access rule failed"
        status = ("implemented" if done and code and tfiles and result == "passed" else
                  "partial" if items or code or tfiles else "not implemented")
        gap = (rule_gaps or {}).get(sid)
        if status == "implemented" and gap:
            status = "partial"  # fix v17: a stated business rule that no code checks is not implemented
        rows.append({"story": sid, "title": s.get("title"), "epic": s.get("epic"), "priority": s.get("priority"),
                     "acceptance_criteria": len(s.get("acceptance_criteria") or []), "test_cases": cases_by_story.get(sid, []),
                     "plan_items": [str(i.get("id")) for i in items], "done_items": [str(i.get("id")) for i in done],
                     "code": code, "tests": tfiles, "access_rules": len(access), "result": result, "status": status})
        if status != "implemented":
            why = ("no plan item covers it" if not items else "its plan items are not done with real files" if not done
                   else "no test refers to it or its test cases" if not tfiles else
                   gap if gap and result == "passed" else f"its tests {result}")
            later = bool(items) and all(i.get("status") == "later" for i in items)  # the application is there; a person decides about these points
            if later:
                why = "the generated application may not answer every point of it, and AAI left these points for a person"
            findings.append(_finding("trace", sid, f"Story {sid} ({s.get('title')}) is {status}: {why}.", story_id=sid, severity="major" if later else "blocker"))
    return findings, rows


# ---------------------------------------------------------------------------------------------- running the app
def _python() -> str:
    """The same 'python' the agents' run_command and verification use (from PATH), not AAI's own interpreter."""
    return shutil.which("python") or shutil.which("python3") or sys.executable

def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def start_cause(log: Path) -> str:
    """fix v26: why the application stopped, from its own log, for the row, the report and the fix cycle. Found on
    the intranet PC: the row said only "exited with code 1", and three fix cycles could not see the cause
    ("Cannot load driver class: org.h2.Driver") that was in docs/aai/evidence/server.log."""
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    found = []
    m = re.search(r"APPLICATION FAILED TO START\s*\*+\s*(.*?)(?:\n\s*\n\s*\n|\Z)", text, re.S)
    if m:
        found.append(re.sub(r"\s+", " ", m.group(1)).strip()[:500])
    causes = re.findall(r"^Caused by: ([^\n]+)", text, re.M)
    if causes:
        found.append("Cause: " + causes[-1].strip()[:400])
    if not found:
        errs = re.findall(r"^(?:.*\bERROR\b.*|Error: .*|Exception in thread .*)$", text, re.M)
        if errs:
            found.append(errs[-1].strip()[:400])
    if not found:
        tail = [ln for ln in text.splitlines() if ln.strip()][-3:]
        if tail:
            found.append(" | ".join(t.strip() for t in tail)[:400])
    return (". " + " ".join(found) + f" (full log: {EVIDENCE_DIR}/server.log)") if found else ""


def build_commands(cfg: dict[str, Any]) -> list[list[str]]:
    """"build" of run.json: one command, or a list of commands that run one after the other."""
    build = cfg.get("build") or []
    return [[str(w) for w in c] for c in build] if build and isinstance(build[0], list) else [[str(w) for w in build]] if build else []


def run_environment(cfg: dict[str, Any], port: int, data: Path) -> dict[str, str]:
    """"env" of run.json. {port} is the port and {data} a folder that outlives a new copy of the application."""
    out = {k: str(v).replace("{port}", str(port)).replace("{data}", data.as_posix()) for k, v in (cfg.get("env") or {}).items()}
    if any("{data}" in str(v) for v in (cfg.get("env") or {}).values()):
        data.mkdir(parents=True, exist_ok=True)
        if out.get("DB_CONNECTION") == "sqlite" and out.get("DB_DATABASE"):
            Path(out["DB_DATABASE"]).touch()
    return out


class RunningApp:
    def __init__(self, ws: Path, cfg: dict[str, Any], log: Path) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="aai-verify-"))
        self.work = self.tmp / "app"
        _copy_application(ws, self.work)
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.cfg = cfg
        self.log = log
        self.proc: subprocess.Popen[bytes] | None = None

    def start(self, wait: float = 60.0) -> str | None:
        cmd = [str(c).replace("{port}", str(self.port)) for c in self.cfg.get("start") or []]
        if not cmd:
            return "docs/aai/run.json has no 'start' command"
        if cmd[0] in ("python", "python3"):
            cmd[0] = _python()
        env = _env()
        env.update({"PORT": str(self.port), **run_environment(self.cfg, self.port, self.tmp / "data")})
        env, cmd = _portable(env, cmd)
        self.log.parent.mkdir(parents=True, exist_ok=True)
        for build in build_commands(self.cfg):
            # Java (fix v14): build the jar first, then start it with java, which stop() can end (on Windows,
            # ending mvn.cmd spring-boot:run would leave the server running).
            env_b, argv = _portable(env, build)
            try:
                b = proc.run(argv, cwd=self.work, env=env_b, timeout=1200, limits=Limits.of({}))
            except (OSError, subprocess.TimeoutExpired) as e:
                return f"The build ({' '.join(build[:3])}) could not run: {e}"
            if b.returncode != 0:
                return f"The build ({' '.join(build)}) failed: " + (b.stdout + b.stderr)[-600:]
        out = self.log.open("wb")
        try:
            self.proc = subprocess.Popen(cmd, cwd=self.work, stdout=out, stderr=subprocess.STDOUT, env=env,
                                         stdin=subprocess.DEVNULL, start_new_session=os.name != "nt")
        except OSError as e:
            return f"Could not start {cmd[0]}: {e}"
        import httpx

        deadline = time.time() + wait
        while time.time() < deadline:
            if self.proc.poll() is not None:
                out.flush()
                return (f"The application exited with code {self.proc.returncode} while starting"
                        + start_cause(self.log))
            try:
                httpx.get(self.base + str(self.cfg.get("health") or "/"), timeout=3)
                return None
            except httpx.HTTPError:
                time.sleep(0.5)
        return (f"The application did not answer on {self.cfg.get('health') or '/'} within {int(wait)} s"
                + start_cause(self.log))

    def server_errors(self) -> list[str]:
        try:
            text = self.log.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        blocks = re.findall(r"Traceback \(most recent call last\):.*?\n(\S[^\n]*)", text, re.S)
        blocks += re.findall(r"^(?:Exception|SEVERE|ERROR|PHP Fatal error)[^\n]*", text, re.M)
        return list(dict.fromkeys(b.strip()[:300] for b in blocks))

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            proc.kill_tree(self.proc)  # "npm start" and "dotnet run" start the server as a second program
        shutil.rmtree(self.tmp, ignore_errors=True)


def _login(client: Any, base: str, cfg: dict[str, Any], user: dict[str, Any], password: str | None = None) -> tuple[bool, str, dict[str, str]]:
    """Sign in; returns (accepted, detail, extra headers). Cookies stay in the client."""
    lg = cfg.get("login") or {}
    path = lg.get("path") or "/login"
    uf, pf = lg.get("username_field", "username"), lg.get("password_field", "password")
    data = {uf: user.get("username"), pf: user.get("password") if password is None else password}
    before = set(client.cookies.keys())
    if lg.get("form"):
        r = client.post(base + path, data=data, follow_redirects=False, timeout=20)
    else:
        r = client.post(base + path, json=data, follow_redirects=False, timeout=20)
    token = None
    try:
        body = r.json()
        token = body.get(lg.get("token_field", "access_token")) if isinstance(body, dict) else None
    except ValueError:
        pass
    new_cookie = bool(set(client.cookies.keys()) - before) or "set-cookie" in r.headers
    accepted = r.status_code < 400 and bool(token or new_cookie)
    if lg.get("form") and r.status_code in (302, 303) and "login" in r.headers.get("location", "").lower():
        accepted = False  # sent back to the sign-in page
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return accepted, f"HTTP {r.status_code}" + (", token" if token else "") + (", session cookie" if new_cookie else ""), headers


def _crawl(client: Any, base: str, start: list[str], headers: dict[str, str], limit: int = 60) -> dict[str, dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    queue = list(dict.fromkeys(start))
    while queue and len(seen) < limit:
        path = queue.pop(0)
        if path in seen:
            continue
        r = None
        for attempt in range(2):  # a dropped keep-alive connection after an error page is retried once
            try:
                r = client.get(base + path, headers=headers, follow_redirects=True, timeout=20)
                break
            except Exception as e:  # noqa: BLE001 - every failure is evidence
                err = str(e)[:200]
                time.sleep(0.5)
        if r is None:
            seen[path] = {"status": 0, "error": err, "html": False, "help_ids": []}
            continue
        html = "html" in r.headers.get("content-type", "")
        entry = {"status": r.status_code, "html": html, "help_ids": [], "final": str(r.url).replace(base, "")}
        if html:
            lp = _Links()
            try:
                lp.feed(r.text)
            except Exception:  # noqa: BLE001
                pass
            entry["help_ids"] = lp.help_ids
            for href in lp.links:
                u = urlparse(urljoin(base + path, href))
                if u.netloc == urlparse(base).netloc and u.path and not re.search(r"(logout|signout|delete)", u.path, re.I):
                    if not re.search(r"\.(css|js|png|jpe?g|svg|ico|pdf|zip)$", u.path, re.I):
                        queue.append(u.path)
        elif r.status_code >= 500:
            entry["body"] = r.text[:300]
        seen[path] = entry
    return seen


BROWSER_JS = r"""
const { chromium } = require('playwright');
const cfg = JSON.parse(require('fs').readFileSync(process.argv[2], 'utf8'));
(async () => {
  let browser;
  for (const opts of [{}, { channel: 'msedge' }, { channel: 'chrome' }]) {
    try { browser = await chromium.launch(opts); break; } catch (e) { if (opts.channel === 'chrome') throw e; }
  }
  const context = await browser.newContext({ extraHTTPHeaders: cfg.headers || {} });
  if (cfg.cookies && cfg.cookies.length) await context.addCookies(cfg.cookies);
  const out = [];
  for (const p of cfg.pages) {
    const page = await context.newPage();
    const r = { path: p, console: [], errors: [], failed: [] };
    page.on('console', m => { if (m.type() === 'error') { const u = (m.location() || {}).url || '';
      const t = m.text().slice(0, 300); r.console.push(u && t.startsWith('Failed to load resource') ? t + ' (' + u.slice(0, 200) + ')' : t); } });
    page.on('pageerror', e => r.errors.push(String(e).slice(0, 300)));
    page.on('response', resp => { if (resp.status() >= 400) r.failed.push(resp.status() + ' ' + resp.url().slice(0, 200)); });
    try {
      const resp = await page.goto(cfg.base + p, { waitUntil: 'networkidle', timeout: 20000 });
      r.status = resp ? resp.status() : 0;
      r.title = await page.title();
      r.help_ids = await page.$$eval('[data-help-id]', es => es.map(e => e.getAttribute('data-help-id')));
      r.forms = await page.$$eval('form', es => es.length);
      r.selects = await page.$$eval('select', es => es.map(s => ({ id: s.id || s.name, options: s.options.length })));
      r.built = await page.evaluate(() => document.body && document.body.getAttribute('data-aai-built'));
      r.parts = await page.evaluate(() => Array.from(document.querySelectorAll('[data-testid]')).map((e) => e.getAttribute('data-testid')));
      r.text = await page.evaluate(() => document.body ? document.body.innerText.slice(0, 20000) : '');
      r.selftest = await page.evaluate(async () => window.aaiSelfTest ? await window.aaiSelfTest() : null);
      if (cfg.shots) { r.screenshot = cfg.shots + '/' + (p.replace(/[^a-z0-9]+/gi, '_') || 'root') + '.png';
        await page.screenshot({ path: r.screenshot, fullPage: true }); }
    } catch (e) { r.status = 0; r.errors.push(String(e).slice(0, 300)); }
    out.push(r); await page.close();
  }
  await browser.close();
  console.log(JSON.stringify(out));
})().catch(e => { console.error(String(e)); process.exit(2); });
"""


def _console(text: str, url: str | None) -> str:
    """A console error; for a failed resource, with its URL (the message itself does not name it)."""
    text = text[:300]
    return f"{text} ({url[:200]})" if url and text.startswith("Failed to load resource") else text


# UTF-8 text decoded as Windows-1252 or Latin-1 (found on the intranet PC: the Arabic mock-ups' text): a lead byte
# such as Ø, Ù, Ã or Â followed by a continuation byte, twice or more in a row.
MOJIBAKE = re.compile("(?:[\u00c2\u00c3\u00d8\u00d9][\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e"
                      "\u0192\u02c6\u02dc\u2013\u2014\u2018-\u201e\u2020-\u2022\u2026\u2030\u2039\u203a"
                      "\u20ac\u2122]){2,}")


def _favicon(failed: str) -> bool:
    """'404 http://127.0.0.1:5000/favicon.ico' -> True."""
    return failed.split("?")[0].rstrip("/").endswith("/favicon.ico")


EDGE_PATHS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"]


def _launch(chromium: Any) -> tuple[Any, str]:
    """Playwright's own Chromium first, then a browser already on the PC. Found on the intranet PC: Playwright for
    Python was installed without its Chromium download (no internet), but Windows always has Microsoft Edge."""
    errors = []
    for label, kw in ([("AAI_BROWSER", {"executable_path": os.environ["AAI_BROWSER"]})] if os.environ.get("AAI_BROWSER") else []) + \
            [("Playwright Chromium", {}), ("Microsoft Edge", {"channel": "msedge"}), ("Google Chrome", {"channel": "chrome"})] + \
            [(path, {"executable_path": path}) for path in EDGE_PATHS if Path(path).is_file()]:
        try:
            return chromium.launch(headless=True, **kw), label
        except Exception as e:  # noqa: BLE001 - try the next browser
            errors.append(f"{label}: {str(e).splitlines()[0][:120]}")
    raise RuntimeError("no browser could be started (" + "; ".join(errors) + ")")


def browser_check(base: str, pages: list[str], headers: dict[str, str], cookies: list[dict[str, Any]],
                  shots: Path) -> tuple[list[dict[str, Any]] | None, str]:
    """Open every page in a real browser. Python Playwright first, then Node Playwright; (None, reason) if neither."""
    shots.mkdir(parents=True, exist_ok=True)
    try:
        from playwright.sync_api import sync_playwright  # type: ignore

        out = []
        with sync_playwright() as pw:
            b, used = _launch(pw.chromium)
            ctx = b.new_context(extra_http_headers=headers)
            if cookies:
                ctx.add_cookies(cookies)
            for p in pages:
                page = ctx.new_page()
                r: dict[str, Any] = {"path": p, "console": [], "errors": [], "failed": []}
                page.on("console", lambda m, r=r: r["console"].append(_console(m.text, (m.location or {}).get("url"))) if m.type == "error" else None)
                page.on("pageerror", lambda e, r=r: r["errors"].append(str(e)[:300]))
                page.on("response", lambda x, r=r: r["failed"].append(f"{x.status} {x.url[:200]}") if x.status >= 400 else None)
                try:
                    resp = page.goto(base + p, wait_until="networkidle", timeout=20000)
                    r["status"] = resp.status if resp else 0
                    r["title"] = page.title()
                    r["help_ids"] = page.eval_on_selector_all("[data-help-id]", "es => es.map(e => e.getAttribute('data-help-id'))")
                    r["forms"] = page.eval_on_selector_all("form", "es => es.length")
                    r["selects"] = page.eval_on_selector_all("select", "es => es.map(s => ({id: s.id || s.name, options: s.options.length}))")
                    r["built"] = page.evaluate("() => document.body && document.body.getAttribute('data-aai-built')")
                    r["parts"] = page.evaluate("() => Array.from(document.querySelectorAll('[data-testid]'))"
                                               ".map((e) => e.getAttribute('data-testid'))")
                    r["text"] = page.evaluate("() => document.body ? document.body.innerText.slice(0, 20000) : ''")
                    # fix v19: a screen's form must really save; AAI's screens carry a self-test (java_ui.py)
                    r["selftest"] = page.evaluate("async () => window.aaiSelfTest ? await window.aaiSelfTest() : null")
                    r["screenshot"] = str(shots / ((re.sub(r"[^a-z0-9]+", "_", p, flags=re.I) or "root") + ".png"))
                    page.screenshot(path=r["screenshot"], full_page=True)
                except Exception as e:  # noqa: BLE001
                    r["status"] = 0
                    r["errors"].append(str(e)[:300])
                out.append(r)
                page.close()
            b.close()
        return out, f"Python Playwright ({used})"
    except ImportError:
        py_reason = "Playwright for Python is not installed"
    except Exception as e:  # noqa: BLE001 - e.g. its browser is missing: try Node's
        py_reason = f"Python Playwright failed: {str(e).splitlines()[0][:400]}"
    if not shutil.which("node"):
        return None, py_reason + "; no Node.js either: pages were not opened in a browser"
    with tempfile.TemporaryDirectory() as td:
        script, conf = Path(td) / "check.js", Path(td) / "cfg.json"
        script.write_text(BROWSER_JS, encoding="utf-8")
        conf.write_text(json.dumps({"base": base, "pages": pages, "headers": headers, "cookies": cookies,
                                    "shots": str(shots)}), encoding="utf-8")
        try:
            r = subprocess.run(["node", str(script), str(conf)], capture_output=True, text=True, timeout=60 + 25 * len(pages))
        except subprocess.TimeoutExpired:
            return None, "The browser check timed out"
        if r.returncode != 0:
            return None, py_reason + "; Node Playwright is not usable: " + (r.stderr or r.stdout)[-300:]
        try:
            return json.loads(r.stdout.strip().splitlines()[-1]), "Node Playwright"
        except (ValueError, IndexError):
            return None, "The browser check returned no result"


def check_access(client_factory: Any, base: str, cfg: dict[str, Any], matrix: list[dict[str, Any]],
                 sessions: dict[str, dict[str, str]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Positive and negative authorisation tests for every rule of the access matrix."""
    findings, results = [], []
    roles = sorted(sessions)
    for rule in matrix:
        if not isinstance(rule, dict) or not rule.get("path"):
            continue
        method = str(rule.get("method") or "GET").upper()
        path = _fill_path(str(rule["path"]), rule.get("params"))
        allowed = {str(r) for r in rule.get("roles") or []}
        body = rule.get("body")
        checks = []
        for who in ["(anonymous)"] + roles:
            client = client_factory()
            headers = {}
            if who != "(anonymous)":
                user = next(u for u in cfg.get("users") or [] if u.get("role") == who)
                ok, _, headers = _login(client, base, cfg, user)
                if not ok:
                    continue
            try:
                r = client.request(method, base + path, headers=headers, follow_redirects=False, timeout=20,
                                   **({"json": body} if body is not None and method in WRITE_METHODS else {}))
                code = r.status_code
            except Exception:  # noqa: BLE001
                code, r = 0, None
            to_login = code in (302, 303, 307) and r is not None and "login" in r.headers.get("location", "").lower()
            denied = code in DENIED or to_login
            expect_allowed = who in allowed or "*" in allowed
            if "*" in allowed:
                ok = 0 < code < 500  # public endpoint (sign-in): reachable; it may still refuse bad input
            else:
                ok = (not denied and 0 < code < 500) if expect_allowed else denied
            checks.append({"who": who, "status": code, "expected": "allowed" if expect_allowed else "denied", "ok": ok})
            client.close()
        res = {"id": rule.get("id"), "method": method, "path": rule["path"], "roles": sorted(allowed),
               "story_id": rule.get("story_id"), "checks": checks, "ok": all(c["ok"] for c in checks) and bool(checks)}
        results.append(res)
        for c in checks:
            if not c["ok"]:
                sev = "blocker"
                findings.append(_finding("access", f"{method} {rule['path']}:{c['who']}",
                                         f"{method} {path} as {c['who']}: HTTP {c['status']}, expected"
                                         f" {c['expected']} (rule {rule.get('id') or ''}, roles {sorted(allowed)})."
                                         + (" HTTP 422 means the request was rejected as invalid before any"
                                            " permission check: give the rule a valid 'body', and check the"
                                            " permission first." if c["status"] == 422 else ""),
                                         severity=sev, story_id=rule.get("story_id")))
    return findings, results


def _openapi_ops(client: Any, base: str, headers: dict[str, str]) -> list[tuple[str, str]] | None:
    for path in ("/openapi.json", "/v3/api-docs", "/swagger/v1/swagger.json"):
        try:
            r = client.get(base + path, headers=headers, timeout=10)
            if r.status_code == 200 and "paths" in r.json():
                return [(m.upper(), p) for p, ops in r.json()["paths"].items() for m in ops
                        if m.upper() in WRITE_METHODS | {"GET"}]
        except Exception:  # noqa: BLE001
            continue
    return None


def _matches(rule_path: str, path: str) -> bool:
    rx = "^" + re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(rule_path.rstrip("/"))) + "/?$"
    return bool(re.match(rx, path.rstrip("/") or "/")) or bool(re.match(
        "^" + re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(path.rstrip("/"))) + "/?$", rule_path.rstrip("/") or "/"))


# ---------------------------------------------------------------------------------------------- the gate
class _Deployed:
    """The application already running on the test server (fix v18): checked where it is, never started or stopped."""

    def __init__(self, base: str) -> None:
        self.base, self.port = base.rstrip("/"), None

    def start(self, wait: float = 60.0) -> str | None:
        import httpx
        try:
            httpx.get(self.base + "/", timeout=15, trust_env=False)
            return None
        except httpx.HTTPError as e:
            return f"The test server at {self.base} does not answer: {e}"

    def server_errors(self) -> list[str]:
        return []

    def stop(self) -> None:
        pass


def run_gate(ws: Path, *, language: str = "python", previous: dict[str, Any] | None = None, browser: bool = True,
             start_wait: float = 60.0, base_url: str | None = None,
             commands: list[list[str]] | None = None) -> dict[str, Any]:
    """Collect the evidence and decide. Writes docs/aai/evidence/EVIDENCE.json and VERIFICATION_REPORT.md. With
    base_url, the deployed application there is checked instead of a copy AAI starts, and the files go to
    docs/aai/evidence/test_server/. ``commands`` are the project's build and test commands (PHP, Node.js, .NET)."""
    from . import generated
    if generated.applies(ws):
        return generated.run_gate(ws, previous=previous, browser_checks=browser, base_url=base_url)
    t0 = time.time()
    ws = ws.resolve()
    if language in ("java", "dotnet"):
        start_wait = max(start_wait, 180.0)  # a Spring Boot jar on an office PC can take a minute to start
    out_dir = ws / EVIDENCE_DIR / ("test_server" if base_url else "")
    out_dir.mkdir(parents=True, exist_ok=True)
    stories = _load_json(ws / STORIES, [])
    cases = _load_json(ws / TEST_CASES, [])
    plan = _load_json(ws / PLAN, [])
    plan = plan if isinstance(plan, list) else []
    cfg = _load_json(ws / RUN_CONFIG, None)
    matrix = _load_json(ws / ACCESS_MATRIX, None)
    screens = sorted(p.stem for p in (ws / MOCKUPS).glob("*.html") if not p.stem.endswith("-ar")) \
        if (ws / MOCKUPS).is_dir() else []
    findings: list[dict[str, Any]] = []
    ev: dict[str, Any] = {"started": time.strftime("%Y-%m-%dT%H:%M:%S"), "language": language}

    claim_findings, claim_rows = check_claims(ws, plan)
    findings += claim_findings
    ev["claims"] = claim_rows

    test_results = None
    if language:
        # Every language. Found on the intranet PC (Java, fix v14) and in the platform audit (PHP, Node.js, .NET): when
        # the tests of a language are not run, every story stays "partial: its tests not run" and nothing can pass.
        with tempfile.TemporaryDirectory(prefix="aai-tests-") as td:
            work = Path(td) / "w"
            _copy_application(ws, work)
            test_results = (run_python_tests(work) if language == "python" else run_java_tests(work) if language == "java"
                            else run_other_tests(work, commands if commands is not None else COMMANDS.get(language, [])))
        ev["tests"] = test_results
        if test_results.get("ran") and test_results.get("exit_code") not in (0, None):
            findings.append(_finding("tests", "suite", "The test suite fails: " + test_results.get("tail", "")[-400:]))
        if not test_results.get("files"):
            findings.append(_finding("tests", "none", "No tests were collected."
                                     + (f" ({test_results['error']})" if test_results.get("error") else "")))

    # --- the running application
    pages: dict[str, dict[str, Any]] = {}
    matrix_results: list[dict[str, Any]] = []
    browser_rows: list[dict[str, Any]] | None = None
    if not isinstance(cfg, dict) or not cfg.get("start"):
        findings.append(_finding("run", "config", f"{RUN_CONFIG} is missing or has no 'start' command, so the"
                                 " application cannot be started and checked."))
    else:
        import httpx

        app = _Deployed(base_url) if base_url else RunningApp(ws, cfg, out_dir / "server.log")
        try:
            err = app.start(start_wait)
            ev["app"] = {"started": err is None, "error": err, "port": app.port}
            if err:
                findings.append(_finding("run", "start", "The application does not start: " + err))
            else:
                sessions: dict[str, dict[str, str]] = {}
                logins = []
                for user in cfg.get("users") or []:
                    with httpx.Client() as c:
                        ok, detail, headers = _login(c, app.base, cfg, user)
                        logins.append({"role": user.get("role"), "username": user.get("username"), "accepted": ok,
                                       "detail": detail})
                        if ok:
                            sessions[str(user.get("role"))] = headers
                        else:
                            findings.append(_finding("auth", f"login:{user.get('role')}", f"Sign-in as test account"
                                                     f" {user.get('username')} ({user.get('role')}) is refused: {detail}."))
                    with httpx.Client() as c:
                        bad, detail, _ = _login(c, app.base, cfg, user, password=str(user.get("password")) + "-wrong")
                        logins.append({"role": user.get("role"), "username": user.get("username"),
                                       "wrong_password_accepted": bad, "detail": detail})
                        if bad:
                            findings.append(_finding("auth", f"wrongpw:{user.get('role')}", f"Sign-in as"
                                                     f" {user.get('username')} with a WRONG password is accepted ({detail})."))
                if not cfg.get("users"):
                    findings.append(_finding("auth", "nousers", f"{RUN_CONFIG} lists no test accounts ('users'), so"
                                             " sign-in and permissions cannot be verified."))
                ev["logins"] = logins
                main_role = next((r for r in ("admin", "administrator") if r in sessions), next(iter(sessions), None))
                main_headers = sessions.get(main_role, {}) if main_role else {}
                with httpx.Client() as c:
                    if main_role:
                        _login(c, app.base, cfg, next(u for u in cfg["users"] if str(u.get("role")) == main_role))
                    cookies_for_browser = [{"name": k, "value": v, "url": app.base} for k, v in c.cookies.items()]
                    ops = _openapi_ops(c, app.base, main_headers)
                    start = ["/"] + [str(p) for p in cfg.get("pages") or []] + [
                        p for m, p in (ops or []) if m == "GET" and "{" not in p and not p.startswith(("/openapi", "/docs", "/redoc"))]
                    pages = _crawl(c, app.base, start, main_headers)
                ev["pages_as"] = main_role
                for path, pg in pages.items():
                    if pg["status"] >= 500 or pg["status"] == 0:
                        findings.append(_finding("page", path, f"GET {path} answers HTTP {pg['status']}"
                                                 + (f": {pg.get('body') or pg.get('error') or ''}"[:300])))
                html_pages = [p for p, pg in pages.items() if pg.get("html") and 0 < pg["status"] < 500]
                if browser and html_pages:
                    browser_rows, how = browser_check(app.base, html_pages, main_headers, cookies_for_browser,
                                                      out_dir / "screenshots")
                    ev["browser"] = {"engine": how, "pages": browser_rows}
                    if browser_rows is None:
                        findings.append(_finding("browser", "unavailable", f"Pages were not opened in a browser: {how}."))
                    for r in browser_rows or []:
                        failed = r.get("failed") or []
                        # A browser asks for /favicon.ico by itself (Edge does; Playwright's headless shell does
                        # not): its 404 is not an error of the application. Found on the intranet PC with fix v15.
                        real = [f for f in failed if not _favicon(f)]
                        st0 = r.get("selftest") if isinstance(r.get("selftest"), dict) else {}
                        if 400 <= int(st0.get("status") or 0) < 500 and st0.get("path"):
                            # fix v27: the refusal of AAI's own form test is judged by the form check below (a
                            # business rule may refuse it correctly), not counted again as a page error
                            api = str(st0["path"]).rstrip("/")
                            own = re.compile(r"\b4\d\d\b.*" + re.escape(api) + r"/?\)?$")
                            real = [f for f in real if not own.search(f)]
                            failed = [f for f in failed if not own.search(f)]
                            r = {**r, "console": [c for c in r.get("console") or []
                                                  if not ("Failed to load resource" in c and own.search(c))]}
                        console = [c for c in r.get("console") or [] if not ("Failed to load resource" in c and (
                            _favicon(c.rstrip(")")) or (failed and not real)))]
                        bad = r.get("errors") or console or [f for f in real if f.startswith("5")]
                        if bad or not (0 < (r.get("status") or 0) < 500):
                            where = f" Failed requests: {'; '.join(real)[:300]}." if real else ""
                            findings.append(_finding("browser", r["path"], f"In the browser, {r['path']} (HTTP"
                                                     f" {r.get('status')}) shows errors: {'; '.join(map(str, bad))[:400]}"
                                                     + where))
                forms = []
                for r in browser_rows or []:
                    if MOJIBAKE.search(r.get("text") or ""):
                        findings.append(_finding("browser", f"garbled:{r['path']}", f"{r['path']} shows garbled text"
                                                 f" (\"{MOJIBAKE.search(r['text']).group(0)}\"): UTF-8 text read with another"
                                                 " encoding. Declare <meta charset=\"utf-8\"> and serve UTF-8."))
                    if r.get("built") == "false":
                        findings.append(_finding("screen", f"notbuilt:{r['path']}", f"{r['path']} is marked 'Not built"
                                                 " yet': no plan item implements this approved screen.", severity="major"))
                    elif r.get("built") == "true" and isinstance(r.get("parts"), list):
                        # fix v28: a built screen shows the parts of its approved design (search, filter, table, ...)
                        from ..harness.java_ui import design_gaps
                        sid = str(r["path"]).rsplit("/", 1)[-1].removesuffix(".html")
                        missing = design_gaps(ws, sid, r["parts"])
                        if missing:
                            findings.append(_finding("design", f"parts:{r['path']}", f"{r['path']} does not follow its"
                                                     f" approved design (docs/aai/mockups/{sid}.html): the design has"
                                                     f" {', '.join(missing)}, the built screen does not.",
                                                     severity="major"))
                    st = r.get("selftest")
                    if isinstance(st, dict):
                        st = {**st, "page": r["path"], "confirmed": None}
                        if st.get("ok") and st.get("checkable") and main_role:
                            with httpx.Client() as c2:
                                _login(c2, app.base, cfg, next(u for u in cfg["users"] if str(u.get("role")) == main_role))
                                try:
                                    got = c2.get(app.base + str(st.get("path")), headers=main_headers, timeout=20)
                                    st["confirmed"] = got.status_code == 200 and str(st.get("marker")) in got.text
                                except httpx.HTTPError:
                                    st["confirmed"] = False
                        forms.append(st)
                        # fix v29: on an approval screen the self-test approves the saved record through the page
                        dec = st.get("decision")
                        if isinstance(dec, dict) and not dec.get("ok"):
                            findings.append(_finding("approval", r["path"], f"Approve on {r['path']} does not work for"
                                                     f" the saved record: HTTP {dec.get('http')}, its status is"
                                                     f" {dec.get('status') or 'unknown'}"
                                                     + (f" ({str(dec['problems'])[:200]})" if dec.get("problems") else "")
                                                     + "."))
                        appr = st.get("approval")
                        if isinstance(appr, dict) and int(appr.get("status") or 0) not in (200, 201):
                            findings.append(_finding("approval", f"seed:{r['path']}", f"Before saving on {r['path']},"
                                                     f" AAI could not give the record the approval it needs (step"
                                                     f" '{appr.get('step')}': HTTP {appr.get('status')}"
                                                     + (f", {str(appr['problems'])[:200]}" if appr.get("problems") else "")
                                                     + ").", severity="major"))
                        if st.get("ok") and st.get("confirmed") is not False:
                            continue
                        if st.get("ok"):
                            findings.append(_finding("form", r["path"], f"The form on {r['path']} said the record was"
                                                     f" saved, but {st.get('path')} does not return it."))
                        elif st.get("status") == 400 and st.get("problems") and st.get("needs_status"):
                            findings.append(_finding("form", r["path"], f"No user can save a record through"
                                                     f" {r['path']}: the record the service's own tests call valid needs"
                                                     f" status {st['needs_status']}, which the form cannot set, and the"
                                                     f" form's record was refused ({st['problems'][:200]}). A new record"
                                                     " starts as DRAFT: the rule must accept a new record, or the"
                                                     " approval must happen on its own screen first."))
                        elif st.get("status") == 400 and st.get("problems") and st.get("sample"):
                            # fix v27: filled as the service's tests fill a valid record, it was still refused
                            findings.append(_finding("form", r["path"], f"The form on {r['path']} refused a record that"
                                                     f" the service's own tests call valid (filled the same way):"
                                                     f" {st['problems'][:200]}. A user cannot save such a record through"
                                                     " this screen."))
                        elif st.get("status") == 400 and st.get("problems"):
                            findings.append(_finding("form", r["path"], f"The form on {r['path']} refused AAI's sample"
                                                     f" record: {st['problems'][:200]}. AAI could not tell which values"
                                                     " the business rules accept, so this is reported, not blocking;"
                                                     " check that a valid record can be saved through this screen.",
                                                     severity="major"))
                        else:
                            findings.append(_finding("form", r["path"], f"The form on {r['path']} does not save: HTTP"
                                                     f" {st.get('status')}" + (f" ({st['problems'][:200]})" if st.get("problems")
                                                                               else "") + (", the record is not in the list"
                                                                                           if st.get("status") in (200, 201) else "") + "."))
                ev["forms"] = forms
                # fix v29: one language at a time; a name with no Arabic form shows English in the Arabic page
                try:
                    from ..harness import java_app as _ja
                    from ..harness.java_ui import language_gaps
                    gaps = language_gaps(ws) if _ja.applies(ws) else {}
                except Exception:  # noqa: BLE001 - a report, never a crash of the gate
                    gaps = {}
                for sid, names in gaps.items():
                    where = "/" if sid == "home" else f"/screens/{sid}.html"
                    findings.append(_finding("language", where, f"In Arabic, {where} shows English: "
                                             f"{', '.join(names[:12])}. AAI has no Arabic name for "
                                             + ("it" if len(names) == 1 else "them") + ": add each as \"English\":"
                                             " \"Arabic\" under \"terms\" in docs/aai/translations.json (the app name as"
                                             " \"app\": {\"en\": ..., \"ar\": ...}).", severity="major"))
                ev["languages"] = {"missing_arabic": gaps}
                found_ids = {h for pg in pages.values() for h in pg.get("help_ids", [])}
                found_ids |= {h for r in browser_rows or [] for h in r.get("help_ids") or []}
                ev["screens"] = {s: s in found_ids for s in screens}
                for s in screens:
                    if s not in found_ids:
                        findings.append(_finding("screen", s, f"Approved screen '{s}' was not found in the running"
                                                 f" application (no reachable page with data-help-id=\"{s}\")."))
                # --- authorisation
                if not isinstance(matrix, list) or not matrix:
                    findings.append(_finding("access", "matrix", f"{ACCESS_MATRIX} is missing or empty: every"
                                             " endpoint needs a rule {method, path, roles, story_id}."))
                else:
                    findings_a, matrix_results = check_access(httpx.Client, app.base, cfg, matrix, sessions)
                    findings += findings_a
                    if ops is not None:
                        for m, p in ops:
                            if m in WRITE_METHODS and not any(str(r.get("method", "GET")).upper() == m and
                                                              _matches(str(r.get("path")), p) for r in matrix if isinstance(r, dict)):
                                findings.append(_finding("access", f"norule:{m} {p}", f"{m} {p} has no rule in"
                                                         f" {ACCESS_MATRIX}, so nobody verified who may call it."))
                ev["access"] = matrix_results
        finally:
            app.stop()
            ev["server_errors"] = app.server_errors()
            for e in ev["server_errors"][:10]:
                findings.append(_finding("server", e[:80], f"Server error in the log: {e}", severity="major"))

    # --- security foundation kit
    marker = KIT_MARKERS.get(language)
    if marker:
        used = any(marker in p.read_text(encoding="utf-8", errors="replace") for p in _source_files(ws)
                   if not TEST_FILE.match(p.name) and not p.relative_to(ws).as_posix().startswith(("aai_security/", "lib/AaiSecurity")))
        ev["security_kit"] = {"marker": marker, "used": used}
        from .. import kits as kits_mod
        changed = kits_mod.changed_files(ws, "python" if language == "python" else language)
        ev["security_kit"]["changed"] = changed
        if changed:
            findings.append(_finding("kit", "changed", "The reviewed security kit was changed: "
                                     + ", ".join(changed[:5]) + ". Restore it and adapt the application instead."))
        if not used:
            findings.append(_finding("kit", marker, f"The application does not use the security foundation kit"
                                     f" ({marker}): sign-in, passwords, sessions, roles and audit must come from it."))

    if language == "python":
        stubs = stub_endpoints(ws)
        ev["stub_endpoints"] = stubs
        for st in stubs:
            findings.append(_finding("stub", f"{st['file']}:{st['function']}", f"{st['method']} handler"
                                     f" {st['function']} in {st['file']} (line {st['line']}) only returns fixed values"
                                     " and calls nothing: it stores and checks nothing. Implement it for real."))

    rule_gaps: dict[str, str] = {}
    if language == "java":
        try:
            from ..harness import java_app, java_rules
            if java_app.applies(ws):
                rule_gaps = java_rules.gaps(ws)
        except Exception:  # noqa: BLE001 - the trace still runs without it
            rule_gaps = {}
    ev["rule_gaps"] = rule_gaps
    trace_findings, trace_rows = traceability(ws, stories if isinstance(stories, list) else [],
                                              cases if isinstance(cases, list) else [], plan, claim_rows,
                                              test_results, matrix_results, rule_gaps)
    findings += trace_findings
    ev["traceability"] = trace_rows
    total = len(trace_rows)
    impl = sum(1 for r in trace_rows if r["status"] == "implemented")
    ev["coverage"] = {"stories": total, "implemented": impl,
                      "partial": sum(1 for r in trace_rows if r["status"] == "partial"),
                      "not_implemented": sum(1 for r in trace_rows if r["status"] == "not implemented"),
                      "percent": round(100 * impl / total, 1) if total else 0.0}

    # --- compared with the previous run: reproduced defects that are gone, remaining ones, new ones
    now_keys = {f["key"] for f in findings}
    prev_keys = {f["key"] for f in (previous or {}).get("findings", [])}
    ev["comparison"] = {"resolved": sorted(prev_keys - now_keys), "remaining": sorted(prev_keys & now_keys),
                        "new": sorted(now_keys - prev_keys) if previous else []}
    ev["findings"] = findings
    blockers = [f for f in findings if f["severity"] == "blocker"]
    ev["verdict"] = "PASS" if not blockers else "FAIL"
    ev["seconds"] = round(time.time() - t0, 1)
    ev["base_url"] = base_url
    (out_dir / Path(EVIDENCE_JSON).name).write_text(json.dumps(ev, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / Path(REPORT_MD).name).write_text(report_markdown(ev), encoding="utf-8")
    return ev


def report_markdown(ev: dict[str, Any]) -> str:
    cov = ev.get("coverage", {})
    lines = ["# Verification report (evidence gate)", "",
             f"VERDICT: {ev['verdict']}  ", f"Run {ev.get('started')}, {ev.get('seconds')} s. Nothing in this report"
             " comes from a language model: every line is a check AAI ran.", "",
             f"Story coverage: {cov.get('implemented', 0)} of {cov.get('stories', 0)} implemented"
             f" ({cov.get('percent', 0)} %), {cov.get('partial', 0)} partial, {cov.get('not_implemented', 0)} not"
             " implemented.", ""]
    blockers = [f for f in ev["findings"] if f["severity"] == "blocker"]
    lines += [f"## Findings ({len(blockers)} blocking, {len(ev['findings']) - len(blockers)} other)", ""]
    for f in ev["findings"][:200]:
        lines.append(f"- **{f['severity']}** [{f['check']}] {f['message']}")
    if ev.get("results"):
        words = {"passed": "Passed", "failed": "FAILED", "blocked": "BLOCKED", "not_executed": "Not executed", "not_applicable": "Not applicable"}
        lines += ["", "## Checks", "", ", ".join(f"{words[k]}: {n}" for k, n in ev["summary"].items()) + ".", "", "| Area | Check | Result | Detail |", "|---|---|---|---|"]
        for r in ev["results"]:
            detail = " ".join(r["detail"].split())[:300].replace("|", "\\|")
            lines.append(f"| {r['area']} | {r['check']} | {words[r['result']]} | {detail} |")
    comp = ev.get("comparison", {})
    if comp.get("resolved") or comp.get("remaining") or comp.get("new"):
        lines += ["", "## Compared with the previous run", "",
                  f"- Reproduced before and now gone: {len(comp.get('resolved', []))}",
                  f"- Still failing: {len(comp.get('remaining', []))}",
                  f"- New (possible regressions): {len(comp.get('new', []))}"]
    if ev.get("logins"):
        lines += ["", "## Sign-in", "", "| Role | Account | Result |", "|---|---|---|"]
        for lg in ev["logins"]:
            res = ("accepted" if lg.get("accepted") else "REFUSED") if "accepted" in lg else (
                "wrong password ACCEPTED" if lg.get("wrong_password_accepted") else "wrong password refused")
            lines.append(f"| {lg.get('role')} | {lg.get('username')} | {res} ({lg.get('detail')}) |")
    if ev.get("access"):
        lines += ["", "## Authorisation (positive and negative)", "", "| Rule | Endpoint | Allowed | Checks | Result |",
                  "|---|---|---|---|---|"]
        for a in ev["access"]:
            checks = ", ".join(f"{c['who']} {c['status']}{'' if c['ok'] else ' ✗'}" for c in a["checks"])
            lines.append(f"| {a.get('id') or ''} | {a['method']} {a['path']} | {', '.join(a['roles'])} | {checks} |"
                         f" {'pass' if a['ok'] else 'FAIL'} |")
    if ev.get("browser", {}).get("pages") is not None or ev.get("browser"):
        lines += ["", f"## Pages opened in the browser ({ev.get('browser', {}).get('engine')})", "",
                  "| Page | HTTP | Errors | Screen id |", "|---|---|---|---|"]
        for r in ev.get("browser", {}).get("pages") or []:
            errs = len(r.get("errors") or []) + len(r.get("console") or [])
            lines.append(f"| {r['path']} | {r.get('status')} | {errs} | {', '.join(r.get('help_ids') or [])} |")
    if ev.get("screens"):
        lines += ["", "## Approved screens", ""] + [f"- {s}: {'found' if ok else 'NOT FOUND'}" for s, ok in ev["screens"].items()]
    if ev.get("traceability"):
        lines += ["", "## Traceability", "", "| Story | Items done | Code | Tests | Result | Status |",
                  "|---|---|---|---|---|---|"]
        for r in ev["traceability"]:
            lines.append(f"| {r['story']} {str(r.get('title') or '')[:40]} | {', '.join(r['done_items']) or '-'} |"
                         f" {len(r['code'])} files | {len(r['tests'])} files | {r['result']} | {r['status']} |")
    return "\n".join(lines) + "\n"


def fix_brief(ev: dict[str, Any], limit: int = 12) -> str:
    """The findings as a work list for the development agent (blocking first)."""
    fs = sorted(ev.get("findings", []), key=lambda f: (f["severity"] != "blocker", f["check"]))
    out = [f"- [{f['check']}] {f['message']}" for f in fs[:limit]]
    if len(fs) > limit:
        out.append(f"- ... and {len(fs) - limit} more in {REPORT_MD}")
    return "\n".join(out)


if __name__ == "__main__":  # python -m aai.quality.evidence <workspace> [language]
    res = run_gate(Path(sys.argv[1]), language=sys.argv[2] if len(sys.argv) > 2 else "python")
    print(res["verdict"], json.dumps(res["coverage"]), f"{len(res['findings'])} findings")
