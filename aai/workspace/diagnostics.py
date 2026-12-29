"""What is wrong in the files of a project: mistakes in the syntax, errors of the last runs and open security findings.

Every line names a file and a line, so the editor can go there. Nothing is run here: files are only read, the errors come
from what a person or an agent ran, the findings from the latest security scan."""

from __future__ import annotations

import ast
import json
import re
import xml.etree.ElementTree as ET  # nosec B405 - parses the project's own files; ElementTree loads no external entities
from pathlib import Path
from typing import Any, Callable

from ..storage.db import Database
from .checkpoints import walk

MAX_BYTES = 400_000
MAX_ROWS = 500
PLACE = re.compile(r"((?:[A-Za-z]:)?[\w./\\-]+\.(?:java|py|cs|php|js|ts|tsx|jsx|html|sql|xml|css|vb))(?:\"?, line |:\[|:|\()(\d+)")
ERROR = re.compile(r"\berror\b|\bFAILED\b|Exception|Error\b|Traceback|Parse error", re.I)
RAISED = re.compile(r"^[\w.]*(?:Error|Exception|Exit|Interrupt)\b")
XML = {".xml", ".csproj", ".config", ".xaml", ".resx"}


def syntax(path: Path) -> tuple[int, str] | None:
    """The first syntax mistake of a file, or None. Only for the kinds of files Python itself can read exactly."""
    kind = path.suffix.lower()
    if kind not in (".py", ".json", *XML):
        return None
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    return syntax_of(kind, text)


def syntax_of(kind: str, text: str) -> tuple[int, str] | None:
    try:
        if kind == ".py":
            ast.parse(text)
        elif kind == ".json":
            json.loads(text) if text.strip() else None
        elif kind in XML:
            ET.fromstring(text)  # nosec B314 - see the import
    except ET.ParseError as e:  # also a SyntaxError, but without a line number
        return e.position[0], str(e)
    except (SyntaxError, json.JSONDecodeError) as e:
        return int(getattr(e, "lineno", 1) or 1), str(e.msg)
    except (ValueError, RecursionError, MemoryError):
        return None
    return None


class Diagnostics:
    def __init__(self, db: Database, *, workspace_of: Callable[[int], Path], jobs: Any) -> None:
        self.db, self.workspace_of, self.jobs = db, workspace_of, jobs
        self._known: dict[Path, tuple[int, int, tuple[int, str] | None]] = {}  # unchanged files are not read again

    def _syntax(self, path: Path) -> tuple[int, str] | None:
        try:
            st = path.stat()
        except OSError:
            return None
        known = self._known.get(path)
        if known is None or known[:2] != (st.st_mtime_ns, st.st_size):
            if len(self._known) > 50_000:
                self._known.clear()
            known = self._known[path] = (st.st_mtime_ns, st.st_size, syntax(path))
        return known[2]

    def _runs(self, pid: int, files: dict[str, Path]) -> list[dict[str, Any]]:
        """The errors of the latest finished compile and test run that name a file of the project."""
        out, seen = [], set()
        for row in self.jobs.list(pid):
            kind = "compile" if row["kind"] == "compile" else "test" if "test" in row["kind"] else "run"
            if row["status"] == "running" or kind in seen:
                continue
            seen.add(kind)
            if row["status"] != "failed":
                continue
            frame: tuple[str, int] | None = None  # the innermost line of the project in a Python traceback
            for line in self.jobs.get(row["id"]).view()["output"].splitlines():
                text = line.strip()
                place = next(((f, int(m[2])) for m in PLACE.finditer(line) if (f := _file_of(m[1], files))), None)
                if place and ERROR.search(line):
                    out.append(_error(kind, place, text))
                elif place and text.startswith("File "):
                    frame = place
                elif frame and RAISED.match(text):
                    out.append(_error(kind, frame, text))
                    frame = None
        return out

    def list(self, pid: int) -> dict[str, Any]:
        files = walk(self.workspace_of(pid))
        rows = [{"source": "syntax", "severity": "error", "file": rel, "line": bad[0], "message": bad[1]}
                for rel, path in files.items() if (bad := self._syntax(path))]
        rows += self._runs(pid, files)
        rows += [{"source": "security", "severity": "error" if r["severity"] in ("critical", "high") else "warning", "file": r["file"],
                  "line": int(r["line"] or 1), "message": f"{r['rule']}: {r['message']}"[:400]}
                 for r in self.db.query("SELECT severity, file, line, rule, message FROM security_findings WHERE status='open' AND scan_id="
                                        "(SELECT MAX(id) FROM security_scans WHERE project_id=? AND status='completed') ORDER BY id", (pid,))]
        unique = list({(r["source"], r["file"], r["line"], r["message"]): r for r in rows}.values())
        return {"problems": unique[:MAX_ROWS], "total": len(unique), "errors": sum(r["severity"] == "error" for r in unique)}


def _file_of(name: str, files: dict[str, Path]) -> str | None:
    path = name.replace("\\", "/").removeprefix("./")
    same = [f for f in files if path == f or path.endswith("/" + f)] or [f for f in files if f.endswith("/" + path)]
    return max(same, key=len) if same and (len(same) == 1 or path in same) else None


def _error(source: str, place: tuple[str, int], message: str) -> dict[str, Any]:
    return {"source": source, "severity": "error", "file": place[0], "line": place[1], "message": message[:400]}
