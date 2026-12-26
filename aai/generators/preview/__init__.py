"""The preview of an application: its real user interface with sample data in memory, before anything is generated.

``app.js`` is the user interface of the generated applications, built once by ``tools/ui_preview.py``; ``server.ts`` answers in place of
the back end. The page runs in a closed frame without any connection, so a draft can never reach data of AAI."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ... import ui_kit
from ...engineering import blueprint, screen_layout
from ...ui_kit import design
from .. import definition

HERE = Path(__file__).parent
REACT = HERE.parent / "react" / "src"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src data:; connect-src 'none'; "
       "form-action 'none'; base-uri 'none'; sandbox allow-scripts allow-forms")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2"}


def constants() -> dict[str, str]:
    """What the templates of the user interface hold in the preview: the look comes with each draft."""
    return {"NAME": "Preview", "LOOK": "(window as unknown as { PREVIEW: { look: unknown } }).PREVIEW.look",
            "SCREENS": "(window as unknown as { PREVIEW: { screens: Record<string, Layout> } }).PREVIEW.screens",
            "TONES": "\n".join(f"  ['{n}', /{rx.pattern}/]," for n, rx in design.TONES), "ICONS": "\n".join(f"  ['{n}', /{rx.pattern}/]," for n, rx in design.ICONS)}


def fingerprint() -> str:
    """Changes with everything that goes into app.js."""
    parts = [p for p in sorted([*REACT.glob("*.ts*"), *HERE.glob("*.ts")], key=lambda p: (p.parent.name, p.name)) if ".test." not in p.name]
    made = hashlib.sha256(json.dumps(constants()).encode())
    for p in parts:
        made.update(p.name.encode() + p.read_bytes().replace(b"\r\n", b"\n"))
    return made.hexdigest()


def file(name: str) -> bytes | None:
    """One file of the page."""
    if name in ("index.html", "start.js", "app.js"):
        return (HERE / name).read_bytes()
    if name == "app.css" or name.startswith("fonts/"):
        kit = ui_kit.files(design.system("Preview", "", {}), script=False)
        got = b"\n".join(kit_part if isinstance(kit_part, bytes) else kit_part.encode() for kit_part in (kit["fonts.css"], kit["kit.css"], (REACT / "style.css").read_bytes())) if name == "app.css" else kit.get(name)
        return got
    return None


def draft(bp: dict[str, Any], look: dict[str, Any]) -> dict[str, Any]:
    """What the page needs of a blueprint without problems. ``look``: its design system."""
    app = definition.define(bp)
    keep = {"name", "name_ar", "languages", "currency", "timezone", "modules", "entities", "reports", "roles"}
    return {"app": {k: v for k, v in app.items() if k in keep}, "screens": screen_layout.layout(app, bp), "css": design.css(look), "digest": blueprint.digest(bp),
            "look": {"navigation": look["navigation"], "theme": look["theme"], "icon": look["icon"], "name_ar": app["name_ar"]}}
