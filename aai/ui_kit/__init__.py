"""The UI kit: what the applications that AAI makes look like. It has nothing to do with the look of AAI itself.

design.py decides colours and layout for one application, aai-ui.css and aai-ui.js are the components, examples/ shows them on complete
screens. The parts of those screens between "pattern" comments can be looked up one by one, so a model of any size reads only what it needs."""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path
from typing import Any

from . import design

HERE = Path(__file__).parent
EXAMPLES = HERE / "examples"
_PATTERN = re.compile(r"<!-- pattern: ([a-z-]+) \| (.+?) -->\n?(.*?)<!-- /pattern -->", re.S)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.S)


def _text(name: str) -> str:
    return (HERE / name).read_text(encoding="utf-8")


@cache
def patterns() -> dict[str, dict[str, str]]:
    """Every pattern once: what it is for, its HTML and the example that shows it."""
    out: dict[str, dict[str, str]] = {}
    for page in sorted(EXAMPLES.glob("*.html")):
        for name, use, html in _PATTERN.findall(page.read_text(encoding="utf-8")):
            out.setdefault(name, {"use": use, "html": html.strip(), "example": page.name})
    return dict(sorted(out.items()))


def catalog() -> str:
    """One line for each pattern."""
    return "\n".join(f"{n}: {p['use']}" for n, p in patterns().items())


def pattern(name: str, limit: int = 6000) -> str:
    """The HTML of one pattern, or the list when there is none of that name."""
    found = patterns().get(name.strip().lower().replace(" ", "-").replace("_", "-"))
    if not found:
        return f"There is no pattern {name!r}. There are:\n{catalog()}"
    html = found["html"] if len(found["html"]) <= limit else found["html"][:limit].rsplit("\n", 1)[0] + "\n<!-- and so on -->"
    return f"{found['use']}\nComplete screen: {found['example']}\n\n{html}"


_NAME = re.compile(r"\.([a-zA-Z][\w-]*)")


def _blocks(css: str) -> list[tuple[str, str]]:
    """(what stands before the brace, what is inside) for every block of the outer level."""
    out, depth, start, head = [], 0, 0, ""
    for m in re.finditer(r"[{}]", css):
        if m.group() == "{":
            if not depth:
                head, start = css[start:m.start()].strip(), m.end()
            depth += 1
        else:
            depth -= 1
            if not depth:
                out.append((head, css[start:m.start()].strip()))
                start = m.end()
    return out


def used(css: str, html: str) -> str:
    """Only the rules that this page needs: a page with its own style stays small enough for a model to read."""
    names = {n for value in re.findall(r'class="([^"]*)"', html) for n in value.split()}
    # Commas also stand inside brackets, such as :is(a, b).
    comma = re.compile(r",\s*(?![^()\[\]]*[)\]])")

    def keep(text: str) -> str:
        out = []
        for head, body in _blocks(text):
            if head.startswith("@media"):
                body = "" if "print" in head else keep(body)
            elif not head.startswith("@"):
                head = ", ".join(s for s in comma.split(head) if set(_NAME.findall(s)) <= names)
                body = body if head else ""
            else:
                body = ""
            if body:
                out.append(f"{head} {{ {body} }}")
        return "\n".join(out)
    return keep(re.sub(r"/\*.*?\*/", "", css, flags=re.S))


def style(system: dict[str, Any], html: str) -> str:
    """The colours of all three themes and the used components, for a page that is one file."""
    return re.sub(r"/\*.*?\*/\s*", "", design.css(system), flags=re.S) + used(_text("aai-ui.css"), html)


def advice(domain: str) -> str:
    """What good screens of this kind of business have."""
    d = design.DOMAINS.get(domain) or design.DOMAINS["general"]

    def lines(title: str, items: list[str]) -> str:
        return f"{title}:\n" + "\n".join(f"- {x}" for x in items)
    return "\n".join([f"{d['label']}. {d['direction']}", lines("Principles", d["principles"]), lines("On the dashboard (only what the data model really holds)", d["dashboard"]),
                      lines("Typical screens", d["screens"])])


def files(system: dict[str, Any], *, script: bool = True) -> dict[str, bytes]:
    """The kit for one application: its colours, the components, the fonts and their licences."""
    out = {"theme.css": design.css(system).encode(), "kit.css": _text("aai-ui.css").encode(), "fonts.css": _text("fonts.css").encode()}
    if script:
        out["kit.js"] = _text("aai-ui.js").encode()
    out |= {f"fonts/{p.name}": p.read_bytes() for p in sorted((HERE / "fonts").iterdir()) if p.is_file()}
    out["fonts/ICONS-LICENSE.txt"] = _text("ICONS-LICENSE.txt").encode()
    return out
