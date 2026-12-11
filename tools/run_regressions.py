import subprocess, sys, shutil, os
from pathlib import Path
r=Path(__file__).resolve().parents[1]
env={**os.environ,"PYTHONPATH":str(r)}
def run(*args):
    subprocess.run(args,cwd=r,env=env,check=True)
for f in sorted((r/"tests").glob("test_*.py")):
    print("Running",f.name,flush=True)
    run(sys.executable,str(f))
node=shutil.which("node")
if not node:
    raise SystemExit("Python tests passed; Node unavailable, JS verification blocked")
for f in sorted((r/"aai/web/static").glob("*.js")):
    run(node,"--check",str(f))
run(node,str(r/"tests/test_progress_ui.js"))
print("All selected Python and JavaScript regression checks passed.")
