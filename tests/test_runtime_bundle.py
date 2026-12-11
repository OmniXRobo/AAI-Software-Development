"""Portable runtime transfer bundle: staging (with fake downloads), verification, intranet install, tar safety."""
import hashlib
import io
import json
import os
import tarfile
import zipfile
from pathlib import Path

import pytest

from aai.harness import portable_runtime as pr
from aai.harness import runtime_bundle as rb

POSIX = pytest.mark.skipif(os.name == "nt", reason="POSIX fake executables")


def _tool_tar(path: Path, top: str, files: dict[str, str], links: dict[str, str] | None = None) -> Path:
    with tarfile.open(path, "w:gz") as t:
        for rel, text in files.items():
            data = text.encode()
            ti = tarfile.TarInfo(f"{top}/{rel}")
            ti.size, ti.mode = len(data), 0o755
            t.addfile(ti, io.BytesIO(data))
        for rel, target in (links or {}).items():
            ti = tarfile.TarInfo(f"{top}/{rel}")
            ti.type, ti.linkname = tarfile.SYMTYPE, target
            t.addfile(ti)
    return path


def _fake_network(archives: dict[str, bytes], *, wrong: bool = False):
    def text(url: str) -> bytes:
        if url.endswith("SHASUMS256.txt"):
            return "\n".join(f"{hashlib.sha256(b).hexdigest()}  {u.rsplit('/', 1)[-1]}"
                             for u, b in archives.items()).encode()
        base = url.rsplit(".", 1)[0]
        algo = hashlib.sha512 if url.endswith(".sha512") else hashlib.sha256
        if url.endswith(".sha256.txt"):
            base = url[: -len(".sha256.txt")]
        digest = algo(archives[base] + (b"x" if wrong else b"")).hexdigest()
        return f"{digest}  {base.rsplit('/', 1)[-1]}\n".encode()

    def file(url: str, dest: Path) -> dict:
        data = archives[url]
        dest.write_bytes(data)
        return {"sha256": hashlib.sha256(data).hexdigest(), "sha512": hashlib.sha512(data).hexdigest(),
                "size": str(len(data))}
    return text, file


def _bundle(tmp: Path, target_os: str = "linux") -> Path:
    mvn = _tool_tar(tmp / "m.tgz", "apache-maven-3.9.11", {"bin/mvn": "#!/bin/sh\necho 'Apache Maven 3.9.11'\n"})
    node = _tool_tar(tmp / "n.tgz", "node-v22.24.0-linux-x64",
                     {"bin/node": "#!/bin/sh\necho v22.24.0\n", "lib/node_modules/npm/bin/npm-cli.js":
                      "#!/bin/sh\necho 10.9.0\n"}, {"bin/npm": "../lib/node_modules/npm/bin/npm-cli.js"})
    entries = rb.plan(["maven", "node"], target_os)
    archives = {entries[0]["url"]: mvn.read_bytes(), entries[1]["url"]: node.read_bytes()}
    text, file = _fake_network(archives)
    return rb.stage(tmp / "bundle", ["maven", "node"], target_os, fetch_file=file, fetch_text=text,
                    log=lambda _m: None)


def test_plan_uses_official_origins_and_versions():
    p = {e["tool"]: e for e in rb.plan(["jdk", "maven", "node", "dotnet"], "windows", {"jdk": "17.0.17+10"})}
    assert p["jdk"]["url"] == ("https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.17%2B10/"
                               "OpenJDK17U-jdk_x64_windows_hotspot_17.0.17_10.zip")
    assert p["jdk"]["checksum_url"] == p["jdk"]["url"] + ".sha256.txt"
    assert p["maven"]["url"].startswith("https://archive.apache.org/dist/maven/") and p["maven"]["file"].endswith(".zip")
    assert p["node"]["checksum_url"] == "https://nodejs.org/dist/v22.24.0/SHASUMS256.txt"
    assert all(e["url"].startswith("https://") for e in p.values())
    with pytest.raises(rb.BundleError):
        rb.plan(["jdk"], "windows", {"jdk": "17; rm -rf /"})
    with pytest.raises(rb.BundleError):
        rb.plan(["unknown"], "windows")


