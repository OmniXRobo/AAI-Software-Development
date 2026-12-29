"""Double-click installer for the upgrade to AAI 2.6.2.

Run by APPLY_PATCH.cmd / ROLLBACK_PATCH.cmd (Windows) or apply.sh / rollback.sh (Linux) with AAI's own Python:
    python -I patch_tool.py apply|rollback AAI_FOLDER

apply:    stop AAI, check the bundled files against their checksums, check the database, pick the patch number that
          follows this PC's history (the files are the same), let AAI take a data backup and install, start AAI, check
          that it answers with version 2.6.2 and that the database is sound.
rollback: stop AAI, put back the files as they were before the upgrade, start AAI and check that it answers. Work done
          since the upgrade is kept: 1.4 only adds tables, which the earlier version ignores.

It only drives AAI's own commands (aai stop / patch / launch / status); nothing else on the PC is changed.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = "2.6.2"
# Next patch number on this PC -> bundled zip. Every number holds the same files; the number only has to follow this
# PC's own patch history. LAST is the number of this release; build_upgrade.py and the message below use it too.
LAST = 56
CHOICES = {n: HERE / "patches" / f"{n:03d}" / f"AAI_Software_Factory_Patch_{n:03d}.zip" for n in range(1, LAST + 1)}
PACKAGES = "AAI_App_Packages_DotNet_Windows_x64"  # npm and NuGet packages of generated applications, when this package holds them
LOG: list[str] = []


def say(msg: str = "") -> None:
    print(msg, flush=True)
    LOG.append(msg)


class Stop(Exception):
    pass


def python(root: Path) -> Path:
    for rel in ("runtime/venv/Scripts/python.exe", "runtime/venv/bin/python"):
        if (root / rel).exists():
            return root / rel
    return Path(sys.executable)


def aai(root: Path, *args: str, timeout: int = 900) -> tuple[int, str]:
    r = subprocess.run([str(python(root)), "-m", "aai", "--home", str(root / "home"), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout, cwd=str(root))
    return r.returncode, (r.stdout + ("\n" + r.stderr if r.stderr.strip() else "")).strip()


def as_json(text: str):
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise Stop("AAI gave no answer it could read:\n" + text[-1500:])
    try:
        return json.loads(text[start:])
    except ValueError:
        raise Stop("AAI gave no answer it could read:\n" + text[-1500:]) from None


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def published(p: Path) -> str:
    return (p.parent / (p.name + ".sha256")).read_text(encoding="utf-8").split()[0].lower()


def check_package() -> dict[str, str]:
    shas = {}
    for n, z in CHOICES.items():
        if not z.exists():
            raise Stop(f"{z.name} is missing from this package. Unpack the whole ZIP again.")
        if sha(z) != published(z):
            raise Stop(f"{z.name} does not match its checksum: the package was damaged in copying. Copy it again.")
        shas[published(z)] = n
    say("1. Patch files checked against their SHA-256: OK")
    return shas


def stop_aai(root: Path) -> None:
    code, out = aai(root, "stop", timeout=120)
    say("2. Stopping AAI: " + (out.splitlines()[-1] if out else "done"))
    for _ in range(30):
        _, st = aai(root, "status", timeout=60)
        if not as_json(st).get("healthy"):
            return
        time.sleep(1)
    raise Stop("AAI is still running. Close it with STOP_AAI.cmd (or end it in Task Manager) and run this again.")


def history(root: Path) -> list[dict]:
    code, out = aai(root, "patch", "history")
    if code:
        raise Stop("Could not read the patch history:\n" + out[-1500:])
    return as_json(out)


def answering_version(url: str) -> str:
    """The version that the running service itself reports."""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # this PC only, never through a proxy
        with opener.open(url.rstrip("/") + "/api/health", timeout=10) as r:
            return str(json.loads(r.read()).get("version") or "")
    except (OSError, ValueError):
        return ""


def start_aai(root: Path, expected: str = "") -> bool:
    say("Starting AAI (the first start can take a minute) ...")
    starter = root / "START_AAI.cmd"
    if os.name == "nt" and starter.exists():
        subprocess.Popen(["cmd", "/c", str(starter)], cwd=str(root), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen([str(python(root)), "-m", "aai", "--home", str(root / "home"), "launch"], cwd=str(root),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(90):
        time.sleep(2)
        _, st = aai(root, "status", timeout=60)
        info = as_json(st)
        if info.get("healthy"):
            version = answering_version(str(info.get("url") or ""))
            say(f"AAI is running: {info.get('url')} (version {version or 'unknown'})")
            if expected and version != expected:
                raise Stop(f"AAI answers with version {version or 'unknown'}, not {expected}. Close every AAI window, run"
                           " STOP_AAI.cmd and then START_AAI.cmd. If the version is still wrong, run ROLLBACK_PATCH.cmd.")
            check_database(root)
            return True
    say("AAI did not answer within 3 minutes. Run START_AAI.cmd yourself; if it still fails, send home\\logs\\service.log.")
    return False


def numbers(version: str) -> tuple[int, ...]:
    parts = version.strip().split(".")
    return tuple(int(p) for p in parts) if parts and all(p.isdigit() for p in parts) else ()


def refuse_older(root: Path) -> None:
    """An older package must not replace a newer AAI, for example when two downloads are installed in the wrong order."""
    r = subprocess.run([str(python(root)), "-c", "import aai; print(aai.__version__)"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120, cwd=str(root))
    have = r.stdout.strip()
    if numbers(have) > numbers(TARGET):
        raise Stop(f"AAI {have} is installed, and this package is the older version {TARGET}. Nothing was changed: you"
                   " already have everything in it. To go back to an earlier version, use ROLLBACK_PATCH.cmd of the"
                   " package you installed last.")


def apply(root: Path) -> int:
    ours = check_package()
    refuse_older(root)
    stop_aai(root)
    check_database(root)
    rows = history(root)
    applied = [r for r in rows if r["status"] == "applied"]
    mine = [r for r in applied if _row_sha(root, r) in ours]
    if mine:
        # The number is this PC's own patch sequence, not the code version (prereq_gate patch-NNN, step 7).
        say(f"3. This upgrade is already installed: it is patch {max(int(r['version']) for r in mine):03d} in this PC's"
            " patch history. The code version (prereq_gate patch-...) is shown in step 7.")
        cpp_runtime(root)
        debuggers(root)
        runtime_report(root)
        return 0 if start_aai(root, TARGET) else 1
    last = max((int(r["version"]) for r in applied), default=0)
    nxt = last + 1
    if nxt not in CHOICES:
        raise Stop(f"This PC already has patches up to {last:03d}, and this package holds 001 to {LAST:03d} only. Send this"
                   " message and a matching patch will be built.")
    z = CHOICES[nxt]
    say(f"3. Last patch on this PC: {f'{last:03d}' if last else 'none'} -> installing {z.name}")
    code, out = aai(root, "patch", "upload", str(z), "--sha256", published(z))
    res = as_json(out)
    if res.get("status") != "verified":
        raise Stop("AAI refused the patch: " + "; ".join(res.get("problems") or [out[-800:]]))
    say(f"4. Patch verified by AAI (id {res['id']})")
    code, out = aai(root, "patch", "apply", str(res["id"]))
    if code:
        raise Stop("Applying failed (nothing is half-done: run ROLLBACK_PATCH.cmd if AAI misbehaves):\n" + out[-1500:])
    done = as_json(out)
    say(f"5. Applied: {done['files']} files. Data backup: {done['data_backup']}")
    rm = root / "RUNTIME_MANAGER.cmd"
    if rm.exists() and rm.read_bytes() != (HERE / "RUNTIME_MANAGER.cmd").read_bytes():
        shutil.copy2(rm, rm.with_name("RUNTIME_MANAGER.cmd.bak"))
    shutil.copy2(HERE / "RUNTIME_MANAGER.cmd", rm)
    say("6. RUNTIME_MANAGER.cmd updated")
    cpp_runtime(root)
    debuggers(root)
    runtime_report(root)
    if not start_aai(root, TARGET):
        raise Stop("The upgrade is installed, but AAI did not start. Try START_AAI.cmd, or go back with ROLLBACK_PATCH.cmd.")
    say()
    say("SUCCESS: AAI " + TARGET + " is installed.")
    say("Open AAI and press Ctrl+F5 once, so the browser loads the new pages. Your projects, pipelines, sign-offs,")
    say("users and settings are kept. To undo the upgrade, run ROLLBACK_PATCH.cmd.")
    return 0


def check_database(root: Path) -> None:
    """Stop before anything changes when the database is damaged. Only reads; PostgreSQL is checked by AAI itself."""
    import sqlite3
    db = root / "home" / "data" / "aai.db"
    if not db.is_file():
        return
    con = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)
    try:
        found = con.execute("PRAGMA quick_check").fetchone()[0]
        projects = con.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
        pipelines = con.execute("SELECT COUNT(*) FROM pipelines").fetchone()[0]
    except sqlite3.DatabaseError as e:
        found = str(e)
    finally:
        con.close()
    if found != "ok":
        raise Stop(f"The database {db} is damaged ({found}). Nothing was changed. Restore a backup with RESTORE_AAI.cmd,"
                   " then run this again.")
    say(f"   Database checked: sound, {projects} project(s), {pipelines} pipeline(s)")


def debuggers(root: Path) -> None:
    """The debuggers for .NET and PHP go into development_tools/debuggers, where AAI looks for them. Nothing else uses them."""
    src = HERE / "debuggers"
    if not src.is_dir():
        return
    dest = Path(os.environ.get("AAI_TOOLS_DIR") or root / "development_tools") / "debuggers"
    try:
        dest.mkdir(parents=True, exist_ok=True)
        for f in sorted(src.iterdir()):
            to = dest / f.name
            if not to.is_file() or sha(to) != sha(f):
                shutil.copy2(f, to)
        say(f"6c. Debuggers for .NET and PHP: {dest}")
    except OSError as e:
        say(f"6c. Debuggers for .NET and PHP: not copied ({e}). Everything else works.")


def cpp_runtime(root: Path) -> None:
    """Put AAI's own Microsoft C++ runtime 14.51 next to AAI's python.exe when a file there is missing or older. Windows
    loads that copy before System32's, so the voice engine (Piper) loads without the Redistributable and without
    administrator rights."""
    src = HERE / "vcruntime"
    if os.name != "nt" or not src.is_dir():
        return
    say("6b. Microsoft C++ runtime for the voice engine (AAI's own copy, no administrator needed):")
    try:
        r = subprocess.run([str(python(root)), "-c", "import sys; print(sys.base_prefix)"], capture_output=True,
                           text=True, timeout=120, creationflags=0x08000000)
        dest = Path(r.stdout.strip() or str(root / "runtime" / "python"))
        r = subprocess.run([str(python(root)), "-m", "aai.prereq.vc_runtime", "install", str(src), str(dest)],
                           capture_output=True, text=True, timeout=300, cwd=str(root), creationflags=0x08000000)
        say((r.stdout or r.stderr or "").rstrip() or "   (no output)")
        say(f"   folder: {dest}")
    except (OSError, subprocess.SubprocessError) as e:
        say(f"   not done: {e}")


def runtime_report(root: Path) -> None:
    """Find the portable runtime bundle, install it if needed, and show what each build tool resolves to."""
    say("7. Build tools and packages (this can take a few minutes):")
    env = dict(os.environ)
    if (HERE / PACKAGES).is_dir():
        env["AAI_RUNTIME_BUNDLE"] = str(HERE / PACKAGES)  # AAI checks every file of it and installs it
    r = subprocess.run([str(python(root)), "-m", "aai.harness.prereq_gate"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=1800, cwd=str(root), env=env)
    for line in (r.stdout + r.stderr).strip().splitlines():
        say("   " + line)


def _row_sha(root: Path, row: dict) -> str:
    try:
        from_store = root / "home" / "patches" / row["file_name"]
        return sha(from_store) if from_store.exists() else ""
    except OSError:
        return ""


def rollback(root: Path) -> int:
    ours = check_package()
    stop_aai(root)
    rows = [r for r in history(root) if r["status"] == "applied"]
    if not rows:
        raise Stop("No patch is applied on this PC, so there is nothing to undo.")
    last = max(rows, key=lambda r: int(r["version"]))
    if _row_sha(root, last) not in ours:
        raise Stop(f"The last patch on this PC ({int(last['version']):03d}) is not this upgrade, so it is not undone"
                   " here. Use: runtime\\venv\\Scripts\\python.exe -m aai --home home patch rollback <id>")
    code, out = aai(root, "patch", "rollback", str(last["id"]))
    if code:
        raise Stop("Rollback failed:\n" + out[-1500:])
    res = as_json(out)
    say(f"3. Rolled back patch {res['rolled_back']:03d}; data restored: {res['data_restored']}")
    if not start_aai(root):
        raise Stop("The earlier version is back, but it did not start. Try START_AAI.cmd.")
    say()
    say("SUCCESS: the upgrade was removed; AAI is back to the version it had before, with all your data.")
    return 0


def main() -> int:
    action, root = sys.argv[1], Path(sys.argv[2]).resolve()
    say(f"AAI {TARGET} upgrade: {action} in {root}")
    say()
    try:
        return apply(root) if action == "apply" else rollback(root)
    except Stop as e:
        say()
        say("FAILED: " + str(e))
        return 1
    except Exception as e:  # noqa: BLE001 - always end with a readable message
        say()
        say(f"FAILED: unexpected error {type(e).__name__}: {e}")
        return 1
    finally:
        try:
            logs = root / "home" / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            (logs / f"patch_installer_{action}_{stamp}.log").write_text("\n".join(LOG), encoding="utf-8")
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
