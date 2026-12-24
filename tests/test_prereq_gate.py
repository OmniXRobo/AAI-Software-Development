"""Missing build tools are an environment prerequisite, not a code problem (V1.0.26 patch 002).

Found on the intranet PC: Java 1.8, no javac, no Maven. The recovery agent then looped on sudo, apt-get, wget, curl,
tar, 7z and sh, wrote a text file named apache-maven-3.8.4-bin.tar.gz and extract_maven.sh, and used up its attempts.
"""
import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

from aai.harness import portable_runtime as pr
from aai.harness import prereq_gate as gate
from aai.harness.policy import Policy
from aai.harness.tools import ToolContext, builtin_registry
from conftest import act
from test_runtime_bundle import POSIX, _bundle

PY = Path(sys.executable).name


@pytest.fixture
def no_jdk(monkeypatch, tmp_path):
    """The reported PC: java 1.8 on PATH, no javac, no mvn. Switch it with state['ok'] = True ("installed")."""
    monkeypatch.setenv("AAI_TOOLS_DIR", str(tmp_path / "AAI" / "development_tools"))
    state = {"ok": False, "probes": 0}

    def probe(exe, base=None, folder=None):
        state["probes"] += 1
        if state["ok"]:
            return {"tool": exe, "path": f"/tools/{exe}", "status": "installed", "version": "17.0.21", "detail": ""}
        if exe == "java":
            return {"tool": exe, "path": "/usr/bin/java", "status": "outdated", "version": "1.8.0_503", "detail": ""}
        return {"tool": exe, "path": None, "status": "missing", "version": None, "detail": ""}

    monkeypatch.setattr(pr, "probe", probe)
    return state


def _maven(monkeypatch):
    """Verification that needs Java and Maven, without depending on what this machine has installed."""
    monkeypatch.setattr(pr, "required_tools", lambda cmds: ["java", "javac", "mvn"] if cmds else [])


# --- the recovery agent itself ----------------------------------------------------------------------------------
def test_recovery_agent_is_blocked_on_prerequisites_before_any_model_call(factory, fake_server, no_jdk, monkeypatch):
    _maven(monkeypatch)
    o = factory.orchestrator
    pid = o.create_project(name="Bus", created_by="admin", automation_mode="fully_automatic")
    fake_server.replies = [act("run_command", argv=["sudo", "apt-get", "update"])] * 10
    tid = o.create_task(project_id=pid, title="RECOVERY: build", agent_id="technical_recovery",
                        verify_commands=[["mvn", "-q", "verify"]], created_by="admin", max_attempts=2)
    assert o.run_once() == "blocked"
    t = o.task(tid)
    assert t["status"] == "blocked" and gate.is_prereq_error(t["error"])
    assert "java (outdated, version 1.8.0_503)" in t["error"] and "mvn (missing" in t["error"]
    assert "RUNTIME_MANAGER.cmd install-bundle" in t["error"]
    assert not [r for r in fake_server.requests if "chat" in r["path"]]  # the model was never asked
    kinds = [e["kind"] for e in o.events(tid)]
    assert "retry_scheduled" not in kinds and "prerequisites_blocked" in kinds  # no second attempt
    assert o.run_once() is None
    # Once the tools are there, Retry runs it normally.
    no_jdk["ok"] = True
    fake_server.replies = [act("finish", summary="nothing to fix")]
    monkeypatch.setattr(pr, "required_tools", lambda cmds: [])
    o.control(tid, "retry", "admin")
    assert o.task(tid)["status"] == "queued"


def test_coding_agent_preflight_stop_is_blocked_not_failed(factory, fake_server, no_jdk, monkeypatch):
    _maven(monkeypatch)
    o = factory.orchestrator
    pid = o.create_project(name="Bus", created_by="admin", automation_mode="fully_automatic")
    tid = o.create_task(project_id=pid, title="Build", agent_id="autonomous_coding",
                        verify_commands=[["mvn", "-q", "verify"]], created_by="admin")
    assert o.run_once() == "blocked"
    assert "source-only" in o.task(tid)["error"]  # the coding agent keeps its source-only option


