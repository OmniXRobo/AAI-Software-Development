"""HTML to PDF through the browser that is already on the server (Microsoft Edge on Windows 11).

Edge renders Arabic shaping and right-to-left layout correctly, so no extra PDF library or font package is needed.
The page is loaded from a string with JavaScript disabled and every network request blocked, so a report cannot
pull anything from outside.
"""

from __future__ import annotations

import base64
import os
from contextlib import contextmanager
from html import escape
from typing import Any, Iterator

from ..browsers import launch_candidates


class PdfError(RuntimeError):
    pass


@contextmanager
def _browser(executable_path: str | None, what: str) -> Iterator[Any]:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # pragma: no cover - depends on installation
        raise PdfError(f"Playwright is not installed ({e})") from e
    exe = executable_path or os.environ.get("AAI_BROWSER_EXECUTABLE")
    candidates: list[dict[str, Any]] = ([{"executable_path": exe}] if exe else
                                        [{"channel": "msedge"}, {"channel": "chrome"}] + launch_candidates())
    errors = []
    with sync_playwright() as p:
        browser = None
        for extra in candidates:
            try:
                browser = p.chromium.launch(headless=True, **extra)
                break
            except Exception as e:
                errors.append(f"{extra or 'bundled chromium'}: {str(e).splitlines()[0]}")
        if browser is None:
            raise PdfError(f"No browser available to render {what}. Tried " + "; ".join(errors))
        try:
            yield browser
        finally:
            browser.close()


def _page(browser: Any, **options: Any) -> Any:
    ctx = browser.new_context(java_script_enabled=False, **options)
    ctx.route("**/*", lambda route: route.abort())
    return ctx.new_page()


def html_to_pdf(html: str, *, landscape: bool = False, executable_path: str | None = None) -> bytes:
    with _browser(executable_path, "the PDF") as browser:
        page = _page(browser)
        page.set_content(html, wait_until="load")
        return page.pdf(format="A4", landscape=landscape, print_background=True,
                        margin={"top": "14mm", "bottom": "14mm", "left": "12mm", "right": "12mm"})


def html_to_pngs(pages: list[str], *, width: int = 1280, height: int = 720,
                 executable_path: str | None = None) -> list[bytes]:
    """Screenshots of HTML pages at a fixed size (video slides), with the same browser and isolation as PDFs."""
    with _browser(executable_path, "the video slides") as browser:
        page = _page(browser, viewport={"width": width, "height": height})
        shots = []
        for html in pages:
            page.set_content(html, wait_until="load")
            shots.append(page.screenshot(type="png"))
        return shots


def screens_to_pdf(title: str, screens: list[tuple[str, str]], *, executable_path: str | None = None) -> bytes:
    """One landscape page for each (name, HTML) with the whole screen on it, as a person sees it on a desktop."""
    with _browser(executable_path, "the PDF") as browser:
        page = _page(browser, viewport={"width": 1280, "height": 800}, device_scale_factor=1.5)
        parts = []
        for n, (name, html) in enumerate(screens, 1):
            page.set_content(html, wait_until="load")
            tall = min(6000, int(page.evaluate("document.documentElement.scrollHeight")))
            if tall > 800:  # the menu beside the page is as high as the window
                page.set_viewport_size({"width": 1280, "height": tall})
            shot = base64.b64encode(page.screenshot(type="jpeg", quality=88, full_page=True)).decode()
            if tall > 800:
                page.set_viewport_size({"width": 1280, "height": 800})
            parts.append(f'<section><header><b>{escape(name)}</b><span>{escape(title)} · {n} / {len(screens)}</span></header>'
                         f'<img alt="{escape(name, quote=True)}" src="data:image/jpeg;base64,{shot}"></section>')
        style = ("*{box-sizing:border-box}body{margin:0;font:10pt 'Segoe UI',Arial,sans-serif;color:#222}section{height:189mm;break-after:page;overflow:hidden}section:last-child{break-after:auto}"
                 "header{display:flex;justify-content:space-between;height:8mm}img{display:block;margin:auto;max-width:100%;max-height:180mm;border:1px solid #ccc}")
        sheet = _page(browser)
        sheet.set_content(f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{escape(title)}</title><style>{style}</style></head><body>{''.join(parts)}</body></html>", wait_until="load")
        return sheet.pdf(format="A4", landscape=True, print_background=True, margin=dict.fromkeys(("top", "bottom", "left", "right"), "10mm"))
