"""Portable development runtime bundle: prepare on a connected staging PC, carry over, install on the intranet PC.

Why this exists: the intranet PC has no Java/Maven/Node/.NET and installing them asks for administrator rights.
The official JDK, Maven, Node.js, Gradle and .NET SDK are also published as plain archives (ZIP on Windows, tar.gz on
Linux). Unpacking an archive into a folder the user owns needs no administrator right, and AAI puts those folders on
PATH only for the build commands it starts (portable_runtime.environment). Nothing is installed system-wide.

Two steps, two machines:

1. Staging PC (internet allowed by IT; any OS with Python 3.9+, for example a copy of AAI's own runtime):
       python -m aai.harness.runtime_bundle stage OUT_FOLDER --os windows --tools jdk,maven,node --allow-network
   Downloads only from the official origins listed in CATALOG, checks each file against the checksum its publisher
   publishes, and writes TRANSFER_MANIFEST.json (file, size, SHA-256, origin, licence) beside the archives.
   With --apps laravel,spring,aspnet it also collects the packages of generated applications (app_packages.py): their
   list with licences and SHA-256, known weaknesses, and the proof that they build without the network. --sign KEY
   signs the manifest. Optional: --seed-maven PROJECT_DIR fills an offline Maven repository with exactly what that project's build
   needs, and --seed-npm PROJECT_DIR does the same for npm (both run the downloaded tools, so the staging PC must
   have the same OS as --os).

2. Intranet PC (no network, no administrator):
       RUNTIME_MANAGER.cmd verify-bundle D:\\AAI_Runtime_Bundle
       RUNTIME_MANAGER.cmd install-bundle D:\\AAI_Runtime_Bundle
   Re-checks every SHA-256 against the manifest, refuses anything changed or unlisted, unpacks into
   development_tools (AAI_TOOLS_DIR overrides) and reports what each build tool now resolves to.

What it cannot do: if the company blocks running programs from user folders (AppLocker / WDAC / Defender ASR), a
portable JDK is blocked too. That is a policy decision; AAI does not work around it. Ask IT to allow the
development_tools folder, or to install the tools, or use the hybrid build server (source-only + approved build).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

from ..security import ed25519
from . import app_packages
from . import portable_runtime as pr

MANIFEST = "TRANSFER_MANIFEST.json"
FORMAT = 1

# Official origins only. {v} is the version, {v_us} the version with '+' as '_', {v_enc} URL-encoded.
# checksum kinds: "file" (publisher's .sha256/.sha512 file holding the hash), "shasums" (one SHASUMS file listing
# every archive), "json" (publisher's release-metadata JSON whose entry with this url carries a sha512 "hash").
CATALOG: dict[str, dict[str, Any]] = {
    "jdk": {
        "name": "Eclipse Temurin JDK 17 (LTS)", "version": "17.0.21+9",
        "licence": "GPL-2.0-with-classpath-exception", "home": "https://adoptium.net/",
        "files": {
            "windows": "https://github.com/adoptium/temurin17-binaries/releases/download/jdk-{v_enc}/"
                       "OpenJDK17U-jdk_x64_windows_hotspot_{v_us}.zip",
            "linux": "https://github.com/adoptium/temurin17-binaries/releases/download/jdk-{v_enc}/"
                     "OpenJDK17U-jdk_x64_linux_hotspot_{v_us}.tar.gz",
        },
        "checksum": {"kind": "file", "algorithm": "sha256", "url": "{url}.sha256.txt"},
    },
    "maven": {
        "name": "Apache Maven", "version": "3.9.11", "licence": "Apache-2.0", "home": "https://maven.apache.org/",
        "files": {
            "windows": "https://archive.apache.org/dist/maven/maven-3/{v}/binaries/apache-maven-{v}-bin.zip",
            "linux": "https://archive.apache.org/dist/maven/maven-3/{v}/binaries/apache-maven-{v}-bin.tar.gz",
        },
        "checksum": {"kind": "file", "algorithm": "sha512", "url": "{url}.sha512"},
    },
    "node": {
        "name": "Node.js LTS (with npm)", "version": "22.24.0", "licence": "MIT", "home": "https://nodejs.org/",
        "files": {
            "windows": "https://nodejs.org/dist/v{v}/node-v{v}-win-x64.zip",
            "linux": "https://nodejs.org/dist/v{v}/node-v{v}-linux-x64.tar.gz",
        },
        "checksum": {"kind": "shasums", "algorithm": "sha256", "url": "https://nodejs.org/dist/v{v}/SHASUMS256.txt"},
    },
    "gradle": {
        "name": "Gradle", "version": "8.10.2", "licence": "Apache-2.0", "home": "https://gradle.org/",
        "files": {
            "windows": "https://services.gradle.org/distributions/gradle-{v}-bin.zip",
            "linux": "https://services.gradle.org/distributions/gradle-{v}-bin.zip",
        },
        "checksum": {"kind": "file", "algorithm": "sha256", "url": "{url}.sha256"},
    },
    "dotnet": {
        "name": ".NET SDK 8 (LTS)", "version": "8.0.428", "licence": "MIT", "home": "https://dotnet.microsoft.com/",
        "files": {
            "windows": "https://builds.dotnet.microsoft.com/dotnet/Sdk/{v}/dotnet-sdk-{v}-win-x64.zip",
            "linux": "https://builds.dotnet.microsoft.com/dotnet/Sdk/{v}/dotnet-sdk-{v}-linux-x64.tar.gz",
        },
        "checksum": {"kind": "json", "algorithm": "sha512",
                     "url": "https://builds.dotnet.microsoft.com/dotnet/release-metadata/8.0/releases.json"},
    },
}
CATALOG |= {
    # .NET 10 is the long-term version in support; .NET 8 above stays for projects that were made for it.
    "dotnet10": {**CATALOG["dotnet"], "name": ".NET SDK 10 (LTS)", "version": "10.0.116", "group": "dotnet",
                 "checksum": {"kind": "json", "algorithm": "sha512", "url": "https://builds.dotnet.microsoft.com/dotnet/release-metadata/10.0/releases.json"}},
    # PHP for Windows: the publisher keeps only the newest version of each branch, so the branch is asked for and its file looked up.
    "php": {"name": "PHP for Windows", "version": "8.3", "licence": "PHP-3.01", "home": "https://windows.php.net/",
            "files": {"windows": "https://windows.php.net/downloads/releases/releases.json"}, "checksum": {"kind": "php", "algorithm": "sha256", "url": "{url}"}},
    "composer": {"name": "Composer", "version": "2.8.12", "licence": "MIT", "home": "https://getcomposer.org/",
                 "files": dict.fromkeys(("windows", "linux"), "https://getcomposer.org/download/{v}/composer.phar"),
                 "checksum": {"kind": "file", "algorithm": "sha256", "url": "{url}.sha256sum"}},
    "jmeter": {"name": "Apache JMeter", "version": "5.6.3", "licence": "Apache-2.0", "home": "https://jmeter.apache.org/",
               "files": dict.fromkeys(("windows", "linux"), "https://archive.apache.org/dist/jmeter/binaries/apache-jmeter-{v}.zip"),
               "checksum": {"kind": "file", "algorithm": "sha512", "url": "{url}.sha512"}},
}
CACHE_ARCHIVES = {"maven": "maven-repository.zip", "npm": "npm-cache.zip", "composer": "composer-cache.zip", "nuget": "nuget-packages.zip", "nuget-feed": "nuget-feed.zip"}
SIGNATURE = MANIFEST + ".sig"


class BundleError(Exception):
    pass


def _fmt(template: str, version: str, url: str = "") -> str:
    return template.format(v=version, v_us=version.replace("+", "_"), v_enc=urllib.parse.quote(version, safe=""),
                           url=url)


def plan(tools: list[str], target_os: str, versions: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """What stage() would download: one entry per tool, with the exact URL and checksum source."""
    out = []
    for tool in tools:
        if tool not in CATALOG:
            raise BundleError(f"Unknown tool '{tool}'. Known: {', '.join(sorted(CATALOG))}")
        c = CATALOG[tool]
        if target_os not in c["files"]:
            raise BundleError(f"{c['name']} has no {target_os} archive in the catalog")
        version = (versions or {}).get(tool, c["version"])
        if not re.fullmatch(r"[0-9][0-9A-Za-z.+_-]{0,40}", version):
            raise BundleError(f"Unexpected version text for {tool}: {version!r}")
        url = _fmt(c["files"][target_os], version)
        out.append({"tool": tool, "group": c.get("group", tool), "name": c["name"], "version": version, "os": target_os,
                    "url": url, "file": url.rsplit("/", 1)[-1], "licence": c["licence"], "home": c["home"],
                    "checksum_kind": c["checksum"]["kind"], "checksum_algorithm": c["checksum"]["algorithm"],
                    "checksum_url": _fmt(c["checksum"]["url"], version, url)})
    return out


# --- network side (staging PC only) ---------------------------------------------------------------------------
def _fetch(url: str, dest: Path | None = None, *, limit: int = 2 * 1024**3) -> bytes | dict[str, str]:
    if not url.startswith("https://"):
        raise BundleError("Only https:// official origins are used: " + url)
    req = urllib.request.Request(url, headers={"User-Agent": "aai-runtime-bundle/1"})
    with urllib.request.urlopen(req, timeout=60) as r:  # nosec B310 - https only, catalog URLs
        if dest is None:
            return r.read(16 * 1024**2)
        h256, h512, size = hashlib.sha256(), hashlib.sha512(), 0
        with dest.open("wb") as f:
            while chunk := r.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise BundleError(f"{url} is larger than {limit} bytes")
                f.write(chunk)
                h256.update(chunk)
                h512.update(chunk)
        return {"sha256": h256.hexdigest(), "sha512": h512.hexdigest(), "size": str(size)}


def published_checksum(entry: dict[str, Any], fetch: Callable[[str], bytes] | None = None) -> str:
    """The hash the publisher states for this file, read from the publisher's own checksum source."""
    fetch = fetch or (lambda u: _fetch(u))  # type: ignore[assignment]
    text = fetch(entry["checksum_url"]).decode("utf-8", "replace")
    n = 64 if entry["checksum_algorithm"] == "sha256" else 128
    if entry["checksum_kind"] == "file":
        m = re.search(rf"\b([0-9a-fA-F]{{{n}}})\b", text)
    elif entry["checksum_kind"] == "shasums":
        m = re.search(rf"^([0-9a-fA-F]{{{n}}})\s+\*?{re.escape(entry['file'])}\s*$", text, re.M)
    elif entry["checksum_kind"] == "json":
        found: list[str] = []

        def walk(x: Any) -> None:
            if isinstance(x, dict):
                if x.get("url") == entry["url"] and isinstance(x.get("hash"), str):
                    found.append(x["hash"])
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(json.loads(text))
        m = re.fullmatch(rf"([0-9a-fA-F]{{{n}}})", found[0]) if found else None
    else:
        raise BundleError("Unknown checksum kind " + entry["checksum_kind"])
    if not m:
        raise BundleError(f"No {entry['checksum_algorithm']} for {entry['file']} in {entry['checksum_url']}")
    return m.group(1).lower()


