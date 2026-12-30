"""Export and import as work in the background. One at a time, because both read or write a whole project."""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from ..security.redaction import redact_text
from . import TransferError
from .pack import Pack, contents, project_files
from .unpack import Unpack, free_name, read_manifest

log = logging.getLogger(__name__)
TOKEN = re.compile(r"[0-9a-f]{32}")
KEEP_HOURS = 24


class Transfer:
    def __init__(self, factory: Any) -> None:
        self.f = factory
        self.out, self.tmp = factory.settings.home / "exports", factory.settings.home / "tmp"
        self._lock = threading.Lock()
        self._running: str | None = None
        self.jobs: dict[str, dict[str, Any]] = {}
        self._clean()

    def _clean(self) -> None:
        """What an import left behind when the computer went off in the middle."""
        old = time.time() - KEEP_HOURS * 3600
        places = [*self.tmp.glob("project-import-*"), *self.tmp.glob("transfer-*"), *self.out.glob("*.partial"), *self.f.orchestrator.workspaces.glob(".in-*"),
                  *self.f.checkpoints.root.glob(".in-*")]
        for p in places:
            try:
                if p.stat().st_mtime < old:
                    shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink()
            except OSError:
                continue

    def _start(self, key: str, work: Callable[[Path, Callable[[str, int, int], None]], dict[str, Any]], done: Callable[[], None] = lambda: None) -> None:
        with self._lock:
            if self._running:
                raise TransferError("Another export or import is running. Wait until it has finished.")
            self._running = key
        job = self.jobs[key] = {"running": True, "phase": "records", "done": 0, "total": 0, "error": "", "result": None}

        def tell(phase: str, at: int, total: int) -> None:
            job.update(phase=phase, done=at, total=total)

        def run() -> None:
            folder: Path | None = None
            try:
                self.tmp.mkdir(parents=True, exist_ok=True)
                folder = Path(tempfile.mkdtemp(prefix="transfer-", dir=self.tmp))
                job["result"] = work(folder, tell)
            except (TransferError, OSError) as e:
                job["error"] = redact_text(str(e))[:600]
            except Exception as e:  # noqa: BLE001 - the page shows it
                log.exception("%s failed", key)
                job["error"] = redact_text(f"{type(e).__name__}: {e}")[:600]
            finally:
                if folder:
                    shutil.rmtree(folder, ignore_errors=True)
                done()
                with self._lock:
                    self._running = None
                job["running"] = False
        threading.Thread(target=run, daemon=True, name=f"aai-{key}").start()

    def wait(self, key: str, seconds: float = 600) -> dict[str, Any]:
        end = time.monotonic() + seconds
        while self.jobs[key]["running"] and time.monotonic() < end:
            time.sleep(0.02)
        return self.jobs[key]

    # --- export -----------------------------------------------------------------------------------------------------------------------------
    def file_of(self, pid: int) -> Path | None:
        found = sorted(self.out.glob(f"AAI_Project_{pid}_*.zip"), key=lambda p: p.stat().st_mtime) if self.out.is_dir() else []
        return found[-1] if found else None

    def state(self, pid: int) -> dict[str, Any]:
        job, file = self.jobs.get(f"export-{pid}"), self.file_of(pid)
        return {"job": {k: job[k] for k in ("running", "phase", "done", "total", "error")} if job else None, "folder": str(self.out),
                "agent_is_working": self.f.orchestrator.busy_task(pid) is not None,
                "file": {"name": file.name, "bytes": file.stat().st_size, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(file.stat().st_mtime))} if file else None,
                "left_out": (job or {}).get("result")}

    def look(self, pid: int) -> dict[str, Any]:
        ws = self.f.orchestrator.workspace(pid)
        files, _left = project_files(ws)
        size = 0
        for _rel, p in files:
            try:
                size += p.stat().st_size
            except OSError:
                continue
        return {"contents": contents(self.f.db, pid, ws, files), "bytes": size}

    def export(self, pid: int, user: str) -> None:
        name = re.sub(r"[^A-Za-z0-9]+", "_", self.f.orchestrator.project(pid)["name"]).strip("_")[:60] or "project"

        def work(folder: Path, tell: Any) -> dict[str, Any]:
            self.out.mkdir(parents=True, exist_ok=True)
            target = self.out / f"AAI_Project_{pid}_{name}_{time.strftime('%Y%m%d-%H%M%S')}.zip"
            partial = target.with_name(target.name + ".partial")
            before = list(self.out.glob(f"AAI_Project_{pid}_*.zip"))
            try:
                made = Pack(self.f, pid, folder, tell).write(partial, user)
                partial.replace(target)
            finally:
                partial.unlink(missing_ok=True)
            for old in set(before) - {target}:  # each one is as large as the project
                try:
                    old.unlink(missing_ok=True)
                except OSError:
                    continue  # it is being downloaded
            self.f.audit.record(actor=user, action="project.export", project_id=pid, target=f"project:{pid}",
                                details={"file": target.name, "files": len(made["files"]), "bytes": target.stat().st_size})
            return {"left_out": made["left_out"], "unread": made["unread"], "unread_count": made["unread_count"], "agent_was_working": made["agent_was_working"]}
        self._start(f"export-{pid}", work)

    # --- import -----------------------------------------------------------------------------------------------------------------------------
    def _upload(self, token: str) -> Path:
        if not TOKEN.fullmatch(token):
            raise TransferError("Choose the file again.")
        return self.tmp / f"project-import-{token}.zip"

    def place_for_upload(self) -> tuple[str, Path]:
        self.tmp.mkdir(parents=True, exist_ok=True)
        token = secrets.token_hex(16)
        return token, self._upload(token)

    def inspect(self, token: str) -> dict[str, Any]:
        m = read_manifest(self._upload(token))
        numbers = {str(k)[:40]: v for k, v in (m.get("contents") or {}).items() if isinstance(v, int)}
        return {"token": token, "name": m["project"]["name"][:200], "free_name": free_name(self.f.db, m["project"]["name"]), "made_at": str(m.get("created_at"))[:40],
                "made_by": str(m.get("created_by"))[:100], "aai_version": str(m.get("aai_version"))[:20], "contents": numbers, "bytes": sum(f[0] for f in m["files"].values())}

    def forget(self, token: str) -> None:
        if self._running != f"import-{token}":
            self._upload(token).unlink(missing_ok=True)

    def start_import(self, token: str, name: str | None, user: str) -> None:
        source = self._upload(token)
        if not source.is_file():
            raise TransferError("Choose the file again.")

        def work(folder: Path, tell: Any) -> dict[str, Any]:
            tell("checking", 0, 0)
            manifest = read_manifest(source)
            digest = hashlib.sha256()
            with source.open("rb") as f:
                while block := f.read(1 << 20):
                    digest.update(block)
            return Unpack(self.f, source, manifest, folder, tell).run(name, user, digest.hexdigest())
        self._start(f"import-{token}", work)

    def import_state(self, token: str) -> dict[str, Any]:
        job = self.jobs.get(f"import-{token}")
        if not job:
            raise TransferError("Choose the file again.")
        if not job["running"] and not job["error"]:
            self.forget(token)
        return dict(job)
