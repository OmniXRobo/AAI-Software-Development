"""Management and quality reports in HTML, PDF, Excel and CSV, in English, Arabic or both (spec 27).

A report is built from database records only (the same records the Command Center reads), then rendered:

* HTML: one self-contained page (inline CSS, inline SVG charts, the logo as a data URI), right-to-left for Arabic.
* PDF: the HTML printed by the browser on the server (Edge on Windows 11), which shapes Arabic correctly.
* Excel: one sheet per section with native bar charts; Arabic sheets are right-to-left.
* CSV: UTF-8 with a byte order mark so Excel opens Arabic text correctly; one block per section.

Cells that start with ``= + - @`` are prefixed with ``'`` so a spreadsheet never runs them as formulas.
Text recorded by people or agents (task titles, finding messages) is printed as recorded; only the report's own
headings and labels are translated.

Schedules run daily, weekly or monthly and e-mail the file to AAI users (never to free-typed addresses) who may see
every project in the report.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import html
import io
import json
import mimetypes
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from ..security.rbac import can_access_project, has_permission
from ..storage.db import Database, dumps, loads, now_iso

FORMATS = {"html": "text/html", "pdf": "application/pdf", "csv": "text/csv",
           "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
LANGS = ("en", "ar", "both")
FREQUENCIES = ("daily", "weekly", "monthly")

L = {
    "management": ("Weekly management report", "التقرير الإداري الأسبوعي"),
    "project_status": ("Project status report", "تقرير حالة المشاريع"),
    "scorecard": ("Agent performance scorecard", "بطاقة أداء الوكلاء"),
    "security": ("Security findings report", "تقرير نتائج الفحص الأمني"),
    "defects": ("Defect report", "تقرير العيوب"),
    "tests": ("Build and test results", "نتائج البناء والاختبار"),
    "traceability": ("Requirements traceability matrix", "مصفوفة تتبع المتطلبات"),
    "map": ("Map report", "تقرير الخريطة"), "map_layers": ("Map layers", "طبقات الخريطة"), "layer": ("Layer", "الطبقة"),
    "summary": ("Summary", "الملخص"), "projects": ("Projects", "المشاريع"), "generated": ("Generated", "تاريخ الإنشاء"),
    "scope": ("Projects included", "المشاريع المشمولة"), "status": ("Status", "الحالة"), "fact": ("Fact", "المعلومة"),
    "name": ("Name", "الاسم"), "tasks": ("Tasks", "المهام"), "succeeded": ("Succeeded", "ناجحة"),
    "failed": ("Failed", "فاشلة"), "open": ("Open", "مفتوحة"), "blockers": ("Open blockers", "العوائق المفتوحة"),
    "approvals": ("Pending approvals", "الموافقات المعلقة"), "stage": ("Current stage", "المرحلة الحالية"),
    "agent": ("Agent", "الوكيل"), "quality": ("Quality %", "الجودة ٪"), "assigned": ("Assigned", "المسندة"),
    "verified": ("Verified", "المتحقق منها"), "ftr": ("First time right %", "صحيحة من أول مرة ٪"),
    "recs": ("Recommendations", "التوصيات"), "severity": ("Severity", "الخطورة"), "count": ("Count", "العدد"),
    "project": ("Project", "المشروع"), "tool": ("Tool", "الأداة"), "rule": ("Rule", "القاعدة"),
    "file": ("File", "الملف"), "message": ("Message", "الوصف"), "title": ("Title", "العنوان"),
    "created": ("Created", "تاريخ الإنشاء"), "fixed": ("Fixed", "تاريخ الإصلاح"), "task": ("Task", "المهمة"),
    "commands": ("Commands", "الأوامر"), "result": ("Result", "النتيجة"), "when": ("When", "الوقت"),
    "by_status": ("By status", "حسب الحالة"), "findings": ("Open findings", "النتائج المفتوحة"),
    "requirement": ("Requirement", "المتطلب"), "evidence": ("Evidence", "الدليل"), "coverage": ("Coverage", "التغطية"),
    "area": ("Area", "المجال"), "text": ("Recommendation", "التوصية"),
}


class ReportError(ValueError):
    pass


def lbl(key: str, lang: str) -> str:
    en, ar = L.get(key, (key, key))
    return ar if lang == "ar" else f"{en} / {ar}" if lang == "both" else en


def safe_cell(v: Any) -> Any:
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def _sec(title: str, columns: list[str], rows: list[list[Any]], chart: tuple[int, int] | None = None,
         note: str = "") -> dict[str, Any]:
    """columns are label keys; chart = (label column index, value column index)."""
    return {"title": title, "columns": columns, "rows": rows, "chart": chart, "note": note}


class ReportEngine:
    def __init__(self, db: Database, *, settings: Any, command: Any, scorecard: Any, mailer: Any, audit: Any,
                 users: Any, pdf: Callable[..., bytes] | None = None) -> None:
        self.db, self.settings, self.command, self.scorecard = db, settings, command, scorecard
        self.mailer, self.audit, self.users = mailer, audit, users
        if pdf is None:
            from .pdf import html_to_pdf
            pdf = html_to_pdf
        self.pdf = pdf
        self.folder = settings.home / settings.get("reports.folder", "reports")
        self.extra_kinds: dict[str, Callable[[list[int]], dict[str, Any]]] = {}

    # ------------------------------------------------------------------ data
    def kinds(self) -> list[str]:
        return ["management", "project_status", "scorecard", "security", "defects", "tests", *self.extra_kinds]

    def _projects(self, ids: list[int] | None) -> list[dict[str, Any]]:
        return [p for p in self.db.query("SELECT * FROM projects ORDER BY id") if ids is None or p["id"] in ids]

    def build(self, kind: str, project_ids: list[int] | None, *, days: int = 7) -> dict[str, Any]:
        if kind not in self.kinds():
            raise ReportError(f"Unknown report '{kind}'. Choose one of {', '.join(self.kinds())}")
        projects = self._projects(project_ids)
        ids = [p["id"] for p in projects]
        if kind in self.extra_kinds:
            body = self.extra_kinds[kind](ids)
        else:
            body = getattr(self, f"_r_{kind}")(projects, ids, days)
        return {"kind": kind, "title": L[kind], "generated_at": now_iso(), "scope": [p["name"] for p in projects],
                **body}

    def _r_management(self, projects: list[dict[str, Any]], ids: list[int], days: int) -> dict[str, Any]:
        facts = self.command.snapshot(projects, ids)
        rows = [[f["status"], f["text"]] for f in facts]
        st = self._r_project_status(projects, ids, days)["sections"]
        sc = self._r_scorecard(projects, ids, days)["sections"][:1]
        return {"sections": [_sec("summary", ["status", "fact"], rows)] + st + sc}

    def _r_project_status(self, projects: list[dict[str, Any]], ids: list[int], days: int) -> dict[str, Any]:
        rows = []
        for p in projects:
            s = self.command.project_status(p)
            t = s["tasks"]
            rows.append([p["name"], p["status"], sum(t.values()), t.get("succeeded", 0), t.get("failed", 0),
                         s["blockers"], s["approvals"], (s["stage"] or {}).get("title", "")])
        return {"sections": [_sec("projects", ["name", "status", "tasks", "succeeded", "failed", "blockers",
                                               "approvals", "stage"], rows, chart=(0, 3))]}

    def _r_scorecard(self, projects: list[dict[str, Any]], ids: list[int], days: int) -> dict[str, Any]:
        rows, recs = [], []
        for r in self.scorecard.compute(project_ids=ids):
            q = None if r["quality_score"] is None else round(r["quality_score"] * 100)
            ftr = None if r["first_time_right"] is None else round(r["first_time_right"] * 100)
            rows.append([r["name"], q, r["assigned"], r["verified_successful"], r["failed"], ftr])
            recs += [[r["name"], x["area"], x["text"]] for x in r.get("recommendations", [])]
        return {"sections": [_sec("scorecard", ["agent", "quality", "assigned", "verified", "failed", "ftr"], rows,
                                  chart=(0, 1), note="Quality = complexity-weighted share of finished tasks that passed"
                                  " their verification commands. Lines of code are not counted."),
                             _sec("recs", ["agent", "area", "text"], recs)]}

    def _r_security(self, projects: list[dict[str, Any]], ids: list[int], days: int) -> dict[str, Any]:
        sev_rows, rows = [], []
        for p in projects:
            scan = self.db.one("SELECT * FROM security_scans WHERE project_id=? AND status='completed' ORDER BY id DESC"
                               " LIMIT 1", (p["id"],))
            if not scan:
                sev_rows.append([p["name"], "no scan yet", None])
                continue
            found = self.db.query("SELECT * FROM security_findings WHERE scan_id=? AND status='open' ORDER BY"
                                  " CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2"
                                  " ELSE 3 END", (scan["id"],))
            c = Counter(f["severity"] for f in found)
            for sev in ("critical", "high", "medium", "low"):
                sev_rows.append([p["name"], sev, c.get(sev, 0)])
            rows += [[p["name"], f["severity"], f["tool"], f["rule"], f"{f['file'] or ''}:{f['line'] or ''}",
                      f["message"]] for f in found[:500]]
        return {"sections": [_sec("summary", ["project", "severity", "count"], sev_rows),
                             _sec("findings", ["project", "severity", "tool", "rule", "file", "message"], rows)]}

    def _r_defects(self, projects: list[dict[str, Any]], ids: list[int], days: int) -> dict[str, Any]:
        q = ",".join(str(i) for i in ids) or "NULL"
        rows = self.db.query(f"SELECT d.*, p.name AS pname FROM defects d JOIN projects p ON p.id=d.project_id"  # nosec B608
                             f" WHERE d.project_id IN ({q}) ORDER BY d.id DESC LIMIT 1000")
        c = Counter(r["status"] for r in rows)
        return {"sections": [_sec("by_status", ["status", "count"], [[k, v] for k, v in c.most_common()], chart=(0, 1)),
                             _sec("defects", ["project", "title", "severity", "status", "created", "fixed"],
                                  [[r["pname"], r["title"], r["severity"], r["status"], r["created_at"][:10],
                                    (r["fixed_at"] or "")[:10]] for r in rows])]}

    def _r_tests(self, projects: list[dict[str, Any]], ids: list[int], days: int) -> dict[str, Any]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="milliseconds")
        q = ",".join(str(i) for i in ids) or "NULL"
        rows = self.db.query(f"SELECT e.ts, e.data, t.id, t.title, p.name AS pname FROM task_events e JOIN tasks t"  # nosec B608
                             f" ON t.id=e.task_id JOIN projects p ON p.id=t.project_id WHERE t.project_id IN ({q})"
                             " AND e.kind='verification' AND e.ts >= ? ORDER BY e.id DESC LIMIT 2000", (since,))
        out, per = [], Counter()
        for r in rows:
            res = json.loads(r["data"]).get("results", [])
            ok = bool(res) and all(x.get("ok") for x in res)
            per[(r["pname"], ok)] += 1
            out.append([r["pname"], f"#{r['id']} {r['title']}", "; ".join(" ".join(x.get("argv", [])) for x in res)[:300],
                        "passed" if ok else "failed", r["ts"][:16]])
        summary = [[p["name"], per[(p["name"], True)], per[(p["name"], False)]] for p in projects]
        return {"sections": [_sec("summary", ["project", "succeeded", "failed"], summary, chart=(0, 1),
                                  note=f"Verification runs in the last {days} days."),
                             _sec("tests", ["project", "task", "commands", "result", "when"], out)]}

    # ------------------------------------------------------------------ rendering
    def _logo(self) -> str | None:
        rel = self.settings.get("reports.logo") or ""
        if not rel:
            return None
        p = (self.settings.home / rel).resolve()
        if not p.is_relative_to(self.settings.home.resolve()) or not p.is_file() or p.stat().st_size > 2_000_000:
            return None
        mime = mimetypes.guess_type(p.name)[0]
        if mime not in ("image/png", "image/jpeg", "image/svg+xml"):
            return None
        return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode()}"

    @staticmethod
    def _svg_bars(rows: list[list[Any]], li: int, vi: int, rtl: bool) -> str:
        data = [(str(r[li])[:28], float(r[vi])) for r in rows if isinstance(r[vi], (int, float))][:20]
        if not data:
            return ""
        top = max(v for _, v in data) or 1
        h_, w = 22 * len(data) + 10, 640
        parts = [f'<svg class="chart" viewBox="0 0 {w} {h_}" width="100%" role="img" xmlns="http://www.w3.org/2000/svg">']
        for i, (name, v) in enumerate(data):
            bw = int(380 * v / top)
            y = 5 + i * 22
            x0 = 230 if not rtl else w - 230 - bw
            tx, anchor = (222, "end") if not rtl else (w - 222, "start")
            vx = x0 + bw + 6 if not rtl else x0 - 6
            parts.append(f'<text x="{tx}" y="{y + 14}" text-anchor="{anchor}" font-size="12">{html.escape(name)}</text>'
                         f'<rect x="{x0}" y="{y}" width="{max(bw, 1)}" height="16" fill="#2f6fb3"/>'
                         f'<text x="{vx}" y="{y + 13}" font-size="11" text-anchor="{"start" if not rtl else "end"}">'
                         f'{v:g}</text>')
        parts.append("</svg>")
        return "".join(parts)

    def to_html(self, rep: dict[str, Any], lang: str) -> str:
        rtl = lang == "ar"
        e = html.escape
        org = self.settings.get("reports.organization") or ""
        logo = self._logo()
        title = rep["title"][1] if rtl else f"{rep['title'][0]} / {rep['title'][1]}" if lang == "both" else rep["title"][0]
        out = [f'<!doctype html><html lang="{"ar" if rtl else "en"}" dir="{"rtl" if rtl else "ltr"}"><head>'
               f'<meta charset="utf-8"><title>{e(title)}</title><style>'
               "body{font-family:'Segoe UI',Tahoma,Arial,sans-serif;color:#1b2430;margin:24px;font-size:13px}"
               "header{display:flex;align-items:center;gap:16px;border-bottom:3px solid #0b3d91;padding-bottom:10px}"
               "header img{max-height:56px}h1{font-size:20px;margin:0;color:#0b3d91}h2{font-size:15px;margin:22px 0 6px;"
               "color:#0b3d91}table{border-collapse:collapse;width:100%;margin:6px 0}th,td{border:1px solid #c9d2dd;"
               "padding:4px 6px;text-align:start;vertical-align:top}th{background:#e8eef6}tr:nth-child(even) td{"
               "background:#f7f9fc}.muted{color:#5b6675}.chart{max-width:680px;margin:6px 0}"
               "footer{margin-top:24px;border-top:1px solid #c9d2dd;padding-top:6px;color:#5b6675;font-size:11px}"
               "@media print{h2{break-after:avoid}tr{break-inside:avoid}}</style></head><body><header>"]
        if logo:
            out.append(f'<img src="{logo}" alt="">')
        out.append(f'<div><h1>{e(title)}</h1><div class="muted">{e(org)}</div></div></header>')
        out.append(f'<p class="muted">{e(lbl("generated", lang))}: {e(rep["generated_at"][:16].replace("T", " "))}'
                   f' UTC · {e(lbl("scope", lang))}: {e(", ".join(rep["scope"]) or "—")}</p>')
        for s in rep["sections"]:
            out.append(f"<h2>{e(lbl(s['title'], lang))}</h2>")
            if s.get("note"):
                out.append(f'<p class="muted">{e(s["note"])}</p>')
            if not s["rows"]:
                out.append(f'<p class="muted">{"لا توجد بيانات" if rtl else "No records."}</p>')
                continue
            if s.get("chart"):
                out.append(self._svg_bars(s["rows"], *s["chart"], rtl))
            out.append("<table><thead><tr>" + "".join(f"<th>{e(lbl(c, lang))}</th>" for c in s["columns"])
                       + "</tr></thead><tbody>")
            for r in s["rows"]:
                out.append("<tr>" + "".join(f"<td>{e('' if v is None else str(v))}</td>" for v in r) + "</tr>")
            out.append("</tbody></table>")
        out.append(f"<footer>{e(self.settings.get('reports.footer') or '')}</footer></body></html>")
        return "".join(out)

    def to_csv(self, rep: dict[str, Any], lang: str) -> bytes:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([safe_cell(rep["title"][1] if lang == "ar" else rep["title"][0])])
        w.writerow([lbl("generated", lang), rep["generated_at"]])
        w.writerow([lbl("scope", lang), ", ".join(rep["scope"])])
        for s in rep["sections"]:
            w.writerow([])
            w.writerow([lbl(s["title"], lang)])
            w.writerow([lbl(c, lang) for c in s["columns"]])
            for r in s["rows"]:
                w.writerow([safe_cell(v) for v in r])
        return ("﻿" + buf.getvalue()).encode("utf-8")

    def to_xlsx(self, rep: dict[str, Any], lang: str) -> bytes:
        from openpyxl import Workbook
        from openpyxl.chart import BarChart, Reference
        from openpyxl.styles import Font, PatternFill
        wb = Workbook()
        ws0 = wb.active
        ws0.title = "Report"
        rtl = lang == "ar"
        ws0.sheet_view.rightToLeft = rtl
        ws0.append([safe_cell(rep["title"][1] if rtl else rep["title"][0])])
        ws0["A1"].font = Font(bold=True, size=14)
        ws0.append([lbl("generated", lang), rep["generated_at"]])
        ws0.append([lbl("scope", lang), ", ".join(rep["scope"])])
        if self.settings.get("reports.organization"):
            ws0.append([safe_cell(self.settings.get("reports.organization"))])
        used = {"Report"}
        for i, s in enumerate(rep["sections"], 1):
            name = lbl(s["title"], "ar" if rtl else "en")[:28]
            for ch in "[]:*?/\\":
                name = name.replace(ch, " ")
            if name in used:
                name = f"{name[:25]} {i}"
            used.add(name)
            ws = wb.create_sheet(name)
            ws.sheet_view.rightToLeft = rtl
            ws.append([lbl(c, lang) for c in s["columns"]])
            for c in ws[1]:
                c.font = Font(bold=True)
                c.fill = PatternFill("solid", fgColor="E8EEF6")
            for r in s["rows"]:
                ws.append([safe_cell(v) for v in r])
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(60, max(10, width + 2))
            if s.get("chart") and s["rows"]:
                li, vi = s["chart"]
                chart = BarChart()
                chart.type = "bar"
                chart.title = lbl(s["title"], lang)
                chart.legend = None
                n = len(s["rows"]) + 1
                chart.add_data(Reference(ws, min_col=vi + 1, min_row=1, max_row=n), titles_from_data=True)
                chart.set_categories(Reference(ws, min_col=li + 1, min_row=2, max_row=n))
                ws.add_chart(chart, f"{chr(ord('A') + len(s['columns']) + 1)}2")
            if s.get("note"):
                ws.append([])
                ws.append([safe_cell(s["note"])])
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()

    def render(self, rep: dict[str, Any], fmt: str, lang: str) -> bytes:
        if fmt not in FORMATS:
            raise ReportError(f"Unknown format '{fmt}'")
        if lang not in LANGS:
            raise ReportError(f"Unknown language '{lang}'")
        if fmt == "html":
            return self.to_html(rep, lang).encode("utf-8")
        if fmt == "csv":
            return self.to_csv(rep, lang)
        if fmt == "xlsx":
            return self.to_xlsx(rep, lang)
        return self.pdf(self.to_html(rep, lang), landscape=rep["kind"] in ("security", "tests", "traceability"))

    # ------------------------------------------------------------------ runs
    def generate(self, kind: str, fmt: str, lang: str, *, project_ids: list[int] | None, actor: str,
                 project_id: int | None = None, schedule_id: int | None = None, days: int = 7) -> dict[str, Any]:
        if fmt not in FORMATS or lang not in LANGS or kind not in self.kinds():
            raise ReportError(f"Unknown report, format or language (reports: {', '.join(self.kinds())})")
        params = {"days": days, "projects": project_ids}
        cur = self.db.execute("INSERT INTO report_runs (kind, format, language, project_id, params, status,"
                              " schedule_id, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                              (kind, fmt, lang, project_id, dumps(params), "running", schedule_id, actor, now_iso()))
        rid = int(cur.lastrowid)
        try:
            rep = self.build(kind, project_ids, days=days)
            data = self.render(rep, fmt, lang)
        except Exception as e:
            self.db.execute("UPDATE report_runs SET status='failed', error=? WHERE id=?", (f"{type(e).__name__}: {e}"[:1000], rid))
            self.audit.record(actor=actor, action="report.generate", target=f"report:{rid}", result="failed",
                              project_id=project_id, details={"kind": kind, "format": fmt, "error": str(e)[:300]})
            raise
        day = datetime.now(timezone.utc).strftime("%Y-%m")
        path = self.folder / day / f"{kind}-{rid}.{fmt}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        self.db.execute("UPDATE report_runs SET status='completed', path=?, sha256=?, size=? WHERE id=?",
                        (str(path.relative_to(self.settings.home)), sha, len(data), rid))
        self.audit.record(actor=actor, action="report.generate", target=f"report:{rid}", project_id=project_id,
                          details={"kind": kind, "format": fmt, "language": lang, "sha256": sha})
        return self.run(rid)

    def run(self, rid: int) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM report_runs WHERE id=?", (rid,))
        if not r:
            raise ReportError("Unknown report")
        r["params"] = loads(r["params"], {})
        return r

    def file(self, rid: int) -> tuple[Path, str, str]:
        r = self.run(rid)
        if r["status"] != "completed":
            raise ReportError("The report has no file")
        p = self.settings.home / r["path"]
        if hashlib.sha256(p.read_bytes()).hexdigest() != r["sha256"]:
            raise ReportError("The report file was changed after it was generated (checksum mismatch)")
        return p, FORMATS[r["format"]], p.name

    def runs(self, project_ids: list[int] | None, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM report_runs ORDER BY id DESC LIMIT ?", (limit * 3,))
        out = []
        for r in rows:
            r["params"] = loads(r["params"], {})
            covered = r["params"].get("projects")
            if project_ids is None or (covered is not None and set(covered) <= set(project_ids)):
                out.append(r)
        return out[:limit]

    # ------------------------------------------------------------------ schedules
    @staticmethod
    def next_run(frequency: str, time_of_day: str, weekday: int | None, after: datetime) -> datetime:
        hh, mm = (int(x) for x in time_of_day.split(":"))
        local = after.astimezone()
        cand = local.replace(hour=hh, minute=mm, second=0, microsecond=0)
        while True:
            if cand > local and (frequency == "daily" or (frequency == "weekly" and cand.weekday() == (weekday or 0))
                                 or (frequency == "monthly" and cand.day == 1)):
                return cand.astimezone(timezone.utc)
            cand += timedelta(days=1)

    def user_scope(self, username: str) -> tuple[list[str], list[int] | None]:
        u = next((x for x in self.users.list() if x["username"] == username), None)
        if not u or not u["active"]:
            raise ReportError(f"Unknown or inactive user {username}")
        if "administrator" in u["roles"]:
            return u["roles"], None
        ids = [p["id"] for p in self._projects(None) if can_access_project(u["roles"], u["projects"], p["id"])]
        return u["roles"], ids

    def _allowed_recipients(self, recipients: list[str], scope: list[int] | None) -> tuple[list[str], list[str]]:
        users = {u["username"]: u for u in self.users.list()}
        ok, refused = [], []
        all_ids = [p["id"] for p in self._projects(None)]
        for name in recipients:
            u = users.get(name)
            ids = all_ids if scope is None else scope
            if (u and u["active"] and u.get("email") and has_permission(u["roles"], "management.view")
                    and all(can_access_project(u["roles"], u["projects"], i) for i in ids)):
                ok.append(name)
            else:
                refused.append(name)
        return ok, refused

    def create_schedule(self, *, kind: str, fmt: str, lang: str, frequency: str, time_of_day: str,
                        weekday: int | None, recipients: list[str], project_id: int | None, actor: str) -> dict[str, Any]:
        if kind not in self.kinds() or fmt not in FORMATS or lang not in LANGS or frequency not in FREQUENCIES:
            raise ReportError("Unknown report, format, language or frequency")
        try:
            hh, mm = (int(x) for x in time_of_day.split(":"))
            assert 0 <= hh < 24 and 0 <= mm < 60
        except Exception:
            raise ReportError("Time must be HH:MM") from None
        if frequency == "weekly" and weekday not in range(7):
            raise ReportError("Choose a weekday (0 = Monday)")
        _, scope = self.user_scope(actor)
        if project_id is not None:
            scope = [project_id]
        ok, refused = self._allowed_recipients(recipients, scope)
        if refused:
            raise ReportError("These users cannot receive this report (no e-mail address, no Command Center access or"
                              f" not assigned to every project in it): {', '.join(refused)}")
        nxt = self.next_run(frequency, time_of_day, weekday, datetime.now(timezone.utc))
        cur = self.db.execute("INSERT INTO report_schedules (kind, format, language, project_id, frequency, weekday,"
                              " time_of_day, recipients, next_run_at, created_by, created_at) VALUES"
                              " (?,?,?,?,?,?,?,?,?,?,?)", (kind, fmt, lang, project_id, frequency, weekday,
                                                           time_of_day, dumps(ok), nxt.isoformat(timespec="seconds"),
                                                           actor, now_iso()))
        self.audit.record(actor=actor, action="report.schedule", target=f"report_schedule:{cur.lastrowid}",
                          project_id=project_id, details={"kind": kind, "frequency": frequency, "recipients": ok})
        return self.schedule(int(cur.lastrowid))

    def schedule(self, sid: int) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM report_schedules WHERE id=?", (sid,))
        if not r:
            raise ReportError("Unknown schedule")
        r["recipients"] = loads(r["recipients"], [])
        return r

    def schedules(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM report_schedules ORDER BY id")
        for r in rows:
            r["recipients"] = loads(r["recipients"], [])
        return rows

    def set_schedule_enabled(self, sid: int, enabled: bool, actor: str) -> None:
        self.schedule(sid)
        self.db.execute("UPDATE report_schedules SET enabled=? WHERE id=?", (int(enabled), sid))
        self.audit.record(actor=actor, action="report.schedule_toggle", target=f"report_schedule:{sid}",
                          details={"enabled": enabled})

    def delete_schedule(self, sid: int, actor: str) -> None:
        self.schedule(sid)
        self.db.execute("DELETE FROM report_schedules WHERE id=?", (sid,))
        self.audit.record(actor=actor, action="report.schedule_delete", target=f"report_schedule:{sid}")

    def run_schedule(self, s: dict[str, Any]) -> dict[str, Any]:
        """Generate and e-mail one scheduled report as its creator (their project access applies at run time)."""
        _, scope = self.user_scope(s["created_by"])
        if s["project_id"] is not None:
            if scope is not None and s["project_id"] not in scope:
                raise ReportError("The schedule's creator no longer has access to the project")
            scope = [s["project_id"]]
        run = self.generate(s["kind"], s["format"], s["language"], project_ids=scope, actor=s["created_by"],
                            project_id=s["project_id"], schedule_id=s["id"])
        ok, refused = self._allowed_recipients(s["recipients"], scope)
        sent = None
        if ok:
            path, mime, name = self.file(run["id"])
            addrs = self.mailer.addresses(users=ok)
            title = L[s["kind"]][1] if s["language"] == "ar" else L[s["kind"]][0]
            sent = self.mailer.send(addrs, f"{title} ({datetime.now().strftime('%Y-%m-%d')})",
                                    f"The {s['frequency']} report '{title}' is attached.\nProjects: "
                                    f"{', '.join(p['name'] for p in self._projects(scope))}\nSHA-256: {run['sha256']}",
                                    actor="system", kind="report", project_id=s["project_id"],
                                    ref=f"report:{run['id']}", attachments=[(name, path.read_bytes(), mime)])
        if refused:
            self.db.execute("UPDATE report_runs SET error=? WHERE id=?",
                            (f"not sent to (no longer allowed): {', '.join(refused)}", run["id"]))
        return {"run": run, "email": sent, "refused": refused}

    def tick(self, now: datetime | None = None) -> list[dict[str, Any]]:
        now = now or datetime.now(timezone.utc)
        out = []
        for s in self.schedules():
            if not s["enabled"] or not s["next_run_at"] or datetime.fromisoformat(s["next_run_at"]) > now:
                continue
            nxt = self.next_run(s["frequency"], s["time_of_day"], s["weekday"], now)
            self.db.execute("UPDATE report_schedules SET last_run_at=?, next_run_at=? WHERE id=?",
                            (now.isoformat(timespec="seconds"), nxt.isoformat(timespec="seconds"), s["id"]))
            try:
                out.append(self.run_schedule(s))
            except Exception as e:  # recorded on the run and in the audit log; the next schedule still runs
                self.audit.record(actor="system", actor_type="system", action="report.schedule_run",
                                  target=f"report_schedule:{s['id']}", result="failed", details={"error": str(e)[:300]})
                out.append({"schedule_id": s["id"], "error": str(e)})
        self._cleanup(now)
        return out

    def _cleanup(self, now: datetime) -> None:
        keep = int(self.settings.get("reports.keep_days", 365) or 0)
        if keep <= 0:
            return
        cutoff = (now - timedelta(days=keep)).isoformat(timespec="milliseconds")
        for r in self.db.query("SELECT id, path FROM report_runs WHERE created_at < ? AND path IS NOT NULL", (cutoff,)):
            p = self.settings.home / r["path"]
            if p.is_file():
                p.unlink()
            self.db.execute("UPDATE report_runs SET path=NULL, status='expired' WHERE id=?", (r["id"],))