def php_release(entry: dict[str, Any], fetch: Callable[[str], bytes]) -> dict[str, Any]:
    """The file and SHA-256 of the newest PHP of a branch, from the publisher's own list."""
    data = json.loads(fetch(entry["url"]).decode("utf-8", "replace")).get(entry["version"], {})
    key = next((k for k in data if re.fullmatch(r"nts-v[sc]\d+-x64", k)), "")
    found = data.get(key, {}).get("zip", {}) if key else {}
    if not re.fullmatch(r"php-[0-9.]+-nts-Win32-v[sc]\d+-x64\.zip", str(found.get("path", ""))) or not re.fullmatch(r"[0-9a-fA-F]{64}", str(found.get("sha256", ""))):
        raise BundleError(f"No 64-bit PHP {entry['version']} in {entry['url']}")
    return {**entry, "version": str(data["version"]), "url": entry["url"].rsplit("/", 1)[0] + "/" + found["path"], "file": found["path"], "published": found["sha256"].lower()}


def stage(out: Path, tools: list[str], target_os: str, *, versions: dict[str, str] | None = None,
          seed_maven: Path | None = None, maven_goals: list[str] | None = None, seed_npm: Path | None = None,
          seed_with_host_tools: bool = False, fetch_file: Callable[[str, Path], dict[str, str]] | None = None,
          fetch_text: Callable[[str], bytes] | None = None, apps: list[str] | None = None, sign_with: Path | None = None,
          log: Callable[[str], None] = print) -> Path:
    out = Path(out).resolve()
    if out.exists() and any(out.iterdir()):
        raise BundleError(f"{out} is not empty; choose a new folder for the bundle")
    if apps and (seed_maven or seed_npm):
        raise BundleError("Collect the packages either of the generated applications or of one project; make two bundles for both.")
    key = _private_key(sign_with) if sign_with else None  # a wrong file is found before the downloads
    (out / "archives").mkdir(parents=True, exist_ok=True)
    fetch_file = fetch_file or (lambda u, d: _fetch(u, d))  # type: ignore[assignment,return-value]
    entries = []
    for e in plan(tools, target_os, versions):
        if e["checksum_kind"] == "php":
            e = php_release(e, fetch_text or (lambda u: _fetch(u)))  # type: ignore[arg-type,return-value]
        log(f"Downloading {e['name']} {e['version']} from {e['url']}")
        expected = e.pop("published", None) or published_checksum(e, fetch_text)
        dest = out / "archives" / e["file"]
        got = fetch_file(e["url"], dest)
        if got[e["checksum_algorithm"]] != expected:
            dest.unlink(missing_ok=True)
            raise BundleError(f"{e['file']}: {e['checksum_algorithm']} {got[e['checksum_algorithm']]} does not match"
                              f" the published {expected}. Nothing was kept; try again or ask IT.")
        log(f"  verified {e['checksum_algorithm']} against {e['checksum_url']}")
        entries.append({**e, "path": f"archives/{e['file']}", "size": int(got["size"]), "sha256": got["sha256"],
                        "published_checksum": expected, "kind": "tool"})
    caches, facts = [], {}
    if seed_maven or seed_npm or apps:
        host = "windows" if os.name == "nt" else "linux"
        if host != target_os and not seed_with_host_tools:
            raise BundleError(f"Seeding runs the downloaded tools, so the staging PC must be {target_os}, not {host}."
                              " Or pass --seed-with-host-tools to use this PC's own JDK/Maven/Node (Maven and npm"
                              " caches hold the same platform-independent packages either way).")
        with tempfile.TemporaryDirectory() as tmp:
            tools_dir = Path(tmp) / "tools"
            tools_dir.mkdir()
            if host == target_os and not seed_with_host_tools:
                for e in entries:
                    pr.import_archive(e["group"], out / e["path"], e["sha256"], tools_dir)
            if seed_maven:
                caches.append(_seed_maven(out, tools_dir, Path(seed_maven), maven_goals or ["-B", "verify"], log))
            if seed_npm:
                caches.append(_seed_npm(out, tools_dir, Path(seed_npm), log))
            if apps:
                facts = _seed_apps(out, tools_dir, Path(tmp) / "apps", apps, target_os, fetch_file, caches, log)
    manifest = {"format": FORMAT, "product": "AAI Software Development portable runtime bundle",
                "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "target_os": target_os,
                "staging_os": f"{platform.system()} {platform.release()}", "entries": entries + caches, **facts,
                "note": "Every file was checked against its publisher's checksum on the staging PC. The intranet PC"
                        " re-checks each SHA-256 before unpacking. No credentials are included."}
    (out / MANIFEST).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    digest = hashlib.sha256((out / MANIFEST).read_bytes()).hexdigest()
    (out / (MANIFEST + ".sha256")).write_text(f"{digest}  {MANIFEST}\n", encoding="utf-8")
    if key:
        (out / SIGNATURE).write_text(json.dumps({"algorithm": "Ed25519", "key": ed25519.public_key(key).hex(), "signature": ed25519.sign(key, (out / MANIFEST).read_bytes()).hex()}), encoding="utf-8")
    (out / "README.txt").write_text(_readme(manifest, digest), encoding="utf-8")
    log(f"Bundle ready in {out} ({len(entries)} tools, {len(caches)} caches). Manifest SHA-256 {digest}")
    return out


