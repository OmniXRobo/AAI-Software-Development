"""Reports: HTML, CSV, Excel and PDF in English, Arabic or both; schedules e-mail them to allowed users only."""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

import pytest

from test_email import mail_factory, smtp_server  # noqa: F401  (fixtures)
from test_management import _run_tasks


def test_report_formats_and_languages(factory, fake_server):
    f = factory
    pid, other, good, bad = _run_tasks(f, fake_server)
    f.db.execute("INSERT INTO defects (project_id, title, severity, status, created_by, created_at) VALUES"
                 " (?,?,?,?,?,?)", (pid, "=HYPERLINK(\"http://x\")", "high", "open", "qa", "2026-12-01T00:00:00"))
    rep = f.reports.build("project_status", [pid])
    assert rep["scope"] == ["Fleet"] and rep["sections"][0]["rows"][0][0] == "Fleet"
    html_en = f.reports.render(rep, "html", "en").decode()
    assert 'dir="ltr"' in html_en and "<svg" in html_en and "Fleet" in html_en and "Secret HR" not in html_en
    html_ar = f.reports.render(rep, "html", "ar").decode()
    assert 'dir="rtl"' in html_ar and "تقرير حالة المشاريع" in html_ar and "<script" not in html_ar
    assert "Projects / المشاريع" in f.reports.render(rep, "html", "both").decode()
    csv_run = f.reports.generate("defects", "csv", "ar", project_ids=[pid], actor="pm")
    path, mime, _ = f.reports.file(csv_run["id"])
    data = path.read_bytes()
    assert data.startswith("﻿".encode()) and "'=HYPERLINK" in data.decode("utf-8")  # no formula injection
    from openpyxl import load_workbook
    run = f.reports.generate("scorecard", "xlsx", "ar", project_ids=[pid], actor="pm")
    wb = load_workbook(io.BytesIO(f.reports.file(run["id"])[0].read_bytes()))
    ws = wb.worksheets[1]
    assert ws.sheet_view.rightToLeft and ws["A2"].value
    assert ws._charts  # native bar chart
    run = f.reports.generate("defects", "xlsx", "en", project_ids=[pid], actor="pm")
    wb = load_workbook(io.BytesIO(f.reports.file(run["id"])[0].read_bytes()))
    assert any(str(c.value).startswith("'=HYPERLINK") for row in wb.worksheets[2].iter_rows() for c in row)
    for kind in f.reports.kinds():
        r = f.reports.generate(kind, "html", "both", project_ids=[pid], actor="pm")
        assert r["status"] == "completed" and len(r["sha256"]) == 64
    # a changed file is detected
    path.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        f.reports.file(csv_run["id"])


def test_pdf_uses_the_browser(factory, fake_server):
    f = factory
    seen = {}

    def fake_pdf(html, landscape=False):
        seen["html"], seen["landscape"] = html, landscape
        return b"%PDF-1.7 test"
    f.reports.pdf = fake_pdf
    pid = f.orchestrator.create_project(name="Fleet", created_by="admin")
    r = f.reports.generate("security", "pdf", "ar", project_ids=[pid], actor="pm")
    assert r["status"] == "completed" and seen["landscape"] and 'dir="rtl"' in seen["html"]

    def broken(html, landscape=False):
        raise RuntimeError("No browser available")
    f.reports.pdf = broken
    with pytest.raises(RuntimeError):
        f.reports.generate("security", "pdf", "en", project_ids=[pid], actor="pm")
    assert f.reports.runs(None)[0]["status"] == "failed" and "No browser" in f.reports.runs(None)[0]["error"]


def test_real_pdf_render_when_a_browser_exists(factory):
    from aai.reports.pdf import PdfError, html_to_pdf
    try:
        pdf = html_to_pdf("<html dir='rtl'><body><h1>تقرير</h1></body></html>")
    except PdfError as e:
        pytest.skip(str(e))
    assert pdf.startswith(b"%PDF")


def test_schedule_emails_only_allowed_users(mail_factory, smtp_server, fake_server):  # noqa: F811
    f = mail_factory
    pid, other, good, bad = _run_tasks(f, fake_server)
    f.users.create("pm1", "Pr0ject!Mgr2026", roles=["project_manager"], projects=[pid], email="pm1@company.local")
    f.users.create("pm2", "Pr0ject!Mgr2027", roles=["project_manager"], projects=[other], email="pm2@company.local")
    f.users.create("dev", "Dev3loper!2026", roles=["developer"], projects=[pid], email="dev@company.local")
    with pytest.raises(ValueError, match="cannot receive"):
        f.reports.create_schedule(kind="management", fmt="html", lang="en", frequency="weekly", time_of_day="08:00",
                                  weekday=0, recipients=["pm1", "pm2", "dev"], project_id=pid, actor="pm1")
    s = f.reports.create_schedule(kind="management", fmt="html", lang="en", frequency="weekly", time_of_day="08:00",
                                  weekday=0, recipients=["pm1"], project_id=None, actor="pm1")
    nxt = datetime.fromisoformat(s["next_run_at"])
    assert nxt.astimezone().weekday() == 0 and nxt > datetime.now(timezone.utc)
    assert f.reports.tick() == []  # not due yet
    out = f.reports.tick(nxt + timedelta(seconds=1))
    assert out[0]["email"]["status"] == "sent"
    msg = smtp_server.messages[0]
    assert msg["to"] == ["pm1@company.local"]
    att = [p for p in msg["msg"].walk() if p.get_filename()]
    assert att and att[0].get_filename().endswith(".html")
    body = att[0].get_payload(decode=True).decode()
    assert "Fleet" in body and "Secret HR" not in body  # the creator's scope, not everything
    assert f.reports.schedule(s["id"])["next_run_at"] > s["next_run_at"]
    # access removed later: the report is not sent to that user
    uid = next(u["id"] for u in f.users.list() if u["username"] == "pm1")
    f.users.update(uid, projects=[other])
    s2 = f.reports.schedule(s["id"])
    s2["created_by"] = "admin_missing"
    with pytest.raises(ValueError):
        f.reports.run_schedule(s2)


def test_reports_api(factory, fake_server):
    from fastapi.testclient import TestClient

    from aai.web.server import create_app
    from test_api import login
    f = factory
    pid, other, good, bad = _run_tasks(f, fake_server)
    f.users.create("pm1", "Pr0ject!Mgr2026", roles=["project_manager"], projects=[pid])
    f.users.create("boss", "Adm!nistrat0r26", roles=["administrator"])
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "boss", "Adm!nistrat0r26")
        all_run = c.post("/api/reports", json={"kind": "project_status", "format": "csv"}).json()
        login(c, "pm1", "Pr0ject!Mgr2026")
        assert c.post("/api/reports", json={"kind": "project_status", "project_id": other}).status_code == 403
        r = c.post("/api/reports", json={"kind": "project_status", "format": "html", "language": "ar"}).json()
        got = c.get(f"/api/reports/{r['id']}/file")
        assert got.status_code == 200 and "Secret HR" not in got.text and 'dir="rtl"' in got.text
        assert c.get(f"/api/reports/{all_run['id']}/file").status_code == 403  # covers other projects
        assert c.post("/api/reports", json={"kind": "nope"}).status_code == 400
        lst = c.get("/api/reports").json()
        assert [x["id"] for x in lst["runs"]] == [r["id"]] and "xlsx" in lst["formats"]
