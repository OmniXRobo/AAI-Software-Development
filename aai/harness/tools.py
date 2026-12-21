"""Tool registry and built-in tools (spec section 12).

A tool is registered with a name, a JSON-schema for its arguments, a mode (read / write /
execute / control) and a handler. The harness validates arguments, asks the policy, executes,
and records the real result as evidence. Tool output is always returned to the model wrapped
as untrusted data.
"""

from __future__ import annotations

import difflib
import fnmatch
import json
import re
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..llm.types import ToolSpec
from .policy import Policy, PolicyError


@dataclass
class ToolResult:
    ok: bool
    output: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolContext:
    policy: Policy
    task_id: int | None = None
    project_id: int | None = None
    services: dict[str, Any] = field(default_factory=dict)  # knowledge, orchestrator, ...


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    mode: str  # read | write | execute | control
    handler: Callable[[ToolContext, dict[str, Any]], ToolResult]

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, self.parameters)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool {tool.name} already registered")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def specs(self, names: set[str]) -> list[ToolSpec]:
        return [t.spec() for n, t in sorted(self._tools.items()) if n in names]

    def describe(self) -> list[dict[str, Any]]:
        return [{"name": t.name, "mode": t.mode, "description": t.description} for t in self._tools.values()]

    def execute(self, ctx: ToolContext, name: str, args: dict[str, Any]) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(False, f"Unknown tool '{name}'. Available: {', '.join(sorted(ctx.policy.allowed_tools))}")
        try:
            ctx.policy.check_tool(name, tool.mode)
            problems = validate_args(tool.parameters, args)
            if problems:
                return ToolResult(False, "Invalid arguments: " + "; ".join(problems))
            return tool.handler(ctx, args)
        except PolicyError as e:
            return ToolResult(False, f"BLOCKED by policy: {e}", {"blocked": True})
        except Exception as e:  # tool bugs must not kill the loop; the error is evidence
            return ToolResult(False, f"Tool error: {type(e).__name__}: {e}")


_TYPES = {"string": str, "integer": int, "boolean": bool, "array": list, "object": dict, "number": (int, float)}


def validate_args(schema: dict[str, Any], args: Any) -> list[str]:
    if not isinstance(args, dict):
        return ["arguments must be an object"]
    problems = []
    props = schema.get("properties", {})
    for req in schema.get("required", []):
        if req not in args:
            problems.append(f"missing '{req}'")
    for key, value in args.items():
        if key not in props:
            problems.append(f"unknown argument '{key}'")
            continue
        expected = _TYPES.get(props[key].get("type", ""))
        if expected and not isinstance(value, expected):
            problems.append(f"'{key}' must be {props[key]['type']}")
        if props[key].get("type") == "array" and isinstance(value, list):
            item_t = _TYPES.get(props[key].get("items", {}).get("type", ""))
            if item_t and not all(isinstance(v, item_t) for v in value):
                problems.append(f"'{key}' items must be {props[key]['items']['type']}")
    return problems


def _obj(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required}


# --- built-in tool handlers ----------------------------------------------------

def _list_files(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    root = ctx.policy.resolve(str(args.get("path") or "."))  # "" from a model means the workspace root
    pattern = str(args.get("pattern") or "*")
    from .source_generation import excluded
    source_only = ctx.services.get("source_only_generation", False)
    if source_only and excluded(root.relative_to(ctx.policy.workspace).as_posix()):
        return ToolResult(False, "Source-only: historical generated output is deferred; inspect source paths.")
    # Models also send regular expressions or bare suffixes ("\\.py", ".*\\.py$", ".py", "py"): found in the Bus
    # Trip acceptance test, a reviewer got "(no files)" for "\\.py" and failed the build for "missing code".
    plain = pattern.replace("\\.", ".").lstrip("^").rstrip("$").replace(".*", "*")
    bare = "" if any(ch in plain for ch in "*?[") else plain  # a name or suffix: "Makefile", ".py", "py"
    pattern = plain
    # Models often send path globs ("**/*", "**/*.java", "src/*.ts"); match those against the relative path too.
    name_pattern = pattern.split("/")[-1] if pattern.startswith("**/") else pattern
    if not root.is_dir():
        return ToolResult(False, f"Not a directory: {args.get('path', '.')}")
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in {".git", "node_modules", "__pycache__", ".venv"}
                             and (not source_only or not excluded(Path(dirpath,d).relative_to(ctx.policy.workspace).as_posix())))
        for f in sorted(filenames):
            rel = Path(dirpath, f).relative_to(ctx.policy.workspace).as_posix()
            if (bare and (f == bare or f.endswith(bare if bare.startswith(".") else "." + bare))) or \
                    fnmatch.fnmatch(f, name_pattern) or fnmatch.fnmatch(rel, pattern) or \
                    fnmatch.fnmatch(Path(dirpath, f).relative_to(root).as_posix(), pattern):
                out.append(rel)
            if len(out) >= 500:
                return ToolResult(True, "\n".join(out) + "\n... (truncated at 500 files)", {"count": len(out)})
    if not out:
        total = sum(len(fs) for _, _, fs in os.walk(root))
        return ToolResult(True, f"(no files match '{pattern}'; the folder holds {total} files: call list_files with"
                                f" pattern '*' to see them)", {"count": 0})
    return ToolResult(True, "\n".join(out), {"count": len(out)})


