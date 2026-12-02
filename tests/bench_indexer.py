"""Indexer / retrieval benchmark on a synthetic enterprise-like repository.

    python tests/bench_indexer.py [--files 10000] [--modules 50]

Generates Java services, C# controllers, PHP screens and SQL across modules (a representative
shape, not real code), then measures full index, incremental no-op re-index, single-file change,
keyword search, symbol lookup and context building. Results feed docs/TEST_RESULTS.md.
"""

from __future__ import annotations

import argparse
import json
import random
import resource
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aai.knowledge.engine import KnowledgeEngine  # noqa: E402
from aai.storage.db import Database  # noqa: E402

DOMAINS = ["Trip", "Driver", "Bus", "Maintenance", "SparePart", "Warehouse", "Procurement", "Medical", "Route",
           "Approval"]


def generate(root: Path, files: int, modules: int) -> int:
    rnd = random.Random(42)
    lines = 0
    for i in range(files):
        mod = f"module{i % modules:03d}"
        dom = DOMAINS[i % len(DOMAINS)]
        kind = i % 4
        d = root / mod
        d.mkdir(parents=True, exist_ok=True)
        if kind == 0:
            body = (f"package com.acme.{mod};\nimport com.acme.common.{dom}Repository;\n"
                    f"public class {dom}Service{i} {{\n" +
                    "".join(f"  public boolean validate{dom}Rule{j}(Long id) {{\n    return repo.check{j}(id);\n  }}\n"
                            for j in range(rnd.randint(5, 25))) + "}\n")
            name = f"{dom}Service{i}.java"
        elif kind == 1:
            body = (f"using Acme.{dom};\nnamespace Acme.{mod} {{\npublic class {dom}Controller{i} : Controller {{\n" +
                    "".join(f"  public IActionResult Screen{j}() {{\n    return View();\n  }}\n"
                            for j in range(rnd.randint(5, 25))) + "}\n}\n")
            name = f"{dom}Controller{i}.cs"
        elif kind == 2:
            body = (f"<?php\nuse Acme\\{dom};\nclass {dom}Screen{i} {{\n" +
                    "".join(f"  function load{dom}Lookup{j}($parent) {{ return []; }}\n"
                            for j in range(rnd.randint(5, 25))) + "}\n")
            name = f"{dom}Screen{i}.php"
        else:
            body = (f"CREATE TABLE {dom.lower()}_{i} (id INT PRIMARY KEY, name NVARCHAR(200));\n"
                    f"CREATE PROCEDURE sp_{dom.lower()}_eligibility_{i} AS SELECT 1;\n")
            name = f"{dom.lower()}_{i}.sql"
        (d / name).write_text(body)
        lines += body.count("\n")
    return lines


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", type=int, default=10000)
    ap.add_argument("--modules", type=int, default=50)
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        t0 = time.monotonic()
        lines = generate(root, args.files, args.modules)
        gen_s = time.monotonic() - t0
        db = Database(Path(tmp) / "bench.db")
        db.execute("INSERT INTO projects (name, created_by, created_at) VALUES ('bench','b','now')")
        k = KnowledgeEngine(db)
        full = k.index(1, root)
        noop = k.index(1, root)
        target = next(root.rglob("*.java"))
        target.write_text(target.read_text() + "\n// changed\n")
        one = k.index(1, root)
        changed = list(root.rglob("*.php"))[: args.files // 10]
        for f in changed:
            f.write_text(f.read_text() + "\n// bulk change\n")
        tenth = k.index(1, root)

        def timed(fn, n=20):
            t = time.monotonic()
            for _ in range(n):
                fn()
            return round((time.monotonic() - t) / n * 1000, 2)

        result = {
            "files": args.files, "lines": lines, "generate_s": round(gen_s, 2),
            "full_index": full, "noop_reindex": noop, "one_file_reindex": one, "ten_percent_reindex": tenth,
            "search_ms": timed(lambda: k.search(1, "driver eligibility rule")),
            "symbol_lookup_ms": timed(lambda: k.find_symbol(1, "validateDriverRule3")),
            "context_build_ms": timed(lambda: k.build_context(1, "medical eligibility for driver assignment"), 10),
            "db_size_mb": round((Path(tmp) / "bench.db").stat().st_size / 2**20, 1),
            "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        }
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
