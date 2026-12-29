"""Try the packages of generated applications the way a person's PC uses them: AAI installs them, then builds and tests applications.

    python tools/app_packages_check.py --dotnet DIR/AAI_Portable_Runtime_DotNet_Windows_x64 --bundle DIR/AAI_App_Packages_DotNet_Windows_x64
        --node DIR/node --work EMPTY_DIR --tools DIR

Every command gets the environment that AAI gives it, with empty caches and without the way to the network (see
.github/workflows/app-packages.yml). Ends with "ALL PASSED" or stops at the first failure."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from aai import proc  # noqa: E402
from aai.generators import stacks  # noqa: E402
from aai.harness import app_packages as ap  # noqa: E402
from aai.harness import portable_runtime as pr  # noqa: E402
from aai.harness import prereq_gate as gate  # noqa: E402
from aai.harness.policy import Policy  # noqa: E402
from aai.quality import generated  # noqa: E402


def why(ws: Path, env: dict[str, str], paths: dict[str, Path]) -> None:
    """The tests start the application without showing its words: start it once more and print them."""
    built = next((p for p in (ws / "backend/Tests/bin/Debug").glob("*/Application.dll")), None)
    if built is None:
        return
    for name, base in (("as an agent", env), ("as the verification", pr.environment(generated.environment())[0])):
        full = {**base, "DB_CONNECTION": "sqlite", "DB_DATABASE": str(ws / "try.sqlite"), "APP_STORAGE": str(ws), "APP_ADMIN_PASSWORD": "Only-for-tests-42", "PORT": "18473"}
        try:
            done = proc.run(pr.resolve_command(["dotnet", str(built)], full, paths), cwd=ws, env=full, timeout=25)
            print(f"The application, started {name}, ended with {done.returncode}:\n{(done.stdout + done.stderr)[-4000:]}", flush=True)
        except subprocess.TimeoutExpired as e:
            print(f"The application, started {name}, runs:\n{str(e.stdout)[-1500:]}\n{str(e.stderr)[-1500:]}", flush=True)


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("dotnet", "bundle", "node", "work", "tools"):
        a.add_argument(f"--{name}", type=Path, required=True)
    a = a.parse_args()
    work, tools = a.work.resolve(), a.tools.resolve()
    work.mkdir(parents=True, exist_ok=True)
    profile = work / "Users" / "person"
    for name, value in (("AAI_TOOLS_DIR", tools), ("USERPROFILE", profile), ("HOME", profile), ("APPDATA", profile / "AppData/Roaming"), ("LOCALAPPDATA", profile / "AppData/Local")):
        os.environ[name] = str(value)
    os.environ["PATH"] = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep) if not any(shutil.which(x, path=d) for x in ("dotnet", "node", "npm")))
    for name in ("DOTNET_ROOT", "NUGET_PACKAGES", "AAI_RUNTIME_BUNDLE", "npm_config_cache", "NPM_CONFIG_CACHE"):
        os.environ.pop(name, None)
    for name in ("APPDATA", "LOCALAPPDATA"):
        Path(os.environ[name]).mkdir(parents=True)
    tools.mkdir(parents=True, exist_ok=True)
    if not (tools / "node").exists():
        shutil.copytree(a.node, tools / "node")
    commands = stacks.commands("aspnet")
    profile.mkdir(parents=True, exist_ok=True)
    (profile / ".npmrc").write_text("cache=null\n")  # an agent had set this on a person's PC, and npm did not start any more
    downloads = profile / "Downloads"
    shutil.copytree(a.dotnet, downloads / a.dotnet.name)
    for n, more in enumerate(ap.VARIANTS["aspnet"]):
        ws = work / f"app{n}"
        ap._application(ws, "aspnet", more)
        env0 = Policy(ws, set()).command_env()
        found = gate.check(commands, env0, workspace=ws)
        if n == 0:  # only the .NET package is there: AAI names what is missing and starts nothing
            print("without the packages:", found["missing"], flush=True)
            assert [m.split()[0] for m in found["missing"]] == ["npm-packages", "nuget-packages"], found
            shutil.copytree(a.bundle, downloads / a.bundle.name)
            start = time.monotonic()
            found = gate.check(commands, env0, workspace=ws)
            print(f"installed in {time.monotonic() - start:.0f} s:", [(i["bundle"], i["result"], i.get("error")) for i in found["auto_install"]], flush=True)
        assert found["missing"] == [], found
        env, paths = pr.environment(env0)
        for argv in commands:
            start = time.monotonic()
            done = proc.run(pr.resolve_command(argv, env, paths), cwd=ws, env=env, timeout=1200)
            print(f"[{time.monotonic() - start:4.0f} s] exit {done.returncode}  {' '.join(argv)}", flush=True)
            if done.returncode:
                print((done.stdout + done.stderr)[-3000:], flush=True)
                why(ws, env, paths)
                raise SystemExit("FAILED")
    print("longest path:", max(len(str(p)) for p in tools.rglob("*")), flush=True)
    print("ALL PASSED", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
