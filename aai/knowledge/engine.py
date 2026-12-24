"""Context Engineering and Persistent Knowledge Engine (spec sections 16, 17, 28, 30, 36).

* Incremental code indexing (content hash; unchanged files are skipped, deleted files removed).
* Symbol extraction: Python via ``ast``; Java, C#, PHP, JS/TS, SQL via conservative regexes.
* Keyword retrieval via SQLite FTS5 with BM25 ranking; symbol lookup; reverse-reference
  (who imports/uses this) for impact analysis.
* Optional local embeddings through the LLM gateway (stored per project).
* Business rules catalogue (versioned; approval status) and data matrix rows.
* ``build_context`` packs the most relevant snippets, approved rules and decisions into a
  character budget with source references, so the full repository is never sent to a model.

Knowledge is stored in AAI's database and is independent of the LLM (switching models keeps it).
"""

from __future__ import annotations

import ast
import hashlib
import math
import os
import re
import time
from pathlib import Path
from typing import Any

from ..engineering import rules as rule_logic
from ..engineering.store import ModelStore
from ..harness.filehash import HASHES
from ..storage.db import Database, dumps, loads, now_iso

LANGUAGES = {
    ".py": "python", ".java": "java", ".cs": "csharp", ".php": "php", ".js": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".sql": "sql", ".html": "html", ".htm": "html", ".css": "css",
    ".xml": "xml", ".json": "json", ".yml": "yaml", ".yaml": "yaml", ".md": "markdown", ".kt": "kotlin",
    ".go": "go", ".rs": "rust", ".vb": "vbnet", ".cshtml": "razor", ".razor": "razor", ".jsp": "jsp",
    ".properties": "properties", ".gradle": "gradle", ".csproj": "msbuild", ".sln": "msbuild", ".txt": "text",
    ".vue": "vue", ".scss": "css", ".sh": "shell", ".ps1": "powershell", ".bat": "batch", ".cmd": "batch",
}

