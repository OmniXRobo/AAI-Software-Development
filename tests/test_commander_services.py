"""The services of AAI Commander through the API: who may see what, attachments, online speech, and the Help and Learning Centre."""

import io
import json
import zipfile
from pathlib import Path

import httpx
import numpy as np
import pytest

from aai.commander import library
from aai.voice.engines import EngineError
from aai.voice.online import SECRET, OnlineSpeech
from test_api import client, login  # noqa: F401 - the fixture

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\n%%EOF\n"
MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00" * 64


@pytest.fixture
def admin(client):  # noqa: F811
    login(client, "admin", "Adm1n!Passw0rd")
    return client


def talk(c, **kw):
    return c.post("/api/commander/conversations", json=kw).json()["id"]


# ------------------------------------------------------------------ rights
def test_a_conversation_belongs_to_one_person_and_projects_stay_closed(admin, factory):
    pid = factory.orchestrator.create_project(name="Secret plan", created_by="admin")
    cid = talk(admin, project_id=pid)
    admin.post(f"/api/commander/conversations/{cid}/messages", json={"text": "Show the project status"})
    login(admin, "dev", "Dev3loper!Pass")
    assert admin.get(f"/api/commander/conversations/{cid}").status_code == 404
    assert admin.post(f"/api/commander/conversations/{cid}/messages", json={"text": "x"}).status_code == 404
    assert admin.post("/api/commander/conversations", json={"project_id": pid}).status_code == 403
    for path in ("status", "messages", "instructions"):
        assert admin.get(f"/api/projects/{pid}/commander/{path}").status_code == 403
    assert admin.get("/api/commander/providers").status_code == 403 and admin.post("/api/library/scan", json={}).status_code == 403
    assert admin.post("/api/library/files?name=a.pdf", content=PDF).status_code == 403
    assert "Secret plan" not in admin.get("/api/commander").text


def test_writes_need_the_token_of_the_page(admin):
    admin.headers.pop("X-CSRF-Token")
    assert admin.post("/api/commander/conversations", json={}).status_code == 403


def test_a_viewer_may_ask_and_not_change(admin, factory):
    pid = factory.orchestrator.create_project(name="Shop", created_by="admin")
    factory.users.update(factory.db.one("SELECT id FROM users WHERE username='viewer'")["id"], projects=[pid])
    login(admin, "viewer", "V1ewer!OnlyPass")
    cid = talk(admin, project_id=pid)
    for text in ("Show the project status", "Fix the login issue."):
        admin.post(f"/api/commander/conversations/{cid}/messages", json={"text": text})
        factory.commander.process_waiting()
        factory.commander.tick()
    said = [m["text"] for m in admin.get(f"/api/commander/conversations/{cid}").json()["messages"] if m["author"] == "commander"]
    for o in factory.commander.store.orders(conversation_id=cid, status=("waiting_confirmation",)):
        admin.post(f"/api/commander/orders/{o['id']}/decision", json={"accept": True})
    factory.commander.tick()
    assert "Shop" in said[0] and not factory.db.one("SELECT id FROM tasks WHERE project_id=?", (pid,))


