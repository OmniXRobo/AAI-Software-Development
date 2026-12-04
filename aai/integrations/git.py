"""Git source control for project workspaces (spec 24): branches, commits, review-and-merge, conflicts, rollback.

Works on the project's workspace with the Git that is installed on the server (the same Git is used for TFS Git and
Azure DevOps Server repositories: they are ordinary Git remotes). Commands are fixed argument lists, never a shell.

Merge policy: merging into a protected branch (``main``, ``master``, ``develop``, ``release/*`` by default) needs an
approved review at the ``change_request`` stage for the exact commit being merged. A merge with conflicts is
aborted and the conflicting files are reported, so the workspace is never left half-merged. Rollback is
``git revert`` (a new commit that undoes one), never a history rewrite. Pushing uses the server's Git credential
manager; AAI stores no Git password. Nothing here runs while an agent is working in the same workspace.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argument lists
from pathlib import Path
from typing import Any, Callable

NAME_RX = re.compile(r"^(?!-)(?!.*\.\.)(?!.*//)[A-Za-z0-9._/\-]{1,100}(?<![./])$")
SHA_RX = re.compile(r"^[0-9a-f]{7,40}$")
PROTECTED = ("main", "master", "develop", "release/*")


class GitError(ValueError):
    pass


def git_available() -> bool:
    return shutil.which("git") is not None


class GitService:
    def __init__(self, *, workspace_of: Callable[[int], Path], approvals: Any, audit: Any,
                 busy: Callable[[int], Any], protected: tuple[str, ...] = PROTECTED) -> None:
        self.workspace_of, self.approvals, self.audit, self.busy = workspace_of, approvals, audit, busy
        self.protected = protected

    # ------------------------------------------------------------------ plumbing
    def _git(self, pid: int, *args: str, check: bool = True, timeout: int = 120,
             actor: str | None = None) -> subprocess.CompletedProcess[str]:
        exe = shutil.which("git")
        if not exe:
            raise GitError("Git is not installed on the server (install Git for Windows from the offline kit).")
        ws = self.workspace_of(pid)
        if not ws.is_dir():
            raise GitError("The project has no workspace yet.")
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "LC_ALL": "C"}
        pre = ["-c", "core.quotepath=off", "-c", "advice.detachedHead=false"]
        if actor:
            pre += ["-c", f"user.name={actor}", "-c", f"user.email={re.sub(r'[^A-Za-z0-9._-]', '_', actor)}@aai.local"]
        p = subprocess.run([exe, *pre, *args], cwd=ws, capture_output=True, text=True, timeout=timeout, env=env,  # nosec B603
                           check=False, encoding="utf-8", errors="replace")
        if check and p.returncode != 0:
            raise GitError(f"git {args[0]} failed: {(p.stderr or p.stdout).strip()[-800:]}")
        return p

    @staticmethod
    def _name(name: str) -> str:
        if not NAME_RX.match(name or ""):
            raise GitError(f"Not a valid branch name: {name!r}")
        return name

    def _idle(self, pid: int) -> None:
        if self.busy(pid):
            raise GitError("An agent is working in this workspace now; try again when its task has finished.")

    def is_protected(self, branch: str) -> bool:
        return any(fnmatch.fnmatch(branch, p) for p in self.protected)

    def is_repo(self, pid: int) -> bool:
        return (self.workspace_of(pid) / ".git").exists()

    # ------------------------------------------------------------------ read
    def overview(self, pid: int) -> dict[str, Any]:
        if not git_available():
            return {"available": False, "reason": "Git is not installed on the server", "repo": False}
        if not self.is_repo(pid):
            return {"available": True, "repo": False}
        st = self._git(pid, "status", "--porcelain=v1", "-b").stdout.splitlines()
        head = st[0][3:] if st and st[0].startswith("## ") else ""
        changes = [{"code": line[:2], "path": line[3:]} for line in st[1:]]
        return {"available": True, "repo": True, "head": head, "branch": self.current(pid), "changes": changes,
                "branches": self.branches(pid), "log": self.log(pid, 30), "remotes": self.remotes(pid),
                "protected": list(self.protected)}

    def current(self, pid: int) -> str:
        return self._git(pid, "rev-parse", "--abbrev-ref", "HEAD", check=False).stdout.strip()

    def branches(self, pid: int) -> list[dict[str, Any]]:
        out = self._git(pid, "branch", "--format=%(refname:short)\x1f%(objectname:short)\x1f%(HEAD)", check=False)
        rows = []
        for line in out.stdout.splitlines():
            name, sha, head = (line.split("\x1f") + ["", ""])[:3]
            rows.append({"name": name, "sha": sha, "current": head == "*", "protected": self.is_protected(name)})
        return rows

    def log(self, pid: int, n: int = 30, ref: str | None = None) -> list[dict[str, Any]]:
        args = ["log", f"-n{min(int(n), 500)}", "--pretty=format:%H\x1f%an\x1f%aI\x1f%s"]
        if ref:
            args.append(self._name(ref))
        p = self._git(pid, *args, check=False)
        return [dict(zip(("sha", "author", "date", "subject"), line.split("\x1f"))) for line in p.stdout.splitlines()
                if line]

    def remotes(self, pid: int) -> list[dict[str, str]]:
        p = self._git(pid, "remote", "-v", check=False)
        seen = {}
        for line in p.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2:
                seen[parts[0]] = re.sub(r"//[^@/]+@", "//", parts[1])  # never show embedded credentials
        return [{"name": k, "url": v} for k, v in seen.items()]

    def diff(self, pid: int, ref: str | None = None, max_chars: int = 200_000) -> str:
        args = ["diff", "--stat", "--patch"]
        if ref:
            if not (SHA_RX.match(ref) or NAME_RX.match(ref)):
                raise GitError("Not a commit or branch")
            args.append(ref)
        return self._git(pid, *args).stdout[:max_chars]

    def head_sha(self, pid: int, ref: str) -> str:
        return self._git(pid, "rev-parse", "--verify", f"{self._name(ref)}^{{commit}}").stdout.strip()

    # ------------------------------------------------------------------ change
    def init(self, pid: int, actor: str) -> dict[str, Any]:
        self._idle(pid)
        if self.is_repo(pid):
            raise GitError("The workspace is already a Git repository")
        self._git(pid, "init", "-b", "main")
        self._git(pid, "add", "-A")
        self._git(pid, "commit", "--allow-empty", "-m", "Initial commit (AAI workspace)", actor=actor)
        self.audit.record(actor=actor, action="git.init", project_id=pid)
        return self.overview(pid)

    def commit(self, pid: int, message: str, actor: str) -> dict[str, Any]:
        self._idle(pid)
        message = message.strip()
        if len(message) < 5:
            raise GitError("Write a commit message (at least 5 characters)")
        self._git(pid, "add", "-A")
        if not self._git(pid, "status", "--porcelain").stdout.strip():
            raise GitError("Nothing to commit")
        self._git(pid, "commit", "-m", message[:2000], actor=actor)
        sha = self.head_sha(pid, "HEAD")
        self.audit.record(actor=actor, action="git.commit", project_id=pid, target=f"git:{sha[:12]}",
                          details={"branch": self.current(pid)})
        return {"sha": sha, "branch": self.current(pid)}

    def create_branch(self, pid: int, name: str, start: str | None, actor: str) -> dict[str, Any]:
        self._idle(pid)
        args = ["switch", "-c", self._name(name)] + ([self._name(start)] if start else [])
        self._git(pid, *args)
        self.audit.record(actor=actor, action="git.branch", project_id=pid, target=f"git:{name}")
        return self.overview(pid)

    def switch(self, pid: int, name: str, actor: str) -> dict[str, Any]:
        self._idle(pid)
        if self._git(pid, "status", "--porcelain").stdout.strip():
            raise GitError("Commit or discard the uncommitted changes before switching branch")
        self._git(pid, "switch", self._name(name))
        self.audit.record(actor=actor, action="git.switch", project_id=pid, target=f"git:{name}")
        return self.overview(pid)

    def request_merge(self, pid: int, source: str, target: str, actor: str) -> dict[str, Any]:
        """A local pull request: a change_request approval for the exact head commit of ``source``."""
        sha = self.head_sha(pid, source)
        self.head_sha(pid, target)
        files = self._git(pid, "diff", "--stat", f"{self._name(target)}...{self._name(source)}").stdout[-4000:]
        aid = self.approvals.request(project_id=pid, stage="change_request",
                                     title=f"Merge {source} into {target}", artifact_ref=f"git:{source}->{target}",
                                     artifact_sha=sha, requested_by=actor)
        self.audit.record(actor=actor, action="git.merge_request", project_id=pid, target=f"approval:{aid}",
                          details={"source": source, "target": target, "sha": sha})
        return {"approval_id": aid, "sha": sha, "diffstat": files}

    def merge(self, pid: int, source: str, target: str, actor: str, approval_id: int | None = None) -> dict[str, Any]:
        self._idle(pid)
        sha = self.head_sha(pid, source)
        if self.is_protected(target):
            self.approvals.require_approved(approval_id, sha, "change_request")
            a = self.approvals.get(approval_id)
            if a["project_id"] != pid or a["artifact_ref"] != f"git:{source}->{target}":
                raise GitError("The approval is for a different merge")
        if self._git(pid, "status", "--porcelain").stdout.strip():
            raise GitError("Commit or discard the uncommitted changes before merging")
        before = self.current(pid)
        self._git(pid, "switch", self._name(target))
        p = self._git(pid, "merge", "--no-ff", "--no-edit", sha, check=False, actor=actor)
        if p.returncode != 0:
            conflicts = self._git(pid, "diff", "--name-only", "--diff-filter=U", check=False).stdout.split()
            self._git(pid, "merge", "--abort", check=False)
            self._git(pid, "switch", before, check=False)
            self.audit.record(actor=actor, action="git.merge", project_id=pid, result="failed",
                              details={"source": source, "target": target, "conflicts": conflicts[:50]})
            return {"merged": False, "conflicts": conflicts,
                    "message": "Merge stopped because of conflicts; nothing was changed. Resolve them on the source"
                               " branch (merge the target into it, fix the files, commit) and merge again."
                    if conflicts else (p.stderr or p.stdout)[-800:]}
        merged = self.head_sha(pid, "HEAD")
        self.audit.record(actor=actor, action="git.merge", project_id=pid, target=f"git:{merged[:12]}",
                          details={"source": source, "target": target, "approval_id": approval_id})
        return {"merged": True, "sha": merged, "branch": target}

    def revert(self, pid: int, sha: str, actor: str) -> dict[str, Any]:
        self._idle(pid)
        if not SHA_RX.match(sha or ""):
            raise GitError("Give the commit id to roll back")
        if self._git(pid, "status", "--porcelain").stdout.strip():
            raise GitError("Commit or discard the uncommitted changes first")
        parents = self._git(pid, "rev-list", "--parents", "-n1", sha).stdout.split()
        args = ["revert", "--no-edit"] + (["-m", "1"] if len(parents) > 2 else []) + [sha]
        p = self._git(pid, *args, check=False, actor=actor)
        if p.returncode != 0:
            self._git(pid, "revert", "--abort", check=False)
            raise GitError("The rollback conflicts with later changes and was not applied: "
                           + (p.stderr or p.stdout).strip()[-500:])
        new = self.head_sha(pid, "HEAD")
        self.audit.record(actor=actor, action="git.revert", project_id=pid, target=f"git:{sha[:12]}",
                          details={"revert_commit": new})
        return {"sha": new, "reverted": sha}

    def push(self, pid: int, remote: str, branch: str, actor: str) -> dict[str, Any]:
        self._idle(pid)
        if remote not in {r["name"] for r in self.remotes(pid)}:
            raise GitError(f"Unknown remote {remote!r}")
        p = self._git(pid, "push", self._name(remote), self._name(branch), check=False, timeout=300)
        ok = p.returncode == 0
        self.audit.record(actor=actor, action="git.push", project_id=pid, target=f"git:{remote}/{branch}",
                          result="ok" if ok else "failed")
        if not ok:
            raise GitError("Push failed (sign in through Git Credential Manager on the server, or check the"
                           f" remote's branch policies): {(p.stderr or p.stdout).strip()[-600:]}")
        return {"pushed": True, "output": (p.stderr or p.stdout).strip()[-1000:]}
