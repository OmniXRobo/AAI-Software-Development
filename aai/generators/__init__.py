"""Generators: a complete application from an approved blueprint, without a language model.

Each back end has the same addresses, data and answers, so one user interface and one set of checks fit all of them.
``BACKENDS`` holds only what tests/test_generators.py has really run with all reference blueprints."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import ModuleType
from typing import Any

from .. import ui_kit
from ..engineering import blueprint, datamodel, screen_layout
from ..ui_kit import design
from . import aspnet, definition, efcore, extras, laravel, output, spring

VERSION = 3  # one more whenever a delivery that waits with findings gets better by writing its application again
HERE = Path(__file__).parent
BACKENDS: dict[str, ModuleType] = {"laravel": laravel, "spring": spring, "aspnet": aspnet}
FRONT_OWN = ("frontend/src/custom.tsx",)
PROJECT_OWN = (".gitignore",)  # a project can have one before
DATABASES = ("postgresql", "sqlite")  # on which the generated applications really run in the tests
MORE = {"aspnet": ("sqlserver",)}  # and with these back ends also


BOOKINGS = ("aspnet",)  # back ends that refuse overlapping bookings
WORK = ("aspnet",)  # back ends with settings, authentication codes, checks in other tables, steps that move the record above, and list reports
LIMITS = ("aspnet",)  # back ends that keep each person inside chosen records, such as branches or vehicle groups


class GeneratorError(Exception):
    """The application cannot be generated; the message says what to change."""


FRAME = {"PRAGMA foreign_keys=OFF", "BEGIN IMMEDIATE", "PRAGMA foreign_key_check", "COMMIT", "PRAGMA foreign_keys=ON"}  # around every change on SQLite; alone it changes nothing


def _script(statements: list[str]) -> str:
    return ";\n\n".join(statements) + ";\n\n"


def _only_here(bp: dict[str, Any]) -> list[str]:
    """Parts of the blueprint that only the newest generator can turn into a program."""
    found = {k for k in ("settings", "exports", "alerts", "dashboards", "report_filters", "settings_access", "manual", "compose", "desks", "map", "compare", "library") if bp.get(k)} | {k for k in ("defects", "assistant", "rights") if k in bp}
    found |= {f"entities.{n}.{k}" for n, x in bp.get("entities", {}).items() for k in ("number_by", "steps", "checks", "hours", "person_days", "replaced_in", "moves", "own_changes", "creates", "copies", "title_ar", "attachment_roles", "reach") if x.get(k)}
    found |= {f"entities.{n}.available" for n, x in bp.get("entities", {}).items() if "available" in x}
    found |= {f"reports.{r['key']}" for r in bp.get("reports", []) if r.get("chart") == "list" or any(r.get(k) for k in ("on", "by", "period")) or "every" in r or r["measure"] in ("days", "person_days")}
    found |= {f"fields.{n}.{f}" for n, fs in bp.get("fields", {}).items() for f, x in fs.items() if x.get("take") or x.get("numbered") or x.get("series") or x.get("choices", {}).get("offer_only") or x.get("compute", {}).get("op") == "minutes" or x.get("rollup", {}).get("fn") in ("min", "max")}
    found |= {f"business_rules.{k}" for k, r in bp.get("business_rules", {}).items() if any(s.startswith("settings.") for s in r.get("sources", {}).values())}
    found |= {f"notifications.{x['event']}" for x in bp.get("notifications", []) if x.get("people") or "{" in x["text"]}
    asked = {f"entities.{n}.filters": [c for cs in x.get("filters", {}).values() for c in cs] for n, x in bp.get("entities", {}).items()}
    asked |= {f"fields.{n}.{f}.choices": x.get("choices", {}).get("where", []) for n, fs in bp.get("fields", {}).items() for f, x in fs.items()}
    asked |= {f"reports.{r['key']}.where": r.get("where", []) for r in bp.get("reports", [])}
    return sorted(found | {at for at, cs in asked.items() if any("of" in c or "via" in c or "path" in c or "now" in c or "." in c.get("field", "") for c in cs)})


def _template(folder: str, values: dict[str, str]) -> dict[str, bytes]:
    out, base = {}, HERE / folder
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        name, data = path.relative_to(base).as_posix(), path.read_bytes()
        if b"{{" in data and path.suffix != ".ttf":
            text = data.decode("utf-8")
            for k, v in values.items():
                text = text.replace("{{" + k + "}}", v)
            data = text.encode()
        out[name.replace("env.example", ".env.example").replace("gitignore.txt", ".gitignore")] = data
    return out


def dialects(bp: dict[str, Any], stack: str) -> tuple[str, ...]:
    """PostgreSQL and SQLite are in every application; another database only when the technology asks for it."""
    asked = (bp.get("stack") or {}).get("database")
    if asked in (None, *DATABASES):
        return DATABASES
    if asked not in MORE.get(stack, ()):
        raise GeneratorError(f"There is no generator for {stack} with the database {asked}.")
    return (*DATABASES, asked)


def steps(bp: dict[str, Any], old: dict[str, Any] | None, before: list[dict[str, str]], wanted: tuple[str, ...] = DATABASES, system: dict[str, Any] | None = None) -> tuple[list[dict[str, str]], list[str]]:
    """Every step of the database from the first version on, and the data that the last step would delete. ``system`` holds the tables of the
    application itself as the generator of that time made them: a newer generator may give them more columns although the blueprint stayed."""
    new = definition.database(bp)
    if not old or not before:
        return [{d: _script(datamodel.create(new, d)) for d in wanted}], []
    if lacking := [d for d in wanted if any(d not in s for s in before)]:
        if len(before) > 1:
            raise GeneratorError(f"This application has {len(before)} database steps, and the earlier ones were not made for {', '.join(lacking)}. Generate it in a new project.")
        first = definition.database(old)
        before = [{**before[0], **{d: _script(datamodel.create(first, d)) for d in lacking}}]
    was = definition.database(old)
    was["entities"] |= {n: e for n, e in (system or {}).items() if n in was["entities"]}
    if was["entities"] == new["entities"]:
        return before, []
    plans = {d: datamodel.migration(was, new, d) for d in wanted}
    if blocked := plans["postgresql"]["blocked"]:
        raise GeneratorError("The database cannot follow this change by itself: " + " ".join(blocked))
    if not any(set(p["statements"]) - FRAME for p in plans.values()):
        return before, []
    return [*before, {d: _script(p["statements"]) for d, p in plans.items()}], plans["postgresql"]["loses"]


def look(bp: dict[str, Any]) -> dict[str, Any]:
    """The design system of the application: what the blueprint asks for, otherwise what fits its kind of business."""
    wish = bp.get("design", {})
    return design.system(bp["project"]["name"], wish.get("domain") or design.choose(design.describe(bp)), wish)


def generate(bp: dict[str, Any], stack: str, *, old: dict[str, Any] | None = None, before: list[dict[str, str]] | None = None,
             system: dict[str, Any] | None = None) -> dict[str, Any]:
    """All files of the application: ``files`` (path -> bytes), ``own`` (written once), ``steps`` and ``loses``."""
    if stack not in BACKENDS:
        raise GeneratorError(f"There is no generator for {stack}. There are: {', '.join(BACKENDS)}.")
    if wrong := blueprint.problems(bp):
        raise GeneratorError("The blueprint is not complete: " + " ".join(wrong[:5]))
    if stack not in BOOKINGS and (booked := [n for n, x in bp.get("entities", {}).items() if x.get("bookings")]):
        raise GeneratorError(f"The generator for {stack} cannot refuse overlapping bookings ({', '.join(booked)}). {', '.join(BOOKINGS)} can.")
    if stack not in LIMITS and bp.get("data_limits"):
        raise GeneratorError(f"The generator for {stack} cannot limit people to chosen records (data_limits). {', '.join(LIMITS)} can.")
    if stack not in WORK and (found := _only_here(bp)):
        raise GeneratorError(f"The generator for {stack} does not know {', '.join(found[:5])}. {', '.join(WORK)} does.")
    app = definition.define(bp)
    kinds = dialects(bp, stack)
    database, loses = steps(bp, old, before or [], kinds, system)
    slug = re.sub(r"[^a-z0-9]+", "_", bp["project"]["name"].lower()).strip("_")[:40]
    values = {"NAME": re.sub(r'[\r\n"\\$`<>&]', "", bp["project"]["name"]), "DATABASE": slug if slug[:1].isalpha() else f"app_{slug}".strip("_")}
    s = look(bp)
    values |= BACKENDS[stack].values(kinds[-1], tuple(bp.get("exports", []))) if stack == "aspnet" else {}
    values |= {"SCREENS": json.dumps(screen_layout.layout(app, bp), ensure_ascii=False, indent=2), "LOOK": json.dumps({"navigation": s["navigation"], "theme": s["theme"], "icon": s["icon"], "name_ar": app["name_ar"]}, ensure_ascii=False),
               "TONES": "\n".join(f"  ['{n}', /{rx.pattern}/]," for n, rx in design.TONES),
               "ICONS": "\n".join(f"  ['{n}', /{rx.pattern}/]," for n, rx in design.ICONS)}
    files = {f"backend/{n}": d for n, d in _template(stack, values).items() if "/Fonts/" not in n or "pdf" in bp.get("exports", [])}
    files |= {f"frontend/{n}": d for n, d in _template("react", values | {"PUBLIC": f"../backend/{BACKENDS[stack].PUBLIC}", "EMPTY": str(stack != "laravel").lower()}).items()}
    files |= {f"frontend/src/{n}": d for n, d in ui_kit.files(s, script=False).items()} | {"docs/DESIGN_SYSTEM.md": design.document(s).encode()}
    files |= {f"backend/{n}": t.encode() for n, t in BACKENDS[stack].files(bp, app, database).items()}
    if (bp.get("stack") or {}).get("orm") == "efcore":
        if "sqlserver" not in kinds:
            raise GeneratorError("The classes for Entity Framework Core are made for Microsoft SQL Server. Choose that database, or leave them out.")
        files |= {f"backend/{n}": t.encode() for n, t in efcore.files(definition.database(bp)["entities"], len(database), values["DATABASE"]).items()}
    files |= {n: t.encode() for n, t in extras.files(bp, app, stack, values["DATABASE"]).items()}
    return {"files": files, "own": (*BACKENDS[stack].OWN, *FRONT_OWN, *PROJECT_OWN), "steps": database, "loses": loses, "definition": app}


def into(root: Path, bp: dict[str, Any], stack: str, *, preview: bool = False, accept_loss: bool = False, change_stack: bool = False) -> dict[str, Any]:
    """Generate the application in a project folder, or say what would change. With another technology than before, the generated files of the
    first one are removed, its changed files stay, and the steps of the database go on: they are the same for every back end."""
    was, old = output.record(root), output.last_blueprint(root)
    other = bool(was) and was.get("stack") != stack
    if other and not (preview or change_stack):
        raise GeneratorError(f"This project holds an application for {was.get('stack')}. Changing the technology replaces its server part: confirm it first.")
    made = generate(bp, stack, old=old if was else None, before=(was or {}).get("steps"), system=(was or {}).get("system"))
    if preview:
        return {"files": output.plan(root, made["files"], made["own"]), "loses": made["loses"], "stack_changed": other, "from_stack": (was or {}).get("stack")}
    if made["loses"] and not accept_loss:
        raise GeneratorError("This change deletes data: " + "; ".join(made["loses"]) + ". Confirm it first.")
    facts = {"generator": VERSION, "stack": stack, "blueprint": blueprint.digest(bp), "steps": made["steps"],
             "system": {n: e for n, e in definition.database(bp)["entities"].items() if n.startswith("sys_")}}
    return {"files": output.write(root, made["files"], made["own"], facts, bp), "loses": made["loses"], "stack_changed": other}
