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
import tarfile
import tempfile
import zipfile

# Canonical layouts in AAI's development_tools folder. Archives can have one top-level folder. Each command lists
# where the official Windows ZIP and the official Linux tar.gz put it (Node and Git differ between the two).
LAYOUT = {
    "jdk": {"java": ("bin/java",), "javac": ("bin/javac",)},
    "maven": {"mvn": ("bin/mvn",)},
    "node": {"node": ("node", "bin/node"), "npm": ("npm", "bin/npm"), "npx": ("npx", "bin/npx")},
    "dotnet": {"dotnet": ("dotnet",)},
    "php": {"php": ("php",)},
    "composer": {"composer": ("composer",)},
    "gradle": {"gradle": ("bin/gradle",)},
    "git": {"git": ("cmd/git", "bin/git")},
    "jmeter": {"jmeter": ("bin/jmeter",)},
}
# Offline dependency caches that a transfer bundle can bring (see runtime_bundle.py): folder under caches/.
CACHES = {"maven": "maven-repository", "npm": "npm-cache", "nuget": "nuget-packages", "nuget-feed": "nuget-feed", "gradle": "gradle-home", "composer": "composer-cache"}
GROUP = {exe: group for group, commands in LAYOUT.items() for exe in commands}
PROBE = {"java": ["-version"], "javac": ["-version"], "mvn": ["-version"],
         "node": ["--version"], "npm": ["--version"], "dotnet": ["--version"],
         "php": ["--version"], "composer": ["--version"], "gradle": ["--version"],
         "git": ["--version"], "msbuild": ["-version"]}
MINIMUM = {"java": 17, "javac": 17, "mvn": 3, "node": 18, "npm": 8, "dotnet": 8,
           "php": 8, "composer": 2}
