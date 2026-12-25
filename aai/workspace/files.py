"""Development Workspace file operations: explorer, editor, search, symbols, dependencies, commands.

All paths go through the harness Policy, so the workspace boundary, symlink checks and the protected folders
(.git) apply to people exactly as they apply to agents. Saving is refused while an agent task of the project is
running (one writer per project). Commands use the same executable allow-list as agents, without a shell.
"""

from __future__ import annotations

import fnmatch
import hashlib
import re
from pathlib import Path
from typing import Any

from ..harness.action_log import ActionLog
from ..harness.policy import Policy, PolicyError
from ..harness.tools import run_argv
from ..limits import Limits
from ..storage.db import now_iso
from . import human
from .checkpoints import MAX_FILE, CheckpointError, walk

LANG_BY_EXT = {".py": "python", ".java": "java", ".cs": "csharp", ".php": "php", ".js": "javascript",
               ".ts": "typescript", ".tsx": "typescript", ".jsx": "javascript", ".sql": "sql", ".html": "html",
               ".htm": "html", ".css": "css", ".json": "json", ".xml": "xml", ".md": "markdown", ".yml": "yaml",
               ".yaml": "yaml", ".sh": "shell", ".ps1": "powershell", ".cshtml": "html", ".vb": "vb",
               ".properties": "ini", ".ini": "ini", ".config": "xml", ".csproj": "xml", ".gradle": "groovy"}


class EditConflict(CheckpointError):
    """The file changed (or was deleted) after the person opened it."""


