"""Install, start, back up, restore, upgrade and undo the real packages in an empty folder.

    python tools/installer_check.py --full NEW.zip [--old OLD.zip --upgrade UPGRADE_FOLDER]

--full     the full installer of this version: it is installed, started and stopped; on Windows also uninstalled, with the data kept.
--old      the full installers of earlier versions (one or more): each is installed, gets a project, a pipeline and a file, then the upgrade
           is applied, checked, undone, and the content is compared after each step.

Works on Windows (install.ps1) and Linux (install.sh). Nothing outside the temporary folder is changed, except the
Windows desktop and start menu entries that the installer always makes. Exits with 1 on the first difference."""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from http.cookiejar import CookieJar
from pathlib import Path

PASSWORD = "Install-Check-2026!"
WINDOWS = os.name == "nt"
KEPT = ("projects", "pipelines", "pipeline_stages", "users", "approvals")
SEED = r"""
import sys
import time
from pathlib import Path
from aai.app import Factory
from aai.config import load_settings
f = Factory(load_settings(Path(sys.argv[1])))
pid = f.orchestrator.create_project(name="Kept project", created_by="admin", automation_mode="fully_automatic")
f.pipelines.start(project_id=pid, request="A bus trip application", title="Kept pipeline", created_by="admin")
quiet = 0
while quiet < 3:  # the old AAI's own thread can still be writing the step that it has just started
    f.db.execute("UPDATE pipelines SET status='paused'")
    f.db.execute("UPDATE tasks SET status='succeeded'")
    f.db.execute("UPDATE pipeline_stages SET status='succeeded', message='signed off' WHERE seq<=5")
    time.sleep(0.5)
    done = f.db.query("SELECT id FROM pipeline_stages WHERE seq<=5 AND status='succeeded' AND message='signed off'")
    quiet = quiet + 1 if len(done) == 6 and not f.db.query("SELECT id FROM pipelines WHERE status<>'paused'") else 0
(f.orchestrator.workspace(pid) / "kept.txt").write_text("kept")
f.db.close()
"""


class Installed:
    def __init__(self, package: Path, where: Path, in_place: bool = False) -> None:
        """``in_place``: installed in the folder it was unpacked to. The Windows installer of 1.0.26 works only so."""
        unpacked = where / "package"
        with zipfile.ZipFile(package) as z:
            z.extractall(unpacked)
        source = next(unpacked.iterdir())
        self.root = source if in_place else where / "AAI_Software_Factory"
        env = {**os.environ, "AAI_ADMIN_PASSWORD": PASSWORD, "AAI_ADMIN_USER": "admin"}
        if WINDOWS:
            cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(source / "install.ps1"),
                   "-InstallDir", str(self.root), "-NoLaunch", "-AdminUser", "admin"]
        else:
            cmd = ["bash", str(source / "install.sh"), str(self.root)]
        # In the unpacked folder, like a person. In the source folder Python would start the source instead of the installed program.
        done = subprocess.run(cmd, env=env, cwd=source, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL)
        if done.returncode:
            raise SystemExit(f"Installation failed:\n{done.stdout[-3000:]}\n{done.stderr[-3000:]}")
        self.python = self.root / ("runtime/venv/Scripts/python.exe" if WINDOWS else "runtime/venv/bin/python")

    def aai(self, *args: str) -> str:
        done = subprocess.run([str(self.python), "-m", "aai", "--home", str(self.root / "home"), *args], cwd=self.root,
                              capture_output=True, text=True, errors="replace", timeout=600)
        if done.returncode:
            raise SystemExit(f"aai {' '.join(args)} failed:\n{done.stdout[-2000:]}\n{done.stderr[-2000:]}")
        return done.stdout

    def seed(self) -> None:
        subprocess.run([str(self.python), "-c", SEED, str(self.root / "home")], cwd=self.root, check=True)

    def start(self) -> str:
        subprocess.Popen([str(self.python), "-m", "aai", "--home", str(self.root / "home"), "launch", "--no-browser"],
                         cwd=self.root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(90):
            time.sleep(1)
            state = json.loads(self.aai("status"))
            if state.get("healthy"):
                return state["url"]
        raise SystemExit("AAI did not start")

    def sign_in(self) -> dict:
        """Sign in over HTTP like a browser; returns the version and the projects."""
        url = json.loads(self.aai("status"))["url"].rstrip("/")
        web = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(CookieJar()))
        login = urllib.request.Request(url + "/api/auth/login", json.dumps({"username": "admin", "password": PASSWORD}).encode(),
                                       {"Content-Type": "application/json"})
        web.open(login, timeout=30).read()
        return {"version": json.loads(web.open(url + "/api/health", timeout=30).read())["version"],
                "projects": [p["name"] for p in json.loads(web.open(url + "/api/projects", timeout=30).read())],
                "page": "<title>" in web.open(url + "/", timeout=30).read().decode()}

    def library(self) -> dict:
        """The manuals and videos that AAI brings: found, and a file really opens."""
        web = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(CookieJar()))
        url = json.loads(self.aai("status"))["url"].rstrip("/")
        web.open(urllib.request.Request(url + "/api/auth/login", json.dumps({"username": "admin", "password": PASSWORD}).encode(), {"Content-Type": "application/json"}), timeout=30).read()
        items = json.loads(web.open(url + "/api/library", timeout=60).read())["items"]
        manual = next((i for i in items if i["file"] == "user-manual.pdf"), None)
        return {"manuals": sum(i["file"] == "user-manual.pdf" for i in items), "videos": sum(i["kind"] == "video" for i in items),
                "opens": bool(manual) and web.open(f"{url}/api/library/{manual['id']}/file", timeout=60).read(5) == b"%PDF-"}

    def content(self) -> dict:
        con = sqlite3.connect(f"{(self.root / 'home/data/aai.db').as_uri()}?mode=ro", uri=True)
        try:
            out: dict = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in KEPT}
            out["signed off"] = con.execute("SELECT COUNT(*) FROM pipeline_stages WHERE message='signed off' AND status='succeeded'").fetchone()[0]
            out["database"] = con.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            con.close()
        out["file"] = [p.read_text() for p in (self.root / "home").rglob("kept.txt") if "backups" not in p.parts]
        return out


