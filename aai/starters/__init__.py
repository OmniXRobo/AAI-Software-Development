"""Starters: a small working application for each language, copied into a new, empty workspace before development.

Each one signs people in, checks a permission on every route, keeps items in SQL (SQLite, with numbered changes in
``db/``), shows a page to work with them and has its own tests. It needs only the language itself, so it builds without
the internet. An agent copies the "items" example for each kind of record, instead of starting from an empty folder.

Java has its own, larger foundation (``aai/harness/java_app.py``).
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .. import kits

ROOT = Path(__file__).parent
# language -> (build and test commands, the names of the framework choices that this starter is)
STARTERS: dict[str, tuple[list[list[str]], str]] = {
    "python": ([["python", "-m", "pytest", "-q"]], "FastAPI"),
    "php": ([["php", "tests/run.php"]], "Plain PHP (works offline)"),
    "node": ([["node", "--test"]], "Web pages without packages (works offline)"),
    "dotnet": ([["dotnet", "build"], ["dotnet", "run", "--project", "tests"]], "ASP.NET Core Web API + web pages (works offline)"),
}
NOTE = """# Starter

A working application to build on: sign-in, roles, one kind of record ("items") in SQL, a page and tests.

* Test it with: {test}
* Start it with: {start} (set APP_ENV=test for the test accounts in docs/aai/run.json)
* For each new kind of record: add the next file in `db/`, copy the items module, its routes and its tests, and give
  every route a permission. Remove the items example when nothing uses it any more.
* Never edit a file in `db/` that was already used, and never put values into SQL text.
"""


def _empty(ws: Path) -> bool:
    """No source yet: only AAI's own documents and security kit, and what git or an editor adds."""
    if not ws.is_dir():
        return True
    if any(p.name != "AaiSecurity" for p in (ws / "lib").glob("*")):
        return False
    return all(p.name in ("docs", "README.md", "lib", "aai_security") or p.name.startswith(".") for p in ws.iterdir())


def fits(tech: dict[str, Any]) -> bool:
    """Does the chosen technology match the starter? Another framework or database is never replaced by it."""
    lang, details = str(tech.get("id") or ""), tech.get("details") or {}
    if lang not in STARTERS or not str(details.get("database") or "SQLite").startswith("SQLite"):
        return False
    framework = str(details.get("framework") or "")
    return framework == STARTERS[lang][1] or (lang == "python" and not framework)


def describe(workspace: Path) -> str:
    """What the development agent must know about the starter, when the workspace began with one."""
    if not (Path(workspace) / "STARTER.md").is_file():
        return ""
    return ("\n\nSTARTER: the workspace began with a small working application (read STARTER.md first). Extend it: copy the"
            " items module, its routes, page and tests for each kind of record. Do not start again from nothing, and"
            " remove the items example once nothing uses it. Its sign-in, sessions and roles are the security foundation:"
            " extend them, do not add a second one. Keep docs/aai/run.json true to the real pages and roles.")


def install(workspace: Path, lang: str) -> list[str]:
    """Copy the starter into an empty workspace. Returns the files written; nothing when there is source already."""
    ws = Path(workspace)
    if lang not in STARTERS or not _empty(ws):
        return []
    ws.mkdir(parents=True, exist_ok=True)
    kits.install(ws, lang)
    written = []
    for base in (ROOT / "shared", ROOT / lang):
        for file in sorted(p for p in base.rglob("*") if p.is_file() and not {"__pycache__", "bin", "obj", "data", "publish"} & set(p.relative_to(base).parts)):
            rel = file.relative_to(base).as_posix()
            dest = ws / ("docs/aai/run.json" if rel == "run.json" else rel)
            if dest.exists():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, dest)
            written.append(dest.relative_to(ws).as_posix())
    cfg = json.loads((ROOT / lang / "run.json").read_text(encoding="utf-8"))
    start = " && ".join(" ".join(c) for c in (cfg.get("build"), cfg["start"]) if c)
    note = ws / "STARTER.md"
    note.write_text(NOTE.format(test=" and ".join(f"`{' '.join(c)}`" for c in STARTERS[lang][0]),
                                start=f"`{start.replace('{port}', '8000')}`"), encoding="utf-8")
    return [*written, "STARTER.md"]
