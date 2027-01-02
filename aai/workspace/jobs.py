"""Compile, test, start and debug a project from the workspace.

Every job runs in a copy of the project (as the platform verification does), so it can run while an agent works and leaves
nothing behind. The commands come from the project's technology and docs/aai/run.json; they pass the same executable
allow-list, environment and offline rules as the agents' commands, and never a shell. The output is read while the job
runs. Jobs live in memory: they end with AAI.

Debugging with breakpoints: Python (``pydebug.py``), Java (``jdb``, part of every JDK), .NET (netcoredbg, ``dap.py``) and PHP
(Xdebug, ``dbgp.py``).
"""

from __future__ import annotations

import atexit
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .. import proc
from ..harness import diagnose
from ..harness.build_recovery import maven_argv
from ..harness.policy import Policy, PolicyError
from ..quality import evidence
from ..security.redaction import redact_text
from ..storage.db import now_iso
from . import debuggers
from .dap import NetCoreDbg
from .dbgp import Xdebug

KINDS = ("compile", "test", "start", "debug_app", "debug_test")
MAX_OUTPUT = 2_000_000
KEEP_ENDED = 5  # per project
LIMIT_SECONDS = {"compile": 1800, "test": 3600}  # the others run until they are stopped
IDLE_SECONDS = 4 * 3600  # an application or debugger nobody looks at
ANSI = re.compile(r"\x1b\[[0-9;]*m")
EVENT = re.compile("\x1e(.*?)\x1f", re.S)
MARKS = 200
TEST_ENDINGS = {"python": (".py",), "java": (".java",), "dotnet": (".cs", ".vb", ".fs"), "php": (".php",)}  # what the test command of the project can run alone
COPIED = {"node_modules", "vendor", "bin", "obj", "target", "out", ".git"}  # no project file of the person is in there


class JobError(ValueError):
    pass


def _npm_scripts(ws: Path) -> dict[str, str]:
    try:
        return dict(json.loads((ws / "package.json").read_text(encoding="utf-8")).get("scripts") or {})
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def _sources(ws: Path, ending: str) -> list[str]:
    return [p.relative_to(ws).as_posix() for p in evidence._source_files(ws) if p.suffix == ending][:400]


def project_of(ws: Path) -> tuple[str, str]:
    """The language and the folder of the application: '' for the project itself, or a folder in it such as ``backend``."""
    lang = evidence.language_of(ws)
    if lang != "python" or any(ws.glob("*.py")) or any((ws / f).is_file() for f in ("pyproject.toml", "requirements.txt", "setup.py")):
        return lang, ""
    for pattern in ("*", "*/*"):
        for language, marks in (("java", ("pom.xml", "build.gradle", "build.gradle.kts")), ("dotnet", ("*.sln", "*.csproj")), ("php", ("composer.json",))):
            found = sorted(p for m in marks for p in ws.glob(f"{pattern}/{m}") if not COPIED.intersection(p.relative_to(ws).parts))
            if found:
                folder = found[0].parent.relative_to(ws)
                # backend/Application and backend/Tests: the application is what holds both.
                return language, (folder.parent if language == "dotnet" and found[0].suffix == ".csproj" and len(folder.parts) > 1 else folder).as_posix()
    return lang, ""


def _in(base: str, name: str) -> str:
    return f"{base}/{name}" if base and base != "." else name


def _dotnet(ws: Path, base: str) -> list[str]:
    """What ``dotnet`` builds: the solution, or every project when there is none."""
    top = ws / base
    solutions = sorted(top.glob("*.sln"))
    found = solutions[:1] or sorted(p for p in top.rglob("*.csproj") if not COPIED.intersection(p.relative_to(ws).parts))[:30]
    return [p.relative_to(ws).as_posix() for p in found]


def _packages(ws: Path, base: str) -> list[list[str]]:
    """PHP packages come from Composer's store on this computer when the project does not hold them."""
    if (ws / base / "composer.json").is_file() and not (ws / base / "vendor/autoload.php").is_file():
        return [["composer", f"--working-dir={base or '.'}", "install", "--no-interaction", "--no-progress"]]
    return []


def compile_commands(ws: Path, only: list[str] | None = None) -> list[list[str]]:
    """``only``: these files changed; languages without a compiler check just them."""
    lang, base = project_of(ws)
    if lang == "java":
        if (ws / base / "pom.xml").is_file():
            return [["mvn", "-B", *(["-f", _in(base, "pom.xml")] if base else []), "test-compile"]]
        return [["gradle", *(["-p", base] if base else []), "testClasses"]]
    if lang == "dotnet":
        found = _dotnet(ws, base)
        return [["dotnet", "build", "--nologo", f] for f in found] if base or len(found) > 1 else [["dotnet", "build"]]

    def files(ending: str) -> list[str]:
        return _sources(ws, ending) if only is None else [f for f in only if f.endswith(ending)]
    if lang == "php":
        return [["php", "-l", f] for f in files(".php") if not f.endswith(".blade.php")]
    if lang == "javascript":
        if "build" in _npm_scripts(ws):
            return [["npm", "run", "build"]]
        return [["node", "--check", f] for e in (".js", ".mjs", ".cjs") for f in files(e)]
    if only is not None:
        return [["python", "-m", "compileall", "-q", "-f", f] for f in files(".py")]
    return [["python", "-m", "compileall", "-q", "-f", "."]] if files(".py") else []


