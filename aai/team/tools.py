"""What a member of a team can do beside the tools of its agent: messages, the board, its document, a review verdict.

These tools work only in a run of a team (the engine puts ``team`` into the services of the task)."""

from __future__ import annotations

from typing import Any

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj
from ..storage.files import write_whole

KINDS = ("question", "blocker", "answer", "interface_change", "review_request", "deliverable", "dispute", "note")


def _team(ctx: ToolContext) -> tuple[Any, dict[str, Any]]:
    team = ctx.services.get("team")
    if not team:
        raise RuntimeError("This task does not belong to an AI team.")
    return team["engine"], team["run"]


def _message(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    engine, run = _team(ctx)
    try:
        m = engine.agent_message(run, str(args["kind"]), str(args.get("to") or ""), str(args["text"]))
    except ValueError as e:
        return ToolResult(False, str(e))
    after = " Call finish now: you continue when the answer is there." if m["kind"] == "blocker" else ""
    return ToolResult(True, f"Sent to {m['recipient']}.{after}", {"message_id": m["id"]})


def _board(ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
    engine, run = _team(ctx)
    return ToolResult(True, engine.board_text(run["team_id"]))


def _review(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    engine, run = _team(ctx)
    try:
        engine.agent_verdict(run, str(args["verdict"]), str(args.get("findings") or ""))
    except ValueError as e:
        return ToolResult(False, str(e))
    return ToolResult(True, "Recorded. Call finish.")


def _document(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    _team(ctx)
    rel = ctx.services["team"].get("document")
    if not rel:
        return ToolResult(False, "This task has no document to save.")
    text = str(args["content"]).strip()
    if len(text) < 40:
        return ToolResult(False, "The text is too short to be a document.")
    path = ctx.policy.resolve(rel, for_write=True)
    before = path.read_text(encoding="utf-8") if path.is_file() else ""
    if args.get("mode") == "append" and before.strip():
        text = before.rstrip() + "\n\n" + text
    write_whole(path, text + "\n")
    return ToolResult(True, f"Saved {rel}: {len(text.splitlines())} lines. Use mode 'append' to add a section.", {"path": rel})


NAMES = {"team_message", "team_board"}


def register(reg: ToolRegistry) -> None:
    s = {"type": "string"}
    reg.register(Tool("team_message", "Send a message to a member of your team (by ID, e.g. BA-01), to the project manager (PM-01) or to the"
                      " person who owns the project (OWNER). Kinds: question (you go on), blocker (you cannot go on), answer,"
                      " interface_change, review_request, deliverable, dispute (a test or defect is wrong), note.",
                      _obj({"kind": {"type": "string", "enum": list(KINDS)}, "to": s, "text": s}, ["kind", "text"]), "control", _message))
    reg.register(Tool("team_board", "Show the tasks of the team: who does what, and how far it is.", _obj({}, []), "read", _board))
    reg.register(Tool("team_review", "Give the verdict of your review: approve, or changes with the findings (file, line, correction).",
                      _obj({"verdict": {"type": "string", "enum": ["approve", "changes"]}, "findings": s}, ["verdict"]), "control", _review))
    reg.register(Tool("team_document", "Save the document of your task (Markdown). mode 'replace' (default) writes it whole, 'append' adds a"
                      " section.", _obj({"content": s, "mode": {"type": "string", "enum": ["replace", "append"]}}, ["content"]),
                      "control", _document))
