"""The data model of an application: checks, documents, and database scripts. No language model is involved.

A model version keeps this in its body::

    {"entities": {"booking": {"description": "...", "fields": {
        "bus": {"type": "reference", "to": "bus", "required": true, "on_delete": "restrict"},
        "seats": {"type": "integer", "min": 1, "max": 60, "required": true, "description": "..."},
        "state": {"type": "text", "length": 20, "values": ["draft", "approved"], "default": "draft"}},
      "unique": [["bus", "starts_at"]], "indexes": [["starts_at"]],
      "access": {"create": ["employee"], "read": ["*"], "update": ["operations"], "delete": []}}}}

Every entity also gets the primary key ``id``. ``"was": "old_name"`` on a field or an entity says that it was renamed."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from decimal import Decimal
from typing import Any

from . import rule_runtime as rt

TYPES = ("integer", "decimal", "text", "boolean", "date", "datetime", "reference")
DIALECTS = {"sqlite": "SQLite", "postgresql": "PostgreSQL", "mysql": "MySQL", "sqlserver": "SQL Server", "oracle": "Oracle",
            "db2": "Db2"}
# Dialects whose scripts the test suite runs on a real server (tests/test_datamodel.py). For the others nothing is claimed.
EXECUTED = ("sqlite", "postgresql", "mysql")
OPERATIONS = ("create", "read", "update", "delete")
NAME = re.compile(r"[a-z][a-z0-9_]{0,29}")
RESERVED = frozenset("""access add all alter and any as asc audit authorization backup begin between by cascade case cast check cluster
 column comment commit condition connect constraint create cross current cursor database date day dec decimal declare default delete
 desc describe distinct double drop each else end escape except exec execute exists exit explain external false fetch file float for
 foreign from full function grant group groups having hour identified identity if immediate in increment index initial inner insert
 int integer intersect interval into is join key keys kill leading left level like limit lines lock long loop match maxextents merge
 minus minute mode modify month natural new no noaudit not nowait null number numeric of off offline offset old on online only open
 option or order outer over package partition percent plan position prior privileges procedure public range rank raw read real
 references release rename repeat replace require resource restrict return revoke right rollback row rowid rownum rows schema second
 select session set share signal size smallint some start statistics successful synonym sysdate system table then time timestamp to
 top trailing transaction trigger true truncate uid union unique until update usage use user using validate value values varchar
 varchar2 varying view when whenever where while window with work write year""".split())
FIELD_PARTS = {"type", "required", "description", "was", "length", "min", "max", "precision", "scale", "values", "default", "unique", "to",
               "on_delete", "personal", "source"}
KIND = {"integer": "number", "decimal": "number", "text": "text", "boolean": "boolean", "date": "date", "datetime": "datetime"}


# --- check ------------------------------------------------------------------------------------------------------------------
def problems(model: Any) -> list[str]:
    """What is wrong, with the place. Empty: documents and scripts can be made."""
    entities = model.get("entities") if isinstance(model, dict) else None
    if not isinstance(entities, dict) or not entities:
        return ["entities: name at least one entity."]
    if len(entities) > 300:
        return ["entities: at most 300 in one model."]
    out: list[str] = []
    for name, e in entities.items():
        out += _name_problem(name, "entity", str(name))
        if not isinstance(e, dict) or not isinstance(e.get("fields"), dict) or not e["fields"]:
            out.append(f"{name}: needs at least one field.")
            continue
        out += [f"{name}: unknown part {k}" for k in sorted(set(map(str, e)) - {"description", "fields", "unique", "indexes", "access", "was"})]
        if len(e["fields"]) > 200:
            out.append(f"{name}: more than 200 fields; divide the entity.")
        for field, s in e["fields"].items():
            out += _field_problems(f"{name}.{field}", field, s, entities)
        for part in ("unique", "indexes"):
            groups = e.get(part, [])
            if not isinstance(groups, list) or not all(isinstance(g, list) and g and len(set(map(str, g))) == len(g) for g in groups):
                out.append(f"{name}.{part}: must be a list of lists of fields.")
                continue
            for f in {f for g in groups for f in g}:
                if f not in e["fields"]:
                    out.append(f"{name}.{part}: {f!r} is not a field of {name}.")
        out += [f"{name}.{f}: a long text cannot be unique or indexed; give it a length of at most 255."
                for f in sorted(_keyed(e)) if isinstance(e["fields"].get(f), dict) and e["fields"][f].get("type") == "text"
                and (e["fields"][f].get("length") or 9999) > 255]
        access = e.get("access", {})
        if not isinstance(access, dict) or set(access) - set(OPERATIONS) or not all(
                isinstance(r, list) and all(isinstance(x, str) and x for x in r) for r in access.values()):
            out.append(f"{name}.access: give lists of roles for {', '.join(OPERATIONS)}.")
    return out


def _name_problem(name: Any, what: str, where: str) -> list[str]:
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return [f"{where}: the name of a {'field' if what == 'field' else 'table'} has small letters, digits and _, at most 30."]
    return [f"{where}: {name!r} is a reserved word in databases; use for example {name}_{'value' if what == 'field' else 'record'}."
            ] if name in RESERVED else []


def _field_problems(at: str, name: Any, s: Any, entities: dict) -> list[str]:
    out = _name_problem(name, "field", at)
    if name == "id":
        out.append(f"{at}: every entity gets id by itself.")
    if not isinstance(s, dict) or s.get("type") not in TYPES:
        return [*out, f"{at}: the type must be one of {', '.join(TYPES)}."]
    kind = s["type"]
    out += [f"{at}: unknown part {k}" for k in sorted(set(map(str, s)) - FIELD_PARTS)]
    out += [f"{at}.{k}: must be true or false." for k in ("required", "unique", "personal") if not isinstance(s.get(k, False), bool)]
    limits = {"length": ("text", 1, 2000), "precision": ("decimal", 1, 31), "scale": ("decimal", 0, 12)}
    for part, (owner, low, high) in limits.items():
        if part in s and (kind != owner or not isinstance(s[part], int) or isinstance(s[part], bool) or not low <= s[part] <= high):
            out.append(f"{at}.{part}: a whole number from {low} to {high}, only for {owner}.")
    if out:
        return out
    if kind == "decimal" and s.get("scale", 2) > s.get("precision", 18):
        out.append(f"{at}: more decimal places than digits.")
    for part in ("min", "max"):
        if part in s:
            out += [f"{at}.{part}: only for numbers, dates and times."] if kind not in (
                "integer", "decimal", "date", "datetime") else _bad_value(kind, s[part], f"{at}.{part}")
    if not out and "min" in s and "max" in s and rt.order(KIND[kind], *(rt.canonical(KIND[kind], s[p]) for p in ("min", "max"))) > 0:
        out.append(f"{at}: min is larger than max.")
    if "values" in s:
        if kind not in ("text", "integer") or not isinstance(s["values"], list) or not s["values"]:
            out.append(f"{at}.values: a list, only for text and integer.")
        else:
            out += [p for v in s["values"] for p in _bad_value(kind, v, f"{at}.values")]
            if kind == "text" and "length" not in s:
                out.append(f"{at}: a field with fixed values needs a length.")
            elif kind == "text" and not out and max(map(len, s["values"])) > s["length"]:
                out.append(f"{at}.values: a value is longer than {s['length']}.")
    if s.get("default") is not None and not (kind == "datetime" and s["default"] == "now"):
        if kind == "reference" or (kind == "text" and "length" not in s):
            out.append(f"{at}.default: not possible here.")
        else:
            out += _bad_value(kind, s["default"], f"{at}.default")
            if not out and "values" in s and s["default"] not in s["values"]:
                out.append(f"{at}.default: not one of the values.")
    if kind == "reference":
        if s.get("to") not in entities:
            out.append(f"{at}.to: {s.get('to')!r} is not an entity.")
        if s.get("on_delete", "restrict") not in ("restrict", "cascade", "set_null"):
            out.append(f"{at}.on_delete: must be restrict, cascade or set_null.")
        elif s.get("on_delete") == "set_null" and s.get("required"):
            out.append(f"{at}: a required reference cannot be emptied (on_delete set_null).")
    elif "to" in s or "on_delete" in s:
        out.append(f"{at}: only a reference points to an entity.")
    return out


def _bad_value(kind: str, value: Any, at: str) -> list[str]:
    try:
        text = rt.canonical(KIND.get(kind, "text"), value)
    except ValueError:
        text = None
    if text is None or (kind == "integer" and "." in text) or not text.isprintable():
        return [f"{at}: {value!r} is not a valid {kind}."]
    return []


def _keyed(e: dict) -> set[str]:
    groups = [g for part in ("unique", "indexes") for g in e.get(part) or [] if isinstance(g, list)]
    return {str(f) for g in groups for f in g} | {n for n, s in e["fields"].items() if isinstance(s, dict) and s.get("unique") is True}


def advice(model: dict) -> list[dict[str, str]]:
    """Things that work but are often a mistake. A person decides."""
    out = []
    entities = model["entities"]
    linked = {n for n, e in entities.items() for s in e["fields"].values() if s["type"] == "reference"} | {
        s["to"] for e in entities.values() for s in e["fields"].values() if s["type"] == "reference"}

    def say(where: str, text: str) -> None:
        out.append({"where": where, "advice": text})

    for name, e in entities.items():
        if name not in linked and len(entities) > 1:
            say(name, "No relationship to any other entity.")
        if not e.get("unique") and not any(s.get("unique") for s in e["fields"].values()):
            say(name, "Nothing but id is unique, so the same record can be entered twice.")
        if not any((e.get("access") or {}).values()):
            say(name, "No role may use it yet.")
        if not e.get("description"):
            say(name, "No description.")
        numbered: dict[str, int] = {}
        for f, s in e["fields"].items():
            if s.get("personal") and "*" in (e.get("access") or {}).get("read", []):
                say(f"{name}.{f}", "Personal data that every role may read.")
            if s["type"] == "text" and re.search(r"(^|_)(is|has)_|(^|_)(date|amount|price|cost|count)$", f):
                say(f"{name}.{f}", "Looks like a date, number or yes/no, but is a text.")
            if s["type"] in ("text", "decimal") and s.get("required") and s.get("default") is None and s["type"] == "text" and not s.get("length"):
                say(f"{name}.{f}", "A required text without a length limit.")
            if m := re.fullmatch(r"(.+?)_?[0-9]+", f):
                numbered[m[1]] = numbered.get(m[1], 0) + 1
            for other, link in ((o, r) for r, t in e["fields"].items() if t["type"] == "reference" for o in [t["to"]]):
                rest = f.removeprefix(f"{link}_") if f.startswith(f"{link}_") else f.removeprefix(f"{other}_") if f.startswith(f"{other}_") else ""
                if rest and f != link and rest in entities[other]["fields"]:
                    say(f"{name}.{f}", f"Repeats {other}.{rest}, which is already reachable through {link}. Two copies can differ.")
        for base, n in numbered.items():
            if n > 1:
                say(f"{name}.{base}", f"{n} numbered fields: a table of its own holds any number of them.")
    return out


# --- documents ---------------------------------------------------------------------------------------------------------------
def dictionary(model: dict) -> list[dict[str, Any]]:
    out = []
    for name, e in model["entities"].items():
        out.append({"entity": name, "field": "id", "type": "id", "required": True, "rules": "primary key, given by the database", "description": ""})
        for f, s in e["fields"].items():
            size = f"({s['length']})" if s.get("length") else f"({s.get('precision', 18)},{s.get('scale', 2)})" if s["type"] == "decimal" else ""
            out.append({"entity": name, "field": f, "type": f"-> {s['to']}" if s["type"] == "reference" else s["type"] + size,
                        "required": bool(s.get("required")), "rules": "; ".join(_rules(e, f, s)), "personal": bool(s.get("personal")),
                        "source": s.get("source", ""), "description": s.get("description", "")})
    return out


def _rules(e: dict, f: str, s: dict) -> list[str]:
    out = [f"{word} {s[k]}" for k, word in (("min", "at least"), ("max", "at most"), ("default", "default")) if s.get(k) is not None]
    if s.get("values"):
        out.append("one of " + ", ".join(map(str, s["values"])))
    if s.get("unique"):
        out.append("unique")
    out += ["unique together: " + ", ".join(g) for g in e.get("unique", []) if f in g]
    if s["type"] == "reference":
        out.append({"restrict": "the target cannot be deleted while it is used", "cascade": "deleted with its target",
                    "set_null": "emptied when its target is deleted"}[s.get("on_delete", "restrict")])
    return out


def validation_matrix(model: dict) -> list[dict[str, str]]:
    """Every check of every field, with an example that must be refused."""
    out = []
    for name, e in model["entities"].items():
        for f, s in e["fields"].items():
            def add(check: str, refuse: str) -> None:
                out.append({"entity": name, "field": f, "check": check, "refuse": refuse})
            if s.get("required"):
                add("required", "(empty)")
            if s.get("length"):
                add(f"at most {s['length']} characters", f"{s['length'] + 1} characters")
            if s["type"] in KIND and s["type"] != "text":
                add(f"is a {s['type']}", "abc")
            for part, by, word in (("min", -1, "at least"), ("max", 1, "at most")):
                if part in s:
                    value = rt.canonical(KIND[s["type"]], s[part])
                    step = rt.plain(Decimal(value) + by * Decimal(1).scaleb(-s.get("scale", 2) if s["type"] == "decimal" else 0)
                                    ) if KIND[s["type"]] == "number" else rt.shift(s["type"], value, "1", str(by))
                    add(f"{word} {value}", step or "")
            if s.get("values"):
                add("one of " + ", ".join(map(str, s["values"])), "another value")
            if s["type"] == "reference":
                add(f"exists in {s['to']}", "a number that does not exist")
            if s.get("unique"):
                add("unique", "a value that is used already")
        out += [{"entity": name, "field": ", ".join(g), "check": "unique together", "refuse": "the same values again"} for g in e.get("unique", [])]
    return out


def access_matrix(model: dict) -> dict[str, Any]:
    """Role -> entity -> letters of C R U D."""
    roles = sorted({r for e in model["entities"].values() for rs in (e.get("access") or {}).values() for r in rs if r != "*"})
    rows = {}
    for role in roles or ["*"]:
        rows[role] = {n: "".join(o[0].upper() for o in OPERATIONS if {role, "*"} & set((e.get("access") or {}).get(o, [])))
                      for n, e in model["entities"].items()}
    return {"roles": roles, "entities": list(model["entities"]), "rows": rows}


def diagram(model: dict) -> str:
    """The entity relationship diagram as Mermaid text."""
    lines = ["erDiagram"]
    for name, e in model["entities"].items():
        lines += [f"    {name} {{", "        id id PK"]
        for f, s in e["fields"].items():
            keys = [k for k, on in (("FK", s["type"] == "reference"), ("UK", s.get("unique"))) if on]
            lines.append(f"        {s['type']} {f}{' ' + ', '.join(keys) if keys else ''}")
        lines.append("    }")
    for name, e in model["entities"].items():
        lines += [f"    {s['to']} {'||' if s.get('required') else '|o'}--{'o|' if s.get('unique') else 'o{'} {name} : {f}"
                  for f, s in e["fields"].items() if s["type"] == "reference"]
    return "\n".join(lines) + "\n"


# --- database scripts --------------------------------------------------------------------------------------------------------
def _named(prefix: str, *parts: str) -> str:
    """A constraint name of at most 30 characters that is the same each time."""
    full = "_".join((prefix, *parts))
    return full if len(full) <= 30 else f"{full[:21]}_{hashlib.sha256(full.encode()).hexdigest()[:8]}"


def _column_type(s: dict, d: str) -> str:
    kind = s["type"]
    big = {"sqlite": "INTEGER", "oracle": "NUMBER(19)"}.get(d, "BIGINT")
    if kind in ("integer", "reference"):
        return big
    if kind == "decimal":
        size = f"({s.get('precision', 18)},{s.get('scale', 2)})"
        return "NUMERIC" if d == "sqlite" else ("NUMBER" if d == "oracle" else "DECIMAL") + size
    if kind == "text" and s.get("length"):
        n = s["length"]
        return {"sqlite": "TEXT", "sqlserver": f"NVARCHAR({n})", "oracle": f"VARCHAR2({n} CHAR)", "db2": f"VARCHAR({n} CODEUNITS32)"
                }.get(d, f"VARCHAR({n})")
    return {"text": {"sqlserver": "NVARCHAR(MAX)", "mysql": "LONGTEXT", "oracle": "CLOB", "db2": "CLOB(16M)"}.get(d, "TEXT"),
            "boolean": {"sqlite": "INTEGER", "sqlserver": "BIT", "oracle": "NUMBER(1)"}.get(d, "BOOLEAN"),
            "date": {"sqlite": "TEXT"}.get(d, "DATE"),
            "datetime": {"sqlite": "TEXT", "sqlserver": "DATETIME2(0)", "mysql": "DATETIME", "postgresql": "TIMESTAMP(0)",
                         "oracle": "TIMESTAMP(0)", "db2": "TIMESTAMP(0)"}[d]}[kind]


def _literal(kind: str, value: Any, d: str) -> str:
    if kind == "datetime" and value == "now":
        return {"mysql": "CURRENT_TIMESTAMP", "postgresql": "CURRENT_TIMESTAMP(0)"}.get(d, "CURRENT_TIMESTAMP")
    text = rt.canonical(KIND[kind], value) or ""
    if kind in ("integer", "decimal"):
        return text
    if kind == "boolean":
        return {"true": "1", "false": "0"}[text] if d in ("sqlite", "sqlserver", "oracle") else text.upper()
    if kind in ("date", "datetime"):
        text = text.replace("T", " ")
        word = {"date": "DATE ", "datetime": "TIMESTAMP "}[kind] if d in ("postgresql", "oracle") else ""
        return f"{word}'{text}'"
    text = text.replace("'", "''")
    return ("N'" if d == "sqlserver" else "'") + (text.replace("\\", "\\\\") if d == "mysql" else text) + "'"


def _check(f: str, s: dict, d: str) -> str:
    parts = [f"{f} {sign} {_literal(s['type'], s[k], d)}" for k, sign in (("min", ">="), ("max", "<=")) if k in s]
    if s.get("values"):
        parts.append(f"{f} IN ({', '.join(_literal(s['type'], v, d) for v in s['values'])})")
    if s["type"] == "boolean" and d in ("sqlite", "oracle"):
        parts.append(f"{f} IN (0, 1)")
    if d == "sqlite":  # SQLite does not check types and lengths by itself
        if s.get("length"):
            parts.append(f"length({f}) <= {s['length']}")
        if s["type"] in ("integer", "decimal"):
            parts.append(f"typeof({f}) IN ('integer'{', ' + repr('real') if s['type'] == 'decimal' else ''})")
        if s["type"] in ("date", "datetime"):
            form = "%Y-%m-%d" + (" %H:%M:%S" if s["type"] == "datetime" else "")
            parts.append(f"strftime('{form}', {f}) IS {f}")
        return f"{f} IS NULL OR ({' AND '.join(parts)})" if parts else ""
    return " AND ".join(parts)


def _column(entity: str, f: str, s: dict, d: str) -> str:
    default = ""
    if s.get("default") is not None:
        name = f" CONSTRAINT {_named('df', entity, f)}" if d == "sqlserver" else ""
        default = f"{name} DEFAULT {_literal(s['type'], s['default'], d)}"
    return f"{f} {_column_type(s, d)}{default}{' NOT NULL' if s.get('required') else ''}"


def _uniques(entity: str, e: dict) -> dict[str, list[str]]:
    groups = [[f] for f, s in e["fields"].items() if s.get("unique")] + [list(g) for g in e.get("unique", [])]
    return {_named("uq", entity, *g): g for g in groups}


def _indexes(entity: str, e: dict) -> dict[str, list[str]]:
    """The asked indexes and one for each reference, unless a unique group or index already starts with it."""
    groups = [list(g) for g in e.get("indexes", [])]
    starts = {tuple(g)[:1] for g in [*groups, *_uniques(entity, e).values()]}
    groups += [[f] for f, s in e["fields"].items() if s["type"] == "reference" and (f,) not in starts]
    return {_named("ix", entity, *g): g for g in groups}


def _unique_sql(entity: str, e: dict, name: str, group: list[str], d: str) -> str:
    if d == "sqlserver":  # there an empty value is otherwise unique too
        empty = [f for f in group if not e["fields"][f].get("required")]
        only = f" WHERE {' AND '.join(f'{f} IS NOT NULL' for f in empty)}" if empty else ""
        return f"CREATE UNIQUE INDEX {name} ON {entity} ({', '.join(group)}){only}"
    end = " EXCLUDE NULL KEYS" if d == "db2" else ""
    return f"CREATE UNIQUE INDEX {name} ON {entity} ({', '.join(group)}){end}"


def _foreign(entity: str, f: str, s: dict, d: str) -> str:
    action = {"cascade": " ON DELETE CASCADE", "set_null": " ON DELETE SET NULL"}.get(s.get("on_delete", "restrict"), "")
    return f"CONSTRAINT {_named('fk', entity, f)} FOREIGN KEY ({f}) REFERENCES {s['to']} (id){action}"


def _table(entity: str, e: dict, d: str, *, name: str = "") -> str:
    key = {"sqlite": "id INTEGER PRIMARY KEY AUTOINCREMENT", "sqlserver": "id BIGINT IDENTITY(1,1) NOT NULL PRIMARY KEY",
           "mysql": "id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY", "oracle": "id NUMBER(19) GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY",
           "db2": "id BIGINT GENERATED BY DEFAULT AS IDENTITY NOT NULL PRIMARY KEY",
           "postgresql": "id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY"}[d]
    lines = [key, *(_column(entity, f, s, d) for f, s in e["fields"].items())]
    lines += [f"CONSTRAINT {_named('ck', entity, f)} CHECK ({c})" for f, s in e["fields"].items() if (c := _check(f, s, d))]
    if d == "sqlite":  # cannot add them later
        lines += [_foreign(entity, f, s, d) for f, s in e["fields"].items() if s["type"] == "reference"]
    end = " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4" if d == "mysql" else ""
    return f"CREATE TABLE {name or entity} (\n    " + ",\n    ".join(lines) + f"\n){end}"


def _keys_sql(entity: str, e: dict, d: str, only: set[str] | None = None) -> list[str]:
    """Unique groups and indexes; ``only``: those that contain one of these fields."""
    def wanted(group: list[str]) -> bool:
        return only is None or bool(only & set(group))
    return ([_unique_sql(entity, e, n, g, d) for n, g in _uniques(entity, e).items() if wanted(g)]
            + [f"CREATE INDEX {n} ON {entity} ({', '.join(g)})" for n, g in _indexes(entity, e).items() if wanted(g)])


def _add_foreign(entity: str, e: dict, d: str, only: set[str] | None = None) -> list[str]:
    return [f"ALTER TABLE {entity} ADD {_foreign(entity, f, s, d)}" for f, s in e["fields"].items()
            if s["type"] == "reference" and (only is None or f in only)]


def _drop_foreign(entity: str, f: str, d: str) -> str:
    return f"ALTER TABLE {entity} DROP {'FOREIGN KEY' if d == 'mysql' else 'CONSTRAINT'} {_named('fk', entity, f)}"


def _drop_index(entity: str, name: str, d: str) -> str:
    return f"DROP INDEX {name}" + (f" ON {entity}" if d in ("mysql", "sqlserver") else "")


def create(model: dict, dialect: str) -> list[str]:
    """The statements that make an empty database for this model."""
    entities = model["entities"]
    out = [_table(n, e, dialect) for n, e in entities.items()]
    out += [x for n, e in entities.items() for x in _keys_sql(n, e, dialect)]
    if dialect != "sqlite":
        out += [x for n, e in entities.items() for x in _add_foreign(n, e, dialect)]
    return out


def drop(model: dict, dialect: str) -> list[str]:
    """The statements that remove everything ``create`` made, with all data."""
    entities = model["entities"]
    out = [] if dialect == "sqlite" else [_drop_foreign(n, f, dialect) for n, e in entities.items() for f, s in e["fields"].items()
                                          if s["type"] == "reference"]
    return (["PRAGMA foreign_keys=OFF"] if dialect == "sqlite" else out) + [f"DROP TABLE {n}" for n in reversed(entities)] + (
        ["PRAGMA foreign_keys=ON"] if dialect == "sqlite" else [])


# --- migration --------------------------------------------------------------------------------------------------------------
WIDER = {("integer", "decimal"), ("date", "datetime"), ("integer", "text"), ("decimal", "text")}


def migration(old: dict, new: dict, dialect: str) -> dict[str, Any]:
    """From one approved model to the next: ``checks`` (each must count 0 before the start), ``statements``, ``loses`` (data that
    is gone afterwards) and ``blocked`` (changes AAI does not make by itself; then there are no statements)."""
    before, after = old["entities"], new["entities"]
    source = {n: (e.get("was") if e.get("was") in before and e.get("was") not in after else n if n in before else None)
              for n, e in after.items()}
    plan: dict[str, Any] = {"checks": [], "statements": [], "loses": [], "blocked": []}
    gone = [n for n in before if n not in source.values()]
    plan["loses"] += [f"Table {n} with all its records" for n in gone]
    todo = []
    for name, e in after.items():
        if source[name] is None:
            continue
        o = before[source[name]]
        origin = {f: (s.get("was") if s.get("was") in o["fields"] and s.get("was") not in e["fields"] else f if f in o["fields"] else None)
                  for f, s in e["fields"].items()}
        removed = [f for f in o["fields"] if f not in origin.values()]
        changed = {f for f, was in origin.items() if was and _comparable(o["fields"][was], source) != _comparable(e["fields"][f], {})}
        _judge(plan, source[name], name, o, e, origin, removed, changed, dialect, source)
        keys = (_groups(source[name], o), _groups(name, e))
        todo.append((name, source[name], o, e, origin, removed, changed, keys[0] != keys[1]))
    if plan["blocked"]:
        return plan
    out = plan["statements"]
    fresh = {n: after[n] for n, s in source.items() if s is None}
    if dialect == "sqlite":
        _migrate_sqlite(out, todo, fresh, gone)
    else:
        _migrate_server(out, before, todo, fresh, gone, dialect)
    return plan


def _comparable(s: dict, renamed: dict[str, str | None]) -> dict:
    """A field without what the database does not store."""
    out = {k: v for k, v in s.items() if k not in ("description", "source", "personal", "was", "unique") and v is not None and v is not False}
    if s["type"] == "reference":
        out["to"] = next((n for n, o in renamed.items() if o == s["to"]), s["to"])
        out.setdefault("on_delete", "restrict")
    if s["type"] == "decimal":
        out |= {"precision": s.get("precision", 18), "scale": s.get("scale", 2)}
    return out


def _groups(name: str, e: dict) -> tuple:
    return sorted(map(tuple, _uniques(name, e).values())), sorted(map(tuple, _indexes(name, e).values()))


def _judge(plan: dict, table: str, name: str, o: dict, e: dict, origin: dict, removed: list[str], changed: set[str], d: str,
           tables: dict[str, str | None]) -> None:
    plan["loses"] += [f"Field {table}.{f}" for f in removed]

    def check(why: str, where: str) -> None:
        plan["checks"].append({"why": why, "sql": f"SELECT COUNT(*) FROM {table} WHERE {where}"})

    size = "LEN" if d == "sqlserver" else "CHAR_LENGTH" if d in ("mysql", "postgresql") else "LENGTH"
    for f, s in e["fields"].items():
        was = origin[f]
        if was is None:
            if s.get("required") and s.get("default") is None:
                plan["blocked"].append(f"{name}.{f} is new and required. Give it a default, or make it optional, fill it, and require it"
                                       " in the next version.")
            continue
        if f not in changed:
            continue
        b = o["fields"][was]
        if s["type"] != b["type"] and (b["type"], s["type"]) not in WIDER:
            plan["blocked"].append(f"{name}.{f} changes from {b['type']} to {s['type']}. Add a new field, move the values with a program that"
                                   " you test, and remove the old one later.")
            continue
        if s["type"] == "reference" and tables[s["to"]] != b["to"]:
            plan["blocked"].append(f"{name}.{f} points to another table now. Add a new field and move the values.")
        if s.get("required") and not b.get("required"):
            check(f"{name}.{f} becomes required, but is empty in some records", f"{was} IS NULL")
        if s["type"] == "text" and s.get("length") and s["length"] < (b.get("length") or 10**9) and b["type"] == "text":
            check(f"{name}.{f} becomes shorter than some values", f"{size}({was}) > {s['length']}")
        if s["type"] == "decimal" and b["type"] == "decimal" and (s.get("scale", 2) < b.get("scale", 2)):
            plan["loses"].append(f"Decimal places of {name}.{f} after the {s.get('scale', 2)}th")
        if s["type"] == b["type"] and s["type"] in KIND:
            limits = {k: s[k] for k in ("min", "max", "values") if k in s and s[k] != b.get(k)}
            condition = _check(was, {"type": s["type"], **limits}, "postgresql" if d == "sqlite" else d) if limits and s["type"] != "boolean" else ""
            if condition:
                check(f"{name}.{f} has values outside the new limits", f"{was} IS NOT NULL AND NOT ({_plain_dates(condition, d)})")
    known = {tuple(origin.get(f) or "" for f in g) for g in _uniques(name, e).values()}
    for group in known - set(map(tuple, _uniques(table, o).values())):
        if all(group):
            cols = ", ".join(group)
            filled = " AND ".join(f"{c} IS NOT NULL" for c in group)
            plan["checks"].append({"why": f"{name}: {cols} must be unique, but some records are the same", "sql":
                                   f"SELECT COUNT(*) FROM (SELECT {cols} FROM {table} WHERE {filled} GROUP BY {cols} HAVING COUNT(*) > 1) x"})


def _plain_dates(condition: str, d: str) -> str:
    return re.sub(r"\b(DATE|TIMESTAMP) '", "'", condition) if d == "sqlite" else condition


def _migrate_sqlite(out: list[str], todo: list, fresh: dict, gone: list[str]) -> None:
    """SQLite cannot change a column: the table is made again and its records are copied (the way sqlite.org describes)."""
    out += ["PRAGMA foreign_keys=OFF", "BEGIN IMMEDIATE"]
    out += [_table(n, e, "sqlite") for n, e in fresh.items()]
    keys = [x for n, e in fresh.items() for x in _keys_sql(n, e, "sqlite")]
    renamed = {old for new, old, *_ in todo if new != old}
    for name, was, _o, e, origin, removed, changed, other_keys in todo:
        points = any(s["type"] == "reference" and (s["to"] in {n for n, w, *_ in todo if n != w}) for s in e["fields"].values())
        if not (changed or removed or other_keys or points or name != was or was in renamed or set(origin.values()) != set(origin)):
            continue
        pairs = [("id", "id"), *((f, w) for f, w in origin.items() if w)]
        cast = {f: f"CAST({w} AS TEXT)" if e["fields"][f]["type"] == "text" and _o["fields"][w]["type"] != "text" else
                f"{w} || ' 00:00:00'" if (e["fields"][f]["type"], _o["fields"][w]["type"]) == ("datetime", "date") else w
                for f, w in pairs if f != "id"}
        out += [_table(name, e, "sqlite", name=f"aai_new_{name}"),
                f"INSERT INTO aai_new_{name} ({', '.join(p[0] for p in pairs)}) SELECT {', '.join(cast.get(p[0], 'id') for p in pairs)} FROM {was}",
                f"DROP TABLE {was}", f"ALTER TABLE aai_new_{name} RENAME TO {name}"]
        keys += _keys_sql(name, e, "sqlite")
    out += [f"DROP TABLE {n}" for n in gone]
    out += [*keys, "PRAGMA foreign_key_check", "COMMIT", "PRAGMA foreign_keys=ON"]


def _migrate_server(out: list[str], before: dict, todo: list, fresh: dict, gone: list[str], d: str) -> None:
    out += [_table(n, e, d) for n, e in fresh.items()]
    later = [x for n, e in fresh.items() for x in [*_keys_sql(n, e, d), *_add_foreign(n, e, d)]]
    for n in gone:
        out += [_drop_foreign(n, f, d) for f, s in before[n]["fields"].items() if s["type"] == "reference"]
    for name, was, o, e, origin, removed, changed, _keys in todo:
        moved = name != was
        touched = {w for f, w in origin.items() if w and (f in changed or f != w)} | set(removed)
        new_touched = changed | {f for f, w in origin.items() if w != f}
        # Whatever contains a changed field is removed first and made again at the end.
        for f, s in o["fields"].items():
            if s["type"] == "reference" and (moved or f in touched):
                out.append(_drop_foreign(was, f, d))
        old_groups, new_groups = {**_uniques(was, o), **_indexes(was, o)}, {**_uniques(name, e), **_indexes(name, e)}
        stay = set() if moved else {n for n, g in old_groups.items() if new_groups.get(n) == g and not set(g) & touched
                                    and (n in _uniques(was, o)) == (n in _uniques(name, e))}
        # MySQL needs an index for each reference that stays, so new ones are made before old ones go.
        made = [x for x in _keys_sql(name, e, d) if x.split(" INDEX ")[1].split(" ")[0] not in stay]
        drops = [_drop_index(was, n, d) for n in old_groups if n not in stay]
        if d == "mysql" and drops:
            for f, s in o["fields"].items():
                if s["type"] == "reference" and not (moved or f in touched):
                    out.append(_drop_foreign(was, f, d))
                    new_touched = new_touched | {f}
        out += drops
        for f, s in o["fields"].items():
            if _check(f, s, d) and (moved or f in touched):
                out.append(f"ALTER TABLE {was} DROP {'CHECK' if d == 'mysql' else 'CONSTRAINT'} {_named('ck', was, f)}")
            if d == "sqlserver" and s.get("default") is not None and (moved or f in touched):
                out.append(f"ALTER TABLE {was} DROP CONSTRAINT {_named('df', was, f)}")
        if moved:
            out.append(f"EXEC sp_rename '{was}', '{name}'" if d == "sqlserver" else f"RENAME TABLE {was} TO {name}" if d in ("mysql", "db2")
                       else f"ALTER TABLE {was} RENAME TO {name}")
        out += [f"EXEC sp_rename '{name}.{w}', '{f}', 'COLUMN'" if d == "sqlserver" else f"ALTER TABLE {name} RENAME COLUMN {w} TO {f}"
                for f, w in origin.items() if w and w != f]
        add = "ADD" if d in ("sqlserver", "oracle") else "ADD COLUMN"
        out += [f"ALTER TABLE {name} {add} {_column(name, f, e['fields'][f], d)}" for f, w in origin.items() if not w]
        for f in sorted(changed):
            out += _alter(name, f, o["fields"][origin[f]], e["fields"][f], d)
        out += [f"ALTER TABLE {name} DROP COLUMN {f}" for f in removed]
        out += [f"ALTER TABLE {name} ADD CONSTRAINT {_named('ck', name, f)} CHECK ({c})" for f, s in e["fields"].items()
                if (moved or f in new_touched) and (c := _check(f, s, d))]
        if d == "sqlserver":
            out += [f"ALTER TABLE {name} ADD CONSTRAINT {_named('df', name, f)} DEFAULT {_literal(s['type'], s['default'], d)} FOR {f}"
                    for f, s in e["fields"].items() if s.get("default") is not None and origin[f] and (moved or f in new_touched)]
        if d == "db2" and (changed or removed):
            out.append(f"CALL SYSPROC.ADMIN_CMD('REORG TABLE {name}')")
        later += made + _add_foreign(name, e, d, None if moved else new_touched)
    # A renamed target: the database follows the new name by itself.
    out += [f"DROP TABLE {n}" for n in gone] + later


def _alter(t: str, f: str, b: dict, s: dict, d: str) -> list[str]:
    kind, old_kind = _column_type(s, d), _column_type(b, d)
    null = "NOT NULL" if s.get("required") else "NULL"
    default = _literal(s["type"], s["default"], d) if s.get("default") is not None else None
    if d == "mysql":
        return [f"ALTER TABLE {t} MODIFY COLUMN {f} {kind}{f' DEFAULT {default}' if default else ''} {null}"]
    if d == "sqlserver":
        return [f"ALTER TABLE {t} ALTER COLUMN {f} {kind} {null}"]
    if d == "oracle":
        change = [kind] if kind != old_kind else []
        change += [f"DEFAULT {default or 'NULL'}"] if s.get("default") != b.get("default") else []
        change += [null] if bool(s.get("required")) != bool(b.get("required")) else []
        return [f"ALTER TABLE {t} MODIFY ({f} {' '.join(change)})"] if change else []
    head = f"ALTER TABLE {t} ALTER COLUMN {f}"
    out = []
    if b.get("default") is not None:
        out.append(f"{head} DROP DEFAULT")
    if kind != old_kind:
        out.append(f"{head} TYPE {kind} USING {f}::{kind}" if d == "postgresql" else f"{head} SET DATA TYPE {kind}")
    if default:
        out.append(f"{head} SET DEFAULT {default}")
    if bool(s.get("required")) != bool(b.get("required")):
        out.append(f"{head} {'SET' if s.get('required') else 'DROP'} NOT NULL")
    return out


def undo(old: dict, new: dict, dialect: str) -> dict[str, Any]:
    """Back to the old model. What ``migration`` removed comes back empty: the records are only in the backup."""
    def back(new_items: dict, old_items: dict) -> dict[str, str]:
        return {i.get("was"): n for n, i in new_items.items() if i.get("was") in old_items and i.get("was") not in new_items}
    tables = back(new["entities"], old["entities"])
    target = {"entities": {}}
    for n, e in old["entities"].items():
        now = new["entities"].get(tables.get(n, n), {"fields": {}})
        names = back(now["fields"], e["fields"])
        fields = {}
        for f, s in e["fields"].items():
            s = {k: v for k, v in s.items() if k != "was"}
            here = names.get(f, f) in now["fields"]
            # A required field that was removed can only come back as optional; its values are in the backup.
            fields[f] = {**s, **({"was": names[f]} if f in names else {}), **({"required": False} if not here and s.get("default") is None else {})}
        target["entities"][n] = {**{k: v for k, v in e.items() if k != "was"}, "fields": fields, **({"was": tables[n]} if n in tables else {})}
    return migration(new, target, dialect)


def script(statements: list[str], dialect: str, title: str) -> str:
    note = "" if dialect in EXECUTED else (f"-- AAI has never run this on a real {DIALECTS[dialect]} server. Try it on a test server first.\n")
    end = "\nGO\n" if dialect == "sqlserver" else ";\n"
    return f"-- {title} ({DIALECTS[dialect]})\n-- Generated by AAI from the data model. Make a backup before you run it.\n{note}\n" + end.join(statements) + end


def sample(s: dict) -> Any:
    """A value this field accepts."""
    if s.get("values"):
        return s["values"][0]
    if s["type"] in ("integer", "decimal", "date", "datetime"):
        usual = {"integer": "1", "decimal": "1", "date": "2026-06-15", "datetime": "2026-06-15T09:00:00"}[s["type"]]
        for part, sign in (("min", -1), ("max", 1)):
            if part in s and rt.order(KIND[s["type"]], usual, limit := rt.canonical(KIND[s["type"]], s[part])) == sign:
                usual = limit
        if KIND[s["type"]] == "number":
            return int(usual) if s["type"] == "integer" else float(usual)
        return usual.replace("T", " ")
    return {"text": "x", "boolean": 1, "reference": 1}[s["type"]]


def prove(model: dict) -> dict[str, Any]:
    """Make the database in memory with SQLite, and see that it accepts a good record and refuses wrong ones."""
    db = sqlite3.connect(":memory:", isolation_level=None)
    wrong: list[str] = []
    count = 0

    def accepts(table: str, row: dict[str, Any], again: bool = False) -> bool:
        nonlocal count
        count += 1
        db.execute("SAVEPOINT one")
        try:
            for _ in range(2 if again else 1):
                db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
            return True
        except sqlite3.IntegrityError:
            return False
        finally:
            db.execute("ROLLBACK TO one")
            db.execute("RELEASE one")
    try:
        for x in create(model, "sqlite"):
            db.execute(x)
        db.execute("PRAGMA foreign_keys=OFF")
        for n, e in model["entities"].items():
            good = {f: sample(s) for f, s in e["fields"].items()}
            if not accepts(n, good):
                wrong.append(f"{n} refuses a correct record.")
                continue
            if _uniques(n, e) and accepts(n, good, again=True):
                wrong.append(f"{n} accepts the same record twice.")
            links = {r[3] for r in db.execute(f"PRAGMA foreign_key_list({n})")}
            for f, s in e["fields"].items():
                bad: list[Any] = [None] if s.get("required") else []
                bad += {"integer": ["abc", 1.5], "decimal": ["abc"], "date": ["2026-02-30"], "datetime": ["abc"], "boolean": [7]}.get(s["type"], [])
                if s.get("length"):
                    bad.append("x" * (s["length"] + 1))
                if s.get("values"):
                    bad.append("?" if s["type"] == "text" else max(map(int, s["values"])) + 1)
                if s["type"] in ("integer", "decimal"):
                    bad += [int(Decimal(str(s[p]))) + by for p, by in (("min", -1), ("max", 1)) if p in s]
                wrong += [f"{n}.{f} accepts {str(v)[:20]!r}." for v in bad if accepts(n, {**good, f: v})]
                if s["type"] == "reference" and f not in links:
                    wrong.append(f"{n}.{f} is not linked to {s['to']}.")
        for x in drop(model, "sqlite"):
            db.execute(x)
        if db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchone()[0]:
            wrong.append("The undo script left something behind.")
    except (sqlite3.Error, OverflowError) as e:
        wrong.append(str(e))
    finally:
        db.close()
    return {"ok": not wrong, "engine": f"SQLite {sqlite3.sqlite_version}", "attempts": count, "problems": wrong}
