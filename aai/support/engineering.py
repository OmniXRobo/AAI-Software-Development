"""What the support assistant reads when an engineer asks: the source code, all project documents, test reports, logs, defects,
failed work and earlier decisions of one project, each with its file and line numbers.

Files named in a stack trace of the question come first, with the lines around the place. The end users' assistant never uses this."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from ..security.redaction import redact_text

FRAMES = (
    re.compile(r'File "([^"\n]+)", line (\d+)'),  # Python
    re.compile(r"\bat [\w.$<>/]+\(([\w$]+\.(?:java|kt|groovy)):(\d+)\)"),  # Java
    re.compile(r" in ([^\n:]*(?::[\\/][^\n:]*)?\.\w+):line (\d+)"),  # .NET
    re.compile(r"((?:[A-Za-z]:)?[\w./\\@-]+\.\w{1,6})\((\d+)\)"),  # PHP trace, C# and TypeScript compilers
    re.compile(r"((?:[A-Za-z]:)?[\w./\\@-]+\.(?:py|java|kt|cs|php|js|jsx|ts|tsx|sql|vue|html|css|json|xml|yml|yaml|md)):(\d+)"),  # path:line
)
DOCUMENTS = {".md", ".txt", ".json", ".yml", ".yaml", ".sql", ".xml", ".log"}
LEFT_OUT = {"history", "node_modules", "vendor", "target", "bin", "obj", "dist", "build", "quarantine", "backups"}
AROUND, WINDOW, MAX_LOG = 14, 40, 200_000


def frames(text: str) -> list[tuple[str, int]]:
    """The places in the code that an error message names, in its order."""
    found = sorted(((m.start(1), m.group(1).replace("\\", "/"), int(m.group(2))) for p in FRAMES for m in p.finditer(text)))
    return list(dict.fromkeys((path, line) for _at, path, line in found))


def _own(path: str, known: list[str]) -> str | None:
    """The file of the project behind a path of another computer: the longest common end, when only one file has it."""
    parts = [p for p in path.split("/") if p not in ("", ".")]
    for i in range(len(parts)):
        end = "/".join(parts[i:])
        same = [k for k in known if k == end or k.endswith("/" + end)]
        if len(same) == 1:
            return same[0]
        if same:
            return None
    return None


def _lines(root: Path, rel: str) -> list[str]:
    try:
        file = (root / rel).resolve()
        file.relative_to(root.resolve())
        return file.read_text(encoding="utf-8", errors="replace").splitlines() if file.stat().st_size <= 1_000_000 else []
    except (OSError, ValueError):
        return []


def _piece(rel: str, lines: list[str], first: int, last: int, heading: str) -> dict[str, Any]:
    first, last = max(1, first), min(len(lines), last)
    return {"source": rel, "heading": heading, "line": first, "end": last, "text": redact_text("\n".join(f"{i}| {lines[i - 1][:240]}" for i in range(first, last + 1)))}


def _best_window(lines: list[str], words: set[str]) -> tuple[int, int] | None:
    """The lines of a file that hold most of the words asked for."""
    hits = [sum(w in line.lower() for w in words) for line in lines]
    if not any(hits):
        return None
    total = sum(hits[:WINDOW])
    best, at = total, 0
    for i in range(1, max(1, len(lines) - WINDOW + 1)):
        total += (hits[i + WINDOW - 1] if i + WINDOW - 1 < len(hits) else 0) - hits[i - 1]
        if total > best:
            best, at = total, i
    return at + 1, at + WINDOW


def _documents(root: Path) -> list[str]:
    out = []
    for folder, names, files in os.walk(root):
        names[:] = [n for n in names if n not in LEFT_OUT and not n.startswith(".")]
        rel = Path(folder).relative_to(root).as_posix()
        for f in files:
            suffix = Path(f).suffix.lower()
            if suffix == ".log" or suffix in DOCUMENTS and (rel == "docs" or rel.startswith("docs/")) or suffix == ".md" and rel == ".":
                out.append(f if rel == "." else f"{rel}/{f}")
    return sorted(out)[:600]


def _log(root: Path, rel: str) -> list[dict[str, Any]]:
    """The end of a log, and in it the last error with what follows it."""
    file = root / rel
    if file.is_symlink() or file.stat().st_size > MAX_LOG * 50:
        return []
    lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
    bad = next((i for i in range(len(lines), max(0, len(lines) - 4000), -1) if re.search(r"(?i)\b(error|exception|fatal|critical|failed)\b", lines[i - 1])), 0)
    return [_piece(rel, lines, bad - 5, bad + WINDOW, "last error in this log")] if bad else [_piece(rel, lines, len(lines) - WINDOW, len(lines), "end of this log")] if lines else []


def _records(db: Any, project_id: int) -> list[dict[str, Any]]:
    """What happened in the project: defects, failed work, support tickets, change requests, decisions."""
    out = []
    for kind, sql in (
            ("defect", "SELECT id, title AS heading, severity || ', ' || status || '. ' || description AS text FROM defects WHERE project_id=? ORDER BY id DESC LIMIT 60"),
            ("task", "SELECT id, title AS heading, 'Failed: ' || error AS text FROM tasks WHERE project_id=? AND error IS NOT NULL AND error<>'' ORDER BY id DESC LIMIT 40"),
            ("ticket", "SELECT id, 'Support ticket' AS heading, status || ': ' || summary AS text FROM support_tickets WHERE project_id=? ORDER BY id DESC LIMIT 60"),
            ("change request", "SELECT id, title AS heading, status || ': ' || prompt AS text FROM change_requests WHERE project_id=? ORDER BY id DESC LIMIT 40"),
            ("decision", "SELECT id, title AS heading, ts || ' ' || author || ': ' || body AS text FROM decisions WHERE project_id=? ORDER BY id DESC LIMIT 60")):
        out += [{"source": f"{kind} {r['id']}", "heading": r["heading"], "text": redact_text(str(r["text"])[:1500])} for r in db.query(sql, (project_id,))]
    return out


def gather(db: Any, knowledge: Any, project_id: int, root: Path, question: str, load: Any, rank: Any) -> list[dict[str, Any]]:
    """The excerpts for the model, the most useful first."""
    knowledge.index(project_id, root, embed=False)
    known = [r["path"] for r in db.query("SELECT path FROM code_files WHERE project_id=?", (project_id,))]
    first: list[dict[str, Any]] = []
    for path, line in frames(question):
        rel = _own(path, known)
        lines = _lines(root, rel) if rel else []
        if rel and 0 < line <= len(lines) and not any(p["source"] == rel and p["line"] <= line <= p["end"] for p in first):
            first.append(_piece(rel, lines, line - AROUND, line + AROUND, f"named in the error, line {line}"))
    documents = _documents(root)
    words = {w for w in re.findall(r"\w{3,}", question.lower())}
    code = []
    for hit in knowledge.search(project_id, question, limit=14):
        rel = hit["path"]
        if rel in documents or any(p["source"] == rel for p in first):
            continue
        lines = _lines(root, rel)
        if window := _best_window(lines, words):
            code.append(_piece(rel, lines, *window, "source code"))
    logs = [p for rel in documents if rel.endswith(".log") for p in _log(root, rel)]
    texts = load(root, [d for d in documents if not d.endswith(".log")])
    said = rank([*texts, *logs, *_records(db, project_id)], question, limit=6)
    mixed = [x for pair in zip(code[:5] + [None] * 6, said + [None] * 6) for x in pair if x]
    return first[:4] + mixed
