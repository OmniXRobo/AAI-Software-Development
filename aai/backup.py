"""Backup and restore (spec section 93).

A backup is a zip with the database (consistent SQLite online backup), configuration and agent
overrides, plus ``MANIFEST.json`` holding SHA-256 checksums. ``verify`` checks integrity;
``restore`` verifies first and refuses a damaged backup. Secrets are NOT included; they stay in
the OS credential store. Workspaces can be included on request.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def create_backup(factory: Any, *, include_workspaces: bool = False) -> Path:
    settings = factory.settings
    out_dir = settings.path("backups")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = out_dir / f"aai-backup-{stamp}.zip"
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        files: dict[str, Path] = {}
        name = getattr(factory.db, "backup_name", "aai.db")
        db_copy = tmpdir / name
        factory.db.backup_to(db_copy)
        files[f"data/{name}"] = db_copy
        for rel in ("config/aai.json", "config/agents.json"):
            p = settings.home / rel
            if p.exists():
                files[rel] = p
        if include_workspaces:
            ws = settings.path("workspaces")
            for p in ws.rglob("*"):
                if p.is_file() and ".git" not in p.parts:
                    files["workspaces/" + p.relative_to(ws).as_posix()] = p
        manifest = {"product": "AAI Software Factory", "version": __version__, "created": stamp,
                    "files": {name: _sha(p) for name, p in files.items()}}
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            for name, p in files.items():
                z.write(p, name)
            z.writestr("MANIFEST.json", json.dumps(manifest, indent=2))
    factory.audit.record(actor="system", actor_type="system", action="backup.create", target=target.name)
    return target


def verify_backup(path: Path) -> dict[str, Any]:
    problems = []
    with zipfile.ZipFile(path) as z:
        manifest = json.loads(z.read("MANIFEST.json"))
        for name, expected in manifest["files"].items():
            try:
                actual = hashlib.sha256(z.read(name)).hexdigest()
            except KeyError:
                problems.append(f"missing {name}")
                continue
            if actual != expected:
                problems.append(f"checksum mismatch {name}")
    return {"ok": not problems, "problems": problems, "version": manifest.get("version"),
            "files": len(manifest["files"])}


def restore_backup(path: Path, home: Path) -> dict[str, Any]:
    """Restore into ``home`` while the service is stopped. The current state is kept as *.before-restore."""
    check = verify_backup(path)
    if not check["ok"]:
        raise ValueError("Backup failed verification: " + "; ".join(check["problems"]))
    with zipfile.ZipFile(path) as z:
        for name in json.loads(z.read("MANIFEST.json"))["files"]:
            dest = (home / name).resolve()
            if home.resolve() not in dest.parents:
                raise ValueError(f"Unsafe path in backup: {name}")
            if dest.exists():
                shutil.copy2(dest, dest.with_name(dest.name + ".before-restore"))
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(z.read(name))
            for suffix in ("-wal", "-shm"):
                stale = dest.with_name(dest.name + suffix)
                if stale.exists():
                    stale.unlink()
    return check
