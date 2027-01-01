"""Application configuration.

Configuration lives in ``<AAI_HOME>/config/aai.json``. Every server address, model endpoint,
storage location and worker count is configurable, so moving from a local PC to an enterprise
server is a configuration change (spec section 10). Secrets are never stored in this file:
values whose key looks like a secret are rejected by ``Settings.validate``; secrets go in the
secret store (``aai.security.secrets``).
"""

from __future__ import annotations

import copy
import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .storage.files import write_whole

DEFAULT_PORT = 8765  # SkyGuard QA also defaults to 8765; AAI uses 8790 to avoid conflicts.
AAI_PORT = 8790

_CHANGING = threading.RLock()  # two people who save settings at the same moment: both changes are kept
_SECRET_KEY = re.compile(r"(^|[_-])(pat|token|password|passwd|secret|api[_-]?key|apikey)$", re.I)

DEFAULTS: dict[str, Any] = {
    "deployment_mode": "local_pc",  # local_pc | enterprise_server
    "server": {"host": "127.0.0.1", "port": AAI_PORT, "session_hours": 8, "idle_shutdown_minutes": 0,
               # largest request body (design uploads); failed sign-ins allowed from one address in five minutes
               "max_request_mb": 100, "login_failures_per_address": 30},
    "workers": {"count": 2, "poll_seconds": 1.0, "scheduler_poll_seconds": 30},
    "pipeline": {"max_fix_cycles": 5, "poll_seconds": 3,
                 # Full Auto may use this PC (127.0.0.1 only) as the test server when a project has none
                 "local_test_server": True,
                 # narrated user-manual videos (English and Arabic). A missing video is a warning on the row;
                 # fail_without_video: true makes the release wait for both. ("required" is no longer read.)
                 "manual_video": {"required": True, "fail_without_video": False, "rate": 1.0}},
    "storage": {"database": "data/aai.db", "workspaces": "workspaces", "backups": "backups",
                # "postgresql" for enterprise server mode; the password comes from the environment variable
                # named by password_env, never from this file
                "backend": "sqlite",
                "postgresql": {"host": "localhost", "port": 5432, "dbname": "aai", "user": "aai",
                               "password_env": "AAI_DATABASE_PASSWORD", "sslmode": "prefer", "schema": None}},
    # One checked backup a day while AAI runs; the newest "keep" automatic ones stay (your own are never deleted).
    "backups": {"automatic": True, "every_hours": 24, "keep": 7},
    "llm": {
        # Endpoints are inference servers; models are registered against an endpoint.
        "endpoints": [
            {"id": "local-ollama", "kind": "ollama", "base_url": "http://127.0.0.1:11434",
             "max_concurrency": 1, "timeout_seconds": 600, "enabled": True},
        ],
        "models": [
            {"id": "coder", "endpoint": "local-ollama", "model": "qwen2.5-coder:14b",
             "context_window": 32768, "capabilities": ["chat", "code", "json"], "native_tools": False},
            {"id": "embed", "endpoint": "local-ollama", "model": "nomic-embed-text",
             "context_window": 8192, "capabilities": ["embeddings"]},
        ],
        # Routes map a purpose (an agent or a task kind) to an ordered list of model ids.
        "routes": {"default": ["coder"], "embeddings": ["embed"]},
        "retries": 2,
        # Optional: model ids by task size. "light" for short single-file work, "strong" for large or repeatedly
        # failing work. Empty lists keep the routes above. A route set for an agent always wins.
        "tiers": {"light": [], "strong": []},
        # Model servers AAI starts and stops itself (llama.cpp server, Ollama); see LLMManager.
        "managed": [],
        # Extra folders searched for .gguf model files (besides <home>/models/gguf).
        "model_dirs": [],
        # Full paths of inference engine executables when they are not on PATH.
        "engine_paths": {},
        # The gateway refuses endpoints whose host is not in this list (offline guarantee).
        "allowed_hosts": ["127.0.0.1", "localhost", "::1"],
    },
    "harness": {
        "max_steps": 40,
        "max_repeat_actions": 3,
        "max_consecutive_errors": 4,
        "command_timeout_seconds": 600,
        # For each command of an agent: megabytes for it and all it starts, and processors. 0: AAI chooses (three quarters; all but one).
        "command_memory_mb": 0, "command_processors": 0,
        "max_output_chars": 20000,
        # Reuse a build or test that passed while the source, the command and the tools are unchanged.
        "reuse_results": True, "reuse_results_hours": 12,
        # A new design and a redesign make one screen first and wait until a person approves it; then all the others are made like it.
        "design_master_first": True,
        # An orchestrating agent may split work: levels, sub-tasks of one task, sub-tasks of one piece of work.
        "delegation": {"max_depth": 3, "max_children": 25, "max_total": 60},
        "allowed_executables": [
            "python", "python3", "pytest", "pip", "git", "node", "npm", "npx",
            "java", "javac", "mvn", "gradle", "dotnet", "msbuild", "php", "composer",
            "phpunit", "ruff", "go", "cargo",
        ],
    },
    "knowledge": {
        "max_file_bytes": 1_000_000,
        "ignore_dirs": [".git", "node_modules", "bin", "obj", "target", "build", "dist",
                        "__pycache__", ".venv", "venv", "vendor", ".idea", ".vs"],
        "use_embeddings": False,
    },
    "approvals": {"mode": "semi_automatic",  # fully_automatic | semi_automatic
                  "gated_stages": ["requirements", "architecture", "technology", "production_release"],
                  # In these stages, whoever started the work or changed it by hand cannot approve it.
                  "separation_of_duties": ["production_release", "business_rules"]},
    # Whoever has one of these roles must set up an authenticator app before AAI lets them work.
    "security": {"second_factor_roles": [],
                 # A session is renewed while AAI is open. "remember" allows staying signed in on a trusted device for
                 # remember_days after the last use; max_days ends every session (0: no limit); idle_minutes ends one
                 # without a person at the screen (0: never); the cookie's token is replaced every rotate_hours.
                 "sessions": {"remember": True, "remember_days": 30, "max_days": 90, "idle_minutes": 0, "rotate_hours": 24}},
    "ui": {"default_language": "en", "theme": "light"},
    # Production support assistant: model route (falls back to "default") and public widget rate limit.
    "support": {"model_route": "support", "public_requests_per_minute": 10},
    # Offline voice input: a CTranslate2 Whisper model folder copied into models_dir (nothing is downloaded).
    # The same section configures the Universal Voice Orchestrator (dictation, conversation, meetings): engines in
    # fallback order, shared inference slots, turn detection, spoken progress updates and retention.
    "voice": {"enabled": True, "models_dir": "models/whisper", "model": None, "language": "auto",
              "device": "cpu", "compute_type": "int8", "cpu_threads": 0, "beam_size": 5,
              "stt_engines": ["faster_whisper", "sherpa_whisper"], "sherpa_models_dir": "models/sherpa-whisper",
              "sherpa_model": None, "stt_concurrency": 1, "tts_concurrency": 2,
              "vad": "auto", "vad_model": "models/vad/silero_vad.onnx", "vad_threshold": 0.5,
              "max_sessions": 20, "max_sessions_per_user": 3, "dictation_chunk_seconds": 20,
              "max_dictation_minutes": 60, "auto_submit_dictation": False,
              "turn": {"silence_ms": 1100, "min_speech_ms": 350, "max_turn_seconds": 120, "patience": 0.3},
              "progress_updates": "milestones", "progress_min_interval_seconds": 15,
              "transcript_retention_days": 30, "store_audio": False, "llm_route": "voice", "memory_turns": 12,
              "echo_similarity": 0.75, "warm_up": True},
    # An online speech service (OpenAI-compatible: /v1/audio/transcriptions and /v1/audio/speech). Off until an administrator turns
    # it on; used only for what the offline engines cannot do, and only when its host is in "llm.allowed_hosts". Its key is
    # the secret "voice.online.api_key". What is spoken leaves this computer then.
    "speech_online": {"enabled": False, "base_url": "", "stt_model": "whisper-1", "tts_model": "tts-1", "voice_en": "alloy", "voice_ar": "alloy", "timeout_seconds": 120},
    # AAI Commander: the voice of its answers (empty: the first voice of the language) and whether it reads them out.
    # think_seconds: after this time without an answer of the language model fixed rules read the message.
    "commander": {"voice_en": "", "voice_ar": "", "rate": 1.0, "speak_replies": True, "think_seconds": 90},
    # Help and Learning Centre: the folder for manuals and videos of your organisation (relative: in AAI's home folder).
    "library": {"folder": "library", "download": True},
    # Offline spoken replies: Piper voice files (<voice>.onnx + .onnx.json) copied into models_dir. "voices" maps a
    # voice id to "male"/"female" when the name is not a well-known Piper voice.
    "tts": {"enabled": True, "models_dir": "models/piper", "voices": {}},
    # AI stand-ups and blockers: unresolved blockers escalate to project managers, then administrators.
    "standup": {"escalation_hours": [24, 72]},
    # Reports: organisation name and logo (PNG/JPEG/SVG file under the AAI home) printed on every report.
    # Enterprise sign-in. Passwords/secrets go to the Windows Credential Manager ("aai secret-set auth.ldap.bind_password").
    "auth": {
        "ldap": {"enabled": False, "server_url": "", "use_starttls": False, "allow_plain": False, "ca_bundle": "",
                 "bind_dn": "", "user_search_base": "", "user_filter": "(sAMAccountName={username})",
                 "group_roles": {}, "group_projects": {}},
        "oidc": {"enabled": False, "label": "Single sign-on", "issuer": "", "client_id": "", "redirect_uri": "",
                 "scope": "openid profile email", "groups_claim": "groups", "username_claim": "preferred_username",
                 "ca_bundle": "", "group_roles": {}, "group_projects": {}},
    },
    # Organisation look for designed applications (UI/UX agent): colours as #rrggbb, font names, logo path.
    "design": {"organization": "", "primary_color": "", "secondary_color": "", "accent_color": "", "font": "",
               "logo": "", "style_notes": ""},
    "reports": {"organization": "", "logo": "", "footer": "Generated by AAI Software Development from recorded data.",
                "folder": "reports", "keep_days": 365},
}