# These are baseline checks, not complete framework compatibility checks.
def root() -> Path:
    """INSTALL\\development_tools for an installed AAI (sys.prefix is INSTALL\\runtime\\venv); AAI_TOOLS_DIR overrides
    it, for example to keep the tools on a larger user-owned drive. Either way a user folder: no administrator."""
    override = os.environ.get("AAI_TOOLS_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path(sys.prefix).resolve().parent.parent / "development_tools"

def name_of(command: str) -> str:
    return re.sub(r"\.(exe|cmd|bat)$", "", command.lower())

def _candidate(base: Path, stems) -> Path | None:
    suffixes = (".exe", ".cmd", ".bat") if os.name == "nt" else ("",)
    for stem in ((stems,) if isinstance(stems, str) else stems):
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
            paths = {exe: _candidate(d, stems) for exe, stems in commands.items()}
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

def with_feed(env: dict[str, str], caches: Path) -> dict[str, str]:
    """NuGet packages as files: one more source for every restore, beside those that the project and the SDK name. MSBuild reads
    these variables as settings. A package server that does not answer is then a warning, not an error."""
    return env | {"RestoreAdditionalProjectSources": str(caches / CACHES["nuget-feed"]), "RestoreIgnoreFailedSources": "true", "NuGetAudit": "false", "WarningsNotAsErrors": "NU1603;NU1801"}

def with_sound_npm(env: dict[str, str], caches: Path) -> dict[str, str]:
    """npm does not even start when its settings name no real folder for the cache, whatever the environment says. Found on a person's PC after a task
    had run ``npm config set cache null``. Then AAI starts npm without the person's file (it needs none: no internet); the file itself stays as it is."""
    keys = [k for k in env if k.lower() == "npm_config_userconfig"]
    file = Path(env[keys[0]]) if keys else Path(env.get("USERPROFILE" if os.name == "nt" else "HOME") or Path.home()) / ".npmrc"
    try:
        found = re.findall(r"(?m)^\s*cache\s*=\s*[\"']?(.*?)[\"']?\s*$", file.read_text(encoding="utf-8-sig", errors="replace"))
    except OSError:
        return env
    if not found or found[-1].startswith(("~", "${")) or Path(found[-1]).is_absolute():
        return env
    return {k: v for k, v in env.items() if k not in keys} | {"npm_config_userconfig": str(caches / "no-npmrc")}


def environment(base: dict[str, str], folder: Path | None = None) -> tuple[dict[str, str], dict[str, Path]]:
    """The child-process environment: portable tools first on PATH, for this process tree only. Nothing global
    (no registry, no setx, no system PATH) is changed, which is why no administrator right is needed."""
    env = dict(base)
    folder = (folder or root()).resolve()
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
    # Without these, every .NET build leaves build servers running for minutes, which hold the project's files open.
    env["MSBUILDDISABLENODEREUSE"] = "1"
    env["UseSharedCompilation"] = "false"
    if "dotnet" in paths and (paths["dotnet"].parent / "library-packs").is_dir():
        # The offline .NET package: ask an unreachable package server once, not for 20 seconds in every restore.
        env["NUGET_ENABLE_ENHANCED_HTTP_RETRY"] = "true"
        env["NUGET_ENHANCED_MAX_NETWORK_TRY_COUNT"] = "1"
        env["NUGET_ENHANCED_NETWORK_RETRY_DELAY_MILLISECONDS"] = "100"
    env["COMPOSER_DISABLE_NETWORK"] = "1"
    caches = folder / "caches"
    env = with_sound_npm(env, caches)
    if (caches / CACHES["maven"]).is_dir():
        env["AAI_MAVEN_REPO"] = str(caches / CACHES["maven"])  # passed to mvn as -Dmaven.repo.local by resolve_command
    if (caches / CACHES["npm"]).is_dir():
        env["npm_config_cache"] = str(caches / CACHES["npm"])
    if (caches / CACHES["nuget"]).is_dir():
        env["NUGET_PACKAGES"] = str(caches / CACHES["nuget"])
    if (caches / CACHES["nuget-feed"]).is_dir():
        env = with_feed(env, caches)
    if (caches / CACHES["gradle"]).is_dir():
        env["GRADLE_USER_HOME"] = str(caches / CACHES["gradle"])
    if (caches / CACHES["composer"]).is_dir():
        env["COMPOSER_CACHE_DIR"] = str(caches / CACHES["composer"])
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
    extra = []
    if exe == "mvn" and env.get("AAI_MAVEN_REPO") and not any(a.startswith("-Dmaven.repo.local") for a in argv[1:]):
        # An argument, not MAVEN_OPTS: mvn.cmd splits MAVEN_OPTS on spaces, and user folders often contain spaces.
        extra = ["-Dmaven.repo.local=" + env["AAI_MAVEN_REPO"]]
    return [str(p), *extra, *argv[1:]]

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

_RESERVED = re.compile(r"(?i)^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)")
MAX_MEMBERS, MAX_BYTES = 100000, 8 * 1024**3


def _safe_parts(name: str) -> tuple[str, ...]:
    parts = PurePosixPath(name).parts
    if (not parts or name.startswith("/") or "\\" in name or any(
            part in (".", "..") or ":" in part or part.rstrip(" .") != part or _RESERVED.match(part)
            for part in parts)):
        raise ValueError("Unsafe archive member: " + name)
    return parts


def _extract_zip(archive: Path, stage: Path) -> None:
    seen = set()
    with zipfile.ZipFile(archive) as z:
        files = z.infolist()
        if len(files) > MAX_MEMBERS or sum(i.file_size for i in files) > MAX_BYTES:
            raise ValueError("Archive exceeds extraction limits")
        for i in files:
            parts = _safe_parts(i.filename)
            if stat.S_ISLNK(i.external_attr >> 16):
                raise ValueError("Unsafe ZIP member: " + i.filename)
            norm = "/".join(parts).casefold()
            if norm in seen:
                raise ValueError("Duplicate ZIP member: " + i.filename)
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


def _extract_tar(archive: Path, stage: Path) -> None:
    """Official Linux tarballs (JDK, Node, Maven) for the on-premises GPU server. Symbolic links are kept only when
    they are relative and stay inside the tool folder (Node's bin/npm points into lib/); no hard links or devices."""
    seen, total = set(), 0
    links: list[tuple[Path, str]] = []
    with tarfile.open(archive, "r:*") as t:
        for n, m in enumerate(t):
            if n >= MAX_MEMBERS:
                raise ValueError("Archive exceeds extraction limits")
            parts = _safe_parts(m.name.rstrip("/"))
            norm = "/".join(parts).casefold()
            if norm in seen and not m.isdir():  # tar may list a folder twice (Maven's does); a file never
                raise ValueError("Duplicate archive member: " + m.name)
            seen.add(norm)
            p = stage.joinpath(*parts)
            if not p.resolve().is_relative_to(stage):
                raise ValueError("Archive member outside staging")
            if m.isdir():
                p.mkdir(parents=True, exist_ok=True)
            elif m.isfile():
                total += m.size
                if total > MAX_BYTES:
                    raise ValueError("Archive exceeds extraction limits")
                p.parent.mkdir(parents=True, exist_ok=True)
                src = t.extractfile(m)
                with src, p.open("xb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                p.chmod(m.mode & 0o755 or 0o644)
            elif m.issym():
                if m.linkname.startswith("/") or "\\" in m.linkname:
                    raise ValueError("Unsafe symbolic link: " + m.name)
                target = (p.parent / m.linkname).resolve()
                if not target.is_relative_to(stage):
                    raise ValueError("Symbolic link outside the tool folder: " + m.name)
                links.append((p, m.linkname))
            else:
                raise ValueError("Unsupported archive member (hard link or device): " + m.name)
    for p, linkname in links:  # after the files, so every target exists
        p.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(linkname, p)


PHP_EXTENSIONS = ("curl", "fileinfo", "intl", "mbstring", "openssl", "pdo_pgsql", "pdo_sqlite", "pgsql", "sqlite3", "zip")


def _php_settings(folder: Path) -> None:
    """The official PHP archive for Windows comes without php.ini, so nothing of what Laravel needs would be switched on."""
    for exe in folder.rglob("php.exe"):
        have = [e for e in PHP_EXTENSIONS if (exe.parent / "ext" / f"php_{e}.dll").is_file()]
        if have and not (exe.parent / "php.ini").exists():
            (exe.parent / "php.ini").write_text('; Written by AAI.\nextension_dir = "ext"\nmemory_limit = 512M\n' + "".join(f"extension={e}\n" for e in have), encoding="utf-8")


def import_archive(group: str, archive: Path, expected: str, folder: Path | None = None) -> Path:
    """Unpack an IT-approved tool archive (.zip, .tar.gz, .tgz, .tar.xz) into development_tools/<group> after its
    SHA-256 matches. A plain file copy into a user folder: no installer, no administrator, no registry, no download."""
    if group not in LAYOUT:
        raise ValueError("Unknown tool group")
    archive = Path(archive)
    if not re.fullmatch("[a-fA-F0-9]{64}", expected) or _sha(archive) != expected.lower():
        raise ValueError("Archive SHA-256 mismatch; use checksum supplied by IT.")
    name = archive.name.lower()
    if name.endswith(".zip"):
        extract = _extract_zip
    elif name.endswith((".tar.gz", ".tgz", ".tar.xz", ".txz")):
        extract = _extract_tar
    elif group == "composer" and name == "composer.phar":
        def extract(phar: Path, stage: Path) -> None:
            shutil.copyfile(phar, stage / "composer.phar")
    else:
        raise ValueError("Unsupported archive type; use the official .zip (Windows) or .tar.gz/.tar.xz (Linux)")
    folder = (folder or root()).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / group
    if target.exists():
        raise ValueError("Tool group already exists; retain or move it manually before replacing.")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = (Path(tmp) / group).resolve()
        stage.mkdir()
        extract(archive, stage)
        if not any(k in portable_paths(Path(tmp)) for k in LAYOUT[group]):
            raise ValueError("Expected tool executable not found in the archive; check platform and layout.")
        if group == "php":
            _php_settings(stage)
        stage.rename(target)
    return target


def import_zip(group: str, archive: Path, expected: str, folder: Path | None = None) -> Path:
    return import_archive(group, archive, expected, folder)  # V1.0.22 name, kept for existing callers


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
