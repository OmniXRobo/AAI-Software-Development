"""Approved, installation-local development tool resolution and preflight.
No installation privilege, network download, global PATH change or policy override.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

# Canonical layouts in AAI's development_tools folder. ZIPs can have one top-level folder.
LAYOUT = {
    "jdk": {"java": "bin/java", "javac": "bin/javac"},
    "maven": {"mvn": "bin/mvn"},
    "node": {"node": "node", "npm": "npm", "npx": "npx"},
    "dotnet": {"dotnet": "dotnet"},
    "php": {"php": "php"},
    "composer": {"composer": "composer"},
    "gradle": {"gradle": "bin/gradle"},
    "git": {"git": "cmd/git"},
}
GROUP = {exe: group for group, commands in LAYOUT.items() for exe in commands}
PROBE = {"java": ["-version"], "javac": ["-version"], "mvn": ["-version"],
         "node": ["--version"], "npm": ["--version"], "dotnet": ["--version"],
         "php": ["--version"], "composer": ["--version"], "gradle": ["--version"],
         "git": ["--version"], "msbuild": ["-version"]}
MINIMUM = {"java": 17, "javac": 17, "mvn": 3, "node": 18, "npm": 8, "dotnet": 8,
           "php": 8, "composer": 2}
# These are baseline checks, not complete framework compatibility checks.
def root() -> Path:
    return Path(sys.prefix).resolve().parent.parent / "development_tools"

def name_of(command: str) -> str:
    return re.sub(r"\.(exe|cmd|bat)$", "", command.lower())

def _candidate(base: Path, stem: str) -> Path | None:
    suffixes = (".exe", ".cmd", ".bat") if os.name == "nt" else ("",)
    for suffix in suffixes:
        p = base / (stem + suffix)
        if p.is_file() and (os.name == "nt" or os.access(p, os.X_OK)):
            if p.resolve().is_relative_to(base.resolve()):
                return p.resolve()
    return None

def portable_paths(folder: Path | None = None) -> dict[str, Path]:
    folder = (folder or root()).resolve()
    found = {}
    for group, commands in LAYOUT.items():
        base = folder / group
        if not base.is_dir() or base.is_symlink() or not base.resolve().is_relative_to(folder):
            continue
        dirs = [base, *sorted((p for p in base.iterdir() if p.is_dir() and not p.is_symlink()), key=str)]
        # Only a complete single distribution supplies that group's tools.
        for d in dirs:
            paths = {exe: _candidate(d, stem) for exe, stem in commands.items()}
            if group == "node" and paths["node"] and paths["npm"]:
                pass
            elif group == "composer" and not paths["composer"]:
                phar = d / "composer.phar"
                if phar.is_file() and phar.resolve().is_relative_to(d.resolve()):
                    paths["composer"] = phar.resolve()
            if all(paths.get(k) for k in (("node", "npm") if group == "node" else commands)):
                found.update({k: v for k, v in paths.items() if v})
                break
    return found

def environment(base: dict[str, str], folder: Path | None = None) -> tuple[dict[str, str], dict[str, Path]]:
    env = dict(base)
    paths = portable_paths(folder)
    dirs = list(dict.fromkeys(str(p.parent) for p in paths.values()))
    key = next((k for k in env if k.upper() == "PATH"), "PATH")
    env[key] = os.pathsep.join(dirs + [env.get(key, os.defpath)])
    if key != "PATH":
        env["PATH"] = env.pop(key)
    for exe, variable, home in (("java", "JAVA_HOME", 1), ("mvn", "MAVEN_HOME", 1),
                                 ("gradle", "GRADLE_HOME", 1), ("dotnet", "DOTNET_ROOT", 0)):
        if exe in paths:
            env[variable] = str(paths[exe].parents[home])
    # Preserve configured dependency locations; prevent npm from fetching remote packages.
    env["npm_config_offline"] = "true"
    env["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
    env["DOTNET_NOLOGO"] = "1"
    env["COMPOSER_DISABLE_NETWORK"] = "1"
    return env, paths

def resolve_command(argv: list[str], env: dict[str, str], paths: dict[str, Path]) -> list[str]:
    exe = name_of(argv[0])
    if exe not in GROUP and exe not in PROBE:
        return argv
    p = paths.get(exe)
    if p is None:
        if exe in ("java", "javac") and env.get("JAVA_HOME"):
            p = _candidate(Path(env["JAVA_HOME"]), "bin/" + exe)
        if p is None:
            p = shutil.which(argv[0], path=env.get("PATH", os.defpath))
    if not p:
        raise FileNotFoundError("Approved executable not found: " + exe)
    p = Path(p).resolve()
    if p.suffix.lower() == ".phar":
        php = paths.get("php") or shutil.which("php", path=env.get("PATH", os.defpath))
        if not php:
            raise FileNotFoundError("PHP required for Composer PHAR")
        return [str(php), str(p), *argv[1:]]
    if p.suffix.lower() in (".cmd", ".bat") and any(re.search(r'[&|<>^%!\r\n"]', a) for a in argv[1:]):
        raise ValueError("Unsafe batch-file argument; use ordinary arguments without shell metacharacters.")
    return [str(p), *argv[1:]]

def probe(exe: str, base: dict[str, str] | None = None, folder: Path | None = None) -> dict:
    result = {"tool": exe, "path": None, "status": "missing", "version": None, "detail": ""}
    try:
        env, paths = environment(dict(os.environ) if base is None else base, folder)
        argv = resolve_command([exe, *PROBE[exe]], env, paths)
        result["path"] = argv[1] if exe == "composer" and len(argv) == 3 else argv[0]
        # Run away from generated projects; executable is not sourced from a workspace.
        proc = subprocess.run(argv, env=env, cwd=str(Path(sys.prefix).resolve()), shell=False,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=15)
        out = (proc.stdout + "\n" + proc.stderr).strip()
        result["detail"] = out[:400]
        if proc.returncode:
            result["status"] = "probe_failed"
            return result
        pattern = {"java": r'version\s+"(\d+(?:\.\d+)*)', "javac": r'javac\s+(\d+(?:\.\d+)*)',
                   "mvn": r'Maven\s+(\d+(?:\.\d+)*)', "php": r'PHP\s+(\d+(?:\.\d+)*)',
                   "composer": r'Composer\s+(?:version\s+)?(\d+(?:\.\d+)*)',
                   "node": r'\bv?(\d+\.\d+(?:\.\d+)*)', "gradle": r'Gradle\s+(\d+(?:\.\d+)*)', "git": r'git version\s+(\d+(?:\.\d+)*)'}
        m = re.search(pattern.get(exe, r'\b(\d+\.\d+(?:\.\d+)*)'), out)
        if not m:
            result["status"] = "probe_failed"
            return result
        version = m.group(1)
        major = int(version.split(".")[1] if version.startswith("1.") and exe in ("java", "javac") else version.split(".")[0])
        result.update(version=version, status="outdated" if major < MINIMUM.get(exe, 0) else "installed")
        if exe == "mvn":
            j = re.search(r"Java version:\s*(\d+)(?:\.(\d+))?", out, re.I)
            if not j or (int(j.group(2) or 0) if j.group(1) == "1" else int(j.group(1))) < 17:
                result["status"] = "outdated"
                result["detail"] += " | Maven must use Java 17+."
    except FileNotFoundError:
        pass
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        result.update(status="probe_failed", detail=str(e)[:400])
    return result

def required_tools(commands: list[list[str]]) -> list[str]:
    required = set()
    for argv in commands:
        if not argv:
            continue
        exe = name_of(argv[0])
        required.update({"mvn": {"java", "javac", "mvn"}, "gradle": {"java", "javac", "gradle"},
                         "npm": {"node", "npm"}, "npx": {"node", "npm"}, "composer": {"php", "composer"}}.get(exe, {exe} if exe in PROBE else set()))
    return sorted(required)

def preflight(commands: list[list[str]], base=None) -> list[dict]:
    return [probe(exe, base) for exe in required_tools(commands)]

def source_only(task_id) -> bool:
    # Explicit operator selection; no model instruction changes the execution mode.
    if not isinstance(task_id, int) or task_id < 1:
        return False
    return (root() / "modes" / f"{task_id}.source-only").is_file()

def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def import_zip(group: str, archive: Path, expected: str, folder: Path | None = None) -> Path:
    if group not in LAYOUT:
        raise ValueError("Unknown tool group")
    if not re.fullmatch("[a-fA-F0-9]{64}", expected) or _sha(archive) != expected.lower():
        raise ValueError("Archive SHA-256 mismatch; use checksum supplied by IT.")
    folder = (folder or root()).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / group
    if target.exists():
        raise ValueError("Tool group already exists; retain or move it manually before replacing.")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / group
        stage.mkdir()
        seen = set()
        with zipfile.ZipFile(archive) as z:
            files = z.infolist()
            if len(files) > 100000 or sum(i.file_size for i in files) > 8 * 1024**3:
                raise ValueError("Archive exceeds extraction limits")
            for i in files:
                name = i.filename
                parts = PurePosixPath(name).parts
                if (not parts or name.startswith("/") or "\\" in name or any(
                        part in (".", "..") or ":" in part or part.rstrip(" .") != part or
                        re.match(r"(?i)^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", part)
                        for part in parts) or stat.S_ISLNK(i.external_attr >> 16)):
                    raise ValueError("Unsafe ZIP member: " + name)
                norm = "/".join(parts).casefold()
                if norm in seen:
                    raise ValueError("Duplicate ZIP member: " + name)
                seen.add(norm)
                p = stage.joinpath(*parts)
                if not p.resolve().is_relative_to(stage):
                    raise ValueError("ZIP member outside staging")
                if i.is_dir():
                    p.mkdir(parents=True, exist_ok=True)
                else:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(i) as src, p.open("xb") as dst:
                        shutil.copyfileobj(src, dst, 1024 * 1024)
                    if os.name != "nt":
                        p.chmod((i.external_attr >> 16) & 0o777 or 0o644)
        if not any(k in portable_paths(Path(tmp)) for k in LAYOUT[group]):
            raise ValueError("Expected tool executable not found in ZIP; check platform and layout.")
        stage.rename(target)
    return target

def handoff(workspace: Path, file_list: Path, verify_json: Path, destination: Path):
    """Create a local, explicitly selected source handoff. Never submit or execute remotely."""
    workspace = workspace.resolve()
    files = json.loads(file_list.read_text(encoding="utf-8"))
    commands = json.loads(verify_json.read_text(encoding="utf-8"))
    if not isinstance(files, list) or not files or not all(isinstance(f, str) for f in files):
        raise ValueError("File list must be a nonempty JSON array of reviewed relative file paths")
    if (not isinstance(commands, list) or not commands or
        not all(isinstance(c, list) and c and all(isinstance(a, str) for a in c) for c in commands)):
        raise ValueError("Verification commands must be a nonempty JSON array of argv arrays")
    if destination.exists():
        raise ValueError("Destination must be a new ZIP")
    entries = {}
    for filename in files:
        relative = PurePosixPath(filename)
        if (relative.is_absolute() or "\\" in filename or ":" in filename or ".." in relative.parts or
            not relative.parts or relative.parts[0].casefold() == "_aai_handoff"):
            raise ValueError("Unsafe source path: " + filename)
        path = workspace.joinpath(*relative.parts)
        resolved = path.resolve()
        if not resolved.is_relative_to(workspace) or not path.is_file() or path.is_symlink():
            raise ValueError("Only regular files within workspace: " + filename)
        if any(part.casefold() in {".git", ".env", ".ssh", "node_modules", "target", "vendor", ".venv"} or
               part.casefold().startswith(".env.") for part in relative.parts) or path.suffix.lower() in {".pem", ".pfx", ".key", ".p12"}:
            raise ValueError("Do not export credentials or generated dependencies: " + filename)
        name = relative.as_posix()
        if name.casefold() in entries:
            raise ValueError("Duplicate source path: " + filename)
        entries[name.casefold()] = (name, path)
    if sum(path.stat().st_size for _, path in entries.values()) > 512 * 1024**2:
        raise ValueError("Handoff exceeds 512 MiB source limit")
    destination = destination.resolve()
    if destination.is_relative_to(workspace):
        raise ValueError("Choose a handoff ZIP outside the project workspace")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        archive = Path(tmp) / "handoff.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            hashes = {}
            for name, path in entries.values():
                data = path.read_bytes()
                hashes[name] = hashlib.sha256(data).hexdigest()
                z.writestr(name, data)
            z.writestr("_aai_handoff/manifest.json", json.dumps({
                "status": "UNVERIFIED", "files": hashes, "verify_commands": commands,
                "note": "Review the files and commands. Run on an approved build worker; retain actual logs. This ZIP is not evidence of success."
            }, indent=2))
        archive.rename(destination)
    return destination

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="action", required=True)
    sub.add_parser("report")
    sub.add_parser("folder")
    imp = sub.add_parser("import")
    imp.add_argument("group", choices=sorted(LAYOUT))
    imp.add_argument("archive", type=Path)
    imp.add_argument("sha256")
    remote = sub.add_parser("handoff")
    remote.add_argument("workspace", type=Path)
    remote.add_argument("file_list", type=Path)
    remote.add_argument("verify_json", type=Path)
    remote.add_argument("destination", type=Path)
    for action in ("source-only", "local"):
        p = sub.add_parser(action)
        p.add_argument("task", type=int)
    a = ap.parse_args()
    if a.action == "report":
        print(json.dumps([probe(k) for k in PROBE], indent=2))
    elif a.action == "folder":
        print(root())
    elif a.action == "import":
        print("Imported approved ZIP:", import_zip(a.group, a.archive, a.sha256))
    elif a.action == "handoff":
        print("Created UNVERIFIED local handoff:", handoff(a.workspace, a.file_list, a.verify_json, a.destination))
    else:
        if a.task < 1:
            ap.error("Task ID must be positive")
        mode = root() / "modes" / f"{a.task}.source-only"
        if a.action == "source-only":
            mode.parent.mkdir(parents=True, exist_ok=True)
            mode.touch()
            print("Source-only task: verification will remain blocked until local checks pass.")
        else:
            mode.unlink(missing_ok=True)
            print("Local verification required for task", a.task)

if __name__ == "__main__":
    main()
