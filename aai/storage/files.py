"""Replace a small file as a whole: a reader sees the old text or the new text, never half of it.

On Windows a virus scanner, the search index or a backup program holds a new file for a moment. Replacing it is then refused
with "Permission denied", although nothing is wrong. Each write therefore has a name of its own and is tried again for a
short time.
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

WAITS = (0.05, 0.1, 0.2, 0.4, 0.8, 1.6)  # seconds between the attempts, about three in all


def write_whole(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp",
                                     delete=False) as f:
        tmp = Path(f.name)
        f.write(text)
    try:
        for wait in (*WAITS, None):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except PermissionError:
            pass  # still held; what matters is the error of the replacement
