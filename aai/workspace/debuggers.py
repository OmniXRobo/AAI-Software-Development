"""Find the debuggers for .NET and PHP. Java's (jdb) is part of every JDK and Python's is ``pydebug.py``.

* .NET: netcoredbg (MIT licence), a program that speaks the Debug Adapter Protocol.
* PHP: Xdebug (Xdebug licence), an extension that must fit the version of PHP.

Both come with AAI: the installer brings them in ``debugger_files`` beside this file, the upgrade puts them into
``development_tools/debuggers``. netcoredbg is unpacked there when it is needed first. Newer ones can be put there by hand; a
netcoredbg on the PATH and the Xdebug of PHP itself are used too. Nothing is downloaded."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import zipfile
from pathlib import Path

from ..harness.portable_runtime import environment, resolve_command, root

CARRIED = Path(__file__).with_name("debugger_files")
_lock = threading.Lock()
NAMES = {"dotnet": "netcoredbg", "php": "Xdebug"}


class MissingDebugger(ValueError):
    pass


def folder() -> Path:
    return root() / "debuggers"


def netcoredbg() -> Path | None:
    name = "netcoredbg.exe" if os.name == "nt" else "netcoredbg"
    found = sorted(p for p in folder().glob(f"netcoredbg*/**/{name}") if p.is_file() and ".part" not in str(p)) if folder().is_dir() else []
    by_hand = [p for p in found if not re.fullmatch(r"netcoredbg-.*-win64", p.relative_to(folder()).parts[0])]
    if by_hand:
        return by_hand[-1]
    carried = sorted((z for base in (CARRIED, folder()) for z in base.glob("netcoredbg-*-win64.zip")), key=lambda z: z.name) if os.name == "nt" else []
    if carried:
        with _lock:
            place = folder() / carried[-1].stem
            if not place.is_dir():
                part = place.with_name(place.name + ".part")
                shutil.rmtree(part, ignore_errors=True)
                part.mkdir(parents=True)
                with zipfile.ZipFile(carried[-1]) as z:
                    z.extractall(part)  # nosec B202 - a file of AAI's own package, which is checked at installation
                os.replace(part, place)
        return next(iter(place.glob(f"**/{name}")), None)
    on_path = shutil.which("netcoredbg")
    return Path(on_path).resolve() if on_path else None


def php_facts(base: dict[str, str]) -> dict[str, str]:
    """Version, thread safety and Xdebug of the PHP that runs the projects."""
    env, paths = environment(base)
    code = "echo PHP_MAJOR_VERSION.'.'.PHP_MINOR_VERSION, ' ', ZEND_THREAD_SAFE ? 'ts' : 'nts', ' ', phpversion('xdebug') ?: '-', ' ', PHP_INT_SIZE * 8;"
    out = subprocess.run(resolve_command(["php", "-r", code], env, paths), env=env, capture_output=True, text=True, errors="replace", timeout=30,
                         stdin=subprocess.DEVNULL).stdout
    m = re.search(r"(\d+\.\d+) (ts|nts) (\S+) (\d+)\s*$", out)
    if not m:
        raise MissingDebugger("PHP did not start: " + out.strip()[:200])
    return {"version": m[1], "threads": m[2], "xdebug": "" if m[3] == "-" else m[3], "bits": m[4]}


def xdebug_file(facts: dict[str, str]) -> Path | None:
    """The Xdebug extension that fits this PHP, for example php_xdebug-3.5.0-8.3-nts-vs16-x86_64.dll."""
    if facts["bits"] != "64":
        return None
    for base in (folder(), CARRIED):
        found = sorted(base.glob(f"**/*xdebug-*-{facts['version']}-{facts['threads']}-*x86_64*{'.dll' if os.name == 'nt' else '.so'}")) if base.is_dir() else []
        if found:
            return found[-1]
    return None


def missing(language: str, base: dict[str, str] | None = None) -> str:
    """The name of the debugger that this language needs and that is not here, or ''."""
    if language == "dotnet":
        return "" if netcoredbg() else NAMES["dotnet"]
    if language == "php":
        try:
            facts = php_facts(base if base is not None else dict(os.environ))
        except (OSError, ValueError, subprocess.SubprocessError):
            return NAMES["php"]
        return "" if facts["xdebug"] or xdebug_file(facts) else f"{NAMES['php']} for PHP {facts['version']} ({facts['threads']})"
    return ""


def how(name: str) -> str:
    return f"The debugger {name} is not on this computer. Put it into {folder()} and try again. Without it, use Start or Test and read the output."
