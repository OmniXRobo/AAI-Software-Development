"""HTML to PDF through the browser that is already on the server (Microsoft Edge on Windows 11).

Edge renders Arabic shaping and right-to-left layout correctly, so no extra PDF library or font package is needed.
The page is loaded from a string with JavaScript disabled and every network request blocked, so a report cannot
pull anything from outside.
"""

from __future__ import annotations

import os
from typing import Any

from ..browsers import launch_candidates


class PdfError(RuntimeError):
    pass


def html_to_pdf(html: str, *, landscape: bool = False, executable_path: str | None = None) -> bytes:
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
            raise PdfError("No browser available to render the PDF. Tried " + "; ".join(errors))
        try:
            ctx = browser.new_context(java_script_enabled=False)
            ctx.route("**/*", lambda route: route.abort())
            page = ctx.new_page()
            page.set_content(html, wait_until="load")
            return page.pdf(format="A4", landscape=landscape, print_background=True,
                            margin={"top": "14mm", "bottom": "14mm", "left": "12mm", "right": "12mm"})
        finally:
            browser.close()


def html_to_pngs(pages: list[str], *, width: int = 1280, height: int = 720,
                 executable_path: str | None = None) -> list[bytes]:
    """Screenshots of HTML pages at a fixed size (video slides), with the same browser and isolation as PDFs."""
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
            raise PdfError("No browser available to render the video slides. Tried " + "; ".join(errors))
        try:
            ctx = browser.new_context(java_script_enabled=False, viewport={"width": width, "height": height})
            ctx.route("**/*", lambda route: route.abort())
            page = ctx.new_page()
            shots = []
            for html in pages:
                page.set_content(html, wait_until="load")
                shots.append(page.screenshot(type="png"))
            return shots
        finally:
            browser.close()
