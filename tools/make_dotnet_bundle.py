"""Make AAI_Portable_Runtime_DotNet_Windows_x64: the .NET SDK and common NuGet packages for a PC without internet or
administrator rights. Run it on a connected machine (any OS, Python 3.12, no .NET needed):

    python tools/make_dotnet_bundle.py --out DIR

* The SDK is Microsoft's own win-x64 build, taken from the layers of Microsoft's official SDK image on
  mcr.microsoft.com. The image is pinned by digest and every layer is checked against it.
* The packages in tools/dotnet_packages.lock come from nuget.org and are checked against the SHA-256 in that file. They
  go into the SDK's own ``library-packs`` folder, which every restore uses as a package source.
* One file is added to the SDK's two import folders: a package server that cannot be reached is a warning, not an error.

The result is an ordinary transfer bundle: AAI 1.0.25 and later verify and install it (aai/harness/runtime_bundle.py).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import io
import json
import sys
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from aai.harness import runtime_bundle as rb  # noqa: E402

NAME = "AAI_Portable_Runtime_DotNet_Windows_x64"
SDK = "8.0.428"
IMAGE = "https://mcr.microsoft.com/v2/dotnet/sdk"
IMAGE_TAG = f"{SDK}-nanoserver-ltsc2022"
IMAGE_DIGEST = "sha256:3c8ddd59fe87cf0cfb6f06037dbd66afaa4c4e7aadbd77663420a3c80e001e7c"
# The image's own layers that hold C:\Program Files\dotnet: host and runtime, ASP.NET Core, SDK (in that order).
LAYERS = ("sha256:cb71bcf34ab1313d1b80f9b5dadc5d6a7b798916f1ed71c6817265c6d2fcc840",
          "sha256:498b683826c0553f08413eb8eccc5c965ea90207a44aa77220b56edc018ab4d3",
          "sha256:248030afcee5ad8097107bdb8e1723cd6b70f93e04f00b410c77a44e9ac21cee")
PREFIX = "Files/Program Files/dotnet/"
LOCK = Path(__file__).with_name("dotnet_packages.lock")
# Once for a project and once for a solution file: a restore takes these settings from what it was started with.
OFFLINE_PROPS = (f"sdk/{SDK}/Current/Imports/Microsoft.Common.props/ImportBefore/AAI.Offline.props",
                 f"sdk/{SDK}/Current/SolutionFile/ImportBefore/AAI.Offline.props")
PROPS = """<Project>
  <!-- Added by the AAI offline package; not part of Microsoft's SDK. This PC has no internet: NuGet packages come from
       the library-packs folder of this SDK. A package server that cannot be reached is a warning, not an error, and a
       request for a version that is not here may use the next newer one that is. -->
  <PropertyGroup>
    <RestoreIgnoreFailedSources Condition="'$(RestoreIgnoreFailedSources)' == ''">true</RestoreIgnoreFailedSources>
    <NuGetAudit Condition="'$(NuGetAudit)' == ''">false</NuGetAudit>
    <WarningsNotAsErrors>$(WarningsNotAsErrors);NU1603;NU1801</WarningsNotAsErrors>
  </PropertyGroup>
