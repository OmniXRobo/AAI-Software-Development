"""Are the npm and NuGet packages of a generated application on this computer?

AAI builds without internet, so every package has to be in a cache. Which packages a generated application needs is fixed: its lock file
and its project files name them, and the generator wrote both. When one is missing, no change of the code can help: the package
AAI_App_Packages_DotNet brings them. Found on a person's PC: the first generated application there stopped at ``npm ci`` with ENOTCACHED, and
three agent tasks emptied the npm cache and wrote files of their own to get past it."""

from __future__ import annotations

import base64
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from .. import proc
from ..generators import output
from . import portable_runtime as pr

# What npm and NuGet say when a package is not in the cache and the network is closed.
_MISSING = re.compile(r"ENOTCACHED|cache mode is 'only-if-cached'|error NU1101\b|error NU1102\b|error NU1301\b")
CLEANERS = {"npm": re.compile(r"^cache (clean|clear|rm|verify)\b"), "dotnet": re.compile(r"^nuget locals\b.*(--clear|-c)\b"),
            "composer": re.compile(r"^(clear-?cache|cc)\b"), "yarn": re.compile(r"^cache clean\b"), "pnpm": re.compile(r"^store prune\b")}

# Settings of the person's own account: they hold for every project, and a wrong one stops the program itself.
SETTINGS = {"npm": re.compile(r"^(set|(config|c) (set|delete|rm|edit|fix))\b"), "pnpm": re.compile(r"^(set|(config|c) (set|delete))\b"),
            "yarn": re.compile(r"^config (set|unset|delete)\b"), "dotnet": re.compile(r"^nuget (add|remove|update|enable|disable) source\b"),
            "composer": re.compile(r"^(?=.*(-g\b|--global\b)).*\bconfig\b")}
_PLACE = {"--prefix", "-C", "--dir", "--cwd"}


def said_missing(text: Any) -> bool:
    """Whether the output of a build says that a package is not on this computer."""
    return isinstance(text, str) and bool(_MISSING.search(text))


def empties_a_cache(argv: list[str]) -> bool:
    """A command that deletes the packages on this computer; without internet they would not come back."""
    return _asks(CLEANERS, argv)


def changes_settings(argv: list[str]) -> bool:
    """A command that changes npm, NuGet or Composer for the whole account of the person. Found on a person's PC: ``npm config set cache null``
    from a task, and npm did not start any more."""
    return _asks(SETTINGS, argv)


def _asks(rules: dict[str, re.Pattern[str]], argv: list[str]) -> bool:
    rule = rules.get(pr.name_of(Path(argv[0]).name)) if argv else None
    words = [a for n, a in enumerate(argv) if n and a not in _PLACE and argv[n - 1] not in _PLACE and not a.startswith("--prefix=")]
    while words and words[0].startswith("--") and words[0] != "--global":
        words.pop(0)
    return bool(rule and rule.search(" ".join(words)))


def _json(path: Path) -> dict[str, Any]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _npm_cache(env: dict[str, str], paths: dict[str, Path]) -> Path | None:
    if env.get("npm_config_cache"):
        return Path(env["npm_config_cache"])
    try:  # a person can have moved it, so npm itself is asked
        done = proc.run(pr.resolve_command(["npm", "config", "get", "cache"], env, paths), env=env, cwd=Path(sys.prefix), timeout=60)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    said = done.stdout.strip().splitlines()
    return Path(said[-1]) if done.returncode == 0 and said else None


def _for_here(entry: dict[str, Any]) -> bool:
    system = {"nt": "win32"}.get(os.name, sys.platform)
    machine = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())
    return all(here in entry[key] for key, here in (("os", system), ("cpu", machine)) if entry.get(key)) and not entry.get("libc")


def _npm(ws: Path, env: dict[str, str], paths: dict[str, Path]) -> list[str]:
    wanted = []
    for place, p in _json(ws / "frontend/package-lock.json").get("packages", {}).items():
        if place and p.get("resolved") and str(p.get("integrity", "")).startswith("sha512-") and _for_here(p) and "musl" not in place:
            digest = base64.b64decode(p["integrity"].split()[0].partition("-")[2]).hex()
            wanted.append((f"{place.rpartition('node_modules/')[2]} {p['version']}", digest))
    cache = _npm_cache(env, paths) if wanted else None
    if cache is None:
        return []
    kept = cache / "_cacache" / "content-v2" / "sha512"
    return [name for name, d in wanted if not os.path.isfile(_long(kept / d[:2] / d[2:4] / d[4:]))]


def _long(path: Path) -> str:
    """Windows refuses paths of more than 259 signs without this prefix, and a cache file has 128 in its name alone."""
    return "\\\\?\\" + str(path.absolute()) if os.name == "nt" else str(path)


def _nuget(ws: Path, env: dict[str, str], paths: dict[str, Path]) -> list[str]:
    """Only with AAI's offline .NET: another SDK may reach a package server of the company."""
    packs = paths["dotnet"].parent / "library-packs" if "dotnet" in paths else None
    if packs is None or not packs.is_dir():
        return []
    feed = env.get("RestoreAdditionalProjectSources")
    there = {f.name.lower() for place in (packs, *([Path(feed)] if feed else [])) for f in place.glob("*.nupkg")}
    kept = Path(env.get("NUGET_PACKAGES") or os.path.join(env.get("USERPROFILE") or env.get("HOME") or Path.home(), ".nuget", "packages"))
    wanted = {(m[1].lower(), m[2]) for name in ("Application/Application.csproj", "Tests/Tests.csproj") if (ws / "backend" / name).is_file()
              for m in re.finditer(r'<PackageReference Include="([^"]+)" Version="([0-9][^"]*)"', (ws / "backend" / name).read_text(encoding="utf-8"))}
    return [f"{n} {v}" for n, v in sorted(wanted) if f"{n}.{v}.nupkg" not in there and not (kept / n / v).is_dir()]


def lacking(ws: Path | None, base_env: dict[str, str] | None = None) -> list[str]:
    """In the words of prereq_gate, or nothing when all packages are here or the application is not made by AAI."""
    if ws is None or not output.record(Path(ws)):
        return []
    env, paths = pr.environment(dict(os.environ) if base_env is None else base_env)
    out = []
    for kind, names in (("npm-packages", _npm(Path(ws), env, paths)), ("nuget-packages", _nuget(Path(ws), env, paths))):
        if names:
            out.append(f"{kind} (missing, version {', '.join(names[:4])}{f' and {len(names) - 4} more' if len(names) > 4 else ''})")
    return out
