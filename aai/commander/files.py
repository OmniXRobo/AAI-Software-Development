"""Files that a person attaches to a message: their text becomes part of the instruction, and the files themselves go into the
project, where the agents find logos, photos and documents."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from .store import CommanderError

TEXT = {".txt", ".md", ".csv", ".json", ".yaml", ".yml", ".sql", ".html"}
IMAGE = {".png": b"\x89PNG", ".jpg": b"\xff\xd8", ".jpeg": b"\xff\xd8", ".webp": b"RIFF", ".gif": b"GIF8"}
OTHER = {".pdf": b"%PDF", ".docx": b"PK", ".xlsx": b"PK", ".zip": b"PK"}
MAX_FILE, MAX_TEXT, MAX_UNPACKED = 25 * 1024 * 1024, 100_000, 60 * 1024 * 1024
FOLDER = "docs/aai/commander/files"


def _docx(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        part = z.getinfo("word/document.xml")
        if part.file_size > MAX_UNPACKED:
            raise CommanderError("The document is too large.")
        xml = z.read(part)
    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:  # no Word file has one; it could make this computer expand it endlessly
        raise CommanderError("The document cannot be read.")
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    return "\n".join("".join(t.text or "" for t in p.iter(f"{w}t")) for p in ElementTree.fromstring(xml).iter(f"{w}p"))  # nosec B314 - checked above


def _xlsx(data: bytes) -> str:
    from openpyxl import load_workbook
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
            raise CommanderError("The workbook is too large.")
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    return "\n".join(f"[{s.title}]\n" + "\n".join("; ".join("" if c is None else str(c) for c in row) for row in s.iter_rows(max_row=500, values_only=True)) for s in book.worksheets[:10])


class Files:
    def __init__(self, home: Path) -> None:
        self.root = Path(home) / "commander" / "files"

    def save(self, cid: int, name: str, data: bytes) -> dict[str, Any]:
        clean = re.sub(r"[^\w .()-]+", "_", name.replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")[-120:]
        ext = Path(clean).suffix.lower()
        if len(data) > MAX_FILE:
            raise CommanderError("A file may have at most 25 MB.")
        magic = IMAGE.get(ext) or OTHER.get(ext)
        if not clean or not (ext in TEXT or magic):
            raise CommanderError("This kind of file cannot be attached. Use text, Word, Excel, PDF or an image.")
        if magic and not data.startswith(magic):
            raise CommanderError(f"{clean} is not a {ext[1:].upper()} file.")
        text, note = "", ""
        if ext in TEXT:
            text = data.decode("utf-8-sig", errors="replace")
        elif ext in (".docx", ".xlsx"):
            try:
                text = _docx(data) if ext == ".docx" else _xlsx(data)
            except (KeyError, zipfile.BadZipFile, ElementTree.ParseError, ValueError) as e:
                raise CommanderError(f"{clean} cannot be read: {e}") from None
        else:
            note = "The agents get this file. Its content is not read here."
        if len(text) > MAX_TEXT:
            raise CommanderError(f"{clean} has more than {MAX_TEXT:,} characters. Attach it in parts.")
        folder = self.root / str(cid)
        folder.mkdir(parents=True, exist_ok=True)
        n = 1 + max((int(x.name.split("-", 1)[0]) for x in folder.iterdir() if x.name.split("-", 1)[0].isdigit()), default=0)
        (folder / f"{n}-{clean}").write_bytes(data)
        return {"id": n, "name": clean, "size": len(data), "kind": "image" if ext in IMAGE else "document", "text": text, "note": note}

    def path(self, cid: int, n: int) -> Path | None:
        folder = self.root / str(int(cid))
        return next((x for x in folder.glob(f"{int(n)}-*")), None) if folder.is_dir() else None

    def attached(self, cid: int, ids: list[int]) -> list[dict[str, Any]]:
        out = []
        for n in ids[:20]:
            path = self.path(cid, n)
            if not path:
                raise CommanderError("An attached file is not there any more. Attach it again.")
            name, data = path.name.split("-", 1)[1], path.read_bytes()
            ext = path.suffix.lower()
            text = data.decode("utf-8-sig", errors="replace") if ext in TEXT else _docx(data) if ext == ".docx" else _xlsx(data) if ext == ".xlsx" else ""
            out.append({"id": n, "name": name, "size": len(data), "kind": "image" if ext in IMAGE else "document", "text": text})
        return out

    def into(self, cid: int, attachments: list[dict[str, Any]], put: Any) -> list[str]:
        """Copies them into the project. Returns where the agents find them."""
        out = []
        for a in attachments:
            path = self.path(cid, a["id"])
            if path:
                put(f"{FOLDER}/{path.name}", path.read_bytes())
                out.append(f"{FOLDER}/{path.name}")
        return out
