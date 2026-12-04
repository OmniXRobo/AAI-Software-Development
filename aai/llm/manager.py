"""Local LLM Manager: inference engines, models, locally managed model processes, routing and monitoring.

Two kinds of endpoint are kept apart:

* **Locally managed**: a model server process (llama.cpp ``llama-server`` or ``ollama serve``) that AAI started on
  this PC. AAI can start, stop and restart it. The endpoint carries ``managed_by`` = the process id.
* **Shared / remote**: any other endpoint (an enterprise inference server, an Ollama that someone else runs).
  AAI only calls and monitors it; it never starts or stops it.

A process is only ever stopped when AAI started it and the operating system still reports the same process (pid
and start time), so a recycled pid can never make AAI stop someone else's program. Processes run without a shell,
bind to 127.0.0.1 and write their output to ``<home>/logs/llm-<id>.log``.
"""

from __future__ import annotations

import copy
import hashlib
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from ..storage.db import Database, dumps, loads, now_iso
from . import procinfo
from .gguf import GGUFError, read_metadata

ENGINES = {
    # id: (display name, executable names, endpoint kind, can AAI start it here)
    "llama_server": ("llama.cpp server", ["llama-server"], "openai_compatible"),
    "ollama": ("Ollama", ["ollama"], "ollama"),
    "vllm": ("vLLM", ["vllm"], "openai_compatible"),
}
ID_RX = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,62}$")
MODEL_NAME_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,120}$")


class ManagerError(ValueError):
    pass


def _exe_candidates(engine: str) -> list[Path]:
    names = ENGINES[engine][1]
    out = []
    for n in names:
        p = shutil.which(n)
        if p:
            out.append(Path(p))
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA", "")
        if engine == "ollama" and local:
            out.append(Path(local) / "Programs" / "Ollama" / "ollama.exe")
    return out


def _version(exe: Path, engine: str) -> str | None:
    try:
        p = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=20, check=False,
                           stdin=subprocess.DEVNULL, errors="replace",
                           creationflags=0x08000000 if os.name == "nt" else 0)
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = (p.stdout or "") + (p.stderr or "")
    m = re.search(r"version[:\s]+(?:is\s+)?([\w.+-]+)", out, re.IGNORECASE) or re.search(r"(\d+\.\d+(?:\.\d+)?)", out)
    return m.group(1) if m else None


