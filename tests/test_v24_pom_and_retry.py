"""fix v24: after v23, #64 on the intranet PC failed at step 76: pom.xml had gained maven-surefire-plugin and
maven-failsafe-plugin 3.0.0-M5, which the offline Maven repository does not hold, so even AAI's restore could not get
a passing build. And Retry resumed the old #64 at step 70. AAI now repairs pom.xml itself, keeps the model away from
it, stops without handing a broken build to the model, and Retry of a whole-app task starts a new task."""
from pathlib import Path

import aai.harness.loop  # noqa: F401 - binds run_argv before any test patches it
from aai.harness import java_restore, maven_pom
from aai.harness.loop import AgentRunner
from aai.harness.policy import Policy
from aai.harness.tools import ToolContext, _write_file

from tests.test_java_app import _project
from tests.test_v23_keep_green import BASE, _Hooks, _damage

M5 = """
      <plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-surefire-plugin</artifactId>
        <version>3.0.0-M5</version>
      </plugin>
      <plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-failsafe-plugin</artifactId>
        <version>3.0.0-M5</version>
      </plugin>
"""
OUT = ("[ERROR] Plugin org.apache.maven.plugins:maven-failsafe-plugin:3.0.0-M5 or one of its dependencies could not be"
       " resolved: Cannot access central in offline mode\n"
       "[ERROR] Plugin org.apache.maven.plugins:maven-surefire-plugin:3.0.0-M5 or one of its dependencies could not be"
       " resolved: Cannot access central in offline mode")


def _with_m5(ws: Path) -> None:
    pom = ws / "pom.xml"
    text = pom.read_text()
    if "</plugins>" in text:
        text = text.replace("</plugins>", M5 + "    </plugins>", 1)
    else:
        text = text.replace("</build>", "  <plugins>" + M5 + "    </plugins>\n  </build>", 1)
    pom.write_text(text)


def test_unresolvable_plugins_are_dropped_and_the_boot_plugin_only_loses_its_version(tmp_path):
    ws = _project(tmp_path)
    _with_m5(ws)
    text = (ws / "pom.xml").read_text().replace("<artifactId>spring-boot-maven-plugin</artifactId>",
                                                 "<artifactId>spring-boot-maven-plugin</artifactId><version>9.9.9</version>", 1)
    out = OUT + "\n[ERROR] Plugin org.springframework.boot:spring-boot-maven-plugin:9.9.9 or one of its dependencies" \
                " could not be resolved"
    assert maven_pom.pom_problem(out) and not maven_pom.pom_problem("cannot find symbol")
    new, notes = maven_pom.drop_plugins(text, out)
    assert "maven-failsafe-plugin" not in new and "maven-surefire-plugin" not in new and "3.0.0-M5" not in new
    assert "spring-boot-maven-plugin" in new and "9.9.9" not in new
    assert len(notes) == 3


def test_rebuild_keeps_the_project_name_and_the_managed_dependencies(tmp_path):
    ws = _project(tmp_path)
    before = (ws / "pom.xml").read_text()
    broken = before.replace("</dependencies>", "<dependency><groupId>x</groupId></dependencies>", 1) + "<junk"
    new, notes = maven_pom.rebuild(broken)
    assert "<artifactId>spring-boot-starter-web</artifactId>" in new and "3.0.0-M5" not in new
    assert notes and "rebuilt" in notes[0]
    assert "<groupId>x</groupId>" not in new


def test_fix_pom_writes_a_backup_and_keeps_the_jar_name(tmp_path):
    ws = _project(tmp_path)
    _with_m5(ws)
    notes = java_restore.fix_pom(ws, OUT)
    text = (ws / "pom.xml").read_text()
    assert notes and "maven-failsafe-plugin" not in text and "<finalName>app</finalName>" in text
    assert "maven-failsafe-plugin" in (ws / "docs/aai/backups/pom.xml.before-fix").read_text()


def test_the_model_cannot_change_pom_xml(tmp_path):
    ws = _project(tmp_path)
    before = (ws / "pom.xml").read_text()
    ctx = ToolContext(policy=Policy(workspace=ws, allowed_tools={"write_file"}))
    r = _write_file(ctx, {"path": "pom.xml", "content": before.replace("</plugins>", M5 + "</plugins>")})
    assert not r.ok and r.data["blocked"] == "aai_owned"
    assert (ws / "pom.xml").read_text() == before


class _Maven(AgentRunner):
    """A build that fails while pom.xml names the 3.0.0-M5 plugins or the controller is damaged."""

    def __init__(self, ws):
        self.ws = ws
        self.model_called = False

    def _verify(self, ctx, cmds):
        if "3.0.0-M5" in (self.ws / "pom.xml").read_text():
            return [{"argv": ["mvn"], "ok": False, "output": OUT}]
        if "service.get(" in (self.ws / BASE / "controller/DriverCreateController.java").read_text():
            return [{"argv": ["mvn"], "ok": False, "output": "[ERROR] cannot find symbol"}]
        return [{"argv": ["mvn"], "ok": True, "output": ""}]

    def _llm(self, *a, **k):  # pragma: no cover - must not be reached
        self.model_called = True
        raise AssertionError("the model was asked")


def test_64s_combined_damage_is_repaired_before_the_model_starts(tmp_path):
    ws = _project(tmp_path)
    _with_m5(ws)
    _damage(ws)
    me, hooks = _Maven(ws), _Hooks()
    ctx = ToolContext(policy=Policy(workspace=ws, allowed_tools={"write_file"}), task_id=64)
    state = {"step": 70, "messages": [{"role": "user", "content": "old"}]}  # a resumed #64, saved before v24
    stopped = me._green_start(hooks, state, ctx, [["mvn"]], {"instructions": "Build the application"})
    assert stopped is None and state["green_snapshot"]
    note = state["restore_note"]
    assert "maven-failsafe-plugin" in note and "DriverCreateController.java" in note and "TripService.java" in note
    assert "The build and tests pass now" in note


def test_a_build_aai_cannot_repair_stops_the_task_without_the_model(tmp_path):
    ws = _project(tmp_path)

    class Never(_Maven):
        def _verify(self, ctx, cmds):
            return [{"argv": ["mvn"], "ok": False, "output": "[ERROR] something AAI cannot repair"}]

    me, hooks = Never(ws), _Hooks()
    ctx = ToolContext(policy=Policy(workspace=ws, allowed_tools={"write_file"}), task_id=64)
    stopped = me._green_start(hooks, {"step": 70, "messages": []}, ctx, [["mvn"]],
                              {"instructions": "Build the application"})
    assert stopped is not None and stopped.status == "failed"
    assert "without giving the broken build to the model" in stopped.error
    assert "something AAI cannot repair" in stopped.error and not me.model_called


def test_an_item_task_with_a_broken_build_still_goes_to_the_model(tmp_path):
    ws = _project(tmp_path)

    class Never(_Maven):
        def _verify(self, ctx, cmds):
            return [{"argv": ["mvn"], "ok": False, "output": "[ERROR] cannot find symbol"}]

    ctx = ToolContext(policy=Policy(workspace=ws, allowed_tools={"write_file"}), task_id=70)
    task = {"instructions": "THIS TASK: build only plan item D2 (Trips)."}
    assert Never(ws)._green_start(_Hooks(), {"step": 0, "messages": []}, ctx, [["mvn"]], task) is None
