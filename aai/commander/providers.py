"""The services behind AAI Commander, for the administrator: language model, speech recognition, spoken answers. All of it is the
provider management that AAI already has; here it is seen and set in one place. Keys go to the secret store and never come back."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from ..voice.online import SECRET
from .store import CommanderError

LOCAL = ("127.0.0.1", "localhost", "::1")


def state(f: Any) -> dict[str, Any]:
    g, cfg = f.gateway, f.settings.data["llm"]
    health = {h["endpoint"]: h for h in g.health()}
    endpoints = [{"id": eid, "kind": ep.get("kind"), "host": urlsplit(str(ep.get("base_url") or "")).hostname, "local": urlsplit(str(ep.get("base_url") or "")).hostname in LOCAL,
                  "connected": bool(health.get(eid, {}).get("ok")), "error": str(health.get(eid, {}).get("error") or "")[:300], "approved": eid not in g.blocked_endpoints(),
                  "models": [m for m, x in g.models.items() if x.get("endpoint") == eid and "embeddings" not in x.get("capabilities", [])]} for eid, ep in g.endpoints.items()]
    online = f.voice_hub.online
    used = {r["action"]: r["n"] for r in f.db.query("SELECT action, COUNT(*) AS n FROM audit WHERE action IN ('voice.online.transcribe','voice.online.speak','voice.transcribe') GROUP BY action")}
    speech = f.settings.get("speech_online", {})
    return {
        "llm": {"endpoints": endpoints, "route": cfg.get("routes", {}).get("commander") or [], "chain": g.chain("commander"), "ready": any(e["connected"] for e in endpoints),
                "usage": [u for u in g.usage_summary() if u["purpose"] == "commander"]},
        "stt": {"engines": f.voice_hub.stt_status(fresh=True), "ready": bool(f.voice_hub.stt_available()), "models_dir": str(f.voice.models_dir) if hasattr(f.voice, "models_dir") else "",
                "model": f.settings.get("voice.model"), "language": f.settings.get("voice.language"), "failures": f.voice_hub.failures[-5:]},
        "tts": {**f.voice_hub.tts_status(), "settings": f.settings.get("commander", {})},
        "online": {**{k: speech.get(k) for k in ("enabled", "base_url", "stt_model", "tts_model", "voice_en", "voice_ar")}, "key_set": bool(f.secrets.get(SECRET)),
                   "ready": online.ready(), "reason": online.problem() or "ready", "approved_hosts": f.settings.get("llm.allowed_hosts", [])},
        "usage": {"recordings": used.get("voice.transcribe", 0), "online_recordings": used.get("voice.online.transcribe", 0), "online_answers": used.get("voice.online.speak", 0)},
        "errors": f.commander.errors[-5:],
    }


def change(f: Any, data: dict[str, Any], *, actor: str) -> dict[str, Any]:
    """Only what the page shows. An online service needs its host approved by the administrator in the same step."""
    patch: dict[str, Any] = {}
    if "route" in data:
        route = [str(m) for m in data["route"] or []]
        unknown = [m for m in route if m not in f.gateway.models]
        if unknown:
            raise CommanderError(f"Unknown model: {', '.join(unknown)}")
        patch["llm"] = {"routes": {"commander": route}}
    if "online" in data:
        o = {k: data["online"][k] for k in ("enabled", "base_url", "stt_model", "tts_model", "voice_en", "voice_ar") if k in data["online"]}
        if o.get("base_url"):
            url = urlsplit(str(o["base_url"]))
            if url.scheme not in ("https", "http") or not url.hostname or (url.scheme == "http" and url.hostname not in LOCAL) or url.username or url.password:
                raise CommanderError("The address must start with https:// (or be on this computer) and holds no password.")
            if data["online"].get("approve_host"):
                hosts = list(f.settings.get("llm.allowed_hosts", []))
                if url.hostname not in hosts:
                    patch.setdefault("llm", {})["allowed_hosts"] = [*hosts, url.hostname]
        patch["speech_online"] = o
        if data["online"].get("api_key"):
            f.secrets.set(SECRET, str(data["online"]["api_key"]).strip())
        elif data["online"].get("forget_key"):
            f.secrets.delete(SECRET)
    if "speech" in data:
        patch["commander"] = {k: data["speech"][k] for k in ("voice_en", "voice_ar", "rate", "speak_replies") if k in data["speech"]}
        if not 0.5 <= float(patch["commander"].get("rate", 1.0)) <= 2.0:
            raise CommanderError("The speed is between 0.5 and 2.")
    if "recognition" in data:
        patch["voice"] = {k: data["recognition"][k] for k in ("model", "language") if k in data["recognition"]}
        if patch["voice"].get("language", "auto") not in ("auto", "en", "ar"):
            raise CommanderError("The language is auto, en or ar.")
    if patch:
        f.settings.update(patch)
        if "llm" in patch:
            f.reload_llm()
        if "voice" in patch:
            f.voice_orch.cfg = f.voice_hub.cfg = f.settings.data["voice"]
            for e in f.voice_hub.stt.values():
                if hasattr(e, "cfg"):
                    e.cfg = f.settings.data["voice"]
    f.voice_hub._status_cache = None
    f.audit.record(actor=actor, action="commander.providers", details={"changed": sorted(data), "key": bool((data.get("online") or {}).get("api_key"))})
    return state(f)


def test(f: Any, what: str) -> dict[str, Any]:
    """Really uses the service once, so that "connected" is a fact."""
    import time

    import numpy as np

    from ..llm.types import ChatMessage, ChatRequest
    start = time.perf_counter()
    try:
        if what == "llm":
            r = f.gateway.chat("commander", ChatRequest([ChatMessage("user", "Answer with the word OK.")], max_tokens=10), slot_timeout=30, retries=0)
            text = f"{r.model_id}: {(r.content or '').strip()[:80]}"
        elif what == "tts":
            audio, v = f.voice_hub.synthesize("AAI Commander is ready.", language="en", voice_id=f.settings.get("commander.voice_en") or None)
            text = f"{v['id']}: {len(audio)} bytes"
        elif what == "stt":
            r = f.voice_hub.transcribe(np.zeros(16000, dtype=np.float32), language="en")
            text = f"{r.engine} {r.model}"
        else:
            raise CommanderError("There is no such service.")
        return {"ok": True, "text": text, "ms": round(1000 * (time.perf_counter() - start))}
    except CommanderError:
        raise
    except Exception as e:
        return {"ok": False, "text": str(e)[:500], "ms": round(1000 * (time.perf_counter() - start))}
