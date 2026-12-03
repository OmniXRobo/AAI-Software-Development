"""Find the Chromium-based browsers installed on this PC (Microsoft Edge and Google Chrome, stable and beta).

On Windows the browsers are usually not on PATH, so this looks in the standard install folders (per machine and per
user) and in the "App Paths" registry keys. The version is read from the version folder next to the executable,
because running ``msedge.exe --version`` on Windows opens a browser window instead of printing a version.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

# (id, display name, Playwright channel or None, relative path under Program Files / LocalAppData, App Paths exe)
WINDOWS_BROWSERS = [
    ("edge", "Microsoft Edge", "msedge", r"Microsoft\Edge\Application\msedge.exe", "msedge.exe"),
    ("edge_beta", "Microsoft Edge Beta", "msedge-beta", r"Microsoft\Edge Beta\Application\msedge.exe", None),
    ("chrome", "Google Chrome", "chrome", r"Google\Chrome\Application\chrome.exe", "chrome.exe"),
    ("chrome_beta", "Google Chrome Beta", "chrome-beta", r"Google\Chrome Beta\Application\chrome.exe", None),
]
OTHER_BROWSERS = [
    ("edge", "Microsoft Edge", "msedge", ["microsoft-edge", "microsoft-edge-stable", "msedge"]),
    ("edge_beta", "Microsoft Edge Beta", "msedge-beta", ["microsoft-edge-beta"]),
    ("chrome", "Google Chrome", "chrome", ["google-chrome", "google-chrome-stable", "chrome"]),
    ("chrome_beta", "Google Chrome Beta", "chrome-beta", ["google-chrome-beta"]),
]
_VERSION_DIR = re.compile(r"^\d+\.\d+\.\d+\.\d+$")


def _app_path(exe_name: str) -> str | None:
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return None
    key = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (0, getattr(winreg, "KEY_WOW64_32KEY", 0)):
            try:
                with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as k:
                    val, _ = winreg.QueryValueEx(k, "")
                    if val:
                        return str(val).strip('"')
            except OSError:
                continue
    return None


def windows_version_of(exe: Path) -> str | None:
    """Edge and Chrome keep their files in a folder named after the version, next to the executable."""
    try:
        versions = sorted((d.name for d in exe.parent.iterdir() if d.is_dir() and _VERSION_DIR.match(d.name)),
                          key=lambda v: tuple(int(x) for x in v.split(".")))
    except OSError:
        return None
    return versions[-1] if versions else None


def windows_candidates(bid: str, rel: str, app_exe: str | None, env: dict[str, str] | None = None) -> list[Path]:
    env = env if env is not None else dict(os.environ)
    out: list[Path] = []
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "LOCALAPPDATA"):
        base = env.get(var) or env.get(var.lower())
        if base:
            out.append(Path(base).joinpath(*rel.split("\\")))
    if app_exe:
        reg = _app_path(app_exe)
        if reg:
            out.append(Path(reg))
        exe = shutil.which(app_exe)
        if exe:
            out.append(Path(exe))
    return out


def find_browsers(env: dict[str, str] | None = None, *, windows: bool | None = None) -> list[dict[str, Any]]:
    """Installed browsers in preference order: Edge, Edge Beta, Chrome, Chrome Beta."""
    windows = os.name == "nt" if windows is None else windows
    found: list[dict[str, Any]] = []
    if windows:
        for bid, name, channel, rel, app_exe in WINDOWS_BROWSERS:
            for p in windows_candidates(bid, rel, app_exe, env):
                if p.is_file():
                    found.append({"id": bid, "name": name, "channel": channel, "path": str(p),
                                  "version": windows_version_of(p) or "unknown"})
                    break
        return found
    for bid, name, channel, cmds in OTHER_BROWSERS:
        for c in cmds:
            exe = shutil.which(c)
            if not exe:
                continue
            version = "unknown"
            try:
                out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15, check=False,
                                     stdin=subprocess.DEVNULL, errors="replace").stdout
                m = re.search(r"(\d+\.\d+\.\d+(?:\.\d+)?)", out or "")
                version = m.group(1) if m else version
            except (OSError, subprocess.TimeoutExpired):
                pass
            found.append({"id": bid, "name": name, "channel": channel, "path": exe, "version": version})
            break
    return found


def launch_candidates(preferred: str | None = None) -> list[dict[str, Any]]:
    """Playwright launch options to try in order: the installed browsers by path, then the bundled Chromium."""
    found = find_browsers()
    if preferred:
        found.sort(key=lambda b: 0 if preferred in (b["id"], b["channel"]) else 1)
    return [{"executable_path": b["path"]} for b in found] + [{}]