class LLMManager:
    def __init__(self, *, settings: Any, db: Database, gateway: Any, home: Path, audit: Any, reload: Any) -> None:
        self.settings, self.db, self.gateway, self.home, self.audit, self._reload = (settings, db, gateway,
                                                                                    Path(home), audit, reload)
        self._procs: dict[str, subprocess.Popen] = {}
        self._lock = threading.RLock()

    # --- configuration helpers ------------------------------------------------------------------
    @property
    def cfg(self) -> dict[str, Any]:
        return self.settings.data["llm"]

    def _save(self, llm: dict[str, Any], *, actor: str, action: str, details: dict[str, Any]) -> None:
        self.settings.update({"llm": llm}, replace=("llm",))
        self._reload()
        self.audit.record(actor=actor, action=action, details=details)

    def models_dir(self) -> Path:
        return self.home / "models" / "gguf"

    def model_dirs(self) -> list[Path]:
        dirs = [self.models_dir()] + [Path(d) for d in self.cfg.get("model_dirs", [])]
        return [d for i, d in enumerate(dirs) if d not in dirs[:i]]

    # --- engines and models -----------------------------------------------------------------------
    def engines(self) -> list[dict[str, Any]]:
        paths = self.cfg.get("engine_paths", {})
        out = []
        for eid, (name, _names, kind) in ENGINES.items():
            cands = ([Path(paths[eid])] if paths.get(eid) else []) + _exe_candidates(eid)
            exe = next((c for c in cands if c.is_file()), None)
            item = {"id": eid, "name": name, "endpoint_kind": kind, "installed": bool(exe),
                    "path": str(exe) if exe else None, "version": _version(exe, eid) if exe else None,
                    "can_manage": eid in ("llama_server", "ollama")}
            if eid == "vllm" and os.name == "nt":
                item["note"] = "vLLM does not run natively on Windows; register a vLLM server as a remote endpoint."
            out.append(item)
        return out

    def _ollama_models(self, ep: dict[str, Any]) -> list[dict[str, Any]]:
        host = urlparse(ep["base_url"]).hostname or ""
        if host not in set(self.cfg.get("allowed_hosts", [])):
            raise ManagerError("host not in allowed_hosts")
        r = httpx.get(ep["base_url"].rstrip("/") + "/api/tags", timeout=5, trust_env=False)
        r.raise_for_status()
        out = []
        for m in r.json().get("models", []):
            d = m.get("details") or {}
            out.append({"name": m.get("name"), "size_mb": int(m.get("size", 0)) // 2**20, "family": d.get("family"),
                        "parameter_size": d.get("parameter_size"), "quantization": d.get("quantization_level"),
                        "format": d.get("format"), "modified": m.get("modified_at")})
        return out

    def discover(self) -> dict[str, Any]:
        served: list[dict[str, Any]] = []
        for ep in self.cfg["endpoints"]:
            item: dict[str, Any] = {"endpoint": ep["id"], "kind": ep.get("kind"), "models": [], "error": None}
            try:
                if ep.get("kind") == "ollama":
                    item["models"] = self._ollama_models(ep)
                else:
                    health = {h["endpoint"]: h for h in self.gateway.health()}.get(ep["id"], {})
                    if health.get("ok"):
                        item["models"] = [{"name": n} for n in health.get("models", [])]
                    else:
                        item["error"] = health.get("error", "not reachable")
            except (httpx.HTTPError, ValueError) as e:
                item["error"] = f"{type(e).__name__}: {e}"[:300]
            served.append(item)
        files = []
        for d in self.model_dirs():
            if not d.is_dir():
                continue
            for p in sorted(d.glob("*.gguf")):
                try:
                    files.append(read_metadata(p))
                except (GGUFError, OSError) as e:
                    files.append({"file": p.name, "path": str(p), "error": str(e)})
        return {"served": served, "files": files, "registered": self.cfg["models"],
                "model_dirs": [str(d) for d in self.model_dirs()]}

    def register_model(self, data: dict[str, Any], *, actor: str) -> dict[str, Any]:
        mid, ep, name = str(data.get("id", "")), str(data.get("endpoint", "")), str(data.get("model", ""))
        if not ID_RX.match(mid):
            raise ManagerError("Model id: lower-case letters, digits, '.', '_' or '-'")
        if ep not in {e["id"] for e in self.cfg["endpoints"]}:
            raise ManagerError(f"Unknown endpoint {ep}")
        if not MODEL_NAME_RX.match(name):
            raise ManagerError("Model name as the engine knows it, e.g. qwen2.5-coder:14b")
        caps = [c for c in data.get("capabilities", ["chat", "code", "json"]) if c in
                ("chat", "code", "json", "tools", "embeddings", "vision")]
        entry = {"id": mid, "endpoint": ep, "model": name, "context_window": int(data.get("context_window") or 8192),
                 "capabilities": caps or ["chat"], "native_tools": bool(data.get("native_tools"))}
        llm = copy.deepcopy(self.cfg)
        llm["models"] = [m for m in llm["models"] if m["id"] != mid] + [entry]
        self._save(llm, actor=actor, action="llm.model.register", details=entry)
        return entry

    def remove_model(self, mid: str, *, actor: str) -> None:
        llm = copy.deepcopy(self.cfg)
        in_routes = [p for p, chain in llm["routes"].items() if mid in chain]
        if in_routes:
            raise ManagerError(f"Model {mid} is used by routes {in_routes}; change those first")
        llm["models"] = [m for m in llm["models"] if m["id"] != mid]
        self._save(llm, actor=actor, action="llm.model.remove", details={"id": mid})

    def import_model(self, source: str, *, name: str, sha256: str = "", actor: str,
                     ollama_create: bool = False) -> dict[str, Any]:
        """Copy an approved GGUF file into the model folder, verifying its SHA-256, and optionally create an Ollama
        model from it. The source is a path on this PC (for example the approved offline model share)."""
        src = Path(source)
        if not src.is_file() or src.suffix.lower() != ".gguf":
            raise ManagerError("Choose an existing .gguf file")
        if not ID_RX.match(name.lower()):
            raise ManagerError("Name: letters, digits, '.', '_' or '-'")
        read_metadata(src)  # refuses files that are not GGUF
        h = hashlib.sha256()
        with src.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 22), b""):
                h.update(chunk)
        digest = h.hexdigest()
        if sha256 and digest != sha256.strip().lower():
            raise ManagerError(f"SHA-256 does not match the approved value (file has {digest})")
        dest = self.models_dir() / f"{name.lower()}.gguf"
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.resolve() != dest.resolve():
            tmp = dest.with_suffix(".part")
            shutil.copyfile(src, tmp)
            os.replace(tmp, dest)
        meta = read_metadata(dest)
        result: dict[str, Any] = {"path": str(dest), "sha256": digest, "verified": bool(sha256), "metadata": meta}
        if ollama_create:
            exe = next((e["path"] for e in self.engines() if e["id"] == "ollama" and e["installed"]), None)
            if not exe:
                raise ManagerError("Ollama is not installed on this PC")
            mf = dest.with_suffix(".Modelfile")
            mf.write_text(f"FROM {dest}\n", encoding="utf-8")
            p = subprocess.run([exe, "create", name.lower(), "-f", str(mf)], capture_output=True, text=True,
                               timeout=3600, check=False, stdin=subprocess.DEVNULL, errors="replace")
            result["ollama"] = {"ok": p.returncode == 0, "output": ((p.stdout or "") + (p.stderr or ""))[-2000:]}
        self.db.execute("INSERT INTO llm_imports (name, path, sha256, verified, size_mb, imported_by, imported_at)"
                        " VALUES (?,?,?,?,?,?,?)", (name.lower(), str(dest), digest, int(bool(sha256)),
                                                    meta["size_mb"], actor, now_iso()))
        self.audit.record(actor=actor, action="llm.model.import", details={k: v for k, v in result.items()
                                                                           if k != "metadata"})
        return result

    # --- routing (per-agent models and fallbacks) ---------------------------------------------------
    def set_routes(self, routes: dict[str, list[str]], *, actor: str) -> dict[str, list[str]]:
        known = {m["id"] for m in self.cfg["models"]}
        clean: dict[str, list[str]] = {}
        for purpose, chain in routes.items():
            if not re.match(r"^[a-z0-9_.-]{1,64}$", purpose):
                raise ManagerError(f"Bad purpose {purpose!r}")
            chain = [m for m in chain if m]
            unknown = [m for m in chain if m not in known]
            if unknown:
                raise ManagerError(f"Unknown models {unknown} for {purpose}")
            if chain:
                clean[purpose] = list(dict.fromkeys(chain))
        if not clean.get("default"):
            raise ManagerError("A default model is required")
        llm = copy.deepcopy(self.cfg)
        before = llm["routes"]
        llm["routes"] = clean
        self._save(llm, actor=actor, action="llm.routes", details={"before": before, "after": clean})
        return clean

    # --- locally managed processes ---------------------------------------------------------------------
    def _proc_cfg(self, pid_: str) -> dict[str, Any]:
        for p in self.cfg.get("managed", []):
            if p["id"] == pid_:
                return p
        raise ManagerError(f"No managed model process {pid_}")

    def save_process(self, data: dict[str, Any], *, actor: str) -> dict[str, Any]:
        pid_ = str(data.get("id", ""))
        engine = str(data.get("engine", ""))
        if not ID_RX.match(pid_):
            raise ManagerError("Process id: lower-case letters, digits, '.', '_' or '-'")
        if engine not in ("llama_server", "ollama"):
            raise ManagerError("AAI can manage llama.cpp server and Ollama processes")
        port = int(data.get("port") or 0)
        if not 1024 <= port <= 65535:
            raise ManagerError("Port must be between 1024 and 65535")
        exe = str(data.get("exe") or next((e["path"] for e in self.engines() if e["id"] == engine and e["path"]), ""))
        if not exe or not Path(exe).is_file():
            raise ManagerError(f"{ENGINES[engine][0]} executable not found; give its full path")
        if Path(exe).stem.lower() not in ENGINES[engine][1]:
            raise ManagerError(f"The executable must be {ENGINES[engine][1][0]}")
        entry: dict[str, Any] = {"id": pid_, "engine": engine, "exe": exe, "port": port,
                                 "endpoint": str(data.get("endpoint") or pid_), "autostart": bool(data.get("autostart"))}
        if engine == "llama_server":
            model = str(data.get("model_path", ""))
            if not Path(model).is_file():
                raise ManagerError("model_path must be an existing .gguf file")
            entry.update(model_path=model, context=int(data.get("context") or 8192),
                         threads=int(data.get("threads") or max(1, (os.cpu_count() or 2) // 2)),
                         gpu_layers=int(data.get("gpu_layers") or 0),
                         parallel=max(1, int(data.get("parallel") or 1)))
        else:
            if data.get("models_dir"):
                entry["models_dir"] = str(data["models_dir"])
        extra = data.get("extra_args") or []
        if not isinstance(extra, list) or not all(isinstance(a, str) and len(a) < 200 for a in extra):
            raise ManagerError("extra_args must be a list of strings")
        if any(a in ("--host", "--api-key-file") for a in extra):
            raise ManagerError("The host is fixed to 127.0.0.1 by AAI")
        entry["extra_args"] = extra
        llm = copy.deepcopy(self.cfg)
        llm.setdefault("managed", [])
        llm["managed"] = [p for p in llm["managed"] if p["id"] != pid_] + [entry]
        kind = ENGINES[engine][2]
        base = f"http://127.0.0.1:{port}"
        eps = {e["id"]: e for e in llm["endpoints"]}
        ep = eps.get(entry["endpoint"])
        if ep and ep.get("managed_by") not in (None, pid_):
            raise ManagerError(f"Endpoint {ep['id']} is managed by {ep['managed_by']}")
        if ep and not ep.get("managed_by") and ep["base_url"].rstrip("/") != base:
            raise ManagerError(f"Endpoint {ep['id']} is a shared endpoint at {ep['base_url']}; choose another name")
        new_ep = {**(ep or {"max_concurrency": entry.get("parallel", 1), "timeout_seconds": 600, "enabled": True}),
                  "id": entry["endpoint"], "kind": kind, "base_url": base, "managed_by": pid_}
        llm["endpoints"] = [e for e in llm["endpoints"] if e["id"] != new_ep["id"]] + [new_ep]
        self._save(llm, actor=actor, action="llm.process.save", details=entry)
        return entry

    def delete_process(self, pid_: str, *, actor: str) -> None:
        self._proc_cfg(pid_)
        if self._running(pid_):
            raise ManagerError("Stop the process first")
        llm = copy.deepcopy(self.cfg)
        llm["managed"] = [p for p in llm.get("managed", []) if p["id"] != pid_]
        for e in llm["endpoints"]:
            if e.get("managed_by") == pid_:
                e.pop("managed_by")
        self._save(llm, actor=actor, action="llm.process.delete", details={"id": pid_})

    def argv(self, p: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
        env = {k: v for k, v in os.environ.items() if not k.upper().endswith("_PROXY")}
        if p["engine"] == "llama_server":
            argv = [p["exe"], "-m", p["model_path"], "--host", "127.0.0.1", "--port", str(p["port"]),
                    "-c", str(p["context"]), "-t", str(p["threads"]), "-ngl", str(p["gpu_layers"]),
                    "-np", str(p.get("parallel", 1)), *p.get("extra_args", [])]
        else:
            argv = [p["exe"], "serve", *p.get("extra_args", [])]
            env["OLLAMA_HOST"] = f"127.0.0.1:{p['port']}"
            if p.get("models_dir"):
                env["OLLAMA_MODELS"] = p["models_dir"]
        return argv, env

    def _row(self, pid_: str) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM llm_processes WHERE proc_id=?", (pid_,))

    def _running(self, pid_: str) -> dict[str, Any] | None:
        """The live OS process for a managed entry, only if it is the very process AAI started."""
        row = self._row(pid_)
        if not row or row["status"] != "running" or not row["pid"]:
            return None
        info = procinfo.process_info(int(row["pid"]))
        if info is None or str(info["start"]) != str(row["start_token"]):
            self.db.execute("UPDATE llm_processes SET status='exited', stopped_at=? WHERE proc_id=? AND"
                            " status='running'", (now_iso(), pid_))
            return None
        return {**row, **info}

    def _port_in_use(self, port: int) -> bool:
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            return s.connect_ex(("127.0.0.1", port)) == 0

    def start(self, pid_: str, *, actor: str, wait: float = 120.0) -> dict[str, Any]:
        with self._lock:
            p = self._proc_cfg(pid_)
            if self._running(pid_):
                return self.process_status(pid_)
            if self._port_in_use(int(p["port"])):
                raise ManagerError(f"Port {p['port']} is already used by another program; AAI did not start a"
                                   " second server and will not stop the existing one")
            argv, env = self.argv(p)
            log = self.home / "logs" / f"llm-{pid_}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            flags = (subprocess.CREATE_NEW_PROCESS_GROUP | 0x08000000) if os.name == "nt" else 0
            with open(log, "ab") as out:
                out.write(f"\n--- {now_iso()} start by {actor}: {' '.join(argv)}\n".encode())
                proc = subprocess.Popen(argv, stdout=out, stderr=out, stdin=subprocess.DEVNULL, env=env,
                                        creationflags=flags, start_new_session=os.name != "nt",
                                        cwd=str(Path(p["exe"]).parent))
            self._procs[pid_] = proc
            info = procinfo.process_info(proc.pid) or {}
            self.db.execute("INSERT INTO llm_processes (proc_id, pid, start_token, started_at, started_by, argv,"
                            " log, status) VALUES (?,?,?,?,?,?,?, 'running') ON CONFLICT(proc_id) DO UPDATE SET"
                            " pid=excluded.pid, start_token=excluded.start_token, started_at=excluded.started_at,"
                            " started_by=excluded.started_by, argv=excluded.argv, log=excluded.log,"
                            " status='running', exit_code=NULL, stopped_at=NULL",
                            (pid_, proc.pid, str(info.get("start", "")), now_iso(), actor, dumps(argv), str(log)))
            self.audit.record(actor=actor, action="llm.process.start", details={"id": pid_, "pid": proc.pid,
                                                                                "argv": argv})
        deadline = time.monotonic() + wait
        url = f"http://127.0.0.1:{p['port']}" + ("/api/tags" if p["engine"] == "ollama" else "/health")
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                self.db.execute("UPDATE llm_processes SET status='exited', exit_code=?, stopped_at=? WHERE"
                                " proc_id=?", (proc.returncode, now_iso(), pid_))
                raise ManagerError(f"The model server stopped during start-up (exit code {proc.returncode}). "
                                   f"Last log lines:\n{self.log_tail(pid_, 12)}")
            try:
                if httpx.get(url, timeout=2, trust_env=False).status_code < 500:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        return self.process_status(pid_)

    def stop(self, pid_: str, *, actor: str, timeout: float = 20.0) -> dict[str, Any]:
        with self._lock:
            self._proc_cfg(pid_)
            live = self._running(pid_)
            if not live:
                return self.process_status(pid_)
            proc = self._procs.get(pid_)
            try:
                if proc is not None and proc.pid == live["pid"]:
                    proc.terminate()
                    try:
                        proc.wait(timeout)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(5)
                else:  # started before AAI restarted: same pid and start time were checked above
                    os.kill(int(live["pid"]), signal.SIGTERM)
                    end = time.monotonic() + timeout
                    while time.monotonic() < end and procinfo.process_info(int(live["pid"])):
                        time.sleep(0.3)
            except OSError:
                pass
            self.db.execute("UPDATE llm_processes SET status='stopped', stopped_at=? WHERE proc_id=?",
                            (now_iso(), pid_))
            self._procs.pop(pid_, None)
            self.audit.record(actor=actor, action="llm.process.stop", details={"id": pid_, "pid": live["pid"]})
        return self.process_status(pid_)

    def restart(self, pid_: str, *, actor: str) -> dict[str, Any]:
        self.stop(pid_, actor=actor)
        return self.start(pid_, actor=actor)

    def autostart(self) -> None:
        for p in self.cfg.get("managed", []):
            if p.get("autostart"):
                try:
                    self.start(p["id"], actor="system", wait=0)
                except (ManagerError, OSError) as e:
                    self.audit.record(actor="system", action="llm.process.autostart_failed",
                                      details={"id": p["id"], "error": str(e)[:500]}, result="failed")

    def shutdown(self) -> None:
        """Stop the model servers this AAI process started (shared servers are never touched)."""
        for pid_ in list(self._procs):
            try:
                self.stop(pid_, actor="system", timeout=10)
            except (ManagerError, OSError):
                continue

    def log_tail(self, pid_: str, lines: int = 80) -> str:
        log = self.home / "logs" / f"llm-{pid_}.log"
        if not log.is_file():
            return ""
        with log.open("rb") as f:
            f.seek(max(0, log.stat().st_size - 64000))
            return "\n".join(f.read().decode("utf-8", "replace").splitlines()[-lines:])

    def process_status(self, pid_: str) -> dict[str, Any]:
        p = self._proc_cfg(pid_)
        live = self._running(pid_)
        row = self._row(pid_) or {}
        vram = procinfo.gpu_memory_by_pid().get(int(live["pid"])) if live else None
        return {**p, "status": "running" if live else (row.get("status") or "never started"),
                "pid": live["pid"] if live else None, "rss_mb": live.get("rss_mb") if live else None,
                "vram_mb": vram, "started_at": row.get("started_at"), "started_by": row.get("started_by"),
                "exit_code": row.get("exit_code"), "argv": loads(row["argv"], []) if row.get("argv") else
                self.argv(p)[0]}

    def processes(self) -> list[dict[str, Any]]:
        return [self.process_status(p["id"]) for p in self.cfg.get("managed", [])]

    # --- monitoring ---------------------------------------------------------------------------------
    def model_stats(self, hours: int = 24) -> list[dict[str, Any]]:
        since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - hours * 3600))
        rows = self.db.query(
            "SELECT model_id, COUNT(*) AS calls, SUM(ok) AS ok_calls, SUM(CASE WHEN ok=1 THEN completion_tokens END)"
            " AS out_tokens, SUM(CASE WHEN ok=1 THEN latency_ms END) AS ok_ms, CAST(AVG(CASE WHEN ok=1 THEN"
            " latency_ms END) AS INTEGER) AS avg_latency_ms, MAX(prompt_tokens) AS max_prompt,"
            " CAST(AVG(prompt_tokens) AS INTEGER) AS avg_prompt FROM llm_usage WHERE ts >= ? GROUP BY model_id",
            (since,))
        models = {m["id"]: m for m in self.cfg["models"]}
        out = []
        for r in rows:
            ctx = (models.get(r["model_id"]) or {}).get("context_window")
            tps = round(r["out_tokens"] / (r["ok_ms"] / 1000), 1) if r["out_tokens"] and r["ok_ms"] else None
            out.append({**r, "tokens_per_s": tps, "context_window": ctx,
                        "max_context_pct": round(100 * r["max_prompt"] / ctx, 1) if ctx and r["max_prompt"] else None,
                        "avg_context_pct": round(100 * r["avg_prompt"] / ctx, 1) if ctx and r["avg_prompt"] else None,
                        "error_rate_pct": round(100 * (r["calls"] - (r["ok_calls"] or 0)) / r["calls"], 1)})
        return out

    def monitor(self) -> dict[str, Any]:
        health = self.gateway.health()
        eps = {e["id"]: e for e in self.cfg["endpoints"]}
        queues = self.gateway.queue_status()
        for h in health:
            ep = eps.get(h["endpoint"], {})
            h["managed_by"] = ep.get("managed_by")
            h["management"] = "managed locally by AAI" if ep.get("managed_by") else "shared / remote (monitor only)"
            h.update(queues.get(h["endpoint"], {}))
        return {"endpoints": health, "models": self.model_stats(), "processes": self.processes(),
                "resources": procinfo.snapshot()}