def _seed_apps(out: Path, tools_dir: Path, place: Path, apps: list[str], target_os: str, fetch: Callable[[str, Path], Any], caches: list[dict[str, Any]],
               log: Callable[[str], None]) -> dict[str, Any]:
    """The packages of generated applications, with everything a person needs to decide about them."""
    try:
        got = app_packages.seed(apps, target_os, tools_dir, place, fetch, log)
    except app_packages.PackageError as e:
        raise BundleError(str(e)) from None
    for name, archive in CACHE_ARCHIVES.items():
        folder = place / "caches" / pr.CACHES[name]
        if folder.is_dir() and any(folder.iterdir()):
            caches.append({"kind": "cache", "cache": name, "path": f"archives/{archive}", "seeded_from": f"generated applications: {', '.join(apps)}", **_zip_dir(folder, out / "archives" / archive, pr.CACHES[name])})
    rows = ["ecosystem,name,version,licence,source"] + [",".join('"' + str(p[k]).replace('"', '""') + '"' for k in ("ecosystem", "name", "version", "licence", "source")) for p in got["packages"]]
    (out / "PACKAGES.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    log(f"  {len(got['packages'])} packages; known weaknesses: {len(got['scan']['findings'])}, look-up {got['scan']['result']}; build without the network: "
        + ", ".join(f"{k} {v['result']}" for k, v in got["offline_check"].items()))
    return got


