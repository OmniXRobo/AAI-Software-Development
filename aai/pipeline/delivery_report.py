"""How far a delivery is, whether it is really finished, and the package that can be installed.

Everything here is read from the evidence that the steps stored (test results, scans, coverage, approvals). Nothing is
taken from what an agent said about its own work, and a check without evidence is "open", never "done".
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any

from ..quality import evidence
from ..storage.db import Database, now_iso
from .artifacts import ARTIFACTS
from .full_auto import DONE, held_back

# How much of the work a step usually is. The building counts by its finished parts, everything else when it is finished.
WEIGHT = {"requirements": 5, "user_stories": 8, "test_design": 6, "ui_ux": 7, "engineering_model": 3, "development": 36,
          "verify_app": 5, "code_review": 3, "security_scan": 2, "system_test": 7, "performance": 2, "user_manual": 3,
          "publish_manual": 2}
DONE_, PARTIAL, FAILED, BLOCKED, OPEN = "done", "partial", "failed", "blocked", "open"
PACKAGE_SKIP = {".git", ".aai", ".aai_deploy", ".aai_human", ".aai_green", "node_modules", "bin", "obj", "target", "dist", "build",
                "__pycache__", ".pytest_cache", ".venv", "quarantine", "design_drafts"}


def _load(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def trace(ws: Path) -> dict[str, Any]:
    """Each story with the parts, files and tests that belong to it. The result comes from the last verification; before
    the first one it is "not run", also when the files are there."""
    lists = {k: [x for x in _load(ws / ARTIFACTS[k], []) if isinstance(x, dict)] for k in ("user_stories", "test_cases", "dev_plan")}
    files_there = [{"item": str(i.get("id")), "ok": any(isinstance(f, str) and (ws / f).is_file() for f in i.get("files") or [])} for i in lists["dev_plan"]]
    proven = _load(ws / evidence.EVIDENCE_JSON, {})
    known = {r.get("story"): r for r in proven.get("traceability") or []} if isinstance(proven, dict) else {}
    _, rows = evidence.traceability(ws, lists["user_stories"], lists["test_cases"], lists["dev_plan"], files_there, None, [])
    for r in rows:
        r.update({k: known[r["story"]][k] for k in ("result", "status") if k in known.get(r["story"], {})})
    return {"verified_at": proven.get("started") if known else None, "stories": rows}


def _minutes(a: str | None, b: str | None) -> float | None:
    return max(0.0, (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 60) if a and b else None


def step_state(stage: dict[str, Any], held: set[str]) -> str:
    """One word for a step that people understand."""
    if stage["status"] in ("succeeded", "skipped", "failed", "blocked", "running", "waiting"):
        return str(stage["status"])
    return "held_back" if stage["key"] in held else "pending"


def progress(db: Database, p: dict[str, Any], ws: Path) -> dict[str, Any]:
    ctx, stages = p["context"], p["stages"]
    aside = ctx.get("set_aside") or {}
    held = held_back(stages, aside) if aside else set()
    states = {s["key"]: step_state(s, held) for s in stages}
    plan = [i for i in _load(ws / ARTIFACTS["dev_plan"], []) if isinstance(i, dict)]
    built = sum(1 for i in plan if i.get("status") == "done")
    total = got = 0.0
    for s in stages:
        w = WEIGHT.get(s["key"], 1)
        total += w
        if s["status"] in DONE:
            got += w
        elif s["key"] == "development" and plan and s["status"] != "pending":
            got += 0.95 * w * built / len(plan)
    tasks = db.query("SELECT id, title, agent_id, status, attempts, started_at, model_used FROM tasks WHERE created_by=? ORDER BY id",
                     (f"pipeline:{p['id']}",))
    by = Counter(t["status"] for t in tasks)
    recovery = [{"stage": k, **r} for k, rows in (ctx.get("recovery") or {}).items() for r in rows]
    left = [s for s in stages if s["status"] not in DONE and s["key"] not in held]
    return {
        # 100 only when nothing is left: rounding must never say "finished"
        "percent": 100 if p["status"] == "completed" else min(99, int(100 * got / (total or 1))),
        "status": p["status"], "states": states, "counts": dict(Counter(states.values())),
        "now": [{"key": s["key"], "title": s["title"], "message": s["message"], "state": states[s["key"]]}
                for s in stages if s["status"] in ("running", "waiting")],
        "agents": [{"task_id": t["id"], "agent": t["agent_id"], "title": t["title"], "status": t["status"], "since": t["started_at"]}
                   for t in tasks if t["status"] in ("running", "queued", "paused", "pause_requested", "cancel_requested")],
        "tasks": {"completed": by["succeeded"], "open": sum(by[x] for x in ("queued", "running", "paused", "pause_requested",
                                                                            "waiting_approval", "cancel_requested")),
                  "failed": by["failed"], "blocked": by["blocked"], "cancelled": by["cancelled"]},
        "retries": sum(max(0, int(t["attempts"] or 0) - 1) for t in tasks) + len(recovery) + max(0, int(p["cycle"] or 1) - 1),
        "recovery": sorted(recovery, key=lambda r: r["at"])[-20:],
        "set_aside": [{"key": k, "title": next((s["title"] for s in stages if s["key"] == k), k), **v} for k, v in aside.items()],
        "parts": {"done": built, "total": len(plan), "blocked": sum(1 for i in plan if i.get("status") == "blocked")},
        "remaining": [{"key": s["key"], "title": s["title"]} for s in left],
        "estimate": _estimate(db, p, left, plan, built), "paused": ctx.get("paused"),
    }


def _estimate(db: Database, p: dict[str, Any], left: list[dict[str, Any]], plan: list[dict[str, Any]], built: int) -> dict[str, Any]:
    """Minutes of work left, only from times measured on this installation. Steps never measured are named, not guessed."""
    seen: dict[str, list[float]] = {}
    for r in db.query("SELECT key, type, started_at, finished_at FROM pipeline_stages WHERE status='succeeded' AND started_at IS NOT NULL"
                      " AND finished_at IS NOT NULL ORDER BY id DESC LIMIT 2000"):
        m = _minutes(r["started_at"], r["finished_at"])
        if m is not None and r["type"] not in ("approval", "design_review", "confirmation", "question"):
            seen.setdefault(r["key"], []).append(m)
    minutes, unknown = 0.0, []
    for s in left:
        if s["type"] in ("approval", "design_review", "confirmation", "question"):
            continue
        spent = _minutes(s["started_at"], now_iso()) if s["status"] == "running" else None
        if s["key"] == "development" and spent and built and len(plan) > built:
            minutes += spent / built * (len(plan) - built)
        elif s["key"] in seen:
            minutes += max(0.0, median(seen[s["key"]]) - (spent or 0))
        else:
            unknown.append(s["key"])
    return {"minutes": round(minutes) if len(unknown) < len(left) and minutes else None, "not_measured": unknown}


# ---------------------------------------------------------------------------------------------------- final verification
def checks(p: dict[str, Any], ws: Path) -> list[dict[str, Any]]:
    """The completion criteria, each with its state and the evidence."""
    st = {s["key"]: s for s in p["stages"]}
    aside = p["context"].get("set_aside") or {}
    held = held_back(p["stages"], aside) if aside else set()
    out: list[dict[str, Any]] = []

    def ev(key: str) -> dict[str, Any]:
        return (st.get(key) or {}).get("evidence") or {} if (st.get(key) or {}).get("status") == "succeeded" else {}

    def state_of(key: str) -> tuple[str, str]:
        s = st.get(key)
        if s is None:
            return OPEN, "This delivery has no such step."
        if s["status"] == "succeeded":
            return DONE_, str(s["message"] or "")
        if s["status"] in ("failed", "blocked"):
            return (BLOCKED if s["status"] == "blocked" else FAILED), str(s["message"] or "")
        if s["key"] in held:
            why = next((f"{st[k]['title']}: {a['reason'][:200]}" for k, a in aside.items() if k in st), "")
            return BLOCKED, f"Held back. {why}"
        return OPEN, str(s["message"] or "Not done yet.")

    def add(key: str, state: str, evidence: str) -> None:
        out.append({"key": key, "state": state, "evidence": " ".join(evidence.split())[:600]})

    coverage = ev("verify_app").get("coverage") or {}
    stories = [s for s in _load(ws / ARTIFACTS["user_stories"], []) if isinstance(s, dict)]
    cases = [c for c in _load(ws / ARTIFACTS["test_cases"], []) if isinstance(c, dict)]
    without = [str(s.get("id")) for s in stories if str(s.get("id")) not in {str(c.get("story_id")) for c in cases}]
    if coverage:
        full = float(coverage.get("percent") or 0) >= 100 and not without
        add("traceability", DONE_ if full else PARTIAL, f"{coverage.get('implemented', 0)} of {coverage.get('stories', 0)} stories traced to"
            f" code and tests ({coverage.get('percent')} %)" + (f"; without a test case: {', '.join(without[:8])}" if without else ""))
    else:
        add("traceability", *(state_of("verify_app") if stories else state_of("user_stories")))

    model = ev("engineering_model")
    versions = model.get("versions") or {}
    built = state_of("development")[0] == DONE_ and state_of("verify_app")[0] == DONE_
    for key, prefix, name in (("rules", "rule ", "business rules with logic"), ("database", "data_model", "data model"), ("workflows", "workflow ", "workflows")):
        found = [k for k in versions if k.startswith(prefix)]
        if not model:
            add(key, *state_of("engineering_model"))
        elif not found:
            add(key, PARTIAL if built else OPEN, f"No approved {name}: this part was built from the requirements text, so AAI cannot check it"
                " against a model.")
        else:
            add(key, DONE_ if built else OPEN, f"{len(found)} approved {name} given to the development" + (
                "; the application was built and verified with them" if built else "; not built and verified yet"))
    verified, why = state_of("verify_app")
    add("access", verified, "Sign-in and every permission tested with every role in the running application" if verified == DONE_ else why)
    add("integration", verified, why)
    add("build", *state_of("development"))
    verdicts = [k for k in ("system_test", "performance") if state_of(k)[0] == DONE_]
    worst = next((state_of(k) for k in ("system_test", "performance") if state_of(k)[0] != DONE_), None)
    add("tests", DONE_ if worst is None else PARTIAL if verdicts else worst[0],
        "; ".join(f"{st[k]['title']}: {state_of(k)[1][:200]}" for k in ("system_test", "performance") if k in st))
    defects = [d for d in p["context"].get("defects") or [] if d.get("status") in ("open", "not_fixed")]
    scan, scan_why = state_of("security_scan")
    review, review_why = state_of("code_review")
    bad = [x for x in ((scan, scan_why), (review, review_why)) if x[0] != DONE_]
    if defects:
        add("defects", FAILED, f"{len(defects)} reported defects are open: " + "; ".join(str(d.get("note"))[:120] for d in defects[:5]))
    else:
        add("defects", bad[0][0] if bad else DONE_, bad[0][1] if bad else f"{scan_why} Code review passed. No reported defect is open.")
    rework = sum(1 for h in p["context"].get("history") or [] if h.get("from") == "development")
    add("regression", state_of("system_test")[0], f"All tests ran again after the last of {rework} corrections" if state_of("system_test")[0] == DONE_
        else state_of("system_test")[1])
    add("documents", *state_of("publish_manual"))
    prod = state_of("deploy_production")
    package = p["context"].get("package") or {}
    if prod[0] == DONE_:
        add("deployment", DONE_, prod[1])
    else:
        gate = st.get("approve_production") or {}
        waits = gate.get("status") == "waiting"
        add("deployment", OPEN if waits else BLOCKED if gate.get("status") == "blocked" else prod[0],
            ("Waiting for the approval of a person. " if waits else str(gate.get("message") or prod[1]) + " ")
            + (f"Deployment package: {package['name']} (SHA-256 {package['sha256']})." if package else ""))
    return out


def completion(p: dict[str, Any], ws: Path) -> dict[str, Any]:
    """The verdict. "completed" needs every criterion done; everything else is named for what it is."""
    items = checks(p, ws)
    count = Counter(c["state"] for c in items)
    only_deployment = all(c["state"] in (DONE_, PARTIAL) for c in items if c["key"] != "deployment")
    verdict = ("completed" if p["status"] == "completed" and count[DONE_] == len(items) else
               "completed_with_gaps" if p["status"] == "completed" else
               "cancelled" if p["status"] == "cancelled" else
               "ready_for_deployment" if only_deployment else
               "partially_completed" if p["status"] == "needs_attention" else "in_progress")
    auto = [s["title"] for s in p["stages"] if s["status"] == "succeeded" and ((s["evidence"] or {}).get("automatic"))]
    skipped = [{"title": s["title"], "reason": str(s["message"] or "")[:400]} for s in p["stages"] if s["status"] == "skipped"]
    return {"verdict": verdict, "gaps": count[PARTIAL], "checks": items, "counts": dict(count), "at": now_iso(), "not_reviewed_by_a_person": auto, "skipped": skipped,
            "package": p["context"].get("package"), "open_steps": [
                {"key": s["key"], "title": s["title"], "status": s["status"], "reason": str(s["message"] or "")[:600]}
                for s in p["stages"] if s["status"] not in DONE]}


def markdown(p: dict[str, Any], result: dict[str, Any], prog: dict[str, Any], project: str) -> str:
    title = {"completed": "Completed", "completed_with_gaps": "Every step ran, but some criteria are not fully met",
             "ready_for_deployment": "Finished and ready for deployment", "partially_completed": "Partially completed",
             "cancelled": "Cancelled", "in_progress": "In progress"}[result["verdict"]]
    if result["gaps"] and result["verdict"] == "ready_for_deployment":
        title += f"; {result['gaps']} criteria are only partly met"
    cell = lambda t: " ".join(str(t).split()).replace("|", "\\|")  # noqa: E731
    out = [f"# Completion report: {project}", "", f"Delivery #{p['id']}, {result['at'][:16].replace('T', ' ')} UTC", "",
           f"**{title}** ({prog['percent']} % of the work)", "", "| Criterion | State | Evidence |", "|---|---|---|",
           *(f"| {c['key'].capitalize()} | {c['state']} | {cell(c['evidence'])} |" for c in result["checks"]), ""]
    if result["open_steps"]:
        out += ["## Not finished", "", *(f"- {s['title']} ({s['status']}): {cell(s['reason']) or 'not started'}" for s in result["open_steps"]), ""]
    if prog["recovery"]:
        out += ["## What AAI tried after failures", "", *(f"- {r['at'][:16].replace('T', ' ')} {r['stage']}: {r['strategy']}"
                f"{' with ' + r['model'] if r.get('model') else ''}, because: {cell(r['why'])[:250]}" for r in prog["recovery"]), ""]
    if p["context"].get("repairs"):
        from .repairs import markdown as repair_section
        names = {s["key"]: s["title"] for s in p["stages"]}
        out += ["## Repairs after failed checks", "", repair_section(p["context"]["repairs"], lambda k: names.get(k, k))]
    if result["skipped"]:
        out += ["## Skipped", "", *(f"- {s['title']}: {cell(s['reason'])}" for s in result["skipped"]), ""]
    if result["not_reviewed_by_a_person"]:
        out += ["## Decided automatically, not reviewed by a person", "", *(f"- {t}" for t in result["not_reviewed_by_a_person"]), ""]
    if result["package"]:
        out += ["## Deployment package", "", f"{result['package']['name']}, {result['package']['files']} files, SHA-256 `{result['package']['sha256']}`", ""]
    return "\n".join(out)


# ------------------------------------------------------------------------------------------- technical documentation, package
def technical_documentation(ws: Path, project: str, technology: dict[str, Any]) -> str:
    """docs/aai/TECHNICAL_DOCUMENTATION.md, from the files of the application."""
    from .recovery import repo_index
    run = _load(ws / ARTIFACTS["run_config"], {})
    matrix = [m for m in _load(ws / ARTIFACTS["access_matrix"], []) if isinstance(m, dict)]
    plan = [i for i in _load(ws / ARTIFACTS["dev_plan"], []) if isinstance(i, dict)]
    model = sorted(f.relative_to(ws).as_posix() for f in (ws / "docs/aai/model").rglob("*") if f.is_file()) if (
        ws / "docs/aai/model").is_dir() else []
    details = technology.get("details") or {}
    join = lambda v: ", ".join(map(str, v)) if isinstance(v, list) else str(v)  # noqa: E731
    out = [f"# {project}: technical documentation", "", "AAI wrote this document from the files of the application.", "",
           "## Technology", "", f"- {technology.get('label') or 'not recorded'}",
           *(f"- {k.replace('_', ' ').capitalize()}: {join(v)}" for k, v in details.items() if v), "",
           "## Build and test", "", *([f"- `{' '.join(c)}`" for c in technology.get("verify") or []] or ["- not recorded"]), ""]
    if run.get("start"):
        out += ["## Start", "", f"- `{join(run['start']).replace(', ', ' ')}`", f"- Health check: `{run.get('health', '/')}`", ""]
    out += ["## Parts and their files", "", "| Part | Stories | Files | Tests |", "|---|---|---|---|",
            *(f"| {i.get('title')} | {join(i.get('stories') or [])} | {join(i.get('files') or [])} | {join(i.get('tests') or [])} |" for i in plan), ""]
    if matrix:
        out += ["## API and permissions", "", "| Method | Path | Roles | Story |", "|---|---|---|---|",
                *(f"| {m.get('method')} | {m.get('path')} | {join(m.get('roles') or [])} | {m.get('story_id') or ''} |" for m in matrix), ""]
    if model:
        out += ["## Data model, rules and workflows", "", *(f"- {f}" for f in model), ""]
    return "\n".join([*out, "## Source files", "", repo_index(ws, 12000), ""])


def build_package(ws: Path, name: str, about: str) -> dict[str, Any]:
    """The application as one ZIP that can be installed: source, built program, manuals, database scripts, how to install."""
    folder = ws / ".aai" / "release"
    folder.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower() or "application"
    path, n = folder / f"{slug}.zip", 0
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("INSTALL.md", about)
        for f in sorted(ws.rglob("*")):
            rel = f.relative_to(ws)
            if f.is_file() and not f.is_symlink() and not set(rel.parts) & PACKAGE_SKIP and f.name != ".env":
                z.write(f, f"application/{rel.as_posix()}")
                n += 1
        for f in sorted((ws / "target").glob("*.jar")) if (ws / "target").is_dir() else []:
            z.write(f, f"program/{f.name}")
            n += 1
    return {"name": path.name, "path": path.relative_to(ws).as_posix(), "files": n, "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "at": now_iso()}


def install_text(ws: Path, project: str, technology: dict[str, Any], production_missing: bool) -> str:
    run = _load(ws / ARTIFACTS["run_config"], {})
    start = " ".join(map(str, run.get("start") or [])) or "see docs/aai/TECHNICAL_DOCUMENTATION.md"
    return "\n".join([
        f"# Install {project}", "", *(["AAI had no production server for this project, so nobody has installed the application yet.", ""]
                                      if production_missing else []),
        f"Technology: {technology.get('label') or 'see the technical documentation'}", "",
        "1. Unpack this file on the server. `application` holds the source, `program` the built program if there is one.",
        "2. Build it: " + ("; ".join(f"`{' '.join(c)}`" for c in technology.get("verify") or []) or "not needed"),
        "3. Create the database with the script for your database in `application/docs/aai/model/schema`, if that folder exists.",
        "4. Set passwords and connection details as settings of the server. The test accounts in `docs/aai/run.json` are for test"
        " servers only: do not use them in production.",
        f"5. Start it: `{start}` ({{port}} is the port number).", f"6. Check that `{run.get('health', '/')}` answers.", "",
        "The manuals are in `application/help` and `application/docs/aai`.", ""])

