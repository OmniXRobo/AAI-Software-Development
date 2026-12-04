"""User manual publishing: the Documentation agent's Markdown manuals become an offline bilingual help site,
PDFs and narrated videos.

Sources (in the delivered application's workspace):

* ``docs/aai/USER_MANUAL.md``     English manual (or the only manual, in whatever language it is written);
* ``docs/aai/USER_MANUAL.ar.md``  Arabic manual, with the same ``{#id}`` section anchors as the English one;
* ``docs/aai/screenshots/*.png``  screenshots referenced from the manuals as ``![Trip screen](screenshots/trip.png)``.

Output, inside the workspace (so it ships with the application):

* ``help/index.html``          language choice (English / العربية); the choice is remembered in the browser;
* ``help/<lang>/index.html``   the manual with a table of contents, photos, the narrated video (with subtitles and
  "play this part" links) and a link to the same section in the other language;
* ``help/<lang>/USER_MANUAL.pdf`` the manual as PDF (photos included), rendered by the installed Edge/Chromium;
* ``help/<lang>/manual.mp4`` (or ``.webm``) and ``manual.vtt``: the narrated video, see ``manual_video``;
* ``help/img/``                the screenshots used; ``help/help.css``, ``help/lang.js``;
* ``help/f1-help.js``          for the application's pages: F1 opens the help in the remembered language (or the
  page's ``lang``) at the section named by the focused element's or page's ``data-help-id``.

The Markdown converter is deliberately small and escapes everything: the manual is text written by a model, so no
raw HTML from it reaches the page. Images may only come from the workspace's screenshots folder.
"""

from __future__ import annotations

import base64
import html
import re
import shutil
from pathlib import Path
from typing import Any, Callable

SLUG = re.compile(r"[^a-z0-9]+")
IMAGE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,100}\.(png|jpe?g|webp)$", re.I)
SOURCES = {"en": "docs/aai/USER_MANUAL.md", "ar": "docs/aai/USER_MANUAL.ar.md"}
LANG_NAMES = {"en": "English", "ar": "العربية"}
UI = {
    "en": {"contents": "Contents", "video": "Video guide", "play": "Play this part", "pdf": "Download PDF",
           "other": "العربية", "choose": "Choose the language of the user manual", "no_video":
           "The narrated video is not available for this manual."},
    "ar": {"contents": "المحتويات", "video": "دليل الفيديو", "play": "تشغيل هذا الجزء", "pdf": "تنزيل PDF",
           "other": "English", "choose": "اختر لغة دليل المستخدم", "no_video": "فيديو الشرح غير متوفر لهذا الدليل."},
}


def slug(text: str) -> str:
    return SLUG.sub("-", text.lower()).strip("-")[:60] or "section"


def is_arabic(md: str) -> bool:
    letters = re.findall(r"[^\W\d_]", md)
    return bool(letters) and len(re.findall(r"[؀-ۿ]", md)) > len(letters) * 0.3


def _image_ref(src: str) -> str | None:
    """Only screenshots from the workspace: 'screenshots/x.png' or 'docs/aai/screenshots/x.png'."""
    src = src.strip()
    for prefix in ("docs/aai/screenshots/", "screenshots/", "../screenshots/"):
        if src.startswith(prefix):
            name = src[len(prefix):]
            return name if IMAGE_NAME.match(name) else None
    return None


def _inline(text: str) -> str:
    t = html.escape(text, quote=True)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", t)
    # links only to sections of the manual itself
    t = re.sub(r"\[([^\]]+)\]\(#([a-z0-9-]+)\)", r'<a href="#\2">\1</a>', t)
    return t


def markdown_to_html(md: str, *, image: Callable[[str, str], str] | None = None
                     ) -> tuple[str, list[tuple[int, str, str]]]:
    """Return (body html, table of contents [(level, id, title)]).

    ``image(name, alt)`` returns the ``<img>`` markup for an allowed screenshot; without it images are dropped."""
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
        m = re.match(r"^\s*!\[([^\]]*)\]\(([^)\s]+)\)\s*$", line)
        if m:
            flush()
            name = _image_ref(m.group(2))
            if name and image:
                markup = image(name, m.group(1))
                if markup:
                    out.append(markup)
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


def section_ids(md: str) -> list[str]:
    return [hid for lvl, hid, _ in markdown_to_html(md)[1] if lvl == 2]


