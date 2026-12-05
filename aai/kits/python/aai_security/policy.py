"""Authorisation decisions, all on the server: role permissions, record ownership, group access and separation of
duties. Every check raises AccessDenied; the FastAPI integration turns it into HTTP 403."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class User:
    username: str
    role: str
    group_id: str | None = None


class AccessDenied(Exception):
    pass


class Policy:
    def __init__(self, permissions: dict[str, set[str]]) -> None:
        # role -> permissions; "*" grants everything (administrators only).
        self.permissions = {r: set(p) for r, p in permissions.items()}

    def allowed(self, user: User | None, permission: str) -> bool:
        if user is None:
            return False
        perms = self.permissions.get(user.role, set())
        return "*" in perms or permission in perms or f"{permission.split('.')[0]}.*" in perms

    def require(self, user: User | None, permission: str) -> None:
        if not self.allowed(user, permission):
            raise AccessDenied(f"{user.role if user else 'anonymous'} may not {permission}")

    def check_owner(self, user: User, owner: str | None, permission_any: str | None = None) -> None:
        """Record-level access: only the record's owner, or a role holding ``permission_any`` (e.g. 'trip.view_all')."""
        if owner == user.username or (permission_any and self.allowed(user, permission_any)):
            return
        raise AccessDenied(f"{user.username} may not access a record owned by {owner}")

    def check_group(self, user: User, group_id: str | None, permission_any: str | None = None) -> None:
        """Group-based access: same group (department, depot ...), or a role holding ``permission_any``."""
        if (group_id is not None and group_id == user.group_id) or (permission_any and self.allowed(user, permission_any)):
            return
        raise AccessDenied(f"{user.username} is not in group {group_id}")

    def check_not_creator(self, user: User, creator: str | None, action: str) -> None:
        """Separation of duties: the person who created a record cannot approve or authorise it."""
        if creator is not None and creator == user.username:
            raise AccessDenied(f"{user.username} created this record and cannot {action} it (separation of duties)")

    def check_not_same(self, user: User, other: str | None, action: str) -> None:
        """Separation of duties between two steps (e.g. approver and authoriser must differ)."""
        if other is not None and other == user.username:
            raise AccessDenied(f"{user.username} already acted on this record and cannot also {action} it")
