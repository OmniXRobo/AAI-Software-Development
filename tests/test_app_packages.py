"""Packages of generated applications in a transfer bundle: signature, inventory, known weaknesses, acceptance, merging of caches, the page."""

import base64
import hashlib
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aai.harness import app_packages as ap
from aai.harness import portable_runtime as pr
from aai.harness import runtime_bundle as rb
from aai.security import ed25519
from aai.web.server import create_app
from test_api import login


# --- signatures ------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("private,public,message,signature", [  # RFC 8032, section 7.1, tests 1 to 3
    ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60", "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb", "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
    ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7", "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a")])
def test_ed25519_follows_the_rfc(private, public, message, signature):
    k, p, m, s = map(bytes.fromhex, (private, public, message, signature))
    assert ed25519.public_key(k) == p and ed25519._sign(k, m) == s == ed25519.sign(k, m)
    assert ed25519.verify(p, m, s) and not ed25519.verify(p, m + b"x", s) and not ed25519.verify(p, m, bytes(64))
    high = s[:32] + (int.from_bytes(s[32:], "little") + ed25519.Q).to_bytes(32, "little")
    assert not ed25519.verify(p, m, high)  # the same signature in another form is refused


# --- versions and findings -------------------------------------------------------------------------------------------------------------
def test_versions_and_ranges():
    p = ap._parts
    assert p("1.0-rc1") < p("1.0") == p("1.0.0") == p("v1.0.0+build") < p("1.0.1") < p("1.10") and p("1.0-alpha.2") < p("1.0-alpha.10") < p("1.0-beta")
    entry = {"affected": [{"package": {"name": "Lib"}, "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "1.2.3"}, {"introduced": "2.0.0"}, {"last_affected": "2.1.0"}]}]}]}
    assert [v for v in ("0.1", "1.2.2", "1.2.3", "1.9", "2.0.0", "2.1.0", "2.1.1") if ap.affected(entry, "lib", v)] == ["0.1", "1.2.2", "2.0.0", "2.1.0"]


def _dump(entries: list[dict]) -> bytes:
    import io
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for e in entries:
            z.writestr(e["id"] + ".json", json.dumps(e))
    return out.getvalue()


PACKAGES = [{"ecosystem": "npm", "name": "left", "version": "1.0.0", "licence": "MIT", "source": "", "sha256": []},
            {"ecosystem": "nuget", "name": "Right", "version": "2.0.0", "licence": "GPL-3.0-only", "source": "", "sha256": []}]


def _entry(i, name, severity="HIGH", **more):
    return {"id": i, "summary": "s", "affected": [{"package": {"name": name}, "versions": ["1.0.0", "2.0.0"]}], "database_specific": {"severity": severity}, **more}


def test_the_look_up_never_calls_an_unread_list_clean():
    def fetch(url, dest):
        if "NuGet" in url:
            raise OSError("403")
        dest.write_bytes(_dump([_entry("GHSA-1", "left", "LOW"), _entry("GHSA-2", "left", withdrawn="2026-01-01"), _entry("GHSA-3", "other")]))
    got = ap.scan(PACKAGES, fetch, log=lambda m: None)
    assert [f["id"] for f in got["findings"]] == ["GHSA-1"] and got["result"] == "blocked" and got["not_checked"][0]["ecosystem"] == "nuget"
    assert ap.licences(PACKAGES)["review"] == [{"name": "Right", "version": "2.0.0", "licence": "GPL-3.0-only"}]


def test_inventory_reads_all_four_kinds(tmp_path):
    caches, locks = tmp_path / "caches", tmp_path / "locks" / "x"
    locks.mkdir(parents=True)
    data = b"tarball"
    digest = hashlib.sha512(data).digest()
    f = caches / "npm-cache/_cacache/content-v2/sha512" / digest.hex()[:2] / digest.hex()[2:4] / digest.hex()[4:]
    f.parent.mkdir(parents=True)
    f.write_bytes(data)
    integrity = "sha512-" + base64.b64encode(digest).decode()
    (locks / "package-lock.json").write_text(json.dumps({"packages": {"": {}, "node_modules/@a/b": {"version": "1.2.3", "resolved": "https://r/b.tgz", "integrity": integrity, "license": "MIT"},
                                                                      "node_modules/other": {"version": "1.0.0", "resolved": "https://r/o.tgz", "integrity": "sha512-" + "A" * 88}}}))
    (locks / "composer.lock").write_text(json.dumps({"packages": [{"name": "v/p", "version": "v4.0.0", "license": ["MIT"], "dist": {"url": "https://r/p.zip"}}]}))
    (caches / "composer-cache/files/v/p").mkdir(parents=True)
    (caches / "composer-cache/files/v/p/abc.zip").write_bytes(b"p")
    m = caches / "maven-repository/org/acme"
    for a, extra in (("parent", "<licenses><license><name>Apache-2.0</name></license></licenses>"), ("lib", "<parent><groupId>org.acme</groupId><artifactId>parent</artifactId><version>1</version></parent>")):
        (m / a / "1").mkdir(parents=True)
        (m / a / "1" / f"{a}-1.pom").write_text(f'<project xmlns="http://maven.apache.org/POM/4.0.0">{extra}</project>')
    (m / "lib/1/lib-1.jar").write_bytes(b"jar")
    n = caches / "nuget-packages/right/2.0.0"
    n.mkdir(parents=True)
    (n / "right.2.0.0.nupkg").write_bytes(b"n")
    (n / "right.nuspec").write_text('<package><metadata><id>Right</id><version>2.0.0</version><license type="expression">MIT</license></metadata></package>')
    got = {p["ecosystem"] + " " + p["name"]: p for p in ap.inventory(caches, tmp_path / "locks")}
    assert {k: (p["version"], p["licence"]) for k, p in got.items()} == {
        "composer v/p": ("4.0.0", "MIT"), "maven org.acme:lib": ("1", "Apache-2.0"), "npm @a/b": ("1.2.3", "MIT"), "npm other": ("1.0.0", ""), "nuget Right": ("2.0.0", "MIT")}
    assert got["npm @a/b"]["sha256"] == [hashlib.sha256(data).hexdigest()] and got["npm other"]["not_included"]


# --- the whole way with stand-ins ------------------------------------------------------------------------------------------------------
def _stage(tmp: Path, monkeypatch, findings: list[dict], *, offline: str = "passed", key: Path | None = None, content: str = "one") -> Path:
    def seed(stacks, target_os, tools, place, fetch, log):
        for name, file in (("npm", "a.txt"), ("nuget", "b.txt")):
            folder = place / "caches" / pr.CACHES[name]
            folder.mkdir(parents=True)
            (folder / file).write_text(content)
        return {"packages": PACKAGES, "licences": ap.licences(PACKAGES), "stacks": stacks, "offline_check": {s: {"result": offline, "detail": ""} for s in stacks},
                "scan": {"checked": 2, "findings": findings, "not_checked": [], "result": "failed" if findings else "passed"}}
    monkeypatch.setattr(ap, "seed", seed)
    import os
    return rb.stage(tmp, [], "windows" if os.name == "nt" else "linux", apps=["aspnet"], sign_with=key, log=lambda m: None)


FINDING = {"id": "GHSA-9", "severity": "critical", "package": "left", "version": "1.0.0", "ecosystem": "npm", "summary": "s", "aliases": []}


def test_signed_bundle_installs_and_adds_to_a_cache_without_replacing(tmp_path, monkeypatch):
    public = rb.new_key(tmp_path / "key")
    with pytest.raises(rb.BundleError):
        rb.new_key(tmp_path / "key")  # never replaced
    home = tmp_path / "tools"
    (home / "trusted_keys").mkdir(parents=True)
    (home / "trusted_keys/office.pub").write_text(public)
    (home / "caches/npm-cache").mkdir(parents=True)
    (home / "caches/npm-cache/a.txt").write_text("mine")
    bundle = _stage(tmp_path / "b", monkeypatch, [], key=tmp_path / "key")
    assert rb.verify_bundle(bundle, home)["signature"] == {"state": "signed", "by": "office", "key": public}
    assert (bundle / "PACKAGES.csv").read_text().count("\n") == 3 and "key" not in {p.name for p in bundle.rglob("*")}
    done = rb.install_bundle(bundle, home, log=lambda m: None)
    assert (home / "caches/npm-cache/a.txt").read_text() == "mine" and (home / "caches/nuget-packages/b.txt").read_text() == "one"
    assert {d["cache"]: d["result"] for d in done} == {"npm": "kept", "nuget": "installed"}
    assert rb.installed(home)[0]["signature"]["by"] == "office"
    # another manifest with a fitting checksum, but not signed again
    m = json.loads((bundle / rb.MANIFEST).read_text())
    m["created"] = "2020-01-01T00:00:00Z"
    (bundle / rb.MANIFEST).write_text(json.dumps(m))
    (bundle / (rb.MANIFEST + ".sha256")).write_text(hashlib.sha256((bundle / rb.MANIFEST).read_bytes()).hexdigest())
    with pytest.raises(rb.BundleError, match="signature"):
        rb.verify_bundle(bundle, home)
    with pytest.raises(rb.BundleError, match="not signed"):
        rb.verify_bundle(_stage(tmp_path / "b2", monkeypatch, []), home)
    rb.new_key(tmp_path / "other")
    with pytest.raises(rb.BundleError, match="does not trust"):
        rb.verify_bundle(_stage(tmp_path / "b3", monkeypatch, [], key=tmp_path / "other"), home)


def test_open_points_need_a_reason_and_malware_is_never_installed(tmp_path, monkeypatch):
    home = tmp_path / "tools"
    bundle = _stage(tmp_path / "b", monkeypatch, [FINDING], offline="failed")
    with pytest.raises(rb.BundleError, match="accept") as e:
        rb.install_bundle(bundle, home, log=lambda m: None)
    assert "GHSA-9" in str(e.value) and "without the network" in str(e.value) and not (home / "caches").exists()
    rb.install_bundle(bundle, home, log=lambda m: None, accept="Only used on the test PC")
    assert rb.installed(home)[0]["accepted"]["reason"] == "Only used on the test PC"
    bad = _stage(tmp_path / "b2", monkeypatch, [{**FINDING, "severity": "malware"}])
    with pytest.raises(rb.BundleError, match="malware"):
        rb.install_bundle(bad, tmp_path / "t2", log=lambda m: None, accept="yes")


def test_php_and_composer_come_from_their_publishers_lists(tmp_path):
    entry = rb.plan(["php"], "windows")[0]
    listing = {"8.3": {"version": "8.3.31", "nts-vs16-x64": {"zip": {"path": "php-8.3.31-nts-Win32-vs16-x64.zip", "sha256": "AB" * 32}}}}
    got = rb.php_release(entry, lambda u: json.dumps(listing).encode())
    assert got["version"] == "8.3.31" and got["url"].endswith("/downloads/releases/php-8.3.31-nts-Win32-vs16-x64.zip") and got["published"] == "ab" * 32
    listing["8.3"]["nts-vs16-x64"]["zip"]["path"] = "../../evil.zip"
    with pytest.raises(rb.BundleError):
        rb.php_release(entry, lambda u: json.dumps(listing).encode())
    php = tmp_path / "php.zip"
    with zipfile.ZipFile(php, "w") as z:
        for name in ("php.exe", "ext/php_pdo_pgsql.dll", "ext/php_mbstring.dll"):
            z.writestr(name, "x")
    folder = tmp_path / "unpacked"
    with zipfile.ZipFile(php) as z:
        z.extractall(folder)
    pr._php_settings(folder)
    ini = (folder / "php.ini").read_text()
    assert "extension=pdo_pgsql" in ini and "extension=mbstring" in ini and "intl" not in ini
    phar = tmp_path / "composer.phar"
    phar.write_bytes(b"<?php")
    pr.import_archive("composer", phar, hashlib.sha256(b"<?php").hexdigest(), tmp_path / "home")
    assert pr.portable_paths(tmp_path / "home")["composer"].name == "composer.phar"


def test_the_page_lists_what_was_installed(factory, tmp_path, monkeypatch):
    home = tmp_path / "tools"
    rb.install_bundle(_stage(tmp_path / "b", monkeypatch, [FINDING]), home, log=lambda m: None, accept="known")
    monkeypatch.setattr(pr, "root", lambda: home)
    factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"], projects=["*"])
    client = TestClient(create_app(factory, start_workers=False))
    login(client, "admin", "Adm1n!Passw0rd")
    row = client.get("/api/system/offline-packages").json()[0]
    assert row["scan"]["findings"][0]["id"] == "GHSA-9" and row["accepted"]["reason"] == "known" and len(row["packages"]) == 2
