"""Universal Voice Orchestrator: one voice service for every agent, module and generated application.

    Microphone -> (browser: noise suppression, echo cancellation, VAD, end-of-utterance) -> audio upload
      -> server VAD check -> shared STT engine (queued, prioritised, with fallback) -> transcript
      -> conversation manager (memory, permissions, intents) -> Local LLM Gateway / Command Center /
         Stand-up meetings / Workspace agent chat / Business function registry / Master Orchestrator tasks
      -> agent execution events (task_events) -> spoken progress -> shared TTS engine -> sentence clips -> speaker

Design rules:

* One engine instance per process (:class:`~aai.voice.engines.EngineHub`); agents only have voice *profiles*
  (Agent Identity Manager). Changing an engine, a voice model or the LLM never touches agent code.
* A voice session belongs to one user and (optionally) one project. Every call checks the owner; another user's
  session is reported as not found, so its existence is not disclosed.
* Audio is processed in memory and discarded. Transcripts are stored per session (so an interrupted dictation keeps
  what was recognised) and deleted after ``transcript_retention_days``.
* Spoken output is split into sentences; each is synthesised as soon as it is ready. A barge-in raises the session's
  *generation*: queued and in-flight clips of the old generation are dropped, the LLM stream stops. Interrupting
  speech never touches a running task: pausing or cancelling a task is a separate, confirmed, permission-checked
  command.
* Commands that change something (start a task, control a task, run a business function) are proposed first and run
  only after the person confirms, with the person's own permissions. Change functions still need an approval by a
  different person. Voice is never treated as authentication.
* Spoken progress comes only from real ``task_events`` rows and the task record. When the voice session is closed the
  task continues; the result becomes an in-app notification.
"""

from __future__ import annotations

import io
import json
import queue
import re
import secrets
import threading
import time
import wave
from collections import deque
from difflib import SequenceMatcher
from typing import Any, Callable

import numpy as np

from ..llm.types import ChatMessage, ChatRequest, LLMError
from ..security.rbac import has_permission
from ..storage.db import Database, dumps, loads, now_iso
from . import progress as prog
from .engines import EngineError, EngineHub
from .terminology import Terminology
from .vad import EnergyVad, TurnDetector, make_vad

MODES = {"dictation", "conversation", "meeting"}
BINDS = {"assistant", "command", "workspace_chat", "meeting", "support"}
STATES = ("idle", "listening", "understanding", "thinking", "executing", "searching", "waiting", "speaking",
          "completed", "error")
MAX_CHUNK_BYTES = 8 * 1024 * 1024  # ~4 minutes of 16 kHz mono 16-bit audio per upload
MAX_UTTERANCE_BYTES = 6 * 1024 * 1024
MAX_EVENTS = 500
MAX_CLIPS = 64
CLIP_TTL = 300.0
AR_RX = re.compile(r"[؀-ۿ]")

CONFIRM_RX = re.compile(r"^\s*(yes|yeah|yep|confirm|confirmed|go ahead|proceed|do it|ok(ay)?|sure|نعم|أكد|اكد|موافق|تمام|"
                        r"نفذ|نفّذ|أجل|ايوه|إيه)\b", re.I)
DENY_RX = re.compile(r"^\s*(no|nope|cancel( that)?|don'?t|do not|never ?mind|لا|ألغ|الغ|إلغاء|كلا)\b", re.I)
STOP_SPEAKING_RX = re.compile(r"^\s*(stop|stop talking|stop speaking|be quiet|quiet|silence|enough|توقف|اسكت|كفى|"
                              r"قف)\s*[.!؟?]*\s*$", re.I)
TASK_CONTROL_RX = re.compile(r"\b(pause|resume|cancel|retry)\b\s+(?:the\s+)?task\s*(?:number\s*)?#?\s*(\d+)", re.I)
TASK_CONTROL_AR_RX = re.compile(r"(أوقف|اوقف|استأنف|استانف|ألغ\S*|الغ\S*|أعد|اعد)\s+(?:تشغيل\s+)?المهمة\s*(?:رقم\s*)?(\d+)")
TASK_STATUS_RX = re.compile(r"(?:status|progress|state)\s+of\s+task\s*#?\s*(\d+)|task\s*#?\s*(\d+)\s+status|"
                            r"حالة\s+المهمة\s*(?:رقم\s*)?(\d+)", re.I)
RUN_TESTS_RX = re.compile(r"\b(run|execute|start|launch|re-?run)\b.{0,60}\b(tests?|regression|test suite)\b|"
                          r"(شغ\S*|نف\S*|ابدأ|أعد\s+تشغيل).{0,40}(اختبار\S*)", re.I)
APP_OP_RX = re.compile(r"\b(create|book|schedule|reschedule|cancel|update|add|register|assign|submit|look ?up|find|"
                       r"show|list)\b|(أنشئ|انشئ|احجز|جدول|ألغ|حدّث|حدث|أضف|اضف|سجل|عيّن|ابحث|اعرض)", re.I)
AGENT_ADDRESS_RX = re.compile(r"^\s*([^\s,،:]{2,40})\s*[,،:]\s*(.+)$", re.S)

PHRASES = {
    "en": {
        "ack_status": "I will check the development, testing and approval status.",
        "ack_search": "Let me look that up in the project records.",
        "ack_tests": "I will check your authorisation and prepare the test run.",
        "no_project": "Please choose a project first, so I know where to work.",
        "denied": "You do not have permission to do that: {perm} is required. Nothing was changed.",
        "confirm_task": "I will ask {agent} to start: {title}. Shall I go ahead? Say yes to confirm or no to cancel.",
        "confirm_control": "Do you want me to {action} task {task}, {title}? Say yes to confirm.",
        "confirm_function": "I will call {name} with {params}. Shall I go ahead?",
        "cancelled_action": "Okay, I have not done it.",
        "task_created": "Task {task} was created for {agent}. I will tell you how it progresses.",
        "control_done": "Task {task} is now {status}.",
        "function_result": "{name} finished with status {status}.",
        "function_approval": "{name} changes data, so approval {approval} was requested. It will run only after an"
                             " authorised person approves it.",
        "no_functions": "No approved business functions are registered for this project, so I cannot perform"
                        " application operations by voice yet.",
        "llm_down": "The local language model is not available right now: {error}. Your conversation is kept.",
        "no_llm_answer": "I could not find that in the project records, and the local language model is not available.",
        "nothing_pending": "There is nothing waiting for confirmation.",
        "stopped": "",
        "unknown_task": "I could not find task {task} in a project you can access.",
        "closed_note": "Voice session closed. The task continues and you will get a notification with the result.",
        "meeting_target_unknown": "I did not recognise who the question is for, so I asked all agents.",
    },
    "ar": {
        "ack_status": "سأتحقق من حالة التطوير والاختبار والموافقات.",
        "ack_search": "دعني أبحث في سجلات المشروع.",
        "ack_tests": "سأتحقق من صلاحيتك وأجهز تشغيل الاختبارات.",
        "no_project": "يرجى اختيار مشروع أولاً.",
        "denied": "ليست لديك صلاحية لذلك: الصلاحية المطلوبة {perm}. لم يتم تغيير شيء.",
        "confirm_task": "سأطلب من {agent} أن يبدأ: {title}. هل أتابع؟ قل نعم للتأكيد أو لا للإلغاء.",
        "confirm_control": "هل تريد أن {action} المهمة {task}، {title}؟ قل نعم للتأكيد.",
        "confirm_function": "سأستدعي {name} بالقيم {params}. هل أتابع؟",
        "cancelled_action": "حسناً، لم أنفذ ذلك.",
        "task_created": "تم إنشاء المهمة {task} لـ {agent}. سأخبرك بتقدمها.",
        "control_done": "حالة المهمة {task} الآن {status}.",
        "function_result": "انتهى {name} بالحالة {status}.",
        "function_approval": "{name} يغيّر البيانات، لذلك طُلبت الموافقة {approval}. لن يُنفذ إلا بعد موافقة شخص مخول.",
        "no_functions": "لا توجد وظائف أعمال معتمدة مسجلة لهذا المشروع، لذلك لا يمكنني تنفيذ عمليات التطبيق صوتياً بعد.",
        "llm_down": "النموذج المحلي غير متاح الآن: {error}. المحادثة محفوظة.",
        "no_llm_answer": "لم أجد ذلك في سجلات المشروع، والنموذج المحلي غير متاح.",
        "nothing_pending": "لا يوجد شيء بانتظار التأكيد.",
        "stopped": "",
        "unknown_task": "لم أجد المهمة {task} في مشروع يمكنك الوصول إليه.",
        "closed_note": "أُغلقت الجلسة الصوتية. تستمر المهمة وستصلك إشعار بالنتيجة.",
        "meeting_target_unknown": "لم أتعرف على المقصود بالسؤال، لذلك وجهته لجميع الوكلاء.",
    },
}
CONTROL_WORDS = {"en": {"pause": "pause", "resume": "resume", "cancel": "cancel", "retry": "retry"},
                 "ar": {"pause": "أوقف مؤقتاً", "resume": "أستأنف", "cancel": "ألغي", "retry": "أعيد"}}
