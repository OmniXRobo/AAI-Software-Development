"""fix v29: one language at a time, the app's real name, and real Approve/Reject on approval screens."""
import json
import re
from pathlib import Path

from aai.harness import app_words, java_app, java_approval, java_scaffold as js, java_ui

from tests.test_java_app import _project

BASE = "com.example.bustripwebapp"
MAIN = "src/main/java/com/example/bustripwebapp"


def _f(n, t, r=False, m=None):
    return {"name": n, "type": t, "required": r, "max_length": m}


def _pc_like(tmp_path: Path) -> Path:
    """Like the intranet PC: Arabic-only mock-ups, a Trip Approval screen, a Trip Recording that needs approval."""
    ws = _project(tmp_path)
    appr = [_f("tripId", "String", True, 40), _f("tripDate", "LocalDate", True), _f("destination", "String", True),
            _f("budget", "BigDecimal", True), _f("approverId", "String"), _f("approvalDate", "LocalDateTime")]
    rec = [_f("tripId", "String", True, 40), _f("recordDate", "LocalDate", True), _f("approved", "Boolean")]
    for item, fields in (("trip-approval-create", appr), ("trip-approval-list", appr),
                         ("trip-recording-create", rec), ("trip-recording-list", rec)):
        for rel, text in js.files_for(BASE, {**js.shape(item), "item": item}, fields, "jakarta").items():
            (ws / rel).parent.mkdir(parents=True, exist_ok=True)
            (ws / rel).write_text(text, encoding="utf-8")
    m = ws / "docs/aai/mockups"
    (m / "trip-approval.html").write_text('<html dir="rtl"><head><title>موافقة الرحلة</title></head><body>'
                                          '<button>موافقة</button><button>رفض</button></body></html>', encoding="utf-8")
    (m / "trip-recording.html").write_text("<h1>تسجيل رحلة</h1>", encoding="utf-8")
    stories = json.loads((ws / "docs/aai/user_stories.json").read_text())
    stories.append({"id": "US-9", "as_a": "Fleet Manager", "title": "Approve or reject trip requests"})
    (ws / "docs/aai/user_stories.json").write_text(json.dumps(stories))
    (ws / "docs/aai/REQUIREMENTS.md").write_text("# Software Requirements Specification: Bus Trip Management\n")
    return ws


def _cfg(ws: Path, screen: str) -> dict:
    page = (ws / f"src/main/resources/static/screens/{screen}.html").read_text(encoding="utf-8")
    return json.loads(re.search(r"window.AAI_SCREEN = (\{.*?\});</script>", page, re.S).group(1))


def test_names_are_composed_in_arabic_and_unknown_words_are_reported():
    assert app_words.compose_ar("Trip Approval") == "موافقة الرحلة"
    assert app_words.compose_ar("Trip Approval Date") == "تاريخ موافقة الرحلة"
    assert app_words.compose_ar("Approver Id") == "رقم المعتمد"
    assert app_words.compose_ar("Notes") == "الملاحظات"
    assert app_words.compose_ar("Email") == "البريد الإلكتروني"
    assert app_words.compose_ar("Zorblax Id") is None
    assert app_words.readable("approvalDate") == "Approval Date"


def test_arabic_only_mockups_give_english_names_and_every_label_has_both(tmp_path):
    ws = _pc_like(tmp_path)
    java_app.foundation(ws)
    cfg = _cfg(ws, "trip-approval")
    assert (cfg["title"], cfg["title_ar"]) == ("Trip Approval", "موافقة الرحلة")
    labels = {f["label"]: f["label_ar"] for f in cfg["fields"]}
    assert labels["Trip Id"] == "رقم الرحلة" and labels["Budget"] == "الميزانية"
    assert all(labels.values())
    nav = re.search(r"window.AAI_NAV = (\[.*?\]);", (ws / "src/main/resources/static/index.html").read_text("utf-8")).group(1)
    assert not any(app_words.ARABIC.search(n["title"]) for n in json.loads(nav))
    home = (ws / "src/main/resources/static/index.html").read_text(encoding="utf-8")
    assert 'window.AAI_APP = "Bus Trip Management"' in home and "AAI_APP_AR" in home and '"APPROVED"' in home
    assert java_ui.language_gaps(ws) == {}


