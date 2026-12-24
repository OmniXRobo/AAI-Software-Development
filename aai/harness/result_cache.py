"""Reuse a build or test that passed, while nothing it depends on has changed.

An agent runs the tests, sees them pass and calls ``finish``; the harness then runs the same command on the same files
to verify it. With Maven that second run takes minutes. A result is reused only when all of this is true:

* the command is a build, test or check on the list below (a program that could have another effect always runs);
* it really ran before, in this project, started by the harness, and exited 0. Failures always run again;
* every source file, the arguments, the working folder and the tool itself (path, size, date) are the same, and the
  run did not change the source;
* it is not older than ``harness.reuse_results_hours``.

The result says that it was reused and when the command ran, so the evidence stays exact. Pipeline gates that check the
application independently (``quality.evidence``, the deployments, the system test) do not use this: they always run.
"""

from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..storage.db import dumps, now_iso
from .filehash import HASHES

# What tools write. Anything else, also "build" and "dist", counts as source: a needless run is better than a stale pass.
GENERATED = {".git", "target", "node_modules", "__pycache__", ".pytest_cache", ".venv", "venv", ".gradle", ".angular",
             ".mypy_cache", ".ruff_cache"}
MAX_FILES, MAX_BYTES = 20_000, 256 * 1024 * 1024
_MAVEN = {"validate", "compile", "test-compile", "test"}


def reusable(argv: list[str]) -> bool:
    exe = re.sub(r"\.(exe|cmd|bat)$", "", Path(argv[0]).name.lower())
    rest = [a for a in argv[1:]]
    if re.fullmatch(r"python(3(\.\d+)?)?w?", exe):
        if rest[:1] != ["-m"] or len(rest) < 2:
            return False
        exe, rest = rest[1], rest[2:]
    if exe in ("pytest", "phpunit", "ruff", "unittest"):
        return "--fix" not in rest and "format" not in rest
    goals = [a for a in rest if not a.startswith("-")]
    if exe == "mvn":
        return bool(goals) and set(goals) <= _MAVEN
    if exe == "gradle":
        return bool(goals) and set(goals) <= {"test", "check", "compileJava", "compileTestJava"}
    if exe == "npm":
        return goals in (["test"], ["run", "test"], ["run", "lint"])
    if exe in ("dotnet", "go", "cargo"):
        return goals[:1] == ["test"]
    return False


def source_hash(root: Path) -> str | None:
    """Names and contents of every source file; None when the tree is too large or cannot be read (then: run)."""
    h = hashlib.sha256()
    count = size = 0
    try:
        for folder, dirs, files in os.walk(root, followlinks=False):
            if any(f.endswith((".csproj", ".vbproj", ".fsproj")) for f in files):
                dirs[:] = [d for d in dirs if d not in ("bin", "obj")]
            dirs[:] = sorted(d for d in dirs if d not in GENERATED)
            if any(Path(folder, d).is_symlink() for d in dirs):
                return None
            for name in sorted(files):
                if name.endswith((".pyc", ".class")) or name == "dev_plan.json":
                    continue
                p = Path(folder, name)
                if p.is_symlink():
                    return None
                st = p.stat()
                count, size = count + 1, size + st.st_size
                if count > MAX_FILES or size > MAX_BYTES:
                    return None
                h.update(p.relative_to(root).as_posix().encode("utf-8", "surrogateescape") + b"\0")
                h.update(bytes.fromhex(HASHES.get(p, st)))
        return h.hexdigest()
    except OSError:
        return None


class ResultCache:
    """One per running task (it remembers the source hash between ``find`` and ``keep``)."""

    def __init__(self, db: Any, root: Path, project_id: int, task_id: int | None, *, hours: float = 12.0,
                 emit: Any = None) -> None:
        self.db, self.root, self.project_id, self.task_id = db, Path(root), project_id, task_id
        self.hours, self.emit = hours, emit
        self._before: str | None = None

    def _key(self, argv: list[str], cwd: Path, resolved: list[str], source: str) -> str:
        import shutil
        tool = resolved[0] if os.path.isabs(resolved[0]) else shutil.which(resolved[0]) or resolved[0]
        try:
            st = os.stat(tool)
            mark = [tool, st.st_size, st.st_mtime_ns]
        except OSError:
            mark = [tool]
        return hashlib.sha256(dumps([self.project_id, argv, Path(cwd).relative_to(self.root).as_posix(), resolved,
                                     mark, os.environ.get("JAVA_HOME", ""), source]).encode()).hexdigest()

    def find(self, argv: list[str], cwd: Path, resolved: list[str]) -> Any:
        from .tools import ToolResult
        self._before = source_hash(self.root) if reusable(argv) else None
        if self._before is None:
            return None
        key = self._key(argv, cwd, resolved, self._before)
        since = (datetime.now(timezone.utc) - timedelta(hours=self.hours)).isoformat(timespec="milliseconds")
        row = self.db.one("SELECT * FROM command_results WHERE key=? AND created_at>=?", (key, since))
        if not row:
            return None
        self.db.execute("UPDATE command_results SET used=used+1 WHERE key=?", (key,))
        if self.emit:
            self.emit("result_reused", {"argv": argv, "ran_at": row["created_at"], "ran_in_task": row["task_id"],
                                        "saved_ms": row["duration_ms"]})
        return ToolResult(True, row["output"] + f"\n[AAI: this command passed at {row['created_at']} (task"
                          f" #{row['task_id']}) and no source file has changed since, so that result is used]",
                          {"exit_code": 0, "argv": argv, "duration_ms": 0, "reused": True,
                           "ran_at": row["created_at"]})

    def keep(self, argv: list[str], cwd: Path, resolved: list[str], result: Any) -> None:
        before, self._before = self._before, None
        if before is None or not result.ok or source_hash(self.root) != before:
            return
        from ..security.redaction import redact_text
        self.db.execute("INSERT INTO command_results (key, project_id, task_id, argv, source_hash, output, duration_ms,"
                        " created_at) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET task_id=excluded.task_id,"
                        " output=excluded.output, duration_ms=excluded.duration_ms, created_at=excluded.created_at",
                        (self._key(argv, cwd, resolved, before), self.project_id, self.task_id, dumps(argv), before,
                         redact_text(result.output), int(result.data.get("duration_ms") or 0), now_iso()))
        old = (datetime.now(timezone.utc) - timedelta(hours=max(self.hours, 24))).isoformat(timespec="milliseconds")
        self.db.execute("DELETE FROM command_results WHERE created_at<?", (old,))