def _run(argv: list[str], cwd: Path, env: dict[str, str], log: Callable[[str], None], timeout: int = 3600) -> None:
    log("  running " + " ".join(argv))
    p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, errors="replace", timeout=timeout,
                       stdin=subprocess.DEVNULL)
    if p.returncode:
        raise BundleError(f"{' '.join(argv[:3])} exited {p.returncode}:\n{(p.stdout + p.stderr)[-3000:]}")


def _zip_dir(src: Path, dest: Path, prefix: str) -> dict[str, Any]:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(src.rglob("*")):
            if f.is_file() and not f.is_symlink():
                z.write(f, f"{prefix}/{f.relative_to(src).as_posix()}")
    return {"size": dest.stat().st_size, "sha256": pr._sha(dest)}


def _seed_maven(out: Path, tools_dir: Path, project: Path, goals: list[str], log) -> dict[str, Any]:
    """Run the project's real build once with an empty repository: it then holds exactly the dependencies and
    plugins that build needs, which the intranet PC uses with mvn -o."""
    with tempfile.TemporaryDirectory() as tmp:
        work, repo = Path(tmp) / "project", Path(tmp) / "repository"
        shutil.copytree(project, work, ignore=shutil.ignore_patterns("target", ".git", "node_modules"))
        env, paths = pr.environment(dict(os.environ), tools_dir)
        argv = pr.resolve_command(["mvn", f"-Dmaven.repo.local={repo}", *goals], env, paths)
        _run(argv, work, env, log)
        for junk in repo.rglob("_remote.repositories"):
            junk.unlink()  # otherwise offline Maven may still try to re-check where an artefact came from
        info = _zip_dir(repo, out / "archives" / CACHE_ARCHIVES["maven"], pr.CACHES["maven"])
    log(f"  Maven repository seeded from {project.name} ({info['size']} bytes)")
    return {"kind": "cache", "cache": "maven", "path": f"archives/{CACHE_ARCHIVES['maven']}",
            "seeded_from": project.name, "goals": goals, "os_independent": True, **info}


