"""Help and Learning Centre: every PDF manual, training video and document, found in three places and kept in one index.

* AAI's own manuals and videos, installed with the program (``docs/library`` with its ``catalog.json``).
* The organisation's folder (setting ``library.folder``), shown to administrators. Files copied or uploaded there appear after the next
  look. A file ``<name>.json`` beside one may give title, description, language, module, version and whether it may be downloaded.
* The manuals and videos that AAI published for a project, in the project's ``help`` folder; seen only by people of that project.
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import __version__
from ..storage.db import dumps, loads, now_iso
from .store import CommanderError

KINDS = {".pdf": "manual", ".mp4": "video", ".webm": "video", ".md": "document", ".txt": "document", ".html": "document"}
MIME = {".pdf": "application/pdf", ".mp4": "video/mp4", ".webm": "video/webm", ".md": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".html": "text/plain; charset=utf-8", ".vtt": "text/vtt; charset=utf-8"}
SHIPPED = Path(__file__).resolve().parents[2] / "docs" / "library"
DOCS = SHIPPED.parent  # the catalogue may also name the other documents of AAI
MAX_UPLOAD = 2 * 1024 ** 3


def duration(path: Path) -> int | None:
    """Seconds of an MP4, from its movie header. None when the file does not say it in a way that is read here."""
    try:
        with path.open("rb") as f:
            end = path.stat().st_size
            while f.tell() + 8 <= end:
                at = f.tell()
                size, kind = struct.unpack(">I4s", f.read(8))
                if size == 1:
                    size = struct.unpack(">Q", f.read(8))[0]
                if kind == b"moov":
                    data = f.read(min(size, 4 * 1024 * 1024))
                    i = data.find(b"mvhd")
                    if i < 0:
                        return None
                    long = data[i + 4] == 1
                    scale, length = struct.unpack(">IQ" if long else ">II", data[i + (24 if long else 16):i + (36 if long else 24)])
                    return round(length / scale) if scale else None
                if size < 8:
                    return None
                f.seek(at + size)
    except (OSError, struct.error):
        pass
    return None


def looks_like(kind: str, head: bytes) -> bool:
    return {".pdf": head.startswith(b"%PDF"), ".mp4": head[4:8] == b"ftyp", ".webm": head.startswith(b"\x1a\x45\xdf\xa3")}.get(kind, b"\x00" not in head)


class Library:
    def __init__(self, f: Any) -> None:
        self.f, self.db = f, f.db
        self._lock = threading.Lock()
        self._seen = 0.0

    def folder(self) -> Path:
        d = Path(str(self.f.settings.get("library.folder", "library") or "library"))
        return d if d.is_absolute() else Path(self.f.settings.home) / d

    # ------------------------------------------------------------------ finding
    def scan(self) -> dict[str, int]:
        with self._lock:
            found: set[str] = set()
            self._shipped(found)
            self._own(found)
            for p in self.db.query("SELECT id, name FROM projects"):
                self._project(p, found)
            self._gone(found, "1=1", ())
            return {"items": len(found)}

    def scan_project(self, pid: int) -> None:
        with self._lock:
            found: set[str] = set()
            p = self.db.one("SELECT id, name FROM projects WHERE id=?", (pid,))
            if p:
                self._project(p, found)
                self._gone(found, "project_id=?", (pid,))

    def _gone(self, found: set[str], where: str, params: tuple[Any, ...]) -> None:
        for r in self.db.query(f"SELECT id, source, missing FROM library_items WHERE {where}", params):  # nosec B608 - own text
            if (r["source"] not in found) != bool(r["missing"]):
                self.db.execute("UPDATE library_items SET missing=? WHERE id=?", (int(r["source"] not in found), r["id"]))

    def _put(self, source: str, path: Path, info: dict[str, Any], found: set[str]) -> None:
        kind = info.get("kind") or KINDS.get(path.suffix.lower())
        if not kind or not path.is_file():
            return
        found.add(source)
        st = path.stat()
        made = datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds")
        old = self.db.one("SELECT size, made_at, sha256, duration FROM library_items WHERE source=?", (source,))
        same = bool(old and old["size"] == st.st_size and old["made_at"] == (info.get("made_at") or made))
        values = {"project_id": info.get("project_id"), "kind": kind, "title": str(info.get("title") or re.sub(r"[_-]+", " ", path.stem))[:300], "description": str(info.get("description") or "")[:2000],
                  "language": info.get("language") if info.get("language") in ("en", "ar") else "ar" if re.search(r"(?:^|[._ -])ar(?:abic)?$", path.stem, re.I) else "en",
                  "module": str(info.get("module") or "")[:80], "pages": dumps(info.get("pages") or {}), "version": str(info.get("version") or "")[:40],
                  "duration": info.get("duration") or (old["duration"] if same else duration(path) if path.suffix.lower() == ".mp4" else None), "size": st.st_size,
                  "sha256": old["sha256"] if same else self._sha(path), "download": int(info.get("download", True)), "missing": 0, "made_at": info.get("made_at") or made, "indexed_at": now_iso()}
        names = ["source", *values]
        self.db.execute(f"INSERT INTO library_items ({', '.join(names)}) VALUES ({','.join('?' * len(names))}) ON CONFLICT(source) DO UPDATE SET "  # nosec B608 - own column names
                        + ", ".join(f"{k}=excluded.{k}" for k in values), (source, *values.values()))

    @staticmethod
    def _sha(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as f:
            while part := f.read(1024 * 1024):
                h.update(part)
        return h.hexdigest()

    def _installed(self) -> Path:
        """The documents of an installation lie beside its home folder; an upgrade puts the newer ones beside the program."""
        return Path(self.f.settings.home).parent / "docs"

    def shipped(self) -> Path:
        beside = self._installed() / SHIPPED.name
        return beside if not (SHIPPED / "catalog.json").is_file() and (beside / "catalog.json").is_file() else SHIPPED

    def _document(self, rel: str) -> Path | None:
        return self._inside(DOCS, rel) or self._inside(self._installed(), rel)

    def _shipped(self, found: set[str]) -> None:
        try:
            items = json.loads((self.shipped() / "catalog.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for i in items:
            path = self._document(str(i.get("file") or ""))
            if path:
                self._put(f"aai:{i['file']}", path, {"version": __version__, **i}, found)

    def _own(self, found: set[str]) -> None:
        root = self.folder()
        if not root.is_dir():
            return
        for path in sorted(x for x in root.rglob("*") if x.is_file() and x.suffix.lower() in KINDS)[:5000]:
            rel = path.relative_to(root).as_posix()
            if not self._inside(root, rel):  # a link that leads out of the folder
                continue
            try:
                info = json.loads(path.with_name(path.name + ".json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                info = {}
            self._put(f"folder:{rel}", path, {k: v for k, v in info.items() if k in ("title", "description", "language", "module", "version", "download", "pages")} if isinstance(info, dict) else {}, found)

    def _project(self, p: dict[str, Any], found: set[str]) -> None:
        ws = Path(self.f.orchestrator.workspace(p["id"]))
        row = self.db.one("SELECT MAX(finished_at) AS at, COUNT(*) AS n FROM commander_releases WHERE project_id=? AND status='succeeded'", (p["id"],))
        version = f"{row['n']}" if row and row["n"] else ""
        for lang, name in (("en", "user manual"), ("ar", "دليل المستخدم")):
            base = {"project_id": p["id"], "language": lang, "module": "project", "version": version}
            video = {"en": "training video", "ar": "فيديو التدريب"}[lang]
            self._put(f"project:{p['id']}:help/{lang}/USER_MANUAL.pdf", ws / f"help/{lang}/USER_MANUAL.pdf", {**base, "title": f"{p['name']}: {name}"}, found)
            for ext in ("mp4", "webm"):
                self._put(f"project:{p['id']}:help/{lang}/manual.{ext}", ws / f"help/{lang}/manual.{ext}", {**base, "title": f"{p['name']}: {video}"}, found)

    # ------------------------------------------------------------------ using
    @staticmethod
    def _inside(root: Path, rel: str) -> Path | None:
        path = (root / rel).resolve()
        return path if rel and root.resolve() in path.parents and path.is_file() else None

    def items(self, *, projects: set[int] | None) -> list[dict[str, Any]]:
        """``projects``: the ones this person may see; None: all of them."""
        rows = self.db.query("SELECT l.*, p.name AS project FROM library_items l LEFT JOIN projects p ON p.id=l.project_id WHERE l.missing=0 ORDER BY l.project_id IS NOT NULL, l.title")
        allow = bool(self.f.settings.get("library.download", True))
        return [{**{k: v for k, v in r.items() if k not in ("missing", "sha256")}, "pages": loads(r["pages"], {}), "download": bool(r["download"]) and allow, "source": r["source"].split(":")[0],
                 "file": r["source"].rsplit("/", 1)[-1].split(":")[-1], "subtitles": self._vtt(r) is not None} for r in rows if r["project_id"] is None or projects is None or r["project_id"] in projects]

    def item(self, iid: int) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM library_items WHERE id=? AND missing=0", (iid,))
        if not r:
            raise LookupError("This document is not in the library.")
        return r

    def path(self, r: dict[str, Any]) -> Path:
        where, rest = r["source"].split(":", 1)
        if where == "aai":
            found = self._document(rest)
        elif where == "folder":
            found = self._inside(self.folder(), rest)
        else:
            pid, rel = rest.split(":", 1)
            found = self._inside(Path(self.f.orchestrator.workspace(int(pid))), rel)
        if not found:
            raise LookupError("The file is not there any more. An administrator can refresh the library.")
        return found

    def _vtt(self, r: dict[str, Any]) -> Path | None:
        if r["kind"] != "video":
            return None
        try:
            path = self.path(r).with_suffix(".vtt")
        except LookupError:
            return None
        return path if path.is_file() else None

    def subtitles(self, r: dict[str, Any]) -> Path:
        path = self._vtt(r)
        if not path:
            raise LookupError("This video has no subtitles.")
        return path

    def add(self, name: str, part: Path, info: dict[str, Any], *, actor: str) -> dict[str, Any]:
        """An uploaded file, checked, goes into the organisation's folder."""
        clean = re.sub(r"[^\w .()-]+", "_", Path(name.replace("\\", "/")).name).strip(" .")
        ext = Path(clean).suffix.lower()
        if ext not in (".pdf", ".mp4", ".webm", ".md", ".txt"):
            raise CommanderError("Upload a PDF, an MP4 or WebM video, or a text document.")
        with part.open("rb") as f:
            if not looks_like(ext, f.read(64)):
                raise CommanderError(f"The file is not a {ext[1:].upper()} file.")
        root = self.folder()
        root.mkdir(parents=True, exist_ok=True)
        target = root / clean
        if target.exists():  # an older document is never overwritten silently
            raise CommanderError(f"{clean} is already in the library. Give the new file another name.")
        part.replace(target)
        target.with_name(target.name + ".json").write_text(json.dumps({k: v for k, v in info.items() if v not in (None, "")}, ensure_ascii=False, indent=1), encoding="utf-8")
        self.f.audit.record(actor=actor, action="library.add", target=f"library:{clean}", details={"bytes": target.stat().st_size})
        self.scan()
        r = self.db.one("SELECT id FROM library_items WHERE source=?", (f"folder:{clean}",))
        return self.item(r["id"])  # type: ignore[index]

    def tick(self, *_a: Any) -> None:
        import time
        if time.monotonic() - self._seen > 600 or not self._seen:
            self._seen = time.monotonic()
            self.scan()
