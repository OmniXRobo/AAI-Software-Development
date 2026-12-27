"""Starts a generated application on this computer for the checks: a fresh database, the real server, and the end of it."""

from __future__ import annotations

import json
import os
import signal
import socket
import sqlite3
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from .. import proc
from .conformance import ADMIN
from .stacks import STACKS

NOW = "%Y-%m-%dT%H:%M:%S"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


Resolve = Callable[[dict[str, str], list[str]], tuple[dict[str, str], list[str]]]


def sql_server(env: dict[str, str], database: str | None = None) -> Any:
    """A connection of the checks to SQL Server."""
    import pytds
    return pytds.connect(server=env["DB_HOST"], port=int(env["DB_PORT"]), user=env["DB_USERNAME"], password=env["DB_PASSWORD"], database=database or env["DB_DATABASE"], autocommit=True)


class Running:
    def __init__(self, root: Path, stack: str, env: dict[str, str], port: int, log: Path, resolve: Resolve | None = None) -> None:
        self.root, self.stack, self.env, self.port, self.log = root, STACKS[stack], env, port, log
        self.resolve = resolve or (lambda env, words: (env, words))
        self.base = f"http://127.0.0.1:{port}"
        self.process: subprocess.Popen | None = None

    def command(self, *words: str) -> str:
        env, argv = self.resolve(self.env, list(words))
        done = proc.run(argv, cwd=self.root, env=env, timeout=900)
        if done.returncode:
            raise RuntimeError(f"{' '.join(words)}: {(done.stdout + done.stderr)[-3000:]}")
        return done.stdout

    def start(self) -> None:
        for words in self.stack.prepare:
            self.command(*words)
        words = [w.replace("{port}", str(self.port)) for w in self.stack.start]
        env, words = self.resolve(self.env, words)
        self.process = subprocess.Popen(words, cwd=self.root, env=env, stdout=self.log.open("wb"), stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
        end = time.monotonic() + 180
        while time.monotonic() < end:
            if self.process.poll() is not None:
                break
            try:
                if httpx.get(self.base + "/api/health", timeout=5, trust_env=False).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(.3)
        raise RuntimeError("The application did not start: " + self.log.read_text(encoding="utf-8", errors="replace")[-3000:])

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            if os.name != "nt":
                os.killpg(self.process.pid, signal.SIGTERM)
                with suppress(subprocess.TimeoutExpired):
                    self.process.wait(20)
            proc.kill_tree(self.process)

    def tick(self) -> None:
        self.command(*self.stack.tick)

    def sql(self, text: str, *values: Any) -> list[tuple]:
        """Directly in the database, for what no person can do: move the time."""
        if self.env["DB_CONNECTION"] == "sqlite":
            with sqlite3.connect(self.env["DB_DATABASE"], timeout=20) as db:
                rows = db.execute(text, values).fetchall()
            db.close()
            return rows
        if self.env["DB_CONNECTION"] == "sqlsrv":
            with sql_server(self.env) as ms, ms.cursor() as c:
                c.execute(text.replace("?", "%s"), values)
                return c.fetchall() if c.description else []
        import psycopg
        with psycopg.connect(host=self.env["DB_HOST"], port=self.env["DB_PORT"], dbname=self.env["DB_DATABASE"], user=self.env["DB_USERNAME"],
                             password=self.env["DB_PASSWORD"]) as pg:
            got = pg.execute(text.replace("?", "%s"), values)
            return got.fetchall() if got.description else []

    def set_back(self, entity: str, i: int, hours: int) -> None:
        flow = json.loads(self.sql(f"SELECT sys_flow FROM {entity} WHERE id = ?", i)[0][0])  # nosec B608 - names of the reference applications

        def earlier() -> str:
            return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime(NOW)
        flow["since"] = earlier()
        if flow["pending"]:
            flow["pending"]["at"] = earlier()
        self.sql(f"UPDATE {entity} SET sys_flow = ? WHERE id = ?", json.dumps(flow), i)  # nosec B608
        self.tick()


@contextmanager
def running(root: Path, stack: str, database: dict[str, str], log: Path, *, environment: dict[str, str] | None = None, resolve: Resolve | None = None) -> Iterator[Running]:
    """``database``: the settings DB_CONNECTION, DB_DATABASE and so on. It must be empty. ``resolve`` finds the programs."""
    port = free_port()
    env = {**(os.environ if environment is None else environment), "APP_ENV": "production", "APP_ADMIN_PASSWORD": ADMIN[1], "PORT": str(port), "PHP_CLI_SERVER_WORKERS": "6", "LOG_CHANNEL": "stderr",
           "CACHE_STORE": "array", **database}
    app = Running(root, stack, env, port, log, resolve)
    try:
        app.start()
        yield app
    finally:
        app.stop()
