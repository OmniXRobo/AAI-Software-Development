"""Browser automation adapter (Playwright with the PC's installed Edge or Chrome).

Used by the Legacy Application Discovery and Playwright Automation agents to explore a configured
web application, and to turn what the agent really did into a replayable Playwright script.

Safety rules:
* The browser may only reach the connection's own host and its listed ``allowed_hosts``; every
  other request (including redirects and sub-resources) is aborted, so page content cannot make
  the agent leak data to other sites.
* ``environment: production`` connections are read-only by default: no clicking or typing.
* Passwords are filled with ``browser_fill_secret`` from the secret store; the model never sees
  them and exported scripts read them from an environment variable.
* Screenshots and scripts are written inside the task workspace under ``.aai/``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj

SNAPSHOT_JS = r"""
() => {
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const q = (v) => JSON.stringify(v);
  const sel = (el) => {
    if (el.dataset && el.dataset.testid) return `[data-testid=${q(el.dataset.testid)}]`;
    if (el.id && document.querySelectorAll('#' + CSS.escape(el.id)).length === 1) return '#' + CSS.escape(el.id);
    if (el.name) return `${el.tagName.toLowerCase()}[name=${q(el.name)}]`;
    const txt = (el.innerText || el.value || '').trim().split('\n')[0].slice(0, 60);
    if (txt) return `${el.tagName.toLowerCase()}:has-text(${q(txt)})`;
    return null;
  };
  const label = (el) => {
    if (el.labels && el.labels.length) return el.labels[0].innerText.trim();
    return el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.title || '';
  };
  const items = [];
  for (const el of document.querySelectorAll('a,button,input,select,textarea,[role=button],[role=link],[onclick]')) {
    if (!vis(el) || items.length >= 150) continue;
    const s = sel(el); if (!s) continue;
    items.push({ selector: s, tag: el.tagName.toLowerCase(), type: el.type || null,
      text: (el.innerText || '').trim().slice(0, 80), label: label(el).slice(0, 80),
      value: el.type === 'password' ? (el.value ? '***' : '') : (el.value || '').slice(0, 80),
      href: el.getAttribute('href'), required: !!el.required, disabled: !!el.disabled,
      options: el.tagName === 'SELECT' ? Array.from(el.options).slice(0, 30).map(o => o.text.trim()) : undefined });
  }
  const headings = Array.from(document.querySelectorAll('h1,h2,h3,legend,th')).filter(vis).slice(0, 60)
    .map(e => e.innerText.trim()).filter(Boolean);
  return { title: document.title, url: location.href, headings, elements: items,
           text: (document.body ? document.body.innerText : '').slice(0, 6000) };
}
"""

NEED = "browser_automation"
TOOL_NAMES = {"browser_open", "browser_snapshot", "browser_click", "browser_fill", "browser_fill_secret",
              "browser_select", "browser_screenshot", "browser_export_script"}


def playwright_status() -> tuple[bool, str]:
    try:
        import playwright  # noqa: F401
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception as e:  # pragma: no cover - depends on installation
        return False, f"Playwright is not installed ({e})"
    from ..browsers import find_browsers

    found = find_browsers()
    if found:
        return True, "Playwright installed; browser: " + ", ".join(f"{b['name']} {b['version']}" for b in found)
    return True, "Playwright installed; no Edge or Chrome found, so the configured or bundled browser is used"


class BrowserSession:
    """One browser per task, created lazily in the worker thread that runs the task."""

    def __init__(self, connection: dict[str, Any], password: str | None) -> None:
        self.conn = connection
        self.cfg = connection["config"]
        self._password = password
        base = urlparse(self.cfg["base_url"])
        self.base_url = self.cfg["base_url"]
        self.hosts = {base.hostname.lower()} | set(self.cfg.get("allowed_hosts", []))
        self.steps: list[dict[str, Any]] = []
        self.blocked: list[str] = []
        self._pw = self._browser = self._page = None

    # --- lifecycle ---------------------------------------------------------------
    def _launch(self) -> None:
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        opts: dict[str, Any] = {"headless": self.cfg.get("headless", True)}
        errors = []
        if self.cfg.get("executable_path"):
            candidates = [{"executable_path": self.cfg["executable_path"]}]
        elif self.cfg.get("browser") in ("msedge", "chrome"):
            candidates = [{"channel": self.cfg["browser"]}]
        elif self.cfg.get("browser") == "chromium":
            candidates = [{}]
        else:
            from ..browsers import launch_candidates  # installed Edge/Chrome (incl. Beta) by path, then bundled

            candidates = [{"channel": "msedge"}, {"channel": "chrome"}] + launch_candidates()
        for extra in candidates:
            try:
                self._browser = self._pw.chromium.launch(**opts, **extra)
                break
            except Exception as e:
                errors.append(f"{extra or 'bundled chromium'}: {str(e).splitlines()[0]}")
        if self._browser is None:
            self.close()
            raise RuntimeError("No usable browser found. Tried " + "; ".join(errors))
        context = self._browser.new_context(ignore_https_errors=False, accept_downloads=False,
                                            service_workers="block")
        context.route("**/*", self._route)
        self._page = context.new_page()
        self._page.set_default_timeout(15000)

    def _route(self, route: Any) -> None:
        url = route.request.url
        parsed = urlparse(url)
        if parsed.scheme in ("data", "blob", "about") or (parsed.hostname or "").lower() in self.hosts:
            route.continue_()
        else:
            self.blocked.append(url[:200])
            route.abort("blockedbyclient")

    @property
    def page(self) -> Any:
        if self._page is None:
            self._launch()
        return self._page

    def close(self) -> None:
        for obj, meth in ((self._browser, "close"), (self._pw, "stop")):
            try:
                if obj is not None:
                    getattr(obj, meth)()
            except Exception:
                pass
        self._pw = self._browser = self._page = None

    # --- actions ----------------------------------------------------------------
    def check_url(self, url: str) -> str:
        full = urljoin(self.base_url + "/", url)
        host = (urlparse(full).hostname or "").lower()
        if urlparse(full).scheme not in ("http", "https") or host not in self.hosts:
            raise PermissionError(f"URL host '{host}' is not allowed for connection '{self.conn['name']}'."
                                  f" Allowed: {sorted(self.hosts)}")
        return full

    def require_interaction(self) -> None:
        if not self.cfg.get("allow_interaction", True):
            raise PermissionError(f"Connection '{self.conn['name']}' ({self.cfg.get('environment')}) is read-only:"
                                  " clicking and typing are disabled.")

    def snapshot(self) -> dict[str, Any]:
        return self.page.evaluate(SNAPSHOT_JS)

    def record(self, action: str, **data: Any) -> None:
        self.steps.append({"action": action, **data})

    @property
    def password(self) -> str | None:
        return self._password


def _session(ctx: ToolContext) -> BrowserSession:
    sess = ctx.services.get("browser_session")
    if sess is None:
        store = ctx.services.get("connections")
        if store is None:
            raise RuntimeError("Connection store not available.")
        conn = store.for_project(ctx.project_id, "web_app", ctx.services.get("browser_connection"))
        sess = BrowserSession(conn, store.secret(conn["id"]))
        ctx.services["browser_session"] = sess
        cleanups = ctx.services.setdefault("cleanups", [])
        cleanups.append(sess.close)
    return sess


def _summary(snap: dict[str, Any], blocked: list[str]) -> str:
    lines = [f"Title: {snap['title']}", f"URL: {snap['url']}"]
    if snap["headings"]:
        lines.append("Headings: " + " | ".join(snap["headings"][:30]))
    lines.append(f"Interactive elements ({len(snap['elements'])}):")
    for i, e in enumerate(snap["elements"]):
        desc = " ".join(x for x in [e["tag"], e.get("type") or "", repr(e["text"]) if e["text"] else "",
                                     f"label={e['label']!r}" if e["label"] else "",
                                     "required" if e["required"] else "", "disabled" if e["disabled"] else "",
                                     f"options={e['options']}" if e.get("options") else ""] if x)
        lines.append(f"  [{i}] {e['selector']}  — {desc}")
    lines.append("Visible text:\n" + snap["text"][:3000])
    if blocked:
        lines.append(f"Blocked requests to non-allowed hosts: {len(blocked)} (e.g. {blocked[-1]})")
    return "\n".join(lines)


def _open(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    s = _session(ctx)
    url = s.check_url(args.get("url") or s.base_url)
    resp = s.page.goto(url, wait_until="domcontentloaded")
    s.record("goto", url=url)
    snap = s.snapshot()
    return ToolResult(True, f"HTTP {resp.status if resp else '?'}\n" + _summary(snap, s.blocked),
                      {"url": snap["url"], "status": resp.status if resp else None})


def _snapshot(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    s = _session(ctx)
    snap = s.snapshot()
    return ToolResult(True, _summary(snap, s.blocked), {"url": snap["url"], "elements": len(snap["elements"])})


def _after(s: BrowserSession) -> str:
    try:
        s.page.wait_for_load_state("domcontentloaded", timeout=5000)
    except Exception:
        pass
    return _summary(s.snapshot(), s.blocked)


def _click(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    s = _session(ctx)
    s.require_interaction()
    s.page.click(args["selector"])
    s.record("click", selector=args["selector"])
    return ToolResult(True, f"Clicked {args['selector']}\n" + _after(s))


def _fill(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    s = _session(ctx)
    s.require_interaction()
    s.page.fill(args["selector"], args["value"])
    s.record("fill", selector=args["selector"], value=args["value"])
    return ToolResult(True, f"Filled {args['selector']}")


def _fill_secret(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    s = _session(ctx)
    s.require_interaction()
    field = args.get("field", "password")
    if field == "username":
        value = s.cfg.get("username") or ""
    elif field == "password":
        value = s.password or ""
    else:
        return ToolResult(False, "field must be 'username' or 'password'")
    if not value:
        return ToolResult(False, f"The connection has no stored {field}.")
    s.page.fill(args["selector"], value)
    s.record("fill_secret", selector=args["selector"], field=field)
    return ToolResult(True, f"Filled {args['selector']} with the connection {field} (value not shown)")


def _select(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    s = _session(ctx)
    s.require_interaction()
    s.page.select_option(args["selector"], label=args["label"])
    s.record("select", selector=args["selector"], label=args["label"])
    return ToolResult(True, f"Selected {args['label']!r} in {args['selector']}\n" + _after(s))


def _screenshot(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    s = _session(ctx)
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", args.get("name") or f"screen-{len(s.steps)}")
    if not name.endswith(".png"):
        name += ".png"
    path = ctx.policy.resolve(f".aai/screens/task-{ctx.task_id}/{name}", for_write=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    s.page.screenshot(path=str(path), full_page=True)
    rel = path.relative_to(ctx.policy.workspace).as_posix()
    return ToolResult(True, f"Screenshot saved to {rel}", {"path": rel})


def export_script(steps: list[dict[str, Any]], conn: dict[str, Any]) -> str:
    env_name = "AAI_" + re.sub(r"[^A-Z0-9]", "_", conn["name"].upper()) + "_PASSWORD"
    out = ['"""Playwright script recorded by AAI Software Development from a real agent session.',
           f'Connection: {conn["name"]} ({conn["config"]["base_url"]}).',
           f"Set the password in the environment variable {env_name}; it is never stored in this file.",
           '"""', "import os", "", "from playwright.sync_api import sync_playwright", "", "",
           "def run(page):"]
    for st in steps:
        if st["action"] == "goto":
            out.append(f"    page.goto({json.dumps(st['url'])})")
        elif st["action"] == "click":
            out.append(f"    page.click({json.dumps(st['selector'])})")
        elif st["action"] == "fill":
            out.append(f"    page.fill({json.dumps(st['selector'])}, {json.dumps(st['value'])})")
        elif st["action"] == "select":
            out.append(f"    page.select_option({json.dumps(st['selector'])}, label={json.dumps(st['label'])})")
        elif st["action"] == "fill_secret":
            value = json.dumps(conn["config"].get("username", "")) if st["field"] == "username" \
                else f'os.environ["{env_name}"]'
            out.append(f"    page.fill({json.dumps(st['selector'])}, {value})")
        elif st["action"] == "expect_text":
            out.append(f"    assert {json.dumps(st['text'])} in page.inner_text('body')")
    if len(out) and out[-1] == "def run(page):":
        out.append("    pass")
    browser = conn["config"].get("browser", "auto")
    channel = browser if browser in ("msedge", "chrome") else "msedge"
    out += ["", "", "def launch(p):",
            '    """Uses the installed browser; override with AAI_BROWSER_EXECUTABLE / AAI_BROWSER_CHANNEL / AAI_HEADLESS."""',
            '    headless = os.environ.get("AAI_HEADLESS", "0") == "1"',
            '    if os.environ.get("AAI_BROWSER_EXECUTABLE"):',
            '        return p.chromium.launch(executable_path=os.environ["AAI_BROWSER_EXECUTABLE"], headless=headless)',
            f'    return p.chromium.launch(channel=os.environ.get("AAI_BROWSER_CHANNEL", {json.dumps(channel)}),'
            ' headless=headless)',
            "", "",
            'if __name__ == "__main__":', "    with sync_playwright() as p:",
            "        browser = launch(p)", "        page = browser.new_page()", "        run(page)",
            "        browser.close()", '        print("PLAYBACK OK")', ""]
    return "\n".join(out)