def sections(md: str) -> list[dict[str, Any]]:
    """The manual split at '## ' headings: [{id, title, text (plain, for narration), images}]."""
    out: list[dict[str, Any]] = []
    intro: dict[str, Any] = {"id": "", "title": "", "lines": [], "images": []}
    cur = intro
    in_code = False
    used: set[str] = set()
    for raw in md.splitlines():
        line = raw.strip()
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = re.match(r"^(#{1,4})\s+(.*?)\s*(\{#([a-z0-9-]+)\})?$", line)
        if m and len(m.group(1)) == 2:
            hid = m.group(4) or slug(m.group(2))
            base, n = hid, 2
            while hid in used:
                hid, n = f"{base}-{n}", n + 1
            used.add(hid)
            cur = {"id": hid, "title": m.group(2), "lines": [], "images": []}
            out.append(cur)
            continue
        if m and len(m.group(1)) == 1:
            intro["title"] = intro["title"] or m.group(2)
            continue
        img = re.match(r"^!\[([^\]]*)\]\(([^)\s]+)\)$", line)
        if img:
            name = _image_ref(img.group(2))
            if name:
                cur["images"].append(name)
            continue
        if re.fullmatch(r"\|?\s*:?-{2,}.*", line):
            continue
        if line.startswith("|"):
            line = ", ".join(c.strip() for c in line.strip("|").split("|") if c.strip()) + "."
        line = re.sub(r"^\s*([-*]|\d+[.)])\s+", "", line)
        if m:  # ### sub-heading: read as a sentence
            line = m.group(2) + "."
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"[`*_]{1,2}", "", line).strip()
        if line:
            cur["lines"].append(line)
    if intro["lines"] or intro["images"]:
        out.insert(0, {**intro, "id": "introduction", "title": intro["title"] or ""})
    for s in out:
        s["text"] = " ".join(s.pop("lines"))
    return out


CSS = """:root{--bg:#fff;--fg:#1d2433;--muted:#5b6475;--line:#d9dee7;--accent:#1f5fbf}
@media (prefers-color-scheme:dark){:root{--bg:#141820;--fg:#e6e9ef;--muted:#9aa3b2;--line:#2c3340;--accent:#7aa7ff}}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 "Segoe UI",Tahoma,Arial,sans-serif}
header{display:flex;gap:16px;align-items:center;justify-content:space-between;padding:20px 24px;border-bottom:1px solid var(--line)}
header h1{margin:0;font-size:24px}header nav a{margin-inline-start:14px}
a{color:var(--accent)}
.layout{display:grid;grid-template-columns:260px 1fr;gap:24px;padding:24px}
.toc a{display:block;text-decoration:none;padding:3px 0}.toc .l3{padding-inline-start:14px}
main{max-width:900px}h2{border-top:1px solid var(--line);padding-top:18px;margin-top:28px}
code,pre{font-family:Consolas,monospace;background:rgba(127,127,127,.12);border-radius:4px}pre{padding:10px;overflow:auto}
.row{display:flex;gap:12px;border-bottom:1px solid var(--line);padding:4px 0}.row span{flex:1}
figure{margin:14px 0}figure img{max-width:100%;border:1px solid var(--line);border-radius:6px}
figcaption{color:var(--muted);font-size:14px}
.video{margin:0 0 20px}.video video{width:100%;max-height:70vh;background:#000;border-radius:8px}
.play{font-size:14px}
.choose{max-width:520px;margin:12vh auto;text-align:center;padding:24px}
.choose a{display:block;margin:14px 0;padding:18px;border:1px solid var(--line);border-radius:10px;font-size:22px;text-decoration:none}
:target{scroll-margin-top:12px;outline:2px solid var(--accent);outline-offset:6px}
@media (max-width:720px){.layout{grid-template-columns:1fr}}
@media print{.toc,.video,.play,header nav{display:none}.layout{display:block}}
"""

LANG_SCRIPT = """/* AAI user manual: remember the reader's language and keep the section when switching language. */
(function () {
  var links = document.querySelectorAll("a[data-lang]");
  for (var i = 0; i < links.length; i++) {
    links[i].addEventListener("click", function (e) {
      try { localStorage.setItem("aai-help-lang", this.getAttribute("data-lang")); } catch (err) { /* private mode */ }
      if (location.hash) { this.setAttribute("href", this.getAttribute("href").split("#")[0] + location.hash); }
    });
  }
  /* "play this part": seek the video on this page instead of opening the file on its own */
  var player = document.querySelector("#video video");
  var plays = document.querySelectorAll("p.play a[data-t]");
  for (var j = 0; j < plays.length; j++) {
    plays[j].addEventListener("click", function (e) {
      if (!player) return;
      e.preventDefault();
      player.currentTime = parseFloat(this.getAttribute("data-t")) || 0;
      player.scrollIntoView({behavior: "smooth", block: "center"});
      var p = player.play(); if (p && p.catch) { p.catch(function () { /* autoplay refused: user presses play */ }); }
    });
  }
  if (document.body.getAttribute("data-page") === "choose") {
    var saved = null;
    try { saved = localStorage.getItem("aai-help-lang"); } catch (err) { saved = null; }
    if (saved === "en" || saved === "ar") {
      var target = document.querySelector('a[data-lang="' + saved + '"]');
      if (target) { location.replace(target.getAttribute("href") + location.hash); }
    }
  }
})();
"""

