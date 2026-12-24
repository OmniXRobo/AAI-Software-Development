"""Connection registry for external systems (legacy web apps, TFS / Azure DevOps Server, databases, ...).

Configuration is stored in the database; the credential (password or PAT) is stored only in the
secret store under ``connection:<id>`` and is never returned by the API or shown to a model.
"""

from __future__ import annotations

from typing import Any, Callable
from urllib.parse import urlparse

from ..storage.db import Database, dumps, loads, now_iso


class ConnectionError_(ValueError):
    pass


def _http_url(value: Any, field: str) -> str:
    if not isinstance(value, str) or urlparse(value).scheme not in ("http", "https") or not urlparse(value).hostname:
        raise ConnectionError_(f"'{field}' must be an http(s) URL")
    return value.rstrip("/")


def _validate_web_app(cfg: dict[str, Any]) -> dict[str, Any]:
    out = {"base_url": _http_url(cfg.get("base_url"), "base_url"),
           "allowed_hosts": [str(h).lower() for h in cfg.get("allowed_hosts", [])],
           "environment": cfg.get("environment", "test"),
           "allow_interaction": bool(cfg.get("allow_interaction", cfg.get("environment", "test") != "production")),
           "browser": cfg.get("browser", "auto"),
           "executable_path": cfg.get("executable_path") or None,
           "headless": bool(cfg.get("headless", True)),
           "username": str(cfg.get("username", ""))}
    if out["environment"] not in ("development", "test", "uat", "production"):
        raise ConnectionError_("environment must be development, test, uat or production")
    if out["browser"] not in ("auto", "msedge", "chrome", "chromium"):
        raise ConnectionError_("browser must be auto, msedge, chrome or chromium")
    return out


def _validate_tfs(cfg: dict[str, Any]) -> dict[str, Any]:
    out = {"collection_url": _http_url(cfg.get("collection_url"), "collection_url"),
           "project": str(cfg.get("project", "")).strip(),
           "api_version": str(cfg.get("api_version", "5.0")),
           "allow_write": bool(cfg.get("allow_write", False)),
           "verify_tls": bool(cfg.get("verify_tls", True)),
           "ca_bundle": cfg.get("ca_bundle") or None,
           # Preferred work item types. When the project does not have one, AAI uses what its process has instead
           # (see TfsClient.type_for).
           "epic_type": str(cfg.get("epic_type") or "Epic").strip(),
           "feature_type": str(cfg.get("feature_type") or "Feature").strip(),
           "story_type": str(cfg.get("story_type") or "User Story").strip(),
           "test_case_type": str(cfg.get("test_case_type", "Test Case")),
           # Work item type for one acceptance criterion under its story. Empty: use the project's own "Acceptance
           # Criteria" type when it has one. "none": keep the criteria in the story only.
           "criteria_type": str(cfg.get("criteria_type") or "").strip(),
           "area_path": str(cfg.get("area_path", "")), "iteration_path": str(cfg.get("iteration_path", ""))}
    if not out["project"]:
        raise ConnectionError_("'project' is required")
    return out


def _validate_deploy(cfg: dict[str, Any]) -> dict[str, Any]:
    from .deploy import validate_deploy_target
    return validate_deploy_target(cfg)


def _validate_database(cfg: dict[str, Any]) -> dict[str, Any]:
    from .database import DatabaseError, validate_database
    try:
        return validate_database(cfg)
    except DatabaseError as e:
        raise ConnectionError_(str(e)) from None


def _validate_ci(cfg: dict[str, Any]) -> dict[str, Any]:
    from .ci import validate_ci
    return validate_ci(cfg)


def _validate_broker(cfg: dict[str, Any]) -> dict[str, Any]:
    from .messaging import MessagingError, validate_message_broker
    try:
        return validate_message_broker(cfg)
    except MessagingError as e:
        raise ValueError(str(e)) from None


def _validate_smtp(cfg: dict[str, Any]) -> dict[str, Any]:
    from .email import validate_smtp
    return validate_smtp(cfg)


KINDS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {"web_app": _validate_web_app, "tfs": _validate_tfs,
                                                                "deploy_target": _validate_deploy,
                                                                "database": _validate_database, "smtp": _validate_smtp,
                                                                "ci_server": _validate_ci,
                                                                "message_broker": _validate_broker}


