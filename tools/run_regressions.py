"""Run the whole regression suite: pytest over tests/, Node syntax checks of every UI script, the UI render test.

V1.0.25 ran each test file as a script, which silently passes pytest-style tests (their functions never run);
pytest runs both the unittest-style V1.0.25 tests and the pytest suite."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

r = Path(__file__).resolve().parents[1]
env = {**os.environ, "PYTHONPATH": str(r)}


def run(*args):
    subprocess.run(args, cwd=r, env=env, check=True)


run(sys.executable, "-m", "pytest", "-q", str(r / "tests"))
node = shutil.which("node")
if not node:
    raise SystemExit("Python tests passed; Node unavailable, JS verification blocked")
for f in sorted((r / "aai/web/static").glob("*.js")):
    run(node, "--check", str(f))
run(node, str(r / "tests/test_progress_ui.js"))
print("All Python and JavaScript regression checks passed.")
