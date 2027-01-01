"""Makes a project from a file that ``pack`` wrote.

The order makes it all or nothing: the files are unpacked and checked beside their place, then all records are written in one transaction, and
the folders get their names as its last step. A problem anywhere leaves nothing behind.

Nothing starts by itself. Tasks and deliveries that were running are paused, schedules and connections are switched off. Whatever in the
records could reach a place outside the project is checked again here, because the file may have been changed by somebody.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess  # nosec B404 - fixed argument lists
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterator

from .. import __version__
from ..approvals.autopilot import MODE
from ..integrations.local_deploy import local_target
from ..storage.db import MIGRATIONS, Database, dumps, loads, now_iso
from ..team.repo import remove
from . import FORMAT, KIND, MANIFEST, TransferError
from .pack import BLOCK, TEST_DATA, Tell, long_path, safe
from .tables import AUDIT, FOLDERS, TABLES, TEAM_ROLES, Shift, Table

MAX_MANIFEST = 200 << 20
MAX_LINE = 400 << 20
SHA = re.compile(r"[0-9a-f]{64}")
MAP_FILE = re.compile(r"[0-9a-f]{16}\.(geojson|mbtiles)")
STEP = 1000
PLACES = ("project/", "test_data/", "versions/", "records/", "reports/", "maps/")
SINGLE = ("READ_ME.txt", "PROMPTS.md", "git.bundle", "git.json")
NOT_OURS = "This is not a project file of AAI. Choose a ZIP file that was made on the page Export and import."


def read_manifest(path: Path) -> dict[str, Any]:
    """The description of the file, checked. Whatever is wrong is said in words for the person who chose it."""
    try:
        with zipfile.ZipFile(path) as z:
            infos = {i.filename: i for i in z.infolist()}
            info = infos.get(MANIFEST)
            if info is None or info.file_size > MAX_MANIFEST:
                raise TransferError(NOT_OURS)
            m = json.loads(z.read(info))
    except (zipfile.BadZipFile, ValueError, OSError, EOFError, NotImplementedError, RuntimeError) as e:
        if isinstance(e, TransferError):
            raise
        raise TransferError(f"{NOT_OURS} If it is one, it is damaged or not complete: copy it again.") from None
    if not isinstance(m, dict) or m.get("kind") != KIND or not isinstance(m.get("files"), dict) or not isinstance(m.get("project"), dict):
        raise TransferError(NOT_OURS)
    if not isinstance(m.get("format"), int) or not isinstance(m.get("schema"), int) or m["format"] > FORMAT or m["schema"] > len(MIGRATIONS):
        raise TransferError(f"The project was exported by AAI {str(m.get('aai_version'))[:20]}. This computer has AAI {__version__}. Install the newer version here first, then import it again.")
    for name, facts in m["files"].items():
        if not safe(name) or not (name.startswith(PLACES) or name in SINGLE) or not (isinstance(facts, list) and len(facts) == 2 and isinstance(facts[0], int) and facts[0] >= 0
                                                                                   and SHA.fullmatch(str(facts[1]))):
            raise TransferError(f"The file names a content that AAI does not accept: {name[:120]}")
        if name not in infos or infos[name].file_size != facts[0]:
            raise TransferError(f"The file is not complete: {name[:120]} is missing or has another size. Copy it again from the other computer.")
    low = [n.lower() for n in m["files"]]
    if os.name == "nt" and len(low) != len(set(low)):
        raise TransferError("The project has files whose names differ only in capital letters. Windows cannot keep both.")
    if not isinstance(m["project"].get("name"), str) or "records/projects.jsonl" not in m["files"]:
        raise TransferError(NOT_OURS)
    return m


def free_name(db: Any, wanted: str) -> str:
    wanted, n = " ".join(wanted.split())[:180] or "Imported project", 1
    name = wanted
    while db.one("SELECT id FROM projects WHERE name=?", (name,)):
        n += 1
        name = f"{wanted} ({n})"
    return name


def rename(src: Path, dst: Path) -> None:
    """A virus scanner on Windows holds new files for a moment."""
    for wait in (0.1, 0.3, 1, 2, 4, None):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


COMMANDER = {"conversation_id": "commander_conversations", "message_id": "commander_messages", "order_id": "commander_orders", "task_id": "tasks",
             "checkpoint_id": "ws_checkpoints", "approval_id": "approvals"}


class Unpack:
    def __init__(self, factory: Any, source: Path, manifest: dict[str, Any], work: Path, tell: Tell) -> None:
        self.f, self.db, self.source, self.m, self.work, self.tell = factory, factory.db, source, manifest, work, tell
        spaces, versions = factory.orchestrator.workspaces, factory.checkpoints.root
        spaces.mkdir(parents=True, exist_ok=True)
        versions.mkdir(parents=True, exist_ok=True)
        mark = secrets.token_hex(3)
        self.ws, self.versions = spaces / f".in-{mark}", versions / f".in-{mark}"  # the same drive, so that renaming is enough
        self.made: list[Path] = []
        self.held: dict[int, list[int]] = {}  # delivery -> its tasks that were paused
        self.notes: dict[str, Any] = {}
        scratch = Database(":memory:")
        self.columns = {t.name: {r["name"] for r in scratch.query(f"PRAGMA table_info({t.name})")} for t in (*TABLES, AUDIT)}
        self.columns[TEAM_ROLES] = {r["name"] for r in scratch.query(f"PRAGMA table_info({TEAM_ROLES})")}
        scratch.close()

    # --- files ------------------------------------------------------------------------------------------------------------------------------
    def _place(self, name: str) -> Path:
        top, _, rest = name.partition("/")
        if top == "project":
            return self.ws / rest
        if top == "test_data":
            return self.ws / TEST_DATA / rest
        if top == "versions":
            sha = PurePosixPath(rest).name
            if not SHA.fullmatch(sha) or rest != f"{sha[:2]}/{sha}":
                raise TransferError(f"The file names a content that AAI does not accept: {name[:120]}")
            return self.versions / "objects" / rest
        return self.work / name

    def _files(self) -> None:
        files, done = self.m["files"], 0
        total = sum(f[0] for f in files.values())
        for folder in {self.ws.parent, self.work}:
            if shutil.disk_usage(folder).free < total + (200 << 20):
                raise TransferError(f"There is not enough free space on the drive of {folder}. The project needs {total >> 20} MB.")
        self.ws.mkdir()
        (self.versions / "objects").mkdir(parents=True)
        roots = {p: long_path(p) for p in (self.ws, self.versions, self.work)}
        with zipfile.ZipFile(self.source) as z:
            for name, (size, sha) in files.items():
                if name.startswith("project/") and PurePosixPath(name).parts[1].lower() in (".git", ".aai_deploy"):
                    raise TransferError(f"The file names a content that AAI does not accept: {name[:120]}")
                place = self._place(name)
                root = next(r for r in roots if r in place.parents)
                place = roots[root] / place.relative_to(root)
                place.parent.mkdir(parents=True, exist_ok=True)
                digest, got = hashlib.sha256(), 0
                try:
                    with z.open(name) as src, place.open("xb") as out:
                        while block := src.read(BLOCK):
                            got += len(block)
                            if got > size:
                                break
                            digest.update(block)
                            out.write(block)
                            done += len(block)
                            self.tell("unpacking", done, total)
                except (zipfile.BadZipFile, EOFError, NotImplementedError, RuntimeError):
                    got = -1
                if got != size or digest.hexdigest() != sha:
                    raise TransferError(f"The file is damaged at {name[:120]}. Copy it again from the other computer.")

    def _git(self) -> None:
        bundle = self.work / "git.bundle"
        if not bundle.is_file():
            return
        exe = shutil.which("git")
        if not exe:
            self.notes["no_git"] = True
            return
        env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}

        def git(*args: str) -> bool:
            return subprocess.run([exe, "-c", "core.hooksPath=" + os.devnull, "-c", "core.longpaths=true", *args], cwd=self.ws, capture_output=True,  # nosec B603
                                  timeout=1800, env=env, check=False).returncode == 0
        try:
            facts = json.loads((self.work / "git.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            facts = {}
        branch = str(facts.get("branch") or "")
        ok = git("init", "-q") and git("fetch", "-q", "--update-head-ok", str(bundle.resolve()), "+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")
        if ok and branch and git("check-ref-format", f"refs/heads/{branch}"):
            ok = git("symbolic-ref", "HEAD", f"refs/heads/{branch}")
        if ok:
            (self.ws / ".git/info").mkdir(exist_ok=True)
            (self.ws / ".git/info/exclude").write_text(str(facts.get("exclude") or ""), encoding="utf-8")
            ok = git("reset", "-q", "--mixed")  # the files are there; only the index is missing
        if not ok:
            remove(self.ws / ".git")
            self.notes["no_git"] = True

    # --- records ----------------------------------------------------------------------------------------------------------------------------
    def _rows(self, table: str) -> Iterator[dict[str, Any]]:
        path = self.work / "records" / f"{table}.jsonl"
        if not path.is_file():
            return
        with path.open(encoding="utf-8") as f:
            while line := f.readline(MAX_LINE):
                row = json.loads(line)
                if not isinstance(row, dict) or not set(row) <= self.columns[table] or any(isinstance(v, (dict, list)) for v in row.values()):
                    raise TransferError(f"The records of the kind {table} are not as AAI writes them.")
                yield row

    def _shift(self, db: Any) -> Shift:
        """The numbers stay when every one of them is free here."""
        ids: dict[str, set[int]] = {}
        for t in TABLES:
            if "id" in self.columns[t.name]:
                ids[t.name] = {int(r["id"]) for r in self._rows(t.name)}
        if len(ids["projects"]) != 1:
            raise TransferError("The file must hold exactly one project.")
        old = next(iter(ids["projects"]))
        highest, clash = 0, self.f.orchestrator.workspace(old).exists() or (self.f.checkpoints.root / f"project-{old}").exists()
        for name, mine in ids.items():
            highest = max(highest, int(db.one(f"SELECT COALESCE(MAX(id), 0) AS n FROM {name}")["n"]))  # nosec B608 - names of this program
            wanted = sorted(mine)
            for i in range(0, len(wanted), 500):
                if clash:
                    break
                part = wanted[i:i + 500]
                clash = bool(db.one(f"SELECT id FROM {name} WHERE id IN ({','.join('?' * len(part))}) LIMIT 1", part))  # nosec B608
        for folder in (self.f.orchestrator.workspaces, self.f.checkpoints.root):
            highest = max([highest, *(int(p.name[8:]) for p in folder.glob("project-*") if p.name[8:].isdigit() and len(p.name) < 20)])
        by = (highest // STEP + 1) * STEP if clash else 0
        if by:
            self.notes["numbers_raised_by"] = by
        return Shift(by, ids)

    def _account(self, db: Any, name: str) -> int:
        """The account that a decision points to. An unknown name gets an account that nobody can use, so that the record stays true."""
        row = db.one("SELECT id FROM users WHERE username=?", (name,))
        if row:
            return int(row["id"])
        self.notes.setdefault("accounts", []).append(name)
        return int(db.execute("INSERT INTO users (username, display_name, password_hash, roles, projects, active, created_at) VALUES (?,?,?,?,?,0,?)",
                              (name, name, "!", "[]", "[]", now_iso())).lastrowid)

    def _settle(self, t: Table, r: dict[str, Any], db: Any, pid: int, name: str) -> dict[str, Any] | None:
        """What must be different here. None: the record is not taken over."""
        kind = t.name
        if t.name != "projects" and "project_id" in r and r["project_id"] != pid:
            raise TransferError(f"The records of the kind {kind} name another project.")
        if kind == "projects":
            if r["automation_mode"] == MODE:  # a person on this computer has to allow it
                self.notes["autopilot"] = True
                r["automation_mode"] = "semi_automatic"
            r.update(name=name, source_path=None)
        elif kind == "tasks":
            status = r["status"]
            if status in ("running", "pause_requested", "queued", "paused"):
                by_itself = status != "paused" or str(r["error"] or "").startswith("model_unavailable")  # it was waiting for the model server only
                if by_itself and (m := re.fullmatch(r"pipeline:(\d+)", str(r["created_by"]))):
                    self.held.setdefault(int(m[1]), []).append(r["id"])
                elif by_itself:
                    self.notes["tasks_paused"] = self.notes.get("tasks_paused", 0) + 1
                r.update(status="paused", error=None)  # with the error "model_unavailable" it would go on by itself
            elif status == "cancel_requested":
                r["status"] = "cancelled"
            if status in ("running", "pause_requested", "cancel_requested"):
                r["attempts"] = max(int(r["attempts"]) - 1, 0)
            r["worker"] = None
        elif kind == "pipelines":
            if r["status"] not in ("completed", "cancelled"):
                ctx, held = loads(r["context"], {}), self.held.get(r["id"], [])
                if r["status"] == "paused" and isinstance(ctx.get("paused"), dict):
                    ctx["paused"]["tasks"] = sorted({*ctx["paused"].get("tasks", []), *held})
                else:
                    ctx["paused"] = {"by": self.user, "at": now_iso(), "from": r["status"], "tasks": held}
                r.update(status="paused", context=dumps(ctx))
                self.notes["deliveries_paused"] = self.notes.get("deliveries_paused", 0) + 1
        elif kind == "teams" and r["status"] in ("running", "starting"):
            r.update(status="paused", message="Paused by the import")
            self.notes["team_paused"] = True
        elif kind in ("schedules", "report_schedules", "standup_schedules") and r["enabled"]:
            r["enabled"] = 0
            self.notes["schedules"] = self.notes.get("schedules", 0) + 1
        elif kind == "connections":
            if r["name"].startswith("This PC (project ") and r["kind"] == "deploy_target":  # made again for this computer
                self.test_server = loads(r["config"], {})
                return None
            facts = {"name": self._own(db, "connections", r["name"], " AND kind=?", (r["kind"],)), "password": r["secret_ref"] is not None}
            r.update(name=facts["name"], secret_ref=None, enabled=0, last_test_at=None, last_test_ok=None, last_test_message=None)
            self.notes.setdefault("connections", []).append(facts)
        elif kind == "business_functions" and r["enabled"]:
            r["enabled"] = 0
            self.notes["functions"] = self.notes.get("functions", 0) + 1
        elif kind == "support_channels":
            r.update(token_hash=hashlib.sha256(secrets.token_bytes(32)).hexdigest(), enabled=0)
            self.notes["channels"] = self.notes.get("channels", 0) + 1
        elif kind == "approval_decisions":
            r["user_id"] = self._account(db, str(r["username"]))
        elif kind == "ws_checkpoints":
            if not all(SHA.fullmatch(str(v)) for v in loads(r["manifest"], {}).values()):
                raise TransferError("The list of an earlier version of the files is not as AAI writes it.")
        elif kind == "ws_messages" and r["status"] == "working":
            r.update(status="failed", text="The project was moved to another computer before the answer was ready. Please ask again.")
        elif kind in ("security_scans", "report_runs") and r["status"] == "running":
            r.update(status="failed", error="The project was moved to another computer while this ran.")
        elif kind == "app_catalog":
            r["name"] = self._own(db, "app_catalog", r["name"])
        elif kind == "blockers" and db.one("SELECT id FROM blockers WHERE source_key=?", (r["source_key"],)):
            r["source_key"] = f"{r['source_key']}:imported:{r['id']}"  # one that a person wrote, imported twice
        elif kind == "map_layers" and not MAP_FILE.fullmatch(str(r["path"])):
            raise TransferError("A map layer names a file that AAI does not accept.")
        if kind == "report_runs":
            r["path"] = self._report(r)
        return r

    def _here(self, kind: str, r: dict[str, Any]) -> dict[str, Any] | None:
        """A conversation with AAI Commander can go on with another project, which stays at home: what points there points to nothing here."""
        for column, table in COMMANDER.items() if kind.startswith("commander_") else ():
            if r.get(column) is not None and r[column] not in self.shift.ids.get(table, ()):
                if kind == "commander_orders" and column == "conversation_id":
                    self.shift.ids[kind].discard(r["id"])
                    return None
                r = {**r, column: None}
        return r

    @staticmethod
    def _own(db: Any, table: str, name: str, more: str = "", args: tuple[Any, ...] = ()) -> str:
        """The name, or one like it when another project of this computer has it."""
        n, free = 1, name
        while db.one(f"SELECT id FROM {table} WHERE name=?{more}", (free, *args)):  # nosec B608 - fixed names
            n += 1
            free = f"{name} ({n})"
        return free

    def _report(self, r: dict[str, Any]) -> str | None:
        """The place of a report on this computer. The one in the record is only read for the number of the file."""
        old = r["id"] - self.shift.by
        source = self.work / "reports" / str(old)
        if not source.is_file():
            return None
        folder = self.f.reports.folder / "imported"
        place = folder / f"{re.sub(r'[^a-z_]', '', str(r['kind']))[:40]}-{r['id']}.{re.sub(r'[^a-z]', '', str(r['format']))[:8]}"
        folder.mkdir(parents=True, exist_ok=True)
        if not place.exists():
            shutil.copyfile(source, place)
            self.made.append(place)
        return str(place.relative_to(self.f.settings.home))

    def _maps(self) -> None:
        for p in sorted((self.work / "maps").glob("*")) if (self.work / "maps").is_dir() else []:
            place = self.f.maps.folder / p.name
            if MAP_FILE.fullmatch(p.name) and not place.exists():
                place.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, place)
                self.made.append(place)

    def _insert(self, db: Any, table: str, row: dict[str, Any]) -> None:
        names = list(row)  # checked in _rows: columns of AAI's own schema
        db.execute(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})", [row[n] for n in names])  # nosec B608

    def _records(self, name: str | None) -> int:
        with self.f.audit.together() as db:
            self.shift = shift = self._shift(db)
            pid = next(iter(shift.ids["projects"])) + shift.by
            self.test_server: dict[str, Any] | None = None
            title = free_name(db, name or self.m["project"]["name"])
            if name and title != name:
                raise TransferError("A project with this name already exists. Choose another name.")
            for r in self._rows(TEAM_ROLES):
                if not db.one("SELECT key FROM team_roles WHERE key=?", (r["key"],)):
                    self._insert(db, TEAM_ROLES, r)
            for t in TABLES:
                self.tell("records", 0, 0)
                for row in self._rows(t.name):
                    if (mine := self._here(t.name, row)) and (settled := self._settle(t, shift.row(t, mine), db, pid, title)):
                        self._insert(db, t.name, settled)
            for row in self._rows("audit"):
                row = shift.row(AUDIT, row)
                self.f.audit.adopt(db, {**row, "project_id": pid}, self.package)
            if getattr(db, "dialect", "") == "postgresql":  # its counters do not follow numbers that were given
                for table, ids in shift.ids.items():
                    if ids:
                        db.query(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), (SELECT MAX(id) FROM {table}))")  # nosec B608
            self._maps()
            if shift.by:
                self._rename_folders(shift)
            space, versions = self.f.orchestrator.workspace(pid), self.f.checkpoints.root / f"project-{pid}"
            rename(self.ws, space)
            self.made.append(space)
            rename(self.versions, versions)
            self.made.append(versions)
        return pid

    def _rename_folders(self, shift: Shift) -> None:
        for start in FOLDERS:
            base, _, prefix = start.rpartition("/")
            found = [p for p in (self.ws / base).glob(f"{prefix}*") if p.is_dir()] if (self.ws / base).is_dir() else []
            for p in sorted(found, key=lambda x: x.name, reverse=True):
                new = shift.path(f"{base}/{p.name}").rsplit("/", 1)[1]
                if new != p.name:
                    rename(p, p.with_name(new))

    # --- all of it --------------------------------------------------------------------------------------------------------------------------
    def run(self, name: str | None, user: str, package: str) -> dict[str, Any]:
        self.user, self.package = user, package
        try:
            self._files()
            self._git()
            pid = self._records(name)
        except BaseException as e:
            for p in (self.ws, self.versions, *self.made):
                remove(p) if p.is_dir() else p.unlink(missing_ok=True)
            if isinstance(e, (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, AttributeError)):
                raise TransferError("The records in the file are not as AAI writes them. Nothing was imported.") from e
            raise
        project = self.f.orchestrator.project(pid)
        self.f.audit.record(actor=user, action="project.import", project_id=pid, target=f"project:{pid}",
                            details={"name": project["name"], "from_version": self.m.get("aai_version"), "exported_at": self.m.get("created_at"),
                                     "exported_by": self.m.get("created_by"), "sha256": package, "numbers_raised_by": self.shift.by})
        self._go_on(pid, user)
        return {"project_id": pid, "name": project["name"], "notes": self.notes}

    def _go_on(self, pid: int, user: str) -> None:
        """What belongs to this computer. The project is there already, so a problem here is only said."""
        self.tell("index", 0, 0)
        if self.test_server is not None:
            try:
                here = {**local_target(), "health_path": str(self.test_server.get("health_path") or "/")}
                self.f.connections.create(kind="deploy_target", name=f"This PC (project {pid}, test)", project_id=pid, config=here, created_by=user)
                self.notes["test_server"] = True
            except ValueError:
                self.notes["test_server"] = False
        try:
            self.f.knowledge.index(pid, self.f.orchestrator.workspace(pid))
        except Exception as e:  # noqa: BLE001 - "Index source code" on the page of the project does it again
            self.notes["not_indexed"] = f"{type(e).__name__}: {e}"[:300]
