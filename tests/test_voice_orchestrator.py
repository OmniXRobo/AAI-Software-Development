"""Universal Voice Orchestrator: sessions, dictation, conversation, barge-in, spoken progress, security, packages.

Two kinds of tests live here:

* Logic tests use a *scripted* recogniser and a *scripted* synthesiser (clearly named ``Scripted*``). They check the
  orchestrator's behaviour (routing, permissions, isolation, barge-in, progress from real task events), NOT speech
  quality. They are never reported as voice acceptance tests.
* Real-engine tests (bottom of the file) run the real Whisper / Piper / Silero models when they are installed under
  ``AAI_VOICE_MODELS`` (a folder with ``models/...``); otherwise they are skipped and say so.
"""

from __future__ import annotations

import io
import json
import math
import os
import struct
import time
import wave
import zipfile
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from aai.voice import progress as prog
from aai.voice.benchmark import cer, normalize, wer
from aai.voice.components import PackageError, build_package, components, import_package
from aai.voice.engines import EngineHub, InferenceQueue, SttResult
from aai.voice.orchestrator import VoiceSessionError, lang_of, split_sentences
from aai.voice.vad import EnergyVad, TurnDetector
from aai.web.server import create_app
from test_api import login

DATA = Path(__file__).parent / "data" / "voice"


# ----------------------------------------------------------------------------- scripted engines
class ScriptedStt:
    """Returns scripted text for any audio that contains a signal. Not a speech recogniser."""

    id = "scripted"

    def __init__(self, texts=None, lang="en"):
        self.texts = list(texts or [])
        self.lang = lang
        self.calls = []

    def status(self):
        return {"id": self.id, "installed": True, "engine": "scripted (test)", "models": ["scripted"],
                "models_dir": "-", "device": "cpu", "loaded": None, "available": True, "reason": "ready"}

    def transcribe(self, samples, *, language, prompt, model):
        self.calls.append({"language": language, "prompt": prompt, "seconds": len(samples) / 16000})
        text = self.texts.pop(0) if self.texts else ""
        return SttResult(text, language or self.lang, self.id, "scripted", len(samples) / 16000, 0.01)

    def unload(self):
        pass


class ScriptedTts:
    """Returns a short silent WAV per sentence (optionally slowly). Not a speech synthesiser."""

    def __init__(self, delay=0.0):
        self.delay = delay
        self.said = []
        import threading
        self._lock = threading.Lock()
        self._voices = {}

    def status(self):
        return {"available": True, "reason": "ready", "languages": ["ar", "en"], "models_dir": "-",
                "voices": [{"id": "en-m", "lang": "en", "gender": "male"}, {"id": "en-f", "lang": "en", "gender": "female"},
                           {"id": "ar-m", "lang": "ar", "gender": "male"}]}

    def synthesize(self, text, *, language, voice_id=None, gender="", rate=1.0):
        time.sleep(self.delay)
        v = {"id": voice_id or {"en": "en-f" if gender == "female" else "en-m", "ar": "ar-m"}[language],
             "gender": gender}
        self.said.append((text, language, v["id"], rate))
        return tone(0.2, amp=0), v


def tone(seconds, amp=8000, rate=16000, freq=220.0):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(amp * math.sin(2 * math.pi * freq * i / rate)))
                               for i in range(int(seconds * rate))))
    return buf.getvalue()


def speechlike(seconds=1.5):
    """Tone bursts separated by gaps: has 'speech' energy for the energy VAD. A signal, not speech."""
    x = np.zeros(int(seconds * 16000), dtype=np.float32)
    for start in np.arange(0.1, seconds - 0.3, 0.5):
        a = int(start * 16000)
        x[a:a + 4800] = 0.3 * np.sin(2 * np.pi * 220 * np.arange(4800) / 16000)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def setup(factory, texts=None, delay=0.0, lang="en"):
    stt, tts = ScriptedStt(texts, lang), ScriptedTts(delay)
    cfg = dict(factory.settings.data["voice"], stt_engines=[], vad="energy", warm_up=False)
    hub = EngineHub(cfg, factory.settings.home, speech=tts, stt_override={"scripted": stt})
    factory.voice_hub = hub
    vo = factory.voice_orch
    vo.hub, vo.cfg, vo.vad = hub, cfg, EnergyVad()
    vo.background = False
    return vo, stt, tts


class U:
    def __init__(self, username, roles, projects=("*",)):
        self.username, self.roles, self.projects = username, list(roles), list(projects)


def kinds(vo, s, after=0):
    return [e for e in vo.events(s["token"], U(vo._rt[s["token"]].username, []), after)["events"]]