def _export(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    s = _session(ctx)
    for text in args.get("expect_texts", []):
        s.record("expect_text", text=text)
    path = ctx.policy.resolve(args["path"], for_write=True)
    if path.suffix != ".py":
        return ToolResult(False, "The script path must end with .py")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(export_script(s.steps, s.conn), encoding="utf-8")
    return ToolResult(True, f"Wrote a replayable Playwright script with {len(s.steps)} recorded steps to"
                            f" {args['path']}", {"path": args["path"], "steps": len(s.steps)})


def register(reg: ToolRegistry) -> None:
    st, arr = {"type": "string"}, {"type": "array", "items": {"type": "string"}}
    reg.register(Tool("browser_open", "Open a page of the project's configured web application (URL relative to the"
                      " application or absolute on an allowed host). Returns the page snapshot.",
                      _obj({"url": st}, []), "read", _open))
    reg.register(Tool("browser_snapshot", "Describe the current page: title, headings, interactive elements with"
                      " selectors, and visible text.", _obj({}, []), "read", _snapshot))
    reg.register(Tool("browser_click", "Click an element by selector (use selectors from the snapshot).",
                      _obj({"selector": st}, ["selector"]), "external", _click))
    reg.register(Tool("browser_fill", "Type a value into an input by selector. Never use it for passwords.",
                      _obj({"selector": st, "value": st}, ["selector", "value"]), "external", _fill))
    reg.register(Tool("browser_fill_secret", "Fill the connection's stored username or password into an input"
                      " without revealing it.", _obj({"selector": st, "field": st}, ["selector"]), "external",
                      _fill_secret))
    reg.register(Tool("browser_select", "Choose an option (by visible label) in a select box.",
                      _obj({"selector": st, "label": st}, ["selector", "label"]), "external", _select))
    reg.register(Tool("browser_screenshot", "Save a full-page screenshot into the workspace as evidence.",
                      _obj({"name": st}, []), "read", _screenshot))
    reg.register(Tool("browser_export_script", "Write the actions performed so far as a replayable Playwright"
                      " Python script, optionally with text assertions.",
                      _obj({"path": st, "expect_texts": arr}, ["path"]), "write", _export))
