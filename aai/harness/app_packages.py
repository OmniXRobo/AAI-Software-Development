"""The packages that generated applications are built from, for a computer without internet.

On the staging computer AAI builds one application for each chosen technology with empty caches, so the caches hold exactly what a build
needs. It then lists every package with version, licence and SHA-256, looks each one up in the open vulnerability database OSV, and builds
the application once more from the caches alone, with every way to the network closed. runtime_bundle.py puts all of it into the manifest
of the transfer package and checks it again on the other side."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Callable, Iterable
from xml.etree import ElementTree

from .. import proc
from . import portable_runtime as pr

ECOSYSTEMS = {"composer": "Packagist", "npm": "npm", "maven": "Maven", "nuget": "NuGet"}
STACK_CACHES = {"laravel": ("composer", "npm"), "spring": ("maven", "npm"), "aspnet": ("nuget", "npm")}
STACK_TOOLS = {"laravel": ("php", "composer", "node"), "spring": ("jdk", "maven", "node"), "aspnet": ("dotnet10", "node")}
OSV = "https://storage.googleapis.com/osv-vulnerabilities/{ecosystem}/all.zip"  # the official dumps of osv.dev
CLOSED = "http://127.0.0.1:9"  # nothing answers there
REVIEW = re.compile(r"(?i)\b(A?GPL|SSPL|BUSL|CC-BY-NC|proprietary|commercial|unlicensed)")
Log = Callable[[str], None]


class PackageError(Exception):
    pass


# --- building with and without the network ------------------------------------------------------------------------------------------
def cache_environment(env: dict[str, str], caches: Path) -> dict[str, str]:
    """The caches of a transfer package as the places where the build programs keep their packages."""
    return env | {"COMPOSER_CACHE_DIR": str(caches / pr.CACHES["composer"]), "npm_config_cache": str(caches / pr.CACHES["npm"]),
                  "AAI_MAVEN_REPO": str(caches / pr.CACHES["maven"]), "NUGET_PACKAGES": str(caches / pr.CACHES["nuget"])}


def _open(env: dict[str, str]) -> dict[str, str]:
    """Staging is the one place that may fetch."""
    return {k: v for k, v in env.items() if k not in ("npm_config_offline", "COMPOSER_DISABLE_NETWORK")}


def _closed(env: dict[str, str]) -> dict[str, str]:
    out = {k: v for k, v in env.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy", "no_proxy", "maven_opts", "java_tool_options")}
    ports = " ".join(f"-D{p}.proxyHost=127.0.0.1 -D{p}.proxyPort=9" for p in ("http", "https"))
    return out | {"HTTP_PROXY": CLOSED, "HTTPS_PROXY": CLOSED, "http_proxy": CLOSED, "https_proxy": CLOSED, "MAVEN_OPTS": ports,
                  "npm_config_offline": "true", "COMPOSER_DISABLE_NETWORK": "1"}


def _feed(caches: Path) -> None:
    """Only the package files of NuGet go into the transfer package; unpacked beside them, as NuGet keeps them, they need twice the space."""
    kept = caches / pr.CACHES["nuget"]
    if kept.is_dir():
        feed = caches / pr.CACHES["nuget-feed"]
        feed.mkdir()
        for f in sorted(kept.glob("*/*/*.nupkg")):
            shutil.move(f, feed / f.name)
        shutil.rmtree(kept)


def _run(argv: list[str], cwd: Path, env: dict[str, str], paths: dict[str, Path], log: Log) -> None:
    log("  " + " ".join(argv))
    done = proc.run(pr.resolve_command(argv, env, paths), cwd=cwd, env=env, timeout=3600)
    if done.returncode:
        raise PackageError(f"{' '.join(argv)} ended with {done.returncode}:\n{(done.stdout + done.stderr)[-3000:]}")


def _application(folder: Path, stack: str, more: dict[str, Any] | None = None) -> None:
    from .. import generators
    from ..generators.references import REFERENCES
    more, bp = dict(more or {}), REFERENCES["hrms"]()
    database = {"database": more.pop("database")} if "database" in more else {}
    generators.into(folder, {**bp, **more, "stack": {**(bp.get("stack") or {}), "framework": stack, **database}}, stack)


# Choices of a blueprint that bring packages of their own: every one of them has to build without the network.
VARIANTS: dict[str, tuple[dict[str, Any], ...]] = {"aspnet": ({"exports": ["pdf"]}, {"exports": ["pdf"], "database": "sqlserver"})}


def build(stack: str, caches: Path, tools: Path, *, network: bool, target_os: str = "", log: Log = print) -> None:
    """Make, build and test the example application with these caches. With the network the caches fill."""
    from ..generators import stacks
    base, paths = pr.environment(dict(os.environ), tools)
    env = cache_environment(base, caches)
    if (caches / pr.CACHES["nuget-feed"]).is_dir():
        env = pr.with_feed(env, caches)
    env = _open(env) if network else _closed(env)
    for n, more in enumerate(VARIANTS.get(stack, ({},))):
        with tempfile.TemporaryDirectory(prefix="aai-packages-") as tmp:
            work = Path(tmp)
            _application(work, stack, more)
            for argv in stacks.commands(stack):
                if n == 0 or argv[0] != "npm":  # the user interface has the same packages in every variant
                    _run(argv, work, env, paths, log)
            if n:
                continue
            if network and target_os and target_os != ("windows" if os.name == "nt" else "linux"):
                # npm has other packages for each system; the browser build of the target needs its own.
                shutil.rmtree(work / "frontend/node_modules", ignore_errors=True)
                system = {"windows": "win32", "linux": "linux"}[target_os]
                _run(["npm", "--prefix", "frontend", "ci", f"--os={system}", "--cpu=x64", "--ignore-scripts", "--no-audit", "--no-fund"], work, env, paths, log)
            for lock in ("backend/composer.lock", "frontend/package-lock.json"):
                if network and (work / lock).is_file():
                    place = caches.parent / "locks" / stack
                    place.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(work / lock, place / Path(lock).name)


# --- the list of packages -------------------------------------------------------------------------------------------------------------
def _text(node: ElementTree.Element | None, name: str) -> str:
    if node is None:
        return ""
    found = next((c for c in node if c.tag.rpartition("}")[2] == name), None)
    return (found.text or "").strip() if found is not None else ""


def _child(node: ElementTree.Element | None, name: str) -> ElementTree.Element | None:
    return next((c for c in node if c.tag.rpartition("}")[2] == name), None) if node is not None else None


def _xml(path_or_text: str | bytes) -> ElementTree.Element | None:
    data = path_or_text.encode() if isinstance(path_or_text, str) else path_or_text
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        return None
    try:
        return ElementTree.fromstring(data)  # nosec B314 - no document types or entities
    except ElementTree.ParseError:
        return None


def _composer(lock: Path, cache: Path) -> list[dict[str, Any]]:
    data = json.loads(lock.read_text(encoding="utf-8"))
    files = [p for p in (cache / "files").rglob("*") if p.is_file()] if (cache / "files").is_dir() else []
    out = []
    for p in [*data.get("packages", []), *data.get("packages-dev", [])]:
        own = [f for f in files if f.parent.parent.name + "/" + f.parent.name == p["name"]]
        out.append({"ecosystem": "composer", "name": p["name"], "version": p["version"].removeprefix("v"), "licence": " OR ".join(p.get("license") or []),
                    "source": (p.get("dist") or {}).get("url", ""), "sha256": [pr._sha(f) for f in sorted(own)]})
    return out


def _npm(lock: Path, cache: Path) -> list[dict[str, Any]]:
    out, content = [], cache / "_cacache" / "content-v2" / "sha512"
    for place, p in json.loads(lock.read_text(encoding="utf-8")).get("packages", {}).items():
        if not place or p.get("link") or not p.get("resolved"):
            continue
        digest = base64.b64decode(p["integrity"].partition("-")[2]).hex() if p.get("integrity", "").startswith("sha512-") else ""
        kept = content / digest[:2] / digest[2:4] / digest[4:] if digest else None
        there = bool(kept and kept.is_file())
        out.append({"ecosystem": "npm", "name": p.get("name") or place.rpartition("node_modules/")[2], "version": p["version"], "licence": str(p.get("license") or ""),
                    "source": p["resolved"], "sha256": [pr._sha(kept)] if kept is not None and there else [], **({} if there else {"not_included": "for another system"})})
    return out


def _maven(repo: Path) -> list[dict[str, Any]]:
    poms = {p.relative_to(repo).parent.as_posix(): p for p in repo.rglob("*.pom")}

    def licence(place: str, depth: int = 0) -> str:
        pom = _xml(poms[place].read_bytes()) if place in poms else None
        names = [_text(x, "name") for x in _child(pom, "licenses") or []] if pom is not None else []
        if any(names):
            return " OR ".join(n for n in names if n)
        parent = _child(pom, "parent")
        if parent is None or depth > 8:
            return ""
        return licence(f"{_text(parent, 'groupId').replace('.', '/')}/{_text(parent, 'artifactId')}/{_text(parent, 'version')}", depth + 1)

    out = []
    for place in sorted({p.relative_to(repo).parent.as_posix() for p in repo.rglob("*.jar")}):
        group, artifact, version = place.rsplit("/", 2)
        jars = sorted((repo / place).glob("*.jar"))
        out.append({"ecosystem": "maven", "name": f"{group.replace('/', '.')}:{artifact}", "version": version, "licence": licence(place),
                    "source": f"https://repo.maven.apache.org/maven2/{place}/", "sha256": [pr._sha(j) for j in jars]})
    return out


def _nuget(folder: Path) -> list[dict[str, Any]]:
    out = []
    for package in sorted(folder.glob("*/*/*.nupkg")):
        spec = next(iter(package.parent.glob("*.nuspec")), None)
        meta = _child(_xml(spec.read_bytes()), "metadata") if spec else None
        out.append({"ecosystem": "nuget", "name": _text(meta, "id") or package.parent.parent.name, "version": _text(meta, "version") or package.parent.name,
                    "licence": _text(meta, "license") or _text(meta, "licenseUrl"), "source": f"https://www.nuget.org/packages/{package.parent.parent.name}/{package.parent.name}",
                    "sha256": [pr._sha(package)]})
    return out


def inventory(caches: Path, locks: Path) -> list[dict[str, Any]]:
    """Every package of the caches once, with version, licence and SHA-256 of its files."""
    found: list[dict[str, Any]] = []
    for lock in sorted(locks.glob("*/composer.lock")):
        found += _composer(lock, caches / pr.CACHES["composer"])
    for lock in sorted(locks.glob("*/package-lock.json")):
        found += _npm(lock, caches / pr.CACHES["npm"])
    if (caches / pr.CACHES["maven"]).is_dir():
        found += _maven(caches / pr.CACHES["maven"])
    if (caches / pr.CACHES["nuget"]).is_dir():
        found += _nuget(caches / pr.CACHES["nuget"])
    return [x for _k, x in sorted({(p["ecosystem"], p["name"], p["version"]): p for p in found}.items())]


def licences(packages: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """How many packages have which licence, and which ones a person has to read. This is no legal advice."""
    count: dict[str, int] = {}
    review = []
    for p in packages:
        name = p["licence"] or "not stated"
        count[name] = count.get(name, 0) + 1
        free = [x for x in re.split(r"(?i)\s+OR\s+", name.strip("()")) if x != "not stated" and not REVIEW.search(x)]
        if not free:
            review.append({"name": p["name"], "version": p["version"], "licence": name})
    return {"count": dict(sorted(count.items(), key=lambda x: -x[1])), "review": review}


# --- known weaknesses ------------------------------------------------------------------------------------------------------------------
def _parts(version: str) -> tuple[Any, ...]:
    """A version in order. A version with a word after it (1.0-beta) comes before the version itself."""
    main, _, rest = version.lstrip("vV").partition("+")[0].partition("-")
    numbers = [int(x) if x.isdigit() else 0 for x in main.split(".")]
    while numbers and numbers[-1] == 0:
        numbers.pop()
    if not rest or rest.lower() in ("release", "final", "ga"):
        return tuple(numbers), (1,)
    return tuple(numbers), (0, *((0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"[.-]", rest.lower())))


def affected(entry: dict[str, Any], name: str, version: str) -> bool:
    for a in entry.get("affected", []):
        if a.get("package", {}).get("name", "").lower() != name.lower():
            continue
        if version in a.get("versions", []) or f"v{version}" in a.get("versions", []):
            return True
        for r in a.get("ranges", []):
            if r.get("type") not in ("SEMVER", "ECOSYSTEM"):
                continue
            inside, here = False, _parts(version)
            for e in r.get("events", []):
                if "introduced" in e and (e["introduced"] == "0" or here >= _parts(e["introduced"])):
                    inside = True
                elif "fixed" in e and here >= _parts(e["fixed"]) or "last_affected" in e and here > _parts(e["last_affected"]):
                    inside = False
            if inside:
                return True
    return False


def _severity(entry: dict[str, Any]) -> str:
    said = str((entry.get("database_specific") or {}).get("severity", "")).lower()
    return "malware" if entry.get("id", "").startswith("MAL-") else {"moderate": "medium"}.get(said, said) or "unknown"


def scan(packages: list[dict[str, Any]], fetch: Callable[[str, Path], Any], log: Log = print) -> dict[str, Any]:
    """Look every package up in the dumps of OSV. An ecosystem whose dump could not be read is named, never counted as clean."""
    out: dict[str, Any] = {"source": "osv.dev", "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "checked": 0, "findings": [], "not_checked": []}
    for key, ecosystem in ECOSYSTEMS.items():
        mine: dict[str, list[dict[str, Any]]] = {}
        for p in packages:
            if p["ecosystem"] == key:
                mine.setdefault(p["name"].lower(), []).append(p)
        if not mine:
            continue
        log(f"Looking up {sum(map(len, mine.values()))} {key} packages in the vulnerability database")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                dump = Path(tmp) / "all.zip"
                fetch(OSV.format(ecosystem=ecosystem), dump)
                with zipfile.ZipFile(dump) as z:
                    for item in z.namelist():
                        entry = json.loads(z.read(item))
                        if entry.get("withdrawn"):
                            continue
                        for n in {str(a.get("package", {}).get("name", "")).lower() for a in entry.get("affected", [])} & set(mine):
                            out["findings"] += [{"id": entry["id"], "aliases": entry.get("aliases", [])[:4], "severity": _severity(entry), "package": p["name"], "version": p["version"],
                                                 "ecosystem": key, "summary": str(entry.get("summary") or entry.get("details", ""))[:300]} for p in mine[n] if affected(entry, n, p["version"])]
            out["checked"] += sum(map(len, mine.values()))
        except (OSError, ValueError, zipfile.BadZipFile, KeyError) as e:
            out["not_checked"].append({"ecosystem": key, "packages": sum(map(len, mine.values())), "reason": f"{type(e).__name__}: {e}"[:300]})
    order = {"malware": 0, "critical": 1, "high": 2, "medium": 3, "low": 4}
    out["findings"].sort(key=lambda x: (order.get(x["severity"], 5), x["package"], x["id"]))
    serious = [x for x in out["findings"] if x["severity"] in ("malware", "critical", "high")]
    out["result"] = "failed" if serious else "blocked" if out["not_checked"] else "passed"
    return out


# --- all together, on the staging computer ---------------------------------------------------------------------------------------------
def seed(stacks: list[str], target_os: str, tools: Path, place: Path, fetch: Callable[[str, Path], Any], log: Log = print) -> dict[str, Any]:
    """Fill ``place``/caches and say what is in them, what is known about it, and whether an application builds from them alone."""
    if unknown := set(stacks) - set(STACK_CACHES):
        raise PackageError(f"There is no such technology: {', '.join(sorted(unknown))}. There are: {', '.join(STACK_CACHES)}.")
    caches = place / "caches"
    for stack in stacks:
        log(f"Building the example application with {stack}, to collect its packages")
        build(stack, caches, tools, network=True, target_os=target_os, log=log)
    for junk in [*caches.rglob("_remote.repositories"), *caches.rglob("*.lastUpdated"), *(caches / pr.CACHES["npm"]).glob("_logs")]:
        shutil.rmtree(junk) if junk.is_dir() else junk.unlink()
    packages = inventory(caches, place / "locks")
    _feed(caches)
    checked = {}
    for stack in stacks:
        log(f"Building the example application with {stack} again, without the network")
        copy = place / "proof" / "caches"
        shutil.copytree(caches, copy, dirs_exist_ok=True)
        try:
            build(stack, copy, tools, network=False, log=log)
            checked[stack] = {"result": "passed", "detail": f"Built and tested from the packages alone on {'Windows' if os.name == 'nt' else 'Linux'}."}
        except PackageError as e:
            checked[stack] = {"result": "failed", "detail": str(e)[-1500:]}
        shutil.rmtree(place / "proof", ignore_errors=True)
    return {"packages": packages, "licences": licences(packages), "scan": scan(packages, fetch, log), "offline_check": checked, "stacks": stacks}