class WorkspaceFiles:
    def __init__(self, *, workspace_of: Any, knowledge: Any, busy: Any, harness_cfg: dict[str, Any], audit: Any) -> None:
        self.workspace_of, self.knowledge, self.busy, self.cfg, self.audit = (workspace_of, knowledge, busy,
                                                                             harness_cfg, audit)

    def _policy(self, pid: int) -> Policy:
        ws = self.workspace_of(pid)
        ws.mkdir(parents=True, exist_ok=True)
        return Policy(ws, set(), set(self.cfg.get("allowed_executables", [])),
                      int(self.cfg.get("command_timeout_seconds", 600)), int(self.cfg.get("max_output_chars", 20000)),
                      limits=Limits.of(self.cfg))

    def tree(self, pid: int) -> list[dict[str, Any]]:
        out = []
        for rel, p in walk(self.workspace_of(pid)).items():
            try:
                size = p.stat().st_size
            except OSError:
                continue
            out.append({"path": rel, "size": size, "language": LANG_BY_EXT.get(p.suffix.lower(), "text")})
        return out

    def read(self, pid: int, path: str) -> dict[str, Any]:
        try:
            full = self._policy(pid).resolve(path)
        except PolicyError as e:
            raise CheckpointError(str(e)) from None
        if not full.is_file():
            raise CheckpointError(f"File not found: {path}")
        if full.stat().st_size > MAX_FILE:
            raise CheckpointError("File is larger than 5 MB; open it with a desktop editor")
        data = full.read_bytes()
        if b"\x00" in data[:8192]:
            return {"path": path, "binary": True, "size": len(data), "content": None}
        try:
            text, exact = data.decode("utf-8"), True
        except UnicodeDecodeError:
            text, exact = data.decode("utf-8", errors="replace"), False  # shown only: saving it would lose characters
        return {"path": path, "binary": False, "size": len(data), "language": LANG_BY_EXT.get(full.suffix.lower(), "text"),
                "content": text, "sha": hashlib.sha256(data).hexdigest(), "editable": exact,
                "by_hand": human.files(self.workspace_of(pid)).get(path)}

    def _target(self, pid: int, path: str) -> tuple[Path, str]:
        """The file a person wants to change, and its path in one spelling; refused while an agent writes."""
        running = self.busy(pid)
        if running:
            raise CheckpointError(f"Task #{running} is running in this project; press 'Pause agents and edit' first.")
        try:
            full = self._policy(pid).resolve(path, for_write=True)
        except PolicyError as e:
            raise CheckpointError(str(e)) from None
        return full, full.relative_to(self.workspace_of(pid).resolve()).as_posix()

    def write(self, pid: int, path: str, content: str, *, actor: str, checkpoints: Any, base_sha: str | None = None,
              new: bool = False) -> dict[str, Any]:
        """``base_sha``: checksum of the version the person opened; another version now is a conflict, never lost."""
        full, rel = self._target(pid, path)
        if full.is_dir():
            raise CheckpointError(f"{path} is a folder")
        now = full.read_bytes() if full.is_file() else None
        if new and now is not None:
            raise CheckpointError(f"{path} exists already")
        if base_sha is not None and base_sha != (hashlib.sha256(now).hexdigest() if now is not None else ""):
            raise EditConflict(f"{path} was {'changed' if now is not None else 'deleted'} after you opened it.")
        if now and b"\r\n" in now and "\r\n" not in content:
            content = content.replace("\n", "\r\n")  # the browser's editor drops the Windows line ends of the file
        if len(content.encode("utf-8")) > MAX_FILE:
            raise CheckpointError("File too large")
        cid = checkpoints.create(pid, label=f"Before {actor} saved {rel}", actor=actor)
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content, encoding="utf-8", newline="")
        human.remember(self.workspace_of(pid), rel, by=actor, at=now_iso())
        self.audit.record(actor=actor, action="workspace.save", project_id=pid, target=rel,
                          details={"checkpoint": cid, "chars": len(content)})
        return {"path": rel, "checkpoint": cid, "sha": human.sha(self.workspace_of(pid), rel)}

    def delete(self, pid: int, path: str, *, actor: str, checkpoints: Any) -> dict[str, Any]:
        full, rel = self._target(pid, path)
        if not full.is_file():
            raise CheckpointError(f"File not found: {path}")
        cid = checkpoints.create(pid, label=f"Before {actor} deleted {rel}", actor=actor)
        full.unlink()
        human.remember(self.workspace_of(pid), rel, by=actor, at=now_iso())
        self.audit.record(actor=actor, action="workspace.delete", project_id=pid, target=rel, details={"checkpoint": cid})
        return {"path": rel, "checkpoint": cid}

    def hand_back(self, pid: int, path: str, *, actor: str) -> dict[str, Any]:
        """'Let AAI manage this file again': agents and generators may write it as before."""
        human.forget(self.workspace_of(pid), [path])
        self.audit.record(actor=actor, action="workspace.hand_back", project_id=pid, target=path)
        return {"path": path}

    def find_files(self, pid: int, pattern: str, limit: int = 200) -> list[str]:
        pat = pattern.strip() or "*"
        if not any(c in pat for c in "*?["):
            pat = f"*{pat}*"
        return [r for r in walk(self.workspace_of(pid)) if fnmatch.fnmatch(r.lower(), pat.lower())][:limit]

    def grep(self, pid: int, text: str, *, regex: bool = False, limit: int = 300) -> list[dict[str, Any]]:
        if not text:
            return []
        try:
            rx = re.compile(text if regex else re.escape(text), re.IGNORECASE)
        except re.error as e:
            raise CheckpointError(f"Invalid pattern: {e}") from None
        hits = []
        for rel, p in walk(self.workspace_of(pid)).items():
            try:
                if p.stat().st_size > MAX_FILE:
                    continue
                data = p.read_bytes()
            except OSError:
                continue
            if b"\x00" in data[:8192]:
                continue
            for n, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
                if rx.search(line):
                    hits.append({"path": rel, "line": n, "text": line.strip()[:300]})
                    if len(hits) >= limit:
                        return hits
        return hits

    def symbols(self, pid: int, query: str, limit: int = 100) -> list[dict[str, Any]]:
        q = query.strip()
        if not q:
            return []
        return self.knowledge.db.query("SELECT path, name, kind, line, signature FROM symbols WHERE project_id=? AND"
                                       " name LIKE ? ORDER BY CASE WHEN name=? THEN 0 ELSE 1 END, name LIMIT ?",
                                       (pid, f"%{q}%", q, limit))

    def outline(self, pid: int, path: str) -> list[dict[str, Any]]:
        return self.knowledge.db.query("SELECT name, kind, line, signature FROM symbols WHERE project_id=? AND path=?"
                                       " ORDER BY line", (pid, path))

    def dependencies(self, pid: int, path: str) -> dict[str, Any]:
        """What this file imports (from the index) and which indexed files import it."""
        db = self.knowledge.db
        refs = [r["ref"] for r in db.query("SELECT DISTINCT ref FROM file_refs WHERE project_id=? AND path=?"
                                           " ORDER BY ref", (pid, path))]
        stem = Path(path).stem
        known = {r["path"] for r in db.query("SELECT path FROM code_files WHERE project_id=?", (pid,))}
        resolved = {}
        for ref in refs:
            last = re.split(r"[./\\:]", ref.strip("\"'<>;"))[-1] if ref else ""
            match = sorted(k for k in known if Path(k).stem == last)
            resolved[ref] = match[:3]
        importers = sorted(p for p in self.knowledge.dependents(pid, stem) if p != path) if stem else []
        return {"path": path, "indexed": path in known, "imports": [{"ref": r, "files": resolved[r]} for r in refs],
                "imported_by": importers}

    def run(self, pid: int, argv: list[str], *, actor: str, cwd: str = ".") -> dict[str, Any]:
        running = self.busy(pid)
        if running:
            raise CheckpointError(f"Task #{running} is running in this project; wait or pause it before running"
                                  " commands in the same workspace.")
        try:
            policy = self._policy(pid)
            policy.record = ActionLog(self.audit.db, project_id=pid, actor=actor)
            res = run_argv(policy, argv, cwd=cwd)
        except PolicyError as e:
            raise CheckpointError(str(e)) from None
        self.audit.record(actor=actor, action="workspace.run", project_id=pid, target=" ".join(argv)[:300],
                          result="ok" if res.ok else "failed", details={"exit_code": res.data.get("exit_code")})
        return {"ok": res.ok, "output": res.output, "exit_code": res.data.get("exit_code"),
                "duration_ms": res.data.get("duration_ms")}
