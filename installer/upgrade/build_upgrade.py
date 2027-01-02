"""Build the double-click upgrade installer.

    python installer/upgrade/build_upgrade.py --out dist

The package holds everything under aai/, docs/ and installer/scripts/ that changed since the 1.0.26 release (commit ce72234).
So the upgrade fits every 1.0.26 PC, whatever patches it has; patch_tool.py gives it the number that follows the PC's own history. The build needs the full git history and internet (one Microsoft runtime package)."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "installer"), str(HERE)]

from aai import __version__  # noqa: E402
from aai.patches.manager import ALLOWED_ROOTS, build_patch  # noqa: E402
from build_installer import bundle_vc_runtime, sha256, windows_text  # noqa: E402
from patch_tool import FILES, LAST, PACKAGES  # noqa: E402

RELEASE = "ce72234"
DEBUGGERS = "aai/workspace/debugger_files/"  # they go into development_tools, not into the patch
COMPONENTS = [
    {"type": "feature", "description": "AAI Commander: a whole request by voice or text in English and Arabic becomes project instructions, tasks for the right agents, corrections, tests and deployments"},
    {"type": "feature", "description": "Help and Learning Centre with the keys F1 and F2: PDF manuals and training videos of AAI and of the projects, in English and Arabic"},
    {"type": "feature", "description": "Commander services: model, speech recognition and voices on one page; an online speech service only after the administrator approves it"},
    {"type": "feature", "description": "Generated ASP.NET Core applications: pages for daily work with all lines, desks, maps, comparisons and journals of steps"},
    {"type": "feature", "description": "Generated ASP.NET Core applications: an assistant that plans records with several lines by voice or text, a library of manuals and videos, Entity Framework Core classes, a limit of requests"},
    {"type": "feature", "description": "Requirements package: AAI writes the documents of a system from its blueprint, stories and tests"},
    {"type": "bugfix", "description": "A new draft of a blueprint keeps conditions on a record behind a reference and the choice of Entity Framework Core; a criterion that a person answered is no open point"},
    {"type": "bugfix", "description": "A generated application with its manuals and videos inside the project can be built again, for example after an import on another computer"},
    {"type": "migration", "description": "Database version 26: tables for conversations, project instructions, orders, releases and the library are added, nothing is removed"},
    {"type": "bugfix", "description": "Browser checks of generated applications with the menu across the top; a delivery with findings of an earlier version writes its application again"},
    {"type": "bugfix", "description": "Code review of generated applications; approved documents are safe from agents that write code, and come back when one was replaced"},
    {"type": "bugfix", "description": "Test deployment of ASP.NET Core applications on this Windows PC; a failed one is tried once more after an upgrade"},
    {"type": "feature", "description": "Generated applications: a trial person with every role on the test server, a hint for the administrator, one line for a long menu across the top"},
    {"type": "feature", "description": "Export and import: a complete project as one ZIP file, to go on with it on another computer that has AAI"},
    {"type": "feature", "description": "Generated ASP.NET Core applications: safety checks of hours, rest, licences, training, defects, equipment, closures and inspections; existing applications get them once"},
    {"type": "feature", "description": "Demo Data Agent: fills the application on the test server with lists, master data and transactions that fit together"},
    {"type": "bugfix", "description": "User manual and support runbook of generated applications are written by AAI from the application, without a model"},
    {"type": "bugfix", "description": "npm works also when the settings of the account name a wrong cache folder; agents cannot change these settings"},
    {"type": "bugfix", "description": "Builds without internet: the npm and NuGet packages of generated ASP.NET Core applications; missing packages no longer go to agents"},
    {"type": "feature", "description": "Optional AI development team: members with separate roles and Git branches, an AI project manager, independent testing and dashboards"},
    {"type": "migration", "description": "Database version 25: tables and columns for AI teams are added, nothing is removed"},
    {"type": "bugfix", "description": "Very large projects: more than 5,000 acceptance criteria, files over 2 MB, the design read from detailed requirements, and back to the generator without starting again"},
    {"type": "feature", "description": "Development Workspace: code editor with formatting, an assistant that proposes and applies code changes, debugging for PHP and .NET, projects in subfolders"},
    {"type": "feature", "description": "Every page aligned; pasted prompts, task results and documents shown with headings, lists, tables and code"},
    {"type": "feature", "description": "Share with Claude: a copy of one project, without passwords, in the owner's private GitHub repository or as one file"},
    {"type": "feature", "description": "One master screen first, then all screens like it in bulk; a redesign draft can be approved; all screens as one PDF"},
    {"type": "bugfix", "description": "A field named Language no longer stops the design; no French or Arabic titles on English pages"},
    {"type": "feature", "description": "The local model writes the detailed design of a large application piece by piece, and fixed rules complete it"},
    {"type": "bugfix", "description": "A redesign keeps English pages English and Arabic pages Arabic, with one menu, and takes minutes"},
    {"type": "feature", "description": "A redesign asks which changes are wanted, makes them, and names what it did not change"},
    {"type": "feature", "description": "ASP.NET Core applications on Microsoft SQL Server, with data limits, bookings, dashboards, Excel and PDF, defects, manual and assistant"},
    {"type": "feature", "description": "Application Designer: component library, form layouts, working preview with sample data, proposals for improvement"},
    {"type": "feature", "description": "Generated applications: design by kind of business, light, dark and premium, English and Arabic"},
    {"type": "platform", "description": "New interface: menu by work, search, shared tables and dialogs, complete Arabic, accessible pages"},
    {"type": "feature", "description": "Starters for Python, PHP, Node.js and .NET; verification, system test and test deployment for every language"},
    {"type": "agent", "description": "AAI names the first real error, checks syntax on every write, reuses passed checks and avoids failed solutions"},
    {"type": "platform", "description": "Faster pages, database, indexing and agent prompts"},
    {"type": "security", "description": "Access check of database connections, request size limit, sign-in limit for one address"},
    {"type": "bugfix", "description": "Whole process trees end on stop and timeout; restore is all or nothing; automatic backups; tasks start on PostgreSQL"},
    {"type": "migration", "description": "Database version 19: two tables and indexes are added, nothing is removed"},
    {"type": "feature", "description": "Generated ASP.NET Core applications: days of people, such as leave, with no day twice, a limit in a year, days left and a report"},
    {"type": "bugfix", "description": "A local model takes a project from one prompt to the installed application: shorter steps, nothing lost between the agents, a back end that can check the limits"},
]


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    ap.add_argument("--packages", type=Path, help="folder made by tools/make_app_packages.py: goes into the installer")
    args = ap.parse_args()
    if git("status", "--porcelain", "aai", "docs", "installer"):
        raise SystemExit("Commit first: the installer must match a commit.")
    changed = [ln.split("\t")[:2] for ln in git("diff", "--no-renames", "--name-status", RELEASE, "HEAD").splitlines()]
    inside = [(s, f) for s, f in changed if f.startswith(ALLOWED_ROOTS) and not f.startswith(("docs/verification/", DEBUGGERS))]
    files, gone = [f for s, f in inside if s != "D"], [f for s, f in inside if s == "D"]

    name = f"AAI_V{__version__}_Upgrade_Installer"
    stage = args.out / name
    shutil.rmtree(stage, ignore_errors=True)
    (stage / "vcruntime").mkdir(parents=True)
    for f in ("APPLY_PATCH.cmd", "ROLLBACK_PATCH.cmd", "README.txt"):
        (stage / f).write_bytes(windows_text(HERE / f))
    (stage / "RUNTIME_MANAGER.cmd").write_bytes(windows_text(ROOT / "installer" / "scripts" / "RUNTIME_MANAGER.cmd"))
    for f in ("apply.sh", "rollback.sh", "patch_tool.py"):
        shutil.copy2(HERE / f, stage / f)
    bundle_vc_runtime(stage / "vcruntime", "3.12", "win_amd64", args.out)
    shutil.rmtree(args.out / "vcruntime")
    shutil.copytree(ROOT / DEBUGGERS, stage / "debuggers")
    made, _ = build_patch(LAST, ROOT, files, stage / "patches", title=f"AAI Software Factory {__version__}: engineering upgrade",
                          components=COMPONENTS, requires={"min_version": "1.0.26", "max_version": __version__},
                          sets_version=__version__, delete=gone)
    (stage / "patches" / f"{made.name}.sha256").unlink()
    made = made.rename(made.with_name(FILES.name))
    (stage / "patches" / f"{made.name}.sha256").write_text(f"{sha256(made)}  {made.name}\n")
    if args.packages:
        if args.packages.name != PACKAGES:
            raise SystemExit(f"The folder must be {PACKAGES}")
        shutil.copytree(args.packages, stage / PACKAGES)
    target = args.out / f"{name}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                z.write(p, f"{name}/{p.relative_to(stage).as_posix()}")
    (args.out / f"{name}.zip.sha256").write_text(f"{sha256(target)}  {target.name}\n")
    print(f"Built {target} ({target.stat().st_size // 1024} KB; {len(files)} files, {len(gone)} deleted)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
