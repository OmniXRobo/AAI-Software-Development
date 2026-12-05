"""Enterprise terminology dictionary for speech recognition and pronunciation.

* Recognition: the terms of the project (and global terms) are given to Whisper as an initial prompt, which biases
  recognition toward the right spelling ("IBM DB2", "Red Hat Fuse", employee and application names).
* Review: a transcript is never silently rewritten. Known mis-hearings (aliases) are returned as *suggestions* with
  their position so the person accepts or rejects them, and numbers, dates and amounts are flagged for review because
  a wrong digit can change a business requirement.
* Pronunciation: ``spoken_as`` tells the voice how to say a term ("DB2" -> "D B two", "SQL" -> "sequel").
"""

from __future__ import annotations

import re
from typing import Any

from ..storage.db import Database, dumps, loads, now_iso

# Technical vocabulary every installation starts with (the spec's list). Administrators add their own.
BUILTIN_TERMS: list[tuple[str, list[str], str]] = [
    ("Java", [], ""), ("Spring Boot", ["spring boots", "springboard"], ""), ("Microsoft .NET", ["dot net", "dotnet"], "dot net"),
    ("C#", ["c sharp", "see sharp"], "C sharp"), ("PHP", [], "P H P"), ("IBM DB2", ["db two", "d b 2", "db too"], "I B M D B two"),
    ("SQL Server", ["sequel server"], "sequel server"), ("TFS", ["t f s"], "T F S"), ("Azure DevOps", ["azure dev ops"], ""),
    ("TeamCity", ["team city"], "team city"), ("Playwright", ["play right", "playwrite"], "play wright"),
    ("JMeter", ["j meter", "jay meter"], "J meter"), ("Red Hat Fuse", ["red hat fuel", "red hat fuse's"], ""),
    ("ActiveMQ", ["active mq", "active m q"], "active M Q"), ("API", ["a p i"], "A P I"), ("Database", [], ""),
    ("Business Rules", [], ""), ("Data Matrix", [], ""), ("User Story", [], ""), ("Acceptance Criteria", [], ""),
]
NUMBER_RX = re.compile(r"(?<![\w.])(\d[\d,.:/-]*\d|\d)(?![\w])|[٠-٩]+")


class TerminologyError(ValueError):
    pass


class Terminology:
    def __init__(self, db: Database, audit: Any = None) -> None:
        self.db, self.audit = db, audit

    def list(self, project_id: int | None = None, *, include_builtin: bool = True) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM voice_terms WHERE project_id IS NULL" +
                             (" OR project_id=?" if project_id else "") + " ORDER BY term",
                             (project_id,) if project_id else ())
        out = [{**r, "aliases": loads(r["aliases"], []), "builtin": False} for r in rows]
        if include_builtin:
            have = {r["term"].lower() for r in out}
            out += [{"id": None, "project_id": None, "term": t, "aliases": a, "spoken_as": s, "language": "",
                     "category": "technical", "builtin": True} for t, a, s in BUILTIN_TERMS if t.lower() not in have]
        return out

    def add(self, *, term: str, aliases: list[str] | None = None, spoken_as: str = "", language: str = "",
            category: str = "", project_id: int | None = None, actor: str) -> int:
        term = (term or "").strip()
        if not term or len(term) > 120 or re.search(r"[<>\n]", term):
            raise TerminologyError("term is required (max 120 characters, one line)")
        al = [a.strip() for a in (aliases or []) if a and a.strip()][:20]
        if any(len(a) > 120 for a in al):
            raise TerminologyError("aliases are limited to 120 characters each")
        if language not in ("", "en", "ar"):
            raise TerminologyError("language must be en, ar or empty")
        cur = self.db.execute("INSERT INTO voice_terms (project_id, term, aliases, spoken_as, language, category,"
                              " created_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
                              (project_id, term, dumps(al), spoken_as.strip()[:200], language, category.strip()[:60],
                               actor, now_iso()))
        if self.audit:
            self.audit.record(actor=actor, action="voice.term.add", project_id=project_id, details={"term": term})
        return int(cur.lastrowid)

    def delete(self, tid: int, *, actor: str) -> None:
        row = self.db.one("SELECT * FROM voice_terms WHERE id=?", (tid,))
        if not row:
            raise LookupError("term not found")
        self.db.execute("DELETE FROM voice_terms WHERE id=?", (tid,))
        if self.audit:
            self.audit.record(actor=actor, action="voice.term.delete", project_id=row["project_id"],
                              details={"term": row["term"]})

    def prompt(self, project_id: int | None, previous_text: str = "", limit_chars: int = 600) -> str:
        """Whisper initial prompt: the vocabulary, then the end of the text so far (keeps long dictation coherent)."""
        terms = ", ".join(t["term"] for t in self.list(project_id))
        tail = previous_text[-250:] if previous_text else ""
        out = (f"Glossary: {terms}." + (f" {tail}" if tail else ""))
        return out[-limit_chars:]

    def review(self, text: str, project_id: int | None) -> list[dict[str, Any]]:
        """Suggestions for the person to accept, never applied automatically."""
        out: list[dict[str, Any]] = []
        low = text.lower()
        for t in self.list(project_id):
            for a in t["aliases"]:
                for m in re.finditer(r"(?<!\w)" + re.escape(a.lower()) + r"(?!\w)", low):
                    out.append({"type": "term", "start": m.start(), "end": m.end(), "heard": text[m.start():m.end()],
                                "suggestion": t["term"], "reason": "known mis-recognition of a glossary term"})
        for m in NUMBER_RX.finditer(text):
            out.append({"type": "value", "start": m.start(), "end": m.end(), "heard": m.group(0), "suggestion": None,
                        "reason": "number, date or amount: please confirm it was heard correctly"})
        out.sort(key=lambda s: s["start"])
        return out[:100]

    def for_speech(self, text: str, project_id: int | None = None) -> str:
        """Apply pronunciations before synthesis (the displayed text is unchanged)."""
        for t in sorted(self.list(project_id), key=lambda x: -len(x["term"])):
            if t.get("spoken_as"):
                text = re.sub(r"(?<![\w#.])" + re.escape(t["term"]) + r"(?![\w#])", t["spoken_as"], text)
        return text
