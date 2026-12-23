"""Remember what was tried for an error, and what fixed it.

Found on the intranet PC: the local model tried the same wrong change for the same compiler error in one task after
another, because each attempt starts with an empty conversation. AAI writes down, for each failing build or test, the
error (without line numbers, paths and values), the files changed afterwards, and whether the error went away. When the
same error comes back in the project, the model is told what already failed and what already worked. Within a task, AAI
also recognises source that has returned to a state that was already built and failed.

Only observed results are written; the model cannot add or change an entry."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from ..security.redaction import redact_text
from ..storage.db import dumps, loads, now_iso

_ERROR = re.compile(r"\[ERROR\]|\berror\b|Error\b|Exception\b|FAILED|\bFatal\b|AssertionError|cannot find symbol", re.I)
_SKIP = re.compile(r"^\s*(\[INFO\]|at [\w.$]+\(|\[stderr\]|exit code \d+|=+|-+)\s*|To see the full stack trace|Re-run Maven"
                   r"|For more information|\[Help 1\]|\d+ errors? generated")
KEEP = 200


def first_error(output: str) -> str:
    lines = [ln.strip() for ln in output.splitlines() if ln.strip() and not _SKIP.search(ln)]
    named = [ln for ln in lines if re.match(r"E\s{2,}\S", ln)]  # pytest marks the failing line with E
    hit = next(iter(named), None) or next((ln for ln in lines if _ERROR.search(ln)), None)
    return (hit or (lines[-1] if lines else ""))[:400]


def signature(output: str) -> str:
    """The same error gives the same signature on another line, in another folder and with other values."""
    s = first_error(output)
    s = re.sub(r"(?:[A-Za-z]:)?(?:[\\/][\w .$~-]+)+[\\/]", "", s)  # folders, not the file's name
    s = re.sub(r"0x[0-9a-fA-F]+|\d+(?:\.\d+)*", "#", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return hashlib.sha256(s.encode()).hexdigest()[:24] if s else ""


class SolutionMemory:
    def __init__(self, db: Any) -> None:
        self.db = db

    def add(self, project_id: int, task_id: int | None, sig: str, error: str, files: list[str], change: str,
            outcome: str) -> None:
        if not sig or not files:
            return
        same = self.db.one("SELECT id FROM solution_memory WHERE project_id=? AND signature=? AND change=? AND outcome=?",
                           (project_id, sig, change[:3000], outcome))
        if same:
            return
        error, change = redact_text(error), redact_text(change)
        self.db.execute("INSERT INTO solution_memory (project_id, task_id, signature, error, files, change, outcome,"
                        " created_at) VALUES (?,?,?,?,?,?,?,?)",
                        (project_id, task_id, sig, error[:400], dumps(files[:20]), change[:3000], outcome, now_iso()))
        self.db.execute("DELETE FROM solution_memory WHERE project_id=? AND id NOT IN (SELECT id FROM solution_memory"
                        " WHERE project_id=? ORDER BY id DESC LIMIT ?)", (project_id, project_id, KEEP))

    def known(self, project_id: int, sig: str) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {"fixed": [], "failed": []}
        if sig:
            for r in self.db.query("SELECT * FROM solution_memory WHERE project_id=? AND signature=? ORDER BY id DESC"
                                   " LIMIT 12", (project_id, sig)):
                out.setdefault(r["outcome"], []).append({**r, "files": loads(r["files"], [])})
        return out

    def advice(self, project_id: int, sig: str) -> str:
        known = self.known(project_id, sig)
        parts = []
        if known["fixed"]:
            k = known["fixed"][0]
            parts.append(f"This same error was fixed before in this project (task #{k['task_id']}) by this change:\n"
                         + k["change"][:1200])
        if known["failed"]:
            parts.append("These changes were already tried for this same error and did NOT fix it, so do something"
                         " else:\n" + "\n".join(f"- {', '.join(k['files'][:4])}: {_gist(k['change'])}"
                                                for k in known["failed"][:3]))
        return "\n".join(parts)


def _gist(change: str) -> str:
    lines = [ln for ln in change.splitlines() if ln[:1] in "+-" and ln[:3] not in ("+++", "---") and ln[1:].strip()]
    return " / ".join(ln.strip()[:100] for ln in lines[:4]) or "rewritten"


class Tracker:
    """Follows one task: a failing build, the changes after it, the next result. Kept in the task's checkpoint."""

    def __init__(self, memory: SolutionMemory | None, project_id: int | None, task_id: int | None,
                 state: dict[str, Any]) -> None:
        self.memory, self.project_id, self.task_id = memory, project_id, task_id
        self.state = state.setdefault("solutions", {"open": None, "files": [], "change": "", "failed_sources": {}})

    def changed(self, path: str, diff: str) -> None:
        if self.state["open"] and path:
            if path not in self.state["files"]:
                self.state["files"].append(path)
            self.state["change"] = (self.state["change"] + (diff or f"+++ {path} (written whole)\n"))[-3000:]

    def result(self, ok: bool, output: str, source: str | None, step: int) -> str:
        """After a build or test: record the outcome of the changes, and return advice for the model ('' if none)."""
        st, before = self.state, self.state["open"]
        sig = "" if ok else signature(output)
        if before and st["files"] and self.memory and self.project_id is not None and (ok or sig == before["signature"]):
            self.memory.add(self.project_id, self.task_id, before["signature"], before["error"], st["files"],
                            st["change"], "fixed" if ok else "failed")
        st["files"], st["change"] = [], ""
        st["open"] = None if ok else {"signature": sig, "error": first_error(output)}
        if ok:
            return ""
        if source:
            st["failed_sources"][source] = {"step": step, "error": first_error(output)[:200]}
            while len(st["failed_sources"]) > 30:
                st["failed_sources"].pop(next(iter(st["failed_sources"])))
        return self.memory.advice(self.project_id, sig) if self.memory and self.project_id is not None else ""

    def seen_failing(self, source: str | None) -> str:
        """The source is again exactly what was already built and failed."""
        hit = self.state["failed_sources"].get(source) if source else None
        return "" if not hit else (f"The code is now exactly as it was at step {hit['step']}, when the build failed with:"
                                   f" {hit['error']}. Building it again gives the same failure. Make a different change.")