def explain(aai: Installed) -> None:
    """What AAI did in this folder: printed when the content is not what it was, because the folder is deleted afterwards."""
    con = sqlite3.connect(f"{(aai.root / 'home/data/aai.db').as_uri()}?mode=ro", uri=True)
    try:
        for query in ("SELECT id, status, created_at, updated_at FROM pipelines", "SELECT id, status, created_at, finished_at FROM tasks",
                      "SELECT seq, key, status, message FROM pipeline_stages ORDER BY seq LIMIT 14",
                      "SELECT ts, actor, action, target, details FROM audit ORDER BY id DESC LIMIT 25"):
            print("        " + query)
            for row in con.execute(query):
                print("          ", str(row)[:400])
    finally:
        con.close()
    log = aai.root / "home/logs/service.log"
    if log.is_file():
        print("        service.log", *log.read_text(encoding="utf-8", errors="replace").splitlines()[-60:], sep="\n          ", flush=True)


def expect(what: str, found: object, wanted: object) -> None:
    print(("OK      " if found == wanted else "WRONG   ") + what + ("" if found == wanted else f": {found!r}, not {wanted!r}"), flush=True)
    if found != wanted:
        raise SystemExit(1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--full", type=Path, required=True)
    ap.add_argument("--old", type=Path, nargs="+", default=[])
    ap.add_argument("--upgrade", type=Path)
    a = ap.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from aai import __version__ as new
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        fresh = Installed(a.full.resolve(), Path(tmp) / "fresh")
        print("Installed", a.full.name, flush=True)
        fresh.seed()
        fresh.start()
        expect("new installation: sign-in, version, project", fresh.sign_in(), {"version": new, "projects": ["Kept project"], "page": True})
        expect("new installation: manuals and videos", fresh.library(), {"manuals": 2, "videos": 6, "opens": True})
        before = fresh.content()
        backup = next(w for w in fresh.aai("backup").replace('"', " ").replace(",", " ").split() if w.endswith(".zip")).replace("\\\\", "\\")
        fresh.aai("stop")
        con = sqlite3.connect(fresh.root / "home/data/aai.db")
        con.execute("DELETE FROM pipeline_stages")
        con.commit()
        con.close()
        fresh.aai("restore", backup)
        expect("backup and restore bring everything back", fresh.content(), before)
        fresh.start()
        expect("sign-in after the restore", fresh.sign_in()["projects"], ["Kept project"])
        fresh.aai("stop")
        if WINDOWS:
            before = fresh.content()
            subprocess.run(["cmd", "/c", str(fresh.root / "UNINSTALL_AAI.cmd"), "/quiet"], capture_output=True, text=True, errors="replace", timeout=600, stdin=subprocess.DEVNULL)
            expect("uninstall: only the data is left", sorted(x.name for x in fresh.root.iterdir()), ["home"])
            expect("uninstall: the data is unchanged", fresh.content(), before)
        for package in a.old:
            earlier = re.search(r"_V([\d.]+)_", package.name)[1]
            old = Installed(package.resolve(), Path(tmp) / f"old-{earlier}", in_place=True)
            print("Installed", package.name, flush=True)
            old.seed()
            before = old.content()
            tool = [str(old.python), "-I", str(a.upgrade.resolve() / "patch_tool.py")]
            for step, version in (("apply", new), ("apply", new), ("rollback", earlier), ("apply", new)):
                done = subprocess.run([*tool, step, str(old.root)], cwd=a.upgrade.resolve(), capture_output=True, text=True, errors="replace", timeout=1200)
                print("\n".join("        " + ln for ln in done.stdout.splitlines()), flush=True)
                expect(f"{step}: exit code", done.returncode, 0)
                expect(f"{step}: sign-in, version, project", old.sign_in(), {"version": version, "projects": ["Kept project"], "page": True})
                if step == "apply":
                    expect(f"{step}: manuals and videos", old.library(), {"manuals": 2, "videos": 6, "opens": True})
                after = old.content()
                if after != before:
                    explain(old)
                expect(f"{step}: content kept", after, before)
            old.aai("stop")
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
