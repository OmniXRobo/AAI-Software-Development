"""Build prerequisites are an environment problem, not a code problem.

Found on the intranet PC (V1.0.26, Bus Trip "Trip Create Screen"): Java 1.8 on PATH, no javac and no Maven. The coding
agent's preflight stopped correctly, but the pipeline counted that as a failed attempt, so after two of them it called
in the Senior Technical Recovery Agent. That agent had no preflight: it spent both of its attempts on sudo, apt-get,
wget, curl, tar, 7z and sh (all blocked by policy), wrote a text file called apache-maven-3.8.4-bin.tar.gz and a
script extract_maven.sh into the project, and ended "4 consecutive tool errors".

No agent can fix a missing JDK: installing tools is not allowed and not possible offline. So:

* ``check`` runs the same preflight for every build agent (and the pipeline runs it before it queues one). When a
  tool is missing it first looks for the portable runtime bundle unpacked next to AAI (``find_bundles``) and, if
  one verifies against its TRANSFER_MANIFEST.json, unpacks it into development_tools exactly like
  ``RUNTIME_MANAGER.cmd install-bundle`` would; then it probes again.
* What is still missing becomes a *blocked on prerequisites* result with ``guidance``: what to run, no retry.
* ``install_attempt`` recognises an agent trying to install, download or unpack tools, so the loop can stop it.
"""
from __future__ import annotations

import os
import re
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from . import portable_runtime as pr

PREFIX = "Missing or incompatible build prerequisites"
MANIFEST = "TRANSFER_MANIFEST.json"
# The ready packages for Windows, and the tools each one holds. A tool that is in none of them must be asked for.
PACKAGES = {"AAI_Portable_Runtime_Windows_x64": ("java", "javac", "mvn", "node", "npm"),
            "AAI_Portable_Runtime_DotNet_Windows_x64": ("dotnet",),
            "AAI_App_Packages_DotNet_Windows_x64": ("npm-packages", "nuget-packages")}
# Folder names those packages are found under.
BUNDLE_NAME = re.compile(r"(?i)portable[_ -]?runtime|runtime[_ -]?bundle|app[_ -]?packages")
VERSION = "patch-058"  # shown by the patch installer, so a PC can be checked for the code it really runs
_lock = threading.Lock()
_tried: dict[str, str] = {}  # bundle folder -> outcome, so a broken bundle is not re-verified on every task


def is_prereq_error(text: Any) -> bool:
    return isinstance(text, str) and text.startswith(PREFIX)


_ENV_ERROR = re.compile(r"Approved executable not found|BLOCKED by policy: Executable '([\w.+-]+)'")


def is_environment_failure(text: Any) -> bool:
    """A task that ended on the PC's environment rather than on the code: blocked on prerequisites, a build tool
    not found, or stopped while trying to install tools (the pre-patch recovery agent ended "4 consecutive tool
    errors; last: BLOCKED by policy: Executable 'apt-get' ...")."""
    if not isinstance(text, str):
        return False
    if is_prereq_error(text):
        return True
    m = _ENV_ERROR.search(text)
    return bool(m and (m.group(1) is None or pr.name_of(m.group(1)) in INSTALLERS))


def install_root() -> Path:
    """The AAI install folder (development_tools lives in it)."""
    return pr.root().parent


def find_bundles(bases: list[Path] | None = None) -> list[Path]:
    """Transfer bundles placed near AAI. Looked at: AAI_RUNTIME_BUNDLE, the AAI folder itself (found on the intranet
    PC: the bundle was unpacked *inside* it), its parent, and the user's Downloads and Desktop. In each, a folder whose
    name says portable runtime / runtime bundle is opened up to three levels deep (Windows "Extract All" nests the
    ZIP's own folder inside one of the same name). A bundle is a folder with TRANSFER_MANIFEST.json and archives/."""
    if bases is None:
        bases = []
        env = os.environ.get("AAI_RUNTIME_BUNDLE", "").strip()
        if env:
            bases.append(Path(env).expanduser())
        home = install_root()
        bases += [home, home.parent]
        profile = os.environ.get("USERPROFILE") or os.environ.get("HOME")
        if profile:
            bases += [Path(profile) / "Downloads", Path(profile) / "Desktop"]
    found: list[Path] = []

    def ok(d: Path) -> bool:
        return (d / MANIFEST).is_file() and (d / "archives").is_dir() and not d.is_symlink()

    def named(d: Path) -> list[Path]:
        try:
            return sorted((c for c in d.iterdir() if c.is_dir() and not c.is_symlink() and BUNDLE_NAME.search(c.name)),
                          key=lambda c: c.name)
        except OSError:
            return []

    for base in bases:
        try:
            base = base.resolve()
            if not base.is_dir():
                continue
        except OSError:
            continue
        level = [base]
        for depth in range(4):
            nxt = []
            for d in level:
                if ok(d) and d not in found:
                    found.append(d)
                elif depth < 3:
                    nxt += named(d)
            level = nxt
    return found


