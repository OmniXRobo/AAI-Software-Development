"""Composition root: builds every engine from settings. Used by the web server, CLI and tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .agents.catalog import AgentCatalog
from .approvals.engine import ApprovalEngine
from .config import Settings, load_settings
from .harness.tools import builtin_registry
from .knowledge.engine import KnowledgeEngine
from .llm.gateway import Gateway
from .orchestrator.engine import Orchestrator
from .orchestrator.scheduler import Scheduler
from .security.audit import AuditLog
from .security.auth import UserStore
from .security.secrets import SecretStore
from .storage.db import Database


class Factory:
    def __init__(self, settings: Settings, *, gateway: Any = None, password_iterations: int | None = None) -> None:
        self.settings = settings
        self.db = Database(settings.path("database"))
        self.audit = AuditLog(self.db)
        kwargs = {"iterations": password_iterations} if password_iterations else {}
        self.users = UserStore(self.db, session_hours=int(settings.get("server.session_hours", 8)), **kwargs)
        self.secrets = SecretStore(settings.home)
        self.gateway = gateway or Gateway(settings.data["llm"], self.db, secrets=self.secrets.get)
        self.registry = builtin_registry()
        self.catalog = AgentCatalog(settings.home / "config" / "agents.json")
        self.knowledge = KnowledgeEngine(self.db, max_file_bytes=int(settings.get("knowledge.max_file_bytes")),
                                         ignore_dirs=settings.get("knowledge.ignore_dirs"), gateway=self.gateway,
                                         use_embeddings=bool(settings.get("knowledge.use_embeddings")))
        self.approvals = ApprovalEngine(self.db)
        self.orchestrator = Orchestrator(self.db, gateway=self.gateway, registry=self.registry,
                                         catalog=self.catalog, knowledge=self.knowledge, approvals=self.approvals,
                                         audit=self.audit, workspaces=settings.path("workspaces"),
                                         harness_cfg=settings.data["harness"], approvals_cfg=settings.data["approvals"])
        self.scheduler = Scheduler(self.db, self.orchestrator, self.audit)

    @classmethod
    def from_home(cls, home: Path | None = None, **kwargs: Any) -> "Factory":
        return cls(load_settings(home), **kwargs)

    def reload_llm(self) -> None:
        self.gateway.reload(self.settings.data["llm"])