def _seed_npm(out: Path, tools_dir: Path, project: Path, log) -> dict[str, Any]:
    if not (project / "package-lock.json").is_file():
        raise BundleError("npm seeding needs package-lock.json (npm ci installs exactly what it lists)")
    with tempfile.TemporaryDirectory() as tmp:
        work, cache = Path(tmp) / "project", Path(tmp) / "cache"
        shutil.copytree(project, work, ignore=shutil.ignore_patterns("node_modules", ".git", "dist"))
        env, paths = pr.environment(dict(os.environ), tools_dir)
        env.pop("npm_config_offline", None)  # staging is the one place that may fetch
        _run(pr.resolve_command(["npm", "ci", "--cache", str(cache), "--no-audit", "--no-fund"], env, paths),
             work, env, log)
        info = _zip_dir(cache, out / "archives" / CACHE_ARCHIVES["npm"], pr.CACHES["npm"])
    log(f"  npm cache seeded from {project.name} ({info['size']} bytes)")
    return {"kind": "cache", "cache": "npm", "path": f"archives/{CACHE_ARCHIVES['npm']}",
            "seeded_from": project.name, **info}


def _readme(manifest: dict[str, Any], digest: str) -> str:
    lines = ["AAI portable runtime bundle", "", f"Created {manifest['created']} for {manifest['target_os']}.",
             f"TRANSFER_MANIFEST.json SHA-256: {digest}", "", "Contents:"]
    for e in manifest["entries"]:
        what = f"{e['name']} {e['version']}" if e["kind"] == "tool" else f"{e['cache']} offline cache"
        lines.append(f"  {what}: {e['path']}  sha256 {e['sha256']}")
    lines += ["", "On the intranet PC (no administrator needed):",
              "  1. Copy this whole folder, e.g. to D:\\AAI_Runtime_Bundle",
              "  2. RUNTIME_MANAGER.cmd verify-bundle D:\\AAI_Runtime_Bundle",
              "  3. RUNTIME_MANAGER.cmd install-bundle D:\\AAI_Runtime_Bundle",
              "  4. RUNTIME_MANAGER.cmd report   (each tool should say installed, with a path in development_tools)", ""]
    return "\n".join(lines)


