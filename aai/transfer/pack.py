"""Writes a project into one ZIP.

    aai-project.json   what this is, and the size and SHA-256 of every other file
    READ_ME.txt        where to find what, for a person who opens the ZIP
    PROMPTS.md         everything that people asked for in this project, in one text
    records/           the records of AAI, one JSON object in a line, one file for each table
    project/           the project folder: requirements, stories, designs, test cases, code, manuals
    test_data/         what was entered in the application on AAI's own test server
    versions/          the contents of earlier versions of files, by SHA-256
    git.bundle         all branches of the project's Git repository
    reports/, maps/    files of reports and map layers
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess  # nosec B404 - fixed argument lists
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Callable, Iterator

from .. import __version__
from ..storage.db import MIGRATIONS, loads, now_iso
from . import FORMAT, KIND, MANIFEST, TransferError
from .tables import AUDIT, TABLES, TEAM_ROLES

MADE_AGAIN = {"node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".gradle"}
BUILT_BESIDE = {"obj": ("*.csproj", "*.fsproj", "*.vbproj"), "bin": ("*.csproj", "*.fsproj", "*.vbproj"), "target": ("pom.xml",)}  # only next to such a file
TEST_SERVER = ".aai_deploy"
TEST_DATA = f"{TEST_SERVER}/test/data"
PACKED = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".zip", ".jar", ".nupkg", ".gz", ".7z", ".woff", ".woff2", ".mp4", ".mp3", ".webm", ".pdf", ".docx", ".xlsx", ".pptx", ".mbtiles"}
BLOCK = 1 << 20
WINDOWS_NAME = re.compile(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?")
Tell = Callable[[str, int, int], None]  # what is being done, bytes done, bytes in all

READ_ME = """{name}
A complete AAI project, exported on {at} by AAI {version}.

TO GO ON WITH IT ON ANOTHER COMPUTER
Install AAI {version} or later there, sign in as an administrator, open Delivery > Export and import, and choose this ZIP file. Do not unpack it.

TO LOOK INTO IT
PROMPTS.md                        what people asked for: the first prompt, change requests, tasks written by people
project/docs/aai/                 requirements, user stories, test cases, design and screens, plans, reviews, evidence
project/                          the code of the application and its documents
records/                          deliveries, tasks, approvals, rules, models, defects, conversations: one line for each record
versions/                         contents of earlier versions of files; AAI needs them to go back to one

