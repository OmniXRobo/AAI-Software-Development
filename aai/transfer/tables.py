"""The records of a project, for the export and the import.

A record keeps its number when the number is free on the other computer. When one is taken, every number of the project is raised by the same
amount. ``Shift`` does that: in the columns named here, and in stored JSON, where a number counts only when the exported project really has
such a record.

A new table must be named here, in TABLES or in LEFT_OUT; tests/test_transfer.py fails until it is.
"""

from __future__ import annotations

import re
from typing import Any, NamedTuple

from ..storage.db import dumps, loads

PROJECT = "project_id=?"


def _of(parent: str, column: str) -> str:
    return f"{column} IN (SELECT id FROM {parent} WHERE project_id=?)"


class Table(NamedTuple):
    name: str
    where: str = PROJECT
    numbers: tuple[str, ...] = ()  # columns that hold the number of another record; id and project_id are always such columns
    json: tuple[str, ...] = ()
    marks: tuple[str, ...] = ()  # columns with text like "task:12"
    order: str = "id"


# In this order they can be written: a record comes after the records it points to.
TABLES = (
    Table("projects", "id=?"),
    Table("sprints"),
    Table("tasks", numbers=("parent_id", "approval_id"), json=("depends_on", "result"), marks=("created_by",)),
    Table("task_events", _of("tasks", "task_id"), ("task_id",), ("data",)),
    Table("checkpoints", _of("tasks", "task_id"), ("task_id",), ("state",), order="task_id"),
    Table("approvals", numbers=("task_id",), json=("policy",), marks=("artifact_ref", "requested_by")),
    Table("approval_decisions", _of("approvals", "approval_id"), ("approval_id",)),
    Table("pipelines", json=("context",), marks=("created_by",)),
    Table("pipeline_stages", _of("pipelines", "pipeline_id"), ("pipeline_id", "task_id", "approval_id"), ("evidence",)),
    Table("change_requests", numbers=("pipeline_id", "impact_task_id", "approval_id")),
    Table("business_rules", json=("body", "editors")),
    Table("data_matrix", json=("body",)),
    Table("decisions"),
    Table("eng_models"),
    Table("schedules", numbers=("last_task_id",), json=("task_template",)),
    Table("connections", json=("config",)),
    Table("meetings", numbers=("sprint_id", "previous_meeting_id"), json=("summary", "agenda")),
    Table("meeting_turns", _of("meetings", "meeting_id"), ("meeting_id",), ("evidence",)),
    Table("action_items", numbers=("meeting_id",)),
    Table("blockers", numbers=("sprint_id", "task_id"), marks=("source_key", "blocking_ref")),
    Table("standup_schedules", numbers=("last_meeting_id",)),
    Table("support_channels"),
    Table("support_conversations", numbers=("channel_id",)),
    Table("support_messages", _of("support_conversations", "conversation_id"), ("conversation_id",)),
    Table("support_tickets", numbers=("conversation_id", "change_request_id")),
    Table("ws_checkpoints", numbers=("task_id",), json=("manifest",)),
    Table("ws_conversations"),
    Table("ws_messages", _of("ws_conversations", "conversation_id"), ("conversation_id",), ("plan", "evidence")),
    Table("business_functions", json=("definition",)),
    Table("ops_calls", numbers=("function_id", "approval_id")),
    Table("security_scans", json=("summary",), marks=("created_by",)),
    Table("security_findings", numbers=("scan_id",)),
    Table("defects", numbers=("task_id", "fix_task_id", "team_task_id", "assignee_id", "reporter_id"), marks=("created_by",)),
    Table("report_schedules"),
    Table("report_runs", numbers=("schedule_id",), json=("params",)),
    Table("app_catalog"),
    Table("map_layers"),
    Table("voice_terms"),
    Table("solution_memory", numbers=("task_id",)),
    Table("agent_actions", numbers=("task_id", "approval_id")),
    Table("teams", json=("context",)),
    Table("team_members", _of("teams", "team_id"), ("team_id",)),
    Table("team_tasks", numbers=("team_id", "member_id", "parent_id", "defect_id"), json=("data",)),
    Table("team_task_deps", _of("team_tasks", "task_id"), ("task_id", "depends_on"), order="task_id, depends_on"),
    Table("team_messages", _of("teams", "team_id"), ("team_id", "team_task_id", "reply_to")),
    Table("team_merges", _of("teams", "team_id"), ("team_id", "team_task_id", "member_id", "reviewer_id", "approval_id")),
    Table("team_task_runs", _of("teams", "team_id"), ("team_id", "team_task_id", "member_id", "task_id", "merge_id", "message_id"), ("result",)),
    Table("team_checks", _of("teams", "team_id"), ("team_id", "team_task_id", "merge_id", "defect_id")),
    Table("team_snapshots", _of("teams", "team_id"), ("team_id",)),
    Table("commander_conversations"),
    Table("commander_messages", _of("commander_conversations", "conversation_id"), ("conversation_id",), ("data", "attachments")),
    Table("commander_orders", numbers=("conversation_id", "message_id"), json=("steps", "data")),
    Table("commander_briefs", numbers=("conversation_id",), json=("body", "changes")),
    Table("commander_agent_messages", numbers=("order_id", "task_id")),
    Table("commander_releases", numbers=("checkpoint_id", "approval_id"), json=("result",)),
)
BY_NAME = {t.name: t for t in TABLES}
AUDIT = Table("audit", json=("details",), marks=("target",))  # goes into the chain of the other computer, see AuditLog.adopt
TEAM_ROLES = "team_roles"  # shared by all projects; those that the team of this project uses go along