# --- signatures -------------------------------------------------------------------------------------------------
def _private_key(path: Path) -> bytes:
    try:
        key = bytes.fromhex(Path(path).read_text(encoding="ascii").strip())
    except (OSError, ValueError) as e:
        raise BundleError(f"{path} is no key of 'new-key': {e}") from None
    if len(key) != 32:
        raise BundleError(f"{path} is no key of 'new-key'")
    return key


def new_key(path: Path) -> str:
    """A key pair for the staging PC: the private part in ``path``, the public part beside it as .pub."""
    path = Path(path)
    if path.exists():
        raise BundleError(f"{path} exists; a key is never replaced")
    key = ed25519.new_key()
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as f:
        f.write(key.hex() + "\n")
    public = ed25519.public_key(key).hex()
    path.with_name(path.name + ".pub").write_text(public + "\n", encoding="ascii")
    return public


def trusted(folder: Path | None = None) -> dict[str, str]:
    """The public keys whose bundles this computer accepts: name -> key. They are files that an administrator put there."""
    place = (folder or pr.root()) / "trusted_keys"
    return {f.stem: f.read_text(encoding="ascii").strip().lower() for f in sorted(place.glob("*.pub"))} if place.is_dir() else {}


def signer(bundle: Path, folder: Path | None = None) -> dict[str, Any]:
    """Who signed the manifest. As soon as one key is trusted, a bundle without a signature of a trusted key is refused."""
    keys, f = trusted(folder), Path(bundle) / SIGNATURE
    if not f.is_file():
        if keys:
            raise BundleError("This bundle is not signed, and this computer accepts only signed ones (development_tools/trusted_keys).")
        return {"state": "not signed", "by": None}
    try:
        s = json.loads(f.read_text(encoding="utf-8"))
        ok = s["algorithm"] == "Ed25519" and ed25519.verify(bytes.fromhex(s["key"]), (Path(bundle) / MANIFEST).read_bytes(), bytes.fromhex(s["signature"]))
    except (ValueError, KeyError, TypeError):
        ok = False
    if not ok:
        raise BundleError("The signature does not fit the manifest; the bundle was changed or damaged.")
    name = next((n for n, k in keys.items() if k == s["key"].lower()), None)
    if keys and name is None:
        raise BundleError(f"The bundle is signed with a key that this computer does not trust: {s['key']}")
    return {"state": "signed" if name else "signed with an unknown key", "by": name, "key": s["key"]}


# --- intranet side (no network) ---------------------------------------------------------------------------------
def verify_bundle(bundle: Path, folder: Path | None = None) -> dict[str, Any]:
    bundle = Path(bundle).resolve()
    mf = bundle / MANIFEST
    if not mf.is_file():
        raise BundleError(f"{MANIFEST} not found in {bundle}")
    side = bundle / (MANIFEST + ".sha256")
    if side.is_file():
        want = side.read_text(encoding="utf-8").split()[0].lower()
        if hashlib.sha256(mf.read_bytes()).hexdigest() != want:
            raise BundleError("TRANSFER_MANIFEST.json was changed after the bundle was made")
    signed = signer(bundle, folder)
    manifest = json.loads(mf.read_text(encoding="utf-8"))
    if manifest.get("format") != FORMAT or not isinstance(manifest.get("entries"), list):
        raise BundleError("Unknown manifest format")
    listed = set()
    for e in manifest["entries"]:
        rel = str(e.get("path", ""))
        if not re.fullmatch(r"archives/[A-Za-z0-9._+-]+", rel):
            raise BundleError(f"Unsafe path in manifest: {rel!r}")
        if e.get("kind") == "tool" and e.get("group") not in pr.LAYOUT:
            raise BundleError(f"Unknown tool group in manifest: {e.get('group')!r}")
        if e.get("kind") == "cache" and e.get("cache") not in CACHE_ARCHIVES:
            raise BundleError(f"Unknown cache in manifest: {e.get('cache')!r}")
        f = bundle / rel
        if not f.is_file() or f.is_symlink():
            raise BundleError(f"Missing file: {rel}")
        if f.stat().st_size != int(e["size"]) or pr._sha(f) != str(e["sha256"]).lower():
            raise BundleError(f"{rel} does not match its SHA-256 in the manifest; copy it again")
        listed.add(f.name)
    extra = sorted(p.name for p in (bundle / "archives").iterdir() if p.name not in listed)
    if extra:
        raise BundleError("Files not in the manifest (remove them or re-make the bundle): " + ", ".join(extra))
    return {**manifest, "signature": signed}


