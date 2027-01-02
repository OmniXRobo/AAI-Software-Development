"""The requirements package of an application, made from its blueprint, its user stories and its tests.

A model that writes nineteen documents one after the other contradicts itself: a status has one name in the matrix and
another one in the stories. Here people or agents write only what cannot be worked out (stories with criteria, goals,
risks), and everything that the blueprint knows already is written from it: rules, matrices, data dictionary, screens, API.
What does not fit together stops the work: a rule without a story, a criterion without a test, a story on an unknown table.

    python -m aai.pipeline.requirements_writer blueprint.json stories.json tests.json package.zip [--openapi openapi.json] [--results results.json]

``tests.json``: a list of {id, title, covers: ["US-013/2"], kind, scenarios?, steps?}. ``results.json``: {at, checks: [{id, result}]}.
The ZIP is one that requirements_package.py loads.
"""

from __future__ import annotations

import argparse
import copy
import csv
import fnmatch
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any, Iterator

from . import criteria, requirements_check

KINDS = {"security": "security", "performance": "performance", "integration": "integration", "interface": "ui", "api": "api"}
WORDS = {"=": "is", "!=": "is not", "<": "is less than", "<=": "is at most", ">": "is more than", ">=": "is at least", "in": "is one of", "is_empty": "is empty", "is_not_empty": "is not empty", "contains": "contains"}
ACTIONS = {"read": "See", "create": "Create", "update": "Change", "delete": "Delete"}


class NotComplete(Exception):
    """The parts do not fit together; the text names every problem."""


# --- small helpers ------------------------------------------------------------------------------------------------------------
def _table(head: list[str], rows: list[list[Any]]) -> str:
    def cell(v: Any) -> str:
        return " ".join(str("" if v is None else v).replace("|", "\\|").split())
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(cell(v) for v in r) + " |" for r in rows)])


