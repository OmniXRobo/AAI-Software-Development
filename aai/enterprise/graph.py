"""Enterprise Knowledge Graph (spec 33): relationships between a project's code, rules, data, tests, defects,
approvals, agent tasks and connected applications, each with its evidence.

The graph is built from AAI's records each time it is asked for, so it never goes stale:

* verified edges come from a record that states the relationship: a task wrote a file (the observation of its
  write), a defect's fix task, a finding located in a file, a test case written for a story, a catalogue
  dependency a person verified, a symbol defined in a file (from the index).
* inferred edges come from text: an import that matches another file's name, a business rule whose source names a
  file, a field or rule name mentioned in a file's indexed content, an unverified catalogue dependency.

``impact(node)`` follows edges in both directions up to a depth and lists what a change may affect, with each
path's evidence, before an agent changes code.
"""

from __future__ import annotations

import json
from collections import defaultdict, deque
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj
from ..pipeline import criteria
from ..storage.db import Database

MAX_FILES = 3000


class KnowledgeGraph:
    def __init__(self, db: Database, *, workspace_of: Callable[[int], Path]) -> None:
        self.db, self.workspace_of = db, workspace_of

    def build(self, pid: int) -> dict[str, Any]:
        nodes: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, Any]] = []

        def node(nid: str, kind: str, label: str, **extra: Any) -> str:
            nodes.setdefault(nid, {"id": nid, "kind": kind, "label": label[:120], **extra})
            return nid

        def edge(a: str, b: str, rel: str, verified: bool, evidence: str) -> None:
            if a in nodes and b in nodes and a != b:
                edges.append({"from": a, "to": b, "rel": rel, "verified": verified, "evidence": evidence[:300]})

        proj = self.db.one("SELECT * FROM projects WHERE id=?", (pid,))
        if not proj:
            raise ValueError("Unknown project")
        app = self.db.one("SELECT * FROM app_catalog WHERE project_id=?", (pid,))
        root = node(f"app:{app['id']}" if app else f"project:{pid}", "application", app["name"] if app else proj["name"])

        files = self.db.query("SELECT path, language, lines FROM code_files WHERE project_id=? ORDER BY path LIMIT ?",
                              (pid, MAX_FILES))
        by_stem: dict[str, list[str]] = defaultdict(list)
        for f in files:
            fid = node(f"file:{f['path']}", "file", f["path"], language=f["language"], lines=f["lines"])
            by_stem[PurePosixPath(f["path"]).stem.lower()].append(fid)
            top = f["path"].split("/")[0] if "/" in f["path"] else None
            if top:
                mid = node(f"module:{top}", "module", top)
                edge(root, mid, "contains", True, "folder in the workspace")
                edge(mid, fid, "contains", True, "file in folder")
            else:
                edge(root, fid, "contains", True, "file in the workspace")
        for s in self.db.query("SELECT path, name, kind, line FROM symbols WHERE project_id=? AND kind IN"
                               " ('class','interface','function','method','table','procedure') LIMIT 5000", (pid,)):
            sid = node(f"symbol:{s['path']}:{s['name']}", s["kind"] if s["kind"] in ("class", "table") else "function",
                       s["name"], path=s["path"], line=s["line"])
            edge(f"file:{s['path']}", sid, "defines", True, f"{s['path']}:{s['line']} (code index)")
        for r in self.db.query("SELECT DISTINCT path, ref FROM file_refs WHERE project_id=? LIMIT 20000", (pid,)):
            stem = r["ref"].replace("\\", "/").replace("::", ".").split(".")[-1].split("/")[-1].lower()
            for target in by_stem.get(stem, [])[:3]:
                edge(f"file:{r['path']}", target, "imports", False, f"import/using '{r['ref']}' matches the file name")
            if f"module:{r['ref']}" in nodes:
                edge(f"file:{r['path']}", f"module:{r['ref']}", "imports", False, f"import of package '{r['ref']}'")

        for b in self.db.query("SELECT id, rule_key, name, source, status FROM business_rules WHERE project_id=?", (pid,)):
            bid = node(f"rule:{b['rule_key']}", "business_rule", f"{b['rule_key']} {b['name']}", status=b["status"])
            edge(root, bid, "has_rule", True, f"business rule register ({b['status']})")
            for f in files:
                if f["path"] and f["path"] in (b["source"] or ""):
                    edge(bid, f"file:{f['path']}", "implemented_in", False, f"rule source mentions {f['path']}")
        screens: set[str] = set()
        for m in self.db.query("SELECT screen, field, parent_fields FROM data_matrix WHERE project_id=?", (pid,)):
            sc = node(f"screen:{m['screen']}", "screen", m["screen"])
            if m["screen"] not in screens:
                screens.add(m["screen"])
                edge(root, sc, "has_screen", True, "data matrix")
            fld = node(f"field:{m['screen']}.{m['field']}", "field", f"{m['screen']}.{m['field']}")
            edge(sc, fld, "has_field", True, "data matrix")
            for parent in json.loads(m["parent_fields"] or "[]"):
                edge(f"field:{m['screen']}.{parent}", fld, "filters", True, "data matrix parent field")

        for t in self.db.query("SELECT id, title, agent_id, status FROM tasks WHERE project_id=? ORDER BY id DESC"
                               " LIMIT 500", (pid,)):
            node(f"task:{t['id']}", "task", f"#{t['id']} {t['title']}", agent=t["agent_id"], status=t["status"])
        for e in self.db.query("SELECT e.task_id, e.data FROM task_events e JOIN tasks t ON t.id=e.task_id WHERE"
                               " t.project_id=? AND e.kind='action' ORDER BY e.id DESC LIMIT 5000", (pid,)):
            d = json.loads(e["data"] or "{}")
            if d.get("tool") in ("write_file", "edit_file"):
                path = str((d.get("args") or {}).get("path", ""))
                if path:
                    node(f"file:{path}", "file", path)
                    edge(f"task:{e['task_id']}", f"file:{path}", "changed", True, f"task {e['task_id']} {d['tool']}")
        for d in self.db.query("SELECT id, title, status, severity, fix_task_id, tfs_id FROM defects WHERE project_id=?",
                               (pid,)):
            did = node(f"defect:{d['id']}", "defect", f"#{d['id']} {d['title']}", status=d["status"],
                       severity=d["severity"])
            edge(root, did, "has_defect", True, "defect register")
            if d["fix_task_id"]:
                edge(did, f"task:{d['fix_task_id']}", "fixed_by", True, "defect fix task")
            if d["tfs_id"]:
                wi = node(f"tfs:{d['tfs_id']}", "tfs_work_item", f"TFS #{d['tfs_id']}")
                edge(did, wi, "tracked_in", True, "defect record")
        scan = self.db.one("SELECT id FROM security_scans WHERE project_id=? AND status='completed' ORDER BY id DESC"
                           " LIMIT 1", (pid,))
        if scan:
            for fd in self.db.query("SELECT id, rule, severity, file, line FROM security_findings WHERE scan_id=? AND"
                                    " status='open' LIMIT 500", (scan["id"],)):
                fnode = node(f"finding:{fd['id']}", "security_finding", f"{fd['severity']} {fd['rule']}")
                if fd["file"]:
                    node(f"file:{fd['file']}", "file", fd["file"])
                    edge(fnode, f"file:{fd['file']}", "found_in", True, f"{fd['file']}:{fd['line']}")
        for a in self.db.query("SELECT id, title, stage, status, task_id FROM approvals WHERE project_id=? ORDER BY id"
                               " DESC LIMIT 200", (pid,)):
            aid = node(f"approval:{a['id']}", "approval", f"#{a['id']} {a['title']}", status=a["status"])
            if a["task_id"]:
                edge(f"task:{a['task_id']}", aid, "approved_by", True, f"approval {a['stage']}")
        self._stories_and_tests(pid, root, node, edge)
        if app:
            for dep in self.db.query("SELECT d.*, a.name AS fn, b.name AS tn FROM app_dependencies d JOIN app_catalog a"
                                     " ON a.id=d.from_app JOIN app_catalog b ON b.id=d.to_app WHERE d.from_app=? OR"
                                     " d.to_app=?", (app["id"], app["id"])):
                node(f"app:{dep['from_app']}", "application", dep["fn"])
                node(f"app:{dep['to_app']}", "application", dep["tn"])
                edge(f"app:{dep['from_app']}", f"app:{dep['to_app']}", f"uses_{dep['kind']}", bool(dep["verified"]),
                     dep["evidence"] or dep["description"] or "application catalogue")
        return {"nodes": list(nodes.values()), "edges": edges,
                "counts": {"nodes": len(nodes), "edges": len(edges),
                           "verified_edges": sum(1 for e in edges if e["verified"]),
                           "inferred_edges": sum(1 for e in edges if not e["verified"])}}

    def _stories_and_tests(self, pid: int, root: str, node: Callable[..., str], edge: Callable[..., None]) -> None:
        ws = self.workspace_of(pid)
        try:
            stories = json.loads((ws / "docs/aai/user_stories.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stories = []
        try:
            tests = json.loads((ws / "docs/aai/test_cases.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            tests = []
        for s in stories if isinstance(stories, list) else []:
            if isinstance(s, dict) and s.get("id"):
                sid = node(f"story:{s['id']}", "requirement", f"{s['id']} {s.get('title', '')}")
                edge(root, sid, "has_requirement", True, "docs/aai/user_stories.json")
                for c in criteria.of(s):
                    cid = node(f"criterion:{criteria.ref(s['id'], c['id'])}", "acceptance_criterion",
                               f"{s['id']} {c['id']} {c['title']}")
                    edge(sid, cid, "has_criterion", True, "docs/aai/user_stories.json")
        for t in tests if isinstance(tests, list) else []:
            if isinstance(t, dict) and t.get("id"):
                tid = node(f"test:{t['id']}", "test_case", f"{t['id']} {t.get('title', '')}")
                edge(f"story:{t.get('story_id')}", tid, "tested_by", True, "docs/aai/test_cases.json")
                if t.get("criterion_id"):
                    edge(f"criterion:{criteria.ref(t.get('story_id'), t['criterion_id'])}", tid, "tested_by", True,
                         "docs/aai/test_cases.json")

    def neighbourhood(self, pid: int, focus: str | None, depth: int = 1, limit: int = 300) -> dict[str, Any]:
        g = self.build(pid)
        if not focus:
            # overview: the application, modules, rules, screens, requirements and their direct links
            keep = {n["id"] for n in g["nodes"] if n["kind"] in ("application", "module", "business_rule", "screen",
                                                                   "requirement", "defect", "tfs_work_item")}
        else:
            keep = set(self._reach(g, focus, depth))
        nodes = [n for n in g["nodes"] if n["id"] in keep][:limit]
        ids = {n["id"] for n in nodes}
        return {"nodes": nodes, "edges": [e for e in g["edges"] if e["from"] in ids and e["to"] in ids],
                "counts": g["counts"], "focus": focus}

    @staticmethod
    def _reach(g: dict[str, Any], start: str, depth: int) -> dict[str, list[dict[str, Any]]]:
        adj: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
        for e in g["edges"]:
            adj[e["from"]].append((e["to"], e))
            adj[e["to"]].append((e["from"], e))
        paths: dict[str, list[dict[str, Any]]] = {start: []}
        q = deque([start])
        while q:
            cur = q.popleft()
            if len(paths[cur]) >= depth:
                continue
            for nxt, e in adj[cur]:
                if nxt not in paths:
                    paths[nxt] = paths[cur] + [e]
                    q.append(nxt)
        return paths

    def find(self, pid: int, text: str) -> list[dict[str, Any]]:
        t = text.lower().strip()
        g = self.build(pid)
        return [n for n in g["nodes"] if t and (t in n["label"].lower() or t == n["id"].lower())][:20]

    def impact(self, pid: int, focus: str, depth: int = 3) -> dict[str, Any]:
        g = self.build(pid)
        ids = {n["id"]: n for n in g["nodes"]}
        if focus not in ids:
            hits = [n for n in g["nodes"] if focus.lower() in n["label"].lower()]
            if not hits:
                raise ValueError(f"Nothing in the knowledge graph matches '{focus}'")
            focus = hits[0]["id"]
        paths = self._reach(g, focus, depth)
        affected = []
        for nid, path in paths.items():
            if nid == focus or ids[nid]["kind"] in ("application",):
                continue
            affected.append({**ids[nid], "distance": len(path), "verified": all(e["verified"] for e in path),
                             "via": [f"{e['from']} -{e['rel']}-> {e['to']} ({'verified' if e['verified'] else 'inferred'}:"
                                     f" {e['evidence']})" for e in path]})
        affected.sort(key=lambda a: (a["distance"], not a["verified"], a["kind"]))
        return {"focus": ids[focus], "affected": affected,
                "summary": {k: sum(1 for a in affected if a["kind"] == k) for k in {a["kind"] for a in affected}}}


def _impact_tool(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    kg = ctx.services.get("graph")
    if kg is None or ctx.project_id is None:
        raise RuntimeError("The knowledge graph is not available.")
    res = kg.impact(ctx.project_id, str(args["item"]), int(args.get("depth", 2)))
    lines = [f"Impact of {res['focus']['kind']} '{res['focus']['label']}': {len(res['affected'])} related item(s)"]
    for a in res["affected"][:60]:
        lines.append(f"- {a['kind']} {a['label']} [{'verified' if a['verified'] else 'inferred'}, distance"
                     f" {a['distance']}] via {a['via'][-1] if a['via'] else ''}")
    return ToolResult(True, "\n".join(lines), {"affected": len(res["affected"])})


def register(reg: ToolRegistry) -> None:
    reg.register(Tool("graph_impact", "Before changing something, list what it is connected to in the project"
                      " knowledge graph (files, classes, rules, screens, fields, tests, defects, tasks, other"
                      " applications), with verified or inferred evidence. item = a file path, class, rule key,"
                      " screen or field name.", _obj({"item": {"type": "string"}, "depth": {"type": "integer"}},
                                                    ["item"]), "read", _impact_tool))