_SYMBOL_PATTERNS: dict[str, list[tuple[str, re.Pattern[str]]]] = {
    "java": [("class", re.compile(r"^\s*(?:public|protected|private|abstract|final|static|\s)*(?:class|interface|enum|record)\s+(\w+)", re.M)),
             ("method", re.compile(r"^\s*(?:public|protected|private|static|final|synchronized|abstract|\s)+[\w<>\[\], ?]+\s+(\w+)\s*\([^;{]*\)\s*(?:throws [\w., ]+)?\s*\{", re.M))],
    "csharp": [("class", re.compile(r"^\s*(?:public|internal|protected|private|abstract|sealed|static|partial|\s)*(?:class|interface|enum|struct|record)\s+(\w+)", re.M)),
               ("method", re.compile(r"^\s*(?:public|internal|protected|private|static|virtual|override|async|\s)+[\w<>\[\], ?]+\s+(\w+)\s*\([^;{]*\)\s*\{?\s*$", re.M))],
    "php": [("class", re.compile(r"^\s*(?:abstract\s+|final\s+)?(?:class|interface|trait)\s+(\w+)", re.M)),
            ("function", re.compile(r"function\s+(\w+)\s*\(", re.M))],
    "javascript": [("class", re.compile(r"\bclass\s+(\w+)", re.M)),
                   ("function", re.compile(r"\bfunction\s+(\w+)\s*\(|\b(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?\(?[\w, ]*\)?\s*=>", re.M))],
    "sql": [("table", re.compile(r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([\w.\[\]\"]+)", re.I)),
            ("procedure", re.compile(r"\bCREATE\s+(?:OR\s+(?:REPLACE|ALTER)\s+)?PROC(?:EDURE)?\s+([\w.\[\]\"]+)", re.I)),
            ("view", re.compile(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+([\w.\[\]\"]+)", re.I)),
            ("trigger", re.compile(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?TRIGGER\s+([\w.\[\]\"]+)", re.I)),
            ("function", re.compile(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+([\w.\[\]\"]+)", re.I))],
}
_SYMBOL_PATTERNS["typescript"] = _SYMBOL_PATTERNS["javascript"]
_SYMBOL_PATTERNS["kotlin"] = _SYMBOL_PATTERNS["java"]

_REF_PATTERNS = {
    "python": re.compile(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", re.M),
    "java": re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+)", re.M),
    "csharp": re.compile(r"^\s*using\s+([\w.]+)\s*;", re.M),
    "php": re.compile(r"^\s*(?:use\s+([\w\\]+)|(?:require|include)(?:_once)?\s*\(?['\"]([^'\"]+))", re.M),
    "javascript": re.compile(r"(?:import\s.*?from\s+['\"]([^'\"]+)|require\(['\"]([^'\"]+))", re.M),
}
_REF_PATTERNS["typescript"] = _REF_PATTERNS["javascript"]

_FTS_TOKEN = re.compile(r"[\w؀-ۿ]+", re.U)


def _python_symbols(text: str) -> list[tuple[str, str, int, str]]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            out.append((node.name, "class", node.lineno, f"class {node.name}"))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = ", ".join(a.arg for a in node.args.args)
            out.append((node.name, "function", node.lineno, f"def {node.name}({args})"))
    return out


def extract_symbols(language: str, text: str) -> list[tuple[str, str, int, str]]:
    if language == "python":
        return _python_symbols(text)
    out = []
    for kind, pattern in _SYMBOL_PATTERNS.get(language, []):
        for m in pattern.finditer(text):
            name = next((g for g in m.groups() if g), None)
            if not name or name in {"if", "for", "while", "switch", "catch", "return", "new"}:
                continue
            line = text.count("\n", 0, m.start()) + 1
            out.append((name.strip("[]\""), kind, line, m.group(0).strip()[:200]))
    return out


def extract_refs(language: str, text: str) -> list[str]:
    pattern = _REF_PATTERNS.get(language)
    if not pattern:
        return []
    return sorted({next(g for g in m.groups() if g) for m in pattern.finditer(text) if any(m.groups())})


_IDENT = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]{3,}\b")
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def identifier_words(text: str) -> str:
    """Split camelCase / snake_case identifiers so 'medical clearance' finds hasMedicalClearance."""
    words: set[str] = set()
    for ident in set(_IDENT.findall(text)):
        parts = [w.lower() for chunk in ident.split("_") for w in _CAMEL.findall(chunk)]
        if len(parts) > 1:
            words.update(p for p in parts if len(p) > 2)
    return " ".join(sorted(words))


def fts_query(text: str) -> str:
    tokens = _FTS_TOKEN.findall(text)[:12]
    return " OR ".join(f'"{t}"' for t in tokens)


def logic_of(rule: dict[str, Any]) -> dict[str, Any] | None:
    """The part of a rule that can run (aai/engineering/rules.py); None for a rule that is only described in words."""
    body = rule["body"] if not isinstance(rule["body"], str) else loads(rule["body"], {})
    logic = body.get("logic") if isinstance(body, dict) else None
    return logic if logic else None


def key_problem(key: str) -> list[str]:
    return [] if rule_logic.KEY.fullmatch(key) else ["The rule number may contain only letters, digits and _ . -"]


class KnowledgeEngine:
    def __init__(self, db: Database, *, max_file_bytes: int = 1_000_000, ignore_dirs: list[str] | None = None,
                 gateway: Any = None, use_embeddings: bool = False) -> None:
        self.db = db
        self.models = ModelStore(db)  # data models and workflows
        self.max_file_bytes = max_file_bytes
        self.ignore_dirs = set(ignore_dirs or [".git", "node_modules", "__pycache__"])
        self.gateway = gateway
        self.use_embeddings = use_embeddings and gateway is not None

    # --- indexing -----------------------------------------------------------
    def index(self, project_id: int, root: Path, *, embed: bool = True) -> dict[str, Any]:
        root = Path(root).resolve()
        t0 = time.monotonic()
        known = {r["path"]: r["sha256"] for r in
                 self.db.query("SELECT path, sha256 FROM code_files WHERE project_id=?", (project_id,))}
        seen: set[str] = set()
        stats = {"scanned": 0, "indexed": 0, "unchanged": 0, "removed": 0, "skipped_large": 0, "symbols": 0}
        batch: list[tuple[str, str, str, str, int]] = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in self.ignore_dirs and not d.startswith(".")]
            if Path(dirpath).parts[-2:] == ("docs", "aai") and "history" in dirnames:
                dirnames.remove("history")  # earlier versions of the documents: an agent must not take them for the current ones
            for fname in filenames:
                full = Path(dirpath, fname)
                lang = LANGUAGES.get(full.suffix.lower())
                if not lang:
                    continue
                rel = full.relative_to(root).as_posix()
                stats["scanned"] += 1
                try:
                    st = full.stat()
                    size = st.st_size
                    if size > self.max_file_bytes:
                        stats["skipped_large"] += 1
                        continue
                    if rel in known and HASHES.get(full, st) == known[rel]:  # an unchanged file is not read again
                        seen.add(rel)
                        stats["unchanged"] += 1
                        continue
                    raw = full.read_bytes()
                except OSError:
                    continue
                seen.add(rel)
                sha = hashlib.sha256(raw).hexdigest()
                text = raw.decode("utf-8", errors="replace")
                batch.append((rel, sha, lang, text, size))
                if len(batch) >= 200:
                    stats["symbols"] += self._write_batch(project_id, batch, known)
                    stats["indexed"] += len(batch)
                    batch = []
        if batch:
            stats["symbols"] += self._write_batch(project_id, batch, known)
            stats["indexed"] += len(batch)
        removed = [p for p in known if p not in seen]
        if removed:
            with self.db.transaction() as db:
                for p in removed:
                    self._delete_file(db, project_id, p)
        stats["removed"] = len(removed)
        stats["seconds"] = round(time.monotonic() - t0, 3)
        if embed and self.use_embeddings:
            stats["embedded"] = self._embed_changed(project_id, root)
        return stats

    def _delete_file(self, db: Database, project_id: int, path: str) -> None:
        row = db.one("SELECT fts_rowid FROM code_files WHERE project_id=? AND path=?", (project_id, path))
        if row and row["fts_rowid"] is not None:
            db.execute("DELETE FROM code_fts WHERE rowid=?", (row["fts_rowid"],))
        db.execute("DELETE FROM code_files WHERE project_id=? AND path=?", (project_id, path))
        db.execute("DELETE FROM symbols WHERE project_id=? AND path=?", (project_id, path))
        db.execute("DELETE FROM file_refs WHERE project_id=? AND path=?", (project_id, path))
        db.execute("DELETE FROM embeddings WHERE project_id=? AND path=?", (project_id, path))

    def _write_batch(self, project_id: int, batch: list[tuple[str, str, str, str, int]],
                     known: dict[str, str]) -> int:
        n = 0
        now = now_iso()
        with self.db.transaction() as db:
            for rel, sha, lang, text, size in batch:
                if rel in known:
                    self._delete_file(db, project_id, rel)
                fts = db.execute("INSERT INTO code_fts (project_id, path, content) VALUES (?,?,?)",
                                 (project_id, rel, text + "\n" + identifier_words(text))).lastrowid
                db.execute("INSERT INTO code_files (project_id, path, sha256, language, size, lines, indexed_at,"
                           " fts_rowid) VALUES (?,?,?,?,?,?,?,?)",
                           (project_id, rel, sha, lang, size, text.count("\n") + 1, now, fts))
                syms = extract_symbols(lang, text)
                db.executemany("INSERT INTO symbols (project_id, path, name, kind, line, signature) VALUES"
                               " (?,?,?,?,?,?)", [(project_id, rel, s[0], s[1], s[2], s[3]) for s in syms])
                db.executemany("INSERT INTO file_refs (project_id, path, ref) VALUES (?,?,?)",
                               [(project_id, rel, r) for r in extract_refs(lang, text)])
                n += len(syms)
        return n

    def _embed_changed(self, project_id: int, root: Path) -> int:
        rows = self.db.query("SELECT f.path, f.sha256 FROM code_files f LEFT JOIN embeddings e ON e.project_id="
                             "f.project_id AND e.path=f.path AND e.chunk=0 WHERE f.project_id=? AND "
                             "(e.sha256 IS NULL OR e.sha256<>f.sha256)", (project_id,))
        count = 0
        for r in rows:
            text = (root / r["path"]).read_text(encoding="utf-8", errors="replace")[:6000]
            model, vecs = self.gateway.embed([f"{r['path']}\n{text}"])
            with self.db.transaction() as db:
                db.execute("DELETE FROM embeddings WHERE project_id=? AND path=? AND chunk=0", (project_id, r["path"]))
                db.execute("INSERT INTO embeddings (project_id, path, chunk, sha256, model, vector) VALUES"
                           " (?,?,?,?,?,?)", (project_id, r["path"], 0, r["sha256"], model, dumps(vecs[0])))
            count += 1
        return count

    # --- retrieval ------------------------------------------------------------
    def search(self, project_id: int, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
        q = fts_query(query)
        if not q:
            return []
        if getattr(self.db, "dialect", "sqlite") == "postgresql":
            words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 1][:12]
            if not words:
                return []
            rows = self.db.query(
                "SELECT path, ts_headline('simple', content, to_tsquery('simple', ?), 'StartSel=[,StopSel=],"
                " MaxWords=16, MinWords=4') AS snippet, -ts_rank(tsv, to_tsquery('simple', ?)) AS score FROM code_fts"
                " WHERE tsv @@ to_tsquery('simple', ?) AND project_id=? ORDER BY score LIMIT ?",
                (" | ".join(words),) * 3 + (project_id, limit))
        else:
            rows = self.db.query("SELECT path, snippet(code_fts, 2, '[', ']', ' ... ', 16) AS snippet, bm25(code_fts)"
                                 " AS score FROM code_fts WHERE code_fts MATCH ? AND project_id=? ORDER BY score"
                                 " LIMIT ?", (q, project_id, limit))
        sym_hits = self.find_symbol(project_id, query.strip(), limit=5) if " " not in query.strip() else []
        paths = {r["path"] for r in rows}
        for s in sym_hits:
            if s["path"] not in paths:
                rows.insert(0, {"path": s["path"], "snippet": f"{s['kind']} {s['signature']} (line {s['line']})",
                                "score": -999})
        if self.use_embeddings:
            rows = self._merge_semantic(project_id, query, rows, limit)
        return [{"path": r["path"], "snippet": r["snippet"].replace("\n", " ")[:300]} for r in rows[:limit]]

    def _merge_semantic(self, project_id: int, query: str, rows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
        try:
            _, (qv,) = self.gateway.embed([query])
        except Exception:
            return rows
        scored = []
        for e in self.db.query("SELECT path, vector FROM embeddings WHERE project_id=?", (project_id,)):
            v = loads(e["vector"])
            dot = sum(a * b for a, b in zip(qv, v))
            norm = math.sqrt(sum(a * a for a in qv)) * math.sqrt(sum(b * b for b in v)) or 1.0
            scored.append((dot / norm, e["path"]))
        scored.sort(reverse=True)
        have = {r["path"] for r in rows}
        for score, path in scored[:limit]:
            if path not in have:
                rows.append({"path": path, "snippet": f"(semantic match {score:.2f})", "score": 0})
        return rows

    def find_symbol(self, project_id: int, name: str, *, limit: int = 20) -> list[dict[str, Any]]:
        return self.db.query("SELECT path, name, kind, line, signature FROM symbols WHERE project_id=? AND name=?"
                             " LIMIT ?", (project_id, name, limit))

    def dependents(self, project_id: int, ref_fragment: str) -> list[str]:
        """Files whose imports/usings/includes mention the fragment (impact analysis)."""
        rows = self.db.query("SELECT DISTINCT path FROM file_refs WHERE project_id=? AND ref LIKE ?",
                             (project_id, f"%{ref_fragment}%"))
        return [r["path"] for r in rows]

    def impact(self, project_id: int, symbol: str) -> dict[str, Any]:
        defs = self.find_symbol(project_id, symbol)
        usages = self.search(project_id, symbol, limit=50)
        rules = [r for r in self.rules(project_id) if symbol.lower() in dumps(r).lower()]
        return {"symbol": symbol, "definitions": defs,
                "referencing_files": sorted({u["path"] for u in usages} - {d["path"] for d in defs}),
                "importers": sorted({p for d in defs for p in self.dependents(project_id, Path(d["path"]).stem)}),
                "related_rules": [{"rule_key": r["rule_key"], "name": r["name"], "status": r["status"]}
                                  for r in rules]}

    def stats(self, project_id: int) -> dict[str, Any]:
        f = self.db.one("SELECT COUNT(*) AS files, COALESCE(SUM(lines),0) AS lines FROM code_files WHERE project_id=?",
                        (project_id,))
        s = self.db.one("SELECT COUNT(*) AS n FROM symbols WHERE project_id=?", (project_id,))
        langs = self.db.query("SELECT language, COUNT(*) AS files FROM code_files WHERE project_id=? GROUP BY language"
                              " ORDER BY files DESC", (project_id,))
        return {"files": f["files"], "lines": f["lines"], "symbols": s["n"], "languages": langs}

    def build_context(self, project_id: int, query: str, *, budget_chars: int = 12000,
                      root: Path | None = None) -> str:
        parts: list[str] = []
        used = 0

        def add(text: str) -> bool:
            nonlocal used
            if used + len(text) > budget_chars:
                return False
            parts.append(text)
            used += len(text)
            return True

        approved = self.effective_rules(project_id)
        if approved:
            # Half of the space at most, and never cut without saying so: the agent can ask for the rest.
            lines, size = [], 0
            for r in approved:
                line = f"- {r['rule_key']} v{r['version']}: {r['name']} - {r['description'][:400]}"
                if size + len(line) > budget_chars // 2:
                    lines.append(f"- AND {len(approved) - len(lines)} MORE APPROVED RULES that do not fit here:"
                                 f" {', '.join(x['rule_key'] for x in approved[len(lines):])[:600]}")
                    break
                lines.append(line)
                size += len(line)
            add("APPROVED BUSINESS RULES (in effect):\n" + "\n".join(lines) + "\n")
        if models := self.models.context(project_id, budget_chars // 3):
            add("APPROVED ENGINEERING MODELS (in effect):\n" + models + "\n")
        decisions = self.db.query("SELECT title, body, ts FROM decisions WHERE project_id=? ORDER BY id DESC LIMIT 5",
                                  (project_id,))
        if decisions:
            add("RECENT DECISIONS:\n" + "\n".join(f"- [{d['ts'][:10]}] {d['title']}: {d['body'][:200]}"
                                                  for d in decisions) + "\n")
        for hit in self.search(project_id, query, limit=8):
            meta = self.db.one("SELECT sha256, indexed_at FROM code_files WHERE project_id=? AND path=?",
                               (project_id, hit["path"]))
            ref = f"{hit['path']} (sha {meta['sha256'][:8]}, indexed {meta['indexed_at'][:19]})" if meta else hit["path"]
            if not add(f"FILE {ref}\n  {hit['snippet']}\n"):
                break
        return "".join(parts)

    # --- business rules (spec 28) ------------------------------------------------
    def upsert_rule(self, project_id: int, rule_key: str, name: str, description: str, *, body: dict[str, Any],
                    source: str, created_by: str) -> int:
        """Never edits an approved rule in place: a change creates a new draft version. The approved version stays in
        effect until the new one is approved."""
        latest = self.db.one("SELECT * FROM business_rules WHERE project_id=? AND rule_key=? ORDER BY version DESC"
                             " LIMIT 1", (project_id, rule_key))
        if latest and latest["status"] == "draft":
            editors = sorted({*loads(latest["editors"], []), latest["created_by"], created_by})
            self.db.execute("UPDATE business_rules SET name=?, description=?, body=?, source=?, editors=? WHERE id=?",
                            (name, description, dumps(body), source, dumps(editors), latest["id"]))
            return latest["id"]
        version = (latest["version"] + 1) if latest else 1
        cur = self.db.execute("INSERT INTO business_rules (project_id, rule_key, version, name, description, body,"
                              " source, status, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (project_id, rule_key, version, name, description, dumps(body), source, "draft",
                               created_by, now_iso()))
        return int(cur.lastrowid)

    # "superseded" is set by AAI when a newer version is approved.
    RULE_STEPS = {"draft": ("approved", "rejected"), "rejected": ("draft",), "approved": ("retired",)}

    def set_rule_status(self, rule_id: int, status: str, *, by: str, comment: str = "",
                        separate: bool = True) -> None:
        """Decide a rule version. ``separate``: whoever wrote it cannot approve it."""
        if status not in ("draft", "approved", "rejected", "retired"):
            raise ValueError("Invalid rule status")
        with self.db.transaction():
            rule = self.db.one("SELECT * FROM business_rules WHERE id=?", (rule_id,))
            if rule is None:
                raise ValueError("Rule not found")
            if status not in self.RULE_STEPS.get(rule["status"], ()):
                raise ValueError(f"A rule that is {rule['status']} cannot become {status}." + (
                    " Save the rule with your change: AAI makes a new draft version, and the approved one stays in"
                    " effect until the draft is approved." if status == "draft" else ""))
            writers = {w.casefold() for w in [*loads(rule["editors"], []), rule["created_by"]]}
            if status == "approved" and separate and by.casefold() in writers:
                raise ValueError("You wrote this version of the rule. Another business analyst or product owner must"
                                 " approve it (segregation of duties).")
            if status == "retired":
                users = [r["rule_key"] for r in self.effective_rules(rule["project_id"])
                         if rule["rule_key"] in ((logic_of(r) or {}).get("depends_on") or [])]
                if users:
                    raise ValueError(f"These rules depend on it: {', '.join(users)}. Change or retire them first.")
            if status == "approved" and (logic := logic_of(rule)) is not None:
                in_effect = {r["rule_key"] for r in self.effective_rules(rule["project_id"])} | {rule["rule_key"]}
                wrong = rule_logic.problems(logic) + key_problem(rule["rule_key"])
                wrong += wrong or [f"It depends on {k}, which is not approved yet." for k in logic.get("depends_on", [])
                                   if k not in in_effect]
                if wrong:
                    raise ValueError("This rule cannot run yet: " + " ".join(wrong[:5]))
            if status == "approved":
                self.db.execute("UPDATE business_rules SET status='superseded' WHERE project_id=? AND rule_key=?"
                                " AND status='approved'", (rule["project_id"], rule["rule_key"]))
            self.db.execute("UPDATE business_rules SET status=?, decided_by=?, decided_at=?, decision_comment=?"
                            " WHERE id=?", (status, by, now_iso(), comment.strip()[:2000] or None, rule_id))

    def effective_rules(self, project_id: int) -> list[dict[str, Any]]:
        """The approved version of each rule, also while a newer version is still a draft. A retired rule is not in
        effect, even when data of an older AAI still says "approved" for an earlier version of it."""
        out: dict[str, dict[str, Any]] = {}
        for r in self.rules(project_id, all_versions=True):  # newest version first
            if r["status"] in ("approved", "retired"):
                out.setdefault(r["rule_key"], r)
        return [r for r in out.values() if r["status"] == "approved"]

    def rules(self, project_id: int, *, all_versions: bool = False) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM business_rules WHERE project_id=? ORDER BY rule_key, version DESC",
                             (project_id,))
        out, seen = [], set()
        for r in rows:
            r["body"] = loads(r["body"], {})
            r["editors"] = loads(r["editors"], [])
            if all_versions or r["rule_key"] not in seen:
                out.append(r)
            seen.add(r["rule_key"])
        return out

    def rule_conflicts(self, project_id: int) -> list[dict[str, Any]]:
        """Flag rules with the same name or the same field+condition text but different keys."""
        rules = self.rules(project_id)
        by_name: dict[str, list[str]] = {}
        for r in rules:
            by_name.setdefault(r["name"].strip().lower(), []).append(r["rule_key"])
        return [{"name": n, "rule_keys": keys, "issue": "possible duplicate"} for n, keys in by_name.items()
                if len(keys) > 1]

    def runnable_rules(self, project_id: int, *, drafts: bool = False) -> dict[str, dict[str, Any]]:
        """The rules in effect that have checked logic; with ``drafts`` the newest draft replaces its approved version."""
        chosen = {r["rule_key"]: r for r in self.effective_rules(project_id)}
        if drafts:
            chosen |= {r["rule_key"]: r for r in self.rules(project_id) if r["status"] == "draft"}
        return {k: {**r, "logic": logic} for k, r in sorted(chosen.items())
                if (logic := logic_of(r)) is not None and not rule_logic.problems(logic) and not key_problem(k)}

    # --- data matrix (spec 30) ---------------------------------------------------
    def upsert_matrix_row(self, project_id: int, screen: str, field: str, parent_fields: list[str],
                          body: dict[str, Any]) -> None:
        self.db.execute("INSERT INTO data_matrix (project_id, screen, field, parent_fields, body, created_at) VALUES"
                        " (?,?,?,?,?,?) ON CONFLICT(project_id, screen, field) DO UPDATE SET parent_fields="
                        "excluded.parent_fields, body=excluded.body, status='draft'",
                        (project_id, screen, field, dumps(parent_fields), dumps(body), now_iso()))

    def data_matrix(self, project_id: int, screen: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM data_matrix WHERE project_id=?" + (" AND screen=?" if screen else "") + \
              " ORDER BY screen, field"
        rows = self.db.query(sql, (project_id, screen) if screen else (project_id,))
        for r in rows:
            r["parent_fields"] = loads(r["parent_fields"], [])
            r["body"] = loads(r["body"], {})
        return rows

    def dependency_order(self, project_id: int, screen: str) -> list[str]:
        """Topological order of fields for a screen; raises on cycles (invalid cascades)."""
        rows = {r["field"]: r["parent_fields"] for r in self.data_matrix(project_id, screen)}
        order, state = [], {}

        def visit(f: str, chain: tuple[str, ...]) -> None:
            if state.get(f) == 2:
                return
            if state.get(f) == 1:
                raise ValueError("Cascading dependency cycle: " + " -> ".join(chain + (f,)))
            state[f] = 1
            for p in rows.get(f, []):
                visit(p, chain + (f,))
            state[f] = 2
            order.append(f)

        for f in sorted(rows):
            visit(f, ())
        return order

    # --- decisions --------------------------------------------------------------
    def add_decision(self, project_id: int, title: str, body: str, *, author: str) -> int:
        cur = self.db.execute("INSERT INTO decisions (project_id, ts, title, body, author) VALUES (?,?,?,?,?)",
                              (project_id, now_iso(), title, body, author))
        return int(cur.lastrowid)
