"""Load requirements that were written outside AAI: one ZIP with documents, user stories, test cases and business rules.

Asked for on the intranet PC: a small local model had filled a project with template text, and the complete requirements
came from people. Nothing is taken on trust: the package is checked as strictly as the work of an agent, what it replaces
stays in docs/aai/history/, business rules arrive as drafts, and the pipeline asks its approvers as always.

In the ZIP, files count by name in any folder and are joined in path order: requirements.md, user_stories.json,
test_cases.json and business_rules.json. Other .md and .csv files are kept in docs/aai/requirements/ as they are.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from ..security.rbac import PIPELINE_DECIDERS
from ..storage.files import write_whole
from . import criteria, template_text
from .artifacts import ARTIFACTS, HISTORY, VERSIONED, cross_check, keep_version, validate
from .engine import PipelineError

MAX_BYTES, MAX_UNPACKED, MAX_FILES = 50 * 1024 * 1024, 200 * 1024 * 1024, 5000
FOLDER = "docs/aai/requirements"
JSON_FILES = {"user_stories.json": "user_stories", "test_cases.json": "test_cases", "business_rules.json": "business_rules"}
LOADERS = PIPELINE_DECIDERS | {"business_analyst"}
RULE_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
_PART = re.compile(r"[^\w .()&+-]+")


def _read(data: bytes) -> dict[str, str]:
    """{path: text} of the files that count. Paths are cleaned, so that nothing is written outside the folder."""
    if len(data) > MAX_BYTES:
        raise PipelineError(f"The package is larger than {MAX_BYTES // 1024 // 1024} MB.")
    out: dict[str, str] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_UNPACKED:
                raise PipelineError("The package holds too many files or is too large when unpacked.")
            for info in sorted(infos, key=lambda i: i.filename.replace("\\", "/")):
                parts = [_PART.sub("_", p).strip(" .") for p in PurePosixPath(info.filename.replace("\\", "/")).parts]
                parts = [p for p in parts if p]
                if not parts or parts[0] == "__MACOSX" or not parts[-1].lower().endswith((".md", ".csv", ".json")):
                    continue
                if parts[-1].lower() in ("readme.md", "manifest.json"):
                    continue
                name = "/".join(parts)
                if name.lower() in (k.lower() for k in out):
                    raise PipelineError(f"The package holds {name} twice.")
                try:
                    out[name] = z.read(info).decode("utf-8-sig")
                except UnicodeDecodeError:
                    raise PipelineError(f"{name} is not UTF-8 text.") from None
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, OSError) as e:
        raise PipelineError(f"This is not a readable ZIP file ({e}).") from None
    roots = {n.split("/", 1)[0] for n in out}
    if len(roots) == 1 and all("/" in n for n in out) and any("/" in n.split("/", 1)[1] for n in out):
        out = {n.split("/", 1)[1]: t for n, t in out.items()}  # a ZIP made of one folder
    return out


def _array(text: str) -> list[Any]:
    data = json.loads(text)
    if not isinstance(data, list) or not all(isinstance(i, dict) for i in data):
        raise ValueError("expected a JSON array of objects")
    return data


def _load(path: Path) -> list[dict[str, Any]]:
    try:
        return _array(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _twice(ids: list[str]) -> list[str]:
    seen: set[str] = set()
    return sorted({i for i in ids if i in seen or seen.add(i)})  # type: ignore[func-returns-value]


def _join(documents: dict[str, str]) -> str:
    texts = [t.strip() for n, t in sorted(documents.items()) if n.rsplit("/", 1)[-1].lower() == "requirements.md" and t.strip()]
    if texts and not texts[0].startswith("# "):
        texts.insert(0, "# Requirements")
    return "\n\n".join(texts) + "\n" if texts else ""


class RequirementsPackages:
    def __init__(self, *, orchestrator: Any, pipelines: Any, knowledge: Any, audit: Any) -> None:
        self.orch, self.pipelines, self.knowledge, self.audit = orchestrator, pipelines, knowledge, audit

    def _plan(self, project_id: int, data: bytes, remove_others: bool) -> dict[str, Any]:
        """What loading would do, and every reason why it is refused. Nothing is written."""
        ws = Path(self.orch.workspace(project_id))
        files = _read(data)
        problems: list[str] = []
        warnings: list[str] = []
        new: dict[str, list[dict[str, Any]]] = {k: [] for k in JSON_FILES.values()}
        documents: dict[str, str] = {}
        for name, text in files.items():
            kind = JSON_FILES.get(name.rsplit("/", 1)[-1].lower())
            if kind:
                try:
                    new[kind] += _array(text)
                except ValueError as e:
                    problems.append(f"{name}: {e}")
            elif not name.lower().endswith(".json"):
                documents[name] = text
        stories, cases, rules = new["user_stories"], new["test_cases"], new["business_rules"]
        if not stories and not documents and not problems:
            problems.append("The package holds no requirements.md and no user_stories.json.")
        for kind, items, key in (("user_stories", stories, "id"), ("test_cases", cases, "id"), ("business_rules", rules, "rule_key")):
            double = _twice([str(i.get(key)) for i in items])
            if double:
                problems.append(f"{kind}: used more than once: {', '.join(double[:10])}")

        old = _load(ws / ARTIFACTS["user_stories"])
        templates = set(template_text.template_ids("user_stories", old))
        ids = {str(s.get("id")) for s in stories}
        others = [s for s in old if str(s.get("id")) not in ids and str(s.get("id")) not in templates]
        kept = [] if remove_others and stories else others
        all_stories = kept + stories
        gone = ({str(s.get("id")) for s in old} - {str(s.get("id")) for s in all_stories}) if stories else set()
        if not stories:
            all_stories = old
        old_cases = _load(ws / ARTIFACTS["test_cases"])
        case_ids = {str(c.get("id")) for c in cases}
        bad_cases = set(template_text.template_ids("test_cases", old_cases))
        # A loaded story comes with its own test cases: the earlier ones checked its earlier text.
        with_cases = {str(c.get("story_id")) for c in cases}
        all_cases = [c for c in old_cases if str(c.get("id")) not in case_ids | bad_cases
                     and str(c.get("story_id")) not in gone | with_cases] + cases

        if stories:
            problems += validate("user_stories", json.dumps(all_stories))[:20]
            problems += template_text.problems("user_stories", json.dumps(stories))[:20]
            for s in stories:
                if s.get("priority") not in (None, 1, 2, 3, 4):
                    problems.append(f"story {s.get('id')}: 'priority' must be 1 to 4")
                if not problems:
                    problems += [f"story {s.get('id')}: {x}" for x in criteria.detail_problems(s)[:3]]
            if not problems:
                known = {str(s["id"]) for s in all_stories}
                for s in stories:
                    lost = [str(d) for d in s.get("depends_on") or [] if str(d) not in known]
                    if lost:
                        problems.append(f"story {s['id']}: 'depends_on' names unknown stories {', '.join(lost[:5])}")
        covered = False
        if cases and not problems:
            criteria.number(all_stories)
            criteria.link_cases(all_cases, all_stories)
            problems += validate("test_cases", json.dumps(all_cases))[:20]
            problems += template_text.problems("test_cases", json.dumps(cases))[:20]
            if not problems:
                found = cross_check(all_cases, all_stories)
                loaded = [x for x in found if not x.endswith("has no test case")
                          or any(f" {i} " in f"{x} " or f" {i}/" in x for i in ids)]
                problems += loaded[:20]
                covered = not found
                if found and not loaded:
                    warnings.append(f"{len(found)} stories or acceptance criteria that were already in the project have no test"
                                    " case, so AAI will write the test cases again.")
        for r in rules:
            key = str(r.get("rule_key") or "")
            if not RULE_KEY.fullmatch(key) or not all(isinstance(r.get(f), str) and r[f].strip() for f in ("name", "description")) \
                    or not isinstance(r.get("body", {}), dict):
                problems.append(f"business rule {key or '?'}: needs rule_key, name, description and (optional) body as an object")
            else:
                problems += [f"business rule {key}: {x}" for x in template_text.item_problems("business_rules", r)]
        have = {str(r["rule_key"]): r for r in self.knowledge.rules(project_id)}
        new_rules = [r for r in rules if not self._same(have.get(str(r.get("rule_key"))), r)]
        named = {str(x) for s in stories for x in (s.get("rules") if isinstance(s.get("rules"), list) else [])}
        unknown = sorted(named - set(have) - {str(r.get("rule_key")) for r in rules})
        if unknown:
            warnings.append(f"{len(unknown)} business rules are named in stories but are neither in the package nor in AAI:"
                            f" {', '.join(unknown[:10])}")

        before = {} if remove_others else {f.relative_to(ws / FOLDER).as_posix(): f.read_text(encoding="utf-8", errors="replace")
                                           for f in sorted((ws / FOLDER).rglob("*.md"))} if (ws / FOLDER).is_dir() else {}
        text = _join({**before, **documents})
        current = (ws / ARTIFACTS["requirements"])
        now = current.read_text(encoding="utf-8") if current.is_file() else ""
        if any(n.rsplit("/", 1)[-1].lower() == "requirements.md" for n in documents):
            problems += validate("requirements", text) + template_text.problems("requirements", text)
        else:
            text = now
            if not now.strip() or template_text.problems("requirements", now):
                problems.append("The project has no real requirements document yet, so the package needs a requirements.md.")
        epics: dict[str, int] = {}
        for s in stories:
            epics[str(s.get("epic"))] = epics.get(str(s.get("epic")), 0) + 1
        pipe = self._pipeline(project_id)
        return {"ws": ws, "documents": documents, "stories": all_stories, "cases": all_cases, "rules": new_rules, "text": text,
                "gone": gone, "covered": covered and bool(all_cases), "sha": hashlib.sha256(data).hexdigest(), "summary": {
                    "ok": not problems, "problems": problems[:60], "more_problems": max(0, len(problems) - 60), "warnings": warnings,
                    "epics": [{"epic": k, "stories": n} for k, n in epics.items()],
                    "counts": {"stories": len(stories), "criteria": sum(len(criteria.of(s)) for s in stories),
                               "test_cases": len(cases), "business_rules": len(new_rules), "documents": len(documents)},
                    "removed": sorted(gone), "templates": sorted(templates & gone),
                    "others": [{"id": str(s.get("id")), "title": str(s.get("title"))[:120]} for s in others],
                    "pipeline": pipe and {"id": pipe["id"], "title": pipe["title"]}}}

    @staticmethod
    def _same(have: dict[str, Any] | None, rule: dict[str, Any]) -> bool:
        return have is not None and have["status"] != "rejected" and have["name"] == rule.get("name") \
            and have["description"] == rule.get("description") and have["body"] == (rule.get("body") or {})

    def _pipeline(self, project_id: int) -> dict[str, Any] | None:
        return next((p for p in self.pipelines.list(project_id) if p["status"] not in ("completed", "cancelled")), None)

    def check(self, project_id: int, data: bytes, *, remove_others: bool = False) -> dict[str, Any]:
        return self._plan(project_id, data, remove_others)["summary"]

    def load(self, project_id: int, data: bytes, *, user: Any, name: str = "", remove_others: bool = False) -> dict[str, Any]:
        if not set(user.roles) & LOADERS:
            raise PipelineError("Only administrators, business analysts, product owners, project managers or technical leads"
                                " can load requirements.")
        name = re.sub(r"[^\w .()-]+", "_", name)[:120] or "requirements.zip"
        with self.pipelines._lock:  # the pipeline must not start a stage between its restart and the new files
            plan = self._plan(project_id, data, remove_others)
            out = plan["summary"]
            if not out["ok"]:
                raise PipelineError("Nothing was loaded. " + "; ".join(out["problems"][:10]))
            pipe = out["pipeline"]
            if pipe:
                self.pipelines._restart(pipe["id"], "requirements", actor=user.username, reason=f"requirements loaded from {name}")
            now = datetime.now(timezone.utc)
            self._write(plan, f"before-load-{now.strftime('%Y%m%d-%H%M%S-%f')}", remove_others)
            for r in plan["rules"]:
                self.knowledge.upsert_rule(project_id, str(r["rule_key"]), r["name"], r["description"], body=r.get("body") or {},
                                           source=str(r.get("source") or name)[:300], created_by=user.username)
            loaded = {"requirements": True, "user_stories": bool(plan["stories"]), "test_cases": plan["covered"]}
            stamp = {"by": user.username, "at": now.isoformat(timespec="seconds"), "name": name}
            mark = {k: {**stamp, "sha": hashlib.sha256((plan["ws"] / ARTIFACTS[k]).read_bytes()).hexdigest()}
                    for k, on in loaded.items() if on}
            if pipe:
                self.pipelines.use_loaded(pipe["id"], mark)
            else:  # the next delivery of this project starts from these documents, once
                write_whole(plan["ws"] / FOLDER / "loaded.json", json.dumps(mark, indent=2))
        self.audit.record(actor=user.username, action="requirements.loaded", project_id=project_id,
                          target=f"pipeline:{pipe['id']}" if pipe else f"project:{project_id}",
                          details={"file": name, "sha256": plan["sha"], **out["counts"], "removed": out["removed"][:200]})
        if pipe:
            self.pipelines.advance(pipe["id"])
        return out

    @staticmethod
    def _write(plan: dict[str, Any], label: str, remove_others: bool) -> None:
        ws: Path = plan["ws"]
        folder = ws / FOLDER
        for kind in sorted(VERSIONED):
            keep_version(ws, kind, label)
        if folder.is_dir():
            shutil.copytree(folder, ws / HISTORY / f"requirements.{label}")
            if remove_others:
                shutil.rmtree(folder)
        targets = {ARTIFACTS["requirements"]: plan["text"]}
        if plan["stories"]:
            criteria.number(plan["stories"])
            targets[ARTIFACTS["user_stories"]] = json.dumps(plan["stories"], indent=2, ensure_ascii=False)
        if plan["cases"]:
            targets[ARTIFACTS["test_cases"]] = json.dumps(plan["cases"], indent=2, ensure_ascii=False)
        targets.update({f"{FOLDER}/{n}": t for n, t in plan["documents"].items()})
        before = {rel: (ws / rel).read_bytes() if (ws / rel).is_file() else None for rel in targets}
        try:
            for rel, text in targets.items():
                write_whole(ws / rel, text)
            if not plan["cases"]:  # they checked stories that are gone; the history has them
                (ws / ARTIFACTS["test_cases"]).unlink(missing_ok=True)
        except OSError:
            for rel, raw in before.items():
                if raw is None:
                    (ws / rel).unlink(missing_ok=True)
                else:
                    (ws / rel).write_bytes(raw)
            raise
        RequirementsPackages._clean_plan(ws, plan["gone"], label)

    @staticmethod
    def _clean_plan(ws: Path, gone: set[str], label: str) -> None:
        """Unfinished plan items made only for removed stories would be built although nobody asks for them any more."""
        path = ws / ARTIFACTS["dev_plan"]
        items = _load(path)
        rest = [i for i in items if i.get("status") == "done" or not i.get("stories") or not {str(x) for x in i["stories"]} <= gone]
        if len(rest) == len(items):
            return
        write_whole(ws / HISTORY / f"dev_plan.{label}.json", path.read_text(encoding="utf-8"))
        if rest:
            write_whole(path, json.dumps(rest, indent=2, ensure_ascii=False))
        else:
            path.unlink()