def _test_project(ws: Path, base: str, file: str) -> str:
    """The .NET project that a test file belongs to."""
    folder = (ws / file).parent
    while folder != ws.parent:
        found = sorted(folder.glob("*.csproj"))
        if found:
            return found[0].relative_to(ws).as_posix()
        folder = folder.parent
    return base or "."


def dotnet_tests(ws: Path, base: str, file: str = "") -> list[list[str]]:
    """``dotnet test``: a solution, the projects that hold tests, or the class of one file."""
    if file:
        return [["dotnet", "test", _test_project(ws, base, file), "--nologo", "--filter", f"FullyQualifiedName~{Path(file).stem}"]]
    found = _dotnet(ws, base)
    if found and found[0].endswith(".csproj"):
        tests = [f for f in found if "Microsoft.NET.Test.Sdk" in (ws / f).read_text(encoding="utf-8", errors="replace")]
        return [["dotnet", "test", f, "--nologo"] for f in tests or found[:1]]
    return [["dotnet", "test", f, "--nologo"] for f in found] if base else [["dotnet", "test"]]


def test_commands(ws: Path, verify: list[list[str]], file: str = "") -> list[list[str]]:
    lang, base = project_of(ws)
    if file:
        if lang == "java":
            return [["mvn", "-B", *(["-f", _in(base, "pom.xml")] if base else []), "test", f"-Dtest={Path(file).stem}"]]
        if lang == "python":
            return [["python", "-m", "pytest", "-q", file]]
        if lang == "php":
            return [*_packages(ws, base), _phpunit(ws, base, file)]
        if lang == "dotnet":
            return dotnet_tests(ws, base, file)
    if verify and not base:
        return [c for c in verify if not (c[1:2] == ["install"] and c[0] in evidence.INSTALLED
                                          and (ws / evidence.INSTALLED[c[0]]).is_dir())]
    if lang == "java":
        if (ws / base / "pom.xml").is_file():
            return [["mvn", "-B", *(["-f", _in(base, "pom.xml")] if base else []), "test"]]
        return [["gradle", *(["-p", base] if base else []), "test"]]
    if lang == "dotnet":
        return dotnet_tests(ws, base)
    if lang == "php":
        return [*_packages(ws, base), ["php", "artisan", "test"] if (ws / "artisan").is_file() else _phpunit(ws, base)]
    if lang == "javascript":
        return [["npm", "test"]]
    return [["python", "-m", "pytest", "-q"]]


def _phpunit(ws: Path, base: str, file: str = "") -> list[str]:
    setting = next((n for n in ("phpunit.xml", "phpunit.xml.dist") if base and (ws / base / n).is_file()), "")
    return ["php", _in(base, "vendor/bin/phpunit"), *(["-c", _in(base, setting)] if setting else []), *([file] if file else [])]


