"""The database: one connection for each request, and the changes in db/*.sql applied once, in order."""
from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def folder() -> Path:
    path = Path(os.environ.get("APP_DATA") or ROOT / "data")
    path.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Saves everything at the end, or nothing when an error is raised."""
    db = sqlite3.connect(folder() / "app.db", timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def migrate() -> None:
    with connect() as db:
        db.execute("PRAGMA journal_mode = WAL")
        done = db.execute("PRAGMA user_version").fetchone()[0]
        for file in sorted((ROOT / "db").glob("*.sql")):
            number = int(file.name.split("_")[0])
            if number > done:
                db.executescript(f"BEGIN; {file.read_text(encoding='utf-8')}; PRAGMA user_version = {number}; COMMIT;")