def test_a_name_without_arabic_is_reported_until_the_project_translates_it(tmp_path):
    ws = _pc_like(tmp_path)
    rec = next((ws / MAIN / "model").glob("TripRecording.java"))
    rec.write_text(rec.read_text().replace('{"name": "recordDate"', '{"name": "zorblaxCode", "type": "String",'
                                           ' "required": false, "max_length": null}, {"name": "recordDate"'))
    assert java_ui.language_gaps(ws).get("trip-recording") == ["Zorblax Code"]
    (ws / "docs/aai/translations.json").write_text(json.dumps({"app": {"en": "Bus Trips", "ar": "رحلات الحافلات"},
                                                               "terms": {"Zorblax Code": "رمز زوربلاكس"}}),
                                                   encoding="utf-8")
    assert java_ui.language_gaps(ws) == {}
    assert java_ui.app_names(ws) == {"en": "Bus Trips", "ar": "رحلات الحافلات"}


def test_app_name_from_requirements_heading_or_pom():
    assert java_ui._name_from("Software Requirements Specification for Bus Trip App") == "Bus Trip App"
    assert java_ui._name_from("Bus Trip Web Application - Requirements") == "Bus Trip Web Application"
    assert java_ui._name_from("Software Requirements Specification (SRS)") == ""


def test_approval_screen_gets_approve_and_reject_for_the_approving_roles(tmp_path):
    ws = _pc_like(tmp_path)
    made = java_app.foundation(ws)
    svc = (ws / MAIN / "service/TripApprovalApproveService.java").read_text()
    assert 'setStatus("APPROVED")' in svc and "IllegalStateException" in svc and '"DRAFT"' in svc
    ctl = (ws / MAIN / "controller/TripApprovalRejectController.java").read_text()
    assert '@RequestMapping("/api/tripapprovals")' in ctl and "HttpStatus.CONFLICT" in ctl
    assert (ws / "src/test/java/com/example/bustripwebapp/service/TripApprovalApproveServiceTest.java").is_file()
    cfg = (ws / MAIN / "config/SecurityConfig.java").read_text()
    assert '.requestMatchers(HttpMethod.POST, "/api/tripapprovals/*/approve").hasAnyRole("ADMIN", "FLEET_MANAGER")' in cfg
    assert _cfg(ws, "trip-approval")["verbs"] == ["approve", "reject"]
    assert any("TripApprovalApproveService" in w for w in made["written"])
    # a second run writes nothing new and keeps the decisions
    again = java_app.foundation(ws)
    assert not any("Approve" in w or "Reject" in w for w in again["written"])


def test_with_no_approval_story_only_admin_decides(tmp_path):
    ws = _pc_like(tmp_path)
    stories = [s for s in json.loads((ws / "docs/aai/user_stories.json").read_text()) if s["id"] != "US-9"]
    (ws / "docs/aai/user_stories.json").write_text(json.dumps(stories))
    assert java_approval.approver_roles(ws) == ["admin"]


def test_a_record_that_needs_approval_gets_it_from_the_approvals(tmp_path):
    ws = _pc_like(tmp_path)
    java_app.foundation(ws)
    link = (ws / MAIN / "service/ApprovalLink.java").read_text()
    assert "record.setApproved(" in link and "getTripId()" in link and '"APPROVED".equals(a.getStatus())' in link
    create = (ws / MAIN / "service/TripRecordingCreateService.java").read_text()
    assert "@org.springframework.beans.factory.annotation.Autowired(required = false)" in create
    assert create.index("approvalLink.apply(tripRecording)") < create.index("requireValid(tripRecording);")
    cfg = _cfg(ws, "trip-recording")
    assert cfg["link"]["key"] == "tripId" and cfg["link"]["root"] == "/api/tripapprovals"
    assert set(cfg["link"]["seed"]) >= {"tripId", "destination", "budget"}
    assert [f["name"] for f in cfg["fields"] if f.get("derived")] == ["approved"]
    java_app.foundation(ws)
    assert (ws / MAIN / "service/TripRecordingCreateService.java").read_text().count("approvalLink.apply") == 1


def test_the_screens_show_one_language_and_load_their_records():
    js_text = java_ui.APP_JS
    for needed in ("function fl(f)", "function st(code)", "decide-", "not_pending", "AAI_APP_AR", "reload();  // fix v29",
                   "S.link.seed", "out.decision"):
        assert needed in js_text, needed
    assert 'el("th", {}, fl(f))' in js_text and "label(f.name) + (f.required" not in js_text
