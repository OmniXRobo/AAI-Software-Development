"""Put AAI's own Microsoft C++ runtime next to AAI's python.exe, without administrator rights.

onnxruntime (Piper, Whisper) and ctranslate2 need msvcp140.dll 14.40 or later. Windows loads the copy in python.exe's
own folder (runtime\\python) before the one in System32, so copying AAI's runtime there is enough: the Microsoft
Visual C++ Redistributable, which needs an administrator, is not needed. The patch installer runs this with the copy
it carries (from the msvc-runtime 14.51.36231 wheel, licence in VC_RUNTIME_LICENSE.txt).

A file is replaced only when it is missing or older. A DLL in use (the installer's own Python has vcruntime140.dll
loaded) cannot be overwritten on Windows but can be renamed: it is moved aside to ``<name>.old`` first, and old
``.old`` files are removed when they are free.

    python -m aai.prereq.vc_runtime install SOURCE_FOLDER RUNTIME_PYTHON_FOLDER
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Callable

DLLS = ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll", "msvcp140_codecvt_ids.dll",
        "vcruntime140.dll", "vcruntime140_1.dll", "concrt140.dll")


def _version(path: Path) -> str | None:
    from .detector import _file_version
    return _file_version(path)


def _key(v: str | None) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in (v or "").split("."))
    except ValueError:
        return ()


def install(src: Path, dest: Path, *, version: Callable[[Path], str | None] | None = None) -> list[str]:
    version = version or _version
    report = []
    for old in dest.glob("*.dll.old*"):
        try:
            old.unlink()
        except OSError:
            pass
    for name in DLLS:
        s, d = src / name, dest / name
        if not s.is_file():
            report.append(f"{name}: not in the package")
            continue
        new, have = version(s), version(d) if d.is_file() else None
        if d.is_file() and have and _key(have) >= _key(new):
            report.append(f"{name}: already {have}" if have == new else f"{name}: kept {have} (newer)")
            continue
        try:
            try:
                shutil.copy2(s, d)
            except PermissionError:
                aside = d.with_name(f"{name}.old")
                n = 1
                while aside.exists():
                    aside, n = d.with_name(f"{name}.old{n}"), n + 1
                d.rename(aside)  # in use: Windows allows a rename, and the running process keeps its copy
                shutil.copy2(s, d)
            report.append(f"{name}: {have or 'missing'} -> {new}")
        except OSError as e:
            report.append(f"{name}: NOT copied ({e})")
    lic = src / "VC_RUNTIME_LICENSE.txt"
    if lic.is_file():
        try:
            shutil.copy2(lic, dest / lic.name)
        except OSError:
            pass
    return report


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] != "install":
        print(__doc__)
        return 2
    src, dest = Path(argv[1]), Path(argv[2])
    if os.name != "nt":
        print("Not Windows: nothing to do")
        return 0
    lines = install(src, dest)
    for line in lines:
        print("   " + line)
    return 1 if any("NOT copied" in line for line in lines) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
