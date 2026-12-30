"""Writes a generated application into a project folder and protects what people changed there.

``.aai/generator.json`` in the project holds the checksum of every generated file. When the application is generated again:

* a file that is as AAI wrote it, is replaced;
* a file that a person changed stays, and the new version is written beside it as ``<name>.aai-new``;
* a file of the person (``own``) is written once and never touched again;
* a generated file that is no longer needed is deleted, unless a person changed it."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ..storage.files import write_whole

RECORD = ".aai/generator.json"
BLUEPRINT = ".aai/blueprint.json"


def checksum(data: bytes) -> str:
    # Git on Windows can change line ends; that is no change by a person.
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def _inside(root: Path, name: str) -> Path:
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"{name} is outside the project folder.")
    return path


def record(root: Path) -> dict[str, Any] | None:
    """What was generated here before, None when nothing was."""
    try:
        found = json.loads((root / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) and isinstance(found.get("files"), dict) else None


def last_blueprint(root: Path) -> dict[str, Any] | None:
    try:
        return json.loads((root / BLUEPRINT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def forget(root: Path, name: str) -> None:
    """The next ``write`` makes this file again, also one that belongs to a person."""
    found = record(root)
    if found and found["files"].pop(name, None) is not None:
        write_whole(root / RECORD, json.dumps(found, ensure_ascii=False, indent=1))


def plan(root: Path, files: dict[str, bytes], own: Iterable[str] = ()) -> dict[str, list[str]]:
    """What ``write`` would do. Nothing is changed."""
    known, mine = (record(root) or {"files": {}})["files"], set(own)
    out: dict[str, list[str]] = {k: [] for k in ("new", "changed", "same", "kept", "removed", "kept_old")}
    for name, data in files.items():
        path = _inside(root, name)
        if not path.is_file():
            out["same" if name in mine and name in known else "new"].append(name)  # a person deleted the own file: it stays away
            continue
        now = checksum(path.read_bytes())
        if name in mine or now == checksum(data):
            out["same"].append(name)
        elif known.get(name) == now:
            out["changed"].append(name)
        else:
            out["kept"].append(name)
    for name, was in known.items():
        path = _inside(root, name)
        if name not in files and path.is_file():
            out["removed" if checksum(path.read_bytes()) == was else "kept_old"].append(name)
    return out


def write(root: Path, files: dict[str, bytes], own: Iterable[str], facts: dict[str, Any], blueprint: dict[str, Any]) -> dict[str, list[str]]:
    todo = plan(root, files, own)
    for name in [*todo["new"], *todo["changed"]]:
        path = _inside(root, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(files[name])
        if os.name != "nt" and name.endswith(".sh"):
            path.chmod(0o755)
    for name in todo["kept"]:
        _inside(root, f"{name}.aai-new").write_bytes(files[name])
    for name in todo["removed"]:
        _inside(root, name).unlink()
    (root / ".aai").mkdir(parents=True, exist_ok=True)
    write_whole(root / BLUEPRINT, json.dumps(blueprint, ensure_ascii=False, indent=1))
    write_whole(root / RECORD, json.dumps({**facts, "own": sorted(own), "files": {n: checksum(files[n]) for n in sorted(files)}}, ensure_ascii=False, indent=1))
    return todo