F1_SCRIPT = """/* AAI user manual: press F1 on any page to open the manual at the matching section, in the reader's language.
   Mark a page with <body data-help-id="trip-create"> (or any focused element with data-help-id).
   <script src="help/f1-help.js" data-help-base="help/"></script> */
(function () {
  var s = document.currentScript;
  var base = (s && s.getAttribute("data-help-base")) || "help/";
  base = base.replace(/index\\.html$/, "");
  if (base.slice(-1) !== "/") { base += "/"; }
  document.addEventListener("keydown", function (e) {
    if (e.key !== "F1") return;
    e.preventDefault();
    var el = document.activeElement, id = "";
    while (el && !id) { id = el.getAttribute && el.getAttribute("data-help-id"); el = el.parentElement; }
    id = id || (document.body && document.body.getAttribute("data-help-id")) || "";
    var lang = null;
    try { lang = localStorage.getItem("aai-help-lang"); } catch (err) { lang = null; }
    if (lang !== "en" && lang !== "ar") { lang = (s && s.getAttribute("data-help-lang")) || ""; }  /* else: choose */
    var url = base + (lang === "en" || lang === "ar" ? lang + "/index.html" : "index.html");
    window.open(url + (id ? "#" + encodeURIComponent(id) : ""), "aai-help", "noopener");
  });
})();
"""

CSP = ("default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self';"
       " script-src 'self'")


