"""The detailed design that the documents already hold. Fixed rules, no language model.

Detailed requirements often name every table with its columns ("data matrix"), every change of status with the role that makes it, and
who has which permission. A small model that reads hundreds of such lines loses most of them. ``read`` takes them over as they are
written: tables, fields, links, workflows, roles and access, in the form in which ``harness/blueprint_batches.py`` keeps a design. What
the documents leave open or what cannot be taken over is named, so that a person can see it."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterator

from ..engineering import blueprint, workflow

Row = dict[str, str]
MIN_TABLES, MIN_FIELDS = 5, 20
# The heads of the columns, as people write them.
HEADS = {
    "table": ("entity", "table", "table name", "database table"), "column": ("database column", "column", "column name", "database field"), "label": ("field name", "field", "label", "attribute"),
    "type": ("data type", "type", "sql type"), "length": ("length", "size", "max length"), "required": ("mandatory", "required"), "default": ("default value", "default"), "unique": ("unique",),
    "to": ("foreign key", "references", "reference"), "check": ("validation", "validation rule", "rule"), "editable": ("editable",), "roles": ("user role", "role", "roles", "allowed roles", "who"),
    "from": ("current status", "from status", "from", "current state", "from state"), "step": ("action", "transition", "event", "step"), "next": ("next status", "to status", "to", "next state", "to state", "new status"),
    "before": ("preconditions", "precondition", "condition", "conditions"), "asks": ("required fields", "needed fields", "input"),
}
TEXTS = {"VARCHAR", "NVARCHAR", "CHAR", "NCHAR", "TEXT", "NTEXT", "CLOB", "STRING", "LONGTEXT", "ENUM"}
TYPES = {"INT": "integer", "INTEGER": "integer", "BIGINT": "integer", "SMALLINT": "integer", "TINYINT": "integer", "DECIMAL": "decimal", "NUMERIC": "decimal", "FLOAT": "decimal", "DOUBLE": "decimal", "REAL": "decimal",
         "MONEY": "decimal", "BOOLEAN": "boolean", "BOOL": "boolean", "BIT": "boolean", "DATE": "date", "DATETIME": "datetime", "DATETIME2": "datetime", "TIMESTAMP": "datetime", "TIMESTAMPTZ": "datetime"}
TECHNICAL = {"JSON", "JSONB", "UUID", "VARBINARY", "BLOB", "BYTEA", "BINARY"}  # nobody types these into a form
STATE = r"[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)*(?: [A-Z][A-Z0-9_]+)*"
STATES = re.compile(rf"(?<![\w-])({STATE})(?![\w-])")
# What every generated application has by itself.
HAS = re.compile(r"^((app_)?(users?|accounts?|roles?|permissions?|sessions?|filters?|search(es)?|settings?|errors?|restores?|alerts?|notifications?|deputy|deputies|interfaces?|audit(_\w+)?)|code_(lists?|entry|entries)|"
                 r"(user|role|right|sign_in|login|audit|alert|notification|dashboard|setting|error|idempotency|interface|api|recovery)_\w+|data_(correction|difference)|manual_message|legal_hold|"
                 r"(report|import|export|job|request|schedule|archive|reason|master|paper)_(logs?|runs?|orders?|filters?|plans?|saved|files?|settings?|keys?|actions?|versions?|queue|lists?)|\w+_(logs?|setting_version|import|archive))$")
NOTES = {"reason", "remark", "remarks", "note", "comment", "effective_date", "effective_from", "valid_from"}  # what a step and its history keep already
OWN = re.compile(r"^(id|uuid|version(_no)?|row_version|storage_key|(created|updated|modified|changed|deleted|decided|recorded|submitted|approved|archived)_(at|by|on)|\w*(password|pin|chain|sha256|secret)\w*(hash|encrypted)?|file|photo_document|stored_file)$")
NOT_BELOW = re.compile(r"_(template|type|model|rule|kind|category|pattern|criteria_set|criterion)$")
PRIVATE = re.compile(r"medical|sick|health|salary|disciplin", re.I)


def rows(text: str) -> Iterator[tuple[str, Row]]:
    """Every line of every table of a document: (the part it stands in, its cells by the head of the column)."""
    part, head = "", None
    for line in text.splitlines():
        if m := re.match(r"#{1,6}\s+(?:EPIC[-_ ]?[A-Z0-9-]*\d+|Epic \d+)\s*[:.–—-]*\s*(.+?)\s*#*$", line):
            part = m[1].strip(" *")
        if not line.lstrip().startswith("|"):
            head = None
            continue
        cells = [c.strip().strip("`") for c in re.split(r"(?<!\\)\|", line.strip().removeprefix("|").removesuffix("|"))]
        if head is None:
            head = cells
        elif not all(re.fullmatch(r":?-+:?", c) for c in cells) and len(cells) == len(head):
            yield part, dict(zip(head, cells, strict=True))


def _by_head(row: Row, *wanted: str) -> Row | None:
    """The cells by what they mean. None: this table is about something else."""
    names = {h.lower().strip(" *"): v for h, v in row.items()}
    out = {}
    for key in HEADS:
        for h in HEADS[key]:
            if h in names:
                out[key] = "" if names[h] in ("-", "–", "—", "n/a", "N/A") else names[h]
                break
    return out if all(k in out for k in wanted) else None


def _name(text: str, what: str = "field") -> str:
    from ..harness.blueprint_batches import _name as name  # the same names as in a design by the model
    return name(text, what)


def _words(name: str) -> str:
    return blueprint.words(name)


def _many(label: str) -> str:
    return re.sub(r"(?<![aeiou])y$", "ie", label) + ("es" if re.search(r"(s|x|ch|sh)$", label) else "s")


def _nobody(roles: str) -> bool:
    return not roles or roles.lower() in ("system", "the system", "none", "-")


class _Reader:
    def __init__(self, text: str) -> None:
        self.data: list[tuple[str, Row]] = []
        self.moves: list[tuple[str, Row]] = []
        self.rights: list[tuple[str, str, list[str]]] = []  # part, meaning, roles
        self.role_names: dict[str, str] = {}
        for part, row in rows(text):
            if got := _by_head(row, "table", "column", "type"):
                self.data.append((part, got))
            elif got := _by_head(row, "from", "step", "next"):
                self.moves.append((part, got))
            else:
                self._other(part, row)
        self.tables: dict[str, Any] = {}
        self.fields: dict[str, Any] = {}
        self.parts: dict[str, Counter[str]] = {}
        self.gone: list[str] = []
        self.writers: dict[str, list[str]] = {}
        self.guesses: list[str] = []
        self.numbers: dict[str, str] = {}
        self.uniques: dict[str, list[list[str]]] = {}

    def _other(self, part: str, row: Row) -> None:
        heads = [h.lower() for h in row]
        values = list(row.values())
        if heads[0] == "role" and len(heads) >= 2 and re.search(r"purpose|meaning|description|task|responsib", heads[1]):
            self._role(values[0])
        elif heads[0] in ("permission", "right") and len(heads) > 3:
            names = [h for h in list(row)[2:] if self._role(h)]
            self.rights.append((part, f"{values[0]} {values[1]}", [self._role(h) for h in names if row[h].lower().startswith(("yes", "x", "✓", "own"))]))

    def _role(self, label: str) -> str:
        label = " ".join(label.strip(" *").split())
        if not re.fullmatch(r"[A-Z][\w-]*(?: [\w-]+){0,5}", label) or label.lower() == "system":
            return ""
        key = _name(label)
        self.role_names.setdefault(key, label)
        return key

    def who(self, text: str) -> list[str]:
        """The roles that a cell names. "Night Nurse, Nurse": the longest name wins."""
        out: dict[int, str] = {}
        for key in sorted(self.role_names, key=lambda k: -len(self.role_names[k])):
            label = self.role_names[key]
            if (at := text.lower().find(label.lower())) >= 0:
                out[at] = key
                text = text[:at] + "·" * len(label) + text[at + len(label):]
        return [out[i] for i in sorted(out)]

    # --- tables and fields ----------------------------------------------------------------------------------------------------
    def read_tables(self) -> None:
        found: dict[str, dict[str, tuple[str, Row]]] = {}
        for part, r in self.data:
            n = _name(r["table"], "table")
            if n and r["column"] and "not stored" not in r["column"].lower():
                for column in re.split(r"\s*(?:,|/|\band\b)\s*", r["column"]):  # "text_en, text_ar"
                    if re.fullmatch(r"\w+", column):
                        found.setdefault(n, {}).setdefault(_name(column), (part, r))
                self.parts.setdefault(n, Counter())[part] += 1
        for r in (r for _, r in self.data):
            for x in r.get("roles", "").split(","):  # a role that stands in no list of roles
                if not _nobody(x.strip()) and not self.who(x) and re.fullmatch(r"\s*[A-Z][a-z]+(?: (?:and |of )?[A-Z][a-z]+){1,4}\s*", x) and not x.strip().startswith(("All ", "Role ", "Person ", "Own ")):
                    self._role(x)
        for n, columns in found.items():
            plain = {re.sub(r"_(code|id)$", "", c) for c in columns}
            if HAS.match(n) or plain <= {"file", "stored_file"} or n.endswith(("_history", "_action")) and plain <= NOTES:
                self.gone.append(n)
            else:
                self.tables[n] = {"label": _words(n), "label_ar": "", "plural": _many(_words(n)), "plural_ar": "", "kind": "record", "line_of": "", "under": "", "stores": "", "epic": self.parts[n].most_common(1)[0][0] or "Records"}
        for n in list(self.tables):
            self.fields[n] = {}
            for column, (_, r) in found[n].items():
                self._field(n, column, r)
        for n in [n for n, f in self.fields.items() if not f]:
            if set(found[n]) == {f"{n}_id"}:
                self._list(n)  # only its number is described: a name is what people choose
            elif not any(c.endswith("status") for c in found[n]):  # numbers, check sums and secrets that the application keeps itself
                self.gone.append(n)
        self._without_gone()
        if self.gone:
            self.guesses.append(f"The documents describe {len(self.gone)} tables that have no page of their own, because the application has users, roles, history, messages, files, reports and settings already: {', '.join(map(_words, self.gone))}.")
        self._parents()

    def _to(self, name: str, table: str) -> str:
        """The table that a foreign key means, "night_nurse" is "nurse"; a list of choices is made when nobody describes it."""
        name = re.sub(r"(?i)^(?:fk|references)\W+|\s*(?:\.\s*|\(\s*|\s)\w*id\)?$", "", name.strip())  # "nurse.id", "nurse(id)", "FK nurse"
        n = _name(name, "table")
        if n in self.tables:
            return n
        close = [t for t in self.tables if n.endswith(f"_{t}") and self.tables[t]["kind"] != "list"]
        if len(close) == 1 and not HAS.match(n):
            return close[0]
        if not n or not re.fullmatch(r"[a-z][a-z0-9_]*", name) or HAS.match(n):
            return ""
        self.tables[n] = {"label": _words(n), "label_ar": "", "plural": _many(_words(n)), "plural_ar": "", "epic": "Lists"}
        self._list(n)
        return n

    def _list(self, n: str) -> None:
        """Something to choose from: always the same fields."""
        self.tables[n] |= {"kind": "list", "line_of": "", "under": "", "stores": f"the choices for {_words(n).lower()}"}
        self.fields[n] = {"name": {"spec": {"type": "text", "length": 100, "required": True}, "shown": {"label": "Name", "label_ar": "الاسم"}},
                          "name_ar": {"spec": {"type": "text", "length": 100}, "shown": {"label": "Name (Arabic)", "label_ar": "الاسم بالعربية"}},
                          "is_active": {"spec": {"type": "boolean", "required": True, "default": True}, "shown": {"label": "Active", "label_ar": "نشط"}}}

    def _field(self, table: str, column: str, r: Row) -> None:
        kind = re.sub(r"[^A-Z0-9].*", "", r["type"].upper())
        size = r.get("length") or (m[1] if (m := re.search(r"\(([\d, ]+)", r["type"])) else "")
        given, check, to = r.get("default", ""), r.get("check", ""), r.get("to", "")
        writes = self.who(r.get("roles", ""))
        typed = r.get("editable", "yes").lower().startswith("y") and not (_nobody(r["roles"]) if "roles" in r else False)
        f = re.sub(r"_id$", "", column) if to or column == f"{table}_id" else column
        if OWN.match(f) or kind in TECHNICAL or column == f"{table}_id" or f == table and not to:
            return
        if not typed and re.search(r"running number|next number", given, re.I):
            prefix = re.match(r"([A-Z]{1,8})-", given)
            self.numbers[table] = prefix[1] if prefix else "".join(w[0] for w in table.split("_")).upper() if "_" in table else table[:3].upper()
            return
        spec: dict[str, Any] = {}
        shown: dict[str, Any] = {"label": (r.get("label") or _words(f))[:80]}
        people = to.lower() in ("user", "users", "app_user", "account")
        if people and not typed:
            return  # the history keeps who did it
        target = self._to(to, table) if to and not people else ""
        values = self._values(f, " ".join([to if not target else "", given]), check) if not target else []
        if target:
            spec = {"type": "reference", "to": target}
            f = _name(re.sub(r"_code$", "", f)) if f"{f}".endswith("_code") else f
        elif people or kind in TEXTS or kind in ("TIME", "POINT") or kind not in TYPES or values:
            length = 5 if kind == "TIME" else 60 if kind == "POINT" or people else max(1, min(2000, int(size))) if size.isdigit() else 200
            spec = {"type": "text", "length": max([length, *map(len, values)])}
            if values:
                spec["values"], shown["values"] = values, {v: {"label": _words(v.lower())} for v in values}
            elif length > 250:
                shown["format"] = "multiline"
            elif kind == "TIME":
                shown["widget"] = "time"
            elif re.search(r"(^|_)e?mail$", f):
                shown["format"] = "email"
        else:
            spec = {"type": TYPES[kind]}
            if spec["type"] == "decimal" and (m := re.fullmatch(r"(\d+)\s*,\s*(\d+)", size)):
                spec |= {"precision": min(31, int(m[1])), "scale": min(12, int(m[2]))}
            if spec["type"] in ("integer", "decimal") and (m := re.search(r"from (-?[\d,.]*\d) to (-?[\d,.]*\d)", check)):
                low, high = (float(x.replace(",", "")) for x in m.groups())
                spec |= {"min": int(low), "max": int(high)} if low.is_integer() and high.is_integer() else {"min": low, "max": high} if spec["type"] == "decimal" else {}
        if spec["type"] == "boolean":
            spec |= {"required": True, "default": given.lower().startswith(("true", "yes"))}
        elif typed and r.get("required", "").lower() in ("yes", "y", "true", "x"):
            spec["required"] = True
        elif "to" not in spec and typed is False:
            shown["help"] = "The documents say that the system sets this value."
        if "values" in spec and given in spec["values"]:
            spec["default"] = given
        elif spec["type"] in ("integer", "decimal") and re.fullmatch(r"\d+", given) and spec.get("min", 0) <= int(given) <= spec.get("max", int(given)):
            spec["default"] = int(given)
        unique = r.get("unique", "").lower()
        if re.fullmatch(r"yes(, for ever)?", unique) and spec["type"] != "boolean" and spec.get("length", 0) <= 255:
            spec["unique"] = True
        elif m := re.match(r"with (?:the )?([\w ]+?)(?:,.*)?$", unique):
            self.uniques.setdefault(table, []).append([_name(m[1]), f])
        f = f if not f or f not in self.fields[table] else ""
        if f:
            self.fields[table][f] = {"spec": spec, "shown": shown}
            self.writers.setdefault(table, [])
            self.writers[table] += [w for w in writes if typed and w not in self.writers[table]]

    @staticmethod
    def _values(field: str, given: str, check: str) -> list[str]:
        """ "LENT, RESERVED or MISSING": a fixed list. "for example LENT or MISSING" is not all of them."""
        for text in (check, given):
            if m := re.search(rf"(?<!example )(?<!example: )(?<![\w-])({STATE}(?:, {STATE})*,? (?:or|and) {STATE})(?![\w-])", text) or re.search(rf"^\w[\w ]*? ({STATE}(?:, {STATE}){{2,}})", text):
                found = [v.replace(" ", "_") for v in STATES.findall(m[1])]
                if len(set(found)) >= 2 and max(map(len, found)) <= 60:
                    return list(dict.fromkeys(found))
        return []

    def _without_gone(self) -> None:
        for n in set(self.gone) & set(self.tables):
            del self.tables[n], self.fields[n]
        for fields in self.fields.values():
            for f in [f for f, x in fields.items() if x["spec"].get("to", "") in self.gone]:
                del fields[f]

    def _parents(self) -> None:
        """A copy belongs to its book, also when no line of the data matrix says so."""
        order = list(self.tables)

        def reaches(a: str, b: str, seen: frozenset[str] = frozenset()) -> bool:
            return a == b or a not in seen and any(reaches(x["spec"]["to"], b, seen | {a}) for x in self.fields[a].values() if x["spec"]["type"] == "reference")
        mains = [m for m in order if sum(x.startswith(f"{m}_") for x in order) >= 4]
        linked: list[str] = []
        for i, n in enumerate(order):
            t = self.tables[n]
            if t["kind"] == "list" or NOT_BELOW.search(n):
                continue
            near = [x for x in order if x != n and self.tables[x]["kind"] != "list" and set(self.parts.get(x, ())) & set(self.parts.get(n, ()))]
            above = max((x for x in near if n.startswith(f"{x}_")), key=len, default="")
            alone = not any(x["spec"]["type"] == "reference" and self.tables[x["spec"]["to"]]["kind"] != "list" for x in self.fields[n].values())
            if not above and alone:
                words = n.split("_")
                first = words[0]
                above = next((x for k in range(len(words) - 1, 0, -1) for x in near if x.endswith("_" + "_".join(words[:k]))), "") or next((x for x in reversed(order[:i]) if x in near and x.startswith(f"{first}_") and re.search(r"_(reason|line|detail|item|check|point|follow_up)$", n)), "")
            if not above and n not in mains:
                chosen = {_name(r["table"], "table") for p, r in self.data if self.parts[n][p] and r["column"] == f"{_name(r['table'], 'table')}_id"}
                for main in [m for m in mains if (n.startswith(f"{m}_") or m in chosen) and m != n and not reaches(m, n) and not reaches(n, m)]:
                    self.fields[n] = {main: {"spec": {"type": "reference", "to": main}, "shown": {"label": self.tables[main]["label"]}}, **self.fields[n]}
                    linked.append(f"{self.tables[n]['label']} to {self.tables[main]['label']}")
            if not above or reaches(above, n):
                continue
            t["under"] = above
            link = next((f for f, x in self.fields[n].items() if x["spec"].get("to") == above), "")
            item = self.fields[n].pop(link) if link else {"spec": {"type": "reference", "to": above}, "shown": {"label": self.tables[above]["label"]}}
            item["spec"] |= {"required": True, "on_delete": "cascade"}
            self.fields[n] = {link or above: item, **{f: x for f, x in self.fields[n].items() if f != above}}
        if linked:
            self.guesses.append(f"The documents do not say what these records belong to, so AAI added a link that can stay empty: {'; '.join(linked)}.")
        for n, fields in self.fields.items():
            if len(fields) > 3:  # asked for at a step, not when the record is made
                for f in {"reason_code", "reason", "remark", "remarks"} & set(fields):
                    fields[f]["spec"].pop("required", None)
            if all(x["spec"]["type"] == "reference" for x in fields.values()) and len(fields) != 2 or not fields:
                fields["remark"] = {"spec": {"type": "text", "length": 500}, "shown": {"label": "Remark", "label_ar": "ملاحظة", "format": "multiline"}}
        for n in {x["spec"]["to"] for fields in self.fields.values() for x in fields.values() if x["spec"]["type"] == "reference"}:
            if not any(x["spec"]["type"] == "text" for x in self.fields[n].values()) and not self.tables[n]["under"] and n not in self.numbers:  # nobody could choose it from a list
                self.fields[n] = {"name": {"spec": {"type": "text", "length": 100, "required": True}, "shown": {"label": "Name", "label_ar": "الاسم"}}, **self.fields[n]}
        for n in order:  # a needs b, b needs a: nobody could save the first one
            for x in self.fields[n].values():
                if x["spec"]["type"] == "reference" and x["spec"].get("required") and not x["spec"].get("on_delete") and self._needs(x["spec"]["to"], n):
                    del x["spec"]["required"]

    def _needs(self, a: str, b: str, seen: frozenset[str] = frozenset()) -> bool:
        return a == b or a not in seen and any(self._needs(x["spec"]["to"], b, seen | {a}) for x in self.fields[a].values() if x["spec"].get("required") and x["spec"]["type"] == "reference")

    # --- workflows --------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _split(cell: str) -> tuple[str, list[str]]:
        """ "Loan REQUESTED, Loan APPROVED": ("loan", [requested, approved])."""
        cell = re.sub(r"\([^)]*\)", "", cell)
        found = STATES.findall(cell)
        before = cell[:cell.find(found[0])] if found else ""
        return " ".join(re.findall(r"[a-z]+", before.lower().replace("-", " "))), found

    def _named(self, part: str, word: str, starts: str) -> str:
        """The table that "Loan REQUESTED" is about."""
        want = set(_name(word, "table").split("_"))

        def alike(n: str) -> bool:
            have = n.split("_")
            return want <= set(have) or len(want) == 1 and any(h.startswith(w) for w in want if len(w) > 4 for h in have)
        here = [n for n in self.states_of if part in self.parts[n]]
        last = _name(word, "table")
        for group in (here, list(self.states_of)):
            if group is not here and any(want <= set(n.split("_")) and part in self.parts[n] for n in self.gone):
                return ""
            good = sorted((n for n in group if alike(n)), key=lambda n: (n != last, not n.endswith(f"_{last}"), starts not in self.states_of[n].values()))
            if good:
                return good[0]
            left = [n for n in group if starts and starts in self.states_of[n].values()]
            if group is here and len(left) == 1:
                return left[0]
        return ""

    def _of_part(self, part: str, lines: list[Any], flows: dict[str, Any]) -> str:
        """The table that the lines of one part without a word before the status are about."""
        starts = next((after[0] for _, after, new, _ in lines if new and after), "")
        states = {s for before, after, _, _ in lines for s in (*before, *after)}

        def titled(n: str) -> bool:
            return part.lower().startswith(f"{_words(n).lower()} ")
        if starts:
            good = [n for n in self.states_of if starts in self.states_of[n].values() and (titled(n) or part in self.parts[n])]
            return max(good, key=lambda n: (titled(n), len(n)), default="")
        score = {n: len(states & set(flows[n]["names"])) + 1.5 * titled(n) for n in flows}
        best = max(score, key=lambda n: score[n], default="")
        if best and score[best] >= min(2, len(states)):
            return best
        alone = [n for n in self.states_of if part in self.parts[n] and n not in flows]
        return alone[0] if len(alone) == 1 else ""

    def read_flows(self) -> dict[str, Any]:
        from ..harness.blueprint_batches import make_flow
        self.states_of: dict[str, dict[str, str]] = {}
        for _, r in self.data:
            n, c = _name(r["table"], "table"), r["column"].lower()
            if re.search(r"(^|_)status$", c) and n in self.tables and not re.search(r"verif", c):
                self.states_of.setdefault(n, {}).setdefault(c, r.get("default", ""))
        flows: dict[str, Any] = {}
        parts: dict[str, dict[str, list[Any]]] = {}
        for part, r in self.moves:
            word, before = self._split(r["from"])
            own, _, other = r["next"].partition(";")
            after_word, after = self._split(re.split(r",? (?:then|with)\b|, [a-z]+ (?=[A-Z_]{3})", own)[0])
            parts.setdefault(part, {}).setdefault(word or after_word, []).append((before, after, "(none)" in r["from"].lower() or not r["from"], r))
            for m in re.finditer(rf"\b([a-z]+) ({STATE}) to ({STATE})", other or r["next"]):  # "Card SHOWN; loan APPROVED to HANDED_OUT"
                parts[part].setdefault(m[1], []).append(([m[2]], [m[3]], False, r))
        for part, words in parts.items():
            for word, lines in words.items():
                starts = next((after[0] for _, after, new, _ in lines if new and after), "")
                n = self._named(part, word, starts) if word else self._of_part(part, lines, flows)
                if not n:
                    continue
                flow = flows.setdefault(n, {"names": [], "first": "", "lines": []})
                flow["first"] = flow["first"] or starts
                for before, after, _, r in lines:
                    if after:
                        flow["names"] += [s for s in dict.fromkeys((*before, *after)) if s not in flow["names"]]
                        flow["lines"].append((before, after, r))
        out = {}
        for n, x in flows.items():
            if made := self._flow(n, x, make_flow):
                out[n] = made
                for c in self.states_of[n]:
                    self.fields[n].pop(c, None)  # the workflow keeps it
                for f, x2 in self.fields[n].items():
                    if re.match(r"(started|ended|signed_(in|out)|actual|sent|closed|confirmed|completed)_", f) and x2["spec"]["type"] == "datetime":
                        x2["spec"].pop("required", None)  # known at a later step
                if not self.fields[n]:
                    self.fields[n]["remark"] = {"spec": {"type": "text", "length": 500}, "shown": {"label": "Remark", "label_ar": "ملاحظة", "format": "multiline"}}
        return out

    def _flow(self, n: str, x: dict[str, Any], make_flow: Any) -> dict[str, Any] | None:
        reached = {s for _, after, _ in x["lines"] for s in after}
        first = next((s for s in self.states_of[n].values() if s in x["names"]), x["first"] or next((s for s in x["names"] if s not in reached), next(iter(x["names"]), "")))
        names = [first, *(s for s in x["names"] if s != first)]
        if first not in x["names"] or len(names) < 2:
            return None
        steps, automatic, unclear, lead = [], [], [], self.writers.get(n) or []
        by_hand = {(a, b) for before, after, r in x["lines"] if self.who(r.get("roles", "")) for a in before for b in after}
        for before, after, r in x["lines"]:
            actions = [a.strip() for a in re.split(r", (?:or )?| or ", r["step"]) if a.strip()] or ["Change"]
            pairs = list(zip(actions, after, strict=True)) if len(actions) == len(after) > 1 else [(actions[0] if len(actions) > 1 else r["step"], after[0])]
            who = self.who(r.get("roles", ""))
            for label, to in pairs:
                roles = who or lead or list(self.role_names)[:1]
                if not who and all((a, to) in by_hand for a in before):
                    continue
                if not who:
                    (automatic if _nobody(r.get("roles", "")) else unclear).append(f"{label} ({_words(to.lower())})")
                for here in before:
                    if here != to and roles:
                        steps.append({"from": self._state(here), "name": _name(label)[:30].strip("_"), "to": self._state(to), "roles": roles, "comment": bool(re.search(r"reason|remark", r.get("asks", ""), re.I)),
                                      "not_by": ["create"] if re.search(r"other person than|second person|not the (maker|creator)", r.get("before", ""), re.I) else [], "label": label[:80], "label_ar": "", "code": False})
        steps = [s for s in steps if s["name"]]
        if not steps:
            return None
        states = [{"name": self._state(s), "label": _words(s.lower()), "label_ar": ""} for s in names]
        made = make_flow(n, states, steps)
        if made["lost"]:
            gone = set(made["lost"])
            self.guesses.append(f"{self.tables[n]['label']}: no line of the documents leads to {', '.join(_words(g) for g in sorted(gone))}, so the application does not have this state.")
            made = make_flow(n, [s for s in states if s["name"] not in gone], [s for s in steps if not {s["from"], s["to"]} & gone])
        if workflow.problems(made["flow"]):
            self.guesses.append(f"{self.tables[n]['label']}: the status changes of the documents do not fit together ({workflow.problems(made['flow'])[0]}), so its records have no steps.")
            return None
        if automatic:
            self.guesses.append(f"{self.tables[n]['label']}: the documents say that the system does these steps by itself; in the application a person does them: {'; '.join(dict.fromkeys(automatic))}.")
        if unclear:
            self.guesses.append(f"{self.tables[n]['label']}: the documents name a person but no role for these steps; AAI chose {', '.join(self.role_names[k] for k in lead[:3]) or 'the first role'}: {'; '.join(dict.fromkeys(unclear))}.")
        return made

    @staticmethod
    def _state(name: str) -> str:
        return _name(name, "table")

    # --- who may do what ----------------------------------------------------------------------------------------------------------
    def access(self, flows: dict[str, Any]) -> dict[str, Any]:
        every, out = list(self.role_names), {}
        admins = [r for r in every if "admin" in r] or every[:1]
        for n, t in self.tables.items():
            write = self.writers.get(n) or (self.writers.get(t["under"]) if t["under"] else []) or admins
            parts = self.parts.get(n, ())
            if t["kind"] == "list":
                out[n] = {"create": admins, "change": admins, "read": every}
                continue
            private = PRIVATE.search(n)
            read = {r for part, meaning, roles in self.rights if part in parts and not re.search(r"\bown\b", meaning, re.I) and (not private or PRIVATE.search(meaning)) for r in roles}
            out[n] = {"create": write, "change": write, "read": [r for r in every if r in read or r in write] if self.rights else every}
        for n, fields in self.fields.items():  # who enters a record has to see what it points to
            see = {*out[n]["create"], *out[n]["change"], *(workflow.roles_of(flows[n]["flow"]) if n in flows else [])}
            for x in fields.values():
                if (to := x["spec"].get("to")) and to != n:
                    out[to]["read"] = [r for r in every if r in out[to]["read"] or r in see]
        return out


def read(text: str) -> dict[str, Any] | None:
    """The design that the document holds, or None when it does not describe its tables."""
    r = _Reader(text)
    if len(r.data) < MIN_FIELDS or len({x["table"] for _, x in r.data}) < MIN_TABLES:
        return None
    r.read_tables()
    if len(r.tables) < MIN_TABLES or not r.role_names:
        return None
    flows = r.read_flows()
    if own := sorted({r.role_names[k] for _, meaning, roles in r.rights if re.search(r"\bown (\w+ )?(records?|trips?|data|files?|dut(y|ies)|orders?|requests?)\b", meaning, re.I) for k in roles}):
        r.guesses.append(f"The documents say that some people see only their own records ({', '.join(own)}). The application limits this by role and table, so these roles see all records of the tables that they may read. Set the limits on the Blueprint page.")
    titles = {n: found[:1] for n, fields in r.fields.items() if (found := [f for rx in (r"(full_)?name(_en)?$", r"title$", r"\w+_name$", r"(\w+_)?(code|no)$") for f, x in fields.items() if re.match(rx, f) and x["spec"]["type"] == "text"])}
    uniques = {n: [g for g in groups if all(f in r.fields[n] for f in g) and all(r.fields[n][f]["spec"].get("length", 0) <= 255 for f in g)] for n, groups in r.uniques.items()}
    return {"tables": r.tables, "fields": r.fields, "roles": [{"key": k, "label": v} for k, v in r.role_names.items()], "flows": flows, "access": r.access(flows), "guesses": r.guesses, "numbers": r.numbers, "titles": titles,
            "uniques": {n: g for n, g in uniques.items() if g}, "epics": sorted({p for p, _ in r.data if p})}