LEFT_OUT = {
    "users": "accounts stay on their computer", "sessions": "accounts stay on their computer", "second_factors": "accounts stay on their computer",
    "own_roles": "rights belong to the computer", "stand_ins": "rights belong to the computer", "access_policies": "rights belong to the computer",
    "gateway_access": "keys of programs belong to the computer", "agent_identities": "names and voices of the agents belong to the computer",
    "code_files": "made again from the files", "symbols": "made again from the files", "file_refs": "made again from the files", "code_fts": "made again from the files",
    "embeddings": "made again from the files", "command_results": "results of this computer's programs",
    "system_state": "switches of the computer", "llm_usage": "not kept by project", "llm_usage_patch_versions": "not kept by project", "llm_processes": "models of the computer",
    "llm_imports": "models of the computer", "llm_bench_runs": "models of the computer", "llm_bench_results": "models of the computer",
    "patches": "AAI itself", "app_dependencies": "links to other projects", "command_questions": "questions about all projects",
    "notifications": "messages to people of the computer", "email_log": "messages to people of the computer",
    "library_items": "made again from the files",
    "voice_sessions": "spoken words of people", "voice_segments": "spoken words of people", "voice_watches": "spoken words of people",
}

# --- numbers of records inside text and JSON ------------------------------------------------------------------------------------------------
MARKS = {"task": "tasks", "dep": "tasks", "approval": "approvals", "pipeline": "pipelines", "stage": "pipeline_stages", "cr": "change_requests", "function": "business_functions",
         "defect": "defects", "security_scan": "security_scans", "security_finding": "security_findings", "checkpoint": "ws_checkpoints", "ws_message": "ws_messages",
         "meeting": "meetings", "sprint": "sprints", "action_item": "action_items", "standup_schedule": "standup_schedules", "blocker": "blockers", "connection": "connections",
         "report": "report_runs", "report_schedule": "report_schedules", "map_layer": "map_layers", "app": "app_catalog", "support_channel": "support_channels",
         "support_conversation": "support_conversations", "support_ticket": "support_tickets", "project": "projects", "team": "teams", "team_member": "team_members",
         "team_task": "team_tasks", "team_message": "team_messages", "team_merge": "team_merges", "team_check": "team_checks",
         "commander_order": "commander_orders", "release": "commander_releases"}