def _head(title: str, lang: str, css_href: str | None) -> str:
    css = f'<link rel="stylesheet" href="{css_href}">' if css_href else f"<style>{CSS}</style>"
    return (f'<!doctype html><html lang="{lang}" dir="{"rtl" if lang == "ar" else "ltr"}"><head>'
            '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            f"<title>{html.escape(title)}</title>{css}</head>")


def page(title: str, body: str, toc: list[tuple[int, str, str]], *, rtl: bool = False, lang: str | None = None,
         for_pdf: bool = False, video: dict[str, Any] | None = None, other: str | None = None,
         pdf_href: str | None = None, nested: bool = False) -> str:
    lang = lang or ("ar" if rtl else "en")
    ui = UI.get(lang, UI["en"])
    up = "../" if nested else ""
    nav = "".join(f'<a class="l{lvl}" href="#{hid}">{html.escape(t)}</a>' for lvl, hid, t in toc)
    links = []
    if not for_pdf:
        if other:
            links.append(f'<a href="../{other}/index.html" data-lang="{other}" lang="{other}">{UI[lang]["other"]}</a>')
        if pdf_href:
            links.append(f'<a href="{pdf_href}">{ui["pdf"]}</a>')
    video_html = ""
    if video and not for_pdf:
        kind = "video/mp4" if video["file"].endswith(".mp4") else "video/webm"
        track = (f'<track kind="subtitles" src="{video["subtitles"]}" srclang="{lang}" label="{LANG_NAMES[lang]}"'
                 ' default>') if video.get("subtitles") else ""
        video_html = (f'<section class="video" id="video"><h2>{ui["video"]}</h2><video controls preload="metadata">'
                      f'<source src="{video["file"]}" type="{kind}">{track}</video></section>')
        for sec in video.get("chapters", []):  # "play this part" after each section heading
            body = re.sub(rf'(<h2 id="{re.escape(sec["id"])}">.*?</h2>)',
                          lambda m, s=sec: m.group(1) + f'<p class="play"><a href="{video["file"]}#t='
                          f'{s["start"]:.1f}" data-t="{s["start"]:.1f}">▶ {ui["play"]}</a></p>', body, count=1)
    script = "" if for_pdf else f'<script src="{up}lang.js"></script>'
    return (_head(title, lang, None if for_pdf else f"{up}help.css") + '<body data-page="manual">'
            f'<header><h1>{html.escape(title)}</h1><nav>{"".join(links)}</nav></header><div class="layout">'
            f'<nav class="toc" aria-label="{ui["contents"]}">{nav}</nav><main>{video_html}{body}</main></div>'
            f"{script}</body></html>")


def chooser(title: str, langs: list[str]) -> str:
    links = "".join(f'<a href="{lg}/index.html" data-lang="{lg}" lang="{lg}" dir="{"rtl" if lg == "ar" else "ltr"}">'
                    f"{LANG_NAMES[lg]}</a>" for lg in langs)
    prompt = " · ".join(f'<span lang="{lg}">{UI[lg]["choose"]}</span>' for lg in langs)
    return (_head(title, "en", "help.css") + '<body data-page="choose"><div class="choose">'
            f"<h1>{html.escape(title)}</h1><p>{prompt}</p>{links}</div>"
            '<script src="lang.js"></script></body></html>')


def manual_sources(workspace: Path) -> dict[str, str]:
    """{lang: markdown}. USER_MANUAL.md is English unless it is written in Arabic and there is no .ar file."""
    out: dict[str, str] = {}
    main = workspace / SOURCES["en"]
    ar = workspace / SOURCES["ar"]
    if ar.is_file():
        out["ar"] = ar.read_text(encoding="utf-8")
    if main.is_file():
        text = main.read_text(encoding="utf-8")
        out["ar" if is_arabic(text) and "ar" not in out else "en"] = text
    return out


def publish(workspace: Path, *, title: str, pdf: Callable[[str], bytes] | None,
            video: Callable[..., dict[str, Any]] | None = None, titles: dict[str, str] | None = None
            ) -> dict[str, Any]:
    """Build the help site. ``video(lang=, title=, sections=, images=, out_dir=)`` makes the narrated video and
    returns {file, subtitles, chapters, seconds, codec}; it raises when it cannot (the caller decides what that means)."""
    srcs = manual_sources(workspace)
    if not srcs:
        raise FileNotFoundError(f"{SOURCES['en']} does not exist")
    out = workspace / "help"
    out.mkdir(exist_ok=True)
    shots = workspace / "docs/aai/screenshots"
    used_images: set[str] = set()

    def img_tag(name: str, alt: str, *, inline: bool = False) -> str:
        f = shots / name
        if not f.is_file():
            return ""
        used_images.add(name)
        if inline:
            mime = "image/png" if name.lower().endswith(".png") else \
                "image/webp" if name.lower().endswith(".webp") else "image/jpeg"
            src = f"data:{mime};base64," + base64.b64encode(f.read_bytes()).decode()
        else:
            src = f"../img/{html.escape(name, quote=True)}"
        cap = f"<figcaption>{_inline(alt)}</figcaption>" if alt else ""
        return f'<figure><img src="{src}" alt="{html.escape(alt, quote=True)}" loading="lazy">{cap}</figure>'

    langs = [lg for lg in ("en", "ar") if lg in srcs]
    result: dict[str, Any] = {"languages": langs, "help": "help/index.html", "f1_script": "help/f1-help.js",
                              "manuals": {}, "videos": {}, "video_errors": {}}
    for lg in langs:
        md = srcs[lg]
        t = (titles or {}).get(lg) or title
        body, toc = markdown_to_html(md, image=img_tag)
        d = out / lg
        d.mkdir(exist_ok=True)
        vid = None
        if video is not None:
            try:
                vid = video(lang=lg, title=t, sections=sections(md), images=shots, out_dir=d)
            except Exception as e:  # recorded; the stage decides whether a missing video blocks the release
                result["video_errors"][lg] = str(e)
        info: dict[str, Any] = {"help": f"help/{lg}/index.html", "sections": len(toc),
                                "anchors": [hid for _, hid, _ in toc], "pdf": None}
        pdf_href = None
        if pdf is not None:
            pbody, _ = markdown_to_html(md, image=lambda n, a: img_tag(n, a, inline=True))
            data = pdf(page(t, pbody, toc, lang=lg, for_pdf=True))
            (d / "USER_MANUAL.pdf").write_bytes(data)
            info["pdf"], info["pdf_bytes"], pdf_href = f"help/{lg}/USER_MANUAL.pdf", len(data), "USER_MANUAL.pdf"
        other = next((o for o in langs if o != lg), None)
        (d / "index.html").write_text(page(t, body, toc, lang=lg, video=vid, other=other, pdf_href=pdf_href,
                                           nested=True), encoding="utf-8")
        if vid:
            result["videos"][lg] = {k: (f"help/{lg}/{v}" if k in ("file", "subtitles") else v)
                                    for k, v in vid.items()}
        result["manuals"][lg] = info
    if used_images:
        (out / "img").mkdir(exist_ok=True)
        for name in sorted(used_images):
            shutil.copyfile(shots / name, out / "img" / name)
    (out / "index.html").write_text(chooser(title, langs), encoding="utf-8")
    (out / "help.css").write_text(CSS, encoding="utf-8")
    (out / "lang.js").write_text(LANG_SCRIPT, encoding="utf-8")
    (out / "f1-help.js").write_text(F1_SCRIPT, encoding="utf-8")
    first = result["manuals"][langs[0]]
    result.update({"sections": first["sections"], "anchors": first["anchors"], "pdf": first["pdf"],
                   "pdf_bytes": first.get("pdf_bytes"),
                   "images": sorted(used_images)})
    return result
