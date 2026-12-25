"""Renaming and removing in a blueprint: every place follows, records move, and nothing is opened by it."""

from __future__ import annotations

import copy
import json

import pytest

from aai.engineering import blueprint, datamodel
from aai.engineering import blueprint_edit as edit
from aai.generators import references

ALL = sorted(references.REFERENCES)


@pytest.mark.parametrize("name", ALL)
def test_every_table_field_and_role_can_get_another_name(name):
    """The strongest check: rename one after the other; the blueprint has no problem and renaming back gives the first text."""
    first = references.REFERENCES[name]()
    assert not blueprint.problems(first)
    entities = first["data_model"]["entities"]
    changes = [("entity", n, "") for n in entities] + [("field", f, n) for n, e in entities.items() for f in e["fields"]] + [("role", r["key"], "") for r in first["roles"]]
    for kind, old, entity in changes:
        now = edit.renamed(first, kind, old, "zz_other", entity=entity, base=first)
        assert blueprint.problems(now) == [], (kind, old, entity)
        back = edit.renamed(now, kind, "zz_other", old, entity=entity, base=first)
        assert json.dumps(back, sort_keys=True) == json.dumps(first, sort_keys=True), (kind, old, entity)
        if kind != "role":
            plan = datamodel.migration(first["data_model"], now["data_model"], "postgresql")
            assert not plan["loses"], (kind, old, plan["loses"])


@pytest.mark.parametrize("name", ALL)
def test_what_is_removed_leaves_only_problems_that_are_named(name):
    first = references.REFERENCES[name]()
    kept = json.dumps(first, sort_keys=True)
    for n in first["data_model"]["entities"]:
        now, also = edit.removed(first, "entity", n)
        assert n not in now["data_model"]["entities"] and isinstance(also, list)
        text = blueprint.problems(now)
        assert all(p.startswith(("business_rules", "workflows")) for p in text), text  # a condition is for a person to decide
        for f in first["data_model"]["entities"][n]["fields"]:
            if len(first["data_model"]["entities"][n]["fields"]) > 1:
                now, _ = edit.removed(first, "field", f, entity=n)
                assert all(p.startswith(("business_rules", "workflows")) for p in blueprint.problems(now)), (n, f)
    assert json.dumps(first, sort_keys=True) == kept, "the given blueprint is not touched"


def test_removing_a_role_opens_nothing():
    first = references.REFERENCES["hrms"]()
    now, also = edit.removed(first, "role", "hr_officer")
    assert now["fields"]["employee"]["salary"]["read_roles"] == ["hr_officer"] and any("salary" in a for a in also)
    assert any("hr_officer" in p for p in blueprint.problems(now)), "the check names the place that needs another role"
    assert "hr_officer" not in now["data_model"]["entities"]["employee"]["access"]["read"]


def test_a_new_name_is_checked():
    first = references.REFERENCES["hrms"]()
    for kind, old, new, entity in (("entity", "employee", "country", ""), ("entity", "employee", "Not Good", ""), ("entity", "nobody", "x", ""),
                                   ("field", "code", "email", "employee"), ("role", "manager", "employee", "")):
        with pytest.raises(edit.EditError):
            edit.renamed(first, kind, old, new, entity=entity)
    small = copy.deepcopy(first)
    small["data_model"]["entities"] = {"country": small["data_model"]["entities"]["country"]}
    with pytest.raises(edit.EditError):
        edit.removed(small, "entity", "country")
