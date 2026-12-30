"""The packages of a generated application: are they here, and who may delete them."""

import base64
import hashlib
import json
import os
import shutil

import pytest

from aai.harness import build_packages as bp
from aai.harness import portable_runtime as pr
from aai.harness import prereq_gate as gate
from aai.harness.policy import Policy, PolicyError


def test_the_words_of_npm_and_nuget():
    assert bp.said_missing("npm error code ENOTCACHED") and bp.said_missing("x.csproj : error NU1101: Unable to find package SkiaSharp.")
    assert not bp.said_missing("warning NU1801: Unable to load the service index") and not bp.said_missing("npm error code ELIFECYCLE") and not bp.said_missing(None)


@pytest.mark.parametrize("argv", [["npm", "cache", "clean", "--force"], ["npm.cmd", "--prefix=frontend", "cache", "clean"], ["dotnet", "nuget", "locals", "all", "--clear"], ["composer", "clear-cache"]])
def test_no_agent_deletes_the_packages(tmp_path, argv):
    policy = Policy(tmp_path, set(), allowed_executables={"npm", "dotnet", "composer"})
    with pytest.raises(PolicyError, match="delete the packages"):
        policy.check_command(argv)
    policy.check_command(["npm", "--prefix", "frontend", "ci"])
    policy.check_command(["dotnet", "nuget", "locals", "all", "--list"])


def _project(ws, tarball=b"tarball"):
    digest = hashlib.sha512(tarball).digest()
    (ws / ".aai").mkdir(parents=True)
    (ws / ".aai/generator.json").write_text(json.dumps({"stack": "aspnet", "files": {}}))
    (ws / "frontend").mkdir()
    entry = {"version": "2.2.0", "resolved": "https://r/x.tgz", "integrity": "sha512-" + base64.b64encode(digest).decode()}
    (ws / "frontend/package-lock.json").write_text(json.dumps({"packages": {"": {}, "node_modules/xmlchars": entry, "node_modules/@a/other-system": {**entry, "integrity": "sha512-AAAA", "os": ["aix"]}}}))
    for name, what in (("Application", "SkiaSharp"), ("Tests", "xunit")):
        (ws / "backend" / name).mkdir(parents=True)
        (ws / "backend" / name / f"{name}.csproj").write_text(f'<Project><ItemGroup><PackageReference Include="{what}" Version="1.0.0" /></ItemGroup></Project>')
    return digest.hex()


def test_what_is_missing_is_named_and_found_when_it_comes(tmp_path, monkeypatch):
    ws, tools = tmp_path / "ws", tmp_path / "tools"
    digest = _project(ws)
    npm, feed = tools / "caches/npm-cache", tools / "caches/nuget-feed"
    npm.mkdir(parents=True)
    (tools / "dotnet/library-packs").mkdir(parents=True)
    (tools / "dotnet/library-packs/xunit.1.0.0.nupkg").write_bytes(b"")
    monkeypatch.setattr(pr, "portable_paths", lambda folder=None: {"dotnet": tools / "dotnet/dotnet"})
    monkeypatch.setenv("AAI_TOOLS_DIR", str(tools))
    env = {"PATH": "", "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    missing = bp.lacking(ws, env)
    assert missing == ["npm-packages (missing, version xmlchars 2.2.0)", "nuget-packages (missing, version skiasharp 1.0.0)"]
    assert "AAI_App_Packages_DotNet_Windows_x64.zip" in gate.guidance(missing) and "Portable_Runtime" not in gate.guidance(missing).split("By hand")[0]
    f = npm / "_cacache/content-v2/sha512" / digest[:2] / digest[2:4] / digest[4:]
    f.parent.mkdir(parents=True)
    f.write_bytes(b"tarball")
    feed.mkdir()
    (feed / "skiasharp.1.0.0.nupkg").write_bytes(b"")
    assert bp.lacking(ws, env) == []
    assert pr.environment(env)[0]["RestoreAdditionalProjectSources"] == str(feed.resolve())
    assert bp.lacking(tmp_path, env) == [] and bp.lacking(None, env) == []  # not made by AAI


def test_builds_of_agents_know_the_system(tmp_path, monkeypatch):
    """Without the variable OS, MSBuild on Windows took the settings for Linux, and the application did not know its time zone."""
    monkeypatch.setenv("OS", "Windows_NT")
    assert Policy(tmp_path, set()).command_env()["OS"] == "Windows_NT"


@pytest.mark.parametrize("line, refused", [
    ("npm config set cache null", True), ("npm --prefix frontend config set cache force", True), ("npm set registry https://a.example/", True),
    ("npm config delete cache", True), ("dotnet nuget add source C:/x", True), ("composer config -g repo.packagist false", True), ("yarn config set cache-folder x", True),
    ("npm config get cache", False), ("npm --prefix frontend run set-version", False), ("npm ci", False), ("dotnet nuget list source", False), ("composer config name a/b", False)])
def test_a_task_cannot_change_the_settings_of_the_account(tmp_path, line, refused):
    policy = Policy(tmp_path, set(), allowed_executables={"npm", "dotnet", "composer", "yarn"})
    if refused:
        with pytest.raises(PolicyError, match="settings"):
            policy.check_command(line.split())
    else:
        policy.check_command(line.split())


@pytest.mark.parametrize("line", ["npm --prefix frontend cache clean --force", "npm --prefix=frontend cache clean --force"])
def test_a_folder_before_the_command_does_not_hide_it(tmp_path, line):
    with pytest.raises(PolicyError, match="delete the packages"):
        Policy(tmp_path, set(), allowed_executables={"npm"}).check_command(line.split())


@pytest.mark.parametrize("said, sound", [("cache=null", False), ("cache = force", False), ('cache=""', False), ("registry=https://a.example/", True), ("cache={here}/cache", True)])
def test_npm_starts_though_the_settings_of_the_account_are_broken(tmp_path, said, sound):
    file = tmp_path / ".npmrc"
    file.write_text("fund=false\n" + said.format(here=tmp_path.as_posix()) + "\n")
    base = {k: v for k, v in os.environ.items() if not k.lower().startswith("npm_config_")} | {"HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    env, _ = pr.environment(base, tmp_path / "tools")
    assert ("npm_config_userconfig" not in env) == sound
    named, _ = pr.environment({**base, "HOME": "/elsewhere", "USERPROFILE": "/elsewhere", "NPM_CONFIG_USERCONFIG": str(file)}, tmp_path / "tools")
    assert (named.get("NPM_CONFIG_USERCONFIG") == str(file)) == sound and ("npm_config_userconfig" in named) != sound
    if shutil.which("npm"):
        assert pr.probe("npm", base, tmp_path / "tools")["status"] == "installed"
    assert said.split("=")[0].strip() in file.read_text()  # the person's file stays
