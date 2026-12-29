"""Git for a team: one branch and one working folder (worktree) for each task, and an integration branch.

The project folder stays on the main branch. Accepted work is collected on the integration branch, in a folder of its own.
Nothing here pushes, rewrites history or deletes a branch: the history of every member stays readable.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess  # nosec B404 - fixed argument lists
import threading
from pathlib import Path
from typing import Any

from ..integrations.git import NAME_RX, git_available

IGNORED = ("__pycache__/", "*.pyc", ".pytest_cache/", "node_modules/", ".venv/", "venv/", "target/", "bin/", "obj/", ".gradle/",
           ".idea/", ".vs/", ".mypy_cache/", ".ruff_cache/", ".aai/", ".aai_*/", ".design_cache*/", "docs/aai/backups/",
           "docs/aai/quarantine/", "docs/aai/design_history/")
MARKER = re.compile(r"^(<{7} |={7}$|>{7} )", re.M)


class RepoError(ValueError):
    pass


def remove(folder: Path) -> None:
    """Delete a folder, also with the read-only files that Git and builds leave on Windows."""
    for base, _dirs, files in os.walk(folder):
        for f in files:
            try:
                os.chmod(Path(base, f), stat.S_IWRITE | stat.S_IREAD)
            except OSError:
                continue
    shutil.rmtree(folder, ignore_errors=True)


def email(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name) + "@team.aai.local"


class TeamRepo:
    """The repository of one project. ``root``: the project folder; ``trees``: where the working folders are."""

    _locks: dict[str, threading.RLock] = {}

    def __init__(self, root: Path, trees: Path) -> None:
        self.root, self.trees = Path(root), Path(trees)
        self.lock = self._locks.setdefault(str(self.root), threading.RLock())

    # --- plumbing ---------------------------------------------------------------
    def git(self, cwd: Path, *args: str, check: bool = True, author: str | None = None, timeout: int = 300) -> subprocess.CompletedProcess[str]:
        exe = shutil.which("git")
        if not exe:
            raise RepoError("Git is not installed on this PC. A team needs Git for its branches.")
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "LC_ALL": "C", "GIT_EDITOR": "true"}
        who = author or "AAI Project Manager"
        pre = ["-c", "core.quotepath=off", "-c", "core.longpaths=true", "-c", "advice.detachedHead=false", "-c",
               f"user.name={who}", "-c", f"user.email={email(who)}", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=" + os.devnull]
        p = subprocess.run([exe, *pre, *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env,  # nosec B603
                           check=False, encoding="utf-8", errors="replace")
        if check and p.returncode:
            raise RepoError(f"git {args[0]} failed: {(p.stderr or p.stdout).strip()[-600:]}")
        return p

    def out(self, cwd: Path, *args: str) -> str:
        return self.git(cwd, *args).stdout.strip()

    # --- set up -----------------------------------------------------------------
    def prepare(self, integration: str) -> str:
        """Make the project folder a repository when it is none, save open changes, and create the integration branch.
        Returns the name of the main branch."""
        if not git_available():
            raise RepoError("Git is not installed on this PC. A team needs Git for its branches.")
        with self.lock:
            self.root.mkdir(parents=True, exist_ok=True)
            if not (self.root / ".git").exists():
                self.git(self.root, "init", "-b", "main")
            common = Path(self.out(self.root, "rev-parse", "--git-common-dir"))
            exclude = (common if common.is_absolute() else self.root / common) / "info" / "exclude"
            text = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
            missing = [i for i in IGNORED if i not in text.splitlines()]
            if missing:
                exclude.parent.mkdir(parents=True, exist_ok=True)
                exclude.write_text(text.rstrip("\n") + "\n# AAI team: build output and AAI's own caches\n" + "\n".join(missing) + "\n",
                                   encoding="utf-8")
            has_commit = self.git(self.root, "rev-parse", "--verify", "HEAD", check=False).returncode == 0
            main = self.out(self.root, "symbolic-ref", "--short", "HEAD") if self.git(
                self.root, "symbolic-ref", "-q", "HEAD", check=False).returncode == 0 else ""
            if not main:
                raise RepoError("The project folder is not on a branch. Switch it to its main branch on the Git page first.")
            if main == integration:
                raise RepoError(f"The project folder is on the branch '{integration}'. Switch it to its main branch on the Git page first.")
            if not has_commit or self.dirty(self.root):
                self.git(self.root, "add", "-A")
                self.git(self.root, "commit", "--allow-empty", "-m", "Project before the AI team started")
            if not self.exists(integration):
                self.git(self.root, "branch", integration)
            self.open(integration)
            return main

    def exists(self, branch: str) -> bool:
        return self.git(self.root, "rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False).returncode == 0

    def path(self, branch: str) -> Path:
        return self.trees / re.sub(r"[^A-Za-z0-9._-]+", "-", branch)

    def open(self, branch: str, start: str | None = None) -> Path:
        """The working folder of a branch; makes the branch from ``start`` and the folder when they are not there."""
        if not NAME_RX.match(branch):
            raise RepoError(f"Not a valid branch name: {branch!r}")
        with self.lock:
            here = self.path(branch)
            if (here / ".git").exists():
                return here
            if here.exists():
                remove(here)
            self.git(self.root, "worktree", "prune")
            here.parent.mkdir(parents=True, exist_ok=True)
            if self.exists(branch):
                self.git(self.root, "worktree", "add", str(here), branch)
            else:
                self.git(self.root, "worktree", "add", "-b", branch, str(here), start or "HEAD")
            return here

    def close(self, branch: str) -> None:
        """Remove the working folder (its build output can be large). The branch and its commits stay."""
        with self.lock:
            here = self.path(branch)
            if here.exists():
                self.git(self.root, "worktree", "remove", "--force", str(here), check=False)
                if here.exists():
                    remove(here)
            self.git(self.root, "worktree", "prune", check=False)

    def snapshot(self, name: str, ref: str) -> Path:
        """A folder of its own with the files of ``ref``, for a member who only reads. Nothing in it is ever committed."""
        with self.lock:
            here = self.trees / f"read-{name}"
            if (here / ".git").exists():
                return here
            if here.exists():
                remove(here)
            self.git(self.root, "worktree", "prune")
            here.parent.mkdir(parents=True, exist_ok=True)
            self.git(self.root, "worktree", "add", "--detach", str(here), ref)
            return here

    def drop(self, name: str) -> None:
        with self.lock:
            here = self.trees / f"read-{name}"
            if here.exists():
                self.git(self.root, "worktree", "remove", "--force", str(here), check=False)
                if here.exists():
                    remove(here)
            self.git(self.root, "worktree", "prune", check=False)

    # --- facts ------------------------------------------------------------------
    def dirty(self, cwd: Path) -> bool:
        return bool(self.out(cwd, "status", "--porcelain"))

    def sha(self, ref: str, cwd: Path | None = None) -> str:
        return self.out(cwd or self.root, "rev-parse", "--verify", f"{ref}^{{commit}}")

    def tree(self, ref: str) -> str:
        return self.out(self.root, "rev-parse", "--verify", f"{ref}^{{tree}}")

    def contains(self, branch: str, ref: str) -> bool:
        return self.git(self.root, "merge-base", "--is-ancestor", ref, branch, check=False).returncode == 0

    def merging(self, cwd: Path) -> bool:
        return self.git(cwd, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).returncode == 0

    def changed(self, base: str, head: str) -> list[str]:
        """The files ``head`` changed since it left ``base``."""
        return [x for x in self.git(self.root, "diff", "--name-only", f"{base}...{head}").stdout.splitlines() if x]

    def size(self, base: str, head: str) -> tuple[int, int]:
        add = rem = 0
        for line in self.git(self.root, "diff", "--numstat", f"{base}...{head}").stdout.splitlines():
            a, r, _ = (line.split("\t") + ["", ""])[:3]
            add, rem = add + (int(a) if a.isdigit() else 0), rem + (int(r) if r.isdigit() else 0)
        return add, rem

    def diff(self, base: str, head: str, limit: int = 200_000) -> str:
        return self.git(self.root, "diff", "--stat", "--patch", f"{base}...{head}").stdout[:limit]

    def log(self, base: str, head: str, n: int = 100) -> list[dict[str, str]]:
        return self._log(f"{base}..{head}", "--no-merges", n=n)

    def by(self, author: str, n: int = 100) -> list[dict[str, str]]:
        """The commits of one member, on every branch."""
        return self._log("--branches", "--no-merges", f"--author={author} <", n=n)

    def _log(self, *args: str, n: int) -> list[dict[str, str]]:
        p = self.git(self.root, "log", f"-n{n}", "--pretty=format:%H\x1f%an\x1f%aI\x1f%s", *args, check=False)
        return [dict(zip(("sha", "author", "date", "subject"), x.split("\x1f"))) for x in p.stdout.splitlines() if x]

    def text(self, ref: str, path: str) -> str | None:
        p = self.git(self.root, "show", f"{ref}:{path}", check=False)
        return p.stdout if p.returncode == 0 else None

    # --- work ---------------------------------------------------------------------
    def commit(self, branch: str, message: str, author: str, *, allowed: Any = None, platform: tuple[str, ...] = ()) -> tuple[str | None, list[str]]:
        """Commit what is in the branch's folder. ``allowed`` (path) -> bool: other files are put back, and returned.
        ``platform``: files AAI keeps itself, put back without a word. Returns (commit or None, files put back)."""
        here = self.open(branch)
        with self.lock:
            merging = self.merging(here)
            self.git(here, "add", "-A")
            staged = [x for x in self.git(here, "diff", "--cached", "--name-only", "--no-renames").stdout.splitlines() if x]
            if merging:  # the other side of a merge is not this member's change
                other = set(self.git(here, "diff", "--name-only", "--no-renames", "HEAD...MERGE_HEAD").stdout.splitlines())
                staged = [x for x in staged if x not in other]
            back = [x for x in staged if allowed is not None and x not in platform and not allowed(x)]
            for x in [*back, *[x for x in staged if x in platform]]:
                if self.git(here, "cat-file", "-e", f"HEAD:{x}", check=False).returncode == 0:
                    self.git(here, "checkout", "HEAD", "--", x)
                else:
                    self.git(here, "rm", "-f", "--cached", "--", x)
                    (here / x).unlink(missing_ok=True)
            if not merging and self.git(here, "diff", "--cached", "--quiet", check=False).returncode == 0:
                return None, back
            self.git(here, "commit", "--no-verify", "--allow-empty", "-m", message, author=author)
            return self.sha("HEAD", here), back

    def bring_in(self, branch: str, source: str, author: str) -> list[str]:
        """Merge ``source`` into the branch. Returns the files in conflict; they stay in the folder, with markers, for the
        member who resolves them."""
        here = self.open(branch)
        with self.lock:
            if self.merging(here) or self.contains(branch, source):
                return self.conflicts(here)
            p = self.git(here, "merge", "--no-edit", "-m", f"Bring in {source}", source, check=False, author=author)
            if p.returncode and not self.merging(here):
                raise RepoError(f"{source} cannot be merged into {branch}: {(p.stderr or p.stdout).strip()[-500:]}")
            return self.conflicts(here)

    def conflicts(self, here: Path) -> list[str]:
        return [x for x in self.git(here, "diff", "--name-only", "--diff-filter=U", check=False).stdout.splitlines() if x]

    def marked(self, branch: str, files: list[str]) -> list[str]:
        """The files that still hold conflict markers."""
        here, out = self.open(branch), []
        for f in files:
            p = here / f
            if p.is_file() and MARKER.search(p.read_text(encoding="utf-8", errors="replace")):
                out.append(f)
        return out

    def side(self, branch: str, n: int, path: str) -> str | None:
        """One side of a conflicting file: 2 the branch, 3 what is brought in."""
        p = self.git(self.open(branch), "show", f":{n}:{path}", check=False)
        return p.stdout if p.returncode == 0 else None

    def give_up(self, branch: str) -> None:
        """Leave a merge that is in conflict: the branch is as it was before."""
        self.git(self.open(branch), "merge", "--abort", check=False)

    def take(self, branch: str, path: str, text: str) -> None:
        """Settle one conflicting file with this content."""
        here = self.open(branch)
        (here / path).write_text(text, encoding="utf-8", newline="\n")
        self.git(here, "add", "--", path)

    def discard(self, branch: str) -> None:
        """Put the folder back to its last commit (after a reviewer, who changes nothing)."""
        here = self.open(branch)
        with self.lock:
            self.git(here, "reset", "--hard", "-q")
            self.git(here, "clean", "-fdq")

    def accept(self, target: str, source: str, message: str, author: str) -> str:
        """Merge a checked branch into ``target``. The branch must already contain ``target``: so the result is exactly
        what was checked, and there can be no conflict."""
        with self.lock:
            if not self.contains(source, target):
                raise RepoError(f"{target} has moved on; {source} must be brought up to date and checked again.")
            here = self.open(target)
            if self.dirty(here):
                raise RepoError(f"The folder of {target} has changes that nobody committed.")
            self.git(here, "merge", "--no-ff", "--no-edit", "-m", message, source, author=author)
            return self.sha("HEAD", here)

    def write(self, branch: str, files: dict[str, str], message: str) -> str | None:
        """A commit of AAI itself on a branch (the plan it keeps up to date)."""
        here = self.open(branch)
        with self.lock:
            for rel, text in files.items():
                p = here / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text, encoding="utf-8", newline="\n")
                self.git(here, "add", "--", rel)
            if self.git(here, "diff", "--cached", "--quiet", check=False).returncode == 0:
                return None
            self.git(here, "commit", "--no-verify", "-m", message)
            return self.sha("HEAD", here)
