"""Workspace checkpoints and change review (accept, reject, accept selected changes, revert).

A checkpoint is a manifest of every file in the project workspace (path -> SHA-256) with the file contents kept
once in a content-addressed store (``<home>/checkpoints/project-N/objects``). The orchestrator takes one before every
agent task starts, so the changes an agent made are the difference between that checkpoint and the workspace now.

Review works on that difference:

* accept      -> keep the workspace as it is and record a new checkpoint (the next review starts from here);
* reject      -> put the selected files back exactly as they were in the checkpoint;
* selected    -> for one text file, keep only the chosen change blocks (hunks) and undo the others;
* revert      -> put the whole workspace back to a checkpoint (files added later are removed).

Writes are refused while an agent task of the project is running, so a review can never collide with an agent
that is in the middle of editing.
"""

from __future__ import annotations

import difflib
import hashlib
import os
from pathlib import Path
from typing import Any

from ..storage.db import Database, dumps, loads, now_iso
from . import human

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "bin", "obj", "target", ".idea", ".vs", ".pytest_cache",
             ".mypy_cache", ".ruff_cache", ".aai_human", ".aai_green", ".aai_deploy", "vendor"}
# What a build puts beside the source of an application made by AAI (aai/generators).
BUILT = ("backend/out", "backend/public/assets", "backend/public/index.html", "backend/Application/wwwroot", "backend/src/main/resources/static", "frontend/dist")
MAX_FILE = 5 * 1024 * 1024
MAX_FILES = 20000


class CheckpointError(ValueError):
    pass


def built(rel: str) -> bool:
    return any(rel == b or rel.startswith(b + "/") for b in BUILT)


def walk(ws: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    if not ws.is_dir():
        return out
    for root, dirs, files in os.walk(ws):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not Path(root, d).is_symlink())
        for f in sorted(files):
            p = Path(root, f)
            if p.is_symlink() or not p.is_file():
                continue
            rel = p.relative_to(ws).as_posix()
            if built(rel):
                continue
            out[rel] = p
            if len(out) >= MAX_FILES:
                return out
    return out


def _text(data: bytes) -> str | None:
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


