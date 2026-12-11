#!/usr/bin/env python3
"""Apply only the consolidated application source changes. Dry-run by default."""
import argparse
import hashlib
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
def sha(data):
    return hashlib.sha256(data).hexdigest()
def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("target", type=Path, help="Existing aai package folder (not its parent)")
    ap.add_argument("--apply", action="store_true", help="Write changes after validation; stop workers first")
    ap.add_argument("--backup-dir", type=Path, help="New external backup folder; defaults to sibling timestamped folder")
    args = ap.parse_args()
    target = args.target.resolve()
    if not (target / "__init__.py").is_file() or not (target / "web/server.py").is_file():
        ap.error("target is not an AAI source package")
    manifest = json.loads((PACKAGE / "consolidated_patch.json").read_text())
    changes, errors = [], []
    for rel, hashes in manifest["files"].items():
        src = PACKAGE / "aai" / rel
        dst = target / rel
        if not dst.resolve().is_relative_to(target) or any(p.is_symlink() for p in [dst,*dst.parents] if p != target and p.is_relative_to(target)):
            errors.append(f"unsafe target: {rel}")
            continue
        new = src.read_bytes()
        if sha(new) != hashes["final"]:
            errors.append(f"package corruption: {rel}")
            continue
        old = dst.read_bytes() if dst.exists() else None
        digest = sha(old) if old is not None else None
        if digest == hashes["final"]:
            continue
        if digest not in hashes["approved_predecessors"]:
            errors.append(f"unknown predecessor: {rel} ({digest})")
            continue
        changes.append((rel, dst, old, new))
    if errors:
        raise SystemExit("No writes. Review conflicts with cloud developer:\n" + "\n".join(errors))
    print(f"{len(changes)} files need updating; all predecessors and final files verified.")
    if not args.apply or not changes:
        print("Dry run only." if not args.apply else "Already updated.")
        return
    backup = (args.backup_dir or target.parent / ("aai-source-backup-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))).resolve()
    if backup.is_relative_to(target) or backup.is_relative_to(PACKAGE):
        ap.error("backup directory must be external to target and package")
    backup.mkdir(parents=True, exist_ok=False)
    for rel, _, old, _ in changes:
        if old is not None:
            atomic(backup / "original" / rel, old)
    (backup / "restore.json").write_text(json.dumps({"target": str(target), "files": [{"path": r, "old": sha(o) if o is not None else None, "new":sha(n)} for r,_,o,n in changes]},indent=2))
    written = []
    try:
        for rel, dst, old, new in changes:
            current = dst.read_bytes() if dst.exists() else None
            if current != old:
                raise RuntimeError(f"Target changed concurrently: {rel}")
            atomic(dst,new)
            written.append((dst,old))
            if dst.read_bytes() != new:
                raise RuntimeError(f"Readback mismatch: {rel}")
    except BaseException:
        for dst,old in reversed(written):
            if old is None:
                dst.unlink(missing_ok=True)
            else:
                atomic(dst,old)
        raise
    print(f"Updated {len(changes)} files. Backup: {backup}")

if __name__ == "__main__":
    main()