def type_errors(data: dict[str, Any], defaults: dict[str, Any] | None = None, path: str = "") -> list[str]:
    """Values whose type differs from the default's: such a file is saved without an error and stops AAI later."""
    out: list[str] = []
    for key, ref in (DEFAULTS if defaults is None else defaults).items():
        if key not in data or ref is None or data[key] is None:
            continue
        value, name = data[key], f"{path}{key}"
        number = isinstance(ref, (int, float)) and not isinstance(ref, bool)
        if number:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                out.append(f"{name} must be a number")
            elif value < 0:
                out.append(f"{name} must not be negative")
        elif not isinstance(value, type(ref)):
            kind = {bool: "true or false", str: "text", list: "a list", dict: "a group of settings"}[type(ref)]
            out.append(f"{name} must be {kind}")
        elif isinstance(ref, dict) and ref:
            out += type_errors(value, ref, name + ".")
    return out


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def find_secret_keys(data: Any, path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(data, dict):
        for k, v in data.items():
            p = f"{path}.{k}" if path else str(k)
            if isinstance(k, str) and _SECRET_KEY.search(k) and v not in (None, ""):
                found.append(p)
            found.extend(find_secret_keys(v, p))
    elif isinstance(data, list):
        for i, v in enumerate(data):
            found.extend(find_secret_keys(v, f"{path}[{i}]"))
    return found


@dataclass
class Settings:
    home: Path
    data: dict[str, Any]

    @property
    def config_path(self) -> Path:
        return self.home / "config" / "aai.json"

    def path(self, key: str) -> Path:
        p = Path(self.data["storage"][key])
        return p if p.is_absolute() else self.home / p

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def validate(self) -> list[str]:
        errors = [f"Secret-like key not allowed in config: {k}" for k in find_secret_keys(self.data)]
        if self.data.get("deployment_mode") not in ("local_pc", "enterprise_server"):
            errors.append("deployment_mode must be local_pc or enterprise_server")
        model_ids = {m["id"] for m in self.data["llm"]["models"]}
        endpoint_ids = {e["id"] for e in self.data["llm"]["endpoints"]}
        for m in self.data["llm"]["models"]:
            if m.get("endpoint") not in endpoint_ids:
                errors.append(f"Model {m['id']} references unknown endpoint {m.get('endpoint')}")
        for p in self.data["llm"].get("managed", []):
            if p.get("endpoint") not in endpoint_ids:
                errors.append(f"Managed process {p.get('id')} references unknown endpoint {p.get('endpoint')}")
        for purpose, chain in self.data["llm"]["routes"].items():
            for mid in chain:
                if mid not in model_ids:
                    errors.append(f"Route {purpose} references unknown model {mid}")
        for tier, chain in (self.data["llm"].get("tiers") or {}).items():
            errors += [f"Tier {tier} references unknown model {mid}" for mid in chain or [] if mid not in model_ids]
        return errors

    def update(self, patch: dict[str, Any], *, replace: tuple[str, ...] = ()) -> None:
        """Merge ``patch`` into the settings; top-level keys listed in ``replace`` are replaced whole."""
        with _CHANGING:
            merged = deep_merge(self.data, {k: v for k, v in patch.items() if k not in replace})
            for k in replace:
                if k in patch:
                    merged[k] = copy.deepcopy(patch[k])
            candidate = Settings(self.home, merged)
            errors = type_errors({k: merged[k] for k in patch if k in merged})
            errors = errors or candidate.validate()
            if errors:
                raise ValueError("; ".join(errors))
            candidate.save()  # first the file: what could not be saved does not count
            self.data = candidate.data

    def save(self) -> None:
        write_whole(self.config_path, json.dumps(self.data, indent=2))


def default_home() -> Path:
    env = os.environ.get("AAI_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return Path.cwd() / "aai_home"


def load_settings(home: Path | None = None) -> Settings:
    home = (home or default_home()).resolve()
    cfg = home / "config" / "aai.json"
    data = copy.deepcopy(DEFAULTS)
    if cfg.exists():
        user = json.loads(cfg.read_text(encoding="utf-8"))
        data = deep_merge(DEFAULTS, user)
        if "llm" in user:  # model registry is replaced as a whole so removed models/routes stay removed
            data["llm"] = deep_merge({k: v for k, v in DEFAULTS["llm"].items()
                                      if k not in ("endpoints", "models", "routes")}, user["llm"])
    settings = Settings(home, data)
    errors = settings.validate()
    if errors:
        raise ValueError("Invalid configuration: " + "; ".join(errors))
    return settings
