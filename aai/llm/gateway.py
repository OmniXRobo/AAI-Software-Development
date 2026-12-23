"""Universal LLM Gateway (spec sections 14-15).

Agents ask for a *purpose* (``"default"``, ``"code_review"``, an agent id ...), never a model.
The gateway resolves the purpose to an ordered chain of registered models (route), then for
each model: checks capabilities, waits for a slot on the model's endpoint (per-endpoint
concurrency = GPU queue), calls the adapter with retries and backoff, records usage, and falls
back to the next model on failure.

Changing from Qwen to GLM or DeepSeek is a route/model configuration change only.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Iterator
from urllib.parse import urlparse

import httpx

from ..storage.db import Database, now_iso
from .adapters import ADAPTERS, Adapter
from .types import ChatRequest, ChatResponse, LLMError, estimate_tokens

_sleep: Callable[[float], None] = time.sleep  # tests replace it


class Gateway:
    def __init__(self, llm_config: dict[str, Any], db: Database | None = None, *,
                 transports: dict[str, httpx.BaseTransport] | None = None,
                 adapters: dict[str, Adapter] | None = None,
                 secrets: Callable[[str], str | None] | None = None) -> None:
        self.db = db
        self._transports = transports or {}
        self._injected = adapters or {}
        self._secrets = secrets or (lambda _name: None)
        self._lock = threading.Lock()
        self._queue_lock = threading.Lock()
        self._inflight: dict[str, int] = {}
        self._waiting: dict[str, int] = {}
        self._baseline_id = 0
        self._baseline_ts = None
        if db is not None:
            db.execute("CREATE TABLE IF NOT EXISTS llm_usage_patch_versions (usage_id BIGINT PRIMARY KEY,"
                       " patch_version TEXT NOT NULL)")
            marker = db.one("SELECT value, updated_at FROM system_state WHERE key=?", ("llm_usage_v1.0.8",))
            if marker is None:
                last = db.one("SELECT COALESCE(MAX(id),0) AS n FROM llm_usage")
                db.execute("INSERT INTO system_state(key,value,updated_at) VALUES (?,?,?) ON CONFLICT(key) DO NOTHING",
                           ("llm_usage_v1.0.8", str(last["n"]), now_iso()))
                marker = db.one("SELECT value, updated_at FROM system_state WHERE key=?", ("llm_usage_v1.0.8",))
            self._baseline_id, self._baseline_ts = int(marker["value"]), marker["updated_at"]
        self.reload(llm_config)

    # --- configuration ---------------------------------------------------
    def reload(self, llm_config: dict[str, Any]) -> None:
        with self._lock:
            self.config = llm_config
            self.endpoints = {e["id"]: e for e in llm_config["endpoints"]}
            self.models = {m["id"]: m for m in llm_config["models"]}
            self.routes: dict[str, list[str]] = dict(llm_config.get("routes", {}))
            self.retries = int(llm_config.get("retries", 2))
            allowed = set(llm_config.get("allowed_hosts", []))
            self._adapters: dict[str, Adapter] = {}
            self._slots: dict[str, threading.BoundedSemaphore] = {}
            self._capacity: dict[str, int] = {}
            for eid, ep in self.endpoints.items():
                cap = self._effective_capacity(ep)
                self._capacity[eid] = cap
                self._slots[eid] = threading.BoundedSemaphore(cap)
                if eid in self._injected:
                    self._adapters[eid] = self._injected[eid]
                    continue
                host = urlparse(ep["base_url"]).hostname or ""
                if host not in allowed:
                    # Offline guarantee: an endpoint outside the approved host list is never called.
                    continue
                cls = ADAPTERS.get(ep.get("kind", ""))
                if cls is None or not ep.get("enabled", True):
                    continue
                ep = dict(ep)
                key = self._secrets(f"llm.{eid}.api_key")
                if key:
                    ep["_api_key"] = key
                self._adapters[eid] = cls(ep, transport=self._transports.get(eid))

    @staticmethod
    def _effective_capacity(ep: dict[str, Any]) -> int:
        """Never exceed administrator ceiling. Conserve local RAM/CPU on smaller PCs."""
        import os
        from .procinfo import memory, gpu_memory
        cap = max(1, int(ep.get("max_concurrency", 1)))
        host = urlparse(ep["base_url"]).hostname
        if host not in ("localhost", "127.0.0.1", "::1") or cap == 1:
            return cap
        try:
            ram = memory()
            total, used = ram.get("total_mb"), ram.get("used_mb")
            if (os.cpu_count() or 1) < 4 or (total is not None and total <= 20480) or (
                    total is not None and used is not None and total-used < 4096):
                return 1
            gpu = gpu_memory()
            vr, vu = gpu.get("total_mb"), gpu.get("used_mb")
            if vr is not None and vu is not None and vr-vu < 4096:
                return 1
        except Exception:
            return 1
        return cap

    def blocked_endpoints(self) -> list[str]:
        return [eid for eid in self.endpoints if eid not in self._adapters]

    def chain(self, purpose: str) -> list[str]:
        return self.routes.get(purpose) or self.routes.get("default", [])

    def tier_chain(self, purpose: str, tier: str) -> list[str] | None:
        """The models for a task of this size (see ``tiers``), with the normal route behind them; None: use the route."""
        named = [m for m in (self.config.get("tiers") or {}).get(tier) or [] if m in self.models]
        if not named or (purpose != "default" and self.routes.get(purpose)):
            return None
        return list(dict.fromkeys([*named, *self.chain(purpose)]))

    def model_for(self, purpose: str) -> dict[str, Any] | None:
        chain = self.chain(purpose)
        return self.models.get(chain[0]) if chain else None

    def compatibility_warnings(self, purpose: str, required: list[str]) -> list[str]:
        warnings = []
        for mid in self.chain(purpose):
            caps = set(self.models.get(mid, {}).get("capabilities", []))
            missing = [c for c in required if c not in caps]
            if missing:
                warnings.append(f"Model {mid} lacks capabilities {missing} needed for {purpose}")
        return warnings

    # --- calls -------------------------------------------------------------
    def chat(self, purpose: str, req: ChatRequest, *, required: list[str] | None = None,
             slot_timeout: float = 900.0, models: list[str] | None = None,
             retries: int | None = None) -> ChatResponse:
        """``models`` overrides the route (benchmarks call one model directly); ``retries`` overrides the setting."""
        errors: list[str] = []
        chain = list(dict.fromkeys(models or self.chain(purpose)))
        max_retries = self.retries if retries is None else retries  # the administrator's setting is honoured
        if not chain:
            raise LLMError(f"No model route configured for '{purpose}'", retryable=False)
        for mid in chain:
            model = self.models.get(mid)
            if not model:
                errors.append(f"{mid}: not registered")
                continue
            caps = set(model.get("capabilities", []))
            if required and not set(required) <= caps:
                errors.append(f"{mid}: missing capabilities {sorted(set(required) - caps)}")
                continue
            adapter = self._adapters.get(model["endpoint"])
            if adapter is None:
                errors.append(f"{mid}: endpoint {model['endpoint']} not available or not in allowed hosts")
                continue
            slot = self._slots[model["endpoint"]]
            if not self._enter(model["endpoint"], slot, slot_timeout):
                errors.append(f"{mid}: endpoint queue timeout")
                continue
            try:
                for attempt in range(max_retries + 1):
                    started = time.monotonic()
                    try:
                        resp = adapter.chat(model, req)
                        resp.model_id, resp.endpoint_id = mid, model["endpoint"]
                        resp.served_model = str((resp.raw or {}).get("model") or "")
                        if not resp.prompt_tokens:
                            resp.prompt_tokens = sum(estimate_tokens(m.content) for m in req.messages)
                        if not resp.completion_tokens:
                            resp.completion_tokens = estimate_tokens(resp.content)
                        note = None
                        if resp.served_model and resp.served_model != model["model"]:
                            # Recorded so that LLM verification shows the model that really answered.
                            note = f"served by '{resp.served_model}', configured '{model['model']}'"
                        self._usage(mid, model["endpoint"], purpose, resp, note)
                        return resp
                    except LLMError as e:
                        self._usage(mid, model["endpoint"], purpose, None, str(e),
                                    failure_ms=int((time.monotonic()-started)*1000))
                        errors.append(f"{mid} attempt {attempt + 1}: {e}")
                        if not e.retryable:
                            break
                        if attempt < max_retries:
                            _sleep(min(2 ** attempt, 30))
            finally:
                self._leave(model["endpoint"], slot)
        raise LLMError("All models failed for '" + purpose + "': " + " | ".join(errors))

    def stream(self, purpose: str, req: ChatRequest) -> Iterator[str]:
        model = self.model_for(purpose)
        if not model or model["endpoint"] not in self._adapters:
            raise LLMError(f"No available model for '{purpose}'", retryable=False)
        slot = self._slots[model["endpoint"]]
        self._enter(model["endpoint"], slot, None)
        try:
            yield from self._adapters[model["endpoint"]].stream_chat(model, req)
        finally:
            self._leave(model["endpoint"], slot)

    # --- queue (one slot per allowed concurrent request on an endpoint) -----------------------------
    def _enter(self, eid: str, slot: threading.BoundedSemaphore, timeout: float | None) -> bool:
        with self._queue_lock:
            self._waiting[eid] = self._waiting.get(eid, 0) + 1
        ok = slot.acquire(timeout=timeout) if timeout is not None else slot.acquire()
        with self._queue_lock:
            self._waiting[eid] -= 1
            if ok:
                self._inflight[eid] = self._inflight.get(eid, 0) + 1
        return ok

    def _leave(self, eid: str, slot: threading.BoundedSemaphore) -> None:
        with self._queue_lock:
            self._inflight[eid] = max(0, self._inflight.get(eid, 0) - 1)
        slot.release()

    def queue_status(self) -> dict[str, dict[str, int]]:
        with self._queue_lock:
            return {eid: {"in_flight": self._inflight.get(eid, 0), "waiting": self._waiting.get(eid, 0),
                          "max_concurrency": self._capacity.get(eid, 1),
                          "configured_max_concurrency": int(ep.get("max_concurrency", 1))}
                    for eid, ep in self.endpoints.items()}

    def embed(self, texts: list[str], purpose: str = "embeddings") -> tuple[str, list[list[float]]]:
        for mid in self.chain(purpose):
            model = self.models.get(mid)
            if not model or "embeddings" not in model.get("capabilities", []):
                continue
            adapter = self._adapters.get(model["endpoint"])
            if adapter is None:
                continue
            with self._slots[model["endpoint"]]:
                return mid, adapter.embed(model, texts)
        raise LLMError("No embeddings model available", retryable=False)

    def health(self) -> list[dict[str, Any]]:
        out = []
        for eid, ep in self.endpoints.items():
            item: dict[str, Any] = {"endpoint": eid, "kind": ep.get("kind"), "base_url": ep["base_url"]}
            adapter = self._adapters.get(eid)
            if adapter is None:
                item.update(ok=False, error="disabled or host not in allowed_hosts")
            else:
                t0 = time.monotonic()
                try:
                    item.update(ok=True, models=adapter.list_models(),
                                latency_ms=int((time.monotonic() - t0) * 1000))
                except LLMError as e:
                    item.update(ok=False, error=str(e))
            registered = [m["id"] for m in self.models.values() if m["endpoint"] == eid]
            item["registered_models"] = registered
            if item.get("ok"):
                served = set(item.get("models", []))
                item["missing_models"] = [self.models[m]["model"] for m in registered
                                          if self.models[m]["model"] not in served]
            out.append(item)
        return out

    def _usage(self, mid: str, eid: str, purpose: str, resp: ChatResponse | None, error: str | None, *, failure_ms: int = 0) -> None:
        if self.db is None:
            return
        cur = self.db.execute("INSERT INTO llm_usage (ts, model_id, endpoint_id, purpose, prompt_tokens, completion_tokens,"
                        " latency_ms, ok, error) VALUES (?,?,?,?,?,?,?,?,?)",
                        (now_iso(), mid, eid, purpose, resp.prompt_tokens if resp else 0,
                         resp.completion_tokens if resp else 0, resp.latency_ms if resp else failure_ms,
                         int(resp is not None), error))
        if cur.lastrowid is not None:
            self.db.execute("INSERT INTO llm_usage_patch_versions(usage_id,patch_version) VALUES (?,?)"
                            " ON CONFLICT(usage_id) DO NOTHING", (cur.lastrowid, "1.0.8"))

    def usage_summary(self, period: str = "all") -> list[dict[str, Any]]:
        if self.db is None:
            return []
        where, params = ("", ())
        if period == "current":
            where, params = (" WHERE id IN (SELECT usage_id FROM llm_usage_patch_versions WHERE patch_version=?)",
                             ("1.0.8",))
        elif period == "historical":
            where, params = (" WHERE id NOT IN (SELECT usage_id FROM llm_usage_patch_versions WHERE patch_version=?)",
                             ("1.0.8",))
        return self.db.query("SELECT model_id, purpose, COUNT(*) AS calls, SUM(ok) AS ok_calls,"
                             " COUNT(*)-SUM(ok) AS failed_calls,"
                             " SUM(prompt_tokens) AS prompt_tokens, SUM(completion_tokens) AS completion_tokens,"
                             " CAST(AVG(CASE WHEN ok=1 THEN latency_ms END) AS INTEGER) AS avg_latency_ms"
                             " FROM llm_usage" + where + " GROUP BY model_id, purpose ORDER BY calls DESC", params)

    def performance_window(self) -> dict[str, Any]:
        return {"version": "1.0.8", "started_at": self._baseline_ts,
                "current": self.usage_summary("current"), "historical": self.usage_summary("historical"),
                "queues": self.queue_status()}