KEYS = {"project_id": "projects", "projects": "projects", "task_id": "tasks", "task": "tasks", "tasks": "tasks", "depends_on": "tasks", "proposals": "proposals", "last_task_id": "tasks",
        "parent_id": "tasks", "fix_task_id": "tasks", "impact_task_id": "tasks", "approval_id": "approvals", "approval": "approvals", "pipeline_id": "pipelines", "pipeline": "pipelines",
        "checkpoint": "ws_checkpoints", "checkpoint_id": "ws_checkpoints", "snapshot_id": "ws_checkpoints", "scan_id": "security_scans", "defect_id": "defects",
        "model_id": "eng_models", "change_requests": "change_requests", "meeting_id": "meetings", "blocker": "team_messages", "release_id": "commander_releases", "order_id": "commander_orders"}
LISTS = {"tasks", "projects", "change_requests"}  # a number right after such a name is a count
MARK = re.compile(r"(?<![\w-])([a-z_]+):(\d+)(?![\w-])")
# Folders in the project folder that are named after a task.
FOLDERS = ("docs/aai/design_drafts/", "docs/aai/quarantine/task-", ".aai_green/task-", ".aai/screens/task-")
FOLDER = re.compile("(" + "|".join(map(re.escape, FOLDERS)) + r")(\d+)(?![\w.])")


class Shift:
    """Raises the numbers of a project by ``by``. ``ids``: the numbers that the project has, by table."""

    def __init__(self, by: int, ids: dict[str, set[int]]) -> None:
        self.by, self.ids = by, ids

    def _known(self, table: str | None, n: Any) -> bool:
        return table is not None and isinstance(n, int) and not isinstance(n, bool) and n in self.ids.get(table, ())

    def marks(self, text: str) -> str:
        return MARK.sub(lambda m: f"{m[1]}:{int(m[2]) + self.by}" if self._known(MARKS.get(m[1]), int(m[2])) else m[0], text)

    def path(self, text: str) -> str:
        return FOLDER.sub(lambda m: f"{m[1]}{int(m[2]) + self.by}" if self._known("tasks", int(m[2])) else m[0], text)

    @staticmethod
    def _means(key: str, value: Any, inside: str | None) -> str | None:
        if inside == "proposals":  # {what is proposed: task}
            return "tasks"
        if key in LISTS and isinstance(value, int):
            return None
        return KEYS.get(key) or ("change_requests" if inside == "change_requests" and key == "id" else None)

    def value(self, v: Any, table: str | None = None) -> Any:
        """``table``: what a number here would be, from the name of the field it is in."""
        if isinstance(v, dict):
            return {self.path(k): self.value(x, self._means(k, x, table)) for k, x in v.items()}
        if isinstance(v, list):
            return [self.value(x, table) for x in v]
        if isinstance(v, str):
            return self.marks(v) if MARK.fullmatch(v) else self.path(v)
        return v + self.by if self._known(table, v) else v

    def row(self, table: Table, row: dict[str, Any]) -> dict[str, Any]:
        if not self.by:
            return row
        out = dict(row)
        for c in ("id", "project_id", *table.numbers):
            if isinstance(out.get(c), int):
                out[c] += self.by
        for c in table.json:
            if out.get(c):
                start = "tasks" if (table.name, c) == ("tasks", "depends_on") else None
                out[c] = dumps(self.value(loads(out[c]), start))
        for c in table.marks:
            if out.get(c):
                out[c] = self.marks(self.path(out[c]))
        if table.name == "tasks" and out.get("worktree"):  # branch#run
            branch, _, run = out["worktree"].rpartition("#")
            out["worktree"] = f"{branch}#{int(run) + self.by}" if run.isdigit() else out["worktree"]
        return out
