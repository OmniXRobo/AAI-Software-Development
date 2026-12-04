"""SMTP e-mail, approval e-mails and the Email and Approval Agent's tools, against a real local SMTP server."""

from __future__ import annotations

import email
import socket
import socketserver
import threading
from pathlib import Path

import pytest

from aai.harness.policy import Policy
from aai.harness.tools import ToolContext
from aai.integrations.connections import ConnectionError_
from aai.integrations.email import EmailError, validate_smtp


class _SMTPHandler(socketserver.StreamRequestHandler):
    """Minimal RFC 5321 server: enough for smtplib (EHLO, MAIL, RCPT, DATA, NOOP, RSET, QUIT)."""

    def _say(self, line: str) -> None:
        self.wfile.write((line + "\r\n").encode())

    def handle(self) -> None:
        srv = self.server
        self._say("220 test.local ESMTP")
        mail_from, rcpts = None, []
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            cmd = raw.decode().strip()
            up = cmd.upper()
            if up.startswith("EHLO") or up.startswith("HELO"):
                self._say("250-test.local")
                self._say("250 8BITMIME")
            elif up.startswith("MAIL FROM:"):
                mail_from, rcpts = cmd[10:].strip("<> "), []
                self._say("250 OK")
            elif up.startswith("RCPT TO:"):
                addr = cmd[8:].strip("<> ")
                if addr.startswith("nobody@"):
                    self._say("550 no such user")
                else:
                    rcpts.append(addr)
                    self._say("250 OK")
            elif up == "DATA":
                self._say("354 go ahead")
                lines = []
                while True:
                    ln = self.rfile.readline()
                    if ln in (b".\r\n", b".\n", b""):
                        break
                    lines.append(ln)
                srv.messages.append({"from": mail_from, "to": list(rcpts),
                                     "msg": email.message_from_bytes(b"".join(lines))})
                self._say("250 queued")
            elif up in ("NOOP", "RSET"):
                self._say("250 OK")
            elif up == "QUIT":
                self._say("221 bye")
                return
            else:
                self._say("502 not implemented")


def text(m) -> str:
    return m["msg"].get_payload(decode=True).decode()


