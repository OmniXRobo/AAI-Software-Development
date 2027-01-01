"""The order of the layers (docs/enterprise/02_TARGET_ARCHITECTURE.md): a package uses its own layer and lower ones.

Imports inside functions count too: that is how the circles were hidden. KNOWN lists the debt of 1.2.0. An entry that is no
longer needed must be deleted, so the list can only become shorter."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "aai"
LAYERS = [
    {"config", "storage", "security", "limits", "proc", "winproc", "llm", "browsers", "native_probe", "prereq", "tech", "starters",
     "kits", "ui_kit"},
    {"approvals", "engineering", "generators"},
    {"harness", "quality", "knowledge", "integrations", "operations", "enterprise", "agents"},
    {"pipeline", "orchestrator", "workspace", "standup", "support", "management", "reports", "voice", "demo", "maps",
     "patches", "notify", "backup", "team", "transfer"},
    {"commander"},  # leads all of them, like a person
    {"app"},
    {"web", "cli", "acceptance", "__main__"},
]
KNOWN: set[str] = {
    "enterprise -> pipeline", "harness -> pipeline", "integrations -> pipeline",  # story and criteria checks: to "engineering"
    "harness -> workspace",  # "a person changed this file" belongs to a lower layer
    "integrations -> cli", "llm -> app", "prereq -> harness",
}


def imports() -> set[tuple[str, str]]:
    out = set()
    for path in ROOT.rglob("*.py"):
        parts = path.relative_to(ROOT).with_suffix("").parts
        package = ("aai", *parts[:-1])
        for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(n, ast.ImportFrom):
                base = package[:len(package) - n.level + 1] if n.level else ()
                full = (*base, *(n.module or "").split(".")) if n.module else base
                names = [(*full, a.name) for a in n.names]
            elif isinstance(n, ast.Import):
                names = [tuple(a.name.split(".")) for a in n.names]
            for name in names:
                if name[0] == "aai" and len(name) > 1 and name[1] != parts[0] and parts[0] != "__init__":
                    out.add((parts[0], name[1]))
    return out


def test_no_new_import_goes_up_a_layer():
    level = {p: i for i, layer in enumerate(LAYERS) for p in layer}
    tops = {p.stem if p.is_file() else p.name for p in ROOT.iterdir()
            if (p.suffix == ".py" and p.stem != "__init__") or (p.is_dir() and any(p.glob("*.py")))}
    assert not tops - set(level), f"Give these packages a layer: {sorted(tops - set(level))}"
    up = {f"{a} -> {b}" for a, b in imports() if b in level and level[b] > level[a]}
    assert not up - KNOWN, f"These imports go up a layer: {sorted(up - KNOWN)}"
    assert not KNOWN - up, f"Solved, delete them from KNOWN: {sorted(KNOWN - up)}"