def auto_install(log: Callable[[str], None] | None = None, bases: list[Path] | None = None,
                 folder: Path | None = None) -> list[dict[str, Any]]:
    """Verify and unpack each bundle found next to AAI (checksums first, like install-bundle). Never downloads,
    never overwrites an existing tool folder. Returns what happened per bundle."""
    from .runtime_bundle import BundleError, install_bundle
    out = []
    with _lock:
        for b in find_bundles(bases):
            try:  # a bundle copied again (new manifest) is tried again; an unchanged one is not re-hashed per task
                key = f"{b}|{(b / MANIFEST).stat().st_mtime_ns}"
            except OSError:
                continue
            if key in _tried:
                continue
            lines: list[str] = []
            try:
                install_bundle(b, folder, log=lines.append)
                _tried[key] = "installed"
                out.append({"bundle": str(b), "result": "installed", "log": lines})
            except (BundleError, ValueError, OSError) as e:
                _tried[key] = "rejected"
                out.append({"bundle": str(b), "result": "rejected", "error": str(e)[:300]})
            if log:
                log(f"portable runtime bundle {b}: {out[-1]['result']}")
    return out


def _missing(reports: list[dict[str, Any]]) -> list[str]:
    return [f"{r['tool']} ({r['status']}, version {r['version'] or 'unknown'})"
            for r in reports if r["status"] != "installed"]


PROJECT_FILES = (("pom.xml", ["mvn", "-v"]), ("build.gradle", ["gradle", "-v"]), ("build.gradle.kts", ["gradle", "-v"]),
                 ("package.json", ["npm", "-v"]), ("composer.json", ["composer", "-V"]))


def project_commands(workspace: Path | None) -> list[list[str]]:
    """Build tools the project's own files call for (pom.xml means Java and Maven), for a task whose verification
    commands name none: the recovery agent must not be the first to find out that Maven is missing."""
    out: list[list[str]] = []
    if workspace is None:
        return out
    ws = Path(workspace)
    for name, argv in PROJECT_FILES:
        if (ws / name).is_file() and argv not in out:
            out.append(argv)
    try:
        if any(ws.glob("*.csproj")) or any(ws.glob("*.sln")):
            out.append(["dotnet", "--version"])
    except OSError:
        pass
    return out


def check(commands: list[list[str]], base_env: dict[str, str] | None = None, *,
          auto: bool = True, bases: list[Path] | None = None, workspace: Path | None = None) -> dict[str, Any]:
    """Preflight for the build tools these commands need (or, when they name none, the project's files call for).
    ``missing`` is empty when the build can run."""
    if not pr.required_tools(commands or []):
        commands = list(commands or []) + project_commands(workspace)
    from . import build_packages

    def look() -> tuple[list[dict[str, Any]], list[str]]:
        found = pr.preflight(commands, base_env)
        return found, _missing(found) or build_packages.lacking(workspace, base_env)

    reports, missing = look()
    installed: list[dict[str, Any]] = []
    if missing and auto:
        installed = auto_install(bases=bases)
        if any(i["result"] == "installed" for i in installed):
            reports, missing = look()
    return {"missing": missing, "tools": reports, "auto_install": installed}


def packages_for(missing: list[str]) -> tuple[list[str], list[str]]:
    """The ready packages that hold these missing tools, and the tools that no ready package holds."""
    tools = [m.split(" ", 1)[0] for m in missing]
    names = [name for name, holds in PACKAGES.items() if any(t in holds for t in tools)]
    return names, [t for t in tools if t in pr.PROBE and not any(t in holds for holds in PACKAGES.values())]


