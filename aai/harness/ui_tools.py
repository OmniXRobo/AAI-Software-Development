"""Two tools for agents that write a user interface themselves: look up one finished pattern, and put the UI kit into the application.

A small model writes a good page when it sees one that is close to what it needs. So it asks for "data-table" or "form" and gets the HTML
of exactly that part, instead of a long text about design in every prompt."""

from __future__ import annotations

import json
from typing import Any

from .. import ui_kit
from ..ui_kit import design
from .tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj

NAMES = {"ui_pattern", "ui_kit_install"}
HINT = (" Build the user interface with AAI's UI kit: ui_kit_install puts its styles, script and fonts into the application, ui_pattern gives the HTML of one part"
        " (menu, data-table, form, key-figures, chart-card, dialog ...) and the advice for this kind of business. Use the colour variables of theme.css, never a colour of your"
        " own; every text in English and Arabic; show real data or say that there is none.")


def _system(ctx: ToolContext) -> dict[str, Any]:
    """The design that was approved for this project, otherwise what fits the words of its documents."""
    def read(rel: str) -> str:
        path = ctx.policy.resolve(rel)
        return path.read_text(encoding="utf-8", errors="replace")[:200_000] if path.is_file() else ""

    def data(rel: str) -> dict[str, Any]:
        try:
            found = json.loads(read(rel) or "{}")
        except ValueError:
            return {}
        return found if isinstance(found, dict) else {}
    screens = data("docs/aai/design_screens.json")
    wish = {**design.valid(screens.get("direction")), **design.valid(data("docs/aai/design_inputs/THEME.json")), **design.valid(screens.get("look"))}
    about = read("docs/aai/REQUIREMENTS.md")[:6000]
    name = next((line.lstrip("# ").strip() for line in about.splitlines() if line.startswith("# ")), "Application")
    return design.system(name[:120], wish.get("domain") or design.choose(about), wish)


def _pattern(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    name = str(args.get("name") or "").strip()
    if not name:
        return ToolResult(True, f"{ui_kit.advice(_system(ctx)['domain'])}\n\nPatterns (ask for one by its name):\n{ui_kit.catalog()}")
    found = ui_kit.pattern(name)
    return ToolResult(not found.startswith("There is no pattern"), found)


def _install(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    folder = str(args["folder"]).strip().strip("/")
    system = _system(ctx)
    files = {n: d for n, d in ui_kit.files(system).items()} | {"DESIGN_SYSTEM.md": design.document(system).encode()}
    for name, content in files.items():
        path = ctx.policy.resolve(f"{folder}/{name}", for_write=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return ToolResult(True, f"{len(files)} files are in {folder}/. Load them in this order in every page: fonts.css, theme.css, kit.css, and kit.js with defer."
                            f" <html lang=\"en\" dir=\"ltr\" data-theme=\"{system['theme']}\">. A text in both languages: <span data-ar=\"العربية\">English</span>."
                            " kit.js switches theme and language, sorts and filters tables, checks forms and draws charts. Do not change these files: put own rules in a file beside them.",
                      {"files": sorted(f"{folder}/{n}" for n in files)})


def register(reg: ToolRegistry) -> None:
    text = {"type": "string"}
    reg.register(Tool("ui_pattern", "Get the HTML of one part of a professional business screen from the UI kit. Without a name: the list of patterns and the advice for this"
                      " kind of business.", _obj({"name": text}, []), "read", _pattern))
    reg.register(Tool("ui_kit_install", "Write the UI kit with this project's colours (light, dark, premium), English/Arabic script and fonts into a folder of static files.",
                      _obj({"folder": text}, ["folder"]), "write", _install))