def test_published_checksum_from_json_release_metadata():
    e = rb.plan(["dotnet"], "windows")[0]
    meta = {"releases": [{"sdk": {"files": [{"name": "x", "url": e["url"], "hash": "ab" * 64}]}}]}
    assert rb.published_checksum(e, lambda _u: json.dumps(meta).encode()) == "ab" * 64
    with pytest.raises(rb.BundleError):
        rb.published_checksum(e, lambda _u: b'{"releases": []}')


def test_stage_refuses_a_download_that_does_not_match_the_publisher(tmp_path):
    e = rb.plan(["maven"], "linux")[0]
    text, file = _fake_network({e["url"]: b"payload"}, wrong=True)
    with pytest.raises(rb.BundleError, match="does not match"):
        rb.stage(tmp_path / "b", ["maven"], "linux", fetch_file=file, fetch_text=text, log=lambda _m: None)
    assert not list((tmp_path / "b" / "archives").iterdir())  # nothing unverified is kept


@POSIX
def test_bundle_verify_install_and_portable_resolution(tmp_path, monkeypatch):
    bundle = _bundle(tmp_path)
    manifest = json.loads((bundle / rb.MANIFEST).read_text())
    assert [e["tool"] for e in manifest["entries"]] == ["maven", "node"]
    assert all(len(e["sha256"]) == 64 and e["published_checksum"] for e in manifest["entries"])
    assert "verify-bundle" in (bundle / "README.txt").read_text()
    tools = tmp_path / "tools"
    rb.install_bundle(bundle, tools, log=lambda _m: None)
    paths = pr.portable_paths(tools)
    assert paths["mvn"] == (tools / "maven/apache-maven-3.9.11/bin/mvn").resolve()
    assert paths["npm"].name == "npm-cli.js"  # Linux layout: bin/npm is a link into lib/
    assert pr.probe("node", {"PATH": "/nonexistent"}, tools)["status"] == "installed"
    again = rb.install_bundle(bundle, tools, log=lambda _m: None)
    assert {d["result"] for d in again} == {"kept"}  # an existing tool folder is never overwritten
    monkeypatch.setenv("AAI_TOOLS_DIR", str(tools))
    assert pr.root() == tools.resolve()


def test_verify_detects_tampering_extra_files_and_manifest_edits(tmp_path):
    bundle = _bundle(tmp_path)
    rb.verify_bundle(bundle)
    (bundle / "archives" / "notes.exe").write_bytes(b"MZ")
    with pytest.raises(rb.BundleError, match="not in the manifest"):
        rb.verify_bundle(bundle)
    (bundle / "archives" / "notes.exe").unlink()
    f = next((bundle / "archives").glob("node-*"))
    data = bytearray(f.read_bytes())
    data[-1] ^= 1
    f.write_bytes(bytes(data))
    with pytest.raises(rb.BundleError, match="SHA-256"):
        rb.verify_bundle(bundle)
    m = bundle / rb.MANIFEST
    m.write_text(m.read_text().replace('"linux"', '"windows"', 1))
    with pytest.raises(rb.BundleError, match="changed after"):
        rb.verify_bundle(bundle)


def test_install_refuses_a_bundle_for_another_os(tmp_path):
    bundle = _bundle(tmp_path, "windows" if os.name != "nt" else "linux")
    with pytest.raises(rb.BundleError, match="this PC needs"):
        rb.install_bundle(bundle, tmp_path / "tools", log=lambda _m: None)