</Project>
"""
CONTENTS = "58a78bd0c2edcec4d361c2a66db62caed71250335a9c442cf1ed09d89a8e2cd1"  # contents_digest() of the released package
DATE = (2026, 12, 24, 0, 0, 0)  # fixed, so the same input gives the same archive


def get(url: str, sha256: str, accept: str = "*/*") -> bytes:
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "aai-runtime-bundle/1", "Accept": accept})
            with urllib.request.urlopen(req, timeout=60) as r:  # nosec B310 - fixed https origins
                data = r.read()
            break
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
    if hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit(f"SHA-256 mismatch: {url}")
    return data


def sdk_files() -> dict[str, bytes]:
    manifest = json.loads(get(f"{IMAGE}/manifests/{IMAGE_DIGEST}", IMAGE_DIGEST.split(":")[1],
                              "application/vnd.docker.distribution.manifest.v2+json"))
    listed = [layer["digest"] for layer in manifest["layers"]]
    if [d for d in listed if d in LAYERS] != list(LAYERS):
        raise SystemExit("The image does not hold the expected layers")
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        blobs = list(pool.map(lambda d: get(f"{IMAGE}/blobs/{d}", d.split(":")[1]), LAYERS))
    files: dict[str, bytes] = {}
    for blob in blobs:  # a later layer replaces a file of an earlier one, as in the image
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
            for m in tar:
                if not m.name.startswith(PREFIX) or m.isdir():
                    continue
                if not m.isfile() or "/.wh." in m.name:
                    raise SystemExit("Unexpected entry in the image: " + m.name)
                files[m.name[len(PREFIX):]] = tar.extractfile(m).read()  # type: ignore[union-attr]
    return files


def packages() -> dict[str, bytes]:
    rows = [line.split() for line in LOCK.read_text(encoding="utf-8").splitlines() if line]

    def one(row: list[str]) -> tuple[str, bytes]:
        sha, name, version = row
        file = f"{name}.{version}.nupkg"
        return f"library-packs/{file}", get(f"https://api.nuget.org/v3-flatcontainer/{name}/{version}/{file}", sha)

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        return dict(pool.map(one, rows))


def contents_digest(files: dict[str, bytes]) -> str:
    """One hash over every file name and content, the same on every OS (a ZIP's own bytes depend on the zlib used)."""
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(f"{hashlib.sha256(files[name]).hexdigest()} {name}\n".encode())
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    bundle = a.out / NAME
    if bundle.exists():
        raise SystemExit(f"{bundle} already exists")
    files = sdk_files() | packages()
    files |= {name: PROPS.encode() for name in OFFLINE_PROPS}
    digest = contents_digest(files)
    if digest != CONTENTS:
        raise SystemExit(f"The contents are {digest}, not the released {CONTENTS}; after a wanted change, update CONTENTS")
    (bundle / "archives").mkdir(parents=True)
    archive = bundle / "archives" / f"dotnet-sdk-{SDK}-win-x64-offline.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, DATE)
            info.compress_type = zipfile.ZIP_STORED if name.endswith(".nupkg") else zipfile.ZIP_DEFLATED
            z.writestr(info, files[name])
    n = sum(1 for f in files if f.startswith("library-packs/"))
    manifest = {
        "format": rb.FORMAT, "created": "2026-12-24", "target_os": "windows", "arch": "x64",
        "note": f"Microsoft .NET SDK {SDK} with {n} NuGet packages for builds without internet. Contents SHA-256: {digest}",
        "entries": [{
            "kind": "tool", "group": "dotnet", "name": ".NET SDK 8 with offline packages", "version": SDK,
            "path": f"archives/{archive.name}", "size": archive.stat().st_size, "sha256": rb.pr._sha(archive),
            "origin": f"{IMAGE}:{IMAGE_TAG}@{IMAGE_DIGEST} and nuget.org (tools/dotnet_packages.lock)",
            "licence": "LICENSE.txt and ThirdPartyNotices.txt in the archive; each NuGet package names its own licence",
        }],
    }
    text = json.dumps(manifest, indent=2).encode()
    (bundle / rb.MANIFEST).write_bytes(text)
    (bundle / (rb.MANIFEST + ".sha256")).write_text(f"{hashlib.sha256(text).hexdigest()}  {rb.MANIFEST}\n", encoding="utf-8")
    (bundle / "README.txt").write_bytes(
        (f".NET SDK {SDK} for AAI (Windows x64, no internet, no administrator rights)\r\n\r\n"
         "1. Unpack this folder in Downloads, on the Desktop, or beside the AAI folder.\r\n"
         "2. In AAI, press Retry on the blocked stage. AAI checks the files and installs them; allow a few minutes.\r\n\r\n"
         "Or by hand, in the AAI folder:  RUNTIME_MANAGER.cmd install-bundle <this folder>\r\n").encode())
    rb.verify_bundle(bundle)
    print(f"{bundle}\nfiles {len(files)}, packages {n}, contents {digest}")
    out = a.out / (NAME + ".zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for f in sorted(p for p in bundle.rglob("*") if p.is_file()):
            z.write(f, f.relative_to(a.out).as_posix())
    sha = rb.pr._sha(out)
    (a.out / (out.name + ".sha256")).write_text(f"{sha}  {out.name}\n", encoding="utf-8")
    print(f"{out} {out.stat().st_size / 2**20:.0f} MB sha256 {sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
