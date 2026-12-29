"""Make AAI_App_Packages_DotNet_Windows_x64: the npm and NuGet packages of the ASP.NET Core applications that AAI generates, for a
computer without internet. Run it on a connected machine with Node.js (any system, no .NET needed):

    python tools/make_app_packages.py --out DIR [--zip]

* NuGet: the files in tools/app_packages.lock come from nuget.org and are checked against the SHA-256 in that file.
* npm: ``npm ci`` fills an empty cache from aai/generators/react/package-lock.json, which names every file with its SHA-512.
* Every package is looked up in the open vulnerability database OSV; the answer is part of the package.

The result is an ordinary transfer bundle: AAI 2.6.2 and later verify and install it (aai/harness/runtime_bundle.py). After a change of the
packages of the generator, ``--write-lock CACHES`` writes the lock file from the caches of "runtime_bundle stage --apps aspnet"."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
from aai.harness import app_packages as ap  # noqa: E402
from aai.harness import runtime_bundle as rb  # noqa: E402
from make_dotnet_bundle import get  # noqa: E402

NAME = "AAI_App_Packages_DotNet_Windows_x64"
LOCK = Path(__file__).with_name("app_packages.lock")
FRONT = ROOT / "aai" / "generators" / "react"


def write_lock(feed: Path) -> None:
    rows = []
    for f in sorted(feed.glob("*.nupkg")):
        name, version = identity(f)[:2]
        rows.append(f"{rb.pr._sha(f)} {name.lower()} {version.lower()}")
    LOCK.write_text("\n".join(rows) + "\n", encoding="utf-8")


def identity(package: Path) -> tuple[str, str, str]:
    """Name, version and licence, from the description inside the package."""
    with zipfile.ZipFile(package) as z:
        spec = next(n for n in z.namelist() if n.endswith(".nuspec") and "/" not in n)
        meta = ap._child(ap._xml(z.read(spec)), "metadata")
    return ap._text(meta, "id"), ap._text(meta, "version").partition("+")[0], ap._text(meta, "license") or ap._text(meta, "licenseUrl")


def nuget(feed: Path) -> list[dict[str, Any]]:
    feed.mkdir(parents=True)

    def one(row: str) -> dict[str, Any]:
        sha, name, version = row.split()
        file = feed / f"{name}.{version}.nupkg"
        file.write_bytes(get(f"https://api.nuget.org/v3-flatcontainer/{name}/{version}/{file.name}", sha))
        title, _v, licence = identity(file)
        return {"ecosystem": "nuget", "name": title, "version": version, "licence": licence, "source": f"https://www.nuget.org/packages/{name}/{version}", "sha256": [sha]}

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        return list(pool.map(one, [r for r in LOCK.read_text(encoding="utf-8").splitlines() if r.strip()]))


def npm(cache: Path) -> list[dict[str, Any]]:
    program = shutil.which("npm") or "npm"
    with tempfile.TemporaryDirectory(prefix="aai-npm-") as tmp:
        for name in ("package.json", "package-lock.json"):
            shutil.copy2(FRONT / name, tmp)
        subprocess.run([program, "ci", "--os=win32", "--cpu=x64", "--ignore-scripts", "--no-audit", "--no-fund", "--cache", str(cache)], cwd=tmp, check=True)
        for junk in (cache / "_logs", cache / "_cacache" / "tmp"):
            shutil.rmtree(junk, ignore_errors=True)
        return ap._npm(Path(tmp) / "package-lock.json", cache)


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--out", type=Path, default=ROOT / "dist")
    a.add_argument("--zip", action="store_true", help="also as one ZIP for a person")
    a.add_argument("--write-lock", type=Path, metavar="CACHES")
    args = a.parse_args()
    if args.write_lock:
        write_lock(args.write_lock)
        return 0
    bundle = args.out.resolve() / NAME
    if bundle.exists():
        raise SystemExit(f"{bundle} already exists")
    (bundle / "archives").mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="aai-app-packages-") as tmp:
        caches, entries = Path(tmp), []
        packages = npm(caches / "npm") + nuget(caches / "nuget-feed")
        for kind, folder in (("npm", "npm"), ("nuget-feed", "nuget-feed")):
            archive = bundle / "archives" / rb.CACHE_ARCHIVES[kind]
            entries.append({"kind": "cache", "cache": kind, "path": f"archives/{archive.name}", "seeded_from": "generated applications: aspnet", **rb._zip_dir(caches / folder, archive, rb.pr.CACHES[kind])})
    packages.sort(key=lambda p: (p["ecosystem"], p["name"].lower(), p["version"]))
    scan = ap.scan(packages, lambda url, dest: rb._fetch(url, dest))
    manifest = {"format": rb.FORMAT, "product": "AAI packages of generated ASP.NET Core applications", "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "target_os": "windows",
                "entries": entries, "stacks": ["aspnet"], "packages": packages, "licences": ap.licences(packages), "scan": scan,
                "note": "Built and tested with these packages alone, without internet, on Windows: .github/workflows/app-packages.yml."}
    text = json.dumps(manifest, indent=2).encode()
    (bundle / rb.MANIFEST).write_bytes(text)
    (bundle / (rb.MANIFEST + ".sha256")).write_text(f"{hashlib.sha256(text).hexdigest()}  {rb.MANIFEST}\n", encoding="utf-8")
    (bundle / "README.txt").write_bytes(("The npm and NuGet packages of ASP.NET Core applications made by AAI (Windows x64, no internet, no administrator rights)\r\n\r\n"
                                         "Unpack this folder in Downloads, on the Desktop, or beside the AAI folder. AAI finds it, checks every file and installs it.\r\n").encode())
    rb.verify_bundle(bundle)
    print(f"{bundle}: {len(packages)} packages; known weaknesses: {[(f['package'], f['version'], f['severity'], f['id']) for f in scan['findings']]}, look-up {scan['result']}")
    for point in rb.objections(manifest):
        print("A person has to accept: " + point)
    if args.zip:
        out = args.out / (NAME + ".zip")
        with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
            for f in sorted(p for p in bundle.rglob("*") if p.is_file()):
                z.write(f, f.relative_to(bundle.parent).as_posix())
        (args.out / (out.name + ".sha256")).write_text(f"{rb.pr._sha(out)}  {out.name}\n", encoding="utf-8")
        print(f"{out} {out.stat().st_size >> 20} MB")
    return 1 if rb.objections(manifest) else 0


if __name__ == "__main__":
    raise SystemExit(main())