class CheckpointStore:
    def __init__(self, db: Database, root: Path, workspace_of: Any, busy: Any) -> None:
        self.db, self.root, self.workspace_of, self.busy = db, Path(root), workspace_of, busy

    def _objects(self, pid: int) -> Path:
        return self.root / f"project-{pid}" / "objects"

    def _blob(self, pid: int, sha: str) -> bytes:
        p = self._objects(pid) / sha[:2] / sha
        if not p.is_file():
            raise CheckpointError(f"Checkpoint content {sha[:12]} is missing")
        return p.read_bytes()

    def content(self, pid: int, sha: str) -> bytes:
        return self._blob(pid, sha)

    def put(self, pid: int, rel: str, data: bytes) -> None:
        """One file of AAI's own documents, also while a task runs."""
        self._write(self.workspace_of(pid), rel, data)

    def _guard(self, pid: int) -> None:
        running = self.busy(pid)
        if running:
            raise CheckpointError(f"Task #{running} is running in this project. Pause it or wait until it finishes"
                                  " before changing files, so the code is never left half-edited.")

    # --- create / list ------------------------------------------------------------------------
    def create(self, pid: int, *, label: str, actor: str, task_id: int | None = None) -> int:
        ws = self.workspace_of(pid)
        manifest: dict[str, str] = {}
        objs = self._objects(pid)
        for rel, p in walk(ws).items():
            try:
                if p.stat().st_size > MAX_FILE:
                    continue
                data = p.read_bytes()
            except OSError:
                continue
            sha = hashlib.sha256(data).hexdigest()
            dest = objs / sha[:2] / sha
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_suffix(".tmp")
                tmp.write_bytes(data)
                os.replace(tmp, dest)
            manifest[rel] = sha
        cur = self.db.execute("INSERT INTO ws_checkpoints (project_id, label, task_id, manifest, files, created_by,"
                              " created_at) VALUES (?,?,?,?,?,?,?)",
                              (pid, label[:200], task_id, dumps(manifest), len(manifest), actor, now_iso()))
        return int(cur.lastrowid)

    def list(self, pid: int, limit: int = 100) -> list[dict[str, Any]]:
        return self.db.query("SELECT id, label, task_id, files, created_by, created_at FROM ws_checkpoints WHERE"
                             " project_id=? ORDER BY id DESC LIMIT ?", (pid, limit))

    def get(self, cid: int) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM ws_checkpoints WHERE id=?", (cid,))
        if not row:
            raise CheckpointError("Checkpoint not found")
        # Older checkpoints also hold AAI's own working copies, which are not part of the application.
        row["manifest"] = {k: v for k, v in loads(row["manifest"], {}).items() if not SKIP_DIRS & set(k.split("/")[:-1]) and not built(k)}
        return row

    def for_task(self, task_id: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT id FROM ws_checkpoints WHERE task_id=? ORDER BY id LIMIT 1", (task_id,))
        return self.get(row["id"]) if row else None

    # --- differences ----------------------------------------------------------------------------
    def changes(self, cid: int) -> list[dict[str, Any]]:
        cp = self.get(cid)
        ws = self.workspace_of(cp["project_id"])
        now = walk(ws)
        out = []
        for rel in sorted(set(cp["manifest"]) | set(now)):
            old = cp["manifest"].get(rel)
            if rel in now:
                try:
                    new_sha = hashlib.sha256(now[rel].read_bytes()).hexdigest()
                except OSError:
                    continue
            else:
                new_sha = None
            if old == new_sha:
                continue
            out.append({"path": rel, "status": "added" if old is None else "deleted" if new_sha is None else "modified"})
        return out

    def file_diff(self, cid: int, path: str) -> dict[str, Any]:
        cp = self.get(cid)
        ws = self.workspace_of(cp["project_id"])
        old_sha = cp["manifest"].get(path)
        old = self._blob(cp["project_id"], old_sha) if old_sha else b""
        p = walk(ws).get(path)
        new = p.read_bytes() if p else b""
        a, b = _text(old), _text(new)
        if a is None or b is None:
            return {"path": path, "binary": True, "hunks": [], "old_size": len(old), "new_size": len(new)}
        al, bl = a.splitlines(True), b.splitlines(True)
        hunks = []
        for i, (tag, i1, i2, j1, j2) in enumerate(op for op in difflib.SequenceMatcher(None, al, bl, autojunk=False)
                                                 .get_opcodes() if op[0] != "equal"):
            hunks.append({"id": i, "tag": tag, "old_start": i1 + 1, "old": al[i1:i2], "new_start": j1 + 1,
                          "new": bl[j1:j2]})
        return {"path": path, "binary": False, "hunks": hunks, "old": a, "new": b,
                "unified": "".join(difflib.unified_diff(al, bl, f"a/{path}", f"b/{path}"))[:200000]}

    # --- review actions ---------------------------------------------------------------------------
    def _write(self, ws: Path, rel: str, data: bytes | None) -> None:
        from ..harness.policy import Policy
        target = Policy(ws, set()).resolve(rel, for_write=True)
        if data is None:
            if target.exists():
                target.unlink()
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".aai-tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)

    def restore(self, cid: int, *, actor: str, paths: list[str] | None = None) -> list[str]:
        """Put files back to the checkpoint. paths=None reverts the whole workspace."""
        cp = self.get(cid)
        pid = cp["project_id"]
        self._guard(pid)
        ws = self.workspace_of(pid)
        changed = [c["path"] for c in self.changes(cid)]
        todo = changed if paths is None else [p for p in paths if p in changed]
        if todo:  # the state being replaced stays recoverable
            self.create(pid, label=f"Before restoring checkpoint #{cid}", actor=actor)
        for rel in todo:
            sha = cp["manifest"].get(rel)
            self._write(ws, rel, self._blob(pid, sha) if sha else None)
        human.forget(ws, todo)
        return todo

    def apply_selected(self, cid: int, path: str, keep: list[int], *, actor: str) -> dict[str, Any]:
        """Keep only the change blocks in ``keep`` (ids from file_diff) and undo the rest."""
        cp = self.get(cid)
        self._guard(cp["project_id"])
        d = self.file_diff(cid, path)
        if d["binary"]:
            raise CheckpointError("Selecting parts of a change works for text files only; accept or reject the file")
        al = d["old"].splitlines(True)
        out, pos = [], 0
        for h in d["hunks"]:
            i1 = h["old_start"] - 1
            out.extend(al[pos:i1])
            out.extend(h["new"] if h["id"] in keep else h["old"])
            pos = i1 + len(h["old"])
        out.extend(al[pos:])
        self.create(cp["project_id"], label=f"Before selecting changes in {path}", actor=actor)
        result = "".join(out)
        exists_new = bool(d["new"]) or path in walk(self.workspace_of(cp["project_id"]))
        self._write(self.workspace_of(cp["project_id"]), path,
                    result.encode("utf-8") if (result or exists_new) else None)
        return {"path": path, "kept": sorted(keep), "undone": [h["id"] for h in d["hunks"] if h["id"] not in keep]}
