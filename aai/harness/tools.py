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

from .. import proc
from ..engineering.rules import problems as rule_problems
from ..engineering.store import KINDS as MODEL_KINDS
from ..llm.types import ToolSpec
from . import diagnose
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
        result = self._execute(ctx, tool, name, args)
        blocked = bool(result.data.get("blocked"))
        if ctx.policy.record and (blocked or tool.mode in ("write", "control", "execute") and name != "run_command"):  # run_argv records commands
            path = args.get("path") if isinstance(args, dict) else None
            ctx.policy.record(name, "refused" if blocked else "ok" if result.ok else "failed", files=[path] if isinstance(path, str) else [],
                              command=args.get("argv") if blocked and isinstance(args, dict) and isinstance(args.get("argv"), list) else None, detail=result.output[:300])
        return result

    def _execute(self, ctx: ToolContext, tool: Tool, name: str, args: dict[str, Any]) -> ToolResult:
        try:
            ctx.policy.check_tool(name, tool.mode)
            problems = validate_args(tool.parameters, args)
            if problems:
                return ToolResult(False, "Invalid arguments: " + "; ".join(problems))
            if tool.mode in ("write", "execute"):
                ctx.services["index_stale"] = True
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

def _same_name(workspace: Path, name: str) -> list[str]:
    """Files of that name elsewhere in the project, outside the folders a listing leaves out. Found on the intranet
    PC (#59): the reviewer guessed com/example/bustripwebapp/TripDetailsService.java; the real one is in service/."""
    out = []
    for dirpath, dirnames, filenames in os.walk(workspace):
        dirnames[:] = [d for d in dirnames if d not in {".git", "node_modules", "__pycache__", ".venv"} and not _listing_noise(d)]
        if name in filenames:
            out.append(Path(dirpath, name).relative_to(workspace).as_posix())
        if len(out) >= 5:
            break
    return sorted(out)


LISTING_NOISE = {".aai_deploy", ".aai_human", ".aai_green", "design_drafts", "target", "quarantine", "backups", "screenshots"}


def _listing_noise(name: str) -> bool:
    """Folders a listing of the project leaves out (they can still be listed by path): earlier design drafts,
    design caches, build output, files AAI set aside. Found on the intranet PC (#59): the reviewer's listing was
    hundreds of draft mock-ups and cache files, cut off before any source file."""
    return name in LISTING_NOISE or name.startswith((".design_cache", ".aai_"))


def _noise_path(rel: str) -> bool:
    """A path inside a folder searches leave out (fix v30: found on the intranet PC, #88's search for data-help-id
    answered with AAI's saved copy of the app in .aai_green/task-68 instead of the project's own files)."""
    return any(_listing_noise(part) for part in Path(rel).parts[:-1])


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
                             and not _listing_noise(d)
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


def _read_large(p: Path, args: dict[str, Any]) -> ToolResult:
    """A part of a file that is too large to be read as a whole, line by line. The answer stays small, also when one line is very long."""
    if "start_line" not in args and "end_line" not in args:
        return ToolResult(False, "File larger than 2 MB; read a line range (start_line, end_line).")
    start = max(1, int(args.get("start_line", 1)))
    end, room, out, total = int(args.get("end_line", start + 399)), 200_000, [], 0
    with p.open(encoding="utf-8", errors="replace") as f:
        for total, line in enumerate(f, 1):  # noqa: B007 - the last number is the number of lines
            if start <= total <= end and room > 0:
                text = line.rstrip("\r\n")
                out.append(f"{total:>5}| {text[:room]}" + ("..." if len(text) > room else ""))
                room -= len(text) + 8
    if not out:
        return ToolResult(False, f"The file has {total} lines; there is no line {start}.")
    last = start + len(out) - 1
    return ToolResult(True, "\n".join(out) + (f"\n... ({total - last} more lines)" if last < total else ""), {"lines": total})


