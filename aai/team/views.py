"""What the team pages show. Every number is counted from the records of the team; nothing here is estimated or stored twice."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..storage.db import loads
from . import plan, roles
from .records import FINISHED, STATUSES, UNRESOLVED, Records
from .repo import RepoError
from .roles import OWNER

MILESTONES = ("worked_at", "checked_at", "approved_at", "completed_at")
WAITING_MERGES = ("open", "checking", "review", "waiting_approval", "approved", "conflict", "changes_requested", "waiting_defects", "needs_person", "needs_checks")


def percent(part: float, whole: float) -> int:
    return int(100 * part / whole) if whole else 0


def progress(tasks: list[dict[str, Any]]) -> int:
    """Finished weight of all weight. A task that is worked on, blocked or failed counts nothing; a cancelled one is left out."""
    rows = [t for t in tasks if t["status"] != "cancelled"]
    return percent(sum(t["weight"] for t in rows if t["status"] == "completed"), sum(t["weight"] for t in rows))


def task_progress(t: dict[str, Any]) -> int:
    """How many of the four steps are recorded: worked, checked, approved, merged."""
    if t["status"] == "completed":
        return 100
    return 0 if t["status"] in ("cancelled", "failed", "changes_requested") else 25 * sum(bool(t[k]) for k in MILESTONES[:3])


def _by(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        out[r[key]] = out.get(r[key], 0) + 1
    return out


def _defects(e: Records, team: dict[str, Any]) -> list[dict[str, Any]]:
    codes = {m["id"]: m["code"] for m in e.members(team["id"], removed=True)}
    rows = e.db.query("SELECT d.*, t.code AS task_code, t.module FROM defects d LEFT JOIN team_tasks t ON t.id=d.team_task_id WHERE d.project_id=? ORDER BY d.id DESC",
                      (team["project_id"],))
    fixes = {r["defect_id"]: r for r in e.db.query("SELECT id, defect_id, code, status FROM team_tasks WHERE team_id=? AND defect_id IS NOT NULL ORDER BY id", (team["id"],))}
    for d in rows:
        d["assignee"], d["reporter"], d["fix_task"] = codes.get(d["assignee_id"]), codes.get(d["reporter_id"]), fixes.get(d["id"])
        d["open"] = d["status"] in UNRESOLVED and not d["accepted_at"]
    return rows


def numbers(e: Records, team: dict[str, Any]) -> dict[str, Any]:
    """The numbers the trend charts keep over time."""
    tasks, defects = e.tasks(team["id"]), _defects(e, team)
    return {"progress": progress(tasks), "tasks": len([t for t in tasks if t["status"] != "cancelled"]),
            "completed": sum(t["status"] == "completed" for t in tasks), "failed": sum(t["status"] == "failed" for t in tasks),
            "blocked": sum(t["status"] == "blocked" for t in tasks), "defects_open": sum(d["open"] for d in defects), "defects_total": len(defects),
            "development": progress([t for t in tasks if t["area"] == "development"]), "testing": progress([t for t in tasks if t["area"] == "testing"])}


def _team(team: dict[str, Any]) -> dict[str, Any]:
    ctx = team["context"]
    return {k: team[k] for k in ("id", "project_id", "status", "message", "request", "settings", "main_branch", "integration_branch", "created_by", "created_at",
                                 "started_at", "finished_at")} | {"planned": bool(ctx.get("planned")), "untested": ctx.get("untested"),
                                                                  "asks_untested": bool(ctx.get("asked_untested")) and not ctx.get("untested"),
                                                                  "handed_over": bool(ctx.get("handed_over")), "contract_version": ctx.get("contract_version", 0)}


def _late(t: dict[str, Any]) -> bool:
    return bool(t["due_at"]) and t["status"] not in FINISHED and t["due_at"] < datetime.now(timezone.utc).date().isoformat()


def _card(t: dict[str, Any], codes: dict[int, str], deps: dict[int, list[int]], names: dict[int, str], merges: dict[int, dict[str, Any]]) -> dict[str, Any]:
    m = merges.get(t["id"])
    keep = ("id", "code", "kind", "area", "epic", "module", "title", "role", "skill", "priority", "weight", "status", "blocked_reason", "review_status", "rounds", "branch",
            "due_at", "created_at", "started_at", "completed_at", "defect_id", "parent_id", "deliverable", "member_id")
    return {k: t[k] for k in keep} | {"member": codes.get(t["member_id"]), "progress": task_progress(t), "depends_on": [names[d] for d in deps.get(t["id"], []) if d in names],
                                      "late": _late(t), "merge": {"id": m["id"], "status": m["status"]} if m else None}


def _merges(e: Records, team_id: int) -> dict[int, dict[str, Any]]:
    return {m["team_task_id"]: m for m in e.db.query("SELECT id, team_task_id, status FROM team_merges WHERE team_id=? ORDER BY id", (team_id,))}


def board(e: Records, team: dict[str, Any]) -> dict[str, Any]:
    tasks, codes = e.tasks(team["id"]), {m["id"]: m["code"] for m in e.members(team["id"], removed=True)}
    deps, names, merges = e.deps(team["id"]), {t["id"]: t["code"] for t in tasks}, _merges(e, team["id"])
    return {"team": _team(team), "statuses": list(STATUSES), "tasks": [_card(t, codes, deps, names, merges) for t in tasks],
            "members": [{k: m[k] for k in ("id", "code", "name", "role", "base", "status")} for m in e.members(team["id"])]}


def _member_rows(e: Records, team: dict[str, Any], tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    runs = {r["member_id"]: r for r in e.db.query("SELECT r.*, t.code, t.title FROM team_task_runs r JOIN team_tasks t ON t.id=r.team_task_id WHERE r.team_id=? AND"
                                                  " r.status IN ('queued','running','paused') ORDER BY r.id", (team["id"],))}
    out = []
    for m in e.members(team["id"]):
        mine, run = [t for t in tasks if t["member_id"] == m["id"]], runs.get(m["id"])
        blocked = [t for t in mine if t["status"] in ("blocked", "failed")]
        state = m["status"] if m["status"] != "active" else {"queued": "waiting", "paused": "paused"}.get(run["status"], "working") if run else \
            "blocked" if blocked and all(t["status"] in ("blocked", "failed", "completed", "cancelled") for t in mine) else "idle"
        out.append({k: m[k] for k in ("id", "code", "name", "role", "role_name", "base", "specialization", "skills", "responsibilities", "modules", "last_activity_at",
                                      "created_at")}
                   | {"membership": m["status"], "state": state, "progress": progress(mine), "assigned": len([t for t in mine if t["status"] != "cancelled"]),
                      "completed": sum(t["status"] == "completed" for t in mine), "blocked": len(blocked), "failed": sum(t["status"] == "failed" for t in mine),
                      "load": sum(t["weight"] for t in mine if t["status"] not in FINISHED),
                      "deliverables": sum(t["status"] == "completed" and bool(t["deliverable"]) for t in mine),
                      "blockers": [f"{t['code']}: {t['blocked_reason'][:200]}" for t in blocked],
                      "current": {"kind": run["kind"], "task_id": run["team_task_id"], "agent_task": run["task_id"], "code": run["code"], "title": run["title"]} if run else None,
                      "epics": sorted({t["module"] or t["epic"] for t in mine if t["module"] or t["epic"]})})
    return out


def dashboard(e: Any, team: dict[str, Any]) -> dict[str, Any]:
    tasks, defects = e.tasks(team["id"]), _defects(e, team)
    members = _member_rows(e, team, tasks)
    modules: dict[str, list[dict[str, Any]]] = {}
    for t in tasks:
        if t["epic"]:
            modules.setdefault(t["epic"], []).append(t)
    ready = e.readiness()
    return {"team": _team(team), "members": members, "progress": progress(tasks),
            "counts": {"members": len(members), "roles": _by(members, "role"), "role_names": {m["role"]: m["role_name"] for m in members}, "states": _by(members, "state"),
                       "tasks": len([t for t in tasks if t["status"] != "cancelled"]), "by_status": _by(tasks, "status"), "by_role": _by(tasks, "role"),
                       "defects_open": sum(d["open"] for d in defects), "defects_critical": sum(d["open"] and d["severity"] == "critical" for d in defects)},
            "modules": [{"module": k, "progress": progress(v), "tasks": len(v), "development": progress([t for t in v if t["area"] == "development"]),
                         "testing": progress([t for t in v if t["area"] == "testing"])} for k, v in modules.items()],
            "development": progress([t for t in tasks if t["area"] == "development"]), "testing": progress([t for t in tasks if t["area"] == "testing"]),
            "trend": trend(e, team), "parallel": {k: ready[k] for k in ("workers", "model_slots", "really_parallel")}}


def trend(e: Records, team: dict[str, Any], points: int = 60) -> list[dict[str, Any]]:
    rows = [{"at": r["ts"], **loads(r["data"], {})} for r in e.db.query("SELECT ts, data FROM team_snapshots WHERE team_id=? ORDER BY id", (team["id"],))]
    step = max(1, len(rows) // points)
    return rows[::-1][::step][::-1]


def manager(e: Any, team: dict[str, Any]) -> dict[str, Any]:
    """What the project manager watches: areas, blockers, late and unassigned work, failed checks, conflicts, the timeline."""
    b, tasks = board(e, team), e.tasks(team["id"])
    cards = {t["id"]: t for t in b["tasks"]}
    defects = _defects(e, team)
    steps = _steps(tasks, e.deps(team["id"]))
    failed = [c for c in _checks(e, team["id"], 400) if c["status"] in ("failed", "error") and c["latest"]]
    return {"team": b["team"], "progress": progress(tasks), "members": _member_rows(e, team, tasks),
            "areas": [{"area": a, "progress": progress(rows), "tasks": len(rows), "completed": sum(t["status"] == "completed" for t in rows)}
                      for a in plan.AREAS if (rows := [t for t in tasks if t["area"] == a and t["status"] != "cancelled"])],
            "blockers": [t for t in b["tasks"] if t["status"] in ("blocked", "failed")], "late": [t for t in b["tasks"] if t["late"]],
            "unassigned": [t for t in b["tasks"] if not t["member_id"] and t["status"] not in FINISHED],
            "failed_checks": failed, "conflicts": [m for m in merges(e, team) if m["status"] == "conflict"],
            "approvals": e.db.query("SELECT id, title, stage, requested_at FROM approvals WHERE project_id=? AND requested_by=? AND status='pending' ORDER BY id",
                                    (team["project_id"], f"team:{team['id']}")),
            "questions": e.db.query("SELECT * FROM team_messages WHERE team_id=? AND recipient=? AND status='open' ORDER BY id", (team["id"], OWNER)),
            "critical_defects": [d for d in defects if d["open"] and d["severity"] == "critical"],
            "timeline": [cards[t["id"]] | {"step": steps[t["id"]]} for t in tasks if t["status"] != "cancelled"]}


def _steps(tasks: list[dict[str, Any]], deps: dict[int, list[int]]) -> dict[int, int]:
    out: dict[int, int] = {}
    ids = {t["id"] for t in tasks}

    def of(tid: int, path: frozenset[int] = frozenset()) -> int:
        if tid not in out:
            out[tid] = 1 + max([of(d, path | {tid}) for d in deps.get(tid, []) if d in ids and d not in path] or [0])
        return out[tid]
    for t in tasks:
        of(t["id"])
    return out


def _checks(e: Records, team_id: int, limit: int = 100, *, task_id: int | None = None) -> list[dict[str, Any]]:
    rows = e.db.query("SELECT c.id, c.team_task_id, c.merge_id, c.kind, c.branch, c.commit_sha, c.status, c.command, c.reused, c.started_at, c.finished_at, t.code,"
                      " t.status AS task_status FROM team_checks c LEFT JOIN team_tasks t ON t.id=c.team_task_id WHERE c.team_id=? ORDER BY c.id DESC LIMIT ?",
                      (team_id, limit))
    seen: set[Any] = set()
    for c in rows:  # the newest check of a branch tells how it is now
        c["latest"] = (c["branch"], c["kind"] == "security") not in seen and c["task_status"] not in FINISHED
        seen.add((c["branch"], c["kind"] == "security"))
    return [c for c in rows if task_id in (None, c["team_task_id"])]


def merges(e: Records, team: dict[str, Any]) -> list[dict[str, Any]]:
    codes = {m["id"]: m["code"] for m in e.members(team["id"], removed=True)}
    checks: dict[int, dict[str, Any]] = {}
    for c in _checks(e, team["id"], 2000):
        checks.setdefault(c["merge_id"], c)
    out = []
    for m in e.db.query("SELECT m.*, t.code, t.title, t.kind, t.rounds FROM team_merges m JOIN team_tasks t ON t.id=m.team_task_id WHERE m.team_id=? ORDER BY m.id DESC",
                        (team["id"],)):
        m["files"], m["conflicts"] = loads(m["files"], []), loads(m["conflicts"], [])
        c = checks.get(m["id"])
        out.append({**m, "author": codes.get(m["member_id"]), "reviewer": m["reviewed_by"] or codes.get(m["reviewer_id"]), "verdict": m["verdict"].split(" ")[0],
                    "check": {k: c[k] for k in ("id", "status", "command", "reused", "finished_at")} if c else None})
    return out


def code(e: Records, team: dict[str, Any]) -> dict[str, Any]:
    """Branches, merge requests, checks and the commits on the integration branch."""
    out: dict[str, Any] = {"team": _team(team), "merges": merges(e, team), "checks": _checks(e, team["id"], 60), "commits": [], "ahead": 0, "error": ""}
    out["open"] = sum(m["status"] in WAITING_MERGES for m in out["merges"])
    if team["main_branch"]:
        repo = e.repo(team)
        try:
            out["commits"] = repo.log(team["main_branch"], team["integration_branch"], 60)
            out["ahead"] = len(out["commits"])
        except (RepoError, OSError) as ex:
            out["error"] = str(ex)
    return out


def merge_detail(e: Records, merge_id: int) -> dict[str, Any]:
    m = e.merge(merge_id)
    team = e.team(m["team_id"])
    row = next(x for x in merges(e, team) if x["id"] == merge_id)
    repo, base = e.repo(team), m["base_sha"] or m["target"]
    try:
        head = m["head_sha"] or repo.sha(m["source"])
        diff, commits = repo.diff(base, head, 200_000), repo.log(base, head)
    except RepoError as ex:
        diff, commits = str(ex), []
    return {**row, "diff": diff, "commits": commits, "checks": _checks(e, team["id"], 2000, task_id=m["team_task_id"]), "gate": e.task(m["team_task_id"])["data"].get("gate", "")}


def task_detail(e: Records, task_id: int) -> dict[str, Any]:
    t = e.task(task_id)
    team = e.team(t["team_id"])
    rows, deps = e.tasks(team["id"]), e.deps(team["id"])
    codes, names = {m["id"]: m["code"] for m in e.members(team["id"], removed=True)}, {x["id"]: x["code"] for x in rows}
    other = {x["id"]: {"id": x["id"], "code": x["code"], "title": x["title"], "status": x["status"]} for x in rows}
    runs = e.db.query("SELECT r.id, r.kind, r.status, r.task_id, r.member_id, r.created_at, r.finished_at, a.model_used, a.error FROM team_task_runs r LEFT JOIN tasks a ON"
                      " a.id=r.task_id WHERE r.team_task_id=? ORDER BY r.id DESC", (task_id,))
    return {**_card(t, codes, deps, names, _merges(e, team["id"])), "team": _team(team), "description": t["description"], "criteria": t["criteria"], "stories": t["stories"],
            "start_condition": t["start_condition"], "created_by": t["created_by"], "needs": [other[d] for d in deps.get(task_id, []) if d in other],
            "needed_by": [other[k] for k, v in deps.items() if task_id in v and k in other], "parts": [other[x["id"]] for x in rows if x["parent_id"] == task_id],
            "runs": [{**r, "member": codes.get(r["member_id"]) or "AAI-REVIEW"} for r in runs], "merges": [m for m in merges(e, team) if m["team_task_id"] == task_id],
            "checks": _checks(e, team["id"], 2000, task_id=task_id), "defects": [d for d in _defects(e, team) if d["team_task_id"] == task_id or d["id"] == t["defect_id"]],
            "messages": e.db.query("SELECT * FROM team_messages WHERE team_task_id=? ORDER BY id", (task_id,)), "history": activity(e, team, target=f"team_task:{task_id}")}


def member_detail(e: Records, member_id: int) -> dict[str, Any]:
    m = e.member(member_id)
    if not m:
        raise LookupError("There is no such member.")
    team = e.team(m["team_id"])
    tasks = e.tasks(team["id"])
    row = next((r for r in _member_rows(e, team, tasks) if r["id"] == member_id), {**m, "state": "removed", "membership": "removed"})
    cards = [t for t in board(e, team)["tasks"] if t["member_id"] == member_id]
    ids, mine = {t["id"] for t in cards}, [x for x in merges(e, team) if x["member_id"] == member_id]
    commits: list[dict[str, str]] = []
    if team["main_branch"]:
        try:
            repo = e.repo(team)
            commits = [c for c in repo.by(m["code"]) if c][:100]
        except (RepoError, OSError):
            commits = []
    defects = _defects(e, team)
    return {**row, "team": _team(team), "tasks": cards, "merges": mine, "commits": commits,
            "deliverables": [{"task": t["code"], "deliverable": t["deliverable"], "files": next((x["files"] for x in mine if x["team_task_id"] == t["id"] and x["status"] == "merged"), [])}
                             for t in cards if t["status"] == "completed"],
            "checks": [c for c in _checks(e, team["id"], 2000) if c["team_task_id"] in ids][:60],
            "reviews": [x for x in merges(e, team) if x["reviewed_by"] == m["code"]],
            "reported": [d for d in defects if d["reporter_id"] == member_id], "to_correct": [d for d in defects if d["assignee_id"] == member_id],
            "messages": e.db.query("SELECT * FROM team_messages WHERE team_id=? AND (sender=? OR recipient=?) ORDER BY id DESC LIMIT 60", (team["id"], m["code"], m["code"])),
            "history": activity(e, team, member=m["code"])}


def activity(e: Records, team: dict[str, Any], *, target: str = "", member: str = "", limit: int = 100, before: int = 0) -> list[dict[str, Any]]:
    """The audit log of the team, newest first: who did what, when, on which branch, with which result."""
    sql, params = "SELECT id, ts, actor, actor_type, action, target, result, details FROM audit WHERE project_id=? AND action LIKE 'team.%'", [team["project_id"]]
    if target:
        sql, params = sql + " AND target=?", [*params, target]
    if member:
        sql, params = sql + " AND (actor=? OR details LIKE ?)", [*params, f"member:{member}", f'%"{member}"%']
    if before:
        sql, params = sql + " AND id<?", [*params, before]
    rows = e.db.query(sql + " ORDER BY id DESC LIMIT ?", [*params, min(limit, 500)])
    return [{**r, "actor": r["actor"].removeprefix("member:"), "details": loads(r["details"], {})} for r in rows]


def defects(e: Records, team: dict[str, Any]) -> dict[str, Any]:
    rows = _defects(e, team)
    return {"team": _team(team), "defects": rows, "by_severity": _by([d for d in rows if d["open"]], "severity"), "by_status": _by(rows, "status")}


def messages(e: Records, team: dict[str, Any], limit: int = 200) -> dict[str, Any]:
    rows = e.db.query("SELECT m.*, t.code AS task_code FROM team_messages m LEFT JOIN team_tasks t ON t.id=m.team_task_id WHERE m.team_id=? ORDER BY m.id DESC LIMIT ?",
                      (team["id"], limit))
    decisions = e.db.query("SELECT id, ts, title, body, author FROM decisions WHERE project_id=? ORDER BY id DESC LIMIT 100", (team["project_id"],))
    return {"team": _team(team), "messages": rows, "waiting": [m for m in rows if m["recipient"] == OWNER and m["status"] == "open"], "decisions": decisions,
            "members": [m["code"] for m in e.members(team["id"])]}


def report(e: Any, team: dict[str, Any]) -> str:
    """The progress report as Markdown, from the same numbers as the pages."""
    d, m, project = dashboard(e, team), manager(e, team), e.orch.project(team["project_id"])
    c, known = d["counts"], roles.catalog(e.db)
    lines = [f"# {project['name']}: progress report", "", f"{datetime.now(timezone.utc).isoformat(timespec='minutes')} · team {team['status']}"
             + (f" · {team['message']}" if team["message"] else ""), "",
             f"**{d['progress']} %** of the planned work is finished: {c['by_status'].get('completed', 0)} of {c['tasks']} tasks. Open defects: {c['defects_open']}"
             f" (critical: {c['defects_critical']})." + ("" if team["context"].get("planned") else " The development tasks are planned when the user stories are approved."),
             "", "## Areas", "", "| Area | Finished | Tasks |", "|---|---|---|", *[f"| {a['area']} | {a['progress']} % | {a['completed']} of {a['tasks']} |" for a in m["areas"]],
             "", "## Members", "", "| Member | Role | State | Finished | Tasks | Now |", "|---|---|---|---|---|---|",
             *[f"| {x['code']} | {known.get(x['role'], {}).get('name', x['role'])} | {x['state']} | {x['progress']} % | {x['completed']} of {x['assigned']} |"
               f" {x['current']['code'] + ' ' + x['current']['title'] if x['current'] else ''} |" for x in d["members"]]]
    for title, rows in (("Blocked or failed", [f"{t['code']} {t['title']} ({t['member'] or 'nobody'}): {' '.join(t['blocked_reason'].split())[:300]}" for t in m["blockers"]]),
                        ("Late", [f"{t['code']} {t['title']}: due {t['due_at']}" for t in m["late"]]),
                        ("Waits for a person", [f"Approval: {a['title']}" for a in m["approvals"]] + [f"{q['sender']} asks: {q['body'][:300]}" for q in m["questions"]]),
                        ("Open defects", [f"#{x['id']} {x['severity']} {x['title']} ({x['status']})" for x in defects(e, team)["defects"] if x["open"]]),
                        ("Accepted risks", [f"#{x['id']} {x['title']}: {x['accepted_reason']} ({x['accepted_by']})" for x in defects(e, team)["defects"] if x["accepted_at"]])):
        if rows:
            lines += ["", f"## {title}", "", *[f"- {r}" for r in rows]]
    return "\n".join(lines) + "\n"