AR_CONTROL = {"أوقف": "pause", "اوقف": "pause", "استأنف": "resume", "استانف": "resume", "أعد": "retry", "اعد": "retry"}


class VoiceSessionError(ValueError):
    pass


def lang_of(text: str, fallback: str = "en") -> str:
    if AR_RX.search(text or ""):
        return "ar"
    return fallback if fallback in ("en", "ar") and not re.search(r"[A-Za-z]", text or "") else "en"


def split_sentences(text: str, max_len: int = 280) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[.!?؟؛])\s+|\n+", text or "") if p.strip()]
    out: list[str] = []
    for p in parts:
        while len(p) > max_len:
            cut = max(p.rfind(",", 0, max_len), p.rfind("،", 0, max_len), p.rfind(" ", 0, max_len))
            cut = cut if cut > 40 else max_len
            out.append(p[:cut + 1].strip())
            p = p[cut + 1:].strip()
        if p:
            out.append(p)
    return out


def decode_wav(data: bytes, *, max_bytes: int, min_seconds: float = 0.2) -> tuple[np.ndarray, float]:
    """16 kHz mono 16-bit PCM WAV -> float32 samples."""
    if not data:
        raise VoiceSessionError("no audio received")
    if len(data) > max_bytes:
        raise VoiceSessionError("audio piece too large")
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(n)
    except (wave.Error, EOFError) as exc:
        raise VoiceSessionError(f"audio is not a valid WAV file: {exc}") from exc
    if ch != 1 or width != 2 or rate != 16000:
        raise VoiceSessionError(f"expected 16 kHz mono 16-bit WAV, got {rate} Hz, {ch} channel(s), {8 * width}-bit")
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    secs = len(x) / 16000.0
    if secs < min_seconds:
        raise VoiceSessionError("audio piece is too short")
    return x, secs


class _Runtime:
    """In-memory state of one active voice session (events, clips, speech queue, barge-in generation)."""

    def __init__(self, row: dict[str, Any], user: Any, scope: Callable[[], list[int] | None]) -> None:
        self.id, self.token = row["id"], row["token"]
        self.username, self.roles = row["username"], list(getattr(user, "roles", []) or [])
        self.user_projects = list(getattr(user, "projects", []) or [])
        self.project_id, self.mode, self.agent_id = row["project_id"], row["mode"], row["agent_id"]
        self.language = row["language"]
        self.bind_type, self.bind_id = row["bind_type"], row["bind_id"]
        self.settings = loads(row["settings"], {}) if isinstance(row["settings"], str) else (row["settings"] or {})
        self.scope = scope
        self.events: deque[dict[str, Any]] = deque(maxlen=MAX_EVENTS)
        self.seq = 0
        self.cv = threading.Condition()
        self.generation = 0
        self.clips: dict[str, tuple[float, int, bytes, dict[str, Any]]] = {}
        self.state = "idle"
        self.pending: dict[str, Any] | None = None
        self.recent_ai: deque[tuple[float, str]] = deque(maxlen=12)
        self.speech_q: queue.Queue = queue.Queue()
        self.speaker: threading.Thread | None = None
        self.closed = False
        self.last_turn = 0  # meetings: last turn already spoken in this session
        self.dictation_seq = 0
        self.last_activity = time.time()
        self.tts_warned = False
        self.turn_t0 = 0.0  # when the server received the current user turn (first-audio latency)
        self.throttle = prog.ProgressThrottle(self.settings.get("progress_updates", "milestones"),
                                              float(self.settings.get("progress_min_interval_seconds", 15)))
        self.lock = threading.Lock()


