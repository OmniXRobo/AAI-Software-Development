"""Composition root: builds every engine from settings. Used by the web server, CLI and tests."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

from .agents.catalog import AgentCatalog
from .approvals.autopilot import Autopilot
from .approvals.engine import ApprovalEngine
from .backup import automatic_backup
from .commander.engine import Commander
from .config import Settings, load_settings
from .enterprise import graph as graph_mod
from .enterprise.catalog import AppCatalog
from .harness.tools import builtin_registry
from .integrations.gateway import ToolGateway
from .integrations.git import GitService
from .integrations.share import ProjectShare
from .integrations import browser as browser_adapter
from .integrations import database as database_adapter
from .integrations import ci as ci_adapter
from .integrations import deploy as deploy_mod
from .integrations import email as email_adapter
from .integrations import loadtest as loadtest_adapter
from .integrations import messaging as messaging_adapter
from .integrations import tfs as tfs_adapter
from .operations import registry as ops_registry
from .support import agent_tools as support_tools
from .team import tools as team_tools
from .team.engine import TeamEngine
from .integrations.connections import ConnectionStore
from .knowledge.engine import KnowledgeEngine
from .llm.benchmark import BenchmarkEngine
from .llm.gateway import Gateway
from .llm.manager import LLMManager
from .management.command_center import CommandCenter
from .management.overview import Overview
from .management.scorecard import Scorecard
from .notify import Notifier
from .orchestrator.engine import Orchestrator
from .orchestrator.scheduler import Scheduler
from .pipeline import artifacts as artifacts_mod
from .integrations.local_deploy import define_target
from .maps.engine import MapStore
from .patches.manager import PatchManager
from .pipeline.engine import PipelineEngine
from .pipeline.requirements_package import RequirementsPackages
from .quality import defects as defects_mod
from .quality.security import SecurityScanner, builtin_scan
from .reports.engine import ReportEngine
from .security.audit import AuditLog
from .security.auth import UserStore
from .security.sessions import Sessions
from .security.directory import EnterpriseAuth
from .security.rbac import OwnRoles
from .security.second_factor import SecondFactor
from .security.secrets import SecretStore
from .standup.blockers import BlockerEngine
from .standup.identities import IdentityStore
from .standup.meetings import MeetingEngine
from .storage.postgres import open_database
from .support.engine import SupportEngine
from .transfer.service import Transfer
from .voice.speech import SpeechService
from .voice.engines import EngineHub
from .voice.online import OnlineSpeech
from .voice.orchestrator import VoiceOrchestrator
from .voice.transcriber import VoiceService
from .workspace.assistant import CodeAssistant
from .workspace.chat import AgentChat
from .workspace.checkpoints import CheckpointStore
from .workspace.diagnostics import Diagnostics
from .workspace.files import WorkspaceFiles
from .workspace.jobs import Jobs


class Factory:
    def __init__(self, settings: Settings, *, gateway: Any = None, password_iterations: int | None = None) -> None:
        self.settings = settings
        self.db = open_database(settings)
        self.audit = AuditLog(self.db)
        kwargs = {"iterations": password_iterations} if password_iterations else {}
        sessions = Sessions(self.db, lambda: settings.get("server.session_hours", 8), lambda: settings.get("security.sessions", {}))
        sessions.on_reuse = lambda uid, row: self.audit.record(
            actor=self.users.get(uid).username, action="auth.session_copied", result="denied",
            details={"address": row["address"], "note": "A replaced session token was used again. The session was ended."})
        self.users = UserStore(self.db, sessions=sessions, **kwargs)
        from .security.access import RecordAccess
        self.access = RecordAccess(self.db, self.audit)
        self.secrets = SecretStore(settings.home)
        self.own_roles = OwnRoles(self.db)
        self.second_factor = SecondFactor(self.db, self.secrets, required=lambda: list(settings.get("security.second_factor_roles", []) or []))
        self.auth = EnterpriseAuth(self.db, self.users, settings=settings, secrets_get=self.secrets.get, audit=self.audit)
        self.gateway = gateway or Gateway(settings.data["llm"], self.db, secrets=self.secrets.get)
        self.registry = builtin_registry()
        browser_adapter.register(self.registry)
        tfs_adapter.register(self.registry)
        email_adapter.register(self.registry)
        loadtest_adapter.register(self.registry)
        ci_adapter.register(self.registry)
        support_tools.register(self.registry)
        ops_registry.register(self.registry)
        database_adapter.register(self.registry)
        messaging_adapter.register(self.registry)
        artifacts_mod.register(self.registry)
        defects_mod.register(self.registry)
        graph_mod.register(self.registry)
        team_tools.register(self.registry)
        self.connections = ConnectionStore(self.db, self.secrets, self.audit)
        self.connections.testers["tfs"] = tfs_adapter.tester
        self.connections.testers["web_app"] = self._test_web_app
        self.connections.testers["database"] = database_adapter.tester
        self.connections.testers["message_broker"] = messaging_adapter.tester
        self.connections.testers["smtp"] = email_adapter.tester
        self.connections.testers["ci_server"] = ci_adapter.tester
        self.connections.testers["deploy_target"] = lambda cfg, _secret: deploy_mod.health_check(
            cfg["url"].rstrip("/") + "/" + cfg["health_path"].lstrip("/"), verify=cfg.get("verify_tls", True), attempts=1)
        self.catalog = AgentCatalog(settings.home / "config" / "agents.json")
        self.catalog.adapter_status = self.adapter_status
        self.knowledge = KnowledgeEngine(self.db, max_file_bytes=int(settings.get("knowledge.max_file_bytes")),
                                         ignore_dirs=settings.get("knowledge.ignore_dirs"), gateway=self.gateway,
                                         use_embeddings=bool(settings.get("knowledge.use_embeddings")))
        self.models = self.knowledge.models
        self.approvals = ApprovalEngine(self.db)
        self.approvals.autopilot = Autopilot(self.db, self.audit)
        self.approvals.autopilot.end_live_permission()
        self.approvals.separated = set(settings.get("approvals.separation_of_duties", []) or [])
        self.catalog.delegation = dict(settings.get("harness.delegation", {}) or {})
        self.orchestrator = Orchestrator(self.db, gateway=self.gateway, registry=self.registry,
                                         catalog=self.catalog, knowledge=self.knowledge, approvals=self.approvals,
                                         audit=self.audit, workspaces=settings.path("workspaces"),
                                         harness_cfg=settings.data["harness"], approvals_cfg=settings.data["approvals"])
        self.orchestrator.services.update({"connections": self.connections, "audit": self.audit})
        self.gateway_mcp = ToolGateway(self.db, registry=self.registry, orchestrator=self.orchestrator, knowledge=self.knowledge, audit=self.audit)
        self.scheduler = Scheduler(self.db, self.orchestrator, self.audit)
        self.share = ProjectShare(self.db, secrets=self.secrets, audit=self.audit, orchestrator=self.orchestrator, home=settings.home, llm=lambda: settings.data["llm"])
        self.scheduler.extra_ticks.append(self.share.tick)
        self.pipelines = PipelineEngine(self.db, orchestrator=self.orchestrator, approvals=self.approvals,
                                        connections=self.connections, audit=self.audit,
                                        max_fix_cycles=int(settings.get("pipeline.max_fix_cycles", 5)))
        self.pipelines.offline_target = self._this_pc_as_test_server
        self.requirements = RequirementsPackages(orchestrator=self.orchestrator, pipelines=self.pipelines,
                                                 knowledge=self.knowledge, audit=self.audit)
        self.support = SupportEngine(self.db, gateway=self.gateway, orchestrator=self.orchestrator,
                                     pipelines=self.pipelines, audit=self.audit, cfg=settings.data.get("support", {}), knowledge=self.knowledge)
        self.voice = VoiceService(settings.data.get("voice", {}), settings.home)
        self.speech = SpeechService(settings.data.get("tts", {}), settings.home)
        # Universal Voice Orchestrator: one shared engine hub for every agent, session and module.
        self.voice_hub = EngineHub(settings.data.get("voice", {}), settings.home, speech=self.speech, voice=self.voice)
        self.notifier = Notifier(self.db)
        self.mailer = email_adapter.Mailer(self.db, self.connections, self.audit)
        self.mailer.conflict = self.approvals.conflict
        self.mailer.approver_names = self.approvals.approvers
        self.notifier.mailers.append(lambda note: self._background(self.mailer.on_notification, note))
        self.approvals.listeners.append(lambda aid: self._background(self._email_approval, aid))
        self.orchestrator.services.update({"mailer": self.mailer, "approvals": self.approvals})
        self.functions = ops_registry.FunctionRegistry(self.db, connections=self.connections, approvals=self.approvals,
                                                       audit=self.audit, workspace_of=self.orchestrator.workspace)
        self.orchestrator.services.update({"support": self.support, "functions": self.functions})
        self.security = SecurityScanner(self.db, workspace_of=self.orchestrator.workspace, audit=self.audit)
        self.defects = defects_mod.DefectRegister(self.db, orchestrator=self.orchestrator, audit=self.audit)
        self.orchestrator.services.update({"security": self.security, "defects": self.defects})
        self.app_catalog = AppCatalog(self.db, audit=self.audit)
        self.graph = graph_mod.KnowledgeGraph(self.db, workspace_of=self.orchestrator.workspace)
        self.orchestrator.services["graph"] = self.graph
        self.git = GitService(workspace_of=self.orchestrator.workspace, approvals=self.approvals, audit=self.audit,
                              busy=self.orchestrator.busy_task)
        self.teams = TeamEngine(self.db, orchestrator=self.orchestrator, approvals=self.approvals, audit=self.audit, git=self.git,
                                defects=self.defects, notifier=self.notifier, pipelines=self.pipelines, security_scan=builtin_scan,
                                workers=lambda: settings.get("workers.count", 2))
        self.identities = IdentityStore(self.db, self.catalog, self.audit)
        self.blockers = BlockerEngine(self.db, orchestrator=self.orchestrator, audit=self.audit,
                                      notifier=self.notifier, identities=self.identities,
                                      cfg=settings.data.get("standup", {}))
        self.meetings = MeetingEngine(self.db, blockers=self.blockers, identities=self.identities,
                                      notifier=self.notifier, orchestrator=self.orchestrator, pipelines=self.pipelines,
                                      connections=self.connections, gateway=self.gateway, audit=self.audit)
        self.scheduler.extra_ticks += [self.blockers.sync, self.meetings.tick]
        self.voice_orch = VoiceOrchestrator(self.db, settings.data.get("voice", {}), settings.home, hub=self.voice_hub,
                                            gateway=self.gateway, identities=self.identities, command=None,
                                            orchestrator=self.orchestrator, meetings=self.meetings,
                                            functions=self.functions, notifier=self.notifier, audit=self.audit,
                                            catalog=self.catalog, support=self.support)
        self.scheduler.extra_ticks.append(self._voice_tick)
        self.checkpoints = CheckpointStore(self.db, settings.home / "checkpoints", self.orchestrator.workspace,
                                           self.orchestrator.busy_task)
        self.orchestrator.services["checkpoints"] = self.checkpoints
        self.ws_files = WorkspaceFiles(workspace_of=self.orchestrator.workspace, knowledge=self.knowledge,
                                       busy=self.orchestrator.busy_task, harness_cfg=settings.data["harness"],
                                       audit=self.audit)
        self.jobs = Jobs(policy_of=self.ws_files._policy, workspace_of=self.orchestrator.workspace, audit=self.audit,
                         verify_of=self.pipelines.verify_commands)
        self.diagnostics = Diagnostics(self.db, workspace_of=self.orchestrator.workspace, jobs=self.jobs)
        self.chat = AgentChat(self.db, orchestrator=self.orchestrator, identities=self.identities,
                              meetings=self.meetings, gateway=self.gateway, audit=self.audit)
        self.assistant = CodeAssistant(self.db, chat=self.chat, files=self.ws_files, checkpoints=self.checkpoints, jobs=self.jobs,
                                       gateway=self.gateway, audit=self.audit, problems=self.diagnostics)
        self.llm = LLMManager(settings=settings, db=self.db, gateway=self.gateway, home=settings.home,
                              audit=self.audit, reload=self.reload_llm)
        self.benchmarks = BenchmarkEngine(self.db, self.gateway, self.llm, self.catalog, self.audit)
        self.scorecard = Scorecard(self.db, self.catalog)
        self.command = CommandCenter(self.db, gateway=self.gateway, scorecard=self.scorecard, monitor=self.llm.monitor,
                                     connections=self.connections)
        self.overview = Overview(self.db, gateway=self.gateway, orchestrator=self.orchestrator, pipelines=self.pipelines, home=settings.home)
        self.voice_orch.command, self.voice_orch.chat = self.command, self.chat
        self.reports = ReportEngine(self.db, settings=settings, command=self.command, scorecard=self.scorecard,
                                    mailer=self.mailer, audit=self.audit, users=self.users)
        self.scheduler.extra_ticks.append(self.reports.tick)
        self.pipelines.security = self.security
        self.pipelines.gateway = self.gateway
        self.pipelines.design_defaults = dict(settings.get("design", {}) or {})
        self.pipelines.pdf = self.reports.pdf
        from .reports.pdf import html_to_pngs
        self.pipelines.render_png = html_to_pngs
        self.pipelines.speech = self.speech
        self.pipelines.manual_video = dict(settings.get("pipeline.manual_video", {}) or {})
        self.patches = PatchManager(self.db, home=settings.home, audit=self.audit)
        self.scheduler.extra_ticks.append(lambda *_a: automatic_backup(self))
        self.maps = MapStore(self.db, home=settings.home, audit=self.audit)
        self.reports.extra_kinds["map"] = self.maps.summary
        self.voice_hub.add_online(OnlineSpeech(settings, self.secrets, self.audit))
        self.commander = Commander(self)
        self.transfer = Transfer(self)

    def _voice_tick(self, *_a: Any) -> None:
        """Scheduler tick: transcript retention (spoken progress runs on the voice service's own pump)."""
        self.voice_orch.cleanup()

    def _browser_status(self) -> tuple[bool, str]:
        """Looking for installed browsers starts each one to read its version: remembered for five minutes."""
        at, value = getattr(self, "_browser_seen", (0.0, None))
        if value is None or time.monotonic() - at > 300:
            value = browser_adapter.playwright_status()
            self._browser_seen = (time.monotonic(), value)
        return value

    @staticmethod
    def _background(fn: Any, *args: Any) -> None:
        """E-mail runs beside the request so a slow mail server never delays the user or an agent."""
        if os.environ.get("AAI_EMAIL_SYNC"):  # tests
            fn(*args)
            return
        threading.Thread(target=fn, args=args, daemon=True, name="aai-email").start()

    def _this_pc_as_test_server(self, project_id: int, by: str) -> bool:
        """Full Auto without a test server: the application runs on this PC, when the administrator's setting allows it."""
        if not self.settings.get("pipeline.local_test_server", True):
            return False
        try:
            define_target(self.connections, self.audit, project_id, self.orchestrator.workspace(project_id), by=by)
        except ValueError:
            return False
        return True

    def _email_approval(self, aid: int) -> None:
        if not self.mailer.configured():
            return
        try:
            self.mailer.approval_email(self.approvals.get(aid), actor="system")
        except email_adapter.EmailError:
            pass  # recorded in email_log when sending failed; no approver with an address is not an error

    def adapter_status(self) -> dict[str, tuple[bool, str]]:
        """Available = adapter code usable here AND an enabled connection configured (no pretending)."""
        configured = self.connections.kinds_configured()
        pw_ok, pw_msg = self._browser_status()
        return {
            "browser_automation": (pw_ok and "web_app" in configured,
                                   pw_msg if not pw_ok else ("ready" if "web_app" in configured
                                                             else "no web application connection configured")),
            "tfs": ("tfs" in configured, "ready" if "tfs" in configured else "no TFS connection configured"),
            "database_connections": ("database" in configured, "ready" if "database" in configured
                                     else "no database connection configured"),
            "message_broker": ("message_broker" in configured, "ready" if "message_broker" in configured
                               else "no message broker / Fuse connection configured"),
            "smtp": ("smtp" in configured, "ready" if "smtp" in configured else "no SMTP (e-mail) connection configured"),
            "load_tools": self._load_status(),
            "ci_server": ("ci_server" in configured, "ready" if "ci_server" in configured
                          else "no CI server (Jenkins or TFS build) connection configured"),
            "deployment_targets": self._deploy_status(),
            "chatbot_runtime": (True, "built-in support assistant (answers only from each project's approved"
                                      " documentation)"),
            "business_function_registry": self._functions_status(),
        }

    def _functions_status(self) -> tuple[bool, str]:
        n = self.functions.enabled_count() if hasattr(self, "functions") else 0
        return (n > 0, f"ready: {n} business function(s) registered" if n else
                "no business functions registered (Integration Manager → Business functions)")

    def _deploy_status(self) -> tuple[bool, str]:
        n = len(ci_adapter.deploy_targets(self.connections, None))
        return (n > 0, f"ready: {n} non-production target(s); production only through the pipeline" if n else
                "no development, test or UAT deploy_target connection configured")

    def _load_status(self) -> tuple[bool, str]:
        n = len(loadtest_adapter.targets(self.connections, None))
        eng = loadtest_adapter.engines()
        tools = ", ".join(f"{k} {'installed' if v['available'] else 'not installed'}" for k, v in eng.items()
                          if k != "builtin")
        if not n:
            return False, ("no non-production test target configured (add a deploy_target or web_app connection"
                           f" for test or uat); {tools}")
        return True, f"ready: {n} test target(s), built-in engine; {tools}"

    def _test_web_app(self, config: dict[str, Any], secret: str | None) -> tuple[bool, str]:
        """Open the application's start page in the configured browser and report title and HTTP status."""
        sess = browser_adapter.BrowserSession({"name": "test", "config": config}, secret)
        try:
            resp = sess.page.goto(config["base_url"], wait_until="domcontentloaded")
            status = resp.status if resp else None
            ok = status is not None and status < 400
            return ok, f"HTTP {status}, title '{sess.page.title()}'"
        finally:
            sess.close()

    @classmethod
    def from_home(cls, home: Path | None = None, **kwargs: Any) -> "Factory":
        return cls(load_settings(home), **kwargs)

    def reload_llm(self) -> None:
        self.gateway.reload(self.settings.data["llm"])