# ------------------------------------------------------------------ attachments
def test_attached_files_are_read_and_checked(admin, factory):
    cid = talk(admin)
    doc = io.BytesIO()
    with zipfile.ZipFile(doc, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>A room costs AED 320.75.</w:t></w:r></w:p></w:document>')
    up = lambda name, data: admin.post(f"/api/commander/conversations/{cid}/files", params={"name": name}, content=data)  # noqa: E731
    a = up("rooms.docx", doc.getvalue()).json()
    logo = up("../../logo.png", b"\x89PNG\r\n\x1a\n" + b"0" * 40).json()
    assert a["characters"] == 24 and "/" not in logo["name"] and ".." not in logo["name"]
    assert up("run.exe", b"MZ").status_code == 400 and up("fake.pdf", b"hello").status_code == 400
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w") as z:
        z.writestr("word/document.xml", '<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>')
    assert up("bomb.docx", bomb.getvalue()).status_code == 400
    admin.post(f"/api/commander/conversations/{cid}/messages", json={"text": "Create a hotel booking website with the attached prices and logo.", "files": [a["id"], logo["id"]]})
    factory.commander.process_waiting()
    assert "AED 320.75" in json.dumps(admin.get(f"/api/commander/conversations/{cid}/instructions").json()["brief"]["body"])
    factory.commander.tick()
    o = factory.commander.store.orders(conversation_id=cid)[-1]
    r = admin.post(f"/api/commander/orders/{o['id']}/decision", json={"accept": True})
    assert r.status_code == 200, r.text
    factory.commander.tick()
    pid = factory.commander.store.order(o["id"])["project_id"]
    assert [p.name for p in (factory.orchestrator.workspace(pid) / "docs/aai/commander/files").iterdir() if p.suffix == ".png"]


# ------------------------------------------------------------------ online speech
def service(factory, answer):
    seen = []

    def handler(r):
        seen.append(r)
        return answer(r)
    factory.settings.update({"speech_online": {"enabled": True, "base_url": "https://speech.example.com"}, "llm": {"allowed_hosts": ["127.0.0.1", "speech.example.com"]}})
    factory.secrets.set(SECRET, "sk-test-777")
    s = OnlineSpeech(factory.settings, factory.secrets, factory.audit, transport=httpx.MockTransport(handler))
    factory.voice_hub.add_online(s)
    return s, seen


def test_online_speech_is_off_until_it_is_switched_on_approved_and_has_a_key(factory):
    s = OnlineSpeech(factory.settings, factory.secrets, factory.audit)
    assert s.problem() == "turned off by the administrator"
    factory.settings.update({"speech_online": {"enabled": True, "base_url": "https://speech.example.com"}})
    assert "not an approved host" in s.problem()
    factory.settings.update({"llm": {"allowed_hosts": ["127.0.0.1", "speech.example.com"]}})
    assert s.problem() == "no API key is set"
    factory.settings.update({"speech_online": {"base_url": "http://speech.example.com"}})
    assert "https" in s.problem()
    with pytest.raises(EngineError):
        s.synthesize("Hello", language="en")


def test_online_speech_hears_and_speaks_after_the_local_engines(factory):
    s, seen = service(factory, lambda r: httpx.Response(200, json={"text": " السعر 25 درهم "}) if "transcriptions" in r.url.path else httpx.Response(200, content=b"RIFFxxxxWAVE"))
    r = factory.voice_hub.transcribe(np.ones(16000, dtype=np.float32) * 0.1, language="ar")
    assert r.text == "السعر 25 درهم" and r.engine == "online"
    audio, v = factory.voice_hub.synthesize("مرحبا", language="ar")
    assert audio.startswith(b"RIFF") and v["id"].startswith("online:") and seen[0].headers["authorization"] == "Bearer sk-test-777"
    log = json.dumps(factory.db.query("SELECT details FROM audit WHERE action LIKE 'voice.online%'"), ensure_ascii=False)
    assert "درهم" not in log and "مرحبا" not in log and "sk-test" not in log


def test_online_errors_never_repeat_the_key(factory):
    s, _ = service(factory, lambda r: httpx.Response(401, text="bad key sk-test-777"))
    with pytest.raises(EngineError) as e:
        s.synthesize("Hello", language="en")
    assert "refuses the API key" in str(e.value) and "777" not in str(e.value)


def test_the_administrator_sets_the_services_and_the_key_never_comes_back(admin, factory):
    r = admin.patch("/api/commander/providers", json={"online": {"enabled": True, "base_url": "https://speech.example.com", "api_key": "sk-test-777", "approve_host": True}})
    assert r.status_code == 200 and r.json()["online"]["key_set"] and r.json()["online"]["ready"]
    assert "sk-test-777" not in r.text + admin.get("/api/commander/providers").text + admin.get("/api/settings").text
    assert "sk-test-777" not in (Path(factory.settings.home) / "config.json").read_text("utf-8") if (Path(factory.settings.home) / "config.json").exists() else True
    for bad in ("http://speech.example.com", "https://me:pw@speech.example.com", "file:///etc/passwd"):
        assert admin.patch("/api/commander/providers", json={"online": {"base_url": bad}}).status_code == 400
    assert admin.patch("/api/commander/providers", json={"route": ["nobody"]}).status_code == 400
    assert admin.patch("/api/commander/providers", json={"route": ["m1"], "recognition": {"language": "ar"}, "speech": {"rate": 1.2}}).json()["llm"]["route"] == ["m1"]
    assert admin.post("/api/commander/providers/llm/test", json={}).json()["ok"]
    factory.voice_hub.online.transport = httpx.MockTransport(lambda r: httpx.Response(503))
    assert not admin.post("/api/commander/providers/stt/test", json={}).json()["ok"]  # nothing is installed here


# ------------------------------------------------------------------ Help and Learning Centre
def test_manuals_and_videos_are_found_opened_and_kept_apart(admin, factory, monkeypatch, tmp_path):
    monkeypatch.setattr(library, "SHIPPED", tmp_path)
    monkeypatch.setattr(library, "DOCS", tmp_path)
    (tmp_path / "manual.en.pdf").write_bytes(PDF)
    (tmp_path / "catalog.json").write_text(json.dumps([{"file": "manual.en.pdf", "title": "User manual", "language": "en", "module": "commander", "pages": {"commander": 3}},
                                                       {"file": "../secret.pdf", "title": "no"}]))
    (tmp_path.parent / "secret.pdf").write_bytes(PDF)
    pid = factory.orchestrator.create_project(name="Shop", created_by="admin")
    help_ = factory.orchestrator.workspace(pid) / "help/ar"
    help_.mkdir(parents=True)
    (help_ / "USER_MANUAL.pdf").write_bytes(PDF)
    (help_ / "manual.mp4").write_bytes(MP4)
    (help_ / "manual.vtt").write_text("WEBVTT\n\n1\n00:00:00.000 --> 00:00:01.000\nمرحبا\n", encoding="utf-8")
    admin.post("/api/library/scan", json={})
    d = admin.get("/api/library").json()
    assert {(x["title"], x["kind"], x["language"]) for x in d["items"]} == {("User manual", "manual", "en"), ("Shop: دليل المستخدم", "manual", "ar"), ("Shop: فيديو التدريب", "video", "ar")}
    assert d["folder"].endswith("library")
    manual, video = (next(x for x in d["items"] if x["title"] == t) for t in ("User manual", "Shop: فيديو التدريب"))
    r = admin.get(f"/api/library/{manual['id']}/file")
    assert r.content == PDF and r.headers["content-type"] == "application/pdf" and manual["pages"] == {"commander": 3}
    assert "attachment" in admin.get(f"/api/library/{manual['id']}/file?download=true").headers["content-disposition"]
    part = admin.get(f"/api/library/{video['id']}/file", headers={"Range": "bytes=4-7"})
    assert part.status_code == 206 and part.content == b"ftyp" and "مرحبا" in admin.get(f"/api/library/{video['id']}/subtitles").text
    login(admin, "dev", "Dev3loper!Pass")  # not in the project
    d = admin.get("/api/library").json()
    assert [x["title"] for x in d["items"]] == ["User manual"] and not d.get("folder")
    assert admin.get(f"/api/library/{video['id']}/file").status_code in (403, 404)


def test_documents_are_added_checked_and_removed(admin, factory):
    up = lambda name, data, **q: admin.post("/api/library/files", params={"name": name, **q}, content=data)  # noqa: E731
    r = up("Cash desk.pdf", PDF, title="Cash desk", language="ar", download="false")
    assert r.status_code == 200, r.text
    assert up("Cash desk.pdf", PDF).status_code == 400 and up("x.pdf", b"<html>").status_code == 400 and up("x.exe", b"MZ").status_code == 400
    x = next(i for i in admin.get("/api/library").json()["items"] if i["title"] == "Cash desk")
    assert x["language"] == "ar" and not x["download"]
    assert admin.get(f"/api/library/{x['id']}/file").status_code == 200 and admin.get(f"/api/library/{x['id']}/file?download=true").status_code == 403
    (factory.commander.library.folder() / "Cash desk.pdf").unlink()
    admin.post("/api/library/scan", json={})
    assert admin.get(f"/api/library/{x['id']}/file").status_code == 404


def test_the_manuals_of_aai_are_there_in_both_languages_and_their_files_exist():
    items = json.loads((library.SHIPPED / "catalog.json").read_text("utf-8"))
    for lang in ("en", "ar"):
        kinds = [i for i in items if i["language"] == lang]
        assert any(i["file"].endswith(".pdf") and "commander" in i["pages"] for i in kinds) and sum(i["file"].endswith(".mp4") for i in kinds) >= 3
    for i in items:
        assert library.Library._inside(library.DOCS, i["file"]), i["file"]
        assert i["title"] and i["description"]


def test_the_manuals_are_found_where_an_installation_puts_them(factory, monkeypatch, tmp_path):
    """The installer puts docs beside the home folder; only in the source code and after an upgrade are they beside the program."""
    monkeypatch.setattr(library, "SHIPPED", tmp_path / "nothing" / "library")
    monkeypatch.setattr(library, "DOCS", tmp_path / "nothing")
    docs = factory.settings.home.parent / "docs" / "library"
    (docs / "en").mkdir(parents=True)
    (docs / "en/user-manual.pdf").write_bytes(b"%PDF-1.4 x")
    (docs / "catalog.json").write_text(json.dumps([{"file": "library/en/user-manual.pdf", "title": "AAI user manual", "language": "en"}]), "utf-8")
    factory.commander.library.scan()
    found = [i for i in factory.commander.library.items(projects=None) if i["title"] == "AAI user manual"]
    assert len(found) == 1
    assert factory.commander.library.path(factory.commander.library.item(found[0]["id"])) == docs / "en/user-manual.pdf"
