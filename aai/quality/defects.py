"""Defect register (spec 21/22): defects from people, failing tests, security findings and support, with fix tasks.

Life cycle: open -> in_progress (a fix task exists) -> fixed (the fix task passed its verification) ->
verified (a QA person confirmed it) -> closed; or rejected (not a defect, with a reason).
"fixed" is set only from the fix task's real result; "verified" only by a person.
"""

from __future__ import annotations

from typing import Any

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj
from ..storage.db import Database, now_iso

SEVERITIES = ("critical", "high", "medium", "low")
SOURCES = ("manual", "test", "security", "support", "review", "agent")
FLOW = {"open": {"in_progress", "rejected"}, "in_progress": {"open", "rejected"},
        "fixed": {"verified", "open"}, "verified": {"closed", "open"}, "closed": {"open"}, "rejected": {"open"}}
FIX_AGENT = "debugging_self_healing"


class DefectError(ValueError):
    pass


class DefectRegister:
    def __init__(self, db: Database, *, orchestrator: Any, audit: Any) -> None:
        self.db, self.orchestrator, self.audit = db, orchestrator, audit

    def create(self, project_id: int, *, title: str, description: str = "", severity: str = "medium",
               source: str = "manual", ref: str | None = None, task_id: int | None = None, actor: str,
               group_name: str | None = None) -> dict[str, Any]:
        title = " ".join(title.split())[:300]
        if len(title) < 5:
            raise DefectError("Give the defect a title (at least 5 characters)")
        if severity not in SEVERITIES or source not in SOURCES:
            raise DefectError(f"Severity must be one of {SEVERITIES}; source one of {SOURCES}")
        self.orchestrator.project(project_id)
        if ref:
            dup = self.db.one("SELECT id FROM defects WHERE project_id=? AND ref=? AND status NOT IN ('closed','rejected')",
                              (project_id, ref))
            if dup:
                return self.get(dup["id"])
        cur = self.db.execute("INSERT INTO defects (project_id, title, description, severity, source, ref, task_id,"
                              " created_by, created_at, group_name) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (project_id, title, description[:20000], severity, source, ref, task_id, actor, now_iso(),
                               (group_name or "").strip()[:120] or None))
        did = int(cur.lastrowid)
        self.audit.record(actor=actor, actor_type="agent" if actor.startswith("agent:") else "user",
                          action="defect.create", project_id=project_id, target=f"defect:{did}",
                          details={"severity": severity, "source": source})
        return self.get(did)

    def from_finding(self, finding: dict[str, Any], actor: str) -> dict[str, Any]:
        return self.create(finding["project_id"], title=f"Security: {finding['message'][:200]}",
                           description=f"{finding['tool']} rule {finding['rule']} ({finding['cwe'] or 'no CWE'}) at"
                                       f" {finding['file']}:{finding['line']}", severity=finding["severity"]
                           if finding["severity"] in SEVERITIES else "low", source="security",
                           ref=f"security_finding:{finding['fingerprint']}", actor=actor)

    def get(self, did: int) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM defects WHERE id=?", (did,))
        if not r:
            raise DefectError("Unknown defect")
        return r

    def list(self, project_id: int, status: str | None = None) -> list[dict[str, Any]]:
        self.sync()
        sql, params = "SELECT * FROM defects WHERE project_id=?", [project_id]
        if status:
            sql += " AND status=?"
            params.append(status)
        return self.db.query(sql + " ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium'"
                             " THEN 2 ELSE 3 END, id DESC", params)

    def set_status(self, did: int, status: str, actor: str, note: str = "") -> dict[str, Any]:
        d = self.get(did)
        if status not in FLOW.get(d["status"], set()):
            raise DefectError(f"A {d['status']} defect cannot become {status}"
                              + (" (fixed is set only when the fix task passes verification)" if status == "fixed" else ""))
        if status == "rejected" and len(note.strip()) < 10:
            raise DefectError("Give the reason for rejecting (at least 10 characters)")
        col = {"verified": "verified_at", "closed": "closed_at"}.get(status)
        sets = "status=?" + (f", {col}=?" if col else "")
        vals = [status] + ([now_iso()] if col else [])
        if status == "open":
            sets += ", fixed_at=NULL, verified_at=NULL, closed_at=NULL"
        if note:
            sets += ", description=description || ?"
            vals.append(f"\n\n[{now_iso()[:16]} {actor}] {note.strip()[:2000]}")
        self.db.execute(f"UPDATE defects SET {sets} WHERE id=?", (*vals, did))  # nosec B608 - fixed column names
        self.audit.record(actor=actor, action="defect.status", project_id=d["project_id"], target=f"defect:{did}",
                          details={"from": d["status"], "to": status})
        return self.get(did)

    def create_fix_task(self, did: int, actor: str, verify_commands: list[list[str]] | None = None) -> dict[str, Any]:
        d = self.get(did)
        if d["status"] not in ("open",):
            raise DefectError("Only an open defect gets a fix task")
        tid = self.orchestrator.create_task(
            project_id=d["project_id"], title=f"Fix defect #{did}: {d['title']}"[:300], agent_id=FIX_AGENT,
            instructions=f"Fix this defect. Reproduce it first, fix the cause, add or update a test that fails without"
                         f" the fix, and run the build and tests.\n\nSeverity: {d['severity']}\n{d['description']}",
            verify_commands=verify_commands or [], created_by=actor)
        self.db.execute("UPDATE defects SET fix_task_id=?, status='in_progress' WHERE id=?", (tid, did))
        self.audit.record(actor=actor, action="defect.fix_task", project_id=d["project_id"], target=f"defect:{did}",
                          details={"task_id": tid})
        return self.get(did)

    def sync(self) -> int:
        """Move in-progress defects to fixed when their fix task succeeded (with its verification), or back to open."""
        n = 0
        for d in self.db.query("SELECT d.id, t.status, t.finished_at FROM defects d JOIN tasks t ON t.id=d.fix_task_id"
                               " WHERE d.status='in_progress'"):
            if d["status"] == "succeeded":
                self.db.execute("UPDATE defects SET status='fixed', fixed_at=? WHERE id=?", (d["finished_at"], d["id"]))
                n += 1
            elif d["status"] in ("failed", "cancelled"):
                self.db.execute("UPDATE defects SET status='open', fix_task_id=NULL, description=description || ? WHERE"
                                " id=?", (f"\n\n[fix task {d['status']}]", d["id"]))
        return n


