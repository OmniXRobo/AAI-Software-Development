"""fix v27: on the intranet PC the trip recording form test set every Boolean to false; the rule "Trip must be
approved" refused it (correctly), AAI's own refused request counted as a blocking browser error, and three fix
cycles were spent on a rule that was right. The form test now fills the fields a rule reads as the service's tests
fill a valid record; a refusal of that record still fails, with the cause."""
import re
from pathlib import Path

from aai.harness import java_app, java_ui
from aai.harness.java_ui import _js_value

from tests.test_java_app import _project

B = "src/main/java/com/example/bustripwebapp"
T = "src/test/java/com/example/bustripwebapp"


def test_java_sample_values_become_form_values():
    assert _js_value('"Sample"') == "Sample" and _js_value("Boolean.TRUE") is True and _js_value("false") is False
    assert _js_value("LocalDate.of(2026, 1, 15)") == "2026-01-15"
    assert _js_value("LocalDateTime.of(2026, 1, 15, 9, 0)") == "2026-01-15T09:00"
    assert _js_value('new BigDecimal("10.00")') == "10.00" and _js_value("1L") == "1"
    assert _js_value("someCall()") is None


def _with_rule(ws: Path, rule: str, extra_sample: str = "") -> None:
    svc = next((ws / B / "service").glob("DriverCreateService.java"))
    svc.write_text(svc.read_text(encoding="utf-8").replace("        // AAI:RULES-END", rule + "        // AAI:RULES-END"))
    test = next((ws / T / "service").glob("DriverCreateServiceTest.java"))
    text = test.read_text(encoding="utf-8")
    if extra_sample:
        text = re.sub(r"(private static Driver sample\(\) \{\n(?:.*\n)*?)(        return)", r"\1" + extra_sample + r"\2",
                      text, count=1)
    test.write_text(text)


def test_fields_a_rule_reads_get_the_valid_samples_value(tmp_path):
    ws = _project(tmp_path)
    _with_rule(ws, '        if (driver.getName() == null || !driver.getName().startsWith("S")) {\n'
                   '            problems.add("Name must start with S");\n        }\n')
    ent = java_ui.entity_ops(ws)["Driver"]
    name = next(f for f in ent["fields"] if f["name"] == "name")
    hired = next(f for f in ent["fields"] if f["name"] == "hired")
    assert name["rule"] and name["sample"] == "Sample" and "rule" not in hired
    assert "sample_status" not in ent


def test_a_valid_record_that_needs_a_status_the_form_cannot_set_is_named(tmp_path):
    ws = _project(tmp_path)
    _with_rule(ws, '        if (!"APPROVED".equals(driver.getStatus())) {\n            problems.add("Must be approved");\n'
                   '        }\n', '        driver.setStatus("APPROVED");\n')
    assert java_ui.entity_ops(ws)["Driver"]["sample_status"] == "APPROVED"
    java_app.foundation(ws)
    js = (ws / "src/main/resources/static/aai/app.js").read_text(encoding="utf-8")
    assert "needs_status" in js and "f.rule && f.sample !== undefined" in js
