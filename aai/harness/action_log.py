"""The record of what agents and connected programs did: who, what, which command, which files, the result, when, and with which approval.

Every tool goes through ToolRegistry.execute and every command through run_argv, so both write here. A refused request is recorded too.
Reading files is not recorded here; it is in the events of the task."""

from __future__ import annotations

import json
from typing import Any

from ..security.redaction import redact_text
from ..storage.db import Database, dumps, now_iso


class ActionLog:
    def __init__(self, db: Database, *, project_id: int, actor: str, task_id: int | None = None, approval_id: int | None = None) -> None:
        self.db, self.about = db, (project_id, task_id, actor, approval_id)

    def __call__(self, action: str, result: str, *, command: list[str] | None = None, files: list[str] | None = None, detail: str = "") -> None:
        project_id, task_id, actor, approval_id = self.about
        self.db.execute("INSERT INTO agent_actions (project_id, task_id, actor, action, command, files, result, detail, approval_id, ts) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (project_id, task_id, actor, action, redact_text(json.dumps(command, ensure_ascii=False))[:4000] if command else None, dumps(files or []),
                         result, redact_text(detail)[:500], approval_id, now_iso()))


def actions(db: Database, project_ids: list[int] | None, limit: int = 200) -> list[dict[str, Any]]:
    if project_ids is not None and not project_ids:
        return []
    where = "" if project_ids is None else f" WHERE a.project_id IN ({','.join('?' * len(project_ids))})"
    rows = db.query("SELECT a.*, p.name AS project FROM agent_actions a JOIN projects p ON p.id=a.project_id" + where + " ORDER BY a.id DESC LIMIT ?",  # nosec B608 - only ? marks
                    (*(project_ids or []), limit))
    return [{**r, "command": " ".join(json.loads(r["command"])) if r["command"] and r["command"].endswith("]") else r["command"] or "", "files": json.loads(r["files"])} for r in rows]