KEEP THIS FILE PRIVATE
It holds the whole project as it is. Passwords that somebody wrote into a file of the project, a prompt or a conversation are in it.
Not in it: accounts, passwords of connections, access keys.
"""


def safe(name: str) -> bool:
    """A name that stays inside its folder and can be written on Windows too."""
    return bool(name) and len(name) < 1000 and not re.search(r'[\\:*?"<>|\x00-\x1f]', name) and all(
        p not in ("", ".", "..") and not p.endswith((".", " ")) and not WINDOWS_NAME.fullmatch(p) for p in name.split("/"))


def long_path(p: Path) -> Path:
    """On Windows a path may be longer than 260 characters only in this form."""
    text = str(p.resolve())
    return Path("\\\\?\\" + text) if os.name == "nt" and not text.startswith("\\\\") else Path(text)


def _built(folder: Path, name: str) -> bool:
    return any(next(folder.glob(sign), None) for sign in BUILT_BESIDE.get(name, ()))


def project_files(ws: Path) -> tuple[list[tuple[str, Path]], Counter[str]]:
    """The files of the project folder, and what stays behind: {reason: how many}."""
    found: list[tuple[str, Path]] = []
    left: Counter[str] = Counter()
    if not ws.is_dir():
        return found, left
    root = long_path(ws)
    for base, dirs, names in os.walk(root):
        here, keep = Path(base), []
        for d in sorted(dirs):
            p = here / d
            if p.is_symlink() or p.resolve() != p:  # also a junction on Windows
                left["link"] += 1
            elif d in MADE_AGAIN or _built(here, d):
                left["made_again"] += 1
            elif not (here == root and d in (".git", TEST_SERVER)):
                keep.append(d)
        dirs[:] = keep
        for n in sorted(names):
            p = here / n
            if p.is_symlink() or not p.is_file():
                left["link"] += 1
            elif not safe(p.relative_to(root).as_posix()):
                left["name"] += 1
            elif not (here == root and n == ".git"):
                found.append((p.relative_to(root).as_posix(), p))
    return found, left


def _length(x: Any, *names: str) -> int:
    if isinstance(x, dict):
        x = next((x[n] for n in names if isinstance(x.get(n), list)), [])
    return len(x) if isinstance(x, list) else 0


def contents(db: Any, pid: int, ws: Path, files: list[tuple[str, Path]]) -> dict[str, int]:
    """How much of what is in the project, in the words of the page."""
    def count(table: str, more: str = "") -> int:
        return int(db.one(f"SELECT COUNT(*) AS n FROM {table} WHERE project_id=?{more}", (pid,))["n"])  # nosec B608 - fixed names

    def items(name: str, *keys: str) -> int:
        try:
            return _length(json.loads((ws / "docs/aai" / name).read_text(encoding="utf-8")), *keys)
        except (OSError, ValueError):
            return 0
    documents = sum(r.startswith("docs/") for r, _p in files)
    return {"deliveries": count("pipelines"), "tasks": count("tasks"), "stories": items("user_stories.json", "stories", "user_stories"),
            "test_cases": items("test_cases.json", "test_cases", "cases"), "screens": sum(r.startswith("docs/aai/mockups/") and r.endswith(".html") for r, _p in files),
            "rules": count("business_rules"), "models": count("eng_models"), "approvals": count("approvals"), "conversations": count("ws_conversations"),
            "defects": count("defects"), "documents": documents, "code": len(files) - documents, "versions": count("ws_checkpoints")}


def _text(row: dict[str, Any]) -> str:
    return json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"


class Pack:
    def __init__(self, factory: Any, pid: int, work: Path, tell: Tell) -> None:
        self.f, self.db, self.pid, self.work, self.tell = factory, factory.db, pid, work, tell
        self.ws = factory.orchestrator.workspace(pid)
        self.entries: dict[str, list[Any]] = {}
        self.left: Counter[str] = Counter()
        self.unread: list[str] = []
        self.done = self.total = 0

    # --- records ----------------------------------------------------------------------------------------------------------------------------
    def _records(self) -> dict[str, int]:
        """All in one transaction, so that the records fit together although agents go on working."""
        counts, folder = {}, self.work / "records"
        folder.mkdir(parents=True)
        with self.db.transaction() as db:
            team = db.one("SELECT status FROM teams WHERE project_id=?", (self.pid,))
            if team and team["status"] == "starting":
                raise TransferError("The AI team of this project is being set up. Try again in a minute.")
            for t in (*TABLES, AUDIT):
                n = 0
                with (folder / f"{t.name}.jsonl").open("w", encoding="utf-8", newline="\n") as out:
                    ids = db.query(f"SELECT {t.order} FROM {t.name} WHERE {t.where} ORDER BY {t.order}", (self.pid,))  # nosec B608 - names of this program
                    if t.order != "id":
                        for r in db.query(f"SELECT * FROM {t.name} WHERE {t.where} ORDER BY {t.order}", (self.pid,)):  # nosec B608
                            out.write(_text(self._row(t.name, r)))
                    for i in range(0, len(ids) if t.order == "id" else 0, 500):  # a long history does not have to fit into the memory
                        part = [r["id"] for r in ids[i:i + 500]]
                        for r in db.query(f"SELECT * FROM {t.name} WHERE id IN ({','.join('?' * len(part))}) ORDER BY id", part):  # nosec B608
                            out.write(_text(self._row(t.name, r)))
                    n = len(ids)
                if n:
                    counts[t.name] = n
                else:
                    (folder / f"{t.name}.jsonl").unlink()
            roles = db.query("SELECT * FROM team_roles WHERE key IN (SELECT role FROM team_members WHERE team_id IN (SELECT id FROM teams WHERE project_id=?))"
                             " ORDER BY key", (self.pid,))
        if roles:
            (folder / f"{TEAM_ROLES}.jsonl").write_text("".join(map(_text, roles)), encoding="utf-8", newline="\n")
            counts[TEAM_ROLES] = len(roles)
        return counts

    @staticmethod
    def _row(table: str, row: dict[str, Any]) -> dict[str, Any]:
        if table == "connections":
            row["secret_ref"] = "needed" if row["secret_ref"] else None  # nosec B105 - says only that there was a password
        elif table == "support_channels":
            row["token_hash"] = ""
        elif table == "approval_decisions":
            row["user_id"] = 0  # the account is found again by its name
        return row

    def _rows(self, table: str) -> Iterator[dict[str, Any]]:
        path = self.work / "records" / f"{table}.jsonl"
        if path.is_file():
            with path.open(encoding="utf-8") as f:
                yield from map(json.loads, f)

    def _prompts(self) -> str:
        out = [f"# Prompts of {self.name}\n"]
        for p in self._rows("pipelines"):
            out.append(f"## Delivery {p['id']}: {p['title']}\n\n_{p['created_by']}, {p['created_at']}_\n\n{p['request']}\n")
        for c in self._rows("change_requests"):
            out.append(f"## Change request {c['id']}: {c['title']}\n\n_{c['created_by']}, {c['created_at']}_\n\n{c['prompt']}\n")
        for t in self._rows("teams"):
            out.append(f"## AI development team\n\n_{t['created_by']}, {t['created_at']}_\n\n{t['request']}\n")
        for t in self._rows("tasks"):
            if not str(t["created_by"]).startswith(("pipeline:", "team:", "agent", "schedule")):
                out.append(f"## Task {t['id']}: {t['title']}\n\n_{t['created_by']}, {t['created_at']}_\n\n{t['instructions']}\n")
        for m in self._rows("ws_messages"):
            if m["author_type"] == "human":
                out.append(f"## Message {m['id']} to {m['target'] or 'the agents'}\n\n_{m['author']}, {m['ts']}_\n\n{m['text']}\n")
        return "\n".join(out)

    # --- other parts ------------------------------------------------------------------------------------------------------------------------
    def _versions(self) -> list[tuple[str, Path]]:
        wanted: set[str] = set()
        for r in self._rows("ws_checkpoints"):
            wanted |= set(loads(r["manifest"], {}).values())
        store = self.f.checkpoints.root / f"project-{self.pid}" / "objects"
        found = [(f"versions/{sha[:2]}/{sha}", store / sha[:2] / sha) for sha in sorted(wanted)]
        there = [(n, p) for n, p in found if p.is_file()]
        self.left["version_gone"] += len(found) - len(there)
        return there

    def _git(self) -> list[tuple[str, Path]]:
        """All branches and their history. Settings, hooks and addresses of other servers belong to the computer."""
        exe = shutil.which("git")
        if not (self.ws / ".git").exists():
            return []
        if not exe:
            self.left["git"] += 1
            return []
        bundle, head = self.work / "git.bundle", self.work / "git.json"

        def git(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run([exe, *args], cwd=self.ws, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800, check=False)  # nosec B603
        if git("rev-parse", "--verify", "HEAD").returncode:
            return []  # no commit yet
        made = git("bundle", "create", str(bundle.resolve()), "--branches", "--tags")
        if made.returncode:
            self.left["git"] += 1
            return []
        try:
            exclude = (self.ws / ".git/info/exclude").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            exclude = ""
        head.write_text(json.dumps({"branch": git("symbolic-ref", "--short", "-q", "HEAD").stdout.strip(), "exclude": exclude}), encoding="utf-8")
        return [("git.bundle", bundle), ("git.json", head)]

    def _test_data(self) -> list[tuple[str, Path]]:
        """The data of the application on AAI's test server. A SQLite file may be in use, so SQLite makes the copy."""
        root, out = self.ws / TEST_DATA, []
        if not root.is_dir():
            return out
        for p in sorted(long_path(root).rglob("*")):
            rel = p.relative_to(long_path(root)).as_posix()
            if p.is_symlink() or not p.is_file() or rel.endswith(("-wal", "-shm", "-journal")):
                continue
            try:
                with p.open("rb") as f:
                    lite = f.read(16) == b"SQLite format 3\0"
                if lite:
                    copy = self.work / "test_data" / rel
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    src, dst = sqlite3.connect(str(p), timeout=20), sqlite3.connect(str(copy))
                    try:
                        src.backup(dst)
                    finally:
                        src.close()
                        dst.close()
                    p = copy
            except (OSError, sqlite3.Error):
                self.unread.append(f"{TEST_DATA}/{rel}")
                continue
            out.append((f"test_data/{rel}", p))
        return out

    def _reports_and_maps(self) -> list[tuple[str, Path]]:
        out = []
        for r in self._rows("report_runs"):
            if r["path"] and (p := self.f.settings.home / r["path"]).is_file():
                out.append((f"reports/{r['id']}", p))
        names = {r["path"] for r in self._rows("map_layers")}
        return out + [(f"maps/{n}", self.f.maps.folder / n) for n in sorted(names) if (self.f.maps.folder / n).is_file()]

    # --- the file ---------------------------------------------------------------------------------------------------------------------------
    def _add(self, z: zipfile.ZipFile, name: str, path: Path, what: str) -> None:
        """Counts and checks what is really written: a file can change while it is read."""
        try:
            source: BinaryIO = path.open("rb")
        except OSError:
            self.unread.append(name)
            return
        info = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_STORED if PurePosixPath(name).suffix.lower() in PACKED else zipfile.ZIP_DEFLATED
        digest, size, broken = hashlib.sha256(), 0, False
        with source, z.open(info, "w", force_zip64=True) as out:
            while True:
                try:
                    block = source.read(BLOCK)
                except OSError:  # another program has locked a part of it
                    broken = True
                    break
                if not block:
                    break
                out.write(block)
                digest.update(block)
                size += len(block)
                self.done += len(block)
                self.tell(what, min(self.done, self.total), self.total)
        if broken:
            self.unread.append(name)
        else:
            self.entries[name] = [size, digest.hexdigest()]

    def write(self, target: Path, by: str) -> dict[str, Any]:
        project = self.f.orchestrator.project(self.pid)
        self.name = project["name"]
        self.tell("records", 0, 0)
        counts = self._records()
        busy = self.f.orchestrator.busy_task(self.pid)
        files, left = project_files(self.ws)
        self.left += left
        parts = [("records", sorted((f"records/{p.name}", p) for p in (self.work / "records").iterdir())), ("files", [(f"project/{rel}", p) for rel, p in files]),
                 ("test_data", self._test_data()), ("versions", self._versions()), ("git", self._git()), ("reports", self._reports_and_maps())]
        for _what, group in parts:
            for _name, p in group:
                try:
                    self.total += p.stat().st_size
                except OSError:
                    continue
        if shutil.disk_usage(target.parent).free < self.total // 2 + (200 << 20):
            raise TransferError(f"There is not enough free space on the drive of {target.parent}. The project has {self.total >> 20} MB.")
        stamp = now_iso()
        for name, text in (("READ_ME.txt", READ_ME.format(name=self.name, at=stamp[:16].replace("T", " ") + " UTC", version=__version__)), ("PROMPTS.md", self._prompts())):
            (self.work / name).write_text(text, encoding="utf-8")
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, allowZip64=True, compresslevel=5) as z:
            for name in ("READ_ME.txt", "PROMPTS.md"):
                self._add(z, name, self.work / name, "records")
            for what, group in parts:
                for name, p in group:
                    self._add(z, name, p, what)
            manifest = {"kind": KIND, "format": FORMAT, "aai_version": __version__, "schema": len(MIGRATIONS), "created_at": stamp, "created_by": by, "agent_was_working": bool(busy),
                        "project": {k: project[k] for k in ("id", "name", "description", "scenario", "execution_mode", "created_at")},
                        "contents": contents(self.db, self.pid, self.ws, files), "records": counts, "left_out": dict(+self.left), "unread": self.unread[:200],
                        "unread_count": len(self.unread), "files": self.entries}
            z.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1))
        return manifest
