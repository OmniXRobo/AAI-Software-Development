"""AAI repairs a Spring Boot pom.xml itself (found on the intranet PC, V1.0.26 task #39: no spring-boot-starter-parent,
so `mvn -o verify` failed on missing dependency versions before compiling anything)."""
import xml.etree.ElementTree as ET
from pathlib import Path

from aai.harness import maven_pom
from aai.harness.policy import Policy
from aai.harness.tools import ToolContext, builtin_registry

POM39 = (Path(__file__).parent / "data" / "pom_task39.xml").read_text(encoding="utf-8")
NS = "{http://maven.apache.org/POM/4.0.0}"


def _parent_version(text):
    root = ET.fromstring(text)
    return root.find(f"{NS}parent/{NS}artifactId").text, root.find(f"{NS}parent/{NS}version").text, \
        root.find(f"{NS}version").text


def test_the_task_39_pom_gets_its_parent(monkeypatch):
    monkeypatch.setattr(maven_pom, "repositories", lambda: [])
    new, notes = maven_pom.repair(POM39)
    assert _parent_version(new) == ("spring-boot-starter-parent", maven_pom.SEED_BOOT_VERSION, "0.0.1-SNAPSHOT")
    assert any("added the Spring Boot parent" in n for n in notes) and any("0.0.1-SNAPSHOT" in n for n in notes)
    assert "mssql-jdbc" in new and "spring-boot-starter-test" in new
    assert maven_pom.repair(new)[1] == []  # repaired once, nothing more to do


def test_parent_follows_the_offline_repository(tmp_path, monkeypatch):
    repo = tmp_path / "maven-repository"
    for v in ("3.2.1", "3.5.16", "3.4.0"):
        d = repo.joinpath(*maven_pom.PARENT_PATH, v)
        d.mkdir(parents=True)
        (d / f"spring-boot-starter-parent-{v}.pom").write_text("<project/>")
    monkeypatch.setattr(maven_pom, "repositories", lambda: [repo])
    assert maven_pom.boot_version() == "3.5.16"
    old = maven_pom.template("com.example", "bus", boot="2.7.5").replace("<java.version>11", "<java.version>1.8")
    new, notes = maven_pom.repair(old)
    assert _parent_version(new)[1] == "3.5.16" and "<java.version>17</java.version>" in new
    assert any("not in the offline Maven repository" in n for n in notes)


def test_a_pom_that_is_not_xml_is_rebuilt_from_the_template(monkeypatch):
    monkeypatch.setattr(maven_pom, "repositories", lambda: [])
    broken = POM39.replace("<version>2.7.5</version>", "<version>2.7.5</version>2.7.5</version>")
    new, notes = maven_pom.repair(broken)
    root = ET.fromstring(new)
    assert root.find(f"{NS}artifactId").text == "bus-trip-webapp" and "rebuilt" in notes[0]
    assert _parent_version(new)[0] == "spring-boot-starter-parent"


def test_other_projects_are_left_alone():
    plain = "<project><modelVersion>4.0.0</modelVersion><groupId>a</groupId><artifactId>b</artifactId></project>"
    assert maven_pom.repair(plain) == (plain, [])


def test_write_file_saves_the_repaired_pom(tmp_path, monkeypatch):
    monkeypatch.setattr(maven_pom, "repositories", lambda: [])
    ctx = ToolContext(Policy(tmp_path, {"write_file"}, set(), 60, 10000), task_id=1, project_id=1, services={})
    args = {"path": "pom.xml", "content": POM39}
    r = builtin_registry().execute(ctx, "write_file", args)
    assert r.ok and "AAI corrected this pom.xml" in r.output
    assert args["content"] == POM39  # the recorded call is unchanged
    assert _parent_version((tmp_path / "pom.xml").read_text())[0] == "spring-boot-starter-parent"


def test_repair_file_keeps_a_backup_and_scaffold_writes_a_new_pom(tmp_path, monkeypatch):
    monkeypatch.setattr(maven_pom, "repositories", lambda: [])
    (tmp_path / "pom.xml").write_text(POM39)
    assert maven_pom.repair_file(tmp_path)
    assert (tmp_path / "docs/aai/backups/pom.xml.before-repair").read_text() == POM39
    fresh = tmp_path / "fresh"
    assert maven_pom.scaffold(fresh, "Bus Trip Web App") and not maven_pom.scaffold(fresh, "again")
    root = ET.fromstring((fresh / "pom.xml").read_text())
    assert root.find(f"{NS}artifactId").text == "bus-trip-web-app"
    assert maven_pom.repair((fresh / "pom.xml").read_text())[1] == []
