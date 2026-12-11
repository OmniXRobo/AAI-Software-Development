#!/usr/bin/env python3
"""Create an isolated AAI source development environment; no administrator needed."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

def main():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--wheelhouse", type=Path, help="Approved offline Python wheel directory")
    mode.add_argument("--online", action="store_true", help="Explicitly allow pip to obtain dependencies on a connected development machine")
    p.add_argument("--home", type=Path, help="AAI data directory; defaults to a new source-local home")
    a=p.parse_args()
    root=Path(__file__).resolve().parents[1]
    if sys.version_info[:2] != (3,12):
        p.error("Use Python 3.12, as in the original Windows installer")
    home=(a.home or root/"home").resolve()
    venv=root/"runtime/venv"
    if a.wheelhouse and not a.wheelhouse.is_dir():
        p.error("Wheelhouse does not exist")
    offline=["--no-index","--find-links",str(a.wheelhouse.resolve())] if a.wheelhouse else []
    subprocess.run([sys.executable,"-m","venv",str(venv)],check=True)
    py=venv/("Scripts/python.exe" if os.name=="nt" else "bin/python")
    def pip(*args): subprocess.run([str(py),"-m","pip","install",*offline,*args],check=True,cwd=root)
    pip("setuptools>=61","wheel")
    pip("-r",str(root/"requirements.txt"))
    pip("--no-deps","--no-build-isolation","-e",str(root))
    subprocess.run([str(py),"-m","aai","--home",str(home),"init"],check=True)
    print(f"Source setup ready. Create admin: {py} -m aai --home {home} create-admin")
    print(f"Launch: {py} -m aai --home {home} serve")
if __name__=="__main__":main()
