"""The load test page and the records of repairs, with files as JMeter and the delivery write them."""

import json

from test_ui_browser import BY, app, browser, go, page  # noqa: F401 - fixtures
from test_ui_projects import choose

from aai.integrations.loadtest import parse_jtl, summarize
from aai.pipeline import repairs
from aai.quality import performance


def test_the_graphs_table_and_files_of_a_load_test(app, page):  # noqa: F811
    f, base, _ids = app
    folder = f.orchestrator.workspace(1) / performance.REPORTS
    folder.mkdir(parents=True, exist_ok=True)
    jtl = folder / "20261225-101500-jmeter-spike.jtl"
    rows = [f"{1_700_000_000_000 + i * 250},{20 + i % 7 * 10},read,{'500' if i == 50 else '200'},{'false' if i == 50 else 'true'},{5 + (i > 40) * 45}" for i in range(120)]
    jtl.write_text("timeStamp,elapsed,label,responseCode,success,allThreads\n" + "\n".join(rows) + "\n", encoding="utf-8")
    res = summarize(*parse_jtl(jtl), p95_ms_max=2000, error_rate_max=0.01, engine="jmeter") | {"profile": "spike", "question": "Does it recover?", "started": "20261225-101500", "timeline": performance.timeline(jtl), "jtl": f"{performance.REPORTS}/{jtl.name}"}
    (folder / jtl.with_suffix(".json").name).write_text(json.dumps(res), encoding="utf-8")
    go(page, "performance")
    choose(page, 1)
    page.wait_for_selector(BY("pf-result"))
    assert page.locator(BY("pf-graphs") + " polyline").count() == 4 and "50" in page.inner_text(BY("pf-graphs"))
    page.focus(BY("pf-graphs"))
    page.keyboard.press("ArrowRight")
    assert "5 · 0 s" in page.inner_text(BY("pf-graphs"))
    assert page.locator(BY("pf-points") + " tbody tr").count() >= 25 or page.locator(BY("pf-points")).count() == 1
    with page.expect_download() as got:
        page.click(BY("pf-jtl"))
    assert got.value.suggested_filename == jtl.name
    assert page.locator(BY("pf-run-load")).is_disabled() and page.locator(BY("pf-not-possible")).count() == 1  # no test server here
    for bad in ("..%2F..%2F..%2Fsecret.json", ".20261225-101500-jmeter-spike.properties", "20261225-101500-jmeter-none.json"):
        assert page.request.get(f"{base}/api/projects/1/performance/reports/{bad}").status == 404


def test_a_delivery_shows_what_was_repaired(app, page):  # noqa: F811
    f, _base, ids = app
    row = f.db.one("SELECT context FROM pipelines WHERE id=?", (ids["pipeline"],))
    ctx = json.loads(row["context"] or "{}")
    ctx["fix_cycles"] = 1
    repairs.begin(ctx, "app_test", "US-1: test_booking failed: 45 is not refused", 5)
    repairs.patched(ctx, {"task": 9, "summary": "The limit was off by one.", "agent": "coder", "status": "succeeded", "verification": "ok"},
                    {"files": ["src/booking.py"], "checkpoint": "abc123", "added": 1, "removed": 1, "example": ""})
    f.db.execute("UPDATE pipelines SET context=? WHERE id=?", (json.dumps(ctx), ids["pipeline"]))
    go(page, f"pipeline/{ids['pipeline']}")
    page.wait_for_selector(BY("pipeline-repairs"))
    text = page.inner_text(BY("pipeline-repairs"))
    assert all(x in text for x in ("US-1", "test_booking", "off by one", "coder", "src/booking.py", "abc123", "attempt 1 of 5"))