def guidance(missing: list[str], auto_install_results: list[dict[str, Any]] | None = None) -> str:
    """The message a person reads on the task and on the pipeline stage."""
    names, unpacked = packages_for(missing)
    text = (f"{PREFIX}: {', '.join(missing)}. This is the PC's build environment, not the code, so no agent is"
            " asked to fix it (agents cannot install tools). No administrator needed:\n")
    steps = []
    if names or not unpacked:
        what = " and ".join(f"{n}.zip" for n in names or PACKAGES)
        steps.append(f"Copy {what} to this PC and unpack it in Downloads, on the Desktop or next to the AAI folder.")
    if unpacked:
        steps.append(f"No ready AAI package holds {', '.join(unpacked)}. Ask IT for the official ZIP of it, or make a"
                     " package on a PC with internet: docs/PORTABLE_RUNTIME_NO_ADMIN.md, \"Making your own bundle\".")
    steps.append("Retry this stage. AAI finds the package, checks it and installs it. That can take a few minutes."
                 if names or not unpacked else "Retry this stage.")
    text += "\n".join(f"{n}. {step}" for n, step in enumerate(steps, 1))
    text += ("\nBy hand instead: RUNTIME_MANAGER.cmd install-bundle <package folder>, then RUNTIME_MANAGER.cmd to see"
             " each tool. Details: docs/PORTABLE_RUNTIME_NO_ADMIN.md.")
    rejected = [r for r in auto_install_results or [] if r.get("result") == "rejected"]
    if rejected:
        text += "\nA bundle was found but not used: " + "; ".join(f"{r['bundle']}: {r['error']}" for r in rejected)
    return text


# --- agents trying to install tools themselves -------------------------------------------------------------------
INSTALLERS = {"sudo", "su", "apt", "apt-get", "yum", "dnf", "zypper", "apk", "brew", "choco", "winget", "scoop",
              "msiexec", "sdk", "sdkman", "wget", "curl", "aria2c", "invoke-webrequest", "certutil", "bitsadmin",
              "tar", "unzip", "7z", "7za", "gzip", "gunzip", "expand-archive", "setx", "reg", "update-alternatives"}
_EXTRACT = re.compile(r"(?im)^\s*(?:sudo\s+)?(?:apt(?:-get)?|yum|dnf|choco|winget|scoop|brew)\s+install\b"
                      r"|\b(?:wget|curl)\s+(?:-\S+\s+)*https?://"
                      r"|\b(?:tar\s+-?x\w*f|unzip|7za?\s+x)\s+\S*(?:maven|jdk|java|node|gradle|dotnet|openjdk)"
                      r"|Invoke-WebRequest|DownloadFile\(|Expand-Archive")


def install_attempt(argv: Any) -> bool:
    if not isinstance(argv, list) or not argv or not isinstance(argv[0], str):
        return False
    return pr.name_of(Path(argv[0]).name) in INSTALLERS


def install_script(content: str) -> bool:
    """A script whose job is to download, install or unpack a toolchain (extract_maven.sh in the report)."""
    return bool(_EXTRACT.search(content or ""))


BINARY = (".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tar", ".gz", ".xz", ".bz2", ".zip", ".7z", ".rar",
          ".jar", ".war", ".ear", ".class", ".exe", ".dll", ".so", ".dylib", ".msi", ".nupkg", ".whl", ".deb", ".rpm")


def binary_path(path: str) -> str | None:
    """The archive/binary suffix of a path, if write_file was asked to create one from text."""
    low = (path or "").lower()
    return next((s for s in BINARY if low.endswith(s)), None)


TOOLCHAIN = ("java", "javac", "mvn", "gradle", "node", "npm", "npx", "dotnet", "php", "composer")


def missing_tool(output: str) -> str | None:
    """'Command unavailable: mvn: Approved executable not found: mvn' -> 'mvn'."""
    m = re.search(r"Approved executable not found:\s*([\w.+-]+)", output or "")
    if m and pr.name_of(m.group(1)) in TOOLCHAIN:
        return pr.name_of(m.group(1))
    return None


def main(argv: list[str] | None = None) -> int:
    """python -m aai.harness.prereq_gate [report]: which bundle AAI finds, installs it if needed, and what each build
    tool resolves to. The patch installer runs this so the person sees the result at once."""
    import json
    print(f"prereq_gate {VERSION} ({Path(__file__).resolve()})")
    print(f"development_tools: {pr.root()}")
    bundles = find_bundles()
    print("runtime bundles found: " + (", ".join(map(str, bundles)) or "none (looked in the AAI folder, its parent,"
                                                                        " Downloads and Desktop)"))
    for r in auto_install(log=print):
        if r["result"] == "rejected":
            print(f"  NOT used: {r['error']}")
        for line in r.get("log", []):
            print("  " + line)
    report = [pr.probe(exe) for exe in ("java", "javac", "mvn", "node", "npm", "dotnet")]
    for r in report:
        print(f"  {r['tool']:6} {r['status']:12} {r['version'] or '':12} {r['path'] or ''}")
    if "--json" in (argv or sys.argv[1:]):
        print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