class ConnectionStore:
    def __init__(self, db: Database, secrets: Any, audit: Any) -> None:
        self.db, self.secrets, self.audit = db, secrets, audit
        self.testers: dict[str, Callable[[dict[str, Any], str | None], tuple[bool, str]]] = {}

    @staticmethod
    def _secret_name(cid: int) -> str:
        return f"connection:{cid}"

    def create(self, *, kind: str, name: str, config: dict[str, Any], created_by: str, project_id: int | None = None,
               secret: str | None = None) -> int:
        if kind not in KINDS:
            raise ConnectionError_(f"Unknown connection kind '{kind}'")
        cfg = KINDS[kind](config)
        if self.db.one("SELECT id FROM connections WHERE kind=? AND name=?", (kind, name)):
            raise ConnectionError_(f"A {kind} connection named '{name}' already exists")
        cur = self.db.execute("INSERT INTO connections (project_id, kind, name, config, created_by, created_at)"
                              " VALUES (?,?,?,?,?,?)", (project_id, kind, name, dumps(cfg), created_by, now_iso()))
        cid = int(cur.lastrowid)
        if secret:
            self.secrets.set(self._secret_name(cid), secret)
            self.db.execute("UPDATE connections SET secret_ref=? WHERE id=?", (self._secret_name(cid), cid))
        self.audit.record(actor=created_by, action="connection.create", project_id=project_id,
                          target=f"connection:{cid}", details={"kind": kind, "name": name})
        return cid

    def update(self, cid: int, *, actor: str, config: dict[str, Any] | None = None, secret: str | None = None,
               enabled: bool | None = None) -> None:
        c = self.get(cid)
        if config is not None:
            self.db.execute("UPDATE connections SET config=? WHERE id=?", (dumps(KINDS[c["kind"]](config)), cid))
        if secret:
            self.secrets.set(self._secret_name(cid), secret)
            self.db.execute("UPDATE connections SET secret_ref=? WHERE id=?", (self._secret_name(cid), cid))
        if enabled is not None:
            self.db.execute("UPDATE connections SET enabled=? WHERE id=?", (1 if enabled else 0, cid))
        self.audit.record(actor=actor, action="connection.update", project_id=c["project_id"],
                          target=f"connection:{cid}",
                          details={"config": config is not None, "secret": bool(secret), "enabled": enabled})

    def delete(self, cid: int, *, actor: str) -> None:
        c = self.get(cid)
        self.secrets.delete(self._secret_name(cid))
        self.db.execute("DELETE FROM connections WHERE id=?", (cid,))
        self.audit.record(actor=actor, action="connection.delete", project_id=c["project_id"],
                          target=f"connection:{cid}")

    def get(self, cid: int) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM connections WHERE id=?", (cid,))
        if not row:
            raise ConnectionError_(f"Connection #{cid} not found")
        row["config"] = loads(row["config"], {})
        row["has_secret"] = bool(row.pop("secret_ref"))
        row["enabled"] = bool(row["enabled"])
        return row

    def secret(self, cid: int) -> str | None:
        return self.secrets.get(self._secret_name(cid))

    def list(self, project_id: int | None = None, kind: str | None = None) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT id, project_id, kind FROM connections ORDER BY id")
        return [self.get(r["id"]) for r in rows
                if (kind is None or r["kind"] == kind)
                and (project_id is None or r["project_id"] in (None, project_id))]

    def for_project(self, project_id: int | None, kind: str, name: str | None = None) -> dict[str, Any]:
        """The enabled connection of ``kind`` usable by a project (project-specific first, then global)."""
        rows = [c for c in self.list(project_id, kind) if c["enabled"] and (name is None or c["name"] == name)]
        rows.sort(key=lambda c: c["project_id"] is None)
        if not rows:
            raise ConnectionError_(f"No enabled {kind} connection is configured for this project"
                                   + (f" with name '{name}'" if name else "") + ". An administrator can add one on"
                                   " the Integration page.")
        return rows[0]

    def kinds_configured(self) -> set[str]:
        return {r["kind"] for r in self.db.query("SELECT DISTINCT kind FROM connections WHERE enabled=1")}

    def test(self, cid: int, *, actor: str) -> tuple[bool, str]:
        c = self.get(cid)
        tester = self.testers.get(c["kind"])
        if tester is None:
            ok, msg = False, f"No tester for kind {c['kind']}"
        else:
            try:
                ok, msg = tester(c["config"], self.secret(cid))
            except Exception as e:  # report the real failure
                ok, msg = False, f"{type(e).__name__}: {e}"
        self.db.execute("UPDATE connections SET last_test_at=?, last_test_ok=?, last_test_message=? WHERE id=?",
                        (now_iso(), 1 if ok else 0, msg[:500], cid))
        self.audit.record(actor=actor, action="connection.test", project_id=c["project_id"],
                          target=f"connection:{cid}", result="ok" if ok else "failed")
        return ok, msg