def objections(manifest: dict[str, Any]) -> list[str]:
    """What a person has to accept in words before the bundle is unpacked."""
    scan, out = manifest.get("scan") or {}, []
    serious = [f for f in scan.get("findings", []) if f["severity"] in ("critical", "high")]
    if serious:
        out.append(f"{len(serious)} known serious weaknesses: " + ", ".join(sorted({f"{f['package']} {f['version']} ({f['id']})" for f in serious})[:8]))
    out += [f"{x['packages']} {x['ecosystem']} packages were not looked up: {x['reason']}" for x in scan.get("not_checked", [])]
    out += [f"The build with {k} did not work without the network" for k, v in (manifest.get("offline_check") or {}).items() if v["result"] != "passed"]
    return out


def _merge(source: Path, target: Path) -> int:
    """Add the packages that are not there yet. An existing file is never replaced."""
    added = 0
    for f in sorted(source.rglob("*")):
        place = target / f.relative_to(source)
        if f.is_file() and not place.exists():
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, place)
            added += 1
    return added


def install_bundle(bundle: Path, folder: Path | None = None, log: Callable[[str], None] = print, *, accept: str = "") -> list[dict]:
    bundle = Path(bundle).resolve()
    folder = (folder or pr.root()).resolve()
    manifest = verify_bundle(bundle, folder)
    if bad := [f for f in (manifest.get("scan") or {}).get("findings", []) if f["severity"] == "malware"]:
        raise BundleError("Known malware is in this bundle: " + ", ".join(f"{f['package']} {f['version']}" for f in bad) + ". It is never installed.")
    if (open_points := objections(manifest)) and not accept.strip():
        raise BundleError("A person has to accept this first (--accept \"reason\"): " + "; ".join(open_points))
    want = "windows" if os.name == "nt" else "linux"
    if manifest.get("target_os") != want:
        raise BundleError(f"This bundle is for {manifest.get('target_os')}; this PC needs a {want} bundle")
    done = []
    for e in manifest["entries"]:
        f = bundle / e["path"]
        if e["kind"] == "tool":
            if (folder / e["group"]).exists():
                log(f"{e['name']}: development_tools/{e['group']} already exists; kept as it is")
                done.append({**e, "result": "kept"})
                continue
            pr.import_archive(e["group"], f, e["sha256"], folder)
            log(f"{e['name']} {e['version']}: unpacked into {folder / e['group']}")
            done.append({**e, "result": "installed"})
        else:
            target = folder / "caches" / pr.CACHES[e["cache"]]
            (folder / "caches").mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=folder / "caches") as tmp:
                pr._extract_zip(f, Path(tmp).resolve())
                new = Path(tmp) / pr.CACHES[e["cache"]]
                if target.exists():
                    added = _merge(new, target)
                    log(f"{e['cache']} offline cache: {added} new files added to {target}; nothing there was changed")
                    done.append({**e, "result": "added" if added else "kept"})
                    continue
                new.rename(target)
            log(f"{e['cache']} offline cache: unpacked into {target}")
            done.append({**e, "result": "installed"})
    keep = folder / "installed"
    keep.mkdir(parents=True, exist_ok=True)
    (keep / f"{hashlib.sha256((bundle / MANIFEST).read_bytes()).hexdigest()[:16]}.json").write_text(
        json.dumps({**manifest, "installed": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "accepted": {"reason": accept.strip(), "points": open_points} if open_points else None}), encoding="utf-8")
    return done


def installed(folder: Path | None = None) -> list[dict[str, Any]]:
    """The manifests of the bundles that were installed here, the newest first."""
    out = []
    for f in ((folder or pr.root()) / "installed").glob("*.json"):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda m: str(m.get("installed", "")), reverse=True)


