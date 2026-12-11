"""Bounded build progress tracking; no database or workspace mutations."""
import hashlib
import os
import shutil
from pathlib import Path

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
                h.update(hashlib.sha256(p.read_bytes()).digest())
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
    if "executable not found" in s or "java_home" in s:
        return "Check Java 17, Maven and PATH/JAVA_HOME on the host; do not retry until corrected."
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