@pytest.fixture
def smtp_server():
    class Srv(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True
    srv = Srv(("127.0.0.1", 0), _SMTPHandler)
    srv.messages = []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def mail_factory(factory, smtp_server, monkeypatch):
    monkeypatch.setenv("AAI_EMAIL_SYNC", "1")
    port = smtp_server.server_address[1]
    cid = factory.connections.create(kind="smtp", name="mail", created_by="admin", config={
        "host": "127.0.0.1", "port": port, "security": "none", "from_address": "aai@company.local",
        "public_base_url": "https://aai.company.local:8790", "max_per_hour": 5})
    factory.smtp_id = cid
    return factory


def test_smtp_validation():
    cfg = validate_smtp({"host": "mail.company.local", "from_address": "aai@company.local"})
    assert (cfg["port"], cfg["security"], cfg["allowed_domains"]) == (587, "starttls", ["company.local"])
    with pytest.raises(ConnectionError_):
        validate_smtp({"host": "mail;rm", "from_address": "aai@company.local"})
    with pytest.raises(ConnectionError_):
        validate_smtp({"host": "mail.local", "from_address": "not-an-address"})
    with pytest.raises(ConnectionError_):
        validate_smtp({"host": "mail.local", "from_address": "a@b.local", "security": "plain"})


def test_send_internal_only_logged_redacted_and_limited(mail_factory, smtp_server):
    f = mail_factory
    ok, msg = f.connections.test(f.smtp_id, actor="admin")
    assert ok and "Connected to 127.0.0.1" in msg and smtp_server.messages == []  # test sends nothing
    res = f.mailer.send(["dana@company.local"], "Hello\r\nBcc: evil@x.com", "password=Sup3rSecret! is set",
                        actor="admin")
    assert res["status"] == "sent"
    m = smtp_server.messages[0]
    assert m["to"] == ["dana@company.local"] and m["from"] == "aai@company.local"
    assert m["msg"]["Bcc"] is None and "\n" not in m["msg"]["Subject"]  # no header injection
    assert "Sup3rSecret" not in text(m)
    with pytest.raises(EmailError, match="Only internal"):
        f.mailer.send(["someone@gmail.com"], "x", "y", actor="admin")
    part = f.mailer.send(["dana@company.local", "nobody@company.local"], "x", "y", actor="admin")
    assert part["status"] == "partial" and "nobody@company.local" in part["error"]
    for _ in range(3):
        f.mailer.send(["dana@company.local"], "x", "y", actor="admin")
    with pytest.raises(EmailError, match="limit"):
        f.mailer.send(["dana@company.local"], "x", "y", actor="admin")
    assert len(f.mailer.log()) == 5
    assert any(r["action"] == "email.send" for r in f.db.query("SELECT action FROM audit"))


def test_unreachable_server_fails_honestly(factory, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    cid = factory.connections.create(kind="smtp", name="down", created_by="admin", config={
        "host": "127.0.0.1", "port": port, "security": "none", "from_address": "aai@company.local",
        "timeout_seconds": 3})
    ok, msg = factory.connections.test(cid, actor="admin")
    assert not ok and "refused" in msg.lower()
    with pytest.raises(EmailError, match="Sending failed"):
        factory.mailer.send(["a@company.local"], "x", "y", actor="admin")
    assert factory.mailer.log()[0]["status"] == "failed"


def test_password_never_sent_unencrypted(factory, smtp_server):
    cid = factory.connections.create(kind="smtp", name="plain", created_by="admin", secret="pw", config={
        "host": "127.0.0.1", "port": smtp_server.server_address[1], "security": "none",
        "from_address": "aai@company.local", "username": "svc"})
    ok, msg = factory.connections.test(cid, actor="admin")
    assert not ok and "without encryption" in msg


def test_approval_request_emails_approvers_with_sign_in_link(mail_factory, smtp_server):
    f = mail_factory
    f.users.create("ba1", "Bus!nessAnal1st", roles=["business_analyst"], email="ba1@company.local", projects=["*"])
    f.users.create("po1", "Pr0duct!Owner99", roles=["product_owner"], email="po1@company.local", projects=["*"])
    f.users.create("dev1", "Dev!eloper2026", roles=["developer"], email="dev1@company.local", projects=["*"])
    f.users.create("ba2", "Bus!nessAnal2st", roles=["business_analyst"], projects=["*"])  # no address: skipped
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin")
    aid = f.approvals.request(project_id=pid, stage="requirements", title="BRD v1", artifact_ref="docs/brd.md",
                              artifact_sha="h1", requested_by="po1")
    assert len(smtp_server.messages) == 1
    m = smtp_server.messages[0]
    # the requester never approves own work and developers cannot approve requirements
    assert m["to"] == ["ba1@company.local"]
    body = text(m)
    assert f"https://aai.company.local:8790/#/approvals/{aid}" in body and "sign-in required" in body
    assert "token" not in body.lower()


def test_approval_recipients_follow_project_access(mail_factory, smtp_server):
    f = mail_factory
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin")
    f.users.create("ba1", "Bus!nessAnal1st", roles=["business_analyst"], email="ba1@company.local", projects=[pid])
    f.users.create("ba3", "Bus!nessAnal3st", roles=["business_analyst"], email="ba3@company.local", projects=[])
    f.users.create("po1", "Pr0duct!Owner99", roles=["product_owner"], email="po1@company.local", projects=[pid])
    f.users.create("dev1", "Dev!eloper2026", roles=["developer"], email="dev1@company.local", projects=[pid])
    f.approvals.request(project_id=pid, stage="requirements", title="BRD v1", artifact_ref="docs/brd.md",
                        artifact_sha="h1", requested_by="po1")
    assert smtp_server.messages[0]["to"] == ["ba1@company.local"]


def test_notifications_copied_to_email(mail_factory, smtp_server):
    f = mail_factory
    f.users.create("pm1", "Pr0ject!Manag3r", roles=["project_manager"], email="pm1@company.local", projects=["*"])
    f.notifier.send(recipient_type="role", recipient="project_manager", kind="blocker", title="Build blocked",
                    body="Task #4 is blocked.", link="#/workflow/4")
    m = smtp_server.messages[0]
    assert m["to"] == ["pm1@company.local"] and m["msg"]["Subject"] == "[AAI] Build blocked"
    assert "https://aai.company.local:8790/#/workflow/4" in text(m)


def test_email_agent_available_and_tools(mail_factory, smtp_server, tmp_path: Path):
    f = mail_factory
    agent = next(a for a in f.catalog.list() if a["id"] == "email_approval")
    assert agent["available"] and {"email_send", "email_approval_reminder"} <= set(agent["tools"])
    f.users.create("ba1", "Bus!nessAnal1st", roles=["business_analyst"], email="ba1@company.local", projects=["*"])
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin")
    aid = f.approvals.request(project_id=pid, stage="requirements", title="BRD", artifact_ref="d", artifact_sha="h",
                              requested_by="admin")
    smtp_server.messages.clear()
    spec = f.catalog.spec("email_approval")
    ctx = ToolContext(Policy(tmp_path, spec.tools, read_only=spec.read_only), task_id=7, project_id=pid,
                      services=f.orchestrator.services)
    r = f.registry.execute(ctx, "approvals_pending", {})
    assert r.ok and f"#{aid}" in r.output and "ba1@company.local" in r.output
    r = f.registry.execute(ctx, "email_approval_reminder", {"approval_id": aid})
    assert r.ok and smtp_server.messages[0]["msg"]["Subject"].startswith("[AAI] Reminder")
    r = f.registry.execute(ctx, "email_send", {"to": ["x@gmail.com"], "subject": "s", "body": "b"})
    assert not r.ok and "Only internal" in r.output
    other = f.orchestrator.create_project(name="Other", created_by="admin")
    aid2 = f.approvals.request(project_id=other, stage="requirements", title="X", artifact_ref="d",
                               artifact_sha="h2", requested_by="admin")
    r = f.registry.execute(ctx, "email_approval_reminder", {"approval_id": aid2})
    assert not r.ok and "another project" in r.output


def test_email_api(mail_factory, smtp_server):
    from fastapi.testclient import TestClient
    from test_api import login

    from aai.web.server import create_app
    f = mail_factory
    f.users.create("viewer1", "View!er2026xx", roles=["viewer"])
    boss = f.users.create("boss", "Adm!nistrat0r26", roles=["administrator"])
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "viewer1", "View!er2026xx")
        assert c.post("/api/email/test", json={"to": "a@company.local"}).status_code == 403
        login(c, "boss", "Adm!nistrat0r26")
        assert c.patch(f"/api/users/{boss.id}", json={"email": "not an address"}).status_code == 400
        assert c.patch(f"/api/users/{boss.id}", json={"email": "boss@company.local"}).status_code == 200
        r = c.post("/api/email/test", json={"to": "boss@company.local"})
        assert r.json().get("status") == "sent", r.text
        assert c.post("/api/email/test", json={"to": "x@gmail.com"}).status_code == 400
        assert c.get("/api/email/log").json()[0]["kind"] == "test"
        st = c.get("/api/connections").json()["adapters"]["smtp"]
        assert st["available"] is True
