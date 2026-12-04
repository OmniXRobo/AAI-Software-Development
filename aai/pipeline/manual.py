"""User manual publishing: the Documentation agent's Markdown manual becomes an offline help site and a PDF.

Output, inside the delivered application's workspace (so it ships with the application):

* ``help/index.html``  the manual as one page with a table of contents; every ``##`` section gets an anchor
  (``#screen-trip-create`` style ids from the heading or an explicit ``{#id}``);
* ``help/help.css``    its styles (light and dark, right-to-left when the manual is Arabic);
* ``help/f1-help.js``  a small script for the application's pages: F1 opens the help page at the section named by
  the page's ``data-help-id`` (on ``<body>`` or the focused element), or at the start;
* ``help/USER_MANUAL.pdf`` the same content rendered by the installed Edge/Chromium.

The Markdown converter is deliberately small and escapes everything: the manual is text written by a model, so no
raw HTML from it reaches the page.
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any, Callable

SLUG = re.compile(r"[^a-z0-9]+")


def slug(text: str) -> str:
    return SLUG.sub("-", text.lower()).strip("-")[:60] or "section"


def _inline(text: str) -> str:
    t = html.escape(text, quote=True)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", t)
    # links only to sections of the manual itself
    t = re.sub(r"\[([^\]]+)\]\(#([a-z0-9-]+)\)", r'<a href="#\2">\1</a>', t)
    return t


def markdown_to_html(md: str) -> tuple[str, list[tuple[int, str, str]]]:
    """Return (body html, table of contents [(level, id, title)])."""
    out: list[str] = []
    toc: list[tuple[int, str, str]] = []
    used: set[str] = set()
    para: list[str] = []
    list_kind: str | None = None
    in_code = False
    code: list[str] = []

    def flush() -> None:
        nonlocal list_kind
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()
        if list_kind:
            out.append(f"</{list_kind}>")
            list_kind = None

    for raw in md.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
                code.clear()
                in_code = False
            else:
                flush()
                in_code = True
            continue
        if in_code:
            code.append(raw)
            continue
        m = re.match(r"^(#{1,4})\s+(.*?)\s*(\{#([a-z0-9-]+)\})?$", line)
        if m:
            flush()
            level, title = len(m.group(1)), m.group(2)
            hid = m.group(4) or slug(title)
            base, n = hid, 2
            while hid in used:
                hid, n = f"{base}-{n}", n + 1
            used.add(hid)
            if level >= 2:
                toc.append((level, hid, title))
            out.append(f'<h{level} id="{hid}">{_inline(title)}</h{level}>')
            continue
        m = re.match(r"^\s*([-*]|\d+[.)])\s+(.*)$", line)
        if m:
            if para:
                out.append("<p>" + _inline(" ".join(para)) + "</p>")
                para.clear()
            kind = "ol" if m.group(1)[0].isdigit() else "ul"
            if list_kind != kind:
                if list_kind:
                    out.append(f"</{list_kind}>")
                out.append(f"<{kind}>")
                list_kind = kind
            out.append("<li>" + _inline(m.group(2)) + "</li>")
            continue
        if not line.strip():
            flush()
            continue
        if line.startswith("|") and line.endswith("|"):
            flush()
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                continue
            out.append("<div class=\"row\">" + "".join(f"<span>{_inline(c)}</span>" for c in cells) + "</div>")
            continue
        para.append(line.strip())
    if in_code:
        out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
    flush()
    return "\n".join(out), toc


CSS = """:root{--bg:#fff;--fg:#1d2433;--muted:#5b6475;--line:#d9dee7;--accent:#1f5fbf}
@media (prefers-color-scheme:dark){:root{--bg:#141820;--fg:#e6e9ef;--muted:#9aa3b2;--line:#2c3340;--accent:#7aa7ff}}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 "Segoe UI",Tahoma,Arial,sans-serif}
header{padding:20px 24px;border-bottom:1px solid var(--line)}header h1{margin:0;font-size:24px}
.layout{display:grid;grid-template-columns:260px 1fr;gap:24px;padding:24px}
nav a{display:block;color:var(--accent);text-decoration:none;padding:3px 0}nav .l3{padding-inline-start:14px}
main{max-width:860px}h2{border-top:1px solid var(--line);padding-top:18px;margin-top:28px}
code,pre{font-family:Consolas,monospace;background:rgba(127,127,127,.12);border-radius:4px}pre{padding:10px;overflow:auto}
.row{display:flex;gap:12px;border-bottom:1px solid var(--line);padding:4px 0}.row span{flex:1}
:target{scroll-margin-top:12px;outline:2px solid var(--accent);outline-offset:6px}
@media (max-width:720px){.layout{grid-template-columns:1fr}}
@media print{nav{display:none}.layout{display:block}}
"""

F1_SCRIPT = """/* AAI user manual: press F1 on any page to open the manual at the matching section.
   Mark a page with <body data-help-id="trip-create"> (or any focused element with data-help-id). */
(function () {
  var base = (document.currentScript && document.currentScript.getAttribute("data-help-base")) || "help/index.html";
  document.addEventListener("keydown", function (e) {
    if (e.key !== "F1") return;
    e.preventDefault();
    var el = document.activeElement, id = "";
    while (el && !id) { id = el.getAttribute && el.getAttribute("data-help-id"); el = el.parentElement; }
    id = id || (document.body && document.body.getAttribute("data-help-id")) || "";
    window.open(base + (id ? "#" + encodeURIComponent(id) : ""), "aai-help", "noopener");
  });
})();
"""


def page(title: str, body: str, toc: list[tuple[int, str, str]], *, rtl: bool, for_pdf: bool = False) -> str:
    nav = "".join(f'<a class="l{lvl}" href="#{hid}">{html.escape(t)}</a>' for lvl, hid, t in toc)
    css = f"<style>{CSS}</style>" if for_pdf else '<link rel="stylesheet" href="help.css">'
    return (f'<!doctype html><html lang="{"ar" if rtl else "en"}" dir="{"rtl" if rtl else "ltr"}"><head>'
            f'<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'self\' \'unsafe-inline\'; img-src \'self\' data:">'
            f"<title>{html.escape(title)}</title>{css}</head><body>"
            f"<header><h1>{html.escape(title)}</h1></header><div class=\"layout\">"
            f'<nav aria-label="Contents">{nav}</nav><main>{body}</main></div></body></html>')


def publish(workspace: Path, *, title: str, pdf: Callable[[str], bytes] | None) -> dict[str, Any]:
    src = workspace / "docs/aai/USER_MANUAL.md"
    md = src.read_text(encoding="utf-8")
    body, toc = markdown_to_html(md)
    rtl = len(re.findall(r"[؀-ۿ]", md)) > len(md) * 0.3
    out = workspace / "help"
    out.mkdir(exist_ok=True)
    (out / "index.html").write_text(page(title, body, toc, rtl=rtl), encoding="utf-8")
    (out / "help.css").write_text(CSS, encoding="utf-8")
    (out / "f1-help.js").write_text(F1_SCRIPT, encoding="utf-8")
    result: dict[str, Any] = {"sections": len(toc), "help": "help/index.html", "f1_script": "help/f1-help.js",
                              "anchors": [hid for _, hid, _ in toc], "pdf": None}
    if pdf is not None:
        data = pdf(page(title, body, toc, rtl=rtl, for_pdf=True))
        (out / "USER_MANUAL.pdf").write_bytes(data)
        result["pdf"] = "help/USER_MANUAL.pdf"
        result["pdf_bytes"] = len(data)
    return result
