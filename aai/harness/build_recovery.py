"""Bounded build progress tracking; no database or workspace mutations."""
import hashlib
import os
from pathlib import Path

from .filehash import HASHES

IGNORED = {".git", "target", "node_modules", "dist", "build", ".angular", "__pycache__", ".venv", "venv", ".gradle", "logs"}

def fingerprint(root):
    """Hash build inputs, not generated compiler outputs. Fail open on large/unreadable trees."""
    h = hashlib.sha256()
    size = count = 0
    try:
        for folder, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in IGNORED and not (Path(folder)/d).is_symlink())
            for name in sorted(files):
                p = Path(folder)/name
                if p.is_symlink() or not p.is_file():
                    continue
                if p.suffix in {".log", ".class", ".pyc"} or name == "dev_plan.json":
                    continue
                count += 1
                size += p.stat().st_size
                if count > 20000 or size > 128*1024*1024:
                    return None
                h.update(str(p.relative_to(root)).encode("utf-8"))
                h.update(bytes.fromhex(HASHES.get(p)))
        return h.hexdigest()
    except OSError:
        return None

def reset_for_retry(state):
    state["action_counts"] = {}
    state["strategy_warnings"] = 0
    state["consecutive_errors"] = 0
    state["verify_failures"] = 0
    state["build_attempts"] = {}
    state["retry_origin_step"] = state.get("step", 0)
    state["messages"].append({"role":"user","content":"Recovery: continue existing files and plan, do not recreate completed modules. Inspect last real build error, fix one cause, then verify. Check local toolchain and offline dependencies before retrying."})
    return state

def maven_argv(argv):
    if argv and Path(argv[0]).name.lower() in {"gradle", "gradle.cmd", "gradle.bat", "gradle.exe"}:
        if "--offline" not in argv:
            return [argv[0], "--offline", *argv[1:]]
    if argv and Path(argv[0]).name.lower() in {"mvn","mvn.cmd","mvn.bat","mvn.exe"}:
        if "-o" not in argv and "--offline" not in argv:
            return [argv[0], "-o", *argv[1:]]
    return argv

def failure_hint(output):
    s = output.lower()
    # Only a real missing tool: on the intranet PC (#41) any output that merely mentioned JAVA_HOME got this hint,
    # and the recovery agent spent its steps writing "install Java 17" notes with Java installed.
    if ("approved executable not found" in s or "java_home environment variable is not defined" in s
            or "java_home is not set" in s or "no compiler is provided in this environment" in s):
        return "A build tool is missing on this PC: call finish and name it as the blocker; tools cannot be installed from a task."
    if "dependencies.dependency.version" in s and "is missing" in s:
        return ("pom.xml gives no version for these dependencies: it needs the spring-boot-starter-parent. Keep the"
                " parent AAI wrote in pom.xml; do not remove it or change its version.")
    if "enotcached" in s or "only-if-cached" in s:
        return ("npm has no internet here, and this package is not on this PC. Do not change the npm settings or the cache, and do not write another package.json:"
                " use what frontend/package.json already lists, or call finish and name the package as the blocker.")
    if "nu1301" in s or "nu1101" in s or "nu1102" in s:
        return ("NuGet has no internet here. Do not use 'dotnet add package': write the PackageReference into the .csproj"
                " and run dotnet build. If NuGet still does not find the package, it is not on this PC: use what the"
                " .NET SDK itself contains, or name the package as the blocker.")
    if "offline mode" in s or "could not resolve dependencies" in s or "non-resolvable parent" in s or "plugin could not be resolved" in s:
        return "Check the approved local Maven repository for missing artifacts/plugins; do not download or invent dependencies."
    if "timed out" in s:
        return "Inspect partial output; isolate the slow module/test. Do not blindly rerun."
    return "Read the first compiler/test error and relevant source; apply a targeted fix before rebuilding."

def prerequisites(commands=None, base=None):
    from .portable_runtime import preflight
    results = preflight(commands or [["mvn", "verify"]], base)
    return [f"{r['tool']} ({r['status']}, version {r['version'] or 'unknown'})"
            for r in results if r["status"] != "installed"]
