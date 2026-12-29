"""Deterministic security policy for agent tools (spec sections 11, 12, 69).

The policy never consults the model. It decides from the tool, its arguments, the agent's
granted tools and the workspace boundary. Prompt injection cannot change these decisions.

Honest limitation (documented in KNOWN_LIMITATIONS.md): commands run as child processes of
the AAI user without an OS sandbox. The policy restricts *which* executables run and *where*,
with no shell, a minimal environment, a timeout and an output cap; it does not stop an allowed
interpreter (e.g. ``python``) from running arbitrary code inside the workspace. Server mode
should run workers inside containers or a dedicated low-privilege account.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import build_packages

SHELLS = {"sh", "bash", "zsh", "fish", "cmd", "powershell", "pwsh", "wsl"}
_SHELL_META = re.compile(r"[;&|`$<>]|\$\(")
PROTECTED_PARTS = {".git"}  # agents use git tools, not raw writes into .git


class PolicyError(Exception):
    pass


def _bare_name(executable: str) -> str:
    exe = Path(executable).name.lower()
    for suffix in (".exe", ".cmd", ".bat"):
        if exe.endswith(suffix):
            return exe[: -len(suffix)]
    return exe


@dataclass
class Policy:
    workspace: Path
    allowed_tools: set[str]
    allowed_executables: set[str] = field(default_factory=set)
    command_timeout: int = 600
    max_output_chars: int = 20000
    read_only: bool = False
    # Asked about once a second while a command runs: True stops the command and everything it started.
    interrupted: Callable[[], bool] | None = None
    # Results of builds and tests on unchanged source (harness.result_cache); None: always run.
    results: Any = None
    # Writes one line into the record of executed actions (harness.action_log); None: nobody asked for a record.
    record: Callable[..., None] | None = None
    # Memory and processors for each command (aai.limits); None: no limits.
    limits: Any = None
    # Asked with the path (relative to the workspace) before a file is written: a reason refuses it. None: no such limit.
    guard: Callable[[str], str | None] | None = None

    def __post_init__(self) -> None:
        self.workspace = Path(self.workspace).resolve()
        # Commands are matched by bare lower-case name ("python"), so an allow-list entry written the Windows way
        # ("python.exe", "MVN.CMD") must be stored the same way, or it could never match.
        self.allowed_executables = {_bare_name(e) for e in self.allowed_executables}

    # --- tools ---------------------------------------------------------------
    def check_tool(self, name: str, mode: str) -> None:
        if name not in self.allowed_tools:
            raise PolicyError(f"Tool '{name}' is not granted to this agent.")
        if self.read_only and mode in ("write", "execute"):
            raise PolicyError(f"Tool '{name}' modifies the workspace; this task is read-only.")

    # --- files ---------------------------------------------------------------
    def resolve(self, path: str, *, for_write: bool = False) -> Path:
        if not isinstance(path, str) or not path.strip():
            raise PolicyError("A path is required.")
        if "\x00" in path:
            raise PolicyError("Invalid path.")
        candidate = Path(path)
        if candidate.is_absolute() or (len(path) > 1 and path[1] == ":"):
            raise PolicyError("Absolute paths are not allowed; use a path relative to the workspace.")
        full = (self.workspace / candidate).resolve()
        try:
            rel = full.relative_to(self.workspace)
        except ValueError:
            raise PolicyError(f"Path '{path}' is outside the workspace.") from None
        if for_write and any(part in PROTECTED_PARTS for part in rel.parts):
            raise PolicyError(f"Writing into '{rel.parts[0]}' is not allowed.")
        if for_write:
            # the path as asked, not as resolved: on Windows resolve() returns an existing file's own capitals
            asked = Path(os.path.normpath(path.replace("\\", "/")))
            clash = _case_clash(self.workspace, asked if not asked.is_absolute() and ".." not in asked.parts else rel)
            if clash:
                # fix v30: found on the intranet PC (#88), docs/aai/user_manual.md replaced USER_MANUAL.md on Windows
                raise PolicyError(f"'{asked.as_posix()}' differs only in capital letters from the existing"
                                  f" '{clash}': on Windows they are the same file, so writing it would replace"
                                  f" '{clash}'. Nothing was written. To change that file, use its exact name"
                                  " (for a delivery document, save_artifact with its kind).")
        if for_write and (rel.parts[:1] == ("aai_security",) or rel.parts[:2] == ("lib", "AaiSecurity")):
            # Found when the Bus Trip run resumed: the coding agent started editing the reviewed security kit.
            raise PolicyError("The security foundation kit is reviewed code and read-only: use it from your own"
                              " files (import it; see its README.md), do not change it.")
        if for_write and self.guard and (why := self.guard(rel.as_posix())):
            raise PolicyError(why)
        return full

    # --- commands ------------------------------------------------------------
    def check_command(self, argv: list[str]) -> list[str]:
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            raise PolicyError("Command must be a non-empty list of strings (no shell command lines).")
        exe = _bare_name(argv[0])
        if exe in SHELLS:
            raise PolicyError("Shells are not allowed; call the tool directly.")
        if "/" in argv[0] or "\\" in argv[0]:
            raise PolicyError("Give the executable by name; paths to executables are not allowed.")
        if exe not in self.allowed_executables:
            raise PolicyError(f"Executable '{exe}' is not in the allowed list for this agent.")
        if build_packages.empties_a_cache([exe, *argv[1:]]):
            raise PolicyError("This would delete the packages on this computer, and without internet they do not come back. A package that is missing cannot be repaired"
                              " from a task: call finish and name it as the blocker.")
        if build_packages.changes_settings([exe, *argv[1:]]):
            raise PolicyError("This would change the settings of the person's account for every project. AAI has set the package manager up already: use it as it is."
                              " A package that is missing cannot be repaired from a task: call finish and name it as the blocker.")
        for arg in argv[1:]:
            if _SHELL_META.search(arg) and exe in {"git"}:
                raise PolicyError("Shell metacharacters are not allowed in git arguments.")
        return argv

    def command_env(self) -> dict[str, str]:
        keep = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG", "JAVA_HOME", "DOTNET_ROOT",
                "MAVEN_HOME", "GRADLE_HOME", "PYTHONPATH", "COMSPEC", "PATHEXT", "LOCALAPPDATA", "APPDATA",
                "PROGRAMFILES", "NUGET_PACKAGES", "OS")  # OS: MSBuild reads from it whether this is Windows
        env = {k: v for k, v in os.environ.items() if k.upper() in keep}
        # No proxy for child tools: package managers must use approved offline repositories.
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            env[k] = "http://127.0.0.1:9"  # discard port: blocks accidental downloads via proxy-aware tools
        env["NO_PROXY"] = "localhost,127.0.0.1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["AAI_SANDBOX"] = "workspace"
        env["NuGetAudit"] = "false"  # asks the internet for known faults on every restore, and without internet the build fails
        return env


def _case_clash(workspace: Path, rel: Path) -> str:
    """The existing path that rel names in other capital letters, or ''."""
    here = workspace
    for i, part in enumerate(rel.parts):
        try:
            names = [n for n in os.listdir(here)] if here.is_dir() else []
        except OSError:
            return ""
        if part in names:
            here = here / part
            continue
        other = next((n for n in names if n.lower() == part.lower()), None)
        if other:
            return Path(*rel.parts[:i], other).as_posix()
        return ""
    return ""