def _csv(head: list[str], rows: list[list[Any]]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(head)
    w.writerows([["'" + v if isinstance(v, str) and v[:1] in "=+-@" and v[1:2] not in ("", " ") else v for v in r] for r in rows])
    return out.getvalue()


def _conditions(conditions: list[dict[str, Any]] | None, label: Any = str) -> str:
    """A condition in words: status can work = True."""
    said = []
    for c in conditions or []:
        if c.get("all"):
            said.append(f"{'no' if c.get('none') else 'one'} {c.get('via', '').split('.')[0].replace('_', ' ')} with ({_conditions(c['all'], label)})")
            continue
        left = label(c["field"]) if c.get("field") else ""
        right = f"the setting {c['setting']}" if c.get("setting") else c["path"] if c.get("path") else ("now" + (f" plus {c['now']['add']} minutes" if c["now"].get("add") else "")) if c.get("now") is not None else "the signed-in person" if c.get("user") else "" if "empty" in c.get("op", "") else json.dumps(c.get("value"), ensure_ascii=False)
        if c.get("plus"):
            p = c["plus"]
            right += f" {'less' if p.get('before') else 'plus'} {'the setting ' + p['setting'] if p.get('setting') else p.get('add', '')}{' ' + p['unit'] if p.get('unit') and not str(p.get('setting', '')).endswith(p['unit']) else ''}"
        value = c.get("value")
        if c.get("setting") is None and "value" in c and not c.get("path"):
            right = ", ".join(str(v).replace("_", " ").lower() for v in value) if isinstance(value, list) else {True: "yes", False: "no"}.get(value, str(value).replace("_", " ").lower()) if value is not None else ""  # type: ignore[call-overload]
        said.append(f"{left} {WORDS.get(c.get('op', ''), c.get('op', ''))} {right.replace('_', ' ')}".strip())
    return " and ".join(said)


class Package:
    def __init__(self, blueprint: dict[str, Any], stories: list[dict[str, Any]], tests: list[dict[str, Any]], openapi: dict[str, Any] | None = None, results: dict[str, Any] | None = None) -> None:
        self.bp, self.stories, self.tests = blueprint, copy.deepcopy(stories), tests
        self.openapi, self.results = openapi or {}, {c["id"]: c for c in (results or {}).get("checks", [])}
        self.tested_at = (results or {}).get("at", "")
        self.tables: dict[str, Any] = blueprint["data_model"]["entities"]
        self.own: dict[str, Any] = blueprint.get("entities") or {}
        self.texts: dict[str, Any] = blueprint.get("fields") or {}
        self.roles = {r["key"]: r.get("label") or r["key"] for r in blueprint["roles"]}
        self.flows = list((blueprint.get("workflows") or {}).items())
        criteria.number(self.stories)
        self.rules = {r["key"]: r for r in self._rules()}
        self._link()

    # --- names ----------------------------------------------------------------------------------------------------------------
    def name(self, entity: str) -> str:
        return (self.own.get(entity) or {}).get("label") or entity.replace("_", " ").capitalize()

    def field(self, entity: str, field: str) -> str:
        return (self.texts.get(entity, {}).get(field) or {}).get("label") or field.replace("_", " ").capitalize()

    def who(self, roles: list[str] | None) -> str:
        roles = roles or []
        return "nobody, only the system" if not roles else "all roles" if set(self.roles) <= set(roles) else ", ".join(self.roles.get(r, r) for r in roles)

    def state(self, flow: dict[str, Any], key: str) -> str:
        return (flow["states"].get(key) or {}).get("label") or key.replace("_", " ").capitalize()

    def step(self, flow: dict[str, Any], key: str) -> str:
        return (flow["transitions"][key] or {}).get("label") or key.replace("_", " ").capitalize()

    # --- rules ----------------------------------------------------------------------------------------------------------------
    def _rules(self) -> Iterator[dict[str, Any]]:
        """Every rule that the blueprint holds, each with the place where it is carried out."""
        def rule(key: str, title: str, text: str, where: str, at: str, message: str = "", arabic: str = "", kind: str = "Blocks") -> dict[str, Any]:
            return {"key": key, "id": "BR-" + re.sub(r"[^A-Z0-9]+", "-", key.upper()).strip("-"), "title": title, "text": text, "where": where, "at": at, "message": message, "message_ar": arabic, "kind": kind, "stories": [], "criteria": [], "tests": []}
        bp = self.bp
        yield rule("access.password", "Sign-in with a locked account after wrong passwords", "Passwords are stored as salted hashes. Wrong passwords are counted and lock the account for some minutes.", "Every sign-in", "Core/Auth.cs")
        yield rule("access.roles", "Rights by role", "The server checks the rights of the roles at every request. What a page hides is refused by the server as well.", "Every request", "Core/Access.cs; definition.json access")
        if bp.get("data_limits"):
            yield rule("access.limits", "Limits of a person", f"A person with limits ({', '.join(x.replace('_', ' ') for x in bp['data_limits'])}) reads and changes only records inside them. The limit is part of every database query, also of dashboards, exports and the assistant.", "Every request", "Core/Access.cs Limit")
        yield rule("history.kept", "Complete history", "Each creation, change, step and sign-in is written with person, time, old and new values in the same transaction. The application has no way to change or delete the history.", "Every change", "Core/Records.cs; sys_audit")
        yield rule("version.checked", "No silent overwriting", "Every change names the version that the person has read. When somebody else has changed the record since then, it is refused.", "Every change", "Core/Records.cs; Core/Compose.cs", "Somebody else has changed this record.")
        yield rule("database.keys", "Integrity in the database", "Foreign keys, unique indexes and conditions of the database refuse orphans, duplicates and unknown values, whatever the application does.", "Every change", "backend/Application/database")
        yield rule("design.readable", "Readable on every device", "All pages work on phone, tablet and desktop and in every theme with enough contrast.", "Every page", "frontend/src/style.css", kind="Quality")
        yield rule("performance.measured", "Measured response time", "Response time is measured with many people and many records at the same time, and the result is kept with the tests.", "Load test", "tests", kind="Quality")
        yield rule("delivery.complete", "Complete delivery", "The project can be exported as one ZIP and imported into a clean workspace, where it builds and passes its tests.", "Export", "aai/transfer", kind="Quality")
        if len(bp.get("localization", {}).get("languages", [])) > 1:
            yield rule("language.both", "Two complete languages", "Every text, message and report exists in both languages. Arabic pages are mirrored.", "Every page", "definition.json labels; frontend/src/text.ts", kind="Quality")
        if bp.get("workflows"):
            yield rule("workflow.steps", "No stage can be skipped", "A status changes only along the workflow matrix, by its roles, and never by changing the field. Every check of the step runs again at that moment.", "Every step", "Core/Records.cs Act; definition.json workflows", "This step is not possible in this status.")
        if bp.get("settings"):
            yield rule("settings.limits", "Limits of settings", "; ".join(f"{s['label']}: {s.get('minimum')} to {s.get('maximum')}, delivered with {s['default']}" for s in bp["settings"].values()) + ".", "Change of a setting", "Core/Settings.cs; definition.json settings")
        codes = [(e, s) for e, o in self.own.items() for s, v in (o.get("steps") or {}).items() if v.get("code")]
        if codes:
            yield rule("codes.hidden", "Codes stay secret", "Personal codes are stored only as salted hashes and never appear in logs, history, messages or answers.", "Every step with a code", "Core/Codes.cs")
            yield rule("codes.locked", "Lock after wrong codes", "Wrong codes are counted and lock the code for the minutes of the settings. Each attempt is written down.", "Every step with a code", "Core/Codes.cs", "The code is locked.")
        if bp.get("assistant"):
            n = bp["assistant"]["name"]
            yield rule("assistant.confirms", "Confirmation before saving", f"{n} saves and submits only after the person has seen the summary and confirmed it.", "Assistant", "Core/Assistant.cs Confirm")
            yield rule("assistant.same_rules", "Same rules for the assistant", f"{n} uses the same choices, checks and rights as the page of the person.", "Assistant", "Core/Assistant.cs; Core/Compose.cs")
            yield rule("assistant.decides_nothing", "The assistant decides nothing", f"{n} takes no workflow step except submitting what the person confirmed. Every other step is refused by the server and written down.", "Assistant", "Web/Api.cs; Core/Assistant.cs Tried", "Only a person can do this.")
            if bp["assistant"].get("voice"):
                yield rule("assistant.voice", "Honest about voice", "Voice works with the configured service or the functions of the browser. Without both the page says that voice is not available.", "Assistant", "Core/Voice.cs")
        if bp.get("library"):
            yield rule("help.served", "Manuals and videos inside the application", "Manuals and videos are served by the application to signed-in people in the language of the page.", "F1 and F2", "Core/Library.cs")
        if bp.get("map"):
            yield rule("map.optional", "The map works without outside services", "Without map pictures or routing the page shows places, legs and status as a drawing and says what is missing.", "Map", "Core/TripMap.cs; frontend/src/map.tsx", kind="Quality")
        for e, t in self.tables.items():
            o, n = self.own.get(e) or {}, self.name(e)
            if e == ((bp.get("assistant") or {}).get("prepare") or {}).get("entity"):
                continue  # what the assistant was asked for follows the rules of the record that it makes
            if o.get("number"):
                yield rule(f"{e}.number", f"{n}: own number", f"Each {n.lower()} gets the next free number with {o['number']} in front. It is unique and nobody can enter or change it.", f"{n}: creation", "Core/Records.cs; unique index")
            for c in o.get("checks") or []:
                steps = [*(c.get("steps") or []), *(f"{s} of the record above" for s in c.get("above_steps") or [])]
                when = ("" if c.get("only_steps") else "saving" + (", " if steps else "")) + ", ".join(s.replace("_", " ") for s in steps)
                told = c.get("message", "")
                yield rule(f"{e}.{c['key']}", f"{n}: {c['key'].replace('_', ' ')}", self._check(e, c), f"{n}: {when}", f"Core/Checks.cs; definition.json entities.{e}.checks.{c['key']}", told, c.get("message_ar", ""), "Can be overridden with a reason" if c.get("override") or c.get("unless") or c.get("reason") else "Blocks")
            for b in o.get("bookings") or []:
                gap = f", with the setting {b['gap_setting']} between two bookings" if b.get("gap_setting") else ""
                yield rule(f"{e}.{b['resource']}.booking", f"{self.field(e, b['resource'])} only once at a time", f"{self.field(e, b['resource'])} cannot be used twice in the time from {b['from'].replace('_', ' ')} to {b['to'].replace('_', ' ')}{gap}. The check and the change run in one transaction with a lock.", f"{n}: saving and steps", f"Core/Bookings.cs; definition.json entities.{e}.bookings", "The other record is named with a link.")
            if o.get("locked_states"):
                yield rule(f"{e}.locked", f"{n}: closed records", f"In these statuses a {n.lower()} cannot be changed: {', '.join(s.replace('_', ' ') for s in o['locked_states'])}.", f"{n}: change and deletion", f"Core/Records.cs; definition.json entities.{e}.locked_states", "This record is closed.")
            for s, v in (o.get("steps") or {}).items():
                if v.get("code"):
                    yield rule(f"{e}.{s}.code", f"{n}: {s.replace('_', ' ')} with a code", "The step needs the employee number and the personal code of the signed-in person.", f"{n}: {s.replace('_', ' ')}", "Core/Codes.cs", "Employee number or code is wrong.")
                if v.get("opens"):
                    yield rule(f"{e}.{s}.opens", f"{n}: {s.replace('_', ' ')} opens in time", f"The step is possible from the setting {v['opens'].get('setting')} before {v['opens'].get('before')} on.", f"{n}: {s.replace('_', ' ')}", "Core/Records.cs", "The message says when it opens.")
            keys = [[f] for f, x in t["fields"].items() if x.get("unique")] + (t.get("unique") or [])
            for k in keys:
                yield rule(f"{e}.unique.{'_'.join(k)}", f"{n}: no second one with the same {' and '.join(self.field(e, f).lower() for f in k)}", f"{' and '.join(self.field(e, f) for f in k)} together exist only once.", f"{n}: saving", f"unique index on {e}", "This value exists already.")
        for _, w in self.flows:
            e = w["entity"]
            for s, x in w["transitions"].items():
                n = f"{self.name(e)}: {self.step(w, s).lower()}"
                if x.get("not_by"):
                    before = ", ".join("created it" if b == "start" else f"took the step {b.replace('_', ' ')}" for b in x["not_by"])
                    yield rule(f"{e}.{s}.others", f"{n} by another person", f"The person who takes this step is not the one who {before}. This also holds for an account with several roles.".replace("several", "two or more"), n, "Core/Records.cs Act; definition.json not_by", "Another person must do this.")
                if x.get("comment"):
                    yield rule(f"{e}.{s}.comment", f"{n} with a comment", "The step is refused without a comment. The comment stays in the history.", n, "Core/Records.cs Act", "Write a comment.")

    def _check(self, e: str, c: dict[str, Any]) -> str:
        """What a check looks at, in words; its message says what is wrong."""
        def label(path: str) -> str:
            return path.replace("sys_state", "status").replace("_", " ")
        out, name = [], self.name(c["table"]).lower()
        if c.get("when"):
            out.append(f"Only when {_conditions(c['when'], label)}.")
        facts = _conditions(c.get("where"), label)
        match = c.get("match") or {}
        others = ", ".join(f"the same {label(k)}" if k == v else f"{label(k)} = {label(str(v))}" for k, v in match.items())
        low, high = c.get("at_least"), c.get("at_most")
        if c["table"] == e and match == {"id": "id"}:
            out.append(f"Refused when {facts}." if high == 0 else f"It must have {facts}.")
        elif list(match) == ["id"]:
            out.append(f"Refused when the {name} has {facts}." if high == 0 else f"The {name} must have {facts}." if facts else "")
        elif high == 0:
            out.append(f"Refused when there is {'another' if c.get('others') else 'a'} {name} with {others}{' and ' + facts if facts else ''}.")
        else:
            count = f"exactly {low}" if low and low == high else f"at most {high}" if high is not None and not low else f"at least {low or 1}"
            out.append(f"There must be {count} {name} with {others}{' and ' + facts if facts else ''}.")
        if c.get("valid_to"):
            start, end = (label(str(c.get(k) or "now")) for k in ("from", "to"))
            out.append(f"It must be valid from {start} to {end}." if c.get("valid_from") else f"Its {label(c['valid_to'])} must not be before {end}.")
        out = [x for x in out if x]
        return " ".join(out) or "The values of the record are compared."

    # --- links ----------------------------------------------------------------------------------------------------------------
    def _link(self) -> None:
        problems, seen = [], {}
        known = {f"{s['id']}/{int(c['id'][3:])}": (s, c) for s in self.stories for c in s["acceptance_criteria"]}
        for s in self.stories:
            for c in s["acceptance_criteria"]:
                c["tests"] = []
                found: list[str] = []
                for pattern in c.pop("rules", []):
                    hits = [k for k in self.rules if fnmatch.fnmatchcase(k, pattern)]
                    if not hits:
                        problems.append(f"{s['id']}/{c['id']}: there is no rule {pattern}.")
                    found += [h for h in hits if h not in found]
                c["rules"] = [self.rules[k]["id"] for k in found]
                for k in found:
                    r = self.rules[k]
                    r["criteria"].append(criteria.ref(s["id"], c["id"]))
                    if s["id"] not in r["stories"]:
                        r["stories"].append(s["id"])
            s["rules"] = sorted({r for c in s["acceptance_criteria"] for r in c["rules"]})
            lost = [e for e in s.get("entities", []) if e not in self.tables]
            problems += [f"{s['id']}: there is no table {e}." for e in lost]
            s["data_requirements"] = [self._data(e) for e in s.get("entities", []) if e in self.tables] or ["Session of the signed-in person"]
        for t in self.tests:
            if t["id"] in seen:
                problems.append(f"{t['id']} exists twice.")
            seen[t["id"]] = t
            for ref in t["covers"]:
                if ref not in known:
                    problems.append(f"{t['id']} covers {ref}, which does not exist.")
                else:
                    known[ref][1]["tests"].append(t["id"])
        problems += [f"{ref} '{c['title']}' has no test." for ref, (_, c) in known.items() if not c["tests"]]
        for r in self.rules.values():
            r["tests"] = sorted({t for ref in r["criteria"] for s in self.stories for c in s["acceptance_criteria"] if criteria.ref(s["id"], c["id"]) == ref for t in c["tests"]})
            if not r["stories"]:
                problems.append(f"The rule {r['key']} belongs to no story.")
        twice = {r["id"] for r in self.rules.values() if sum(x["id"] == r["id"] for x in self.rules.values()) > 1}
        problems += [f"Two rules have the id {x}." for x in sorted(twice)]
        plain = [{k: v for k, v in s.items() if k not in ("entities", "screens")} for s in self.stories]
        problems += [f"{f['story']}: {f['message']}" for f in requirements_check.check(plain, None, {r["id"]: "approved" for r in self.rules.values()})]
        if problems:
            raise NotComplete("\n".join(problems))

    def _data(self, e: str) -> str:
        t = self.tables[e]["fields"]
        return f"{self.name(e)} ({e}): " + ", ".join(f"{self.field(e, f)}{'' if x.get('required') else ' (optional)'}" for f, x in t.items() if f != "name_ar")[:900]

    # --- documents --------------------------------------------------------------------------------------------------------------
    def files(self) -> dict[str, str]:
        out = {
            "requirements.md": self.business(), "02_functional_requirements.md": self.functional(), "03_non_functional_requirements.md": self.non_functional(), "04_roles_and_permissions.csv": self.permissions(),
            "05_user_stories.md": self.stories_text(), "06_acceptance_criteria.csv": self.criteria_table(), "07_business_rules.md": self.rules_text(), "08_workflow_and_status.csv": self.workflow(), "09_entity_relationships.md": self.relationships(),
            "10_data_dictionary.csv": self.dictionary(), "11_dropdown_dependencies.csv": self.dropdowns(), "12_eligibility.csv": self.eligibility(), "13_dependent_records.csv": self.dependents(), "14_validation.csv": self.validation(), "15_api.md": self.api(),
            "16_screens.md": self.screens(), "17_test_strategy.md": self.strategy(), "18_test_cases.md": self.cases_text(), "19_traceability.csv": self.traceability(),
            "user_stories.json": json.dumps(self.stories_json(), ensure_ascii=False, indent=1), "test_cases.json": json.dumps(self.cases(), ensure_ascii=False, indent=1), "business_rules.json": json.dumps(self.rules_json(), ensure_ascii=False, indent=1)}
        return out

    def zip(self) -> bytes:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name, text in self.files().items():
                z.writestr(zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), text.encode("utf-8"), zipfile.ZIP_DEFLATED)
        return out.getvalue()

    def _statements(self, key: str) -> str:
        items = self.bp.get(key) or []
        return "\n".join(f"- **{i['id']}** {i['text']}" + (f" _Answer:_ {i['answer']}" if i.get("answer") else "") + (f" ({i['impact']} impact)" if i.get("impact") else "") for i in items) or "None."

    def business(self) -> str:
        p = self.bp["project"]
        epics: dict[str, list[str]] = {}
        for s in self.stories:
            epics.setdefault(s["epic"], []).append(f"{s['id']} {s['title']}")
        people = [[x["label"] if "label" in x else self.roles.get(x["role"], x["role"]), ", ".join(x.get("goals", []))] for x in self.bp.get("personas") or []]
        contents = [["1", "Business requirements", "requirements.md"], ["2", "Functional requirements", "02_functional_requirements.md"], ["3", "Non-functional requirements", "03_non_functional_requirements.md"], ["4", "Roles and permissions", "04_roles_and_permissions.csv"],
                    ["5", "User stories", "05_user_stories.md, user_stories.json"], ["6", "Acceptance criteria", "06_acceptance_criteria.csv"], ["7", "Business rules", "07_business_rules.md, business_rules.json"], ["8", "Workflow and status matrix", "08_workflow_and_status.csv"],
                    ["9", "Entity relationship model", "09_entity_relationships.md"], ["10", "Data dictionary", "10_data_dictionary.csv"], ["11", "Dropdown dependency matrix", "11_dropdown_dependencies.csv"], ["12", "Eligibility matrix", "12_eligibility.csv"],
                    ["13", "Dependencies of records and their parts", "13_dependent_records.csv"], ["14", "Validation matrix", "14_validation.csv"], ["15", "API specification", "15_api.md"], ["16", "Screens", "16_screens.md"], ["17", "Test strategy", "17_test_strategy.md"],
                    ["18", "Test cases and test data", "18_test_cases.md, test_cases.json"], ["19", "Traceability", "19_traceability.csv"]]
        return "\n\n".join([
            f"# {p['name']}: business requirements", p.get("summary", ""),
            "## Goals", self._statements("requirements"), "## Scope by part", "\n".join(f"- **{e}**: {'; '.join(x)}" for e, x in epics.items()),
            "## People", _table(["Role", "What the role needs"], people) if people else "\n".join(f"- {r}" for r in self.roles.values()),
            "## Assumptions", self._statements("assumptions"), "## Risks", self._statements("risks"), "## Acceptance", self._statements("acceptance_criteria"),
            "## Words", _table(["Word", "Arabic", "Meaning"], [[w["term"], w.get("term_ar", ""), w.get("meaning", "")] for w in self.bp.get("terminology") or []]),
            "## Documents", "All documents are made from one description of the application, so that names, statuses and rules are the same in each of them.", _table(["No.", "Document", "File"], contents)]) + "\n"

    def functional(self) -> str:
        out = ["# Functional requirements", "Each function answers a user story. The details of a rule stand in the business rules under the same identifier."]
        features: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for s in self.stories:
            features.setdefault((s["epic"], s["feature"]), []).append(s)
        epic = ""
        for (e, f), group in features.items():
            if e != epic:
                out.append(f"## {e}")
                epic = e
            out.append(f"### {f}")
            for s in group:
                out.append(f"**FR-{s['id'][3:]} {s['title']}** ({s['id']}, screens: {', '.join(s.get('screens', [])) or 'none'})")
                out.append("\n".join(f"{i}. {x}" for i, x in enumerate(s["main_flow"], 1)))
                out.append("When something is wrong: " + " ".join(s["exception_flows"]))
                out.append("Rules: " + (", ".join(s["rules"]) or "none"))
        return "\n\n".join(out) + "\n"

    def non_functional(self) -> str:
        quality = [[r["id"], r["title"], r["text"], ", ".join(r["tests"])] for r in self.rules.values() if r["kind"] == "Quality" or r["key"].split(".")[0] in ("access", "history", "version", "database", "codes")]
        s = self.bp["stack"]
        return "\n\n".join(["# Non-functional requirements", "## Security", self._statements("security_requirements"), "## Operation", self._statements("deployment_requirements"), "## Documentation", self._statements("documentation_requirements"),
                            "## Measured and checked", _table(["Id", "Requirement", "Measure", "Tests"], quality), "## Technology", _table(["Part", "Choice"], [[k.capitalize(), v] for k, v in s.items() if isinstance(v, str)])]) + "\n"

    def permissions(self) -> str:
        rows = []
        for e, t in self.tables.items():
            access = t.get("access") or {}
            if any(access.values()):
                rows += [[self.name(e), ACTIONS[a], "", *("yes" if r in access.get(a, []) else "" for r in self.roles)] for a in ACTIONS]
        for _, w in self.flows:
            rows += [[self.name(w["entity"]), "Step: " + self.step(w, s), ", ".join(self.state(w, x) for x in t["from"]), *("yes" if r in t["roles"] else "" for r in self.roles)] for s, t in w["transitions"].items()]
        for d in self.bp.get("desks") or []:
            rows.append(["Work screen", d["label"], "", *("yes" if r in d["roles"] else "" for r in self.roles)])
        for kind, items in (("Dashboard", self.bp.get("dashboards")), ("Report", self.bp.get("reports"))):
            for d in items.values() if isinstance(items, dict) else items or []:
                if d.get("label"):
                    rows.append([kind, d["label"], "", *("yes" if r in (d.get("roles") or []) else "" for r in self.roles)])
        return _csv(["Object", "Right", "In status", *self.roles.values()], rows)

    def stories_text(self) -> str:
        out = ["# User stories"]
        for s in self.stories:
            out += [f"## {s['id']} {s['title']}", f"{s['epic']}, {s['feature']}, priority {s['priority']}", f"As {s['as_a']} I want to {s['i_want']}, so that {s['so_that']}.", f"Goal: {s['business_objective']}",
                    f"Before: {' '.join(s['preconditions'])}" + (f" Needs {', '.join(s['depends_on'])}." if s["depends_on"] else ""), "\n".join(f"{i}. {x}" for i, x in enumerate(s["main_flow"], 1)), "When something is wrong: " + " ".join(s["exception_flows"]),
                    _table(["Criterion", "Title", "What must be true", "Rules", "Tests"], [[c["id"], c["title"], c["description"], ", ".join(c["rules"]), ", ".join(c["tests"])] for c in s["acceptance_criteria"]])]
        return "\n\n".join(out) + "\n"

    def criteria_table(self) -> str:
        return _csv(["Story", "Story title", "Criterion", "Title", "What must be true", "Rules", "Tests", "Result"],
                    [[s["id"], s["title"], c["id"], c["title"], c["description"], " ".join(c["rules"]), " ".join(c["tests"]), self._result(c["tests"])] for s in self.stories for c in s["acceptance_criteria"]])

    def _result(self, tests: list[str]) -> str:
        """Only what has run counts."""
        got = [(self.results.get(t) or {}).get("result", "not executed") for t in tests]
        return "not executed" if not got or "not executed" in got else "passed" if all(g == "passed" for g in got) else "FAILED"

    def rules_text(self) -> str:
        out = ["# Business rules", f"{len(self.rules)} rules. The server carries out every rule; the pages show the result early. Settings are changed by the administrator without a new version."]
        groups: dict[str, list[dict[str, Any]]] = {}
        for r in self.rules.values():
            e = r["key"].split(".")[0]
            groups.setdefault(self.name(e) if e in self.tables else "For the whole application", []).append(r)
        for g, rules in groups.items():
            out += [f"## {g}", _table(["Id", "Rule", "Checked at", "Effect", "Message", "Implementation", "Stories", "Tests"], [[r["id"], f"{r['title']}. {r['text']}", r["where"], r["kind"], r["message"], r["at"], ", ".join(r["stories"]), ", ".join(r["tests"])] for r in rules])]
        return "\n\n".join(out) + "\n"

    def rules_json(self) -> list[dict[str, Any]]:
        return [{"rule_key": r["id"], "name": r["title"][:190], "description": r["text"], "body": {"trigger": r["where"], "severity": r["kind"], "error_message": r["message"], "error_message_ar": r["message_ar"], "implementation": r["at"], "stories": r["stories"], "criteria": r["criteria"], "test_cases": r["tests"]}} for r in self.rules.values()]

    def workflow(self) -> str:
        rows = []
        for _, w in self.flows:
            e = w["entity"]
            steps = (self.own.get(e) or {}).get("steps") or {}
            told = {n["event"]: ", ".join(self.roles.get(r, r) for r in n.get("roles") or []) or "the person who entered it" for n in self.bp.get("notifications") or [] if n.get("event")}
            rows.append([self.name(e), "(new)", "Create", self.state(w, w["initial"]), self.who((self.tables[e].get("access") or {}).get("create")), "", "", "", ""])
            for s, t in w["transitions"].items():
                x = steps.get(s) or {}
                checks = [r["id"] for r in self.rules.values() if re.search(rf"(?<![\w]){re.escape(s.replace('_', ' '))}(?![\w])", r["where"]) and r["key"].split(".")[0] in (e, "crew")]
                rows += [[self.name(e), self.state(w, f), self.step(w, s), self.state(w, t["to"]), self.who(t["roles"]), "employee number and code" if x.get("code") else "session", "required" if t.get("comment") else "optional", " ".join(checks), told.get(f"{e}.{s}", "")] for f in t["from"]]
            rows += [[self.name(e), self.state(w, k), "(none)", "final status", "", "", "", "", ""] for k, v in w["states"].items() if v.get("final")]
        return _csv(["Record", "From status", "Step", "To status", "Who", "Proof", "Comment", "Rules", "Message to"], rows)

    def relationships(self) -> str:
        """Names and keys only: a drawing with every field cannot be read."""
        out = ["# Entity relationship model", f"{len(self.tables)} tables. Every line is a foreign key of the database. The fields stand in the data dictionary."]
        modules = {m["key"]: m for m in self.bp.get("modules") or []}
        for m in modules.values():
            mine = [e for e in m["entities"] if e in self.tables]
            lines = [f"    {f['to']} ||--o{{ {e} : {n}" for e in mine for n, f in self.tables[e]["fields"].items() if f["type"] == "reference"]
            out += [f"## {m.get('label', m['key'])}", "```mermaid\nerDiagram\n" + "\n".join(lines or [f"    {e}" for e in mine]) + "\n```"]
        out += ["## Foreign keys", _table(["Table", "Field", "Leads to", "Required", "When the parent is deleted"], [[e, n, f["to"], "yes" if f.get("required") else "no", "deleted with it" if f.get("on_delete") == "cascade" else "refused"] for e, t in self.tables.items() for n, f in t["fields"].items() if f["type"] == "reference"])]
        return "\n\n".join(out) + "\n"

    def dictionary(self) -> str:
        rows = []
        for e, t in self.tables.items():
            for n, f in t["fields"].items():
                x = self.texts.get(e, {}).get(n) or {}
                kind = f["type"] + (f"({f['length']})" if f.get("length") else f"({f['precision']},{f.get('scale', 0)})" if f.get("precision") else "")
                made = "from other fields" if x.get("compute") else "from its lines" if x.get("rollup") else "from the chosen record" if x.get("take") else "by the system" if x.get("read_only") else "entered"
                rows.append([e, self.name(e), n, self.field(e, n), x.get("label_ar", ""), kind, "yes" if f.get("required") else "no", "yes" if f.get("unique") else "", f.get("to", ""), " ".join(map(str, f.get("values") or [])), f.get("default", ""), f.get("min", ""), f.get("max", ""), made, x.get("help", "")])
        return _csv(["Table", "Record", "Field", "Name", "Arabic name", "Type", "Required", "Unique", "Leads to", "Values", "Default", "Smallest", "Largest", "Comes from", "Explanation"], rows)

    def dropdowns(self) -> str:
        rows = []
        for e, t in self.tables.items():
            for n, f in t["fields"].items():
                x = self.texts.get(e, {}).get(n) or {}
                if f["type"] != "reference" or x.get("read_only"):
                    continue
                choices = x.get("choices") or {}
                rows.append([self.name(e), self.field(e, n), self.name(f["to"]), ", ".join(self.field(e, p) for p in x.get("filter_by") or {}) or "(independent)", ", ".join(f"{f['to']}.{c} = {e}.{p}" for p, c in (x.get("filter_by") or {}).items()), _conditions(choices.get("where"), lambda s: s.replace("_", " ")), "chosen values below it are cleared", "foreign key, and the same conditions when saving"])
        return _csv(["Form", "List", "Shows", "Depends on", "Key", "Offers only", "When the parent changes", "Server"], rows)

    def eligibility(self) -> str:
        """Who and what can be booked, and every reason against it."""
        rows = []
        for e, o in self.own.items():
            if e == ((self.bp.get("assistant") or {}).get("prepare") or {}).get("entity"):
                continue
            for b in o.get("bookings") or []:
                what = self.field(e, b["resource"])
                table = self.tables[e]["fields"][b["resource"]]["to"]
                for r in self.rules.values():
                    at = r["key"].split(".")
                    if at[0] == e and (f"{{{b['resource']}" in r["message"] or at[1] == b["resource"] or f"{b['resource']}" in r["text"].lower().split()):
                        rows.append([f"{self.name(e)}: {what}", table, r["id"], r["title"], r["text"], r["where"], r["message"], " ".join(r["tests"])])
        return _csv(["Choice", "Table", "Rule", "Condition", "What must be true", "Checked at", "Reason shown", "Tests"], rows)

    def dependents(self) -> str:
        rows = []
        for e, t in self.tables.items():
            for n, f in t["fields"].items():
                if f["type"] == "reference" and f.get("on_delete") == "cascade":
                    rules = [r["id"] for r in self.rules.values() if r["key"].split(".")[0] == e]
                    numbered = [x for x, v in self.texts.get(e, {}).items() if v.get("numbered") == n]
                    rows.append([self.name(f["to"]), self.name(e), f"{e}.{n}", "part of it, deleted with it", "numbered from 1 by " + numbered[0] if numbered else "", " ".join(rules)])
                elif f["type"] == "reference" and f.get("required") and (self.bp.get("workflows") and any(w["entity"] == f["to"] for _, w in self.flows)):
                    rules = [r["id"] for r in self.rules.values() if r["key"].split(".")[0] == e]
                    rows.append([self.name(f["to"]), self.name(e), f"{e}.{n}", "belongs to it, the parent cannot be deleted", "", " ".join(rules)])
        return _csv(["Record", "Its part", "Key", "Dependency", "Order", "Rules"], rows)

    def validation(self) -> str:
        rows = []
        for e, t in self.tables.items():
            for n, f in t["fields"].items():
                x = self.texts.get(e, {}).get(n) or {}
                if x.get("read_only") or x.get("compute") or x.get("rollup"):
                    continue
                checks = [c for c in ("required" if f.get("required") else "", f"at most {f['length']} characters" if f.get("length") and not f.get("values") else "", f"one of {', '.join(map(str, f['values']))}" if f.get("values") else "", f"from {f['min']}" if f.get("min") is not None else "",
                                      f"up to {f['max']}" if f.get("max") is not None else "", "only once" if f.get("unique") else "", f"an existing {self.name(f['to']).lower()}" if f.get("to") else "", "a real date" if f["type"] in ("date", "datetime") else "") if c]
                rows.append([self.name(e), self.field(e, n), "; ".join(checks) or "none", "page, server, database", ""])
            rows += [[self.name(e), r["title"].split(": ")[-1], r["text"], "server" + (", page before saving" if r["where"].endswith("saving") else ""), r["message"]] for r in self.rules.values() if r["key"].split(".")[0] == e]
        return _csv(["Record", "Field or rule", "Check", "Where", "Message"], rows)

    def api(self) -> str:
        out = ["# API", "REST with JSON. Every address below /api needs a session, except the sign-in. The complete machine-readable description is docs/openapi.json of the application.",
               "## Errors", _table(["Status", "Meaning"], [["400", "The request cannot be read"], ["401", "No session"], ["403", "The role does not permit it, or another person must do it"], ["404", "It does not exist or lies outside the limits of the person"], ["409", "Somebody else changed it, or the status does not permit the step"], ["422", "A value or a rule is not met; the answer names each field and each reason in both languages"], ["429", "Too many requests"]])]
        groups: dict[str, list[list[str]]] = {}
        for path, methods in (self.openapi.get("paths") or {}).items():
            for m, x in methods.items():
                groups.setdefault((x.get("tags") or ["other"])[0], []).append([m.upper(), f"`{path}`", x.get("summary", "")])
        for g, rows in groups.items():
            out += [f"## {self.name(g) if g in self.tables else g.replace('_', ' ').capitalize()}", _table(["Method", "Address", "What it does"], rows)]
        return "\n\n".join(out) + "\n"

    def screens(self) -> str:
        out = ["# Screens", "Every screen exists in all languages and themes, on phone, tablet and desktop, with a loading state, an empty state and messages for errors and success."]
        rows = [[i, n, ", ".join(s["id"] for s in self.stories if n in s.get("screens", []))] for i, n in enumerate(dict.fromkeys(x for s in self.stories for x in s.get("screens", [])), 1)]
        out += ["## Overview", _table(["No.", "Screen", "Stories"], rows), "## Work screens"]
        for d in self.bp.get("desks") or []:
            out += [f"### {d['label']} / {d.get('label_ar', '')}", d.get("note", ""), f"For: {self.who(d['roles'])}. Shows {self.name(d['entity']).lower()} where {_conditions(d.get('where'), lambda s: s.replace('sys_state', 'status').replace('_', ' '))}.",
                    f"Facts: {', '.join(self.field(d['entity'], f) for f in d.get('facts') or [])}. Lists: {', '.join(self.name(x['entity']) for x in d.get('show') or []) or 'none'}. Actions: {', '.join(a.replace('_', ' ') for a in d.get('actions') or []) or 'entry of a record'}."]
        for e, c in (self.bp.get("compose") or {}).items():
            out += [f"## Page for a complete {self.name(e).lower()}", "One page with sections; saving writes all parts together.", "\n".join(f"- {s.get('title') or s.get('label')}: {', '.join(self.field(e, f) for f in s.get('fields') or []) or 'lines'}" for s in c.get("sections") or (self.bp.get("screens", {}).get(e) or {}).get("sections") or [])]
        out.append("## Lists and forms")
        for e in self.tables:
            s = (self.bp.get("screens") or {}).get(e) or {}
            if not s.get("hidden"):
                out.append(f"- **{self.name(e)}**: list with {', '.join(self.field(e, c) for c in s.get('columns') or []) or 'all fields'}; created by {self.who((self.tables[e].get('access') or {}).get('create'))}")
        return "\n\n".join(x for x in out if x) + "\n"

    def strategy(self) -> str:
        kinds: dict[str, list[dict[str, Any]]] = {}
        for t in self.tests:
            kinds.setdefault(t["kind"], []).append(t)
        rows = [[k, len(v), sum((self.results.get(t["id"]) or {}).get("result") == "passed" for t in v), ", ".join(t["id"] for t in v)] for k, v in sorted(kinds.items())]
        return "\n\n".join(["# Test strategy", "Every test runs against the finished application with its real database. A test counts as passed only when it has run; the results are read from the file of the last run" + (f" ({self.tested_at})" if self.tested_at else "") + ".",
                            "## Levels", "- **Generated unit and API tests** check every table, field, right and step of the application after each generation.\n- **Checks of the story criteria** work like people with the roles: they plan, decide, sign in, record and correct.\n- **Browser tests** use the pages in both languages, in all themes and on a phone.\n- **Security, load and restore tests** run on a copy.",
                            "## Kinds", _table(["Kind", "Tests", "Passed", "Ids"], rows), "## Order", "A failure is corrected at its cause, the failed tests run again, and the whole set runs once more before the delivery. Critical and high defects block the delivery.",
                            "## Test data", "All people, plates and places of the tests are invented. Each test works on a day of its own, so that vehicles and drivers are free; several databases are used side by side.".replace("several", "two or more")]) + "\n"

    def cases(self) -> list[dict[str, Any]]:
        out = []
        known = {f"{s['id']}/{int(c['id'][3:])}": (s, c) for s in self.stories for c in s["acceptance_criteria"]}
        for t in self.tests:
            for i, ref in enumerate(t["covers"]):
                s, c = known[ref]
                out.append({"id": t["id"] + (f".{i + 1}" if i else ""), "story_id": s["id"], "criterion_id": c["id"], "title": t["title"] if not i else f"{t['title']} ({c['title']})", "type": KINDS.get(t["kind"], "functional"), "kind": t["kind"], "priority": s["priority"], "rules": c["rules"],
                            **({"scenarios": t["scenarios"]} if t.get("scenarios") else {}), "test_data": t.get("data") or {"people": "Demonstration accounts of the roles", "records": "Invented places, vehicles and drivers"},
                            "steps": t.get("steps") or [{"action": f"Prepare: {' '.join(s['preconditions'])}", "expected": "The data of the test exist and the accounts can sign in"}, {"action": t["title"], "expected": c["description"]}], "result": self._result([t["id"]])})
        return out

    def cases_text(self) -> str:
        rows = [[t["id"], t["title"], t["kind"], ", ".join(map(str, t.get("scenarios") or [])), ", ".join(t["covers"]), self._result([t["id"]])] for t in self.tests]
        return "\n\n".join(["# Test cases", _table(["Id", "Test", "Kind", "Mandatory scenario", "Criteria", "Result"], rows), "The steps of each case stand in test_cases.json."]) + "\n"

    def traceability(self) -> str:
        rows = []
        for s in self.stories:
            for c in s["acceptance_criteria"]:
                mine = [r for r in self.rules.values() if r["id"] in c["rules"]]
                rows.append([s["epic"], s["id"], s["title"], c["id"], c["title"], " ".join(c["rules"]), " / ".join(s.get("screens", [])), " ".join(s.get("entities", [])), "; ".join(dict.fromkeys(r["at"].split(";")[0] for r in mine)), " ".join(c["tests"]), self._result(c["tests"])])
        return _csv(["Epic", "Story", "Story title", "Criterion", "Criterion title", "Rules", "Screens", "Tables", "Implementation", "Tests", "Result"], rows)

    def stories_json(self) -> list[dict[str, Any]]:
        out = []
        for s in self.stories:
            s = {k: v for k, v in s.items() if k not in ("entities",)}
            s["acceptance_criteria"] = [{k: c[k] for k in ("id", "title", "description")} for c in s["acceptance_criteria"]]
            out.append(s | {"screen": (s.get("screens") or [""])[0]})
        return out


def main() -> None:
    a = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    for name in ("blueprint", "stories", "tests", "out"):
        a.add_argument(name, type=Path)
    a.add_argument("--openapi", type=Path)
    a.add_argument("--results", type=Path)
    given = a.parse_args()
    read = [json.loads(p.read_text(encoding="utf-8")) if p else None for p in (given.blueprint, given.stories, given.tests, given.openapi, given.results)]
    try:
        package = Package(*read)
    except NotComplete as e:
        raise SystemExit(f"Not written, {len(str(e).splitlines())} problems:\n{e}") from None
    given.out.write_bytes(package.zip())
    print(f"{given.out}: {len(package.files())} files, {len(package.stories)} stories, {len(package.rules)} rules, {len(package.tests)} tests")


if __name__ == "__main__":
    main()