def test_installing_tools_from_a_task_stops_it_as_blocked(factory, fake_server):
    """sudo / apt-get / wget are refused by policy; the second attempt ends the task instead of four errors."""
    o = factory.orchestrator
    pid = o.create_project(name="Bus", created_by="admin", automation_mode="fully_automatic")
    fake_server.replies = [act("run_command", argv=["sudo", "apt-get", "update"]),
                           act("run_command", argv=["wget", "https://downloads.apache.org/maven/x.tar.gz"]),
                           act("finish", summary="never reached")]
    tid = o.create_task(project_id=pid, title="Recover", agent_id="technical_recovery", created_by="admin")
    assert o.run_once() == "blocked"
    t = o.task(tid)
    assert gate.is_prereq_error(t["error"]) and "tried to install or download" in t["error"]
    obs = [e["data"] for e in o.events(tid) if e["kind"] == "observation"]
    assert len(obs) == 2 and "Tools cannot be installed" in obs[0]["output"]


def test_missing_build_tool_at_run_time_stops_the_task(factory, fake_server, monkeypatch):
    real = pr.resolve_command

    def resolve(argv, env, paths):
        if pr.name_of(argv[0]) == "mvn":
            raise FileNotFoundError("Approved executable not found: mvn")
        return real(argv, env, paths)
    monkeypatch.setattr(pr, "resolve_command", resolve)
    o = factory.orchestrator
    pid = o.create_project(name="Bus", created_by="admin", automation_mode="fully_automatic")
    fake_server.replies = [act("run_command", argv=["mvn", "-version"]), act("finish", summary="x")]
    tid = o.create_task(project_id=pid, title="Fix", agent_id="backend_development", created_by="admin")
    assert o.run_once() == "blocked"
    assert "mvn (missing" in o.task(tid)["error"]


