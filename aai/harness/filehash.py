"""SHA-256 of files, remembered while size and time stamps stay the same.

The workspace fingerprint and the code index used to read every file again on every step. A remembered hash is used
only when size, modification time and change time are identical and the file was already at least two seconds old when
it was hashed (the rule git uses): two writes within one clock tick can then never look like one."""

from __future__ import annotations

import hashlib
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path

LIMIT = 100_000
SETTLED_NS = 2_000_000_000


class FileHashes:
    def __init__(self, limit: int = LIMIT) -> None:
        self._seen: OrderedDict[str, tuple[int, int, int, str]] = OrderedDict()
        self._lock = threading.Lock()
        self.limit = limit
        self.reads = 0  # files really read (measured by the benchmark and the tests)

    def get(self, path: str | Path, st: os.stat_result | None = None) -> str:
        key = str(path)
        st = st or os.stat(key)
        mark = (st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        with self._lock:
            hit = self._seen.get(key)
            if hit and hit[:3] == mark:
                self._seen.move_to_end(key)
                return hit[3]
        now = time.time_ns()
        with open(key, "rb") as fh:
            digest = hashlib.file_digest(fh, "sha256").hexdigest()
        self.reads += 1
        with self._lock:
            if now - max(mark[1], mark[2]) > SETTLED_NS:
                self._seen[key] = (*mark, digest)
                self._seen.move_to_end(key)
                while len(self._seen) > self.limit:
                    self._seen.popitem(last=False)
            else:
                self._seen.pop(key, None)
        return digest


HASHES = FileHashes()
