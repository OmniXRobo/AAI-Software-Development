"""fix v26: on the intranet PC, platform verification failed with "The application exited with code 1 while
starting". v24 had rebuilt pom.xml from AAI's template, where H2 was test-only: the tests passed, but app.jar (which
run.json starts on H2) stopped with "Cannot load driver class: org.h2.Driver". The row showed only the exit code."""
import re
from pathlib import Path

from aai.harness import java_app, maven_pom
from aai.quality.evidence import start_cause

from tests.test_java_app import _project


def _h2(text):
    return re.search(r"<artifactId>h2</artifactId>\s*<scope>(\w+)</scope>", text).group(1)


def test_the_template_and_a_rebuilt_pom_ship_the_h2_driver_in_the_jar():
    assert _h2(maven_pom.template("com.example", "app")) == "runtime"
    new, _ = maven_pom.rebuild(maven_pom.template("com.example", "app").replace("runtime</scope>", "test</scope>"))
    assert _h2(new) == "runtime"


def test_ensure_pom_moves_h2_out_of_test_scope_and_adds_missing_starters(tmp_path):
    ws = _project(tmp_path)
    pom = ws / "pom.xml"
    text = pom.read_text().replace("<scope>runtime</scope>", "<scope>test</scope>")
    text = re.sub(r"\s*<dependency>\s*<groupId>org.springframework.boot</groupId>\s*<artifactId>spring-boot-starter-web"
                  r"</artifactId>\s*</dependency>", "", text)
    pom.write_text(text)
    added = java_app.ensure_pom(ws)
    assert any("H2" in a for a in added) and "spring-boot-starter-web" in added
    assert _h2(pom.read_text()) == "runtime" and "spring-boot-starter-web" in pom.read_text()
    assert java_app.ensure_pom(ws) == []


def test_the_startup_error_names_the_cause_from_the_log(tmp_path):
    log = tmp_path / "server.log"
    log.write_text("... ERROR o.s.boot.SpringApplication : Application run failed\n"
                   "org.springframework.beans.factory.BeanCreationException: Error creating bean\n"
                   "Caused by: java.lang.IllegalStateException: Cannot load driver class: org.h2.Driver\n")
    why = start_cause(log)
    assert "Cannot load driver class: org.h2.Driver" in why and "server.log" in why
    log.write_text("***************************\nAPPLICATION FAILED TO START\n***************************\n\n"
                   "Description:\n\nWeb server failed to start. Port 8080 was already in use.\n\n\nAction:\n")
    assert "Port 8080 was already in use" in start_cause(log)
    assert start_cause(tmp_path / "none.log") == ""