def _read_file(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    p = ctx.policy.resolve(args["path"])
    if ctx.services.get("source_only_generation"):
        from .source_generation import excluded
        if excluded(p.relative_to(ctx.policy.workspace).as_posix()):
            return ToolResult(False, "Source-only: this path is historical generated output, not source. Do not inspect it until real build verification.")
    if not p.is_file():
        return ToolResult(False, f"File not found: {args['path']}")
    if p.stat().st_size > 2_000_000:
        return ToolResult(False, "File larger than 2 MB; read a line range.")
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(1, int(args.get("start_line", 1)))
    end = min(len(lines), int(args.get("end_line", start + 399)))
    body = "\n".join(f"{i:>5}| {lines[i - 1]}" for i in range(start, end + 1))
    more = f"\n... ({len(lines) - end} more lines)" if end < len(lines) else ""
    return ToolResult(True, body + more, {"lines": len(lines)})


SCRIPT_SUFFIXES = (".sh", ".bash", ".bat", ".cmd", ".ps1")


def _toolchain_refusal(path: str, content: str) -> str:
    """Found on the intranet PC (V1.0.26): with Maven missing, the recovery agent wrote a text file named
    apache-maven-3.8.4-bin.tar.gz ("Download the Maven binary from ...") and extract_maven.sh into the project.
    write_file writes text, so an archive or binary written with it is always fake, and a script that downloads,
    installs or unpacks a toolchain cannot run here (no network, no administrator, no shell)."""
    from .prereq_gate import binary_path, install_script
    suffix = binary_path(path)
    if suffix:
        return (f"Refused: write_file writes text, so {path} would be a fake {suffix} file, not a real archive or"
                " binary. Do not create archives, JARs or downloaded tools in the project. If a build tool (Java,"
                " Maven, Node...) is missing, that is the PC's environment: call finish and name it as the blocker;"
                " a person installs it with RUNTIME_MANAGER.cmd install-bundle.")
    if path.lower().endswith(SCRIPT_SUFFIXES) and install_script(content):
        return (f"Refused: {path} downloads, installs or unpacks tools. Tools cannot be installed from a task (no"
                " network, no administrator, no shell). If a build tool is missing, call finish and name it as the"
                " blocker; a person installs it with RUNTIME_MANAGER.cmd install-bundle.")
    return ""


def _write_file(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from ..pipeline.artifacts import placeholder
    if placeholder(args["content"]):
        return ToolResult(False, "Refusing context placeholder as file content; read the actual file.")
    p = ctx.policy.resolve(args["path"], for_write=True)
    refusal = _toolchain_refusal(args["path"], args["content"])
    if refusal:
        return ToolResult(False, refusal, {"blocked": "toolchain"})
    if ctx.services.get("source_only_generation"):
        from .source_generation import excluded
        if excluded(p.relative_to(ctx.policy.workspace).as_posix()):
            return ToolResult(False, "Source-only: generated output is deferred. Write implementation or test source, not build artifacts.")
    if p.is_dir():
        return ToolResult(False, f"{args['path']} is a folder, not a file: write a file inside it, such as"
                          f" {args['path'].rstrip('/')}/__init__.py.")
    blocker = _file_in_the_way(ctx.policy.workspace, p)
    if blocker:
        # Found in the Bus Trip acceptance test: the agent wrote a file called 'media' and then could not create
        # the folder 'media/', getting a raw FileExistsError four times in a row.
        return ToolResult(False, f"'{blocker}' is a file, so it cannot be used as a folder. Delete it with"
                          f" delete_file first, or use another folder name.")
    before = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
    old_lines, new_lines = len(before.splitlines()), len(args["content"].splitlines())
    if old_lines >= 30 and new_lines < old_lines * 0.4 and not args.get("replace_whole_file"):
        # Found in the Bus Trip rebuild: to add one schema class, the agent overwrote app/db.py (the whole database
        # layer) with six lines. A rewrite that drops most of a file must be deliberate.
        return ToolResult(False, f"Refused: {args['path']} has {old_lines} lines and this content has {new_lines},"
                          " so most of the file would be lost. To add or change part of it use edit_file; to put"
                          " new code elsewhere write a new file. If you really mean to replace the whole file, call"
                          " write_file again with replace_whole_file: true.")
    p.parent.mkdir(parents=True, exist_ok=True)
    if ctx.services.get("source_only_generation"):
        from ..pipeline.artifacts import atomic_text
        atomic_text(p, args["content"])
    else:
        p.write_text(args["content"], encoding="utf-8")
    diff = _diff(args["path"], before, args["content"])
    return ToolResult(True, f"Wrote {args['path']} ({len(args['content'])} chars).", {"diff": diff})


def _file_in_the_way(root: Path, p: Path) -> str:
    """The workspace-relative path of a parent of p that exists as a file, or ''."""
    root = Path(root).resolve()
    for parent in reversed(p.parents):
        if parent == root or root not in parent.parents:
            continue
        if parent.is_file():
            return parent.relative_to(root).as_posix()
    return ""


def _delete_file(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    p = ctx.policy.resolve(args["path"], for_write=True)
    if p.is_dir():
        return ToolResult(False, f"{args['path']} is a folder; delete_file removes single files only.")
    if not p.is_file():
        return ToolResult(False, f"File not found: {args['path']}")
    before = p.read_text(encoding="utf-8", errors="replace")
    p.unlink()
    return ToolResult(True, f"Deleted {args['path']}.", {"diff": _diff(args["path"], before, "")})


_NUMBERED = re.compile(r"^ *\d+\| ")


def _unnumber(text: str) -> str:
    """Strip read_file's line-number prefixes when every non-empty line has one."""
    lines = text.split("\n")
    if not all(_NUMBERED.match(ln) for ln in lines if ln.strip()):
        return text
    return "\n".join(_NUMBERED.sub("", ln, count=1) for ln in lines)


def _edit_file(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    p = ctx.policy.resolve(args["path"], for_write=True)
    if ctx.services.get("source_only_generation"):
        from .source_generation import excluded
        if excluded(p.relative_to(ctx.policy.workspace).as_posix()):
            return ToolResult(False, "Source-only: generated output is deferred. Write implementation or test source, not build artifacts.")
    if not p.is_file():
        return ToolResult(False, f"File not found: {args['path']}")
    refusal = _toolchain_refusal(args["path"], args.get("new_text", ""))
    if refusal:
        return ToolResult(False, refusal, {"blocked": "toolchain"})
    text = p.read_text(encoding="utf-8")
    if args["old_text"] == args["new_text"]:
        # Found in the Bus Trip rebuild: an edit with identical old and new text "succeeded" and looked like progress.
        return ToolResult(False, "old_text and new_text are identical, so nothing would change. Decide what the code"
                          " should become and put that in new_text.")
    count = text.count(args["old_text"])
    if count == 0 and _NUMBERED.match(args["old_text"] or ""):
        # Found in the Bus Trip acceptance test: the agent copied read_file's "    1| " line numbers into its edit.
        args = {**args, "old_text": _unnumber(args["old_text"]), "new_text": _unnumber(args.get("new_text", ""))}
        count = text.count(args["old_text"])
    if count == 0:
        return ToolResult(False, "old_text not found; read the file again and copy the exact text (old_text is"
                          " usually the part you want to replace, not the new code). For a short or broken file,"
                          " rewrite it whole with write_file.")
    if count > 1:
        return ToolResult(False, f"old_text occurs {count} times; include more surrounding lines to make it unique.")
    new = text.replace(args["old_text"], args["new_text"], 1)
    from ..pipeline.artifacts import placeholder
    if placeholder(new):
        return ToolResult(False, "Refusing context placeholder as file content.")
    p.write_text(new, encoding="utf-8")
    return ToolResult(True, f"Edited {args['path']}.", {"diff": _diff(args["path"], text, new)})


def _diff(path: str, a: str, b: str) -> str:
    return "".join(difflib.unified_diff(a.splitlines(True), b.splitlines(True), f"a/{path}", f"b/{path}"))[:20000]


def run_argv(policy: Policy, argv: list[str], timeout: int | None = None, cwd: str = ".") -> ToolResult:
    argv = policy.check_command(argv)
    workdir = policy.resolve(cwd)
    t0 = time.monotonic()
    try:
        from .portable_runtime import environment, resolve_command, name_of
        env, portable = environment(policy.command_env())
        resolved = resolve_command(argv, env, portable)
        if name_of(argv[0]) == "composer" and len(resolved) > len(argv):
            policy.check_command(["php", *resolved[1:]])
        proc = subprocess.run(resolved, cwd=workdir, env=env, capture_output=True, text=True,
                              timeout=min(int(timeout or policy.command_timeout), policy.command_timeout),
                              shell=False, stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    except (FileNotFoundError, PermissionError, ValueError, OSError) as exc:
        return ToolResult(False, f"Command unavailable: {argv[0]}: {exc}", {"exit_code": None})
    except subprocess.TimeoutExpired as e:
        def decode(x):
            return x.decode("utf-8", errors="replace") if isinstance(x, bytes) else (x or "")
        partial = decode(e.stdout) + "\n" + decode(e.stderr)
        return ToolResult(False, f"Command timed out after {min(int(timeout or policy.command_timeout), policy.command_timeout)}s\n" + partial[-policy.max_output_chars:], {"exit_code": None, "duration_ms": int((time.monotonic()-t0)*1000)})
    out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
    limit = policy.max_output_chars
    if len(out) > limit:
        out = out[: limit // 2] + "\n... (output truncated) ...\n" + out[-limit // 2:]
    return ToolResult(proc.returncode == 0, f"exit code {proc.returncode}\n{out}",
                      {"exit_code": proc.returncode, "argv": argv,
                       "duration_ms": int((time.monotonic() - t0) * 1000)})


def _run_command(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    argv = args["argv"]
    if isinstance(argv, str):
        try:
            argv = json.loads(argv)
        except ValueError:
            pass
    if isinstance(argv, list) and any(isinstance(a, str) and ("<<" in a or a.startswith("- ")) for a in argv):
        # Found in the Bus Trip rebuild: the agent sent a shell heredoc (python - <<'PY' ...) several times.
        return ToolResult(False, "run_command runs one program without a shell, so heredocs (<<), pipes and"
                          " redirections do not work. For a Python snippet use [\"python\", \"-c\", \"<code>\"],"
                          " or write a script file with write_file and run [\"python\", \"script.py\"].")
    if ctx.services.get("offline_build"):
        from .build_recovery import maven_argv
        argv = maven_argv(argv)
    # An empty cwd means the workspace (gpt-oss-20B sends "" in the Bus Trip acceptance test)
    return run_argv(ctx.policy, argv, args.get("timeout_seconds"), args.get("cwd") or ".")


def _search_code(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from .source_generation import excluded
    source_only = ctx.services.get("source_only_generation", False)
    knowledge = ctx.services.get("knowledge")
    if not source_only and knowledge is not None and ctx.project_id is not None:
        hits = knowledge.search(ctx.project_id, args["query"], limit=int(args.get("limit", 20)))
        if hits:
            return ToolResult(True, "\n".join(f"{h['path']}: {h['snippet']}" for h in hits), {"hits": len(hits)})
    # Fallback: plain substring scan of the workspace.
    needle = args["query"].lower()
    hits = []
    for dirpath, dirnames, filenames in os.walk(ctx.policy.workspace):
        dirnames[:] = [d for d in dirnames if d not in {".git", "node_modules", "__pycache__", ".venv"}
                        and (not source_only or not excluded(Path(dirpath,d).relative_to(ctx.policy.workspace).as_posix()))]
        for f in filenames:
            p = Path(dirpath, f)
            try:
                if p.stat().st_size > 1_000_000:
                    continue
                for n, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                    if needle in line.lower():
                        hits.append(f"{p.relative_to(ctx.policy.workspace).as_posix()}:{n}: {line.strip()[:200]}")
                        if len(hits) >= int(args.get("limit", 20)):
                            return ToolResult(True, "\n".join(hits), {"hits": len(hits)})
            except OSError:
                continue
    return ToolResult(True, "\n".join(hits) or "(no matches)", {"hits": len(hits)})


def _git_diff(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    policy = Policy(ctx.policy.workspace, {"git_diff"}, {"git"}, ctx.policy.command_timeout,
                    ctx.policy.max_output_chars)
    return run_argv(policy, ["git", "diff", "--stat", "--patch"] if args.get("patch", True) else ["git", "status",
                                                                                                    "--short"])


def _delegate(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    orch = ctx.services.get("orchestrator")
    if orch is None or ctx.project_id is None:
        return ToolResult(False, "Delegation is not available in this context.")
    child = orch.create_task(project_id=ctx.project_id, title=args["title"], instructions=args["instructions"],
                             agent_id=args["agent_id"], parent_id=ctx.task_id, created_by="agent",
                             verify_commands=args.get("verify_commands", []))
    return ToolResult(True, f"Created sub-task #{child} for agent {args['agent_id']}.", {"task_id": child})


def _record_decision(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    knowledge = ctx.services.get("knowledge")
    if knowledge is None or ctx.project_id is None:
        return ToolResult(False, "Knowledge store not available.")
    did = knowledge.add_decision(ctx.project_id, args["title"], args["body"], author=f"agent:task{ctx.task_id}")
    return ToolResult(True, f"Decision #{did} recorded.", {"decision_id": did})


ARTIFACT_KINDS = {"requirements", "user_stories", "test_cases", "ui_ux_design", "dev_plan", "test_report",
                  "review_report", "user_manual", "support_runbook"}


def _propose_business_rule(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    knowledge = ctx.services.get("knowledge")
    if knowledge is None or ctx.project_id is None:
        return ToolResult(False, "Knowledge store not available.")
    details = args.get("details", {})
    size = len(json.dumps(details, ensure_ascii=False)) if not isinstance(details, str) else len(details)
    key = str(args.get("rule_key", ""))
    if size > 3000 or key in ARTIFACT_KINDS or re.search(r"stor(y|ies)|epics?|test_?cases?", key, re.I):
        # Small models used this tool to store whole documents (user stories); point them to the right tool.
        return ToolResult(False, "Not saved: a business rule is ONE rule (a short description and its parameters)."
                          " Documents such as user stories, test cases or requirements are saved with save_artifact.")
    rid = knowledge.upsert_rule(ctx.project_id, args["rule_key"], args["name"], args["description"],
                                body=args.get("details", {}), source=args.get("source", ""),
                                created_by=f"agent:task{ctx.task_id}")
    return ToolResult(True, f"Rule {args['rule_key']} saved as draft (id {rid}); a human must approve it.",
                      {"rule_id": rid})


def _finish(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    return ToolResult(True, "finish requested", {"summary": args.get("summary", "")})


def builtin_registry() -> ToolRegistry:
    reg = ToolRegistry()
    s, i, a = {"type": "string"}, {"type": "integer"}, {"type": "array", "items": {"type": "string"}}
    reg.register(Tool("list_files", "List files under a workspace directory.",
                      _obj({"path": s, "pattern": s}, []), "read", _list_files))
    reg.register(Tool("read_file", "Read a text file with line numbers (optionally a line range).",
                      _obj({"path": s, "start_line": i, "end_line": i}, ["path"]), "read", _read_file))
    reg.register(Tool("write_file", "Create or overwrite a text file with the full content.",
                      _obj({"path": s, "content": s, "replace_whole_file": {"type": "boolean"}}, ["path", "content"]),
                      "write", _write_file))
    reg.register(Tool("edit_file", "Replace one exact, unique occurrence of old_text with new_text in a file.",
                      _obj({"path": s, "old_text": s, "new_text": s}, ["path", "old_text", "new_text"]), "write",
                      _edit_file))
    reg.register(Tool("delete_file", "Delete one file in the workspace (not a folder).",
                      _obj({"path": s}, ["path"]), "write", _delete_file))
    reg.register(Tool("search_code", "Search the project's code index (or workspace text) for a query.",
                      _obj({"query": s, "limit": i}, ["query"]), "read", _search_code))
    reg.register(Tool("run_command", "Run an allowed build/test tool as an argv list (no shell). Returns exit code"
                      " and output.", _obj({"argv": a, "cwd": s, "timeout_seconds": i}, ["argv"]), "execute",
                      _run_command))
    reg.register(Tool("git_diff", "Show the current uncommitted changes in the workspace.",
                      _obj({"patch": {"type": "boolean"}}, []), "read", _git_diff))
    reg.register(Tool("delegate", "Create a sub-task for another agent.",
                      _obj({"title": s, "instructions": s, "agent_id": s, "verify_commands": {"type": "array"}},
                           ["title", "instructions", "agent_id"]), "control", _delegate))
    reg.register(Tool("record_decision", "Record a project decision in persistent knowledge.",
                      _obj({"title": s, "body": s}, ["title", "body"]), "control", _record_decision))
    reg.register(Tool("propose_business_rule", "Save a discovered or proposed business rule as a draft for human"
                      " approval.", _obj({"rule_key": s, "name": s, "description": s, "source": s,
                                          "details": {"type": "object"}},
                                         ["rule_key", "name", "description"]), "control", _propose_business_rule))
    reg.register(Tool("finish", "Declare the task complete. The harness then runs the verification commands; the"
                      " task succeeds only if they pass.", _obj({"summary": s}, ["summary"]), "control", _finish))
    return reg