# --- no fake archives or download scripts in the project ---------------------------------------------------------
def _ctx(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    pol = Policy(ws, {"write_file", "edit_file"})
    return ToolContext(pol, task_id=1, project_id=1, services={}), builtin_registry(), ws


def test_write_file_refuses_fake_archives_and_toolchain_scripts(tmp_path):
    ctx, reg, ws = _ctx(tmp_path)
    for path, content in [
            ("apache-maven-3.8.4-bin.tar.gz", "Download the Maven binary from https://downloads.apache.org/..."),
            ("lib/app.jar", "not a jar"), ("tools/jdk.zip", "x"), ("setup.exe", "MZ"),
            ("extract_maven.sh", "#!/bin/bash\ntar -xzf apache-maven-3.8.4-bin.tar.gz"),
            ("extract_maven.sh", "#!/bin/bash\nunzip apache-maven-3.8.4-bin.zip -d apache-maven-3.8.4"),
            ("install.cmd", "choco install openjdk17"),
            ("get.ps1", "Invoke-WebRequest https://example.org/jdk.zip -OutFile jdk.zip"),
            ("setup.sh", "sudo apt-get install -y maven")]:
        r = reg.execute(ctx, "write_file", {"path": path, "content": content})
        assert not r.ok and "Refused" in r.output and "RUNTIME_MANAGER" in r.output, (path, r.output)
        assert not (ws / path).exists()
    # Ordinary project files are untouched by the rule, including docs that mention the commands.
    for path, content in [("run.sh", "#!/bin/sh\npython -m app\n"), ("docs/SETUP.md", "Run: wget https://x/y.tar.gz"),
                          ("src/Main.java", "class Main {}"), ("pom.xml", "<project/>")]:
        assert reg.execute(ctx, "write_file", {"path": path, "content": content}).ok, path
    r = reg.execute(ctx, "edit_file", {"path": "run.sh", "old_text": "python -m app",
                                       "new_text": "curl -O https://downloads.apache.org/maven/m.tar.gz"})
    assert not r.ok and "Refused" in r.output


# --- the portable runtime unpacked next to AAI is found and used -------------------------------------------------
@POSIX
def test_bundle_next_to_aai_is_detected_verified_and_installed(tmp_path, monkeypatch):
    (tmp_path / "staging").mkdir()
    staged = _bundle(tmp_path / "staging")
    aai = tmp_path / "AAI"
    tools = aai / "development_tools"
    monkeypatch.setenv("AAI_TOOLS_DIR", str(tools))
    # Unpacked beside the AAI folder, the way the ZIP opens: AAI_Portable_Runtime_.../AAI_Portable_Runtime_...
    outer = tmp_path / "AAI_Portable_Runtime_Linux_x64"
    shutil.copytree(staged, outer / "AAI_Portable_Runtime_Linux_x64")
    assert gate.find_bundles() == [(outer / "AAI_Portable_Runtime_Linux_x64").resolve()]
    env = {"PATH": "/nonexistent"}
    assert pr.preflight([["npm", "test"]], env)[0]["status"] == "missing"
    result = gate.check([["npm", "test"]], env)
    assert result["missing"] == [], result
    assert result["auto_install"][0]["result"] == "installed"
    assert pr.portable_paths(tools)["node"].is_relative_to(tools.resolve())
    # Unchanged bundle: not verified again on every task.
    assert gate.auto_install() == []


@POSIX
def test_tampered_bundle_is_not_used_and_the_reason_is_shown(tmp_path, monkeypatch):
    (tmp_path / "staging").mkdir()
    staged = _bundle(tmp_path / "staging")
    monkeypatch.setenv("AAI_TOOLS_DIR", str(tmp_path / "AAI" / "development_tools"))
    b = tmp_path / "AAI_Portable_Runtime_Linux_x64"
    shutil.copytree(staged, b)
    victim = next((b / "archives").iterdir())
    victim.write_bytes(victim.read_bytes() + b"x")
    result = gate.check([["npm", "test"]], {"PATH": "/nonexistent"})
    assert result["missing"] and result["auto_install"][0]["result"] == "rejected"
    text = gate.guidance(result["missing"], result["auto_install"])
    assert "not used" in text and "SHA-256" in text
    assert not (tmp_path / "AAI" / "development_tools" / "node").exists()


def test_find_bundles_ignores_unrelated_folders(tmp_path):
    (tmp_path / "Projects" / "archives").mkdir(parents=True)
    (tmp_path / "Projects" / gate.MANIFEST).write_text("{}")
    assert gate.find_bundles([tmp_path]) == []
    assert gate.find_bundles([tmp_path / "missing"]) == []
    env_b = tmp_path / "D" / "bundle"
    (env_b / "archives").mkdir(parents=True)
    (env_b / gate.MANIFEST).write_text("{}")
    assert gate.find_bundles([env_b]) == [env_b.resolve()]  # AAI_RUNTIME_BUNDLE points at it directly


def test_helpers():
    assert gate.missing_tool("Command unavailable: mvn: Approved executable not found: mvn") == "mvn"
    assert gate.missing_tool("Approved executable not found: pytest") is None  # not a toolchain
    assert gate.install_attempt(["sudo", "apt-get", "update"]) and gate.install_attempt(["7z", "x", "a"])
    assert gate.install_attempt(["curl.exe", "-O", "x"]) and not gate.install_attempt(["mvn", "-v"])
    assert not gate.install_attempt("sudo") and not gate.install_attempt([])


@POSIX
def test_bundle_inside_the_aai_folder_nested_twice_is_found(tmp_path, monkeypatch):
    """Found on the intranet PC: the bundle was unpacked inside the AAI folder, and Extract All nests it."""
    (tmp_path / "staging").mkdir()
    staged = _bundle(tmp_path / "staging")
    aai = tmp_path / "AAI_Software_Factory"
    monkeypatch.setenv("AAI_TOOLS_DIR", str(aai / "development_tools"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "profile"))
    deep = aai / "AAI_Portable_Runtime_Windows_x64" / "AAI_Portable_Runtime_Windows_x64" / "AAI_Portable_Runtime_Windows_x64"
    shutil.copytree(staged, deep)
    (aai / "home" / "archives").mkdir(parents=True)  # unrelated folders are not taken for a bundle
    assert gate.find_bundles() == [deep.resolve()]
    assert gate.check([["npm", "test"]], {"PATH": "/nonexistent"})["missing"] == []


def test_bundle_in_downloads_is_found(tmp_path, monkeypatch):
    monkeypatch.setenv("AAI_TOOLS_DIR", str(tmp_path / "AAI" / "development_tools"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "profile"))
    b = tmp_path / "profile" / "Downloads" / "AAI_Portable_Runtime_Windows_x64"
    (b / "archives").mkdir(parents=True)
    (b / gate.MANIFEST).write_text("{}")
    assert gate.find_bundles() == [b.resolve()]


def test_project_files_name_the_build_tools_when_verification_does_not(tmp_path, no_jdk):
    ws = tmp_path / "ws"
    ws.mkdir()
    assert gate.check([], {}, workspace=ws)["missing"] == []
    (ws / "pom.xml").write_text("<project/>")
    missing = gate.check([], {}, workspace=ws, auto=False)["missing"]
    assert [m.split()[0] for m in missing] == ["java", "javac", "mvn"]
    assert gate.check([[PY, "-c", "1"]], {}, workspace=ws, auto=False)["missing"]  # python names no build tool


def test_environment_failures_are_recognised():
    assert gate.is_environment_failure("4 consecutive tool errors; last: BLOCKED by policy: Executable 'apt-get' is"
                                       " not in the allowed list for this agent.")
    assert gate.is_environment_failure("Command unavailable: mvn: Approved executable not found: mvn")
    assert gate.is_environment_failure(gate.PREFIX + ": mvn")
    assert not gate.is_environment_failure("BLOCKED by policy: Executable 'rm' is not in the allowed list")
    assert not gate.is_environment_failure("Verification still failing after 3 attempts.")
    assert not gate.is_environment_failure(None)


def test_report_command_prints_what_it_found(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AAI_TOOLS_DIR", str(tmp_path / "AAI" / "development_tools"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "profile"))
    assert gate.main([]) == 0
    out = capsys.readouterr().out
    assert gate.VERSION in out and "runtime bundles found: none" in out and "java" in out


def test_guidance_names_the_package_that_holds_the_missing_tool():
    """Found on the intranet PC: .NET was missing, and the message sent the person to the package without .NET."""
    java, net = "AAI_Portable_Runtime_Windows_x64.zip", "AAI_Portable_Runtime_DotNet_Windows_x64.zip"
    text = gate.guidance(["dotnet (missing, version unknown)"])
    assert net in text and java not in text and gate.is_prereq_error(text)
    text = gate.guidance(["java (outdated, version 1.8.0)", "mvn (missing, version unknown)"])
    assert java in text and net not in text
    text = gate.guidance(["mvn (missing, version unknown)", "dotnet (missing, version unknown)"])
    assert java in text and net in text
    text = gate.guidance(["gradle (missing, version unknown)"])  # in no ready package: say so
    assert java not in text and net not in text and "No ready AAI package holds gradle" in text
    assert "3." not in text and "2. Retry this stage." in text
    text = gate.guidance(["build tools (the agent tried to install or download them: sudo apt-get update)"])
    assert java in text and net in text
    for name in gate.PACKAGES:
        assert gate.BUNDLE_NAME.search(name)  # found automatically when unpacked


@POSIX
def test_a_second_package_is_installed_beside_the_first(tmp_path, monkeypatch):
    """The PC already has the Java/Node package; the .NET one comes later and must not touch it."""
    (tmp_path / "staging").mkdir()
    tools = tmp_path / "AAI" / "development_tools"
    monkeypatch.setenv("AAI_TOOLS_DIR", str(tools))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "profile"))
    (tools / "jdk" / "bin").mkdir(parents=True)
    (tools / "jdk" / "bin" / "java").write_text("kept")
    first = tmp_path / "AAI" / "AAI_Portable_Runtime_Linux_x64"
    shutil.copytree(_bundle(tmp_path / "staging"), first)
    assert [r["result"] for r in gate.auto_install()] == ["installed"]
    second = tmp_path / "profile" / "Downloads" / "AAI_Portable_Runtime_DotNet_Linux_x64"
    (second / "archives").mkdir(parents=True)
    dotnet = second / "archives" / "dotnet.zip"
    with zipfile.ZipFile(dotnet, "w") as z:
        info = zipfile.ZipInfo("dotnet")
        info.external_attr = 0o755 << 16
        z.writestr(info, "#!/bin/sh\necho 8.0.428\n")
    (second / gate.MANIFEST).write_text(json.dumps({"format": 1, "target_os": "linux", "entries": [
        {"kind": "tool", "group": "dotnet", "name": ".NET", "version": "8.0.428", "path": "archives/dotnet.zip",
         "size": dotnet.stat().st_size, "sha256": pr._sha(dotnet)}]}))
    result = gate.check([["dotnet", "build"]], {"PATH": "/usr/bin:/bin"} if not shutil.which("dotnet", path="/usr/bin:/bin")
                        else {"PATH": "/nonexistent"})
    assert result["missing"] == [], result
    assert (tools / "jdk" / "bin" / "java").read_text() == "kept" and (tools / "node").is_dir()
