"""The UI kit: colours people can read, reference screens that fit the kit, patterns for the agents and the look of generated applications."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from aai import generators, ui_kit
from aai.agents.catalog import UI_AGENTS, default_catalog
from aai.engineering import blueprint
from aai.generators import definition
from aai.generators.references import REFERENCES
from aai.harness import ui_tools
from aai.harness.tools import ToolContext, builtin_registry
from aai.harness.policy import Policy
from aai.pipeline import blueprints
from aai.ui_kit import design

ROOT = Path(__file__).resolve().parents[1]
CSS = (ui_kit.HERE / "aai-ui.css").read_text(encoding="utf-8")
PAGES = sorted(ui_kit.EXAMPLES.glob("*.html"))


def test_every_look_and_every_brand_colour_can_be_read_in_all_three_themes():
    for domain, d in design.DOMAINS.items():
        assert len({x["primary"] for x in d["looks"]}) == 3
        for look in range(3):
            assert design.problems(design.system("Any", domain, {"look": look})) == [], (domain, look)
    for colour in ("#ffffff", "#000000", "#ffee00", "#00ff00", "#ff0000", "#0000ff", "#808080"):
        s = design.system("Any", "general", {"primary_color": colour, "accent_color": colour})
        assert design.problems(s) == [] and tuple(s["themes"]) == design.THEMES, colour


def test_the_words_of_an_application_choose_its_look_and_two_applications_differ():
    looks = {n: generators.look(make()) for n, make in REFERENCES.items()}
    assert looks["hrms"]["domain"] == "hr" and looks["procurement"]["domain"] == "erp"
    assert len({(s["primary"], s["corners"]) for s in looks.values()}) == len(looks)
    assert design.choose("Hospital with patients, wards and doctors") == "healthcare" and design.choose("") == "general"


def test_a_wrong_answer_of_the_model_harms_nothing():
    for reply in ({}, None, [], "x", {"domain": "space", "look": 9, "theme": "pink"}, {"domain": 4, "look": True, "navigation": ["side"]}):
        got = design.answer(reply, "bus fleet and trips")
        assert got["domain"] == "transport" and set(got) == {"domain"}, reply
    good = design.answer({"domain": " Banking ", "look": 2, "theme": "premium", "density": "compact", "reason": "Tellers  read\namounts."}, "")
    assert good == {"domain": "banking", "look": 2, "theme": "premium", "density": "compact", "reason": "Tellers read amounts."}
    asked = design.question("Fleet", "trips " * 2000)
    assert len(asked) < 9000 and all(k in asked for k in design.DOMAINS)


@pytest.mark.parametrize("state,tone", [("approved", "good"), ("pending_approval", "warn"), ("Rejected", "bad"), ("draft", ""), ("unpaid", ""), ("inactive", ""), ("under review", "warn"),
                                        ("in_progress", "warn"), ("Not approved", ""), ("paid", "good")])
def test_a_state_gets_the_colour_of_its_meaning(state, tone):
    assert design.tone(state) == tone


def test_the_reference_screens_are_up_to_date_and_use_only_the_kit(tmp_path):
    before = {p.name: p.read_bytes() for p in ui_kit.EXAMPLES.iterdir()}
    made = subprocess.run([sys.executable, "tools/ui_examples.py", str(tmp_path)], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert made.returncode == 0, made.stderr
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before, "run python tools/ui_examples.py"
    known = set(re.findall(r"\.([a-zA-Z][\w-]*)", CSS)) | {"turn", "start"}
    for page in PAGES:
        html = page.read_text(encoding="utf-8")
        used = {c for v in re.findall(r'class="([^"]*)"', html) for c in v.split()}
        assert not used - known, (page.name, used - known)
        assert "http://" not in html.replace("http://www.w3.org", "") and "https://" not in html, "the kit works without the internet"
        assert "Sample data" in html or page.name == "sign-in.html", page.name


def test_the_kit_has_no_colour_of_its_own_and_no_left_or_right():
    rules = CSS.split("/* ---------- Icons")[0]
    assert not re.search(r"(?:margin|padding|border)-(?:left|right)\b|text-align:\s*(?:left|right)", rules)
    named = {re.sub(r"\{.*", "", line).strip()[:60] for line in rules.splitlines() if re.search(r"#[0-9a-f]{3,8}\b", line) and "swatch" not in line and "@media print" not in line}
    assert not named, named


def test_a_page_in_one_file_gets_only_the_rules_it_needs():
    html = '<body><button class="btn primary">Save</button></body>'
    css = ui_kit.used(CSS, html)
    assert ".btn.primary {" in css and ".board" not in css and ".i-bus" not in css and len(css) < len(CSS) / 4
    assert css.count("{") == css.count("}") and "@media (max-width: 44rem)" in ui_kit.used(CSS, html + '<table class="cards"></table>')


def test_agents_look_up_one_pattern_and_install_the_kit_with_the_approved_look(tmp_path):
    docs = tmp_path / "docs/aai"
    (docs / "design_inputs").mkdir(parents=True)
    (docs / "REQUIREMENTS.md").write_text("# Ward Office\n\nA hospital registers patients.\n", encoding="utf-8")
    (docs / "design_inputs/THEME.json").write_text('{"primary_color": "#0a5c36", "organization": "Sample"}', encoding="utf-8")
    ctx = ToolContext(Policy(tmp_path, ui_tools.NAMES))
    reg = builtin_registry()
    listed = reg.execute(ctx, "ui_pattern", {})
    assert listed.ok and "Hospital" in listed.output and "data-table:" in listed.output
    one = reg.execute(ctx, "ui_pattern", {"name": "Data table"})
    assert one.ok and "<table" in one.output and len(one.output) < 7000
    assert not reg.execute(ctx, "ui_pattern", {"name": "hologram"}).ok
    done = reg.execute(ctx, "ui_kit_install", {"folder": "public/ui"})
    assert done.ok and "#0a5c36" in (tmp_path / "public/ui/DESIGN_SYSTEM.md").read_text(encoding="utf-8")
    assert (tmp_path / "public/ui/fonts/plex-arabic-400.woff2").read_bytes()[:4] == b"wOF2" and (tmp_path / "public/ui/kit.js").is_file()
    assert not reg.execute(ctx, "ui_kit_install", {"folder": "../outside"}).ok
    agents = default_catalog()
    assert all(ui_tools.NAMES <= set(agents[a]["tools"]) for a in UI_AGENTS) and "ui_kit_install" not in agents["code_review"]["tools"]


def test_the_approved_design_reaches_the_blueprint_and_the_application(tmp_path):
    docs = tmp_path / "docs/aai"
    (docs / "design_inputs").mkdir(parents=True)
    (docs / "design_screens.json").write_text('{"direction": {"domain": "hr", "look": 0, "bad": 1}, "look": {"theme": "premium", "navigation": "top"}}', encoding="utf-8")
    (docs / "design_inputs/THEME.json").write_text('{"primary_color": "#123456", "logo": "x.png"}', encoding="utf-8")
    bp = REFERENCES["hrms"]()
    bp["design"] = blueprints._design(tmp_path)
    assert bp["design"] == {"domain": "hr", "look": 0, "primary_color": "#123456", "theme": "premium", "navigation": "top"} and not blueprint.problems(bp)
    files = generators.generate(bp, "laravel")["files"]
    look = files["frontend/src/look.ts"].decode()
    assert '"navigation": "top"' in look and '"theme": "premium"' in look and "{{" not in look
    assert "[data-theme='premium']" in files["frontend/src/theme.css"].decode() and "#123456" in files["docs/DESIGN_SYSTEM.md"].decode()
    assert {"frontend/src/kit.css", "frontend/src/fonts/plex-latin-400.woff2", "frontend/src/fonts/LICENSE.txt"} <= set(files)
    bp["design"] = {"primary_color": "red"}
    assert blueprint.problems(bp), "a wrong colour is refused"


def test_the_first_page_counts_real_records_and_only_for_those_who_may_read_them():
    for make in REFERENCES.values():
        app = definition.define(make())
        on_top = [r for r in app["reports"].values() if r["dashboard"]]
        assert 3 <= sum(r["chart"] == "figure" for r in on_top) <= 4 and any(r["group_by"] == "sys_state" for r in on_top)
        for key, r in app["reports"].items():
            if key.endswith(("_total", "_states")) and r["measure"] == "count" and not r["where"]:
                assert r["roles"] == app["entities"][r["entity"]]["access"]["read"] or key in {x["key"] for x in make()["reports"]}
