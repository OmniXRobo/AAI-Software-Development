"""Build aai/generators/preview/app.js: the user interface of the generated applications with sample data in place of a server.

    python tools/ui_preview.py [folder with node_modules of aai/generators/react]

Without a folder the packages are installed first (npm ci). Run it after every change in aai/generators/react/src or
aai/generators/preview; tests/test_ui_preview.py says when it was forgotten."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aai.generators import preview  # noqa: E402

CONFIG = """import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
export default defineConfig({ plugins: [react()], logLevel: 'warn', build: { outDir: 'out', lib: { entry: 'src/preview.ts', formats: ['iife'], name: 'App', fileName: () => 'app.js' } }, define: { 'process.env.NODE_ENV': '"production"' } })
"""


def main(modules: str = "") -> None:
    react = preview.REACT.parent
    with tempfile.TemporaryDirectory() as made:
        root = Path(made)
        shutil.copytree(react, root, dirs_exist_ok=True, ignore=shutil.ignore_patterns("node_modules", "e2e", "*.test.*"))
        for p in [*preview.HERE.glob("*.ts")]:
            shutil.copy(p, root / "src" / p.name)
        for p in root.glob("src/*.ts*"):
            text = p.read_text(encoding="utf-8")
            for k, v in preview.constants().items():
                text = text.replace("{{" + k + "}}", v)
            p.write_text(text, encoding="utf-8", newline="\n")
        for name in ("theme", "kit", "fonts", "style"):  # the page brings them itself
            (root / f"src/{name}.css").write_text("")
        (root / "vite.config.ts").write_text(CONFIG)
        npm, npx = shutil.which("npm") or "npm", shutil.which("npx") or "npx"
        if modules:
            (root / "node_modules").symlink_to(Path(modules).resolve(), target_is_directory=True)
        else:
            subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=root, check=True)
        subprocess.run([npx, "tsc", "--noEmit"], cwd=root, check=True)
        subprocess.run([npx, "vite", "build"], cwd=root, check=True)
        code = (root / "out/app.js").read_text(encoding="utf-8")
    (preview.HERE / "app.js").write_text(f"/* Made by tools/ui_preview.py from {preview.fingerprint()}. Contains React (MIT License, Copyright (c) Meta Platforms, Inc. and affiliates). */\n{code}", encoding="utf-8", newline="\n")
    print(f"app.js: {len(code) // 1024} KB")


if __name__ == "__main__":
    main(*sys.argv[1:2])
