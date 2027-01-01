"""AAI with AAI Commander running for tests in a browser and for the pictures of the manuals: the real server with its workers,
orchestrator and Commander. Scripted are only the language model, the speech recognition and, without installed voices, the voice."""

from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any

import uvicorn
from conftest import FakeModelServer, act, make_settings

from test_commander import Agents
from test_voice_orchestrator import EngineHub, EnergyVad, ScriptedStt, tone

PW = "Str0ng!Passw0rd"
PASSED = [act("run_command", argv=[sys.executable, "-c", "print('12 passed')"]), act("finish", summary="12 tests ran on sign-in, products and the cart.\nRESULT: PASSED")]


class Voices:
    """A tone for every sentence: tests see that answers are played, they do not hear them."""

    def __init__(self, seconds: float = 2.0) -> None:
        self.seconds, self.said = seconds, []

    def status(self) -> dict[str, Any]:
        return {"available": True, "reason": "ready", "languages": ["ar", "en"], "models_dir": "-", "voices": [{"id": "en-f", "name": "Lena", "lang": "en", "language": "en", "gender": "female"},
                {"id": "ar-m", "name": "Karim", "lang": "ar", "language": "ar", "gender": "male"}]}

    def synthesize(self, text: str, *, language: str, voice_id: str | None = None, gender: str = "", rate: float = 1.0):
        self.said.append((text, language))
        return tone(self.seconds, amp=200), {"id": voice_id or {"en": "en-f", "ar": "ar-m"}[language], "gender": gender}


class Live:
    def __init__(self, home: Path, *, said: list[str] | None = None, lang: str = "en", voice: bool = True, pause: float = 0.0) -> None:
        from aai.app import Factory
        from aai.llm.gateway import Gateway
        from aai.voice.online import OnlineSpeech
        from aai.web.server import create_app
        self.model, self.pause = FakeModelServer(), pause
        settings = make_settings(home, workers={"count": 3, "poll_seconds": 0.1}, pipeline={"poll_seconds": 0.5})
        gw = Gateway(settings.data["llm"], None, transports={"ep1": self.model.transport()})
        self.f = f = Factory(settings, gateway=gw, password_iterations=1000)
        gw.db = f.db
        self.agents = Agents(self.model)
        answer = self.model.replies
        self.model.replies = lambda body: (time.sleep(self.pause if not body["messages"][0]["content"].startswith("You are AAI Commander") else 0), answer(body))[1]
        f.commander.watch.patience = 0
        self.voices = Voices()
        if voice:
            cfg = dict(f.settings.data["voice"], stt_engines=[], vad="energy", warm_up=False)
            f.voice_hub = EngineHub(cfg, f.settings.home, speech=self.voices, stt_override={"scripted": ScriptedStt(said, lang)})
            f.voice_hub.add_online(OnlineSpeech(f.settings, f.secrets, f.audit))
            f.voice_orch.hub, f.voice_orch.cfg, f.voice_orch.vad = f.voice_hub, cfg, EnergyVad()
        self.user = f.users.create("boss", PW, display_name="Amina Saleh", roles=["administrator"], projects=["*"])
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.base = f"http://127.0.0.1:{port}"
        self.server = uvicorn.Server(uvicorn.Config(create_app(f), port=port, log_level="error"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.05)

    def project(self, name: str = "Gold Shop") -> int:
        pid = self.f.orchestrator.create_project(name=name, created_by="boss", automation_mode="fully_automatic")
        ws = self.f.orchestrator.workspace(pid)
        ws.mkdir(parents=True, exist_ok=True)
        (ws / "app.py").write_text("print('shop')\n")
        return pid

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(20)
        self.f.db.close()
