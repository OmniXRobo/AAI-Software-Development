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
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def create_backup(factory: Any, *, include_workspaces: bool = False, automatic: bool = False) -> Path:
    settings = factory.settings
    out_dir = settings.path("backups")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    suffix = "-auto" if automatic else ""
    target = out_dir / f"aai-backup-{stamp}{suffix}.zip"
    n = 1
    while target.exists():  # two backups in one second: never overwrite
        n += 1
        target = out_dir / f"aai-backup-{stamp}-{n}{suffix}.zip"
    partial = target.with_name(target.name + ".partial")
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
        try:
            with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as z:
                for name, p in files.items():
                    z.write(p, name)
                z.writestr("MANIFEST.json", json.dumps(manifest, indent=2))
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)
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


def _keep_current(dest: Path) -> Path:
    """``<name>.before-restore``: the file as it is now. A SQLite file is copied through SQLite, so transactions that
    are still only in its -wal file are in the copy too."""
    kept = dest.with_name(dest.name + ".before-restore")
    if dest.suffix != ".db":
        shutil.copy2(dest, kept)
        return kept
    partial = kept.with_name(kept.name + ".partial")
    partial.unlink(missing_ok=True)
    try:
        src = sqlite3.connect(str(dest))
        try:
            out = sqlite3.connect(str(partial))
            try:
                src.backup(out)
            finally:
                out.close()
        finally:
            src.close()
        partial.replace(kept)
    except sqlite3.DatabaseError:  # the current file is damaged, which can be why it is being restored
        partial.unlink(missing_ok=True)
        shutil.copy2(dest, kept)
    return kept


def _check_database(path: Path) -> None:
    con = sqlite3.connect(str(path))
    try:
        found = [r[0] for r in con.execute("PRAGMA quick_check(5)").fetchall()]
    except sqlite3.DatabaseError as e:
        found = [str(e)]
    finally:
        con.close()
    if found != ["ok"]:
        raise ValueError("The database in this backup is damaged: " + "; ".join(found)[:300])


def restore_backup(path: Path, home: Path) -> dict[str, Any]:
    """Restore into ``home`` while the service is stopped. The current state is kept as *.before-restore.

    Everything is unpacked and checked beside its destination first; then the files are switched. If a switch fails
    (a file in use, a full disk), the files already switched are put back, so the result is always all or nothing."""
    check = verify_backup(path)
    if not check["ok"]:
        raise ValueError("Backup failed verification: " + "; ".join(check["problems"]))
    home = home.resolve()
    staged: list[tuple[Path, Path]] = []
    switched: list[tuple[Path, Path | None]] = []
    try:
        with zipfile.ZipFile(path) as z:
            for name in json.loads(z.read("MANIFEST.json"))["files"]:
                dest = (home / name).resolve()
                if home not in dest.parents:
                    raise ValueError(f"Unsafe path in backup: {name}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                new = dest.with_name(dest.name + ".restoring")
                staged.append((new, dest))
                with z.open(name) as src, new.open("wb") as out:
                    shutil.copyfileobj(src, out)
                if dest.suffix == ".db":
                    _check_database(new)
        for new, dest in staged:
            kept = _keep_current(dest) if dest.exists() else None
            if dest.suffix == ".db":  # the journal belongs to the file that is being replaced
                for suffix in ("-wal", "-shm"):
                    dest.with_name(dest.name + suffix).unlink(missing_ok=True)
            switched.append((dest, kept))
            new.replace(dest)
    except BaseException:
        for dest, kept in reversed(switched):
            if kept is None:
                dest.unlink(missing_ok=True)
            else:
                shutil.copy2(kept, dest)
        raise
    finally:
        for new, _dest in staged:
            for f in (new, new.with_name(new.name + "-wal"), new.with_name(new.name + "-shm")):
                f.unlink(missing_ok=True)
    return check


def list_backups(settings: Any) -> list[dict[str, Any]]:
    folder = settings.path("backups")
    files = sorted(folder.glob("aai-backup-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True) if folder.is_dir() \
        else []
    return [{"file": p.name, "size": p.stat().st_size, "automatic": "-auto" in p.name,
             "created_at": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")}
            for p in files]


def automatic_backup(factory: Any, now: float | None = None) -> Path | None:
    """Scheduler tick: one checked backup a day (``backups.every_hours``), the newest ``backups.keep`` automatic ones
    kept. Backups made by a person are never deleted."""
    cfg = factory.settings.data.get("backups", {})
    if not cfg.get("automatic", True):
        return None
    folder = factory.settings.path("backups")
    auto = sorted(folder.glob("aai-backup-*-auto.zip"), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []
    now = time.time() if now is None else now
    if auto and now - auto[-1].stat().st_mtime < max(1.0, float(cfg.get("every_hours", 24))) * 3600:
        return None
    made = create_backup(factory, automatic=True)
    check = verify_backup(made)
    if not check["ok"]:
        made.unlink(missing_ok=True)
        raise RuntimeError("The automatic backup failed its check: " + "; ".join(check["problems"])[:300])
    for old in (auto + [made])[:-max(1, int(cfg.get("keep", 7)))]:
        old.unlink(missing_ok=True)
    return made
