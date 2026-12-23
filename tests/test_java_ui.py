"""Working screens AAI generates for a scaffolded Spring Boot app (aai/harness/java_ui.py, fix v19)."""
import json
import re

from aai.harness import java_app, java_ui
from aai.quality import evidence, system_test

from tests.test_java_app import _project


def _cfg(page: str) -> dict:
    return json.loads(re.search(r"window.AAI_SCREEN = (\{.*?\});</script>", page, re.S).group(1))


def test_a_screen_with_an_api_gets_a_form_and_a_list_and_one_without_is_not_built(tmp_path):
    ws = _project(tmp_path)
    (ws / "docs/aai/mockups/driver-list-ar.html").write_text("<html><head><title>السائقون</title></head></html>",
                                                             encoding="utf-8")
    (ws / "docs/aai/mockups/trip-history.html").write_text("<h1>Trip history</h1>")
    made = java_app.foundation(ws)
    assert made["not_built"] == ["trip-history"]
    static = ws / "src/main/resources/static"
    page = (static / "screens/driver-list.html").read_text(encoding="utf-8")
    assert '<meta charset="utf-8">' in page and 'data-aai-built="true"' in page and 'src="/aai/app.js"' in page
    cfg = _cfg(page)
    assert (cfg["root"], cfg["ops"], cfg["title"], cfg["title_ar"]) == ("/api/drivers", ["create", "list"], "Drivers",
                                                                        "السائقون")
    assert [f["name"] for f in cfg["fields"]] == ["name", "hired"]
    history = (static / "screens/trip-history.html").read_text(encoding="utf-8")
    assert 'data-aai-built="false"' in history and _cfg(history)["built"] is False
    home = (static / "index.html").read_text(encoding="utf-8")
    assert "/api/" not in home.split("AAI_NAV")[0] and '"home": true' in home
    assert "aaiSelfTest" in (static / "aai/app.js").read_text(encoding="utf-8")
    # fix v34: no copy of the approved design in the app, and no link to one
    assert not (static / "screens/design").exists()
    app_js = (static / "aai/app.js").read_text(encoding="utf-8")
    assert "/screens/design/" not in app_js and "Approved design" not in app_js and "التصميم المعتمد\"" not in app_js


def test_utf8_is_forced_and_the_session_cookie_is_same_site_strict_once(tmp_path):
    ws = _project(tmp_path)
    props = ws / "src/main/resources/application.properties"
    props.parent.mkdir(parents=True, exist_ok=True)
    props.write_text("spring.application.name=x\nserver.servlet.encoding.charset=UTF-8\n")
    java_app.foundation(ws)
    java_app.foundation(ws)
    text = props.read_text()
    assert text.count("server.servlet.encoding.charset") == 1
    assert text.count("server.servlet.encoding.force=true") == 1
    assert text.count("server.servlet.session.cookie.same-site=strict") == 1


def test_a_refused_save_answers_with_its_problems(tmp_path):
    ws = _project(tmp_path)
    ctl = next((ws / "src/main/java").rglob("DriverCreateController.java"))
    old = ctl.read_text().replace(
        'ResponseEntity.badRequest().body(java.util.Map.of("problems", String.valueOf(invalid.getMessage())))',
        "ResponseEntity.badRequest().build()").replace("ResponseEntity<?> create", "ResponseEntity<Driver> create")
    ctl.write_text(old)  # a controller from an earlier version
    assert java_ui.upgrade_controllers(ws) == [ctl.relative_to(ws).as_posix()]
    text = ctl.read_text()
    assert "ResponseEntity<?> create" in text and 'Map.of("problems"' in text and ".badRequest().build()" not in text
    assert java_ui.upgrade_controllers(ws) == []


def test_garbled_text_is_recognised_and_real_text_is_not():
    garbled = "مرحبا بكم في الرحلات".encode("utf-8").decode("cp1252", errors="replace")
    assert evidence.MOJIBAKE.search(garbled)
    assert evidence.MOJIBAKE.search("أرشفة".encode("utf-8").decode("latin-1"))
    for fine in ("مرحبا بكم", "Café Ø 12 Ãbc", "Drivers - 2031-01-01"):
        assert not evidence.MOJIBAKE.search(fine)


def test_the_system_test_report_lists_the_forms_and_the_screens_not_built():
    ev = {"verdict": "PASS", "traceability": [], "coverage": {},
          "forms": [{"page": "/screens/driver-list.html", "ok": True, "confirmed": True, "status": 201},
                    {"page": "/screens/trip-planning.html", "ok": False, "status": 400, "problems": "dates overlap"}],
          "findings": [{"check": "screen", "severity": "major", "message": "/screens/trip-history.html is marked"
                        " 'Not built yet'"}]}
    _, md = system_test.report(ev, [], "http://127.0.0.1:18080")
    assert "/screens/driver-list.html: PASS" in md and "FAIL, HTTP 400 (dates overlap)" in md
    assert "Not built yet" in md


def test_v34_copies_of_the_mockups_from_earlier_versions_are_removed(tmp_path):
    ws = _project(tmp_path)
    old = ws / "src/main/resources/static/screens/design"
    old.mkdir(parents=True)
    (old / "driver-list.html").write_text('<html><body data-help-id="driver-list-design"></body></html>')
    (old / "gone-screen.html").write_text('<html><body data-help-id="gone-screen-design"></body></html>')
    (old / "own.html").write_text("<html><body>a page someone else put here</body></html>")
    java_app.foundation(ws)
    assert sorted(p.name for p in old.iterdir()) == ["own.html"]
    (old / "own.html").unlink()
    java_app.foundation(ws)
    assert not old.exists()
