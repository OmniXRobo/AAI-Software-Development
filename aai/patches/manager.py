"""Offline patch and update manager (spec 32).

Future updates arrive as ``AAI_Software_Factory_Patch_NNN.zip`` with ``patch.json`` at the root::

    {"patch": 1, "title": "...", "requires": {"min_version": "1.0.0", "max_version": "1.0.99"},
     "sets_version": "1.0.1",
     "components": [{"type": "agent|platform|model_adapter|technology_adapter|security|migration|feature|bugfix",
                     "description": "..."}],
     "files": {"aai/agents/catalog.py": "<sha256>", ...},      # added or replaced, under files/ in the zip
     "delete": ["aai/old_module.py"],
     "has_migrations": false}

Checks before anything changes:

* the zip's SHA-256 must equal the checksum published with the patch (typed in by the administrator, or the
  ``.sha256`` file delivered beside it): this is what makes the patch authentic, so the checksum must come through
  the organisation's approved channel, not from the zip itself;
* every file's SHA-256 must match the manifest, and only paths under ``aai/``, ``installer/scripts/`` or ``docs/``
  may be written (no absolute paths, no ``..``);
* patches are applied in order (NNN = last applied + 1) and only to the versions they name;
* Python files must compile.

Applying (with the service stopped: ``aai patch apply``) first takes a data backup and a copy of every file it
replaces, then writes the files. Database migrations run when AAI starts. ``aai patch rollback`` puts the copied
files back and removes added ones; when the patch had database migrations, the data backup is restored too.
Projects, settings, meetings, identities and knowledge live in the data folder and are not touched by a patch.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from .. import __version__
from ..storage.db import Database, dumps, loads, now_iso

NAME_RX = re.compile(r"^AAI_Software_Factory_Patch_(\d{3})\.zip$")
ALLOWED_ROOTS = ("aai/", "installer/scripts/", "docs/")
TYPES = {"agent", "platform", "model_adapter", "technology_adapter", "security", "migration", "feature", "bugfix"}
MAX_ZIP = 500 * 1024 * 1024


class PatchError(ValueError):
    pass


def _ver(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v.split("-")[0])[:3]) or (0,)


def install_root() -> Path:
    return Path(__file__).resolve().parents[2]


class PatchManager:
    def __init__(self, db: Database, *, home: Path, audit: Any, root: Path | None = None,
                 current_version: str = __version__) -> None:
        self.db, self.home, self.audit = db, home, audit
        self.root = root or install_root()
        self.version = current_version
        self.store = home / "patches"

    def history(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM patches ORDER BY id DESC")
        for r in rows:
            r["manifest"] = loads(r["manifest"], {})
        return rows

    def last_applied(self) -> int:
        row = self.db.one("SELECT MAX(CAST(version AS INTEGER)) AS n FROM patches WHERE status='applied'")
        return int(row["n"] or 0)

    def effective_version(self) -> str:
        row = self.db.one("SELECT manifest FROM patches WHERE status='applied' ORDER BY id DESC LIMIT 1")
        return (loads(row["manifest"], {}).get("sets_version") if row else None) or self.version

    # ------------------------------------------------------------------ verify
    def verify(self, zip_path: Path, expected_sha256: str) -> dict[str, Any]:
        m = NAME_RX.match(zip_path.name)
        if not m:
            raise PatchError("The file must be named AAI_Software_Factory_Patch_NNN.zip")
        if zip_path.stat().st_size > MAX_ZIP:
            raise PatchError("The patch is larger than 500 MB")
        expected = expected_sha256.strip().lower().split()[0] if expected_sha256.strip() else ""
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise PatchError("Enter the SHA-256 checksum published with the patch (64 hex characters)")
        actual = hashlib.sha256(zip_path.read_bytes()).hexdigest()
        if actual != expected:
            raise PatchError("The patch checksum does not match the published checksum: do not install it")
        problems: list[str] = []
        with zipfile.ZipFile(zip_path) as z:
            try:
                man = json.loads(z.read("patch.json"))
            except (KeyError, ValueError) as e:
                raise PatchError(f"patch.json is missing or invalid ({e})") from None
            number = int(m.group(1))
            if man.get("patch") != number:
                problems.append(f"patch.json says patch {man.get('patch')}, the file name says {number}")
            if number != self.last_applied() + 1:
                problems.append(f"Patches are applied in order: the next one is {self.last_applied() + 1:03d}")
            req = man.get("requires") or {}
            cur = _ver(self.effective_version())
            if req.get("min_version") and cur < _ver(req["min_version"]):
                problems.append(f"Needs AAI {req['min_version']} or later (this is {self.effective_version()})")
            if req.get("max_version") and cur > _ver(req["max_version"]):
                problems.append(f"Made for AAI up to {req['max_version']} (this is {self.effective_version()})")
            comps = man.get("components") or []
            if not comps or any(c.get("type") not in TYPES for c in comps):
                problems.append(f"components must list what changes, each with a type of {sorted(TYPES)}")
            names = set(z.namelist())
            files = man.get("files") or {}
            for rel, sha in files.items():
                pp = PurePosixPath(rel)
                if pp.is_absolute() or ".." in pp.parts or not rel.startswith(ALLOWED_ROOTS) or "\\" in rel:
                    problems.append(f"Not allowed to write {rel}")
                    continue
                if f"files/{rel}" not in names:
                    problems.append(f"{rel} is listed but missing from the zip")
                    continue
                data = z.read(f"files/{rel}")
                if hashlib.sha256(data).hexdigest() != sha:
                    problems.append(f"{rel} does not match its checksum")
                if rel.endswith(".py"):
                    try:
                        compile(data, rel, "exec")
                    except SyntaxError as e:
                        problems.append(f"{rel} does not compile: {e}")
            for rel in man.get("delete") or []:
                pp = PurePosixPath(rel)
                if pp.is_absolute() or ".." in pp.parts or not rel.startswith(ALLOWED_ROOTS):
                    problems.append(f"Not allowed to delete {rel}")
            extra = [n for n in names if n not in {"patch.json"} | {f"files/{r}" for r in files} and not n.endswith("/")
                     and n not in ("README.md", "RELEASE_NOTES.md")]
            if extra:
                problems.append(f"Unlisted files in the zip: {', '.join(extra[:5])}")
        return {"ok": not problems, "problems": problems, "manifest": man, "sha256": actual, "number": number}

    def upload(self, zip_path: Path, expected_sha256: str, actor: str) -> dict[str, Any]:
        res = self.verify(zip_path, expected_sha256)
        self.store.mkdir(parents=True, exist_ok=True)
        kept = self.store / zip_path.name
        if zip_path.resolve() != kept.resolve():
            shutil.copyfile(zip_path, kept)
        status = "verified" if res["ok"] else "rejected"
        cur = self.db.execute("INSERT INTO patches (version, file_name, sha256, manifest, status, message, uploaded_by,"
                              " uploaded_at) VALUES (?,?,?,?,?,?,?,?)",
                              (str(res["number"]), zip_path.name, res["sha256"], dumps(res["manifest"]), status,
                               "; ".join(res["problems"])[:2000] or None, actor, now_iso()))
        self.audit.record(actor=actor, action="patch.upload", target=f"patch:{res['number']:03d}",
                          result="ok" if res["ok"] else "failed", details={"problems": res["problems"][:10]})
        return {**res, "id": int(cur.lastrowid), "status": status}

    # ------------------------------------------------------------------ apply / rollback (service stopped)
    def apply(self, patch_id: int, actor: str, *, backup: Any) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM patches WHERE id=?", (patch_id,))
        if not row or row["status"] != "verified":
            raise PatchError("Only a verified patch can be applied")
        zp = self.store / row["file_name"]
        res = self.verify(zp, row["sha256"])  # again: the file may have changed since upload
        if not res["ok"]:
            raise PatchError("The patch no longer passes verification: " + "; ".join(res["problems"]))
        man = res["manifest"]
        data_backup = backup()
        code_backup = self.store / f"backup_{res['number']:03d}"
        if code_backup.exists():
            shutil.rmtree(code_backup)
        added: list[str] = []
        with zipfile.ZipFile(zp) as z:
            for rel in list(man.get("files", {})) + list(man.get("delete") or []):
                target = self.root / rel
                if target.is_file():
                    dst = code_backup / "files" / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, dst)
                elif rel in man.get("files", {}):
                    added.append(rel)
            (code_backup).mkdir(parents=True, exist_ok=True)
            (code_backup / "added.json").write_text(json.dumps(added))
            try:
                for rel in man.get("files", {}):
                    target = self.root / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    tmp = target.with_name(target.name + ".aai-new")
                    try:
                        tmp.write_bytes(z.read(f"files/{rel}"))
                        tmp.replace(target)
                    finally:
                        tmp.unlink(missing_ok=True)
                for rel in man.get("delete") or []:
                    (self.root / rel).unlink(missing_ok=True)
            except OSError as e:  # a file in use, a full disk: never leave half a version installed
                self._put_back(code_backup)
                self.audit.record(actor=actor, action="patch.apply", target=f"patch:{res['number']:03d}",
                                  result="failed", details={"error": str(e)[:300], "files_put_back": True})
                raise PatchError(f"The patch could not be written ({e}). Every file was put back; AAI is unchanged."
                                 ) from e
        self.db.execute("UPDATE patches SET status='applied', applied_by=?, applied_at=?, backup=? WHERE id=?",
                        (actor, now_iso(), json.dumps({"data": str(data_backup), "code": str(code_backup)}), patch_id))
        self.audit.record(actor=actor, action="patch.apply", target=f"patch:{res['number']:03d}",
                          details={"files": len(man.get("files", {})), "deleted": len(man.get("delete") or []),
                                   "data_backup": str(data_backup)})
        return {"applied": res["number"], "files": len(man.get("files", {})), "data_backup": str(data_backup),
                "restart_required": True}

    def _put_back(self, code: Path) -> None:
        for rel in json.loads((code / "added.json").read_text()):
            (self.root / rel).unlink(missing_ok=True)
        saved = code / "files"
        if saved.is_dir():
            for p in saved.rglob("*"):
                if p.is_file():
                    target = self.root / p.relative_to(saved)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, target)

    def rollback(self, patch_id: int, actor: str, *, restore: Any) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM patches WHERE id=?", (patch_id,))
        if not row or row["status"] != "applied":
            raise PatchError("Only an applied patch can be rolled back")
        if int(row["version"]) != self.last_applied():
            raise PatchError(f"Roll back the newest patch first ({self.last_applied():03d})")
        info = json.loads(row["backup"])
        code = Path(info["code"])
        man = loads(row["manifest"], {})
        self._put_back(code)
        restored = None
        if man.get("has_migrations"):
            # The data file is replaced underneath an open SQLite connection otherwise, and the next write reports
            # "database disk image is malformed" (found testing the V1.0.26 patch rollback).
            reopen = getattr(self.db, "reopen", None)
            if reopen:
                self.db.close()
            try:
                restored = restore(Path(info["data"]))
            finally:
                if reopen:
                    reopen()
        self.db.execute("UPDATE patches SET status='rolled_back', rolled_back_at=? WHERE id=?", (now_iso(), patch_id))
        self.audit.record(actor=actor, action="patch.rollback", target=f"patch:{int(row['version']):03d}",
                          details={"data_restored": bool(restored)})
        return {"rolled_back": int(row["version"]), "data_restored": bool(restored), "restart_required": True}


def build_patch(number: int, src_root: Path, files: list[str], out_dir: Path, *, title: str,
                components: list[dict[str, str]], requires: dict[str, str], sets_version: str | None = None,
                delete: list[str] | None = None, has_migrations: bool = False) -> tuple[Path, str]:
    """Used by the release team to produce a patch zip and its checksum."""
    if wrong := sorted({str(c.get("type")) for c in components} - set(TYPES)):
        raise PatchError(f"AAI would refuse this patch: {', '.join(wrong)} is no type of {sorted(TYPES)}")
    out_dir.mkdir(parents=True, exist_ok=True)
    zp = out_dir / f"AAI_Software_Factory_Patch_{number:03d}.zip"
    man = {"patch": number, "title": title, "requires": requires, "sets_version": sets_version,
           "components": components, "delete": delete or [], "has_migrations": has_migrations,
           "files": {f: hashlib.sha256((src_root / f).read_bytes()).hexdigest() for f in files}}
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("patch.json", json.dumps(man, indent=2))
        for f in files:
            z.write(src_root / f, f"files/{f}")
    sha = hashlib.sha256(zp.read_bytes()).hexdigest()
    (out_dir / (zp.name + ".sha256")).write_text(f"{sha}  {zp.name}\n")
    return zp, sha