class VoiceOrchestrator:
    def __init__(self, db: Database, cfg: dict[str, Any], home: Any, *, hub: EngineHub, gateway: Any = None,
                 identities: Any = None, command: Any = None, orchestrator: Any = None, meetings: Any = None,
                 chat: Any = None, functions: Any = None, notifier: Any = None, audit: Any = None,
                 catalog: Any = None, support: Any = None) -> None:
        self.db, self.cfg, self.home, self.hub = db, cfg or {}, home, hub
        self.gateway, self.ids, self.command, self.orch = gateway, identities, command, orchestrator
        self.meetings, self.chat, self.functions, self.notifier = meetings, chat, functions, notifier
        self.audit, self.catalog, self.support = audit, catalog, support
        self.terms = Terminology(db, audit)
        self.vad = make_vad(self.cfg, home)
        self._fallback_vad = EnergyVad()
        self._rt: dict[str, _Runtime] = {}
        self._lock = threading.Lock()
        self.accepting = bool(self.cfg.get("enabled", True))
        self.counters = {"utterances": 0, "dictation_chunks": 0, "skipped_silence": 0, "echo_dropped": 0,
                         "tts_clips": 0, "tts_failures": 0, "stt_failures": 0, "interruptions": 0,
                         "progress_spoken": 0}
        self._pump: threading.Thread | None = None
        self._stop = threading.Event()
        self.background = True  # tests set False to run handlers inline

    # ================================================================= service (Service Manager)
    def start(self, poll_seconds: float = 1.0) -> None:
        if self._pump and self._pump.is_alive():
            return
        self._stop.clear()
        self._pump = threading.Thread(target=self._pump_loop, args=(poll_seconds,), daemon=True, name="voice-pump")
        self._pump.start()
        if self.cfg.get("warm_up", True):
            threading.Thread(target=self._safe_warm, daemon=True, name="voice-warmup").start()

    def _safe_warm(self) -> None:
        try:
            self.warm = self.hub.warm_up()
        except Exception as e:  # pragma: no cover
            self.warm = {"error": str(e)}

    def stop(self) -> None:
        self._stop.set()
        for rt in list(self._rt.values()):
            rt.speech_q.put(None)

    def control(self, op: str, *, actor: str) -> dict[str, Any]:
        if op == "stop":
            self.accepting = False
        elif op == "start":
            self.accepting = True
        elif op == "restart":
            self.hub.unload()
            self.vad = make_vad(self.cfg, self.home)
            self.accepting = True
            threading.Thread(target=self._safe_warm, daemon=True).start()
        else:
            raise ValueError("op must be start, stop or restart")
        if self.audit:
            self.audit.record(actor=actor, action=f"voice.service.{op}")
        return self.health()

    def health(self) -> dict[str, Any]:
        rows = self.db.query("SELECT mode, COUNT(*) AS n FROM voice_sessions WHERE status='active' GROUP BY mode")
        active = {r["mode"]: r["n"] for r in rows}
        watching = self.db.one("SELECT COUNT(*) AS n FROM voice_watches WHERE status='watching'")["n"]
        stt = self.hub.stt_status()
        tts = self.hub.tts_status()
        return {"accepting": self.accepting, "enabled": bool(self.cfg.get("enabled", True)),
                "stt": stt, "stt_ready": [s["id"] for s in stt if s["available"]],
                "tts": {k: tts.get(k) for k in ("available", "reason", "languages", "models_dir")},
                "voices": tts.get("voices", []), "vad": getattr(self.vad, "id", "energy"),
                "sessions": {"dictation": active.get("dictation", 0), "conversation": active.get("conversation", 0),
                             "meeting": active.get("meeting", 0), "in_memory": len(self._rt)},
                "limits": {"max_sessions": int(self.cfg.get("max_sessions", 20)),
                           "max_sessions_per_user": int(self.cfg.get("max_sessions_per_user", 3))},
                "queues": {"stt": self.hub.stt_queue.stats(), "tts": self.hub.tts_queue.stats()},
                "watching_tasks": watching, "counters": dict(self.counters),
                "recent_failures": self.hub.failures[-10:], "warm_up": getattr(self, "warm", None),
                "turn": self.turn_detector().as_dict(), "pump_alive": bool(self._pump and self._pump.is_alive())}

    def turn_detector(self) -> TurnDetector:
        t = self.cfg.get("turn") or {}
        return TurnDetector(int(t.get("silence_ms", 1100)), int(t.get("min_speech_ms", 350)),
                            int(t.get("max_turn_seconds", 120)), float(t.get("patience", 0.3)))

    def client_config(self) -> dict[str, Any]:
        """Settings the browser needs (turn detection, chunking, policies). No secrets."""
        return {"turn": self.turn_detector().as_dict(),
                "dictation_chunk_seconds": int(self.cfg.get("dictation_chunk_seconds", 20)),
                "max_dictation_minutes": int(self.cfg.get("max_dictation_minutes", 60)),
                "auto_submit_dictation": bool(self.cfg.get("auto_submit_dictation", False)),
                "progress_updates": self.cfg.get("progress_updates", "milestones"),
                "progress_min_interval_seconds": int(self.cfg.get("progress_min_interval_seconds", 15)),
                "transcript_retention_days": int(self.cfg.get("transcript_retention_days", 30)),
                "store_audio": False}

    # ================================================================= sessions
    def open(self, user: Any, *, mode: str, project_id: int | None = None, agent_id: str | None = None,
             language: str = "auto", bind_type: str = "assistant", bind_id: int | None = None,
             settings: dict[str, Any] | None = None, scope: Callable[[], list[int] | None] | None = None) -> dict[str, Any]:
        if not self.accepting:
            raise VoiceSessionError("The voice service is stopped by an administrator")
        if mode not in MODES:
            raise VoiceSessionError(f"mode must be one of {sorted(MODES)}")
        if bind_type not in BINDS:
            raise VoiceSessionError(f"bind_type must be one of {sorted(BINDS)}")
        if language not in ("auto", "en", "ar"):
            raise VoiceSessionError("language must be auto, en or ar")
        if agent_id and self.catalog is not None and agent_id not in self.catalog.agents:
            raise VoiceSessionError(f"Unknown agent '{agent_id}'")
        if bind_type in ("workspace_chat", "meeting") and not bind_id:
            raise VoiceSessionError(f"{bind_type} needs bind_id")
        total = self.db.one("SELECT COUNT(*) AS n FROM voice_sessions WHERE status='active'")["n"]
        mine = self.db.query("SELECT token FROM voice_sessions WHERE status='active' AND username=? ORDER BY id",
                             (user.username,))
        if total >= int(self.cfg.get("max_sessions", 20)):
            raise VoiceSessionError("All voice session slots are in use on this server; try again shortly")
        if len(mine) >= int(self.cfg.get("max_sessions_per_user", 3)):  # close the oldest of this user
            self._end(mine[0]["token"], reason="replaced by a new session")
        st = {k: v for k, v in (settings or {}).items() if k in ("progress_updates", "progress_min_interval_seconds",
                                                                 "voice_id", "rate", "speak_progress", "auto_submit")}
        st.setdefault("progress_updates", self.cfg.get("progress_updates", "milestones"))
        st.setdefault("progress_min_interval_seconds", self.cfg.get("progress_min_interval_seconds", 15))
        if st["progress_updates"] not in ("off", "milestones", "detailed"):
            raise VoiceSessionError("progress_updates must be off, milestones or detailed")
        token = secrets.token_urlsafe(18)
        now = now_iso()
        cur = self.db.execute("INSERT INTO voice_sessions (token, username, project_id, mode, agent_id, language,"
                              " bind_type, bind_id, status, settings, created_at, updated_at) VALUES"
                              " (?,?,?,?,?,?,?,?,'active',?,?,?)",
                              (token, user.username, project_id, mode, agent_id, language, bind_type, bind_id,
                               dumps(st), now, now))
        row = self.db.one("SELECT * FROM voice_sessions WHERE id=?", (int(cur.lastrowid),))
        rt = _Runtime(row, user, scope or (lambda: None))
        with self._lock:
            self._rt[token] = rt
        rt.speaker = threading.Thread(target=self._speaker_loop, args=(rt,), daemon=True, name=f"voice-tts-{rt.id}")
        rt.speaker.start()
        self._audit(rt, "voice.session.open", {"mode": mode, "bind": bind_type, "agent": agent_id})
        self._event(rt, "session", {"status": "active", "mode": mode})
        self._set_state(rt, "listening" if mode != "dictation" else "idle")
        return self.describe(rt)

    def describe(self, rt: _Runtime) -> dict[str, Any]:
        return {"token": rt.token, "id": rt.id, "mode": rt.mode, "project_id": rt.project_id, "agent_id": rt.agent_id,
                "language": rt.language, "bind_type": rt.bind_type, "bind_id": rt.bind_id, "state": rt.state,
                "settings": rt.settings, "generation": rt.generation, "pending": rt.pending,
                "config": self.client_config()}

    def get(self, token: str, user: Any) -> _Runtime:
        rt = self._rt.get(token or "")
        if rt is None or rt.closed or rt.username != user.username:
            raise LookupError("voice session not found")  # another user's session is not disclosed
        rt.last_activity = time.time()
        return rt

    def update(self, token: str, user: Any, patch: dict[str, Any]) -> dict[str, Any]:
        rt = self.get(token, user)
        if "language" in patch:
            if patch["language"] not in ("auto", "en", "ar"):
                raise VoiceSessionError("language must be auto, en or ar")
            rt.language = patch["language"]
        if "agent_id" in patch:
            a = patch["agent_id"] or None
            if a and self.catalog is not None and a not in self.catalog.agents:
                raise VoiceSessionError(f"Unknown agent '{a}'")
            rt.agent_id = a
        for k in ("progress_updates", "voice_id", "rate", "speak_progress"):
            if k in patch:
                rt.settings[k] = patch[k]
        if rt.settings.get("progress_updates") not in ("off", "milestones", "detailed"):
            raise VoiceSessionError("progress_updates must be off, milestones or detailed")
        rt.throttle.level = rt.settings["progress_updates"]
        self.db.execute("UPDATE voice_sessions SET language=?, agent_id=?, settings=?, updated_at=? WHERE id=?",
                        (rt.language, rt.agent_id, dumps(rt.settings), now_iso(), rt.id))
        return self.describe(rt)

    def close(self, token: str, user: Any) -> dict[str, Any]:
        rt = self.get(token, user)
        watching = self.db.one("SELECT COUNT(*) AS n FROM voice_watches WHERE session_id=? AND status='watching'",
                               (rt.id,))["n"]
        self._end(token, reason="closed by user")
        return {"ok": True, "background_tasks": watching}

    def _end(self, token: str, *, reason: str) -> None:
        with self._lock:
            rt = self._rt.pop(token, None)
        self.db.execute("UPDATE voice_sessions SET status='ended', ended_at=?, updated_at=? WHERE token=?",
                        (now_iso(), now_iso(), token))
        if rt:
            rt.closed = True
            rt.generation += 1
            rt.clips.clear()
            rt.speech_q.put(None)
            with rt.cv:
                rt.cv.notify_all()
            self._audit(rt, "voice.session.close", {"reason": reason})

    def expire_idle(self, idle_seconds: float = 1800) -> int:
        n = 0
        for token, rt in list(self._rt.items()):
            if time.time() - rt.last_activity > idle_seconds:
                self._end(token, reason="idle timeout")
                n += 1
        return n

    # ================================================================= events (long poll)
    def _event(self, rt: _Runtime, kind: str, data: dict[str, Any]) -> dict[str, Any]:
        with rt.cv:
            rt.seq += 1
            ev = {"seq": rt.seq, "ts": time.time(), "kind": kind, **data}
            rt.events.append(ev)
            rt.cv.notify_all()
        return ev

    def _set_state(self, rt: _Runtime, state: str, detail: str = "") -> None:
        if state not in STATES:
            state = "error"
        rt.state = state
        self._event(rt, "state", {"state": state, "detail": detail[:300]})

    def events(self, token: str, user: Any, after: int = 0, wait: float = 0.0) -> dict[str, Any]:
        rt = self.get(token, user)
        deadline = time.time() + max(0.0, min(wait, 25.0))
        with rt.cv:
            while not rt.closed and rt.seq <= after and time.time() < deadline:
                rt.cv.wait(max(0.05, deadline - time.time()))
            evs = [e for e in rt.events if e["seq"] > after]
        return {"events": evs, "seq": rt.seq, "state": rt.state, "generation": rt.generation, "closed": rt.closed}

    # ================================================================= speech in
    def _vad(self, samples: np.ndarray) -> Any:
        try:
            return self.vad.detect(samples)
        except Exception:
            return self._fallback_vad.detect(samples)

    def _stt_lang(self, rt: _Runtime, override: str | None = None) -> str | None:
        lang = override or rt.language
        return None if lang in (None, "", "auto") else lang

    def dictation_chunk(self, token: str, user: Any, data: bytes, *, seq: int, language: str | None = None,
                        final: bool = False) -> dict[str, Any]:
        rt = self.get(token, user)
        if rt.mode != "dictation":
            raise VoiceSessionError("not a dictation session")
        x, secs = decode_wav(data, max_bytes=MAX_CHUNK_BYTES, min_seconds=0.05)
        total = self.db.one("SELECT COALESCE(SUM(seconds),0) AS s FROM voice_segments WHERE session_id=?",
                            (rt.id,))["s"]
        if total + secs > 60 * int(self.cfg.get("max_dictation_minutes", 60)):
            raise VoiceSessionError(f"dictation limit of {self.cfg.get('max_dictation_minutes', 60)} minutes reached")
        if self.db.one("SELECT id FROM voice_segments WHERE session_id=? AND seq=? AND kind='dictation'",
                       (rt.id, seq)):
            raise VoiceSessionError(f"piece {seq} was already received")
        vad = self._vad(x)
        self.counters["dictation_chunks"] += 1
        if not vad.has_speech:  # long pause: nothing to transcribe (prevents Whisper "thank you" hallucinations)
            self.counters["skipped_silence"] += 1
            self._store(rt, "dictation", user.username, "", None, secs, seq=seq, meta={"silence": True})
            return {"seq": seq, "text": "", "skipped": "silence", "seconds": round(secs, 2), "vad": vad.as_dict()}
        prev = self.dictation_text(token, user)["text"]
        try:
            res = self.hub.transcribe(x, language=self._stt_lang(rt, language),
                                      prompt=self.terms.prompt(rt.project_id, prev), priority=2)
        except EngineError as e:
            self.counters["stt_failures"] += 1
            self._event(rt, "error", {"where": "stt", "message": str(e)})
            raise VoiceSessionError(str(e)) from e
        text = res.text.strip()
        self._store(rt, "dictation", user.username, text, res.language, secs, seq=seq,
                    meta={"engine": res.engine, "model": res.model, "compute": round(res.seconds_compute, 3)})
        review = self.terms.review(text, rt.project_id)
        if final:
            self._audit(rt, "voice.dictation.finish", {"seconds": round(total + secs, 1)})
        return {"seq": seq, "text": text, "language": res.language, "seconds": round(secs, 2),
                "engine": res.engine, "model": res.model, "compute_seconds": round(res.seconds_compute, 3),
                "review": review}

    def dictation_text(self, token: str, user: Any) -> dict[str, Any]:
        rt = self.get(token, user) if token in self._rt else None
        sid = rt.id if rt else self._owned_ended(token, user)["id"]
        rows = self.db.query("SELECT seq, text, language, seconds FROM voice_segments WHERE session_id=? AND"
                             " kind='dictation' ORDER BY seq", (sid,))
        text = " ".join(r["text"] for r in rows if r["text"]).strip()
        return {"text": text, "pieces": len(rows), "seconds": round(sum(r["seconds"] for r in rows), 1)}

    def _owned_ended(self, token: str, user: Any) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM voice_sessions WHERE token=? AND username=?", (token, user.username))
        if not row:
            raise LookupError("voice session not found")
        return row

    def recover_dictation(self, user: Any) -> list[dict[str, Any]]:
        """Recent dictations of this user (also ones interrupted by a closed tab or a lost connection)."""
        rows = self.db.query("SELECT id, token, status, created_at, updated_at FROM voice_sessions WHERE username=? AND"
                             " mode='dictation' ORDER BY id DESC LIMIT 5", (user.username,))
        out = []
        for r in rows:
            segs = self.db.query("SELECT text FROM voice_segments WHERE session_id=? AND kind='dictation' ORDER BY seq",
                                 (r["id"],))
            text = " ".join(s["text"] for s in segs if s["text"]).strip()
            if text:
                out.append({"token": r["token"], "status": r["status"], "created_at": r["created_at"],
                            "text": text})
        return out

    def utterance(self, token: str, user: Any, data: bytes, *, language: str | None = None,
                  while_speaking: bool = False) -> dict[str, Any]:
        """One spoken turn of a conversation (the browser detected its end)."""
        rt = self.get(token, user)
        if rt.mode == "dictation":
            raise VoiceSessionError("use dictation pieces for a dictation session")
        t_recv = time.perf_counter()
        x, secs = decode_wav(data, max_bytes=MAX_UTTERANCE_BYTES)
        vad = self._vad(x)
        if not vad.has_speech:
            self.counters["skipped_silence"] += 1
            self._set_state(rt, "listening")
            return {"text": "", "skipped": "silence", "vad": vad.as_dict()}
        self._set_state(rt, "understanding")
        try:
            res = self.hub.transcribe(x, language=self._stt_lang(rt, language),
                                      prompt=self.terms.prompt(rt.project_id), priority=0 if rt.mode == "conversation" else 1)
        except EngineError as e:
            self.counters["stt_failures"] += 1
            self._set_state(rt, "error", str(e))
            raise VoiceSessionError(str(e)) from e
        text = res.text.strip()
        if not text:
            self._set_state(rt, "listening")
            return {"text": "", "skipped": "nothing recognised"}
        if self._is_echo(rt, text):  # our own speaker output picked up by the microphone
            self.counters["echo_dropped"] += 1
            self._event(rt, "echo_ignored", {"text": text[:200]})
            self._set_state(rt, "speaking" if while_speaking else "listening")
            return {"text": text, "skipped": "echo"}
        self.counters["utterances"] += 1
        if while_speaking:
            self.interrupt(token, user, reason="barge-in")
        rt.turn_t0 = t_recv
        lang = res.language if res.language in ("en", "ar") else lang_of(text)
        self._event(rt, "transcript", {"role": "user", "text": text, "language": lang, "source": "voice",
                                       "engine": res.engine, "seconds": round(secs, 2),
                                       "compute_seconds": round(res.seconds_compute, 3)})
        self._dispatch(rt, text, lang)
        return {"text": text, "language": lang, "engine": res.engine, "model": res.model,
                "compute_seconds": round(res.seconds_compute, 3)}

    def say_text(self, token: str, user: Any, text: str) -> dict[str, Any]:
        """Typed input in the same conversation (switching between voice and text keeps the context)."""
        rt = self.get(token, user)
        text = (text or "").strip()[:4000]
        if not text:
            raise VoiceSessionError("message is empty")
        lang = lang_of(text, rt.language if rt.language != "auto" else "en")
        rt.turn_t0 = time.perf_counter()
        self._event(rt, "transcript", {"role": "user", "text": text, "language": lang, "source": "text"})
        self._dispatch(rt, text, lang)
        return {"ok": True}

    def _is_echo(self, rt: _Runtime, text: str) -> bool:
        limit = float(self.cfg.get("echo_similarity", 0.75))
        t = re.sub(r"\W+", " ", text.lower()).strip()
        if len(t) < 6:
            return False
        for at, said in rt.recent_ai:
            if time.time() - at > 60:
                continue
            s = re.sub(r"\W+", " ", said.lower()).strip()
            if t in s or SequenceMatcher(None, t, s).ratio() >= limit:
                return True
        return False

    def interrupt(self, token: str, user: Any, reason: str = "user") -> dict[str, Any]:
        """Stop speaking now (barge-in). Never pauses or cancels a task."""
        rt = self.get(token, user)
        rt.generation += 1
        rt.clips.clear()
        while True:
            try:
                rt.speech_q.get_nowait()
            except queue.Empty:
                break
        self.counters["interruptions"] += 1
        self._event(rt, "interrupted", {"generation": rt.generation, "reason": reason})
        self._set_state(rt, "listening")
        return {"generation": rt.generation}

    # ================================================================= speech out
    def voice_for(self, agent_id: str | None, lang: str, rt: _Runtime | None = None) -> dict[str, Any]:
        """Voice profile: session override, else the agent identity's voice, gender and rate."""
        prof = {"voice_id": None, "gender": "", "rate": 1.0, "name": "AAI", "agent_id": agent_id}
        if agent_id and self.ids is not None:
            try:
                ident = self.ids.get(agent_id)
                prof.update(voice_id=ident.get("voice_id"), gender=ident.get("gender") or "",
                            rate=float(ident.get("speaking_rate") or 1.0), name=ident.get("display_name"))
            except Exception:  # nosec B110 - unknown agent: neutral voice
                pass
        if rt is not None:
            if rt.settings.get("voice_id"):
                prof["voice_id"] = rt.settings["voice_id"]
            if rt.settings.get("rate"):
                prof["rate"] = float(rt.settings["rate"])
        return prof

    def speak(self, rt: _Runtime, text: str, lang: str, *, agent_id: str | None = None, kind: str = "reply",
              generation: int | None = None, store: bool = True) -> None:
        text = (text or "").strip()
        if not text:
            return
        gen = rt.generation if generation is None else generation
        agent_id = agent_id or rt.agent_id
        prof = self.voice_for(agent_id, lang, rt)
        if store:
            self._store(rt, "assistant" if not agent_id else "agent", agent_id or "aai", text, lang, 0,
                        meta={"kind": kind})
        self._event(rt, "say", {"text": text, "language": lang, "agent_id": agent_id, "speaker": prof["name"],
                                "purpose": kind, "generation": gen})
        rt.recent_ai.append((time.time(), text))
        for sentence in split_sentences(text):
            rt.speech_q.put((gen, sentence, lang, prof, kind))

    def _speaker_loop(self, rt: _Runtime) -> None:
        """One synthesis queue per session: sentences are spoken in order, one speaker at a time."""
        while True:
            item = rt.speech_q.get()
            if item is None or rt.closed:
                return
            gen, sentence, lang, prof, kind = item
            if gen != rt.generation:
                continue  # interrupted: drop buffered speech
            try:
                spoken = self.terms.for_speech(sentence, rt.project_id)
                t0 = time.perf_counter()
                audio, v = self.hub.synthesize(spoken, language=lang, voice_id=prof["voice_id"],
                                               gender=prof["gender"], rate=prof["rate"], priority=0)
                took = time.perf_counter() - t0
            except Exception as e:
                self.counters["tts_failures"] += 1
                if not rt.tts_warned:
                    rt.tts_warned = True
                    self._event(rt, "tts_unavailable", {"message": str(e), "language": lang})
                continue
            if gen != rt.generation or rt.closed:
                continue
            cid = secrets.token_hex(6)
            now = time.time()
            rt.clips = {k: c for k, c in rt.clips.items() if now - c[0] < CLIP_TTL}
            while len(rt.clips) >= MAX_CLIPS:
                rt.clips.pop(next(iter(rt.clips)))
            rt.clips[cid] = (now, gen, audio, v)
            self.counters["tts_clips"] += 1
            if rt.turn_t0:  # measured on the server: turn received -> first sentence audio ready (STT + routing/LLM + TTS)
                self._event(rt, "latency", {"first_audio_seconds": round(time.perf_counter() - rt.turn_t0, 3)})
                rt.turn_t0 = 0.0
            self._event(rt, "audio", {"clip": cid, "generation": gen, "text": sentence, "voice": v.get("id"),
                                      "gender": v.get("gender"), "language": lang, "agent_id": prof["agent_id"],
                                      "speaker": prof["name"], "purpose": kind, "synth_seconds": round(took, 3)})

    def clip(self, token: str, user: Any, cid: str) -> bytes:
        rt = self.get(token, user)
        c = rt.clips.pop(cid, None)  # each clip is fetched once, then gone (not kept in memory)
        if not c or c[1] != rt.generation:
            raise LookupError("audio clip not found or interrupted")
        return c[2]

    # ================================================================= conversation manager
    def _dispatch(self, rt: _Runtime, text: str, lang: str) -> None:
        self._store(rt, "user", rt.username, text, lang, 0)
        gen = rt.generation
        if self.background:
            threading.Thread(target=self._handle_safe, args=(rt, text, lang, gen), daemon=True,
                             name=f"voice-turn-{rt.id}").start()
        else:
            self._handle_safe(rt, text, lang, gen)

    def _handle_safe(self, rt: _Runtime, text: str, lang: str, gen: int) -> None:
        try:
            self._handle(rt, text, lang, gen)
        except PermissionError as e:
            self.speak(rt, PHRASES[lang]["denied"].format(perm=str(e)), lang, kind="denied")
            self._set_state(rt, "listening")
        except Exception as e:  # keep the session alive; say what went wrong
            self._event(rt, "error", {"where": "conversation", "message": f"{type(e).__name__}: {e}"[:400]})
            self.speak(rt, str(e)[:300], lang, kind="error")
            self._set_state(rt, "error", str(e)[:200])

    def _need(self, rt: _Runtime, perm: str) -> None:
        if not has_permission(rt.roles, perm):
            if self.audit:
                self.audit.record(actor=rt.username, action="voice.command.denied", result="denied",
                                  project_id=rt.project_id, details={"permission": perm})
            raise PermissionError(perm)

    def _handle(self, rt: _Runtime, text: str, lang: str, gen: int) -> None:
        P = PHRASES[lang]
        if STOP_SPEAKING_RX.match(text):
            self._set_state(rt, "listening")
            return
        if rt.pending:
            if CONFIRM_RX.match(text):
                return self._run_pending(rt, lang)
            if DENY_RX.match(text):
                rt.pending = None
                self._event(rt, "pending", {"pending": None})
                self.speak(rt, P["cancelled_action"], lang)
                self._set_state(rt, "listening")
                return
            rt.pending = None  # anything else replaces the proposal
            self._event(rt, "pending", {"pending": None})
        if rt.bind_type == "meeting":
            return self._meeting_turn(rt, text, lang)
        if rt.bind_type == "workspace_chat":
            return self._chat_turn(rt, text, lang)
        m = TASK_CONTROL_RX.search(text) or TASK_CONTROL_AR_RX.search(text)
        if m:
            return self._propose_control(rt, m, lang)
        m = TASK_STATUS_RX.search(text)
        if m:
            tid = int(next(g for g in m.groups() if g))
            return self._task_status(rt, tid, lang)
        if RUN_TESTS_RX.search(text):
            return self._propose_tests(rt, text, lang)
        from ..management.command_center import classify
        if self.command is not None and classify(text):
            return self._records_answer(rt, text, lang, gen)
        if APP_OP_RX.search(text) and rt.project_id and self.functions is not None \
                and self.functions.list(rt.project_id):
            return self._propose_function(rt, text, lang, gen)
        return self._llm_answer(rt, text, lang, gen)

    # -- records (Management AI Command Center)
    def _records_answer(self, rt: _Runtime, text: str, lang: str, gen: int) -> None:
        self._need(rt, "project.read")
        P = PHRASES[lang]
        self.speak(rt, P["ack_status"], lang, kind="ack", generation=gen)
        self._set_state(rt, "searching", "project records")
        ids = rt.scope()
        if rt.project_id:
            ids = [rt.project_id] if ids is None or rt.project_id in ids else []
        res = self.command.ask(text, user=rt.username, project_ids=ids, lang=lang)
        if gen != rt.generation:
            return
        self._event(rt, "facts", {"facts": res.get("facts", [])[:30], "mode": res.get("mode"),
                                  "intent": res.get("intent")})
        # The headline plus the first recorded facts, so the listener hears the actual project details.
        facts = [f["text"] for f in res.get("facts", []) if f.get("status") != "unavailable"][:5]
        spoken = " ".join([res["answer"].strip()] + [x if x.rstrip().endswith((".", "!", "?", "؟")) else x + "."
                                                      for x in facts])
        # Record summaries may be English even in an Arabic conversation: speak them with a voice of the language
        # the text is actually written in, never an Arabic voice reading English (or the reverse).
        self.speak(rt, spoken, lang_of(spoken, lang), kind="result", generation=gen)
        self._set_state(rt, "completed")
        self._set_state(rt, "listening")

    # -- free conversation through the Local LLM Gateway (streamed, sentence by sentence)
    def _memory(self, rt: _Runtime) -> list[ChatMessage]:
        n = int(self.cfg.get("memory_turns", 12))
        rows = self.db.query("SELECT kind, speaker, text FROM voice_segments WHERE session_id=? AND kind IN"
                             " ('user','assistant','agent') AND text<>'' ORDER BY id DESC LIMIT ?", (rt.id, n))
        return [ChatMessage("user" if r["kind"] == "user" else "assistant", r["text"]) for r in reversed(rows)]

    def _llm_answer(self, rt: _Runtime, text: str, lang: str, gen: int) -> None:
        P = PHRASES[lang]
        if self.gateway is None:
            self.speak(rt, P["no_llm_answer"], lang, generation=gen)
            return self._set_state(rt, "listening")
        who = self.voice_for(rt.agent_id, lang)["name"] if rt.agent_id else "AAI"
        project = ""
        if rt.project_id and self.orch is not None:
            try:
                p = self.orch.project(rt.project_id)
                project = f" The current project is '{p['name']}'."
            except Exception:  # nosec B110
                pass
        system = (f"You are {who}, an AI agent of the AAI Software Development speaking with {rt.username} by voice."
                  f"{project} Answer briefly in plain spoken sentences without markdown, lists or code."
                  " Reply in Arabic when the user speaks Arabic and in English when the user speaks English."
                  " Never claim that work was done, tested or approved unless the user or a record says so; if you"
                  " do not know, say so. You cannot start or change tasks yourself in this reply.")
        msgs = [ChatMessage("system", system)] + self._memory(rt)
        if not msgs[-1].content or msgs[-1].role != "user":
            msgs.append(ChatMessage("user", text))
        self._set_state(rt, "thinking")
        route = self.cfg.get("llm_route", "voice")
        buf, full, first = "", "", True
        t0 = time.perf_counter()
        try:
            for piece in self.gateway.stream(route, ChatRequest(msgs, temperature=0.3, max_tokens=500)):
                if gen != rt.generation or rt.closed:
                    break  # barge-in: stop generating
                buf += piece
                full += piece
                sents = split_sentences(buf)
                if len(sents) > 1 or re.search(r"[.!?؟]\s*$", buf):
                    done = sents if re.search(r"[.!?؟]\s*$", buf) else sents[:-1]
                    buf = "" if done is sents else sents[-1]
                    for s in done:
                        if first:
                            self._event(rt, "latency", {"llm_first_sentence_seconds": round(time.perf_counter() - t0, 3)})
                            first = False
                        self._say_piece(rt, s, lang, gen)
            if buf.strip() and gen == rt.generation:
                self._say_piece(rt, buf.strip(), lang, gen)
        except Exception as e:  # LLMError, or the local server dropped the connection mid-stream
            self.speak(rt, P["llm_down"].format(error=str(e)[:200]), lang, kind="error", generation=gen)
            self._set_state(rt, "error", "local LLM unavailable")
            return
        if full.strip():
            self._store(rt, "assistant", rt.agent_id or "aai", full.strip(), lang, 0, meta={"kind": "llm"})
        if gen == rt.generation:
            self._set_state(rt, "listening")

    def _say_piece(self, rt: _Runtime, sentence: str, lang: str, gen: int) -> None:
        """A streamed sentence: shown and spoken now; the full reply is stored once at the end."""
        self._set_state(rt, "speaking")
        self.speak(rt, sentence, lang, kind="stream", generation=gen, store=False)

    # -- tasks (Master Orchestrator)
    def _project_or_ask(self, rt: _Runtime, lang: str) -> bool:
        if not rt.project_id:
            self.speak(rt, PHRASES[lang]["no_project"], lang)
            self._set_state(rt, "waiting", "project needed")
            return False
        return True

    def _propose_tests(self, rt: _Runtime, text: str, lang: str) -> None:
        P = PHRASES[lang]
        if not self._project_or_ask(rt, lang):
            return
        self.speak(rt, P["ack_tests"], lang, kind="ack")
        self._need(rt, "task.create")
        agent = rt.agent_id if rt.agent_id and self.catalog.agents.get(rt.agent_id, {}).get("stage") == "testing" \
            else "regression_testing"
        project = self.orch.project(rt.project_id)
        tech = loads(project.get("technology"), {}) if isinstance(project.get("technology"), str) else \
            (project.get("technology") or {})
        verify = tech.get("test_commands") or tech.get("verify") or []
        title = re.sub(r"\s+", " ", text).strip()[:180]
        rt.pending = {"type": "task", "agent_id": agent, "title": title, "instructions": text, "verify": verify,
                      "summary": title}
        self._event(rt, "pending", {"pending": rt.pending})
        self.speak(rt, P["confirm_task"].format(agent=self.voice_for(agent, lang)["name"], title=title), lang,
                   kind="confirm")
        self._set_state(rt, "waiting", "confirmation")

    def _propose_control(self, rt: _Runtime, m: re.Match, lang: str) -> None:
        P = PHRASES[lang]
        word, tid = m.group(1), int(m.group(2))
        action = word.lower() if word.lower() in ("pause", "resume", "cancel", "retry") else \
            AR_CONTROL.get(word, "cancel" if word.startswith(("ألغ", "الغ")) else "pause")
        self._need(rt, "task.control")
        task = self._visible_task(rt, tid)
        if not task:
            self.speak(rt, P["unknown_task"].format(task=tid), lang)
            return self._set_state(rt, "listening")
        rt.pending = {"type": "control", "action": action, "task_id": tid, "summary": f"{action} task {tid}"}
        self._event(rt, "pending", {"pending": rt.pending})
        self.speak(rt, P["confirm_control"].format(action=CONTROL_WORDS[lang][action], task=tid,
                                                   title=task["title"][:80]), lang, kind="confirm")
        self._set_state(rt, "waiting", "confirmation")

    def _visible_task(self, rt: _Runtime, tid: int) -> dict[str, Any] | None:
        try:
            t = self.orch.task(tid)
        except Exception:
            return None
        ids = rt.scope()
        if ids is not None and t["project_id"] not in ids:
            return None
        return t

    def _task_status(self, rt: _Runtime, tid: int, lang: str) -> None:
        t = self._visible_task(rt, tid)
        if not t:
            self.speak(rt, PHRASES[lang]["unknown_task"].format(task=tid), lang)
        else:
            _key, sentence = prog.task_state_sentence(t, self.voice_for(t["agent_id"], lang)["name"], lang)
            self.speak(rt, sentence, lang, kind="result")
        self._set_state(rt, "listening")

    def _propose_function(self, rt: _Runtime, text: str, lang: str, gen: int) -> None:
        """Voice-based application operation: the LLM may only choose among registered, enabled functions."""
        P = PHRASES[lang]
        fns = [f for f in self.functions.list(rt.project_id) if f["enabled"]]
        if not fns:
            self.speak(rt, P["no_functions"], lang)
            return self._set_state(rt, "listening")
        self._set_state(rt, "thinking", "choosing an approved function")
        catalog = [{"name": f["name"], "description": f.get("description", ""), "risk": f["risk"],
                    "params": f.get("params", {})} for f in fns]
        prompt = ("Choose the one registered business function that performs the user's request and fill its"
                  " parameters ONLY from what the user said. If a required parameter is missing or ambiguous, do not"
                  " guess: return {\"function\": null, \"question\": \"<clarifying question>\"}. Otherwise return"
                  " {\"function\": \"<name>\", \"params\": {...}}. Functions:\n" + json.dumps(catalog, ensure_ascii=False)
                  + f"\nUser said: {text}")
        try:
            resp = self.gateway.chat(self.cfg.get("llm_route", "voice"),
                                     ChatRequest([ChatMessage("user", prompt)], temperature=0.0, max_tokens=400,
                                                 json_mode=True))
            from ..llm.json_repair import parse_lenient
            choice = parse_lenient(resp.content) or {}
        except (LLMError, ValueError) as e:
            self.speak(rt, P["llm_down"].format(error=str(e)[:200]), lang, kind="error")
            return self._set_state(rt, "error", "local LLM unavailable")
        if gen != rt.generation:
            return
        name = choice.get("function") if isinstance(choice, dict) else None
        if not name or name not in {f["name"] for f in fns}:
            q = (choice.get("question") if isinstance(choice, dict) else None) or (
                "Which operation do you mean?" if lang == "en" else "أي عملية تقصد؟")
            self.speak(rt, str(q)[:300], lang, kind="clarify")
            return self._set_state(rt, "listening")
        params = choice.get("params") or {}
        fn = next(f for f in fns if f["name"] == name)
        from ..operations.registry import OpsError, check_params
        try:
            values = check_params(fn, params)  # validated against the declared types before anything is proposed
        except OpsError as e:
            self.speak(rt, f"{e}", lang, kind="clarify")
            return self._set_state(rt, "listening")
        self._need(rt, "task.control" if fn["risk"] == "change" else "project.read")
        rt.pending = {"type": "function", "name": name, "params": values, "risk": fn["risk"],
                      "summary": f"{name}({json.dumps(values, ensure_ascii=False)[:200]})"}
        self._event(rt, "pending", {"pending": rt.pending})
        self.speak(rt, P["confirm_function"].format(name=name.replace("_", " "),
                                                    params=json.dumps(values, ensure_ascii=False)[:200]), lang,
                   kind="confirm")
        self._set_state(rt, "waiting", "confirmation")

    def confirm(self, token: str, user: Any, accept: bool) -> dict[str, Any]:
        rt = self.get(token, user)
        lang = rt.language if rt.language in ("en", "ar") else "en"
        if not rt.pending:
            self.speak(rt, PHRASES[lang]["nothing_pending"], lang)
            return {"ok": False}
        if not accept:
            rt.pending = None
            self._event(rt, "pending", {"pending": None})
            self.speak(rt, PHRASES[lang]["cancelled_action"], lang)
            return {"ok": True, "done": False}
        if self.background:
            threading.Thread(target=self._run_pending_safe, args=(rt, lang), daemon=True).start()
        else:
            self._run_pending_safe(rt, lang)
        return {"ok": True, "done": True}

    def _run_pending_safe(self, rt: _Runtime, lang: str) -> None:
        try:
            self._run_pending(rt, lang)
        except PermissionError as e:
            self.speak(rt, PHRASES[lang]["denied"].format(perm=str(e)), lang, kind="denied")
        except Exception as e:
            self._event(rt, "error", {"where": "action", "message": str(e)[:400]})
            self.speak(rt, str(e)[:300], lang, kind="error")
            self._set_state(rt, "error", str(e)[:200])

    def _run_pending(self, rt: _Runtime, lang: str) -> None:
        P = PHRASES[lang]
        p, rt.pending = rt.pending, None
        self._event(rt, "pending", {"pending": None})
        self._set_state(rt, "executing", p.get("summary", ""))
        if p["type"] == "task":
            self._need(rt, "task.create")
            tid = self.orch.create_task(project_id=rt.project_id, title=p["title"], agent_id=p["agent_id"],
                                        instructions=p["instructions"] + "\n\n(Requested by voice by " + rt.username +
                                        "; confirmed by the user.)", verify_commands=p["verify"] or None,
                                        created_by=rt.username)
            self._audit(rt, "voice.command.task", {"task": tid, "agent": p["agent_id"]})
            self.watch(rt, tid)
            self.speak(rt, P["task_created"].format(task=tid, agent=self.voice_for(p["agent_id"], lang)["name"]), lang,
                       kind="result")
            t = self.orch.task(tid)
            if t["status"] == "waiting_approval":
                _k, s = prog.task_state_sentence(t, self.voice_for(t["agent_id"], lang)["name"], lang)
                self.speak(rt, s, lang, kind="progress")
            self._set_state(rt, "executing", f"task {tid}")
        elif p["type"] == "control":
            self._need(rt, "task.control")
            status = self.orch.control(p["task_id"], p["action"], rt.username)
            self._audit(rt, "voice.command.task_control", {"task": p["task_id"], "action": p["action"]})
            self.speak(rt, P["control_done"].format(task=p["task_id"], status=status.replace("_", " ")), lang,
                       kind="result")
            self._set_state(rt, "listening")
        elif p["type"] == "function":
            self._need(rt, "task.control" if p["risk"] == "change" else "project.read")
            res = self.functions.call(rt.project_id, p["name"], p["params"], actor=rt.username)
            self._audit(rt, "voice.command.function", {"name": p["name"], "status": res["status"]})
            self._event(rt, "function_result", {"result": {k: v for k, v in res.items() if k != "output"},
                                                "output": (res.get("output") or "")[:2000]})
            if res["status"] == "awaiting_approval":
                self.speak(rt, P["function_approval"].format(name=p["name"].replace("_", " "),
                                                             approval=res["approval_id"]), lang, kind="result")
            else:
                self.speak(rt, P["function_result"].format(name=p["name"].replace("_", " "), status=res["status"]),
                           lang, kind="result")
                if res.get("output") and self.gateway is not None:
                    self._summarise_output(rt, p["name"], res["output"], lang)
            self._set_state(rt, "listening")

    def _summarise_output(self, rt: _Runtime, name: str, output: str, lang: str) -> None:
        """Speak what the application really returned (summarised by the local model, quoting its values)."""
        try:
            resp = self.gateway.chat(self.cfg.get("llm_route", "voice"), ChatRequest([ChatMessage(
                "user", "Summarise this application response in one or two spoken sentences in "
                        + ("Arabic" if lang == "ar" else "English") + ". Quote reference numbers and values exactly;"
                        " do not add anything that is not in the response.\n" + output[:3000])],
                temperature=0.0, max_tokens=200))
            self.speak(rt, resp.content.strip()[:600], lang, kind="result")
        except LLMError:
            pass

    # ================================================================= agentic progress (event pump)
    def watch(self, rt: _Runtime, task_id: int) -> None:
        last = self.db.one("SELECT COALESCE(MAX(id),0) AS m FROM task_events WHERE task_id=?", (task_id,))["m"]
        t = self.orch.task(task_id)
        self.db.execute("INSERT INTO voice_watches (session_id, task_id, username, project_id, status, last_event_id,"
                        " created_at) VALUES (?,?,?,?, 'watching', ?, ?)",
                        (rt.id, task_id, rt.username, t["project_id"], last, now_iso()))
        self._event(rt, "watch", {"task_id": task_id, "status": t["status"]})

    def _pump_loop(self, poll: float) -> None:
        tick = 0
        while not self._stop.wait(poll):
            try:
                self.pump_once()
                tick += 1
                if tick % 60 == 0:
                    self.expire_idle(float(self.cfg.get("idle_timeout_seconds", 1800)))
            except Exception:  # pragma: no cover - keep the pump alive
                import traceback
                traceback.print_exc()

    def pump_once(self) -> int:
        """Turn new task events of watched tasks into spoken updates (or notifications when the session is gone)."""
        spoken = 0
        for w in self.db.query("SELECT * FROM voice_watches WHERE status='watching' ORDER BY id"):
            rows = self.db.query("SELECT * FROM task_events WHERE task_id=? AND id>? ORDER BY id LIMIT 200",
                                 (w["task_id"], w["last_event_id"]))
            if not rows:
                continue
            task = self.orch.task(w["task_id"])
            sess = self.db.one("SELECT token FROM voice_sessions WHERE id=?", (w["session_id"],))
            rt = self._rt.get(sess["token"]) if sess else None
            lang = (rt.language if rt and rt.language in ("en", "ar") else "en") if rt else "en"
            name = self.voice_for(task["agent_id"], lang)["name"]
            done = False
            for ev in rows:
                ev["data"] = loads(ev["data"], {})
                d = prog.describe(ev, task, name, lang)
                if ev["kind"] in prog.TERMINAL:
                    done = True
                if not d:
                    continue
                key, sentence = d
                if rt is not None and not rt.closed:
                    self._event(rt, "progress", {"task_id": task["id"], "event_id": ev["id"], "event": ev["kind"],
                                                 "key": key, "text": sentence})
                    if rt.settings.get("speak_progress", True) and rt.throttle.allow(key):
                        self.speak(rt, sentence, lang, agent_id=task["agent_id"], kind="progress")
                        self.counters["progress_spoken"] += 1
                        spoken += 1
                    if key in prog.TERMINAL or key == "succeeded_unverified":
                        self._set_state(rt, "completed", f"task {task['id']}")
                elif ev["kind"] in prog.TERMINAL and self.notifier is not None:
                    self.notifier.send(recipient_type="user", recipient=w["username"], kind="voice_task_result",
                                       title=f"Task #{task['id']} {task['status']}: {task['title'][:120]}",
                                       body=sentence, project_id=task["project_id"], link=f"#/tasks/{task['id']}")
            self.db.execute("UPDATE voice_watches SET last_event_id=?, status=?, done_at=? WHERE id=?",
                            (rows[-1]["id"], "done" if done else "watching", now_iso() if done else None, w["id"]))
        return spoken

    # ================================================================= meetings and agent chat
    def _resolve_agent(self, name: str, candidates: list[str]) -> str | None:
        n = name.strip().lower()
        for aid in candidates:
            try:
                ident = self.ids.get(aid)
            except Exception:
                continue
            if n in (ident["display_name"].lower(), aid.lower(), ident.get("role_title", "").lower()):
                return aid
        return None

    def _meeting_turn(self, rt: _Runtime, text: str, lang: str) -> None:
        self._need(rt, "standup.run")
        m = self.meetings.get(rt.bind_id)
        if rt.project_id and m["project_id"] != rt.project_id:
            raise PermissionError("project.read")
        ids = rt.scope()
        if ids is not None and m["project_id"] not in ids:
            raise PermissionError("project.read")
        target, question = "all", text
        mm = AGENT_ADDRESS_RX.match(text)
        if mm:
            aid = self._resolve_agent(mm.group(1), m["participants"])
            if aid:
                target, question = aid, mm.group(2)
        before = max([t["id"] for t in self.meetings.turns(rt.bind_id)] or [0])
        self._set_state(rt, "searching", "meeting records")
        self.meetings.ask(rt.bind_id, actor=rt.username, question=question, target=target)
        self._speak_new_turns(rt, before, lang)

    def _speak_new_turns(self, rt: _Runtime, before: int, lang: str) -> None:
        """Speak agent turns after ``before``, each once, one speaker at a time, with each agent's own voice."""
        last = max(before, getattr(rt, "last_turn", 0))
        spoken = self.meetings.get(rt.bind_id)["language"]
        if spoken in ("en", "ar"):
            lang = spoken  # the turns exist in the meeting's language only, whatever the panel is set to
        for t in self.meetings.turns(rt.bind_id, last):
            rt.last_turn = max(getattr(rt, "last_turn", 0), t["id"])
            if t["speaker_type"] != "agent" or (t.get("language") and t["language"] != lang):
                continue
            self.speak(rt, t["text"], lang, agent_id=t["speaker_id"], kind="meeting")
        self._set_state(rt, "listening")

    def meeting_speak_since(self, token: str, user: Any, after_turn: int) -> dict[str, Any]:
        """Speak agent turns added by the meeting controls (start, next speaker) with each agent's own voice."""
        rt = self.get(token, user)
        if rt.bind_type != "meeting":
            raise VoiceSessionError("not a meeting voice session")
        m = self.meetings.get(rt.bind_id)
        lang = rt.language if rt.language in ("en", "ar") else (m["language"] if m["language"] in ("en", "ar") else "en")
        self._speak_new_turns(rt, after_turn, lang)
        return {"ok": True}

    def _chat_turn(self, rt: _Runtime, text: str, lang: str) -> None:
        self._need(rt, "task.create")
        c = self.chat.get(rt.bind_id)
        ids = rt.scope()
        if ids is not None and c["project_id"] not in ids:
            raise PermissionError("project.read")
        target = rt.agent_id if rt.agent_id in c["participants"] else "all"
        mm = AGENT_ADDRESS_RX.match(text)
        if mm:
            aid = self._resolve_agent(mm.group(1), c["participants"])
            if aid:
                target, text = aid, mm.group(2)
        before = max([x["id"] for x in c["messages"]] or [0])
        self._set_state(rt, "thinking")
        after = self.chat.post(rt.bind_id, actor=rt.username, text=text, target=target)
        for msg in after["messages"]:
            if msg["id"] > before and msg["author_type"] == "agent":
                self.speak(rt, msg["text"], lang, agent_id=msg["author"] if msg["author"] in self.catalog.agents
                           else None, kind="chat")
                if msg.get("plan") and msg.get("status") == "proposed":
                    self._event(rt, "plan", {"message_id": msg["id"], "plan": msg["plan"]})
        self._set_state(rt, "listening")

    # ================================================================= storage, retention, audit
    def _store(self, rt: _Runtime, kind: str, speaker: str, text: str, lang: str | None, seconds: float, *,
               seq: int = 0, meta: dict[str, Any] | None = None) -> None:
        self.db.execute("INSERT INTO voice_segments (session_id, seq, kind, speaker, text, language, seconds, meta,"
                        " created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (rt.id, seq, kind, speaker, text[:8000], lang, float(seconds), dumps(meta or {}), now_iso()))
        self.db.execute("UPDATE voice_sessions SET updated_at=? WHERE id=?", (now_iso(), rt.id))

    def transcript(self, token: str, user: Any) -> list[dict[str, Any]]:
        rt = self._rt.get(token)
        sid = rt.id if rt and rt.username == user.username else self._owned_ended(token, user)["id"]
        return self.db.query("SELECT kind, speaker, text, language, seconds, created_at FROM voice_segments WHERE"
                             " session_id=? AND text<>'' ORDER BY id", (sid,))

    def cleanup(self, now: float | None = None) -> int:
        """Delete transcripts older than the retention period (sessions keep only their metadata)."""
        days = int(self.cfg.get("transcript_retention_days", 30))
        if days <= 0:
            return 0
        from datetime import datetime, timedelta, timezone
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="milliseconds")
        n = self.db.one("SELECT COUNT(*) AS n FROM voice_segments WHERE created_at < ?", (cutoff,))["n"]
        if n:
            self.db.execute("DELETE FROM voice_segments WHERE created_at < ?", (cutoff,))
        self.db.execute("UPDATE voice_sessions SET status='ended', ended_at=? WHERE status='active' AND updated_at < ?",
                        (now_iso(), cutoff))
        return int(n)

    def _audit(self, rt: _Runtime, action: str, details: dict[str, Any]) -> None:
        if self.audit:
            self.audit.record(actor=rt.username, action=action, project_id=rt.project_id,
                              target=f"voice_session:{rt.id}", details=details)
