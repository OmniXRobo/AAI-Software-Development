"""Build AAI_Software_Factory_V1.0_Master_Installer.zip on an internet-connected build machine.

    python installer/build_installer.py [--target win_amd64|manylinux2014_x86_64] [--python-version 3.12]
                                        [--runtime-nupkg path/to/python.3.12.x.nupkg | --no-runtime]
                                        [--out dist]

Steps (all output is verified, nothing is downloaded at install time):
1. Build the AAI wheel from this source tree.
2. Download the exact pinned dependency wheels for the target platform (binary only).
3. Optionally add a portable CPython runtime (NuGet "python" package for Windows x64), so the
   target PC needs no Python and no administrator rights.
4. Copy install/start/stop/restart/validate/backup/restore/uninstall scripts, configuration
   templates and documentation.
5. Write MANIFEST.json (SHA-256 of every file), SBOM.json (CycloneDX-style, from wheel metadata),
   and zip everything.
"""

from __future__ import annotations

import argparse
import email.parser
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from aai import __version__  # noqa: E402

PACKAGE_NAME = "AAI_Software_Factory_V1.0_Master_Installer"
INSTALL_DIR = "AAI_Software_Factory"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True)


def wheel_metadata(wheel: Path) -> dict[str, str]:
    with zipfile.ZipFile(wheel) as z:
        name = next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))
        msg = email.parser.Parser().parsestr(z.read(name).decode("utf-8", "replace"))
    lic = msg.get("License-Expression") or msg.get("License") or ""
    classifiers = [c.split("::")[-1].strip() for c in msg.get_all("Classifier", []) if c.startswith("License ::")]
    if not lic or len(lic) > 80:
        lic = ", ".join(classifiers) or (lic[:80] + "..." if lic else "UNKNOWN - review")
    return {"name": msg["Name"], "version": msg["Version"], "license": lic, "homepage": msg.get("Home-page") or ""}


def make_ico(path: Path) -> None:
    """Write a 64x64 product icon (.ico with embedded PNG) without third-party libraries."""
    import struct
    import zlib

    w = h = 64
    rows = []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            r, g, b, a = 11, 61, 145, 255  # navy
            corner = min(x, w - 1 - x) < 8 and min(y, h - 1 - y) < 8 and \
                ((min(x, w - 1 - x) - 8) ** 2 + (min(y, h - 1 - y) - 8) ** 2) > 64
            if corner:
                a = 0
            if (x - 47) ** 2 + (y - 17) ** 2 <= 30:
                r, g, b = 34, 211, 238  # cyan dot
            # stylised "A"
            cx = 26
            if 14 <= y <= 50 and abs(abs(x - cx) - (y - 14) * 0.33) < 2.6:
                r, g, b = 255, 255, 255
            if 36 <= y <= 39 and abs(x - cx) < (y - 14) * 0.33:
                r, g, b = 255, 255, 255
            row += bytes([r, g, b, a])
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + \
        chunk(b"IDAT", raw) + chunk(b"IEND", b"")
    ico = struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(png), 22) + png
    path.write_bytes(ico)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default="win_amd64")
    ap.add_argument("--python-version", default="3.12")
    ap.add_argument("--runtime-nupkg", type=Path, help="NuGet 'python' package to bundle as the app-local runtime")
    ap.add_argument("--no-runtime", action="store_true")
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    args = ap.parse_args()

    stage = args.out / "stage" / INSTALL_DIR
    if stage.parent.exists():
        shutil.rmtree(stage.parent)
    (stage / "wheels").mkdir(parents=True)

    # 1. AAI wheel
    run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "-w", str(stage / "wheels"),
         str(ROOT)])
    # 2. dependency wheels for the target platform
    # Linux: newer wheels (e.g. greenlet) are only published with glibc 2.28 tags, so accept those too.
    platforms = [args.target] + (["manylinux_2_28_x86_64"] if args.target.startswith("manylinux") else [])
    plat_args = [a for p in platforms for a in ("--platform", p)]
    run([sys.executable, "-m", "pip", "download", "--only-binary=:all:", *plat_args,
         "--python-version", args.python_version, "--implementation", "cp", "-r", str(ROOT / "requirements.txt"),
         "-d", str(stage / "wheels")])
    # pip evaluates environment markers for the BUILD machine, so Windows-only dependencies of the
    # pinned packages (keyring -> pywin32-ctypes, click -> colorama) are added explicitly.
    if args.target.startswith("win"):
        run([sys.executable, "-m", "pip", "download", "--only-binary=:all:", "--platform", args.target,
             "--python-version", args.python_version, "--implementation", "cp", "--no-deps",
             "pywin32-ctypes==0.2.3", "colorama==0.4.6", "-d", str(stage / "wheels")])
    # 3. portable runtime
    runtime_note = "not bundled: the installer uses an existing Python 3.11+ on the PC"
    if args.runtime_nupkg and not args.no_runtime:
        with zipfile.ZipFile(args.runtime_nupkg) as z:
            for name in z.namelist():
                if name.startswith("tools/") and not name.endswith("/"):
                    dest = stage / "runtime" / "python" / name[len("tools/"):]
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(z.read(name))
        runtime_note = f"bundled from {args.runtime_nupkg.name} (sha256 {sha256(args.runtime_nupkg)})"
    # 4. scripts, config, docs
    for item in (ROOT / "installer" / "scripts").iterdir():
        shutil.copy2(item, stage / item.name)
    (stage / "config").mkdir()
    shutil.copy2(ROOT / "config" / "aai.example.json", stage / "config" / "aai.example.json")
    shutil.copytree(ROOT / "docs", stage / "docs")
    for f in ("README.md", "requirements.txt"):
        shutil.copy2(ROOT / f, stage / f)
    make_ico(stage / "aai.ico")
    # 5. SBOM + manifest
    components = [wheel_metadata(w) | {"file": w.name, "sha256": sha256(w)} for w in sorted((stage / "wheels").glob("*.whl"))]
    sbom = {"bomFormat": "CycloneDX-like", "specVersion": "1.5-subset",
            "metadata": {"component": {"name": "AAI Software Factory", "version": __version__},
                         "timestamp": datetime.now(timezone.utc).isoformat(), "target": args.target,
                         "python": args.python_version, "runtime": runtime_note},
            "components": components}
    (stage / "SBOM.json").write_text(json.dumps(sbom, indent=2), encoding="utf-8")
    files = {p.relative_to(stage).as_posix(): sha256(p) for p in sorted(stage.rglob("*")) if p.is_file()}
    manifest = {"product": "AAI Software Factory", "version": __version__, "package": f"{PACKAGE_NAME}.zip",
                "built": datetime.now(timezone.utc).isoformat(), "target": args.target, "python": args.python_version,
                "files": files}
    (stage / "MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    args.out.mkdir(parents=True, exist_ok=True)
    zip_path = args.out / f"{PACKAGE_NAME}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                z.write(p, f"{INSTALL_DIR}/{p.relative_to(stage).as_posix()}")
    (args.out / f"{PACKAGE_NAME}.zip.sha256").write_text(f"{sha256(zip_path)}  {zip_path.name}\n")
    print(f"Built {zip_path} ({zip_path.stat().st_size // 1024} KB, {len(files)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