def test_tar_link_escape_and_hard_links_are_refused(tmp_path):
    bad = _tool_tar(tmp_path / "bad.tgz", "jdk", {"bin/java": "x"}, {"bin/evil": "../../../etc/passwd"})
    with pytest.raises(ValueError, match="outside"):
        pr.import_archive("jdk", bad, pr._sha(bad), tmp_path / "t1")
    abs_link = _tool_tar(tmp_path / "abs.tgz", "jdk", {"bin/java": "x"}, {"bin/evil": "/etc/passwd"})
    with pytest.raises(ValueError, match="Unsafe"):
        pr.import_archive("jdk", abs_link, pr._sha(abs_link), tmp_path / "t2")
    with tarfile.open(tmp_path / "hard.tgz", "w:gz") as t:
        ti = tarfile.TarInfo("jdk/bin/java")
        ti.type, ti.linkname = tarfile.LNKTYPE, "jdk/other"
        t.addfile(ti)
    with pytest.raises(ValueError, match="hard link"):
        pr.import_archive("jdk", tmp_path / "hard.tgz", pr._sha(tmp_path / "hard.tgz"), tmp_path / "t3")
    assert not (tmp_path / "t1" / "jdk").exists() and not (tmp_path / "t2" / "jdk").exists()


@POSIX
def test_tar_folder_listed_twice_is_accepted(tmp_path):
    p = tmp_path / "dup.tgz"
    with tarfile.open(p, "w:gz") as t:
        for _ in range(2):
            d = tarfile.TarInfo("apache-maven/lib")
            d.type = tarfile.DIRTYPE
            t.addfile(d)
        data = b"#!/bin/sh\necho 'Apache Maven 3.9.11'\n"
        ti = tarfile.TarInfo("apache-maven/bin/mvn")
        ti.size, ti.mode = len(data), 0o755
        t.addfile(ti, io.BytesIO(data))
    assert pr.import_archive("maven", p, pr._sha(p), tmp_path / "tools").is_dir()


@POSIX
def test_offline_caches_reach_the_build_tools_even_with_spaces(tmp_path):
    tools = tmp_path / "My Tools"
    (tools / "maven/bin").mkdir(parents=True)
    mvn = tools / "maven/bin/mvn"
    mvn.write_text("#!/bin/sh\n")
    mvn.chmod(0o755)
    for c in pr.CACHES.values():
        (tools / "caches" / c).mkdir(parents=True)
    env, paths = pr.environment({"PATH": "/usr/bin"}, tools)
    argv = pr.resolve_command(["mvn", "-o", "test"], env, paths)
    assert argv[1] == "-Dmaven.repo.local=" + str(tools.resolve() / "caches/maven-repository")
    assert env["npm_config_cache"].endswith("npm-cache") and env["NUGET_PACKAGES"].endswith("nuget-packages")
    assert env["GRADLE_USER_HOME"].endswith("gradle-home")
    given = pr.resolve_command(["mvn", "-Dmaven.repo.local=/elsewhere", "test"], env, paths)
    assert given[1:] == ["-Dmaven.repo.local=/elsewhere", "test"]  # an explicit repository is respected


def test_cli_stage_needs_explicit_network_permission(tmp_path, capsys):
    with pytest.raises(SystemExit):
        rb.main(["stage", str(tmp_path / "b"), "--os", "windows"])
    assert "--allow-network" in capsys.readouterr().err
    assert rb.main(["stage", str(tmp_path / "b"), "--os", "windows", "--tools", "jdk,maven", "--plan"]) == 0
    assert not (tmp_path / "b").exists()


def test_install_unpacks_a_maven_cache(tmp_path):
    bundle = _bundle(tmp_path)
    cache = bundle / "archives" / "maven-repository.zip"
    with zipfile.ZipFile(cache, "w") as z:
        z.writestr("maven-repository/org/junit/junit-x.jar", b"jar")
    m = json.loads((bundle / rb.MANIFEST).read_text())
    m["entries"].append({"kind": "cache", "cache": "maven", "path": "archives/maven-repository.zip",
                         "size": cache.stat().st_size, "sha256": pr._sha(cache)})
    (bundle / rb.MANIFEST).write_text(json.dumps(m))
    (bundle / (rb.MANIFEST + ".sha256")).unlink()
    if os.name == "nt":
        return
    rb.install_bundle(bundle, tmp_path / "tools", log=lambda _m: None)
    assert (tmp_path / "tools/caches/maven-repository/org/junit/junit-x.jar").read_bytes() == b"jar"
