"""Make AAI_V<version>_Complete_Windows_Server.zip: AAI and everything it needs for an empty Windows server, except Ollama and the AI
model, which setup_vps.ps1 downloads from their publisher.

    python installer/vps/build_vps.py --aai FULL_INSTALLER.zip --java JAVA_NODE.zip --dotnet DOTNET.zip --app-packages DIR_OR_ZIP
                                      --git MinGit.zip --out DIR [--folder-only]

The three packages of tools are transfer bundles of aai/harness/runtime_bundle.py (ZIP or folder). The debuggers come from the repository."""
from __future__ import annotations

import argparse
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "installer"), str(ROOT / "installer" / "upgrade")]
from aai import __version__  # noqa: E402
from build_installer import sha256, windows_text  # noqa: E402
from build_upgrade import DEBUGGERS  # noqa: E402

GIT_SHA256 = "e3ea2944cea4b3fabcd69c7c1669ef69b1b66c05ac7806d81224d0abad2dec31"  # MinGit 2.55.0.2, 64-bit


def part(source: Path, dest: Path) -> None:
    if source.is_file():
        shutil.copyfile(source, dest)
        return
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_STORED, allowZip64=True) as z:  # its archives are packed already
        for f in sorted(source.rglob("*")):
            if f.is_file():
                z.write(f, f"{source.name}/{f.relative_to(source).as_posix()}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("aai", "java", "dotnet", "app-packages", "git", "out"):
        ap.add_argument(f"--{name}", type=Path, required=True)
    ap.add_argument("--folder-only", action="store_true")
    a = ap.parse_args()
    if sha256(a.git) != GIT_SHA256:
        raise SystemExit(f"{a.git.name} is not the expected MinGit")
    name = f"AAI_V{__version__}_Complete_Windows_Server"
    stage = a.out / name
    shutil.rmtree(stage, ignore_errors=True)
    parts = stage / "parts"
    parts.mkdir(parents=True)
    for source, dest in ((a.aai, "aai"), (a.java, "java_node"), (a.dotnet, "dotnet"), (a.app_packages, "app_packages")):
        part(source, parts / f"{dest}.zip")
    shutil.copyfile(a.git, parts / a.git.name)
    shutil.copytree(ROOT / DEBUGGERS, parts / "debuggers")
    sums = [f"{sha256(f)}  {f.relative_to(parts).as_posix()}" for f in sorted(parts.rglob("*")) if f.is_file()]
    (parts / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="ascii", newline="\n")
    for f in ("SETUP_VPS.cmd", "README.txt"):
        (stage / f).write_bytes(windows_text(HERE / f).replace(b"{version}", __version__.encode()))
    for f in ("setup_vps.ps1", "use_model.py"):
        shutil.copyfile(HERE / f, stage / f)
    if not a.folder_only:
        file = a.out / f"{name}.zip"
        with zipfile.ZipFile(file, "w", zipfile.ZIP_STORED) as z:
            for f in sorted(stage.rglob("*")):
                if f.is_file():
                    z.write(f, f"{name}/{f.relative_to(stage).as_posix()}")
        (a.out / f"{file.name}.sha256").write_text(f"{sha256(file)}  {file.name}\n")
        print(f"Built {file} ({file.stat().st_size >> 20} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
