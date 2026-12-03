"""Agent Identity Manager: display names, roles, voices and language per agent.

The internal agent id never changes; identities are a separate table keyed by it, so renaming an agent or changing
its voice never touches task history, knowledge or audit records. Every identity is shown as an AI agent.
"""

from __future__ import annotations

import re
from typing import Any

from ..storage.db import Database, now_iso

FIELDS = ("display_name", "role_title", "department", "specialization", "icon", "avatar", "voice_id", "gender",
          "language", "speaking_rate", "speaking_style", "preferences")
LANGS = {"auto", "en", "ar"}
GENDERS = {"", "male", "female"}
ICONS = {"", "users", "clipboard", "network", "code", "database", "checklist", "plug", "shield", "chart", "palette",
         "rocket", "book", "headset", "cpu", "gauge", "map", "flag", "bot"}
MAX_AVATAR = 200_000  # data: URI, small PNG/JPEG only

# Example team from the completion prompt. Applied only when an administrator asks for it.
EXAMPLE_TEAM = {
    "scrum_master": ("Adam", "Scrum Master", "male", "users"),
    "business_requirements": ("Sarah", "Business Analyst", "female", "clipboard"),
    "enterprise_architecture": ("Omar", "Enterprise Architect", "male", "network"),
    "ui_ux_design": ("Layla", "UI/UX Designer", "female", "palette"),
    "backend_development": ("Alex", "Java Developer", "male", "code"),
    "frontend_development": ("Sophia", ".NET Developer", "female", "code"),
    "database_development": ("Ahmed", "Database Engineer", "male", "database"),
    "test_case_generation": ("Noor", "QA Engineer", "female", "checklist"),
    "enterprise_integration": ("Zaid", "Integration Engineer", "male", "plug"),
    "security_testing": ("Maryam", "Security Engineer", "female", "shield"),
}

DEFAULT_ICON_BY_STAGE = {"planning": "users", "requirements": "clipboard", "business_rules": "clipboard",
                         "architecture": "network", "technology": "cpu", "ui_ux": "palette", "development": "code",
                         "review": "checklist", "build": "code", "testing": "checklist", "security": "shield",
                         "deployment": "rocket", "documentation": "book", "support": "headset",
                         "approvals": "flag", "operations": "gauge"}


class IdentityError(ValueError):
    pass


class IdentityStore:
    def __init__(self, db: Database, catalog: Any, audit: Any) -> None:
        self.db, self.catalog, self.audit = db, catalog, audit

    def _default(self, aid: str) -> dict[str, Any]:
        a = self.catalog.agents[aid]
        return {"agent_id": aid, "display_name": a["name"], "role_title": a["name"].replace(" Agent", ""),
                "department": a.get("stage", ""), "specialization": a.get("profile", ""),
                "icon": DEFAULT_ICON_BY_STAGE.get(a.get("stage", ""), "bot"), "avatar": None, "voice_id": None,
                "gender": "", "language": "auto", "speaking_rate": 1.0, "speaking_style": "", "preferences": "",
                "customized": False}

    def get(self, aid: str) -> dict[str, Any]:
        if aid not in self.catalog.agents:
            raise IdentityError(f"Unknown agent '{aid}'")
        out = self._default(aid)
        row = self.db.one("SELECT * FROM agent_identities WHERE agent_id=?", (aid,))
        if row:
            out.update({k: row[k] for k in FIELDS})
            out["customized"] = True
            out["updated_by"], out["updated_at"] = row["updated_by"], row["updated_at"]
        out["is_ai"] = True
        a = self.catalog.agents[aid]
        out["catalog_name"] = a["name"]
        out["model_purpose"] = a.get("model_purpose", aid)
        out["tools"] = a.get("tools", [])
        out["read_only"] = a.get("read_only", False)
        return out

    def list(self) -> list[dict[str, Any]]:
        return [self.get(aid) for aid in self.catalog.agents]

    def name(self, aid: str) -> str:
        try:
            return self.get(aid)["display_name"]
        except IdentityError:
            return aid

    def update(self, aid: str, patch: dict[str, Any], *, actor: str) -> dict[str, Any]:
        cur = self.get(aid)
        data = {k: cur[k] for k in FIELDS}
        for k, v in patch.items():
            if k not in FIELDS:
                raise IdentityError(f"'{k}' cannot be changed here (internal id, tools and permissions are managed"
                                    " in the agent catalog)")
            data[k] = v
        name = str(data["display_name"] or "").strip()
        if not name or len(name) > 60 or re.search(r"[<>]", name):
            raise IdentityError("Display name is required (max 60 characters, no < or >)")
        data["display_name"] = name
        for k in ("role_title", "department", "specialization", "speaking_style", "preferences"):
            data[k] = str(data[k] or "")[:300]
        if data["language"] not in LANGS:
            raise IdentityError(f"language must be one of {sorted(LANGS)}")
        if data["gender"] not in GENDERS:
            raise IdentityError("gender must be male, female or empty")
        if data["icon"] not in ICONS:
            raise IdentityError(f"icon must be one of {sorted(i for i in ICONS if i)}")
        data["voice_id"] = str(data.get("voice_id") or "").strip() or None
        if data["voice_id"] and not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", data["voice_id"]):
            raise IdentityError("voice_id must be a voice file name such as en_US-ryan-medium")
        rate = float(data["speaking_rate"] or 1.0)
        if not 0.5 <= rate <= 2.0:
            raise IdentityError("speaking_rate must be between 0.5 and 2.0")
        data["speaking_rate"] = rate
        av = data.get("avatar")
        if av and (not re.fullmatch(r"data:image/(png|jpeg);base64,[A-Za-z0-9+/=]+", av) or len(av) > MAX_AVATAR):
            raise IdentityError("avatar must be a small PNG or JPEG data URI (max 150 KB)")
        dupe = self.db.one("SELECT agent_id FROM agent_identities WHERE display_name=? COLLATE NOCASE AND agent_id<>?",
                           (name, aid))
        if dupe:
            raise IdentityError(f"'{name}' is already used by agent {dupe['agent_id']}")
        cols = ", ".join(FIELDS)
        self.db.execute(f"INSERT INTO agent_identities (agent_id, {cols}, updated_by, updated_at) VALUES "  # nosec B608
                        f"(?, {', '.join('?' * len(FIELDS))}, ?, ?) ON CONFLICT(agent_id) DO UPDATE SET "
                        + ", ".join(f"{k}=excluded.{k}" for k in FIELDS)
                        + ", updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                        (aid, *[data[k] for k in FIELDS], actor, now_iso()))
        self.audit.record(actor=actor, action="agent.identity.update", target=f"agent:{aid}",
                          details={k: data[k] for k in FIELDS if k != "avatar"})
        return self.get(aid)

    def reset(self, aid: str, *, actor: str) -> None:
        self.get(aid)
        self.db.execute("DELETE FROM agent_identities WHERE agent_id=?", (aid,))
        self.audit.record(actor=actor, action="agent.identity.reset", target=f"agent:{aid}")

    def apply_example_team(self, *, actor: str) -> list[str]:
        done = []
        for aid, (name, role, gender, icon) in EXAMPLE_TEAM.items():
            if aid in self.catalog.agents and not self.db.one("SELECT 1 FROM agent_identities WHERE agent_id=?", (aid,)):
                taken = self.db.one("SELECT 1 FROM agent_identities WHERE display_name=? COLLATE NOCASE", (name,))
                if taken:
                    continue
                self.update(aid, {"display_name": name, "role_title": role, "gender": gender, "icon": icon},
                            actor=actor)
                done.append(aid)
        return done
