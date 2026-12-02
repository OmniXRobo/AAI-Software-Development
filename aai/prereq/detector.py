"""Prerequisite Manager (spec sections 44, 94).

Detects tools by running the actual executables and parsing their version output (not by
trusting the registry or environment variables). Each prerequisite is classified as core,
technology-specific or optional, and missing items carry a reason and an approved resolution.
Nothing is installed or reconfigured globally.
"""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from typing import Any

import httpx


@dataclass
class Prereq:
    id: str
    name: str
    category: str  # core | java | dotnet | php | node | python | database | browser | ai | gpu | vcs | optional
    commands: list[list[str]]
    reason: str
    resolution: str
    version_regex: str = r"(\d+\.\d+(?:\.\d+)?)"
    mandatory_for: list[str] = field(default_factory=list)


CATALOG: list[Prereq] = [
    Prereq("git", "Git", "vcs", [["git", "--version"]], "Source control for workspaces and checkpoints.",
           "Install Git for Windows from the approved offline software share.", mandatory_for=["core"]),
    Prereq("java", "Java JDK", "java", [["javac", "-version"], ["java", "-version"]],
           "Compile and run Java projects.", "Install the approved JDK and add its bin folder to PATH, or set the"
                                             " JDK path under Settings > Technology.", mandatory_for=["java"]),
    Prereq("maven", "Apache Maven", "java", [["mvn", "-v"]], "Build Maven projects.",
           "Unzip Maven from the offline share; set its path under Settings > Technology.", mandatory_for=["java"]),
    Prereq("gradle", "Gradle", "java", [["gradle", "--version"]], "Build Gradle projects.",
           "Use the project's gradlew wrapper with an offline distribution.", r"Gradle (\d+\.\d+(?:\.\d+)?)"),
    Prereq("dotnet", ".NET SDK", "dotnet", [["dotnet", "--version"]], "Build .NET projects.",
           "Install the approved .NET SDK (user-level install is supported).", mandatory_for=["dotnet"]),
    Prereq("msbuild", "MSBuild", "dotnet", [["msbuild", "-version"]], "Build .NET Framework solutions.",
           "Install Visual Studio Build Tools from the offline layout."),
    Prereq("php", "PHP", "php", [["php", "--version"]], "Run and test PHP projects.",
           "Unzip the approved PHP build and add it to PATH.", r"PHP (\d+\.\d+\.\d+)", mandatory_for=["php"]),
    Prereq("composer", "Composer", "php", [["composer", "--version"]], "PHP dependency management.",
           "Copy composer.phar from the offline share.", r"Composer (?:version )?(\d+\.\d+\.\d+)"),
    Prereq("node", "Node.js", "node", [["node", "--version"]], "Frontend builds (React/Angular/Vue).",
           "Install the approved Node.js LTS (user-level zip).", r"v?(\d+\.\d+\.\d+)"),
    Prereq("npm", "npm", "node", [["npm", "--version"]], "Frontend package management.",
           "Comes with Node.js; configure the internal registry under Settings > Dependencies."),
    Prereq("python", "Python (for generated projects)", "python", [["python", "--version"], ["python3", "--version"]],
           "Python projects and tools.", "AAI ships its own runtime; this is only for Python projects."),
    Prereq("sqlcmd", "SQL Server command-line tools", "database", [["sqlcmd", "-?"]],
           "SQL Server connectivity checks.", "Install Microsoft ODBC Driver and sqlcmd from the offline share.",
           r"Version (\d+\.\d+(?:\.\d+)?)"),
    Prereq("db2", "IBM DB2 client", "database", [["db2level"]], "IBM DB2 connectivity.",
           "Install the IBM Data Server Driver package from the approved share.", r"v(\d+\.\d+\.\d+)"),
    Prereq("edge", "Microsoft Edge", "browser", [["msedge", "--version"], ["microsoft-edge", "--version"]],
           "Browser for the dashboard and Playwright tests.", "Edge is normally pre-installed on Windows."),
    Prereq("chrome", "Google Chrome", "browser", [["chrome", "--version"], ["google-chrome", "--version"]],
           "Alternative browser for tests.", "Install Chrome from the approved enterprise MSI."),
    Prereq("ollama", "Ollama", "ai", [["ollama", "--version"]], "Local LLM inference engine.",
           "Install Ollama and import models from the offline model package (see INSTALLATION_GUIDE.md).",
           mandatory_for=["core_ai"]),
    Prereq("nvidia", "NVIDIA GPU driver", "gpu", [["nvidia-smi", "--query-gpu=name,driver_version,memory.total",
                                                   "--format=csv,noheader"]],
           "GPU acceleration for local models.", "CPU inference works but is slow; install the NVIDIA driver.",
           r",\s*([\d.]+)\s*,"),
]


