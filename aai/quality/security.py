"""Security scanning of a project's workspace (spec 23), with findings that people triage.

Scanners:

* ``builtin``: always available, pure Python. Hard-coded secrets and private keys, SQL built by string
  concatenation, command execution through a shell, unsafe deserialisation, weak hashing, disabled TLS
  verification and unsafe HTML insertion, for Java, C#, PHP, Python, JavaScript/TypeScript and config files.
  Pattern rules find candidates; a person decides whether each one is real.
* ``bandit`` (Python), ``semgrep`` (with rule files in the project's ``.semgrep/`` folder only, metrics off) and
  ``dotnet list package --vulnerable`` are used only when installed on the server; otherwise the scan says so.

Each finding has a fingerprint (tool, rule, file, the matched line's text). A finding a person marked as a false
positive or accepted risk keeps that decision in later scans while the line is unchanged, and the reason and the
person are recorded. Nothing here changes the project's files.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argv lists, no shell
from pathlib import Path
from typing import Any, Callable

from ..storage.db import Database, dumps, loads, now_iso

SEVERITIES = ("critical", "high", "medium", "low", "info")
TRIAGE = ("open", "false_positive", "accepted_risk", "fixed")
SKIP_DIRS = {".git", ".aai_human", "node_modules", "bin", "obj", "target", "build", "dist", "vendor", "__pycache__", ".venv",
             "venv", "packages", ".idea", ".vs"}
MAX_FILES, MAX_BYTES = 20000, 1_500_000

ANY = None
# (id, severity, CWE, extensions or ANY, regex, message)
RULES: list[tuple[str, str, str, set[str] | None, str, str]] = [
    ("private-key", "critical", "CWE-321", ANY, r"-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----",
     "Private key stored in the source"),
    ("aws-access-key", "critical", "CWE-798", ANY, r"\bAKIA[0-9A-Z]{16}\b", "Cloud access key in the source"),
    ("hardcoded-password", "high", "CWE-798", ANY,
     r"(?i)\b(password|passwd|pwd|secret|api[_-]?key)\b\s*[:=]\s*[\"'][^\"'\s$%{}<>]{6,}[\"']",
     "Password or key written in the source; read it from protected configuration instead"),
    ("connstring-password", "high", "CWE-798", {".config", ".json", ".xml", ".properties", ".yml", ".yaml", ".ini",
                                                ".env", ".cs", ".java", ".php", ".py"},
     r"(?i)(password|pwd)\s*=\s*[^;\"'\s$%{}]{4,}\s*;", "Password inside a connection string"),
    ("sql-concat", "high", "CWE-89", {".java", ".cs", ".php", ".py", ".js", ".ts", ".vb"},
     r"(?i)[\"'`]\s*(select|insert|update|delete)\b[^\"'`]*\b(from|into|set|where)\b[^\"'`]*[\"'`]\s*(\+|\.|\|\|)\s*\$?\w",
     "SQL built by joining text with variables; use a parameterised query"),
    ("sql-format", "high", "CWE-89", {".py", ".cs"},
     r"(?i)(execute|ExecuteReader|ExecuteNonQuery|SqlCommand)\s*\(\s*(f[\"']|\$\")[^\"']*(select|insert|update|delete)",
     "SQL built with string formatting; use parameters"),
    ("php-request-sql", "critical", "CWE-89", {".php"},
     r"(?i)(mysql_query|mysqli_query|->query)\s*\([^)]*\$_(GET|POST|REQUEST|COOKIE)",
     "Request data passed straight into a SQL query"),
    ("shell-exec", "high", "CWE-78", {".py"}, r"(os\.system\(|subprocess\.\w+\([^)]*shell\s*=\s*True)",
     "Command run through the shell"),
    ("runtime-exec", "medium", "CWE-78", {".java"}, r"Runtime\.getRuntime\(\)\.exec\(", "Operating system command run"),
    ("process-start", "medium", "CWE-78", {".cs"}, r"Process\.Start\(\s*\"cmd", "Command run through cmd.exe"),
    ("php-exec", "high", "CWE-78", {".php"}, r"\b(shell_exec|system|passthru|exec|popen)\s*\(\s*\$",
     "Command run with a variable"),
    ("eval", "high", "CWE-95", {".py", ".js", ".ts", ".php"}, r"(?<![\w.])eval\s*\(", "eval() runs text as code"),
    ("unsafe-deserialize", "high", "CWE-502", {".py", ".java", ".cs", ".php"},
     r"(pickle\.loads?\(|yaml\.load\((?![^)]*SafeLoader)|ObjectInputStream\(|BinaryFormatter\(|\bunserialize\s*\(\s*\$)",
     "Unsafe deserialisation of data"),
    ("weak-hash", "medium", "CWE-328", {".py", ".java", ".cs", ".php", ".js", ".ts"},
     r"(?i)(hashlib\.(md5|sha1)\(|MessageDigest\.getInstance\(\"(MD5|SHA-?1)\"|\b(MD5|SHA1)\.Create\(|\bmd5\(\$|createHash\(['\"](md5|sha1))",
     "MD5/SHA-1 is not suitable for passwords or signatures"),
    ("tls-verify-off", "high", "CWE-295", {".py", ".cs", ".java", ".js", ".ts", ".php"},
     r"(verify\s*=\s*False|ServerCertificateValidationCallback\s*=|rejectUnauthorized\s*:\s*false|"
     r"CURLOPT_SSL_VERIFYPEER\s*,\s*(false|0)|TrustAllCerts|NoopHostnameVerifier)",
     "TLS certificate checking is switched off"),
    ("inner-html", "medium", "CWE-79", {".js", ".ts", ".html", ".cshtml", ".jsp", ".php"},
     r"\.(innerHTML|outerHTML)\s*=(?!=)\s*(?![\"'`]\s*;)", "HTML inserted from a variable (cross-site scripting risk)"),
    ("php-echo-request", "high", "CWE-79", {".php"}, r"echo\s+\$_(GET|POST|REQUEST)", "Request data printed without"
     " escaping"),
    ("debug-enabled", "low", "CWE-489", {".config", ".json", ".py", ".properties", ".yml", ".yaml"},
     r"(?i)(<compilation[^>]+debug=\"true\"|\bDEBUG\s*=\s*True\b|customErrors\s+mode=\"Off\")",
     "Debug mode or detailed errors switched on"),
]
_COMPILED = [(i, s, c, e, re.compile(rx), m) for i, s, c, e, rx, m in RULES]


def fingerprint(tool: str, rule: str, file: str, text: str) -> str:
    return hashlib.sha256(f"{tool}|{rule}|{file}|{' '.join(text.split())}".encode()).hexdigest()[:32]


def iter_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            p = Path(dirpath) / name
            try:
                if p.is_symlink() or p.stat().st_size > MAX_BYTES:
                    continue
            except OSError:
                continue
            out.append(p)
            if len(out) >= MAX_FILES:
                return out
    return out


def builtin_scan(root: Path) -> list[dict[str, Any]]:
    findings = []
    for p in iter_files(root):
        ext = p.suffix.lower() if p.suffix else p.name.lower()
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "\x00" in text[:2000]:
            continue
        rel = p.relative_to(root).as_posix()
        is_test = bool(re.search(r"(^|/)(tests?|spec|__tests__)/|_test\.|\.test\.|Tests?\.", rel))
        for n, line in enumerate(text.splitlines(), 1):
            if len(line) > 2000:
                continue
            for rid, sev, cwe, exts, rx, msg in _COMPILED:
                if exts is not None and ext not in exts:
                    continue
                if rx.search(line):
                    if is_test and rid in ("hardcoded-password", "connstring-password"):
                        sev = "low"
                    findings.append({"tool": "builtin", "rule": rid, "severity": sev, "cwe": cwe, "file": rel,
                                     "line": n, "message": msg, "text": line.strip()[:300]})
    return findings


def _run(argv: list[str], cwd: Path, timeout: int = 900) -> tuple[int | None, str]:
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)  # nosec B603
        return p.returncode, p.stdout + ("\n" + p.stderr if p.stderr else "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e)


def bandit_scan(root: Path) -> tuple[list[dict[str, Any]], str]:
    exe = shutil.which("bandit")
    if not exe:
        return [], "bandit not installed"
    code, out = _run([exe, "-r", ".", "-f", "json", "-q", "-x", ",".join(f"./{d}" for d in SKIP_DIRS)], root)
    try:
        data = json.loads(out[out.index("{"):])
    except ValueError:
        return [], f"bandit failed (exit {code}): {out[-300:]}"
    sev = {"HIGH": "high", "MEDIUM": "medium", "LOW": "low"}
    return [{"tool": "bandit", "rule": r["test_id"], "severity": sev.get(r["issue_severity"], "low"),
             "cwe": f"CWE-{r.get('issue_cwe', {}).get('id')}" if r.get("issue_cwe") else None,
             "file": Path(r["filename"]).as_posix().lstrip("./"), "line": r["line_number"],
             "message": r["issue_text"], "text": (r.get("code") or "").strip().splitlines()[0][:300] if r.get("code")
             else ""} for r in data.get("results", [])], f"bandit: {len(data.get('results', []))} result(s)"


def semgrep_scan(root: Path) -> tuple[list[dict[str, Any]], str]:
    exe = shutil.which("semgrep")
    rules = root / ".semgrep"
    if not exe:
        return [], "semgrep not installed"
    if not rules.is_dir():
        return [], "semgrep installed, but the project has no .semgrep rule folder (no rules are downloaded)"
    code, out = _run([exe, "scan", "--config", str(rules), "--json", "--metrics=off", "--disable-version-check", "."],
                     root)
    try:
        data = json.loads(out[out.index("{"):])
    except ValueError:
        return [], f"semgrep failed (exit {code}): {out[-300:]}"
    sev = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}
    res = data.get("results", [])
    return [{"tool": "semgrep", "rule": r["check_id"], "severity": sev.get(r["extra"].get("severity"), "medium"),
             "cwe": None, "file": r["path"], "line": r["start"]["line"], "message": r["extra"].get("message", "")[:500],
             "text": (r["extra"].get("lines") or "").strip()[:300]} for r in res], f"semgrep: {len(res)} result(s)"


def dotnet_vuln_scan(root: Path) -> tuple[list[dict[str, Any]], str]:
    exe = shutil.which("dotnet")
    projects = [p for p in iter_files(root) if p.suffix in (".csproj", ".sln")]
    if not projects:
        return [], "no .NET project"
    if not exe:
        return [], ".NET SDK not installed (vulnerable package check skipped)"
    target = next((p for p in projects if p.suffix == ".sln"), projects[0])
    code, out = _run([exe, "list", str(target), "package", "--vulnerable", "--include-transitive", "--format", "json"],
                     root, timeout=300)
    try:
        data = json.loads(out[out.index("{"):])
    except ValueError:
        return [], f"dotnet vulnerable package check unavailable (exit {code}; it needs the package source's" \
                   " vulnerability data, which an offline server may not have)"
    found = []
    for proj in data.get("projects", []):
        for fw in proj.get("frameworks", []):
            for pkg in fw.get("topLevelPackages", []) + fw.get("transitivePackages", []):
                for v in pkg.get("vulnerabilities", []):
                    found.append({"tool": "dotnet", "rule": f"vulnerable-package:{pkg['id']}",
                                  "severity": str(v.get("severity", "medium")).lower(), "cwe": "CWE-1395",
                                  "file": Path(proj["path"]).name, "line": None,
                                  "message": f"{pkg['id']} {pkg.get('resolvedVersion')} has a known vulnerability:"
                                             f" {v.get('advisoryurl')}", "text": f"{pkg['id']}@{pkg.get('resolvedVersion')}"})
    return found, f"dotnet: {len(found)} vulnerable package(s)"


EXTERNAL: dict[str, Callable[[Path], tuple[list[dict[str, Any]], str]]] = {
    "bandit": bandit_scan, "semgrep": semgrep_scan, "dotnet": dotnet_vuln_scan}


class SecurityScanner:
    def __init__(self, db: Database, *, workspace_of: Callable[[int], Path], audit: Any) -> None:
        self.db, self.workspace_of, self.audit = db, workspace_of, audit

    @staticmethod
    def tools() -> dict[str, str]:
        out = {"builtin": "available (pattern rules for secrets, injection, unsafe execution and crypto)"}
        for name in EXTERNAL:
            out[name] = "installed" if shutil.which(name) else "not installed"
        return out

    def scan(self, project_id: int, *, actor: str) -> dict[str, Any]:
        root = self.workspace_of(project_id)
        if not root.is_dir():
            raise ValueError("The project has no workspace yet.")
        cur = self.db.execute("INSERT INTO security_scans (project_id, tools, status, created_by, started_at) VALUES"
                              " (?,?,?,?,?)", (project_id, dumps(["builtin", *EXTERNAL]), "running", actor, now_iso()))
        sid = int(cur.lastrowid)
        notes = {}
        try:
            found = builtin_scan(root)
            notes["builtin"] = f"{len(found)} result(s)"
            for name, fn in EXTERNAL.items():
                more, note = fn(root)
                found += more
                notes[name] = note
        except Exception as e:
            self.db.execute("UPDATE security_scans SET status='failed', error=?, finished_at=? WHERE id=?",
                            (str(e)[:1000], now_iso(), sid))
            raise
        prior = {r["fingerprint"]: r for r in self.db.query(
            "SELECT fingerprint, status, note, decided_by FROM security_findings WHERE project_id=? AND status IN"
            " ('false_positive','accepted_risk') ORDER BY id", (project_id,))}
        counts: dict[str, int] = {}
        for f in found:
            fp = fingerprint(f["tool"], f["rule"], f["file"], f.get("text", ""))
            keep = prior.get(fp)
            status = keep["status"] if keep else "open"
            self.db.execute("INSERT INTO security_findings (scan_id, project_id, tool, rule, severity, file, line,"
                            " message, cwe, fingerprint, status, note, decided_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (sid, project_id, f["tool"], f["rule"], f["severity"], f["file"], f["line"],
                             f["message"], f["cwe"], fp, status, keep["note"] if keep else None,
                             keep["decided_by"] if keep else None))
            if status == "open":
                counts[f["severity"]] = counts.get(f["severity"], 0) + 1
        # findings that were open in the previous scan and are gone now are recorded as fixed
        prev = self.db.one("SELECT id FROM security_scans WHERE project_id=? AND status='completed' AND id<? ORDER BY"
                           " id DESC LIMIT 1", (project_id, sid))
        fixed = 0
        if prev:
            now_fps = {fingerprint(f["tool"], f["rule"], f["file"], f.get("text", "")) for f in found}
            for r in self.db.query("SELECT id, fingerprint FROM security_findings WHERE scan_id=? AND status='open'",
                                   (prev["id"],)):
                if r["fingerprint"] not in now_fps:
                    self.db.execute("UPDATE security_findings SET status='fixed' WHERE id=?", (r["id"],))
                    fixed += 1
        summary = {"open": counts, "total": len(found), "fixed_since_last_scan": fixed, "tools": notes}
        self.db.execute("UPDATE security_scans SET status='completed', summary=?, finished_at=? WHERE id=?",
                        (dumps(summary), now_iso(), sid))
        self.audit.record(actor=actor, action="security.scan", project_id=project_id, target=f"security_scan:{sid}",
                          details={"open": counts, "total": len(found)})
        return self.get(sid)

    def get(self, sid: int) -> dict[str, Any]:
        s = self.db.one("SELECT * FROM security_scans WHERE id=?", (sid,))
        if not s:
            raise ValueError("Unknown scan")
        s["tools"], s["summary"] = loads(s["tools"], []), loads(s["summary"], {})
        return s

    def scans(self, project_id: int) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM security_scans WHERE project_id=? ORDER BY id DESC LIMIT 50", (project_id,))
        for s in rows:
            s["tools"], s["summary"] = loads(s["tools"], []), loads(s["summary"], {})
        return rows

    def findings(self, scan_id: int, status: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM security_findings WHERE scan_id=?"
        params: list[Any] = [scan_id]
        if status:
            sql += " AND status=?"
            params.append(status)
        return self.db.query(sql + " ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium'"
                             " THEN 2 WHEN 'low' THEN 3 ELSE 4 END, file, line", params)

    def finding(self, fid: int) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM security_findings WHERE id=?", (fid,))
        if not r:
            raise ValueError("Unknown finding")
        return r

    def triage(self, fid: int, status: str, note: str, actor: str) -> dict[str, Any]:
        if status not in ("open", "false_positive", "accepted_risk"):
            raise ValueError("Status must be open, false_positive or accepted_risk")
        if status != "open" and len(note.strip()) < 10:
            raise ValueError("Give the reason (at least 10 characters)")
        f = self.finding(fid)
        self.db.execute("UPDATE security_findings SET status=?, note=?, decided_by=? WHERE id=?",
                        (status, note.strip()[:2000] or None, actor, fid))
        self.audit.record(actor=actor, action="security.triage", project_id=f["project_id"],
                          target=f"security_finding:{fid}", details={"status": status, "rule": f["rule"],
                                                                      "severity": f["severity"]})
        return self.finding(fid)