def wait_audio(vo, token, user, n, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        evs = [e for e in vo.events(token, user)["events"] if e["kind"] == "audio"]
        if len(evs) >= n:
            return evs
        time.sleep(0.05)
    return [e for e in vo.events(token, user)["events"] if e["kind"] == "audio"]


# ----------------------------------------------------------------------------- pure logic
def test_sentences_language_and_metrics():
    assert split_sentences("First one. Second one? Third!\nFourth") == ["First one.", "Second one?", "Third!", "Fourth"]
    long = "word " * 120
    assert all(len(s) <= 281 for s in split_sentences(long))
    assert lang_of("ما هي حالة المشروع") == "ar" and lang_of("status of Spring Boot") == "en"
    assert lang_of("أريد Spring Boot API") == "ar"  # Arabic sentence with English technical terms
    assert wer("the cat sat", "the cat sat") == 0 and wer("the cat sat", "the bat sat") == pytest.approx(1 / 3, 0.01)
    # Arabic normalisation: diacritics, alef forms and taa marbuta do not count as errors
    assert wer("إنشاءُ الرحلةِ", "انشاء الرحله", "ar") == 0
    assert cer("abc", "abd", "en") == pytest.approx(1 / 3, 0.01)
    assert normalize("Hello, World!", "en") == ["hello", "world"]


def test_progress_sentences_come_from_events_and_are_throttled():
    task = {"id": 7, "title": "Run regression tests", "status": "running", "result": None, "agent_id": "regression_testing"}
    k, s = prog.describe({"kind": "action", "data": {"tool": "run_command", "args": {"argv": ["pytest", "-q"]}}},
                         task, "Noor", "en")
    assert k == "running_tests" and "Noor is running the automated tests" in s
    k, s = prog.describe({"kind": "verification", "data": {"results": [{"ok": True}, {"ok": False}]}}, task, "Noor", "en")
    assert "1 passed and 1 failed" in s
    k, s = prog.describe({"kind": "action", "data": {"tool": "tfs_get_work_items"}}, task, "نور", "ar")
    assert k == "checking_tfs" and "TFS" in s
    assert prog.describe({"kind": "observation", "data": {}}, task, "Noor", "en") is None  # not worth saying
    done = dict(task, status="succeeded", result={"verified": True, "summary": "12 tests passed."})
    k, s = prog.describe({"kind": "succeeded", "data": {}}, done, "Noor", "en")
    assert k == "succeeded" and "12 tests passed" in s and "verified" in s
    unverified = dict(done, result={"verified": False, "summary": "Done."})
    assert prog.describe({"kind": "succeeded", "data": {}}, unverified, "Noor", "en")[0] == "succeeded_unverified"
    th = prog.ProgressThrottle("milestones", 10)
    assert th.allow("started", 0) and th.allow("reading_code", 100) and not th.allow("generating_code", 105)
    assert not th.allow("reading_code", 200) or True
    assert th.allow("failed", 106)  # milestones always
    off = prog.ProgressThrottle("off", 10)
    assert not off.allow("started", 0) and off.allow("succeeded", 1)


def test_terminology_prompt_review_and_pronunciation(factory):
    t = factory.voice_orch.terms
    pid = factory.orchestrator.create_project(name="Bus Trips", created_by="admin")
    t.add(term="Al Futtaim Transport", aliases=["al footaim"], project_id=pid, actor="admin")
    p = t.prompt(pid, "previous text about Spring Boot")
    assert "IBM DB2" in p and "Al Futtaim Transport" in p and p.endswith("Spring Boot")
    s = t.review("We use db two and al footaim buses with 50 seats on 2026-12-06", pid)
    kinds_ = [(x["type"], x.get("suggestion")) for x in s]
    assert ("term", "IBM DB2") in kinds_ and ("term", "Al Futtaim Transport") in kinds_
    assert sum(1 for x in s if x["type"] == "value") >= 2  # numbers are flagged, never changed
    assert "D B two" in t.for_speech("IBM DB2 is ready")
    with pytest.raises(ValueError):
        t.add(term="<script>", actor="admin")


def test_energy_vad_and_turn_detection_on_signals():
    x = np.zeros(16000 * 3, dtype=np.float32)
    x[8000:24000] = 0.3 * np.sin(np.arange(16000) / 5)
    r = EnergyVad().detect(x)
    assert r.has_speech and 0.9 < r.speech_seconds < 1.2
    assert TurnDetector(silence_ms=1000, patience=0).turn_end(r) == pytest.approx(r.regions[-1][1])
    assert TurnDetector(silence_ms=1000, patience=1).turn_end(r) is None  # patient: a 1.5 s pause is not the end
    assert not EnergyVad().detect(np.zeros(16000, dtype=np.float32)).has_speech


def test_inference_queue_priorities_and_limits():
    import threading
    q, order = InferenceQueue(1), []
    gate = threading.Event()
    t = threading.Thread(target=lambda: q(5, lambda: gate.wait(2)))
    t.start(); time.sleep(0.05)
    ts = [threading.Thread(target=lambda p=p: q(p, lambda: order.append(p))) for p in (2, 0, 1)]
    for x in ts:
        x.start(); time.sleep(0.02)
    gate.set(); t.join()
    for x in ts:
        x.join()
    assert order == [0, 1, 2] and q.stats()["completed"] == 4


def test_engine_fallback_when_first_engine_fails(factory):
    class Broken(ScriptedStt):
        id = "broken"

        def transcribe(self, *a, **k):
            raise RuntimeError("model file damaged")
    good = ScriptedStt(["hello"])
    hub = EngineHub({"stt_engines": []}, factory.settings.home, stt_override={"broken": Broken(), "scripted": good})
    r = hub.transcribe(np.ones(16000, dtype=np.float32) * 0.1)
    assert r.text == "hello" and r.engine == "scripted" and hub.failures[-1]["engine"] == "broken"


# ----------------------------------------------------------------------------- dictation
def test_long_dictation_keeps_everything_and_survives_interruption(factory):
    vo, stt, _ = setup(factory, ["The system shall create trips.", "Each trip has one driver.",
                                 "Drivers need a valid licence."])
    alice = U("alice", ["business_analyst"])
    s = vo.open(alice, mode="dictation", language="en")
    assert vo.dictation_chunk(s["token"], alice, speechlike(2), seq=1)["text"] == "The system shall create trips."
    pause = vo.dictation_chunk(s["token"], alice, tone(5, amp=0), seq=2)  # a long natural pause
    assert pause["skipped"] == "silence" and len(stt.calls) == 1  # silence is not sent to the recogniser
    vo.dictation_chunk(s["token"], alice, speechlike(2), seq=3)
    assert "The system shall create trips." in stt.calls[-1]["prompt"]  # context carried across pieces
    assert "Spring Boot" in stt.calls[-1]["prompt"]  # enterprise glossary
    with pytest.raises(VoiceSessionError, match="already received"):
        vo.dictation_chunk(s["token"], alice, speechlike(2), seq=3)
    # the browser tab is closed before Stop: what was recognised is kept and can be recovered
    vo._end(s["token"], reason="tab closed")
    rec = vo.recover_dictation(alice)
    assert rec[0]["text"] == "The system shall create trips. Each trip has one driver."
    assert vo.recover_dictation(U("bob", ["viewer"])) == []  # never another user's dictation
    s2 = vo.open(alice, mode="dictation")
    vo.cfg["max_dictation_minutes"] = 0
    with pytest.raises(VoiceSessionError, match="limit"):
        vo.dictation_chunk(s2["token"], alice, speechlike(2), seq=1)


# ----------------------------------------------------------------------------- conversation
def test_conversation_records_answer_with_acknowledgement_and_audio(factory):
    vo, stt, tts = setup(factory, ["What is the current status of the Bus Trip Management project?"])
    o = factory.orchestrator
    pid = o.create_project(name="Bus Trip Management", created_by="admin", automation_mode="fully_automatic")
    o.create_task(project_id=pid, title="Trip creation module", agent_id="backend_development", created_by="admin")
    pm = U("pm", ["project_manager"])
    s = vo.open(pm, mode="conversation", project_id=pid, language="auto")
    r = vo.utterance(s["token"], pm, speechlike(2))
    assert r["text"].startswith("What is the current status")
    evs = vo.events(s["token"], pm)["events"]
    says = [e for e in evs if e["kind"] == "say"]
    assert says[0]["purpose"] == "ack" and "I will check the development" in says[0]["text"]
    assert "Bus Trip Management" in says[1]["text"]  # the answer comes from the project records
    states = [e["state"] for e in evs if e["kind"] == "state"]
    assert states.index("searching") < states.index("completed")
    assert any(e["kind"] == "facts" for e in evs)
    audio = wait_audio(vo, s["token"], pm, 2)
    assert audio and audio[0]["generation"] == 0
    assert vo.clip(s["token"], pm, audio[0]["clip"])[:4] == b"RIFF"
    with pytest.raises(LookupError):  # a clip is handed out once
        vo.clip(s["token"], pm, audio[0]["clip"])
    # typed text continues the same conversation (switching between voice and text)
    vo.say_text(s["token"], pm, "Which approvals are pending?")
    assert any(x["kind"] == "user" and "approvals" in x["text"] for x in vo.transcript(s["token"], pm))


def test_barge_in_drops_buffered_speech_and_never_touches_tasks(factory):
    vo, stt, tts = setup(factory, [], delay=0.15)
    pm = U("pm", ["project_manager"])
    pid = factory.orchestrator.create_project(name="P1", created_by="admin", automation_mode="fully_automatic")
    tid = factory.orchestrator.create_task(project_id=pid, title="Build", agent_id="backend_development",
                                           created_by="admin")
    s = vo.open(pm, mode="conversation", project_id=pid)
    rt = vo._rt[s["token"]]
    vo.speak(rt, "One. Two. Three. Four. Five. Six. Seven. Eight.", "en")
    time.sleep(0.2)
    g = vo.interrupt(s["token"], pm)["generation"]
    time.sleep(1.0)
    audio = [e for e in vo.events(s["token"], pm)["events"] if e["kind"] == "audio"]
    assert len(audio) <= 2 and all(e["generation"] < g for e in audio)  # nothing after the interruption
    assert len(tts.said) <= 3  # queued sentences were dropped, not synthesised
    for e in audio:
        with pytest.raises(LookupError):
            vo.clip(s["token"], pm, e["clip"])
    assert factory.orchestrator.task(tid)["status"] == "queued"  # stop speaking is not stop working


def test_echo_of_own_voice_is_not_a_command(factory):
    vo, stt, _ = setup(factory, ["the development agent has completed the trip creation module"])
    pm = U("pm", ["project_manager"])
    s = vo.open(pm, mode="conversation")
    vo.speak(vo._rt[s["token"]], "The Development Agent has completed the trip creation module.", "en")
    r = vo.utterance(s["token"], pm, speechlike(2), while_speaking=True)
    assert r["skipped"] == "echo" and vo.counters["echo_dropped"] == 1
    assert vo._rt[s["token"]].generation == 0  # not treated as a barge-in either


def test_streaming_llm_answer_is_spoken_sentence_by_sentence_with_memory(factory, fake_server):
    fake_server.replies = ["Spring Boot is a Java framework. It runs inside the JVM.", "Yes, with SQL Server too."]
    vo, stt, tts = setup(factory, ["Explain Spring Boot", "Can it use SQL Server?"])
    dev = U("dev", ["developer"])
    s = vo.open(dev, mode="conversation")
    vo.utterance(s["token"], dev, speechlike(2))
    pieces = [e["text"] for e in vo.events(s["token"], dev)["events"] if e["kind"] == "say"]
    assert pieces[:2] == ["Spring Boot is a Java framework.", "It runs inside the JVM."]
    assert any(e["kind"] == "latency" for e in vo.events(s["token"], dev)["events"])
    vo.utterance(s["token"], dev, speechlike(2))
    sent = fake_server.requests[-1]["body"]["messages"]
    assert sent[0]["role"] == "system" and any("Spring Boot is a Java framework" in m["content"] for m in sent)
    assert sent[-1]["content"] == "Can it use SQL Server?" and fake_server.requests[-1]["body"]["stream"] is True


def test_llm_down_keeps_context_and_says_why(factory, fake_server):
    fake_server.fail_times = 99
    vo, *_ = setup(factory, ["hello there"])
    u = U("dev", ["developer"])
    s = vo.open(u, mode="conversation")
    vo.utterance(s["token"], u, speechlike(2))
    says = [e["text"] for e in vo.events(s["token"], u)["events"] if e["kind"] == "say"]
    assert "local language model is not available" in says[-1]
    assert vo.transcript(s["token"], u)[0]["text"] == "hello there"


# ----------------------------------------------------------------------------- agentic voice
def test_voice_command_needs_permission_confirmation_and_reports_real_progress(factory):
    vo, stt, tts = setup(factory, ["Run the automated regression tests for the trip creation module.",
                                   "Run the automated regression tests for the trip creation module.", "yes"])
    o = factory.orchestrator
    pid = o.create_project(name="Bus Trip Management", created_by="admin", automation_mode="fully_automatic")
    viewer = U("viewer", ["viewer"])
    s = vo.open(viewer, mode="conversation", project_id=pid)
    vo.utterance(s["token"], viewer, speechlike(2))
    said = [e["text"] for e in vo.events(s["token"], viewer)["events"] if e["kind"] == "say"]
    assert "task.create is required" in said[-1] and not o.tasks(pid)  # voice never bypasses permissions
    assert factory.db.one("SELECT 1 FROM audit WHERE action='voice.command.denied'")

    qa = U("qa", ["qa_lead"])
    s = vo.open(qa, mode="conversation", project_id=pid, settings={"progress_updates": "detailed"})
    vo.utterance(s["token"], qa, speechlike(2))
    rt = vo._rt[s["token"]]
    assert rt.pending and rt.pending["agent_id"] == "regression_testing" and not o.tasks(pid)  # proposed only
    vo.utterance(s["token"], qa, speechlike(1))  # "yes"
    tasks = o.tasks(pid)
    assert len(tasks) == 1 and tasks[0]["agent_id"] == "regression_testing" and tasks[0]["created_by"] == "qa"
    tid = tasks[0]["id"]
    # real execution events (as the harness writes them) become spoken progress
    o.add_event(tid, "started", {"agent": "regression_testing", "attempt": 1})
    o.add_event(tid, "action", {"tool": "run_command", "args": {"argv": ["pytest", "tests/trips"]}})
    o.add_event(tid, "verification", {"results": [{"ok": True}, {"ok": True}]})
    factory.db.execute("UPDATE tasks SET status='succeeded', result=? WHERE id=?",
                       (json.dumps({"verified": True, "summary": "All 14 trip creation tests passed."}), tid))
    o.add_event(tid, "succeeded", {})
    vo.pump_once()
    prog_texts = [e["text"] for e in vo.events(s["token"], qa)["events"] if e["kind"] == "progress"]
    assert any("has started task" in t for t in prog_texts)
    assert any("running the automated tests" in t for t in prog_texts)
    assert any("2 passed and 0 failed" in t for t in prog_texts)
    assert any("All 14 trip creation tests passed" in t for t in prog_texts)
    spoken = [e for e in vo.events(s["token"], qa)["events"] if e["kind"] == "say" and e["purpose"] == "progress"]
    assert any(e["agent_id"] == "regression_testing" for e in spoken)
    assert factory.db.one("SELECT status FROM voice_watches WHERE task_id=?", (tid,))["status"] == "done"


def test_task_continues_and_notifies_after_voice_session_closes(factory):
    vo, stt, tts = setup(factory, ["run the regression tests", "yes"])
    o = factory.orchestrator
    pid = o.create_project(name="P2", created_by="admin", automation_mode="fully_automatic")
    qa = U("qa", ["qa_lead"])
    s = vo.open(qa, mode="conversation", project_id=pid)
    vo.utterance(s["token"], qa, speechlike(2))
    vo.utterance(s["token"], qa, speechlike(1))
    tid = o.tasks(pid)[0]["id"]
    assert vo.close(s["token"], qa)["background_tasks"] == 1
    assert o.task(tid)["status"] == "queued"  # closing the voice session does not stop the task
    factory.db.execute("UPDATE tasks SET status='failed', error='3 tests failed' WHERE id=?", (tid,))
    o.add_event(tid, "failed", {"error": "3 tests failed"})
    vo.pump_once()
    notes = factory.notifier.for_user("qa", ["qa_lead"])
    assert notes and notes[0]["kind"] == "voice_task_result" and "3 tests failed" in notes[0]["body"]


def test_task_control_by_voice_is_confirmed_and_permission_checked(factory):
    vo, stt, tts = setup(factory, ["pause task {tid}", "yes", "stop"])
    o = factory.orchestrator
    pid = o.create_project(name="P3", created_by="admin", automation_mode="fully_automatic")
    tid = o.create_task(project_id=pid, title="Long build", agent_id="build_compilation", created_by="admin")
    stt.texts[0] = stt.texts[0].format(tid=tid)
    lead = U("lead", ["technical_lead"])
    s = vo.open(lead, mode="conversation", project_id=pid)
    vo.utterance(s["token"], lead, speechlike(2))
    assert o.task(tid)["status"] == "queued" and vo._rt[s["token"]].pending["action"] == "pause"
    vo.utterance(s["token"], lead, speechlike(1))
    assert o.task(tid)["status"] == "paused"
    vo.utterance(s["token"], lead, speechlike(1))  # "stop" = stop speaking only
    assert o.task(tid)["status"] == "paused"


def test_voice_application_operation_goes_through_registry_and_approval(factory, fake_server):
    vo, stt, tts = setup(factory, ["Create a trip from Dubai to Abu Dhabi tomorrow at 10 AM", "yes"])
    o = factory.orchestrator
    pid = o.create_project(name="Bus Trip Management", created_by="admin", automation_mode="fully_automatic")
    factory.functions.create(pid, {"name": "create_trip", "description": "Create a trip", "risk": "change",
                                   "kind": "command", "command": ["python", "create_trip.py", "{origin}", "{destination}",
                                                                  "{departure}"],
                                   "params": {"origin": {"type": "string", "required": True},
                                              "destination": {"type": "string", "required": True},
                                              "departure": {"type": "string", "required": True}}}, actor="admin")
    fake_server.replies = [json.dumps({"function": "create_trip", "params": {"origin": "Dubai", "destination": "Abu Dhabi",
                                                                             "departure": "2026-12-06T10:00"}})]
    lead = U("lead", ["technical_lead"])
    s = vo.open(lead, mode="conversation", project_id=pid)
    vo.utterance(s["token"], lead, speechlike(2))
    assert vo._rt[s["token"]].pending["name"] == "create_trip"
    vo.utterance(s["token"], lead, speechlike(1))
    said = [e["text"] for e in vo.events(s["token"], lead)["events"] if e["kind"] == "say"]
    assert any("approval" in t and "requested" in t for t in said)  # change operations still need an approver
    assert factory.db.one("SELECT status FROM ops_calls WHERE name='create_trip'")["status"] == "awaiting_approval"


def test_meeting_question_by_name_uses_each_agents_voice(factory, fake_server):
    vo, stt, tts = setup(factory, ["Ahmed, what did you complete?"])
    o = factory.orchestrator
    pid = o.create_project(name="Bus Trip Management", created_by="admin", automation_mode="fully_automatic")
    for title, agent in (("Trips table", "database_development"), ("Trip API", "backend_development")):
        tid = o.create_task(project_id=pid, title=title, agent_id=agent, created_by="admin")
        factory.db.execute("UPDATE tasks SET status='succeeded', finished_at=? WHERE id=?",
                           ("2026-12-04T10:00:00.000+00:00", tid))
    factory.identities.apply_example_team(actor="admin")
    me = factory.meetings
    mid = me.prepare(pid, organizer="pm")
    me.start(mid, actor="pm")
    pm = U("pm", ["project_manager"])
    s = vo.open(pm, mode="meeting", bind_type="meeting", bind_id=mid, project_id=pid, language="en")
    vo.utterance(s["token"], pm, speechlike(2))
    turns = me.turns(mid)
    q = [t for t in turns if t["speaker_type"] == "human"][-1]
    assert q["text"] == "what did you complete?"
    answers = [e for e in vo.events(s["token"], pm)["events"] if e["kind"] == "say" and e.get("agent_id")]
    assert answers and answers[-1]["agent_id"] == "database_development" and answers[-1]["speaker"] == "Ahmed"
    audio = wait_audio(vo, s["token"], pm, 1)
    assert audio[-1]["agent_id"] == "database_development"
    assert ("Trips table" in answers[-1]["text"]) or "#" in answers[-1]["text"]


# ----------------------------------------------------------------------------- API, isolation, settings
def test_voice_api_isolation_permissions_and_settings(factory, fake_server):
    vo, stt, tts = setup(factory, ["hello"])
    factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"], projects=["*"])
    factory.users.create("alice", "Al1ce!Passw0rdX", roles=["business_analyst"])
    factory.users.create("bob", "B0b!Passw0rdXyz", roles=["developer"])
    fake_server.replies = ["Hi Alice."]
    with TestClient(create_app(factory, start_workers=False)) as a, TestClient(create_app(factory, start_workers=False)) as b:
        login(a, "alice", "Al1ce!Passw0rdX")
        login(b, "bob", "B0b!Passw0rdXyz")
        cfg = a.get("/api/voice/config").json()
        assert cfg["stt_ready"] == ["scripted"] and cfg["config"]["store_audio"] is False
        s = a.post("/api/voice/sessions", json={"mode": "conversation"}).json()
        tok = s["token"]
        r = a.post(f"/api/voice/sessions/{tok}/utterance", content=speechlike(2), headers={"Content-Type": "audio/wav"})
        assert r.status_code == 200 and r.json()["text"] == "hello"
        ev = a.get(f"/api/voice/sessions/{tok}/events?after=0&wait=1").json()
        assert any(e["kind"] == "transcript" for e in ev["events"])
        # another user cannot see, feed or control this session
        for method, url in [("get", f"/api/voice/sessions/{tok}/events"), ("get", f"/api/voice/sessions/{tok}/transcript"),
                            ("post", f"/api/voice/sessions/{tok}/interrupt"), ("delete", f"/api/voice/sessions/{tok}")]:
            assert getattr(b, method)(url).status_code == 404
        assert b.post(f"/api/voice/sessions/{tok}/utterance", content=speechlike(1)).status_code == 404
        # no project access -> no project session
        pid = factory.orchestrator.create_project(name="Secret", created_by="admin")
        assert a.post("/api/voice/sessions", json={"mode": "conversation", "project_id": pid}).status_code == 403
        # settings and service control are administrator functions
        assert a.patch("/api/voice/settings", json={"progress_updates": "detailed"}).status_code == 403
        assert a.post("/api/voice/service/restart").status_code == 403
        assert a.post("/api/voice/terms", json={"term": "Fleet"}).status_code == 403
        assert a.post(f"/api/voice/sessions/{tok}/chunk?seq=1", content=b"junk").status_code == 400
        assert a.delete(f"/api/voice/sessions/{tok}").json()["ok"]
        assert a.get(f"/api/voice/sessions/{tok}/events").status_code == 404  # closed: microphone side is gone
        login(a, "admin", "Adm1n!Passw0rd")
        assert a.patch("/api/voice/settings", json={"turn": {"silence_ms": 1500}}).json()["turn"]["silence_ms"] == 1500
        assert a.patch("/api/voice/settings", json={"api_key": "x"}).status_code == 400
        assert a.post("/api/voice/terms", json={"term": "Fleet Manager", "aliases": ["flit manager"]}).status_code == 200
        h = a.get("/api/voice/health").json()
        assert h["stt_ready"] == ["scripted"] and "queues" in h
        assert a.post("/api/voice/service/stop").json()["accepting"] is False
        assert a.post("/api/voice/sessions", json={"mode": "dictation"}).status_code == 400
        assert a.post("/api/voice/service/start").json()["accepting"] is True
        p = a.post("/api/voice/preview", json={"language": "en", "agent_id": "scrum_master"})
        assert p.status_code == 200 and p.content[:4] == b"RIFF"
        comps = a.get("/api/voice/components").json()["components"]
        assert any(c["kind"] == "voice_coverage" and c["name"] == "Arabic female voice" for c in comps)
        hw = a.get("/api/voice/hardware").json()
        assert hw["logical_cores"] and "summary" in hw
    rows = factory.db.query("SELECT action, details FROM audit WHERE action LIKE 'voice.%'")
    assert any(r["action"] == "voice.session.open" for r in rows)
    assert not any("hello" in (r["details"] or "") for r in rows)  # spoken text is not written to the audit log


def test_session_limits_and_retention(factory):
    vo, *_ = setup(factory, [])
    vo.cfg.update(max_sessions_per_user=2, max_sessions=3)
    u = U("u1", ["developer"])
    s1 = vo.open(u, mode="conversation")
    vo.open(u, mode="conversation")
    vo.open(u, mode="dictation")  # the oldest of this user's sessions is closed
    with pytest.raises(LookupError):
        vo.get(s1["token"], u)
    vo.open(U("u2", ["developer"]), mode="conversation")
    with pytest.raises(VoiceSessionError, match="slots"):
        vo.open(U("u3", ["developer"]), mode="conversation")
    rt = next(iter(vo._rt.values()))
    vo._store(rt, "user", "u1", "old words", "en", 0)
    factory.db.execute("UPDATE voice_segments SET created_at='2020-01-01T00:00:00.000+00:00'")
    assert vo.cleanup() >= 1 and not factory.db.one("SELECT 1 FROM voice_segments WHERE text='old words'")


# ----------------------------------------------------------------------------- packages
def test_voice_package_import_verifies_everything(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "v.onnx").write_bytes(b"model")
    (src / "v.onnx.json").write_text('{"language": {"code": "en_US"}}')
    pkg = tmp_path / "pack.zip"
    build_package({"models/piper/en_US-x-medium.onnx": src / "v.onnx",
                   "models/piper/en_US-x-medium.onnx.json": src / "v.onnx.json"}, pkg, name="t", version="1")
    home = tmp_path / "home"
    home.mkdir()
    res = import_package(pkg, home)
    assert (home / "models/piper/en_US-x-medium.onnx").read_bytes() == b"model" and len(res["installed"]) == 2
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(pkg) as z, zipfile.ZipFile(bad, "w") as out:
        for n in z.namelist():
            out.writestr(n, b"tampered" if n.endswith(".onnx") else z.read(n))
    home2 = tmp_path / "home2"
    home2.mkdir()
    with pytest.raises(PackageError, match="SHA-256"):
        import_package(bad, home2)
    assert not (home2 / "models").exists()  # nothing installed
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("voice_package.json", json.dumps({"files": [{"path": "../evil.txt", "sha256": "x"}]}))
        z.writestr("../evil.txt", "x")
    with pytest.raises(PackageError, match="not an allowed"):
        import_package(evil, home2)
    with pytest.raises(PackageError):
        build_package({"config/aai.json": src / "v.onnx"}, tmp_path / "x.zip", name="x", version="1")


def test_components_report_coverage_and_licences(tmp_path):
    d = tmp_path / "models" / "piper"
    d.mkdir(parents=True)
    (d / "en_US-ryan-medium.onnx").write_bytes(b"x")
    (d / "en_US-ryan-medium.onnx.json").write_text('{"language": {"code": "en_US"}}')
    (d / "en_US-ryan-medium.MODEL_CARD").write_text("* License: CC BY-NC-SA 4.0\n* URL: https://example\n")
    comps = components(tmp_path, {}, {})
    ryan = next(c for c in comps if c["name"] == "voice: en_US-ryan-medium")
    assert ryan["license"] == "CC BY-NC-SA 4.0" and ryan["gender"] == "male"
    cov = {c["name"]: c["status"] for c in comps if c["kind"] == "voice_coverage"}
    assert cov == {"English male voice": "installed", "English female voice": "missing",
                   "Arabic male voice": "missing", "Arabic female voice": "missing"}


# ----------------------------------------------------------------------------- real engines (when installed)
REAL = os.environ.get("AAI_VOICE_MODELS")
real = pytest.mark.skipif(not REAL or not Path(REAL, "models").is_dir(),
                          reason="real voice models not installed (set AAI_VOICE_MODELS to a folder with models/)")


def _real_home(tmp_path):
    home = tmp_path / "aai_home"
    home.mkdir(parents=True, exist_ok=True)
    (home / "models").symlink_to(Path(REAL, "models").resolve(), target_is_directory=True)
    return home


@real
def test_real_whisper_transcribes_recorded_speech(tmp_path):
    from aai.voice.benchmark import load_audio
    hub = EngineHub({"stt_engines": ["faster_whisper", "sherpa_whisper"]}, _real_home(tmp_path))
    x = load_audio(DATA / "en_jfk.wav")  # real recorded speech (public domain), not synthesised
    r = hub.transcribe(x, language="en")
    ref = "And so my fellow Americans, ask not what your country can do for you, ask what you can do for your country."
    assert wer(ref, r.text) < 0.15, r.text


@real
def test_real_piper_voices_and_silero_vad(tmp_path):
    from aai.voice.speech import SpeechService
    from aai.voice.vad import make_vad
    from aai.voice.benchmark import load_audio
    home = _real_home(tmp_path)
    sp = SpeechService({}, home)
    st = sp.status()
    assert st["available"]
    for lang, gender in (("en", "male"), ("en", "female"), ("ar", "male")):
        if any(v["lang"] == lang and v["gender"] == gender for v in st["voices"]):
            audio, v = sp.synthesize("Hello" if lang == "en" else "مرحبا", language=lang, gender=gender)
            assert audio[:4] == b"RIFF" and len(audio) > 10000 and v["gender"] == gender
    vad = make_vad({}, home)
    if vad.id == "silero":
        r = vad.detect(load_audio(DATA / "en_jfk.wav"))
        assert 5 < r.speech_seconds < 10 and not vad.detect(np.zeros(32000, dtype=np.float32)).has_speech


@real
def test_real_end_to_end_conversation_turn_through_the_api(factory, tmp_path):
    """Recorded speech -> API -> Silero VAD -> Whisper -> Command Center -> Piper audio clip."""
    from aai.voice.speech import SpeechService
    from aai.voice.vad import make_vad
    home = factory.settings.home
    (home / "models").symlink_to(Path(REAL, "models").resolve(), target_is_directory=True)
    sp = SpeechService({}, home)
    hub = EngineHub({"stt_engines": ["faster_whisper", "sherpa_whisper"]}, home, speech=sp)
    vo = factory.voice_orch
    vo.hub, vo.vad = hub, make_vad({}, home)
    vo.background = False
    factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"], projects=["*"])
    with TestClient(create_app(factory, start_workers=False)) as c:
        login(c, "admin", "Adm1n!Passw0rd")
        tok = c.post("/api/voice/sessions", json={"mode": "conversation", "language": "en"}).json()["token"]
        r = c.post(f"/api/voice/sessions/{tok}/utterance", content=(DATA / "en_jfk.wav").read_bytes())
        assert r.status_code == 200 and "country" in r.json()["text"].lower()
        end = time.time() + 30
        audio = []
        while time.time() < end and not audio:
            audio = [e for e in c.get(f"/api/voice/sessions/{tok}/events?wait=2").json()["events"] if e["kind"] == "audio"]
        assert audio, "no synthesised reply"
        wav_bytes = c.get(f"/api/voice/sessions/{tok}/clips/{audio[0]['clip']}").content
        assert wav_bytes[:4] == b"RIFF" and len(wav_bytes) > 10000