# ---------------------------------------------------------------- agent tools
def _reg(ctx: ToolContext) -> DefectRegister:
    reg = ctx.services.get("defects")
    if reg is None or ctx.project_id is None:
        raise RuntimeError("The defect register is not available.")
    return reg


def _log(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    d = _reg(ctx).create(ctx.project_id, title=str(args["title"]), description=str(args.get("description", "")),
                         severity=str(args.get("severity", "medium")), source="agent", task_id=ctx.task_id,
                         ref=args.get("ref"), actor=f"agent:task{ctx.task_id}")
    return ToolResult(True, f"Defect #{d['id']} recorded ({d['severity']}, {d['status']}).", {"defect_id": d["id"]})


def _list(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    rows = _reg(ctx).list(ctx.project_id, args.get("status"))
    if not rows:
        return ToolResult(True, "No defects recorded.", {"count": 0})
    return ToolResult(True, "\n".join(f"#{r['id']} [{r['severity']}, {r['status']}] {r['title']}" for r in rows[:100]),
                      {"count": len(rows)})


def _scan(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    sc = ctx.services.get("security")
    if sc is None or ctx.project_id is None:
        raise RuntimeError("Security scanning is not available.")
    s = sc.scan(ctx.project_id, actor=f"agent:task{ctx.task_id}")
    rows = sc.findings(s["id"], "open")
    lines = [f"Scan #{s['id']}: {s['summary']['total']} result(s); open by severity {s['summary']['open']};"
             f" tools: {s['summary']['tools']}"]
    lines += [f"[{r['severity']}] {r['tool']}:{r['rule']} {r['file']}:{r['line']} {r['message']}" for r in rows[:80]]
    if len(rows) > 80:
        lines.append(f"... {len(rows) - 80} more on the Security Testing page")
    return ToolResult(True, "\n".join(lines), {"scan_id": s["id"], "open": len(rows)})


def register(reg: ToolRegistry) -> None:
    s = {"type": "string"}
    reg.register(Tool("defect_log", "Record a defect you found and reproduced (title, description with steps and"
                      " evidence, severity critical/high/medium/low).",
                      _obj({"title": s, "description": s, "severity": {"type": "string", "enum": list(SEVERITIES)},
                            "ref": s}, ["title", "description"]), "external", _log))
    reg.register(Tool("defect_list", "List the project's recorded defects (optionally by status).",
                      _obj({"status": s}, []), "read", _list))
    reg.register(Tool("security_scan", "Run the security scanners on the project workspace and list open findings."
                      " Pattern findings are candidates: check each in the code before reporting it.",
                      _obj({}, []), "read", _scan))


TOOL_NAMES = {"defect_log", "defect_list", "security_scan"}
