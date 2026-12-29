"""In a real browser: business rules from the editor to the decision."""

import os

from test_ui_browser import BY, app, browser, go, page  # noqa: F401 - fixtures
from test_ui_projects import choose


def test_a_rule_is_written_checked_tried_and_kept(app, page):  # noqa: F811
    f = app[0]
    choose(page, 2)
    go(page, "rules")
    page.click(BY("rule-new"))
    page.fill(BY("rule-key"), "BR-UI-1")
    page.fill(BY("rule-name"), "Seats")
    page.fill(BY("rule-description"), "No more people than seats")
    page.click(BY("rule-add-field"))
    for i, name in enumerate(["ui_people", "ui_seats"]):
        page.locator(BY("rule-inputs") + " [data-k=name]").nth(i).fill(name)
    page.locator(BY("rule-conditions") + " [data-k=field]").fill("ui_people")
    page.locator(BY("rule-conditions") + " [data-k=op]").select_option(">")
    page.locator(BY("rule-conditions") + " [data-k=right]").fill("ui_seats")
    page.click(BY("rule-check"))
    page.wait_for_selector(BY("rule-problems"))  # a refusal needs a message for the user
    page.fill(BY("rule-message"), "Not enough seats")
    page.click(BY("rule-check"))
    page.wait_for_selector(BY("rule-cases"))
    page.click(BY("rule-advanced"))
    assert '"other": "ui_seats"' in page.input_value(BY("rule-json"))
    page.click(BY("rule-simple"))
    page.click(BY("rule-save"))
    page.wait_for_selector(BY("rule-edit-BR-UI-1"))
    assert "ui_people > ui_seats" in page.inner_text(BY("rules-table"))
    page.fill(BY("try-ui_people"), "51")
    page.fill(BY("try-ui_seats"), "50")
    page.click(BY("try-run"))
    page.wait_for_selector(BY("try-answer") + " .pill")
    assert page.get_attribute(BY("try-answer") + " .pill", "data-status") == "deny"
    assert "Not enough seats" in page.inner_text(BY("try-answer"))
    page.click(BY("rule-edit-BR-UI-1"))  # opens with what was saved
    assert page.locator(BY("rule-conditions") + " [data-k=right]").input_value() == "ui_seats"
    if os.environ.get("AAI_SHOT"):
        page.screenshot(path=os.environ["AAI_SHOT"])
    page.click(BY("dialog-close"))
    rid = f.db.one("SELECT id FROM business_rules WHERE rule_key='BR-UI-1'")["id"]
    assert page.locator(BY(f"rule-approve-{rid}")).count() == 0  # only an analyst or product owner decides
    assert page.locator(BY(f"rule-reject-{rid}")).count() == 1


def test_a_data_model_is_written_checked_and_renamed(app, page):  # noqa: F811
    f = app[0]
    choose(page, 2)
    go(page, "datamodel")
    page.click(BY("model-new"))
    page.fill(BY("model-name"), "Trips")
    page.fill(BY("entity-name"), "bus")
    page.fill(BY("entity-fields") + " [data-k=name]", "plate")
    page.fill(BY("entity-fields") + " [data-k=size]", "5000")
    page.click(BY("model-check"))
    page.wait_for_selector(BY("model-problems"))  # too long
    page.fill(BY("entity-fields") + " [data-k=size]", "12")
    page.check(BY("entity-fields") + " [data-k=required]")
    page.click(BY("add-entity"))
    trip = page.locator(BY("entity")).nth(1)
    trip.locator(BY("entity-name")).fill("trip")
    trip.locator("[data-k=name]").fill("bus")
    trip.locator("[data-k=type]").select_option("reference")
    trip.locator("[data-k=size]").fill("bus")
    page.click(BY("model-save"))
    page.wait_for_selector(BY("model-proof") + "[data-ok=true]")
    assert page.locator(BY("model-drawing") + " rect").count() == 2 and "-> bus" in page.inner_text(BY("model-dictionary"))
    mid = f.models.versions(2, "data_model")[0]["id"]
    f.models.decide(mid, "approved", by="somebody")
    page.reload()
    page.click(BY("model-edit"))
    page.locator(BY("entity-name")).first.fill("vehicle")
    page.locator(BY("entity-fields") + " [data-k=name]").first.fill("number_plate")
    page.click(BY("model-save"))
    page.wait_for_selector(BY("script-from") + " option:nth-child(2)", state="attached")
    new = f.models.get(f.models.versions(2, "data_model")[0]["id"])["body"]["entities"]
    assert new["vehicle"]["was"] == "bus" and new["vehicle"]["fields"]["number_plate"]["was"] == "plate" and new["trip"]["fields"]["bus"]["to"] == "vehicle"
    page.click(BY("model-edit"))  # renamed again in the same draft: it still knows the approved name
    page.locator(BY("entity-name")).first.fill("coach")
    page.locator(BY("entity-fields") + " [data-k=name]").first.fill("sign")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/models")):
        page.click(BY("model-save"))
    new = f.models.get(f.models.versions(2, "data_model")[0]["id"])["body"]["entities"]
    assert new["coach"]["was"] == "bus" and new["coach"]["fields"]["sign"]["was"] == "plate"
    page.wait_for_selector(BY("model-dialog"), state="detached")
    page.select_option(BY("script-from"), index=1)
    with page.expect_download() as got:
        page.click(BY("script-download"))
    assert got.value.suggested_filename == "main_v2_sqlite.zip"


def test_a_workflow_is_written_and_tried(app, page):  # noqa: F811
    choose(page, 2)
    go(page, "flows")
    page.click(BY("model-new"))
    page.fill(BY("model-key"), "trip")
    page.fill(BY("model-name"), "Trip")
    page.fill(BY("flow-initial"), "draft")
    page.fill(BY("flow-states") + " [data-k=name]", "draft")
    page.click(BY("add-state"))
    page.locator(BY("flow-states") + " [data-k=name]").nth(1).fill("approved")
    page.locator(BY("flow-states") + " [data-k=final]").nth(1).check()
    for k, v in {"name": "submit", "from": "draft", "to": "approved", "roles": "employee", "approvals": "manager, 2 finance"}.items():
        page.fill(BY("flow-transitions") + f" [data-k={k}]", v)
    page.click(BY("model-save"))
    page.wait_for_selector(BY("flow-trial"))
    assert "2 x finance" in page.inner_text(BY("flow-matrix"))

    def step(action, person, roles):
        page.fill(BY("step-person"), person)
        page.fill(BY("step-roles"), roles)
        page.select_option(BY("step-action"), action)
        with page.expect_response(lambda r: r.url.endswith("/step")):
            page.click(BY("step-do"))
    page.wait_for_selector(BY("step-state"))
    step("submit", "ali", "employee")
    step("approve", "ali", "manager")
    page.wait_for_selector(BY("step-refused"))
    for person, role in (("mia", "manager"), ("fay", "finance"), ("fred", "finance")):
        step("approve", person, role)
    page.wait_for_function("() => document.querySelector('[data-testid=step-state]').textContent === 'approved'")


def test_the_requirements_page_names_what_is_open(app, page):  # noqa: F811
    choose(page, 1)
    go(page, "requirements")
    page.wait_for_selector(BY("req-contradictory"))
    assert "45 against 50" in page.inner_text(BY("req-contradictory"))
    assert "Not executed" in page.inner_text(BY("trace-table")) and "Booking.java" in page.inner_text(BY("trace-table"))
