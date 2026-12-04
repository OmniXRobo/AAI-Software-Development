"""Digital Enterprise Application Catalogue (spec 34).

One entry per organisational application, linked to its AAI project when it has one. People maintain the
descriptive fields (owners, environments, repository, TFS project, ...); measured fields (modules, screens,
business rules, data matrix, current defects and risks) are computed from AAI's records every time and shown as
"not recorded" when AAI has no data. Dependencies between applications carry evidence and are marked verified
only by a person.
"""

from __future__ import annotations

import json
from typing import Any

from ..storage.db import Database, dumps, loads, now_iso

FIELDS = ("business_owner", "technical_owner", "technology", "technology_version", "database", "database_owner",
          "repository", "tfs_project", "test_environment", "production_environment", "security_requirements",
          "historical_data_requirements", "modernization_status", "description")
DEP_KINDS = ("api", "database", "message_queue", "file_transfer", "shared_library", "single_sign_on", "other")
MOD_STATUS = ("", "not_assessed", "assessed", "planned", "in_progress", "modernized", "retired")


class CatalogError(ValueError):
    pass


class AppCatalog:
    def __init__(self, db: Database, *, audit: Any) -> None:
        self.db, self.audit = db, audit

    def _clean(self, data: dict[str, Any]) -> dict[str, str]:
        unknown = set(data) - set(FIELDS)
        if unknown:
            raise CatalogError(f"Unknown fields: {', '.join(sorted(unknown))}")
        out = {k: str(v).strip()[:2000] for k, v in data.items() if v is not None}
        if out.get("modernization_status", "") not in MOD_STATUS:
            raise CatalogError(f"modernization_status must be one of {', '.join(x for x in MOD_STATUS if x)}")
        if "://" in out.get("repository", "") and "@" in out["repository"].split("://", 1)[1].split("/", 1)[0]:
            raise CatalogError("Do not put credentials in the repository address")
        return out

    def upsert(self, *, name: str, data: dict[str, Any], actor: str, project_id: int | None = None,
               app_id: int | None = None) -> dict[str, Any]:
        name = " ".join(name.split())[:120]
        if len(name) < 2:
            raise CatalogError("Give the application a name")
        clean = self._clean(data)
        if app_id:
            cur = self.get(app_id)
            merged = {**cur["data"], **clean}
            self.db.execute("UPDATE app_catalog SET name=?, data=?, updated_by=?, updated_at=? WHERE id=?",
                            (name, dumps(merged), actor, now_iso(), app_id))
        else:
            if self.db.one("SELECT id FROM app_catalog WHERE name=?", (name,)):
                raise CatalogError("An application with this name is already in the catalogue")
            if project_id and self.db.one("SELECT id FROM app_catalog WHERE project_id=?", (project_id,)):
                raise CatalogError("This project already has a catalogue entry")
            app_id = int(self.db.execute("INSERT INTO app_catalog (project_id, name, data, created_by, updated_by,"
                                         " updated_at) VALUES (?,?,?,?,?,?)",
                                         (project_id, name, dumps(clean), actor, actor, now_iso())).lastrowid)
        self.audit.record(actor=actor, action="catalog.upsert", project_id=project_id, target=f"app:{app_id}",
                          details={"name": name, "fields": sorted(clean)})
        return self.get(app_id)

    def sync_projects(self, actor: str = "system") -> int:
        """Every AAI project appears in the catalogue (its technology is taken from the project)."""
        n = 0
        for p in self.db.query("SELECT p.* FROM projects p LEFT JOIN app_catalog a ON a.project_id=p.id WHERE"
                               " a.id IS NULL"):
            tech = loads(p["technology"], {}) or {}
            name = p["name"] if not self.db.one("SELECT id FROM app_catalog WHERE name=?", (p["name"],)) \
                else f"{p['name']} (project {p['id']})"
            self.db.execute("INSERT INTO app_catalog (project_id, name, data, created_by, updated_by, updated_at)"
                            " VALUES (?,?,?,?,?,?)", (p["id"], name, dumps({
                                "technology": str(tech.get("label") or tech.get("language") or ""),
                                "description": p["description"] or ""}), actor, actor, now_iso()))
            n += 1
        return n

    def get(self, app_id: int) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM app_catalog WHERE id=?", (app_id,))
        if not r:
            raise CatalogError("Unknown application")
        r["data"] = loads(r["data"], {})
        r["measured"] = self.measured(r["project_id"])
        r["dependencies"] = self.dependencies(app_id)
        return r

    def list(self, project_ids: list[int] | None) -> list[dict[str, Any]]:
        self.sync_projects()
        out = []
        for r in self.db.query("SELECT * FROM app_catalog ORDER BY name"):
            if project_ids is not None and r["project_id"] not in project_ids:
                continue
            r["data"] = loads(r["data"], {})
            r["measured"] = self.measured(r["project_id"])
            out.append(r)
        return out

    def measured(self, pid: int | None) -> dict[str, Any]:
        if not pid:
            return {"note": "Not an AAI project: modules, screens, rules, defects and risks are not recorded in AAI."}
        one = lambda sql: self.db.one(sql, (pid,))["n"]  # noqa: E731
        files = one("SELECT COUNT(*) AS n FROM code_files WHERE project_id=?")
        modules = self.db.query("SELECT path FROM code_files WHERE project_id=?", (pid,))
        tops = {m["path"].split("/")[0] for m in modules if "/" in m["path"]}
        scan = self.db.one("SELECT summary FROM security_scans WHERE project_id=? AND status='completed' ORDER BY id"
                           " DESC LIMIT 1", (pid,))
        return {
            "source_files_indexed": files,
            "modules": len(tops) if files else None,
            "screens": one("SELECT COUNT(DISTINCT screen) AS n FROM data_matrix WHERE project_id=?") or None,
            "data_matrix_fields": one("SELECT COUNT(*) AS n FROM data_matrix WHERE project_id=?"),
            "business_rules": one("SELECT COUNT(*) AS n FROM business_rules WHERE project_id=?"),
            "business_rules_approved": one("SELECT COUNT(*) AS n FROM business_rules WHERE project_id=? AND"
                                           " status='approved'"),
            "open_defects": one("SELECT COUNT(*) AS n FROM defects WHERE project_id=? AND status IN"
                                " ('open','in_progress')"),
            "open_security_findings": (json.loads(scan["summary"]).get("open") if scan else None),
            "open_blockers": one("SELECT COUNT(*) AS n FROM blockers WHERE project_id=? AND status='open'"),
        }

    # ------------------------------------------------------------------ dependencies
    def add_dependency(self, from_app: int, to_app: int, *, kind: str, description: str, evidence: str,
                       actor: str, verified: bool = False) -> dict[str, Any]:
        if kind not in DEP_KINDS:
            raise CatalogError(f"kind must be one of {', '.join(DEP_KINDS)}")
        if from_app == to_app:
            raise CatalogError("An application cannot depend on itself")
        self.get(from_app)
        self.get(to_app)
        if verified and len(evidence.strip()) < 10:
            raise CatalogError("A verified dependency needs evidence (where it was confirmed)")
        self.db.execute("INSERT INTO app_dependencies (from_app, to_app, kind, description, evidence, verified,"
                        " created_by, created_at) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(from_app, to_app, kind) DO"
                        " UPDATE SET description=excluded.description, evidence=excluded.evidence,"
                        " verified=excluded.verified", (from_app, to_app, kind, description[:2000], evidence[:4000],
                                                        int(verified), actor, now_iso()))
        self.audit.record(actor=actor, action="catalog.dependency", target=f"app:{from_app}->app:{to_app}",
                          details={"kind": kind, "verified": verified})
        return self.get(from_app)

    def remove_dependency(self, dep_id: int, actor: str) -> None:
        self.db.execute("DELETE FROM app_dependencies WHERE id=?", (dep_id,))
        self.audit.record(actor=actor, action="catalog.dependency_remove", target=f"app_dependency:{dep_id}")

    def dependencies(self, app_id: int) -> list[dict[str, Any]]:
        return self.db.query("SELECT d.*, a.name AS from_name, b.name AS to_name FROM app_dependencies d JOIN"
                             " app_catalog a ON a.id=d.from_app JOIN app_catalog b ON b.id=d.to_app WHERE d.from_app=?"
                             " OR d.to_app=? ORDER BY d.id", (app_id, app_id))

    def enterprise_view(self, project_ids: list[int] | None) -> dict[str, Any]:
        apps = self.list(project_ids)
        ids = {a["id"] for a in apps}
        deps = [d for d in self.db.query("SELECT * FROM app_dependencies") if d["from_app"] in ids and d["to_app"] in ids]
        return {"nodes": [{"id": a["id"], "name": a["name"], "project_id": a["project_id"],
                           "technology": a["data"].get("technology", "")} for a in apps],
                "edges": [{"id": d["id"], "from": d["from_app"], "to": d["to_app"], "kind": d["kind"],
                           "verified": bool(d["verified"]), "description": d["description"]} for d in deps]}