def _run(cmd: list[str]) -> tuple[bool, str, str]:
    exe = shutil.which(cmd[0])
    if not exe:
        return False, "", ""
    try:
        p = subprocess.run([exe] + cmd[1:], capture_output=True, text=True, timeout=20,
                           stdin=subprocess.DEVNULL, errors="replace")
        return True, exe, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.TimeoutExpired):
        return False, exe, ""


def detect_one(p: Prereq) -> dict[str, Any]:
    for cmd in p.commands:
        found, path, out = _run(cmd)
        if found:
            m = re.search(p.version_regex, out)
            return {"id": p.id, "name": p.name, "category": p.category, "status": "installed",
                    "version": m.group(1) if m else "unknown", "path": path, "detail": out.strip()[:300],
                    "mandatory_for": p.mandatory_for}
    return {"id": p.id, "name": p.name, "category": p.category, "status": "missing", "version": None,
            "path": None, "reason": p.reason, "resolution": p.resolution, "mandatory_for": p.mandatory_for}


def detect_all(llm_endpoints: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    items = [detect_one(p) for p in CATALOG]
    endpoints = []
    for ep in llm_endpoints or []:
        url = ep["base_url"].rstrip("/") + ("/api/tags" if ep.get("kind") == "ollama" else "/v1/models")
        try:
            r = httpx.get(url, timeout=3, trust_env=False)
            endpoints.append({"id": ep["id"], "url": ep["base_url"], "reachable": r.status_code < 500})
        except httpx.HTTPError as e:
            endpoints.append({"id": ep["id"], "url": ep["base_url"], "reachable": False, "error": type(e).__name__})
    return {
        "system": {"os": platform.system(), "release": platform.release(), "machine": platform.machine(),
                   "python": sys.version.split()[0]},
        "core_ok": sys.version_info >= (3, 11),
        "items": items,
        "llm_endpoints": endpoints,
        "summary": {"installed": sum(i["status"] == "installed" for i in items),
                    "missing": sum(i["status"] == "missing" for i in items)},
    }


def technology_requirements(language: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Prerequisites that become mandatory once a technology is selected for a project."""
    key = {"java": "java", "csharp": "dotnet", ".net": "dotnet", "dotnet": "dotnet", "php": "php"}.get(
        language.lower(), language.lower())
    return [i for i in items if key in i.get("mandatory_for", [])]


def gpu_status() -> dict[str, Any]:
    found, _, out = _run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                          "--format=csv,noheader,nounits"])
    if not found or not out.strip():
        return {"available": False, "gpus": [], "note": "nvidia-smi not found; no NVIDIA GPU detected."}
    gpus = []
    for line in out.strip().splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) >= 5:
            gpus.append({"name": parts[0], "utilization_pct": parts[1], "memory_used_mb": parts[2],
                         "memory_total_mb": parts[3], "temperature_c": parts[4]})
    return {"available": bool(gpus), "gpus": gpus}


def system_resources() -> dict[str, Any]:
    out: dict[str, Any] = {}
    try:
        total, used, free = shutil.disk_usage(".")
        out["disk"] = {"total_gb": round(total / 2**30, 1), "free_gb": round(free / 2**30, 1)}
    except OSError:
        pass
    try:
        import os
        out["cpu_count"] = os.cpu_count()
        if hasattr(os, "getloadavg"):
            out["load_avg"] = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        pass
    return out


def as_dict(p: Prereq) -> dict[str, Any]:
    return asdict(p)