def _read_file(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    p = ctx.policy.resolve(args["path"])
    if ctx.services.get("source_only_generation"):
        from .source_generation import excluded
        if excluded(p.relative_to(ctx.policy.workspace).as_posix()):
            return ToolResult(False, "Source-only: this path is historical generated output, not source. Do not inspect it until real build verification.")
    if not p.is_file():
        same = _same_name(ctx.policy.workspace, p.name)
        return ToolResult(False, f"File not found: {args['path']}" + (
            ". A file with this name is at: " + ", ".join(same[:5]) + " (read that path)" if same else ""))
    if p.stat().st_size > 2_000_000:
        return _read_large(p, args)
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(1, int(args.get("start_line", 1)))
    end = min(len(lines), int(args.get("end_line", start + 399)))
    body = "\n".join(f"{i:>5}| {lines[i - 1]}" for i in range(start, end + 1))
    more = f"\n... ({len(lines) - end} more lines)" if end < len(lines) else ""
    if p.suffix == ".py":
        more += diagnose.syntax_note(args["path"], "\n".join(lines) + "\n", ctx.policy.workspace)
    return ToolResult(True, body + more, {"lines": len(lines)})


SCRIPT_SUFFIXES = (".sh", ".bash", ".bat", ".cmd", ".ps1")
# Build and project files that must parse; a broken one stops every build (found: pom.xml in task #39).
STRICT_JSON = {"package.json", "composer.json", "package-lock.json", "appsettings.json"}


def structure_problem(path: str, content: str) -> str:
    """Why this content is not a valid file of its kind ('' when it is, or the kind is not checked): XML files must
    be well-formed, and the JSON build files must be JSON."""
    name = Path(path).name.lower()
    try:
        if name.endswith((".xml", ".csproj", ".props", ".targets")):
            import xml.etree.ElementTree as ET
            ET.fromstring(content.encode("utf-8"))  # nosec B314 - parses text the agent wrote, no entity expansion
        elif name in STRICT_JSON:
            json.loads(content)
    except Exception as e:  # noqa: BLE001 - any parse error is the answer
        return f"{'XML' if not name.endswith('.json') else 'JSON'} error: {str(e)[:160]}"
    return ""


def broken_build_files(workspace: Path) -> list[str]:
    """Top-level build files that do not parse, with the reason."""
    out = []
    for name in ("pom.xml", "package.json", "composer.json"):
        f = Path(workspace) / name
        if f.is_file():
            try:
                problem = structure_problem(name, f.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if problem:
                out.append(f"{name}: {problem}")
    return out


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


def _pom_notes(args: dict[str, Any]) -> list[str]:
    """A Spring Boot pom.xml is saved with its parent, offline version and Java level right (see maven_pom); the
    content in args is replaced by the repaired text and the changes are reported to the agent."""
    if Path(str(args.get("path", ""))).name.lower() != "pom.xml":
        return []
    from .maven_pom import repair
    args["content"], notes = repair(args["content"])
    return notes


def _artifact_kind(ctx: ToolContext, path: str) -> str:
    """The JSON delivery artifact (dev_plan, user_stories ...) this workspace path is, or ''."""
    from ..pipeline.artifacts import ARTIFACTS
    try:
        rel = ctx.policy.resolve(path, for_write=True).relative_to(ctx.policy.workspace.resolve()).as_posix()
    except (ValueError, OSError):
        return ""
    return next((k for k, v in ARTIFACTS.items() if v == rel and v.endswith(".json")), "")


def _as_artifact(ctx: ToolContext, kind: str, content: str, how: str) -> ToolResult:
    """write_file/edit_file on a JSON artifact goes through save_artifact's checks. Found on the intranet PC (#39):
    refused a 'done' without files by save_artifact, the agent wrote docs/aai/dev_plan.json with write_file instead
    and marked trip-details done with no source file saved."""
    from ..pipeline.artifacts import _save
    r = _save(ctx, {"kind": kind, "content": content, "mode": "replace"})
    if r.ok:
        return ToolResult(True, f"{how} (checked as save_artifact kind '{kind}'): " + r.output, r.data)
    return ToolResult(False, r.output + f"\n(write_file and edit_file on this file are checked like save_artifact"
                      f" kind '{kind}'.)", r.data)


AAI_OWNED_MARKS = ("Generated by AAI application foundation", "Generated by AAI screens")


def aai_owned(ws: Path, p: Path) -> str | None:
    """fix v21: files AAI writes itself and rewrites at every verification (sign-in and security, the screens and
    their shared files). Found on the intranet PC (#64): the model spent its steps editing SecurityConfig.java,
    which AAI rewrites anyway."""
    try:
        rel = p.resolve().relative_to(Path(ws).resolve()).as_posix()
    except ValueError:
        return None
    text = p.read_text(encoding="utf-8", errors="replace")[:4000] if p.is_file() else ""
    static = "src/main/resources/static/"
    owned = any(m in text for m in AAI_OWNED_MARKS) or (
        rel.startswith((static + "aai/", static + "screens/")) and (Path(ws) / static / "aai/app.js").is_file())
    if not owned:
        return None
    return (f"Refused: {rel} is written by AAI (sign-in, security, test users or screens) and rewritten at every"
            " verification, so a change here would be lost. Nothing was changed. Do not edit it: fix the services,"
            " controllers, rules and tests instead. If a finding is only about this file, say so when you call finish.")


def same_code(before: str, after: str) -> bool:
    """A write that changes nothing but spaces, tabs or line endings is not a change (fix v21)."""
    return re.sub(r"\s+", "", before) == re.sub(r"\s+", "", after)


def _write_file(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from ..pipeline.artifacts import placeholder
    if placeholder(args["content"]):
        now = ""
        p = ctx.policy.resolve(args["path"])
        if p.is_file() and p.stat().st_size <= 4000:
            text = p.read_text(encoding="utf-8", errors="replace")
            now = f" The file is now:\n{text}" + diagnose.syntax_note(args["path"], text, ctx.policy.workspace)
        return ToolResult(False, "Refused: 'content' is a note about older text, not source code. Send the complete real"
                          f" text of {args['path']} in 'content'.{now}")
    kind = _artifact_kind(ctx, args["path"])
    if kind:
        return _as_artifact(ctx, kind, args["content"], f"Wrote {args['path']}")
    p = ctx.policy.resolve(args["path"], for_write=True)
    owned = aai_owned(ctx.policy.workspace, p)
    if owned:
        return ToolResult(False, owned, {"soft": True, "blocked": "aai_owned"})
    from .java_restore import guard_scaffold_write
    guarded = guard_scaffold_write(ctx.policy.workspace, p)
    if guarded:
        return ToolResult(False, guarded, {"soft": True, "blocked": "aai_owned"})
    written = [ln for ln in str(args["content"]).splitlines() if ln.strip()]
    if written and all(re.match(r" *\d+\| ?", ln) for ln in written) and p.suffix not in (".md", ".txt", ".csv"):
        # A small model copied the line numbers of read_file into the file, and only the lines it had read.
        first = int(written[0].split("|")[0])
        if first > 1:
            shown = p.read_text(encoding="utf-8", errors="replace")[:6000] if p.is_file() else ""
            return ToolResult(False, f"Refused: this is only a part of the file, from line {first}. Nothing was written."
                              f" Send the whole file, without line numbers.\nIt is now:\n{shown}", {"soft": True})
        args = {**args, "content": _unnumber(args["content"])}
    refusal = _toolchain_refusal(args["path"], args["content"])
    if refusal:
        return ToolResult(False, refusal, {"blocked": "toolchain"})
    problem = structure_problem(args["path"], args["content"])
    if problem:
        return ToolResult(False, f"Refused: {args['path']} would not be valid ({problem}). Nothing was written; send"
                          " the complete, well-formed file.", {"soft": True})
    args = dict(args)
    pom_notes = _pom_notes(args)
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
    twin = _java_twin(ctx.policy.workspace, p)
    if twin:
        return ToolResult(False, f"Refused: {p.name} already exists at {twin}. A second class with the same name in"
                          " another package breaks the build and the tests. Change that file instead (read_file it,"
                          " then write_file it whole), and import it from there.", {"soft": True})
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
        from ..storage.files import write_whole
        write_whole(p, args["content"])
    else:
        p.write_text(args["content"], encoding="utf-8")
    diff = _diff(args["path"], before, args["content"])
    extra = ("\nAAI corrected this pom.xml so it builds offline: " + "; ".join(pom_notes) + ". Keep these parts."
             if pom_notes else "")
    missing = _missing_java_imports(ctx.policy.workspace, p, args["content"])
    if missing:
        extra += ("\nThese project classes it imports do not exist: " + ", ".join(missing[:8]) + ". Create each one"
                  " with write_file, or import the class that does exist, before running the build.")
    extra += diagnose.syntax_note(args["path"], args["content"], ctx.policy.workspace)
    changed = not (before and same_code(before, args["content"]))
    if not changed:
        extra += ("\nNothing changed: the content is the same as before apart from spaces or line endings. This"
                  " is not progress; change the code that the problem is in.")
    return ToolResult(True, f"Wrote {args['path']} ({len(args['content'])} chars).{extra}", {"diff": diff,
                                                                                          "changed": changed})


JAVA_ROOTS = ("src/main/java", "src/test/java")


def _java_root(workspace: Path, p: Path) -> Path | None:
    for r in JAVA_ROOTS:
        base = (Path(workspace) / r).resolve()
        if p.resolve().is_relative_to(base):
            return base
    return None


def _java_twin(workspace: Path, p: Path) -> str:
    """Another file of the same class name in the same source root, when p is a new .java file. Found on the
    intranet PC (#39 on v7): the agent wrote TripDetailsService both in the root package and in service/."""
    if p.suffix != ".java" or p.exists():
        return ""
    base = _java_root(workspace, p)
    if base is None or not base.is_dir():
        return ""
    for other in base.rglob(p.name):
        if other.is_file() and other.resolve() != p.resolve():
            return other.relative_to(Path(workspace).resolve()).as_posix()
    return ""


def _missing_java_imports(workspace: Path, p: Path, content: str) -> list[str]:
    """Imports of the project's own classes (same first two package segments) that have no source file. Found in
    #39 on v7: a test imported model.Trip and repository.TripRepository, which were never written."""
    if p.suffix != ".java" or _java_root(workspace, p) is None:
        return []
    pkg = re.search(r"^\s*package\s+([\w.]+)\s*;", content, re.M)
    if not pkg or pkg.group(1).count(".") < 1:
        return []
    own = ".".join(pkg.group(1).split(".")[:2]) + "."
    missing = []
    for name in re.findall(r"^\s*import\s+([\w.]+)\s*;", content, re.M):
        if not name.startswith(own) or name.endswith(".*"):
            continue
        rel = name.replace(".", "/") + ".java"
        if not any((Path(workspace) / r / rel).is_file() for r in JAVA_ROOTS):
            missing.append(name)
    return missing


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


def _whole_file(path: str, old_text: str, new_text: str) -> bool:
    """An edit_file on a missing file whose new_text is a complete file: empty old_text, or a whole Java/C#
    compilation unit or Python module."""
    if not new_text.strip():
        return False
    if not old_text.strip():
        return True
    suffix = Path(path).suffix.lower()
    if suffix in (".java", ".kt", ".cs"):
        return bool(re.search(r"^\s*(package|import|using|namespace)\b", new_text, re.M)
                    and re.search(r"\b(class|interface|record|enum)\s+\w+", new_text))
    if suffix == ".py":
        return bool(re.search(r"^(def|class|import|from)\b", new_text, re.M)) and new_text.count("\n") >= 2
    return False


def _edit_file(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    p = ctx.policy.resolve(args["path"], for_write=True)
    if ctx.services.get("source_only_generation"):
        from .source_generation import excluded
        if excluded(p.relative_to(ctx.policy.workspace).as_posix()):
            return ToolResult(False, "Source-only: generated output is deferred. Write implementation or test source, not build artifacts.")
    if not p.is_file():
        if _whole_file(args["path"], args.get("old_text", ""), args.get("new_text", "")):
            # Found on the intranet PC (#39 on v8): the model kept "editing" a test file it had never created, with
            # the whole class as new_text, until four misses in a row ended the task. That is a create: do it.
            r = _write_file(ctx, {"path": args["path"], "content": args["new_text"]})
            if r.ok:
                return ToolResult(True, r.output.replace("Wrote", f"{args['path']} did not exist, so AAI created it"
                                                         " with new_text as its whole content: wrote", 1), r.data)
            return r
        return ToolResult(False, f"File not found: {args['path']}. To create it, call write_file with its whole"
                          " content.", {"soft": True})
    owned = aai_owned(ctx.policy.workspace, p)
    if owned:
        return ToolResult(False, owned, {"soft": True, "blocked": "aai_owned"})
    from .java_restore import guard_scaffold_write
    guarded = guard_scaffold_write(ctx.policy.workspace, p)
    if guarded:
        return ToolResult(False, guarded, {"soft": True, "blocked": "aai_owned"})
    refusal = _toolchain_refusal(args["path"], args.get("new_text", ""))
    if refusal:
        return ToolResult(False, refusal, {"blocked": "toolchain"})
    text = p.read_text(encoding="utf-8")
    if ctx.services.get("edit_disabled") or args["path"] in ctx.services.get("edit_blocked_files", ()):
        # Switched off by the stuck detector (loop._edit_strategy) after repeated failed edits.
        what = "this task" if ctx.services.get("edit_disabled") else args["path"]
        shown = text if len(text) <= 4000 else text[:4000] + "\n... (cut; read_file for the rest)"
        return ToolResult(False, f"edit_file is switched off for {what}. Write {args['path']} whole with write_file"
                          f" (replace_whole_file: true). Its current content is:\n{shown}", {"soft": True})
    if args["old_text"] == args["new_text"]:
        # Found in the Bus Trip rebuild: an edit with identical old and new text "succeeded" and looked like progress.
        return ToolResult(False, "old_text and new_text are identical, so nothing would change. Decide what the code"
                          " should become and put that in new_text, or write the whole file with write_file.",
                          {"soft": True})
    if not args["old_text"].strip():
        # Small models send an empty old_text for "put this at the top" or together with the whole new file.
        new_text = str(args.get("new_text", ""))
        imports = [ln for ln in new_text.splitlines() if ln.strip()]
        if text.strip() and text.strip() in new_text:
            args = {**args, "old_text": text, "new_text": new_text.rstrip("\n") + "\n"}
        elif imports and p.suffix == ".py" and all(re.match(r"(?:from \S+ )?import \S", ln) for ln in imports) \
                and re.match(r"(?:from (?!__future__)|import |def |class |@|#)", text):
            args = {**args, "old_text": text, "new_text": "\n".join(imports) + "\n" + text}
        else:
            return ToolResult(False, "old_text is empty, so it is not clear where new_text belongs. Copy the lines to replace"
                              " into old_text, or send the whole file with write_file (replace_whole_file: true).", {"soft": True})
    count = text.count(args["old_text"])
    if count == 0 and _NUMBERED.match(args["old_text"] or ""):
        # Found in the Bus Trip acceptance test: the agent copied read_file's "    1| " line numbers into its edit.
        args = {**args, "old_text": _unnumber(args["old_text"]), "new_text": _unnumber(args.get("new_text", ""))}
        count = text.count(args["old_text"])
    if count == 0:
        # Found on the intranet PC (V1.0.26, task #38): the local coder model sent four edits whose old_text was not
        # in the file, and the task died on "4 consecutive tool errors" without a file written. First accept the
        # same lines with other whitespace or indentation; otherwise show the agent the text that is really there.
        flex = _flexible_replace(text, args["old_text"], args.get("new_text", ""))
        if flex is None:
            misses = ctx.services.setdefault("edit_misses", {})
            misses[args["path"]] = misses.get(args["path"], 0) + 1
            return ToolResult(False, _edit_miss(args["path"], text, args["old_text"], misses[args["path"]]),
                              {"soft": True})
        if isinstance(flex, int):
            return ToolResult(False, f"old_text (ignoring whitespace) occurs {flex} times; include more surrounding"
                              " lines to make it unique.", {"soft": True})
        new = flex
    elif count > 1:
        return ToolResult(False, f"old_text occurs {count} times; include more surrounding lines to make it unique.",
                          {"soft": True})
    else:
        new = text.replace(args["old_text"], args["new_text"], 1)
    from ..pipeline.artifacts import placeholder
    if placeholder(new):
        return ToolResult(False, "Refusing context placeholder as file content.")
    problem = structure_problem(args["path"], new)
    if problem:
        # Found in #39: edits left pom.xml as "<version>2.7.5</version>2.7.5</version>". A build file that does not
        # parse is never saved; the agent is told why and shown the text to rewrite.
        return ToolResult(False, f"Refused: after this edit {args['path']} would not be valid ({problem}). Nothing"
                          " was changed. Write the whole file with write_file (replace_whole_file: true).",
                          {"soft": True})
    kind = _artifact_kind(ctx, args["path"])
    if kind:
        return _as_artifact(ctx, kind, new, f"Edited {args['path']}")
    fix = {"path": args["path"], "content": new}
    pom_notes = _pom_notes(fix)
    new = fix["content"]
    p.write_text(new, encoding="utf-8")
    extra = ("\nAAI corrected this pom.xml so it builds offline: " + "; ".join(pom_notes) + ". Keep these parts."
             if pom_notes else "")
    changed = not same_code(text, new)
    if not changed:
        extra += ("\nNothing changed: the file is the same as before apart from spaces or line endings. This is not"
                  " progress; change the code that the problem is in.")
    extra += diagnose.syntax_note(args["path"], new, ctx.policy.workspace)
    return ToolResult(True, f"Edited {args['path']}.{extra}", {"diff": _diff(args["path"], text, new),
                                                               "changed": changed})


def _norm_lines(text: str, *, indent: bool) -> list[str]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return [ln.strip() if not indent else ln.rstrip() for ln in lines]


def _flexible_replace(text: str, old: str, new: str) -> str | int | None:
    """Replace old by new when old's lines are in text with different line endings, trailing spaces or indentation.
    Returns the new text, the number of places when it is not unique, or None when the lines are not there."""
    old_lines = [ln for ln in old.replace("\r\n", "\n").split("\n")]
    while old_lines and not old_lines[0].strip():
        old_lines.pop(0)
    while old_lines and not old_lines[-1].strip():
        old_lines.pop()
    if not old_lines:
        return None
    lines = text.split("\n")
    for indent in (True, False):  # first exact indentation (whitespace at the line ends only), then any indentation
        want = _norm_lines("\n".join(old_lines), indent=indent)
        have = _norm_lines(text, indent=indent)
        n = len(want)
        hits = [i for i in range(len(have) - n + 1) if have[i:i + n] == want]
        if len(hits) > 1:
            return len(hits)
        if hits:
            i = hits[0]
            new_lines = new.replace("\r\n", "\n").split("\n")
            if not indent:
                # Shift the new code by the difference between the file's indentation and the agent's.
                def lead(s: str) -> str:
                    return s[: len(s) - len(s.lstrip())]
                have_lead, old_lead = lead(lines[i]), lead(old_lines[0])
                if have_lead != old_lead:
                    new_lines = [(have_lead + ln[len(old_lead):] if ln.startswith(old_lead) else have_lead + ln.lstrip())
                                 if ln.strip() else ln for ln in new_lines]
            return "\n".join(lines[:i] + new_lines + lines[i + n:])
    return None


def _edit_miss(path: str, text: str, old: str, misses: int) -> str:
    """What the agent needs after an edit that did not match: the text that really is in the file near what it
    meant, so the next edit copies real text instead of guessing again."""
    lines = text.split("\n")
    want = [ln.strip() for ln in old.split("\n") if ln.strip()]
    msg = f"old_text not found in {path} ({len(lines)} lines)."
    if len(lines) <= 60 and len(text) <= 4000:
        msg += " The whole file is:\n" + text
    elif want:
        n = max(len(want), 1)
        best, at = 0.0, 0
        stripped = [ln.strip() for ln in lines]
        for i in range(0, max(len(lines) - n + 1, 1)):
            r = difflib.SequenceMatcher(None, "\n".join(want), "\n".join(stripped[i:i + n])).quick_ratio()
            if r > best:
                best, at = r, i
        lo, hi = max(at - 3, 0), min(at + n + 3, len(lines))
        msg += f" The closest text is at lines {lo + 1}-{hi}:\n" + "\n".join(lines[lo:hi])
    msg += ("\nCopy old_text exactly from the text above (no line numbers), or rewrite the whole file with write_file"
            " (replace_whole_file: true).")
    if misses >= 2:
        msg += (f" This is miss {misses} on {path}: stop using edit_file on it; write the whole file with write_file.")
    return msg


def _diff(path: str, a: str, b: str) -> str:
    return "".join(difflib.unified_diff(a.splitlines(True), b.splitlines(True), f"a/{path}", f"b/{path}"))[:20000]


def run_argv(policy: Policy, argv: list[str], timeout: int | None = None, cwd: str = ".") -> ToolResult:
    result = _run_argv(policy, argv, timeout, cwd)
    if policy.record:
        code = result.data.get("exit_code")
        policy.record("run_command", "ok" if result.ok else "failed", command=[str(a) for a in argv], detail="did not finish" if code is None else f"exit code {code}")
    return result


def _run_argv(policy: Policy, argv: list[str], timeout: int | None, cwd: str) -> ToolResult:
    argv = policy.check_command(argv)
    workdir = policy.resolve(cwd)
    t0 = time.monotonic()
    try:
        from .portable_runtime import environment, resolve_command, name_of
        env, portable = environment(policy.command_env())
        resolved = resolve_command(argv, env, portable)
        if name_of(argv[0]) == "composer" and len(resolved) > len(argv):
            policy.check_command(["php", *resolved[1:]])
        reused = policy.results.find(argv, workdir, resolved) if policy.results else None
        if reused is not None:
            return reused
        done = proc.run(resolved, cwd=workdir, env=env, cancel=policy.interrupted, limits=policy.limits,
                        timeout=min(int(timeout or policy.command_timeout), policy.command_timeout))
    except proc.Cancelled as e:
        return ToolResult(False, "Command stopped: the task was cancelled or all agents were paused.\n"
                          + e.output[-policy.max_output_chars:], {"exit_code": None, "interrupted": True,
                                                                  "duration_ms": int((time.monotonic()-t0)*1000)})
    except (FileNotFoundError, PermissionError, ValueError, OSError) as exc:
        return ToolResult(False, f"Command unavailable: {argv[0]}: {exc}", {"exit_code": None})
    except subprocess.TimeoutExpired as e:
        def decode(x):
            return x.decode("utf-8", errors="replace") if isinstance(x, bytes) else (x or "")
        partial = decode(e.stdout) + "\n" + decode(e.stderr)
        return ToolResult(False, f"Command timed out after {min(int(timeout or policy.command_timeout), policy.command_timeout)}s\n" + partial[-policy.max_output_chars:], {"exit_code": None, "duration_ms": int((time.monotonic()-t0)*1000)})
    out = (done.stdout or "") + (("\n[stderr]\n" + done.stderr) if done.stderr else "")
    limit = policy.max_output_chars
    if len(out) > limit:
        out = out[: limit // 2] + "\n... (output truncated) ...\n" + out[-limit // 2:]
    first = diagnose.first_error(out, policy.workspace) if done.returncode else ""
    root = policy.workspace.resolve()
    lost = re.search(r"No module named '(\w+)", first)
    if done.returncode and lost and workdir != root and ((root / lost[1]).is_dir() or (root / f"{lost[1]}.py").is_file()):
        first += f"\n'{lost[1]}' is in the project folder, and the command ran in the folder {cwd}. Run it with cwd \".\"."
    if done.returncode == 5 and "pytest" in argv and workdir != root:
        first = f"pytest found no tests in the folder {cwd}. Run it in the project folder: cwd \".\"."
    result = ToolResult(done.returncode == 0, f"exit code {done.returncode}\n" + (f"FIRST ERROR: {first}\n" if first else "") + out,
                        {"exit_code": done.returncode, "argv": argv,
                         "duration_ms": int((time.monotonic() - t0) * 1000)})
    if policy.results:
        policy.results.keep(argv, workdir, resolved, result)
    return result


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
    # The index describes the project folder, not the branch of a team member: that one is read as it is.
    if not source_only and knowledge is not None and ctx.project_id is not None and "team" not in ctx.services:
        if ctx.services.pop("index_stale", False):  # files were written since: only those are read again
            knowledge.index(ctx.project_id, ctx.policy.workspace, embed=False)
        hits = [h for h in knowledge.search(ctx.project_id, args["query"], limit=int(args.get("limit", 20)))
                if not _noise_path(str(h.get("path") or ""))]
        if hits:
            return ToolResult(True, "\n".join(f"{h['path']}: {h['snippet']}" for h in hits), {"hits": len(hits)})
    # Fallback: plain substring scan of the workspace.
    needle = args["query"].lower()
    hits = []
    for dirpath, dirnames, filenames in os.walk(ctx.policy.workspace):
        dirnames[:] = [d for d in dirnames if d not in {".git", "node_modules", "__pycache__", ".venv"}
                        and not _listing_noise(d)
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
    if not any((d / ".git").exists() for d in (ctx.policy.workspace, *ctx.policy.workspace.parents)):
        return ToolResult(True, "This project has no git history, so there is nothing to compare. Use list_files and"
                                " read_file to see the code.")
    policy = Policy(ctx.policy.workspace, {"git_diff"}, {"git"}, ctx.policy.command_timeout,
                    ctx.policy.max_output_chars)
    return run_argv(policy, ["git", "diff", "--stat", "--patch"] if args.get("patch", True) else ["git", "status",
                                                                                                    "--short"])


def _delegation_refused(ctx: ToolContext, orch: Any, agent_id: str) -> str | None:
    """The limits of delegation. Without them one weak model filled the queue: 25 levels of the same task."""
    if "delegate" in orch.catalog.agents[agent_id].get("tools", []):
        return (f"'{agent_id}' only splits work, as you do. Give the sub-task to the agent that does the work, or finish"
                " with your plan.")
    from ..agents.contracts import DELEGATION
    limits = {**DELEGATION, **(orch.harness_cfg.get("delegation") or {})}
    children = orch.db.one("SELECT COUNT(*) AS n FROM tasks WHERE parent_id=?", (ctx.task_id,))["n"]
    if children >= limits["max_children"]:
        return f"You already created {children} sub-tasks, the most one task may have. Finish with your plan."
    depth, root = 0, ctx.task_id
    while depth <= limits["max_depth"]:
        parent = orch.db.one("SELECT parent_id FROM tasks WHERE id=?", (root,))
        if not parent or not parent["parent_id"]:
            break
        root, depth = parent["parent_id"], depth + 1
    if depth >= limits["max_depth"]:
        return f"This task is already {depth} levels below the first one. Do the work here, or finish with your plan."
    total, level = 0, [root]
    while level and total < limits["max_total"]:
        level = [r["id"] for r in orch.db.query(
            f"SELECT id FROM tasks WHERE parent_id IN ({','.join('?' * len(level))})", level)]  # nosec B608
        total += len(level)
    if total >= limits["max_total"]:
        return f"This piece of work already has {total} sub-tasks, the most allowed. Finish with your plan."
    return None


def _delegate(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    orch = ctx.services.get("orchestrator")
    if orch is None or ctx.project_id is None:
        return ToolResult(False, "Delegation is not available in this context.")
    known = orch.catalog.agents
    agent_id = re.sub(r"[^a-z0-9]+", "_", str(args["agent_id"]).lower()).strip("_").removesuffix("_agent")
    if agent_id not in known:
        # Found on the intranet PC (#91): the model invented 'project_planner' and was not told which agents exist.
        close = difflib.get_close_matches(agent_id, known, n=3, cutoff=0.5)
        return ToolResult(False, f"There is no agent '{args['agent_id']}'. " + (f"Closest: {', '.join(close)}. "
                                                                                if close else "")
                          + f"Use one of: {', '.join(sorted(known))}.")
    refusal = _delegation_refused(ctx, orch, agent_id)
    if refusal:
        return ToolResult(False, refusal)
    args = {**args, "agent_id": agent_id}
    own = {r["id"] for r in orch.db.query("SELECT id FROM tasks WHERE parent_id=?", (ctx.task_id,))}
    after = []
    for x in args.get("depends_on") or []:
        if not str(x).lstrip("#").isdigit() or int(str(x).lstrip("#")) not in own:
            return ToolResult(False, f"depends_on: #{x} is not one of the sub-tasks you created ({sorted(own) or 'none'}).")
        after.append(int(str(x).lstrip("#")))
    child = orch.create_task(depends_on=after, project_id=ctx.project_id, title=args["title"], instructions=args["instructions"],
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


RULE_EXAMPLE = ('{"trigger":"submit","inputs":{"seats":{"type":"number"},"capacity":{"type":"number"}},'
                '"when":{"field":"seats","op":">","other":"capacity"},'
                '"then":{"decision":"deny","message":"Not enough seats."}}')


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
    logic = args.get("logic")
    if logic and (wrong := rule_problems(logic)):
        return ToolResult(False, "Not saved, the logic is not valid: " + " ".join(wrong[:8]) + f" Example: {RULE_EXAMPLE}")
    body = details if isinstance(details, dict) else {"details": details}
    from ..pipeline.template_text import item_problems
    about = f"{args['name']} {args['description']}"
    if re.search(r"\b(epics?|user stor(?:y|ies)|requirements?|test cases?)\b[\w\s]{0,20}\bartifacts?\b|\bartifact kinds?\b", about, re.I):
        # Found on the intranet PC (#100): AAI's own document kinds were proposed as a rule of the customer's business.
        return ToolResult(False, "Not saved: this describes AAI's documents, not the business. A business rule says what"
                          " the application must check or decide, e.g. 'A driver with an expired licence cannot be assigned'.")
    why = item_problems("business_rules", args)
    if why:
        return ToolResult(False, f"Not saved: this is a template, not a rule ({'; '.join(why)}). Write the real rule.")
    rid = knowledge.upsert_rule(ctx.project_id, args["rule_key"], args["name"], args["description"],
                                body={**body, "logic": logic} if logic else body, source=args.get("source", ""),
                                created_by=f"agent:task{ctx.task_id}")
    return ToolResult(True, f"Rule {args['rule_key']} saved as draft (id {rid}); a human must approve it." + (
        "" if logic else " It has no logic yet, so it cannot be tested. If it compares values, save it again with \"logic\"."),
                      {"rule_id": rid})


MODEL_EXAMPLES = {
    "data_model": '{"entities":{"bus":{"description":"A vehicle","fields":{"plate":{"type":"text","length":12,"required":true,"unique":true},'
                  '"seats":{"type":"integer","min":1}},"access":{"create":["operations"],"read":["*"]}},"trip":{"fields":{"bus":'
                  '{"type":"reference","to":"bus","required":true},"starts_at":{"type":"datetime"}},"unique":[["bus","starts_at"]]}}}',
    "workflow": '{"entity":"trip","initial":"draft","states":{"draft":{},"approved":{"final":true}},"transitions":{"submit":{"from":["draft"],'
                '"to":"approved","roles":["employee"],"approvals":{"steps":[{"role":"manager"}],"reject_to":"draft"}}}}'}


def _propose_model(kind: str) -> Callable[[ToolContext, dict[str, Any]], ToolResult]:
    def propose(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        knowledge = ctx.services.get("knowledge")
        if knowledge is None or ctx.project_id is None:
            return ToolResult(False, "Knowledge store not available.")
        wrong = MODEL_KINDS[kind](args["model"])
        if wrong:
            return ToolResult(False, "Not saved, correct this and send the whole model again:\n- " + "\n- ".join(wrong[:15])
                              + f"\nExample: {MODEL_EXAMPLES[kind]}")
        key = "main" if kind == "data_model" else str(args["model"].get("entity") or args.get("name", ""))
        try:
            mid = knowledge.models.save(ctx.project_id, kind, key, str(args.get("name", "")), args["model"], by=f"agent:task{ctx.task_id}",
                                        source=str(args.get("source", ""))[:500])
        except ValueError as e:
            return ToolResult(False, str(e))
        return ToolResult(True, f"Saved as a draft (id {mid}); a person must approve it.", {"model_id": mid})
    return propose


def _read_model(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    knowledge = ctx.services.get("knowledge")
    if knowledge is None or ctx.project_id is None:
        return ToolResult(False, "Knowledge store not available.")
    found = [m for m in knowledge.models.in_effect(ctx.project_id, args["kind"]) if not args.get("key") or m["item_key"] == args["key"]] if (
        args["kind"] in MODEL_KINDS) else []
    if not found:
        return ToolResult(False, "There is no approved model of this kind.")
    return ToolResult(True, "\n".join(f"{m['item_key']} version {m['version']}: {json.dumps(m['body'], ensure_ascii=False)}" for m in found))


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
                      _obj({"title": s, "instructions": s, "agent_id": s, "verify_commands": {"type": "array"},
                            "depends_on": {"type": "array", "description": "numbers of your sub-tasks that must finish first"}},
                           ["title", "instructions", "agent_id"]), "control", _delegate))
    reg.register(Tool("record_decision", "Record a project decision in persistent knowledge.",
                      _obj({"title": s, "body": s}, ["title", "body"]), "control", _record_decision))
    reg.register(Tool("propose_business_rule", "Save a discovered or proposed business rule as a draft for human"
                      " approval.", _obj({"rule_key": s, "name": s, "description": s, "source": s,
                                          "details": {"type": "object"},
                                          "logic": {"type": "object", "description": "what AAI can run and test, e.g. "
                                                    + RULE_EXAMPLE + " Types: number text date datetime boolean. op: ="
                                                    " != < <= > >= between in not_in is_empty is_not_empty, with \"value\""
                                                    " or \"other\"; combine with all, any, not. decision: allow warn"
                                                    " require_approval (with approver) deny"}},
                                         ["rule_key", "name", "description"]), "control", _propose_business_rule))
    for name, kind, what in (("propose_data_model", "data_model", "the whole data model (tables, fields, links, access by role)"),
                             ("propose_workflow", "workflow", "one workflow (states, transitions, roles, approvals)")):
        reg.register(Tool(name, f"Save {what} as a draft for human approval. AAI checks it. Example: {MODEL_EXAMPLES[kind]}",
                          _obj({"name": s, "model": {"type": "object"}, "source": s}, ["name", "model"]), "control", _propose_model(kind)))
    reg.register(Tool("read_engineering_model", "Read the approved data model or workflows in full.",
                      _obj({"kind": {"type": "string", "enum": list(MODEL_KINDS)}, "key": s}, ["kind"]), "read", _read_model))
    reg.register(Tool("finish", "Declare the task complete. The harness then runs the verification commands; the"
                      " task succeeds only if they pass.", _obj({"summary": s}, ["summary"]), "control", _finish))
    from . import ui_tools
    ui_tools.register(reg)
    return reg