def run_config(ws: Path) -> dict[str, Any]:
    try:
        cfg = json.loads((ws / evidence.RUN_CONFIG).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    return cfg if isinstance(cfg, dict) and cfg.get("start") else {}


def java_class(ws: Path, rel: str) -> str:
    """The class a .java file holds, as the debugger names it."""
    try:
        text = (ws / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        raise JobError(f"File not found: {rel}") from None
    m = re.search(r"^\s*package\s+([\w.]+)\s*;", text, re.M)
    return (m.group(1) + "." if m else "") + Path(rel).stem


class Job:
    def __init__(self, jid: int, pid: int, kind: str, ws: Path, policy: Policy, by: str, what: dict[str, Any]) -> None:
        self.id, self.pid, self.kind, self.by, self.what = jid, pid, kind, by, what
        self.source, self.policy = ws, policy
        self.status = "running"  # running | succeeded | failed | stopped
        self.phase = "preparing"  # preparing | building | running | paused
        self.started, self.started_at, self.ended = time.monotonic(), now_iso(), None
        self.seen = time.monotonic()
        self.url = self.error = ""
        self.unable = False  # it could not run at all, for example because a program is missing
        self.stopped: dict[str, Any] | None = None  # where the debugger is
        self.values: list[dict[str, str]] = []
        self.marks: set[tuple[str, int]] = {(str(b["file"]), int(b["line"])) for b in what.get("breakpoints") or []}
        self.tmp = Path(tempfile.mkdtemp(prefix="aai-job-"))
        self.ws = self.tmp / "app"
        self._out, self._cut = "", 0
        self._lock = threading.RLock()
        self._procs: list[subprocess.Popen[bytes]] = []
        self._ended_by = ""
        self._pdb: subprocess.Popen[bytes] | None = None
        self._driver: Any = None  # .commands or .put: Java, .NET, PHP

    # --------------------------------------------------------------- output
    def say(self, text: str) -> None:
        text = redact_text(ANSI.sub("", text.replace("\r\n", "\n")).replace(str(self.ws) + os.sep, ""))
        with self._lock:
            self._out += text
            if len(self._out) > MAX_OUTPUT:
                drop = len(self._out) - MAX_OUTPUT
                self._out, self._cut = self._out[drop:], self._cut + drop

    def view(self, after: int = 0) -> dict[str, Any]:
        self.seen = time.monotonic()
        with self._lock:
            start = max(after - self._cut, 0)
            text = self._out[start:start + 200_000]
            debug = self.kind.startswith("debug")
            return {"id": self.id, "project_id": self.pid, "kind": self.kind, "status": self.status, "phase": self.phase,
                    "by": self.by, "file": self.what.get("file") or "", "started_at": self.started_at,
                    "seconds": int((self.ended or time.monotonic()) - self.started), "url": self.url,
                    "error": self.error, "output": text, "next": self._cut + start + len(text),
                    "stopped": self.stopped if debug else None, "values": self.values[-20:] if debug else [],
                    "breakpoints": [{"file": f, "line": n} for f, n in sorted(self.marks)] if debug else []}

    # --------------------------------------------------------------- programs
    def _spawn(self, argv: list[str], extra: dict[str, str] | None = None, stdin: bool = False,
               trusted: bool = False, apart: bool = False) -> subprocess.Popen[bytes]:
        from ..harness.portable_runtime import environment, resolve_command
        argv = maven_argv(argv if trusted else self.policy.check_command(argv))
        env, paths = environment({**self.policy.command_env(), **(extra or {})})
        env["PYTHONUNBUFFERED"], env["PYTHONIOENCODING"] = "1", "utf-8"
        full = resolve_command(argv, env, paths)
        if argv[0] == "jdb":  # part of the JDK whose java runs the application
            java = Path(resolve_command(["java"], env, paths)[0])
            tool = java.with_name("jdb" + java.suffix)
            if not tool.is_file():
                raise JobError(f"The Java debugger is missing: {java.parent} has no jdb. It needs a full JDK, not only"
                               " a Java runtime.")
            full = [str(tool), *argv[1:]]
        with self._lock:
            if self._ended_by:
                raise JobError("stopped")
            p = subprocess.Popen(full, cwd=self.ws, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL if apart else subprocess.STDOUT,
                                 stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,
                                 start_new_session=os.name != "nt")
            self._procs.append(p)
        return p

    def _pump(self, p: subprocess.Popen[bytes], sink: Callable[[str], None] | None = None) -> None:
        import codecs
        decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        while True:
            data = p.stdout.read1(65536)  # type: ignore[union-attr]
            if not data:
                break
            (sink or self.say)(decode(data))

    def _command(self, argv: list[str], extra: dict[str, str] | None = None) -> int:
        self.say(f"$ {' '.join(argv)}\n")
        p = self._spawn(argv, extra)
        self._pump(p)
        return p.wait()

    # --------------------------------------------------------------- the work
    def run(self) -> None:
        try:
            evidence._copy_application(self.source, self.ws)
            for rel, content in (self.what.get("files") or {}).items():  # a proposed change
                (self.ws / rel).parent.mkdir(parents=True, exist_ok=True)
                (self.ws / rel).write_text(content, encoding="utf-8", newline="")
            code = getattr(self, "_" + self.kind)()
            self._end("succeeded" if code == 0 else "failed")
        except (JobError, PolicyError, FileNotFoundError, ValueError, OSError) as e:
            if not self._ended_by:
                self.error, self.unable = str(e), True
            self._end("failed")
        except Exception as e:  # noqa: BLE001 - a job must never stay "running"
            self.error = f"{type(e).__name__}: {e}"
            self._end("failed")

    def _end(self, status: str) -> None:
        for p in self._procs:
            if p.poll() is None or os.name != "nt":
                proc.kill_tree(p)
        status = {"user": "stopped", "time": "failed"}.get(self._ended_by, status)
        if status == "failed" and not self.error:
            self.error = diagnose.first_error(self._out, self.ws)
        shutil.rmtree(self.tmp, ignore_errors=True)  # before the end is told: whoever sees it finds nothing left
        with self._lock:
            self.status = status
            self.phase, self.stopped, self.ended = "", None, time.monotonic()

    def stop(self, why: str = "user") -> None:
        with self._lock:
            if self.status != "running" or self._ended_by:
                return
            self._ended_by = why
            if why == "time":
                self.error = "Stopped: it took too long or nobody looked at it for hours."
            procs = list(self._procs)
        for p in procs:
            proc.kill_tree(p)

    def _all(self, commands: list[list[str]], nothing: str) -> int:
        if not commands:
            raise JobError(nothing)
        self.phase = "running"
        failed = 0
        for argv in commands:
            code = self._command(argv)
            failed = failed or code
            if code and len(commands) < 10:  # one command per file: show what is wrong in every file
                break
        return failed

    def _compile(self) -> int:
        return self._all(compile_commands(self.ws, self.what.get("only")), "There is no source code to compile yet.")

    def _test(self) -> int:
        return self._all(test_commands(self.ws, self.what.get("verify") or [], self.what.get("file") or ""), "")

    def _server(self) -> tuple[list[str], dict[str, str], dict[str, Any]]:
        """Build the application; the command, variables and settings to start it with."""
        cfg = run_config(self.ws)
        if not cfg:
            raise JobError("AAI does not know yet how to start this application: docs/aai/run.json has no 'start'"
                           " command. The development stage writes it.")
        port = evidence._free_port()
        env = {"PORT": str(port), **evidence.run_environment(cfg, port, self.tmp / "data")}
        for build in evidence.build_commands(cfg):
            self.phase = "building"
            if self.kind == "debug_app" and Path(build[0]).stem == "dotnet":
                build = ["Debug" if x == "Release" else x for x in build]  # optimised code has no lines to stop at
            if self._command(build, env):
                raise JobError(diagnose.first_error(self._out, self.ws) or "The build failed; see the output.")
        self.url = f"http://127.0.0.1:{port}"
        return [str(c).replace("{port}", str(port)) for c in cfg["start"]], env, cfg

    def _start(self) -> int:
        argv, env, _ = self._server()
        self.phase = "running"
        return self._command(argv, env)

    def _debug_app(self) -> int:
        argv, env, _ = self._server()
        name = Path(argv[0]).name.lower()
        if name in ("python", "python3"):
            return self._debug_python(argv[1:], env)
        if name == "java":
            port = evidence._free_port()
            return self._debug_java([argv[0], _jdwp(port), *argv[1:]], env, port)
        if name == "dotnet":
            return self._debug_dotnet(argv[1:], env)
        if name == "php":
            return self._debug_php([argv], env)
        raise JobError("Breakpoints work for Java, .NET, PHP and Python. For this application use Start and read its output.")

    def _debug_test(self) -> int:
        (lang, base), file = project_of(self.ws), self.what.get("file") or ""
        if lang == "python":
            return self._debug_python(["-m", "pytest", "-q", "-s", "-p", "no:cacheprovider", *([file] if file else [])], {})
        if lang == "java" and (self.ws / base / "pom.xml").is_file():
            port = evidence._free_port()
            return self._debug_java(["mvn", "-B", *(["-f", _in(base, "pom.xml")] if base else []), "test", f"-Dmaven.surefire.debug={_jdwp(port)}",
                                     *([f"-Dtest={Path(file).stem}"] if file else [])], {}, port)
        if lang == "dotnet":
            return self._debug_dotnet_tests(dotnet_tests(self.ws, base, file))
        if lang == "php":
            return self._debug_php([c if c[1:3] != ["artisan", "test"] else _phpunit(self.ws, base) for c in test_commands(self.ws, [], file)], {})
        raise JobError("Breakpoints work for Java, .NET, PHP and Python. For this project use Test and read its output.")

    # --------------------------------------------------------------- .NET
    def _netcoredbg(self) -> NetCoreDbg:
        tool = debuggers.netcoredbg()
        if tool is None:
            raise JobError(debuggers.how(debuggers.NAMES["dotnet"]))
        self._driver = NetCoreDbg(self, self._spawn([str(tool), "--interpreter=vscode"], stdin=True, trusted=True, apart=True))
        return self._driver

    def _debug_dotnet(self, args: list[str], env: dict[str, str]) -> int:
        self.policy.check_command(["dotnet", *args])
        if args[:1] == ["run"]:
            args, env = self._built(args[1:], env)
        if not args or not args[0].endswith(".dll"):
            raise JobError("AAI cannot debug this start command: " + " ".join(["dotnet", *args]))
        self.phase = "building"
        self.say(f"$ dotnet {' '.join(args)}\n")
        return self._netcoredbg().run("launch", program=str(self.ws.resolve() / args[0]), args=args[1:], cwd=str(self.ws.resolve()), env=env, stopAtEntry=False)

    def _built(self, args: list[str], env: dict[str, str]) -> tuple[list[str], dict[str, str]]:
        """``dotnet run`` starts another program; the debugger starts that one itself."""
        project, rest, i = ".", [], 0
        while i < len(args):
            if args[i] in ("--project", "-p", "--launch-profile", "-lp", "-c", "--configuration", "-f", "--framework"):
                project = args[i + 1] if args[i] in ("--project", "-p") and i + 1 < len(args) else project
                i += 2
                continue
            if args[i] not in ("--no-build", "--no-restore", "--no-launch-profile", "--"):
                rest.append(args[i])
            i += 1
        place = self.ws / project
        found = place if place.is_file() else next(iter(sorted(place.glob("*.csproj"))), None)
        if found is None:
            raise JobError(f"No .NET project in {project}")
        self.phase = "building"
        if self._command(["dotnet", "build", found.relative_to(self.ws).as_posix(), "-c", "Debug", "--nologo"]):
            raise JobError(diagnose.first_error(self._out, self.ws) or "The build failed; see the output.")
        settings = sorted((found.parent / "bin/Debug").glob("*/*.runtimeconfig.json"), key=lambda p: p.stat().st_mtime)
        if not settings:
            raise JobError(f"{found.name} is not a program that can be started")
        if (found.parent / "Properties/launchSettings.json").is_file():
            env = {"ASPNETCORE_ENVIRONMENT": "Development", **env}
        return [settings[-1].relative_to(self.ws).as_posix().replace(".runtimeconfig.json", ".dll"), *rest], env

    def _debug_dotnet_tests(self, commands: list[list[str]]) -> int:
        failed = 0
        for argv in commands:
            self.phase = "building"
            self.say(f"$ {' '.join(argv)}\n")
            driver = self._netcoredbg()
            p = self._spawn(argv, {"VSTEST_HOST_DEBUG": "1", "VSTEST_DEBUG_NOBP": "1", "DOTNET_CLI_UI_LANGUAGE": "en"})  # the test program waits for its debugger
            host: queue.Queue[int] = queue.Queue()
            said = ""

            def sink(text: str) -> None:
                nonlocal said
                self.say(text)
                said = (said + text)[-4000:]
                m = re.search(r"Process Id: (\d+), Name: ", said)
                if m:
                    said = ""
                    host.put(int(m[1]))
            reader = threading.Thread(target=self._pump, args=(p, sink), daemon=True)
            reader.start()
            while p.poll() is None:
                try:
                    driver.run("attach", processId=host.get(timeout=0.5))
                    break
                except queue.Empty:
                    continue
            code = p.wait()
            reader.join(5)
            proc.kill_tree(driver.p)
            failed = failed or code
        return failed

    # --------------------------------------------------------------- PHP
    def _debug_php(self, commands: list[list[str]], env: dict[str, str]) -> int:
        facts = debuggers.php_facts(self.policy.command_env())
        load = None if facts["xdebug"] else debuggers.xdebug_file(facts)
        if not facts["xdebug"] and load is None:
            raise JobError(debuggers.how(f"Xdebug for PHP {facts['version']} ({facts['threads']}, 64-bit)"))
        code = 0
        for argv in commands:
            if Path(argv[0]).stem != "php":  # Composer
                self.phase = "building"
                if self._command(argv, env):
                    raise JobError(diagnose.first_error(self._out, self.ws) or "The packages of the project could not be prepared.")
                continue
            if argv[1:2] and argv[1].endswith("artisan") and "serve" in argv and "--no-reload" not in argv:
                argv = [*argv, "--no-reload"]  # otherwise Laravel hides the settings below from the server it starts
            self._driver = driver = Xdebug(self)
            ini = self.tmp / "php"
            ini.mkdir(exist_ok=True)
            (ini / "aai-debug.ini").write_text((f'zend_extension="{load}"\n' if load else "") + driver.settings(), encoding="utf-8")
            self.say(f"$ {' '.join(argv)}\n")
            # The empty first part keeps PHP's own folder with settings. Programs that PHP starts get the same.
            p = self._spawn(argv, {**env, "PHP_INI_SCAN_DIR": os.pathsep + str(ini), "XDEBUG_MODE": "debug"})
            reader = threading.Thread(target=self._pump, args=(p,), daemon=True)
            reader.start()
            driver.run(p)
            code = p.wait() or code
            reader.join(5)
        return code

    # --------------------------------------------------------------- Python
    def _debug_python(self, args: list[str], env: dict[str, str]) -> int:
        self.policy.check_command(["python", *args])
        self.say(f"$ python {' '.join(args)}\n")
        p = self._spawn(["python", str(Path(__file__).with_name("pydebug.py")), *args], env, stdin=True)
        self._pdb = p
        self._to_python({"breakpoints": [{"file": f, "line": n} for f, n in sorted(self.marks)]})
        rest = ""

        def sink(text: str) -> None:
            nonlocal rest
            rest += text
            while True:
                m = EVENT.search(rest)
                if not m:
                    break
                self.say(rest[:m.start()])
                self._event(json.loads(m.group(1)))
                rest = rest[m.end():]
            if "\x1e" not in rest:
                self.say(rest)
                rest = ""
        self._pump(p, sink)
        self.say(rest)
        return p.wait()

    def _to_python(self, command: dict[str, Any]) -> None:
        try:
            self._pdb.stdin.write((json.dumps(command) + "\n").encode())  # type: ignore[union-attr]
            self._pdb.stdin.flush()  # type: ignore[union-attr]
        except (OSError, ValueError, AttributeError):
            pass

    def _event(self, e: dict[str, Any]) -> None:
        kind = e.pop("event")
        with self._lock:
            if kind == "stopped":
                e["variables"] = [{**v, "value": redact_text(v["value"])} for v in e["variables"]]
                self.phase, self.stopped = "paused", e
            elif kind == "running":
                self.phase, self.stopped = "running", None
            elif kind == "value":
                self.values.append({"expression": e["expression"], "value": redact_text(e["value"])})
            elif kind == "note":
                self.say(f"[{e['text']}]\n")

    # --------------------------------------------------------------- Java
    def _debug_java(self, argv: list[str], env: dict[str, str], port: int) -> int:
        # The debugger listens and the program connects to it. The other way round, AAI would have to see the program say
        # that it waits, and Maven does not pass that line on from the program that runs the tests.
        j = self._spawn(["jdb", "-J-Duser.language=en", "-J-Duser.country=US", "-connect",
                         f"com.sun.jdi.SocketListen:localAddress=127.0.0.1,port={port}"], stdin=True, trusted=True)
        self._driver = jdb = _Jdb(self, j)
        if not jdb.listens():
            proc.kill_tree(j)
            raise JobError("The Java debugger did not start: " + jdb.text.strip()[:300])
        self.say(f"$ {' '.join(argv)}\n")
        p = self._spawn(argv, env)
        reader = threading.Thread(target=self._pump, args=(p,), daemon=True)
        reader.start()
        self.phase = "building"
        jdb.run(p)
        proc.kill_tree(j)
        code = p.wait()
        reader.join(5)
        return code

    # --------------------------------------------------------------- what the person does
    def act(self, do: str, *, file: str = "", line: int = 0, text: str = "", at: int = 0) -> None:
        if not self.kind.startswith("debug"):
            raise JobError("This is not a debugging session")
        if self.status != "running":
            raise JobError("The debugging session has ended")
        if do in ("break", "clear"):
            if do == "break" and len(self.marks) >= MARKS:
                raise JobError("Too many breakpoints")
            (self.marks.add if do == "break" else self.marks.discard)((file, line))
            command: dict[str, Any] = {"do": do, "file": file, "line": line}
        elif do in ("continue", "step", "next", "out", "eval", "frame"):
            if self.phase != "paused":
                raise JobError("The program is running; it must be stopped at a line for this")
            command = {"do": do, "text": text, "at": at}
            if do not in ("eval", "frame"):
                with self._lock:  # at once: a second press must not count for the next stop
                    self.phase, self.stopped = "running", None
        else:
            raise JobError(f"Unknown action {do}")
        if self._pdb:
            self._to_python(command)
        elif self._driver:
            self._driver.put(command)


def _jdwp(port: int) -> str:
    return f"-agentlib:jdwp=transport=dt_socket,server=n,suspend=y,address=127.0.0.1:{port}"


class _Jdb:
    """Drives ``jdb``: a command is sent only at its prompt, and its answer is what comes before the next prompt."""
    PROMPT = re.compile(r"(?:^|\n)(?:> )*(?P<thread>[^\n\[\]]*)\[(?P<n>\d+)\] $")
    STOP = re.compile(r"(?P<why>Breakpoint hit|Step completed|Exception occurred)[^\n]*?"
                      r"\"thread=(?P<thread>[^\"]*)\", (?P<method>\S+?)\(\)?, line=(?P<line>[\d,.]+)")
    FRAME = re.compile(r"^\s*\[(\d+)\] (\S+) \(([^:()]*)(?::([\d,.]+))?\)", re.M)
    DEFERRED = re.compile(r"^(?:> )*((?:Set|Unable to set) deferred breakpoint[^\n]*)\n", re.M)
    VERBS = {"continue": "cont", "step": "step", "next": "next", "out": "step up"}

    def __init__(self, job: Job, p: subprocess.Popen[bytes]) -> None:
        self.job, self.p = job, p
        self.base = project_of(job.ws)[1]
        self.commands: queue.Queue[dict[str, Any]] = queue.Queue()
        self.text = ""
        self.at_prompt = False
        self.ended = threading.Event()
        self.new = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()

    def put(self, command: dict[str, Any]) -> None:
        self.commands.put(command)

    def _read(self) -> None:
        def sink(t: str) -> None:
            with self.new:
                self.text += t.replace("\r\n", "\n")
                self.new.notify_all()
        self.job._pump(self.p, sink)
        self.ended.set()
        with self.new:
            self.new.notify_all()

    def _send(self, line: str) -> None:
        with self.new:
            self.text = ""
        try:
            self.p.stdin.write((line + "\n").encode())  # type: ignore[union-attr]
            self.p.stdin.flush()  # type: ignore[union-attr]
        except (OSError, ValueError):
            self.ended.set()

    def _answer(self, seconds: float = 20.0) -> str:
        """Wait for the prompt; what was said before it."""
        until = time.monotonic() + seconds
        with self.new:
            while True:
                m = self.PROMPT.search(self.text)
                if m:
                    return self.text[:m.start()]
                if self.ended.is_set() or time.monotonic() > until:
                    return self.text
                self.new.wait(0.5)

    def _ask(self, line: str) -> str:
        self._send(line)
        return self._answer().strip()

    def _mark(self, do: str, file: str, line: int) -> None:
        try:
            place = f"{java_class(self.job.ws, file)}:{line}"
        except JobError as e:
            self.job.say(f"[{e}]\n")
            return
        self._send(f"{'stop at' if do == 'break' else 'clear'} {place}")
        time.sleep(0.3)  # while the program runs there is no full prompt to wait for
        with self.new:
            said = self.text
        if "Unable to set" in said or "No code at line" in said:
            self.job.say(f"[{file} line {line}: no Java statement starts there, so the program will not stop]\n")

    def listens(self) -> bool:
        until = time.monotonic() + 60
        with self.new:
            while "Listening at address" not in self.text and not self.ended.is_set() and time.monotonic() < until:
                self.new.wait(0.5)
            return "Listening at address" in self.text

    def run(self, program: subprocess.Popen[bytes]) -> None:
        while not self.PROMPT.search(self.text):  # it builds first; then its JVM connects and waits
            if self.ended.is_set() or program.poll() is not None:
                return
            time.sleep(0.2)
        for f, n in sorted(self.job.marks):
            self._mark("break", f, n)
        self._go("cont")
        while not self.ended.is_set():
            if self.at_prompt:
                self._paused()
            else:
                self._running()

    def _go(self, verb: str) -> None:
        self.at_prompt = False
        self.job._event({"event": "running"})
        self._send(verb)

    def _running(self) -> None:
        with self.new:
            m = self.STOP.search(self.text)
            if not m:
                for answer in self.DEFERRED.findall(self.text):
                    if answer.startswith("Unable"):
                        self.job.say(f"[{answer}]\n")
                self.text = self.DEFERRED.sub("", self.text)  # only these lines: the first part of a stop can follow them
                self.new.wait(0.3)
        if not m:
            try:
                c = self.commands.get_nowait()
            except queue.Empty:
                return
            if c["do"] in ("break", "clear"):
                before = self.text
                self._mark(c["do"], c["file"], c["line"])
                with self.new:
                    self.text = before + self.text  # a breakpoint may have been met meanwhile
            return
        said = self._answer()
        found = re.search(r"Exception occurred: (\S+)", said)
        self._show(1, f"{found.group(1)}" if found else "line")

    def _show(self, frame: int, why: str) -> None:
        stack = []
        root = self.job.ws
        for n, method, file, line in self.FRAME.findall(self._ask("where")):
            cls, _, function = method.rpartition(".")
            rel = "/".join(cls.split("$")[0].split(".")[:-1] + [file])
            path = next((f for b in ("src/main/java", "src/test/java") if (root / (f := _in(self.base, f"{b}/{rel}"))).is_file()), "")
            stack.append({"file": path or file, "line": int(re.sub(r"\D", "", line) or 0), "function": function,
                          "ours": bool(path)})
            if len(stack) >= 40:
                break
        rows = [{"name": a.strip(), "value": b.strip()[:300], "type": ""} for a, b in
                re.findall(r"^([\w$]+) = (.*)$", self._ask("locals"), re.M)]
        this = self._ask("dump this")
        rows += [{"name": "this." + a.strip().rsplit(".", 1)[-1], "value": b.strip()[:300], "type": ""}
                 for a, b in re.findall(r"^\s+([\w$.]+): (.*?),?$", this, re.M)][:40]
        self.at_prompt = True
        self.job._event({"event": "stopped", "why": why, "frame": frame - 1, "thread": "", "stack": stack, "variables": rows})

    def _paused(self) -> None:
        try:
            c = self.commands.get(timeout=0.5)
        except queue.Empty:
            return
        if c["do"] in self.VERBS:
            self._go(self.VERBS[c["do"]])
        elif c["do"] == "eval":
            said = self._ask("print " + " ".join(c["text"].split()))
            self.job._event({"event": "value", "expression": c["text"], "value": said.split(" = ", 1)[-1][:2000]})
        elif c["do"] in ("break", "clear"):
            self._mark(c["do"], c["file"], c["line"])
        elif c["do"] == "frame" and self.job.stopped:
            now, want = self.job.stopped["frame"], c["at"]
            if 0 <= want < len(self.job.stopped["stack"]) and want != now:
                self._ask(f"{'up' if want > now else 'down'} {abs(want - now)}")
                keep = self.job.stopped["stack"]
                self._show(want + 1, self.job.stopped["why"])
                self.job.stopped["stack"] = keep


class Jobs:
    def __init__(self, *, policy_of: Callable[[int], Policy], workspace_of: Callable[[int], Path], audit: Any,
                 verify_of: Callable[[int], list[list[str]]]) -> None:
        self.policy_of, self.workspace_of, self.audit, self.verify_of = policy_of, workspace_of, audit, verify_of
        self._jobs: dict[int, Job] = {}
        self._next = int(time.time())  # not reused after a restart: an open page must not show another job
        self._lock = threading.Lock()
        self._debuggers: dict[str, tuple[float, str]] = {}
        atexit.register(self.stop_all)

    def options(self, pid: int) -> dict[str, Any]:
        ws = self.workspace_of(pid)
        (lang, _), cfg = project_of(ws), run_config(ws)
        debug = lang in ("python", "java", "dotnet", "php")
        missing = self._missing(lang) if debug else ""
        return {"language": lang, "start": bool(cfg), "debug_missing": debuggers.how(missing) if missing else "", "debug_test": debug, "debug_app": debug and bool(cfg),
                "tests": [p.relative_to(ws).as_posix() for p in evidence._test_files(ws) if p.suffix in TEST_ENDINGS.get(lang, (p.suffix,))][:500],
                "users": [{k: u.get(k) for k in ("role", "username", "password")} for u in cfg.get("users") or []
                          if isinstance(u, dict)]}

    def _missing(self, lang: str) -> str:
        """Asked every time the page opens, and PHP has to be started for it: remembered for a minute."""
        known = self._debuggers.get(lang)
        if known is None or time.monotonic() - known[0] > 60:
            known = self._debuggers[lang] = (time.monotonic(), debuggers.missing(lang))
        return known[1]

    def check(self, pid: int, files: dict[str, str], stopped: Callable[[], bool], seconds: int = 900) -> dict[str, Any]:
        """Compile a copy of the project with these files in it. state: passed, failed, or none with the reason."""
        ws = self.workspace_of(pid)
        code = (".java", ".cs", ".vb", ".fs", ".csproj", ".php", ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", "pom.xml", ".gradle")
        if not any(f.endswith(code) for f in files):
            return {"state": "none", "error": ""}
        job = Job(0, pid, "compile", ws, self.policy_of(pid), "assistant", {"files": files, "only": sorted(files)})
        thread = threading.Thread(target=job.run, daemon=True)
        thread.start()
        until = time.monotonic() + seconds
        while thread.is_alive():
            thread.join(0.3)
            if stopped() or time.monotonic() > until:
                job.stop()
        if job.status == "succeeded":
            return {"state": "passed", "error": ""}
        if job.status == "stopped" or job.unable:
            return {"state": "none", "error": job.error or "The check took too long."}
        return {"state": "failed", "error": job.error, "output": job.view()["output"][-6000:]}

    def start(self, pid: int, kind: str, *, actor: str, file: str = "", breakpoints: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        if kind not in KINDS:
            raise JobError(f"Unknown job {kind}")
        policy = self.policy_of(pid)
        if file:
            file = policy.resolve(file).resolve().relative_to(self.workspace_of(pid).resolve()).as_posix()
            if not (self.workspace_of(pid) / file).is_file():
                raise JobError(f"File not found: {file}")
        marks = []
        for b in (breakpoints or [])[:MARKS]:
            try:
                policy.resolve(str(b["file"]))
                marks.append({"file": str(b["file"]), "line": int(b["line"])})
            except (PolicyError, KeyError, ValueError, TypeError):
                continue
        app = kind in ("start", "debug_app")
        with self._lock:
            for j in self._jobs.values():
                if j.pid == pid and j.status == "running" and (j.kind in ("start", "debug_app")) == app:
                    raise JobError("This project already runs one of these. Stop it first.")
            self._next += 1
            job = Job(self._next, pid, kind, self.workspace_of(pid), policy, actor,
                      {"file": file, "breakpoints": marks, "verify": self.verify_of(pid)})
            self._jobs[job.id] = job
            for old in [j.id for j in self._jobs.values() if j.pid == pid and j.status != "running"][:-KEEP_ENDED]:
                del self._jobs[old]
        self.audit.record(actor=actor, action=f"workspace.{kind}", project_id=pid, target=file or f"project:{pid}")
        threading.Thread(target=job.run, name=f"aai-job-{job.id}", daemon=True).start()
        threading.Thread(target=self._watch, args=(job,), daemon=True).start()
        return job.view()

    @staticmethod
    def _watch(job: Job) -> None:
        limit = LIMIT_SECONDS.get(job.kind)
        while job.status == "running":
            time.sleep(1)
            now = time.monotonic()
            if (limit and now - job.started > limit) or (not limit and now - job.seen > IDLE_SECONDS):
                job.stop("time")
                return

    def get(self, jid: int) -> Job:
        job = self._jobs.get(jid)
        if job is None:
            raise JobError("This run is no longer known. AAI was restarted, or newer runs replaced it.")
        return job

    def list(self, pid: int) -> list[dict[str, Any]]:
        rows = [j for j in self._jobs.values() if j.pid == pid]
        return [{k: v for k, v in _peek(j).items() if k not in ("output", "stopped", "values")} for j in reversed(rows)]

    def stop(self, jid: int, *, actor: str) -> dict[str, Any]:
        job = self.get(jid)
        job.stop()
        self.audit.record(actor=actor, action="workspace.job_stop", project_id=job.pid, target=job.kind)
        return job.view()

    def stop_all(self) -> None:
        for j in list(self._jobs.values()):
            j.stop()


def _peek(job: Job) -> dict[str, Any]:
    """The view without counting as somebody looking at it."""
    seen = job.seen
    v = job.view()
    job.seen = seen
    return v