def report(folder: Path | None = None) -> list[dict[str, Any]]:
    return [pr.probe(exe, folder=folder) for exe in ("java", "javac", "mvn", "gradle", "node", "npm", "dotnet", "php", "composer")]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="runtime_bundle", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="action", required=True)
    s = sub.add_parser("stage", help="staging PC: download official archives and write the transfer manifest")
    s.add_argument("out", type=Path)
    s.add_argument("--os", dest="target_os", choices=("windows", "linux"), required=True)
    s.add_argument("--tools", help=f"comma list from: {','.join(CATALOG)}")
    s.add_argument("--version", action="append", default=[], metavar="TOOL=VERSION",
                   help="use another published version, e.g. jdk=17.0.17+10")
    s.add_argument("--seed-maven", type=Path, help="Maven project whose build fills the offline repository")
    s.add_argument("--maven-goals", default="-B verify", help="goals for --seed-maven (default: -B verify)")
    s.add_argument("--seed-npm", type=Path, help="npm project (with package-lock.json) whose packages to cache")
    s.add_argument("--seed-with-host-tools", action="store_true",
                   help="seed caches with this PC's own JDK/Maven/Node (when the bundle is for another OS)")
    s.add_argument("--apps", default="", help="collect the packages of generated applications: laravel, spring, aspnet (comma list); their tools are added to --tools")
    s.add_argument("--sign", type=Path, metavar="KEY", help="sign the manifest with a key of 'new-key'")
    s.add_argument("--allow-network", action="store_true", help="required: confirms this PC may download")
    s.add_argument("--plan", action="store_true", help="only print what would be downloaded")
    v = sub.add_parser("verify-bundle", help="any PC: check every file against the manifest")
    v.add_argument("bundle", type=Path)
    i = sub.add_parser("install-bundle", help="intranet PC: verify, then unpack into development_tools")
    i.add_argument("bundle", type=Path)
    i.add_argument("--accept", default="", metavar="REASON", help="install although the manifest names open points; the reason is kept")
    k = sub.add_parser("new-key", help="staging PC: a key pair to sign bundles with")
    k.add_argument("file", type=Path)
    sub.add_parser("report", help="what each build tool resolves to now")
    a = ap.parse_args(argv)
    try:
        if a.action == "stage":
            versions = dict(x.split("=", 1) for x in a.version)
            apps = [x.strip() for x in a.apps.split(",") if x.strip()]
            if unknown := set(apps) - set(app_packages.STACK_TOOLS):
                ap.error(f"--apps knows {', '.join(app_packages.STACK_TOOLS)}, not {', '.join(sorted(unknown))}")
            wanted = a.tools if a.tools is not None else ",".join(["jmeter", *(t for x in apps for t in app_packages.STACK_TOOLS[x])]) if apps else "jdk,maven,node"
            tools = list(dict.fromkeys(t.strip() for t in wanted.split(",") if t.strip()))
            if a.target_os == "linux" and "php" in tools:
                tools.remove("php")
                print("PHP for Linux comes from the packages of the distribution (php-cli, php-pgsql, php-sqlite3, php-xml, php-mbstring, php-intl, php-zip).")
            if a.plan:
                print(json.dumps(plan(tools, a.target_os, versions), indent=2))
                return 0
            if not a.allow_network:
                ap.error("stage downloads from the internet: run it on the approved staging PC with --allow-network")
            stage(a.out, tools, a.target_os, versions=versions, seed_maven=a.seed_maven,
                  maven_goals=a.maven_goals.split(), seed_npm=a.seed_npm,
                  seed_with_host_tools=a.seed_with_host_tools, apps=apps, sign_with=a.sign)
        elif a.action == "verify-bundle":
            m = verify_bundle(a.bundle)
            print(f"OK: {len(m['entries'])} files match TRANSFER_MANIFEST.json; {m['signature']['state']}{' by ' + m['signature']['by'] if m['signature']['by'] else ''}")
            for point in objections(m):
                print("To decide: " + point)
        elif a.action == "install-bundle":
            install_bundle(a.bundle, accept=a.accept)
            print(json.dumps(report(), indent=2))
        elif a.action == "new-key":
            print(f"Public key {new_key(a.file)}. Copy {a.file}.pub into development_tools/trusted_keys of the intranet PCs; keep {a.file} on this PC.")
        else:
            print(json.dumps(report(), indent=2))
    except (BundleError, ValueError, OSError, subprocess.TimeoutExpired) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
