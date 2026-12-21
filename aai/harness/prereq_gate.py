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
import threading
from pathlib import Path
from typing import Any, Callable

from . import portable_runtime as pr

PREFIX = "Missing or incompatible build prerequisites"
MANIFEST = "TRANSFER_MANIFEST.json"
# Folder names the portable runtime ZIP is published under (AAI_Portable_Runtime_Windows_x64 in V1.0.25).
BUNDLE_NAME = re.compile(r"(?i)^(aai[_ -]?)?(portable[_ -]?runtime|runtime[_ -]?bundle)")
_lock = threading.Lock()
_tried: dict[str, str] = {}  # bundle folder -> outcome, so a broken bundle is not re-verified on every task


def is_prereq_error(text: Any) -> bool:
    return isinstance(text, str) and text.startswith(PREFIX)


def install_root() -> Path:
    """The AAI install folder (development_tools lives in it)."""
    return pr.root().parent


def find_bundles(bases: list[Path] | None = None) -> list[Path]:
    """Transfer bundles placed next to AAI: the AAI folder, its parent (where people unpack downloads beside the
    installer) and AAI_RUNTIME_BUNDLE. A folder counts if it holds TRANSFER_MANIFEST.json and archives/, directly or
    one folder down (a ZIP unpacked "into a folder of the same name" nests it once). Nothing is searched deeper."""
    if bases is None:
        bases = []
        env = os.environ.get("AAI_RUNTIME_BUNDLE", "").strip()
        if env:
            bases.append(Path(env).expanduser())
        home = install_root()
        bases += [home, home.parent]
    found: list[Path] = []

    def ok(d: Path) -> bool:
        return (d / MANIFEST).is_file() and (d / "archives").is_dir() and not d.is_symlink()

    for base in bases:
        try:
            base = base.resolve()
            if not base.is_dir():
                continue
            candidates = [base] + sorted((c for c in base.iterdir() if c.is_dir() and BUNDLE_NAME.match(c.name)),
                                         key=lambda c: c.name)
        except OSError:
            continue
        for c in candidates:
            for d in (c, *(sorted(x for x in c.iterdir() if x.is_dir() and BUNDLE_NAME.match(x.name))
                           if c != base and c.is_dir() else ())):
                if ok(d) and d not in found:
                    found.append(d)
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


def check(commands: list[list[str]], base_env: dict[str, str] | None = None, *,
          auto: bool = True, bases: list[Path] | None = None) -> dict[str, Any]:
    """Preflight for the build tools these commands need. ``missing`` is empty when the build can run."""
    reports = pr.preflight(commands, base_env)
    missing = _missing(reports)
    installed: list[dict[str, Any]] = []
    if missing and auto:
        installed = auto_install(bases=bases)
        if any(i["result"] == "installed" for i in installed):
            reports = pr.preflight(commands, base_env)
            missing = _missing(reports)
    return {"missing": missing, "tools": reports, "auto_install": installed}


def guidance(missing: list[str], auto_install_results: list[dict[str, Any]] | None = None) -> str:
    """The message a person reads on the task and on the pipeline stage."""
    text = (f"{PREFIX}: {', '.join(missing)}. This is the PC's build environment, not the code, so no agent is"
            " asked to fix it (agents cannot install tools). No administrator needed:\n"
            "1. Copy the portable runtime bundle (AAI_Portable_Runtime_Windows_x64) to this PC and unpack it next to"
            " the AAI folder; AAI finds it there on the next Retry. Or run:\n"
            "   RUNTIME_MANAGER.cmd verify-bundle <bundle folder>\n"
            "   RUNTIME_MANAGER.cmd install-bundle <bundle folder>\n"
            "2. RUNTIME_MANAGER.cmd  (each tool should say installed, from development_tools)\n"
            "3. Retry this stage. Details: docs/PORTABLE_RUNTIME_NO_ADMIN.md.")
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
