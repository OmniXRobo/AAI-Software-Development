"""Tools of the Production Chatbot Agent, which looks after the support assistant of a delivered application.

The agent reviews what users asked, finds questions the assistant could not answer, searches the approved
documentation, opens tickets and drafts new support guides. Drafts go to ``docs/support_drafts/`` and are NOT
used by the assistant: a person reviews a draft and moves it to ``docs/support/`` to publish it.
"""

from __future__ import annotations

import re
from typing import Any

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj
from .engine import PUBLIC_DOCS, STAFF_DOCS, load_chunks, rank

TOOL_NAMES = {"support_search_docs", "support_unanswered", "support_tickets", "support_create_ticket",
              "support_draft_guide"}
DRAFT_DIR = "docs/support_drafts"


def _engine(ctx: ToolContext) -> Any:
    eng = ctx.services.get("support")
    if eng is None:
        raise RuntimeError("The support assistant is not available.")
    if ctx.project_id is None:
        raise PermissionError("These tools work on one project's application.")
    return eng


def _search(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    _engine(ctx)
    audience = args.get("audience", "staff")
    chunks = load_chunks(ctx.policy.workspace, STAFF_DOCS if audience == "staff" else PUBLIC_DOCS)
    if not chunks:
        return ToolResult(True, "There is no approved support documentation in this project yet.", {"hits": 0})
    hits = rank(chunks, str(args["query"]), limit=int(args.get("limit", 5)))
    if not hits:
        return ToolResult(True, "No documentation matches.", {"hits": 0})
    out = [f"[{i + 1}] {h['source']} - {h['heading']}\n{h['text'][:800]}" for i, h in enumerate(hits)]
    return ToolResult(True, "\n\n".join(out), {"hits": len(hits), "sources": [h["source"] for h in hits]})


def unanswered(db: Any, project_id: int, limit: int = 30) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT a.id, a.conversation_id, a.ts, (SELECT u.content FROM support_messages u WHERE"
        " u.conversation_id=a.conversation_id AND u.role='user' AND u.id < a.id ORDER BY u.id DESC LIMIT 1) AS question"
        " FROM support_messages a JOIN support_conversations c ON c.id=a.conversation_id WHERE c.project_id=? AND"
        " a.role='assistant' AND a.answered=0 ORDER BY a.id DESC LIMIT ?", (project_id, limit))
    return [r for r in rows if r["question"]]


def _unanswered(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    eng = _engine(ctx)
    rows = unanswered(eng.db, ctx.project_id, int(args.get("limit", 30)))
    if not rows:
        return ToolResult(True, "No unanswered questions.", {"count": 0})
    lines = [f"conversation {r['conversation_id']} at {r['ts'][:16]}: {r['question'][:300]}" for r in rows]
    return ToolResult(True, "Questions the assistant could not answer from the documentation:\n" + "\n".join(lines),
                      {"count": len(rows)})


def _tickets(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    rows = _engine(ctx).tickets(ctx.project_id)
    if not rows:
        return ToolResult(True, "No tickets.", {"count": 0})
    return ToolResult(True, "\n".join(f"#{t['id']} [{t['status']}] {t['summary'][:200]}" for t in rows),
                      {"count": len(rows)})


def _ticket(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    eng = _engine(ctx)
    cid = args.get("conversation_id")
    if cid is not None and eng.conversation(int(cid))["project_id"] != ctx.project_id:
        raise PermissionError("That conversation belongs to another project.")
    tid = eng.create_ticket(ctx.project_id, summary=str(args["summary"]), user=f"agent:task{ctx.task_id}",
                            conversation_id=int(cid) if cid is not None else None)
    return ToolResult(True, f"Ticket #{tid} created", {"ticket_id": tid})


def _draft(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    title = str(args["title"]).strip()
    content = str(args["content"])
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60]
    if not slug or not content.strip():
        return ToolResult(False, "Give a title and the guide text.")
    if len(content) > 50_000:
        return ToolResult(False, "The guide is too long (limit 50,000 characters).")
    rel = f"{DRAFT_DIR}/{slug}.md"
    path = ctx.policy.resolve(rel, for_write=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = content if content.lstrip().startswith("#") else f"# {title}\n\n{content}"
    path.write_text(body.rstrip() + "\n\n<!-- Draft by the Production Chatbot Agent. Review it, then move it to"
                    " docs/support/ to publish it to the support assistant. -->\n", encoding="utf-8")
    return ToolResult(True, f"Draft saved to {rel}. It is not used by the assistant until a person moves it to"
                      " docs/support/.", {"path": rel})


def register(reg: ToolRegistry) -> None:
    s, i = {"type": "string"}, {"type": "integer"}
    reg.register(Tool("support_search_docs", "Search the application's approved support documentation (audience"
                      " staff or public) and return the best matching excerpts with their source.",
                      _obj({"query": s, "audience": {"type": "string", "enum": ["staff", "public"]}, "limit": i},
                           ["query"]), "read", _search))
    reg.register(Tool("support_unanswered", "List recent user questions the support assistant could not answer.",
                      _obj({"limit": i}, []), "read", _unanswered))
    reg.register(Tool("support_tickets", "List the application's support tickets.", _obj({}, []), "read", _tickets))
    reg.register(Tool("support_create_ticket", "Open a support ticket (optionally linked to a conversation).",
                      _obj({"summary": s, "conversation_id": i}, ["summary"]), "external", _ticket))
    reg.register(Tool("support_draft_guide", "Save a draft support guide to docs/support_drafts/ for human review."
                      " Drafts are not published to the assistant.", _obj({"title": s, "content": s},
                                                                           ["title", "content"]), "control", _draft))
