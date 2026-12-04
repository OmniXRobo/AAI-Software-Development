"""Record-level and field-level access policies (on top of role permissions and project assignment).

Role permissions decide *what a user may do*; project assignment decides *which projects*; these policies decide
*which records inside a project* a user sees, and which fields of them are hidden. Example, from the requirements:
"a QA engineer sees only the defects of their own group" or "a support engineer sees only tickets of their
department, without the contact details".

A policy has:

* ``resource``: one of ``RESOURCES`` (tasks, approvals, defects, support_tickets, change_requests, projects);
* ``roles``: the roles it applies to (empty: every role except administrator);
* ``condition``: field -> required value, all of which must hold. A value is a literal, a list of literals (any
  of them), or a reference to the signed-in user: ``$user.username``, ``$user.department``, ``$user.groups``
  (the record value must be one of the user's groups);
* ``hidden_fields``: fields removed from the records this user sees (field-level access).

A user to whom at least one enabled policy of a resource applies sees a record when ANY of those policies'
conditions holds (policies add access, they never combine into a stricter AND). Users to whom no policy applies
keep the project-level behaviour. Administrators are never restricted, so a wrong policy cannot lock everyone out.
Records a user cannot see are reported as "not found" by single-record endpoints, so their existence is not leaked.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from ..storage.db import Database, dumps, loads, now_iso

RESOURCES: dict[str, set[str]] = {
    "tasks": {"id", "project_id", "agent_id", "stage", "status", "created_by", "priority", "title"},
    "approvals": {"id", "project_id", "stage", "status", "requested_by", "title"},
    "defects": {"id", "project_id", "severity", "status", "source", "created_by", "title", "group_name"},
    "support_tickets": {"id", "project_id", "status", "created_by", "contact", "summary"},
    "change_requests": {"id", "project_id", "status", "created_by", "title"},
    "projects": {"id", "name", "department", "scenario", "created_by", "automation_mode"},
}
USER_REFS = ("$user.username", "$user.department", "$user.groups")
NEVER_HIDDEN = {"id", "project_id"}


class AccessError(ValueError):
    pass


def validate_policy(resource: str, roles: Iterable[str], condition: dict[str, Any],
                    hidden_fields: Iterable[str]) -> tuple[list[str], dict[str, Any], list[str]]:
    if resource not in RESOURCES:
        raise AccessError(f"resource must be one of {sorted(RESOURCES)}")
    fields = RESOURCES[resource]
    roles = sorted({str(r).strip() for r in roles if str(r).strip()})
    if "administrator" in roles:
        raise AccessError("Administrators are never restricted by record policies")
    if not isinstance(condition, dict):
        raise AccessError("condition must be an object {field: value}")
    clean: dict[str, Any] = {}
    for k, v in condition.items():
        if k not in fields:
            raise AccessError(f"'{k}' is not a filterable field of {resource}: {sorted(fields)}")
        if isinstance(v, str) and v.startswith("$") and v not in USER_REFS:
            raise AccessError(f"Unknown reference {v}; use one of {USER_REFS}")
        if isinstance(v, list):
            if not v or not all(isinstance(x, (str, int, float, bool)) for x in v):
                raise AccessError(f"'{k}': a list must hold plain values")
        elif not isinstance(v, (str, int, float, bool)):
            raise AccessError(f"'{k}': the value must be a plain value, a list or a $user reference")
        clean[k] = v
    hidden = sorted({str(h).strip() for h in hidden_fields if str(h).strip()})
    for h in hidden:
        if h in NEVER_HIDDEN or not re.fullmatch(r"[a-z_][a-z0-9_]{0,63}", h):
            raise AccessError(f"'{h}' cannot be hidden")
    if not clean and not hidden:
        raise AccessError("A policy needs a condition, hidden fields, or both")
    return roles, clean, hidden


def _value_matches(record_value: Any, wanted: Any, user: Any) -> bool:
    if wanted == "$user.username":
        return record_value is not None and str(record_value).lower() == str(user.username).lower()
    if wanted == "$user.department":
        dep = getattr(user, "department", None)
        return bool(dep) and record_value is not None and str(record_value).lower() == str(dep).lower()
    if wanted == "$user.groups":
        groups = {str(g).lower() for g in getattr(user, "groups", []) or []}
        return record_value is not None and str(record_value).lower() in groups
    if isinstance(wanted, list):
        return any(_value_matches(record_value, w, user) for w in wanted)
    if isinstance(wanted, bool) or isinstance(record_value, bool):
        return bool(record_value) == bool(wanted)
    return record_value is not None and str(record_value) == str(wanted)


class RecordAccess:
    def __init__(self, db: Database, audit: Any = None) -> None:
        self.db = db
        self.audit = audit

    # --- administration --------------------------------------------------------------------------
    def create(self, *, resource: str, roles: Iterable[str], condition: dict[str, Any],
               hidden_fields: Iterable[str] = (), description: str = "", actor: str) -> dict[str, Any]:
        roles, condition, hidden = validate_policy(resource, roles, condition, hidden_fields)
        pid = self.db.execute("INSERT INTO access_policies (resource, roles, condition, hidden_fields, description,"
                              " enabled, created_by, created_at) VALUES (?,?,?,?,?,1,?,?)",
                              (resource, dumps(roles), dumps(condition), dumps(hidden), description.strip()[:500],
                               actor, now_iso())).lastrowid
        if self.audit:
            self.audit.record(actor=actor, action="access_policy.create", target=f"access_policy:{pid}",
                              details={"resource": resource, "roles": roles, "condition": condition,
                                       "hidden_fields": hidden})
        return self.get(pid)

    def set_enabled(self, pid: int, enabled: bool, *, actor: str) -> dict[str, Any]:
        self.get(pid)
        self.db.execute("UPDATE access_policies SET enabled=? WHERE id=?", (int(enabled), pid))
        if self.audit:
            self.audit.record(actor=actor, action="access_policy.enabled", target=f"access_policy:{pid}",
                              details={"enabled": enabled})
        return self.get(pid)

    def delete(self, pid: int, *, actor: str) -> None:
        self.get(pid)
        self.db.execute("DELETE FROM access_policies WHERE id=?", (pid,))
        if self.audit:
            self.audit.record(actor=actor, action="access_policy.delete", target=f"access_policy:{pid}")

    def get(self, pid: int) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM access_policies WHERE id=?", (pid,))
        if not row:
            raise AccessError("Unknown access policy")
        return self._row(row)

    def list(self) -> list[dict[str, Any]]:
        return [self._row(r) for r in self.db.query("SELECT * FROM access_policies ORDER BY resource, id")]

    @staticmethod
    def _row(r: dict[str, Any]) -> dict[str, Any]:
        return {**r, "roles": loads(r["roles"], []), "condition": loads(r["condition"], {}),
                "hidden_fields": loads(r["hidden_fields"], []), "enabled": bool(r["enabled"])}

    # --- enforcement -----------------------------------------------------------------------------
    def applicable(self, user: Any, resource: str) -> list[dict[str, Any]]:
        roles = set(getattr(user, "roles", []) or [])
        if "administrator" in roles:
            return []
        rows = self.db.query("SELECT * FROM access_policies WHERE resource=? AND enabled=1", (resource,))
        return [p for p in map(self._row, rows) if not p["roles"] or roles & set(p["roles"])]

    def visible(self, user: Any, resource: str, record: dict[str, Any],
                policies: list[dict[str, Any]] | None = None) -> bool:
        pols = self.applicable(user, resource) if policies is None else policies
        conditional = [p for p in pols if p["condition"]]
        if not conditional:
            return True
        return any(all(_value_matches(record.get(k), v, user) for k, v in p["condition"].items()) for p in conditional)

    def _strip(self, record: dict[str, Any], policies: list[dict[str, Any]]) -> dict[str, Any]:
        hidden = {h for p in policies for h in p["hidden_fields"]}
        if not hidden:
            return record
        return {k: v for k, v in record.items() if k not in hidden}

    def filter(self, user: Any, resource: str, records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        pols = self.applicable(user, resource)
        if not pols:
            return list(records)
        return [self._strip(r, pols) for r in records if self.visible(user, resource, r, pols)]

    def check(self, user: Any, resource: str, record: dict[str, Any]) -> dict[str, Any]:
        """One record: raise LookupError (reported as 404) when the user may not see it, else strip fields."""
        pols = self.applicable(user, resource)
        if not pols:
            return record
        if not self.visible(user, resource, record, pols):
            if self.audit:
                self.audit.record(actor=getattr(user, "username", "?"), action="access.record_denied",
                                  result="denied", target=f"{resource}:{record.get('id')}")
            raise LookupError(f"{resource[:-1].replace('_', ' ')} not found")
        return self._strip(record, pols)
