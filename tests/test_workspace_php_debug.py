"""Stop a PHP application at a line, with the real Xdebug."""

import threading

import httpx
import pytest

from aai.workspace import debuggers
from test_workspace_jobs import ended, jobs, paused, put, until  # noqa: F401

pytestmark = pytest.mark.skipif(bool(debuggers.missing("php")), reason="needs PHP with Xdebug")

ORDER = """<?php
class Order
{
    private array $lines = [];

    public function add(string $name, float $price): void
    {
        $this->lines[] = ['name' => $name, 'price' => $price];
    }

    public function total(float $discount): float
    {
        $sum = 0;
        foreach ($this->lines as $line) {
            $sum += $line['price'];
        }
        return $sum - $discount;
    }
}
"""
INDEX = """<?php
require __DIR__ . '/../src/Order.php';
$order = new Order();
$order->add('Ticket', 12.5);
$total = $order->total(2);
echo "total $total";
"""


def test_php_application_stops_at_a_line_for_every_request(jobs):  # noqa: F811
    put(jobs.ws, "composer.json", "{}")
    put(jobs.ws, "src/Order.php", ORDER)
    put(jobs.ws, "public/index.php", INDEX)
    put(jobs.ws, "docs/aai/run.json", '{"start": ["php", "-S", "127.0.0.1:{port}", "-t", "public"]}')
    assert jobs.options(1)["debug_test"] and jobs.options(1)["debug_app"] and not jobs.options(1)["debug_missing"]
    job = jobs.get(jobs.start(1, "debug_app", actor="u", breakpoints=[{"file": "src/Order.php", "line": 17}])["id"])
    url = until(job, lambda v: "started" in v["output"])["url"]

    said = []

    def visit():
        try:
            said.append(httpx.get(url, timeout=30, trust_env=False).text)
        except httpx.HTTPError:
            said.append("")  # the application was stopped
    person = threading.Thread(target=visit)
    person.start()
    v = until(job, paused(17))
    stack = v["stopped"]["stack"]
    assert [(f["file"], f["line"], f["ours"]) for f in stack] == [("src/Order.php", 17, True), ("public/index.php", 5, True)]
    values = {x["name"]: x["value"] for x in v["stopped"]["variables"]}
    assert values["$sum"] == "12.5" and values["$discount"] in ("2", "2.0") and "lines" in " ".join(values), values
    job.act("eval", text="count($this->lines) + 1")
    assert until(job, lambda v: v["values"])["values"][-1]["value"] == "2"
    job.act("eval", text="nothing(")
    assert "error" in until(job, lambda v: len(v["values"]) == 2)["values"][-1]["value"].lower()
    job.act("frame", at=1)
    v = until(job, lambda v: v["phase"] == "paused" and v["stopped"]["frame"] == 1)
    assert "$order" in {x["name"] for x in v["stopped"]["variables"]}
    job.act("eval", text="$order->lines")
    assert until(job, lambda v: len(v["values"]) == 3)["values"][-1]["value"] == '[array(2)]'
    job.act("out")
    v = until(job, lambda v: v["phase"] == "paused" and v["stopped"]["stack"][0]["file"] == "public/index.php")
    job.act("break", file="public/index.php", line=6)
    if v["stopped"]["stack"][0]["line"] != 6:  # Xdebug may show the end of the call or the next line
        job.act("continue")
        until(job, paused(6))
    job.act("clear", file="src/Order.php", line=17)
    job.act("continue")
    person.join(20)
    assert said == ["total 10.5"]
    person = threading.Thread(target=visit)  # the next request stops again, at the line that is left
    person.start()
    until(job, paused(6))
    job.act("next")
    job.stop()
    assert until(job, ended)["status"] == "stopped"


def test_php_steps_over_the_code_of_packages(jobs):  # noqa: F811
    put(jobs.ws, "composer.json", "{}")
    put(jobs.ws, "vendor/autoload.php", "<?php\n")
    put(jobs.ws, "vendor/lib.php", "<?php\nfunction each_one($f) {\n    $f(1);\n    return 2;\n}\n")
    put(jobs.ws, "app.php", "<?php\nrequire 'vendor/lib.php';\n$a = each_one(function ($x) {\n    echo $x;\n});\necho $a;\n")
    put(jobs.ws, "docs/aai/run.json", '{"start": ["php", "app.php"]}')
    job = jobs.get(jobs.start(1, "debug_app", actor="u", breakpoints=[{"file": "app.php", "line": 4}])["id"])
    until(job, paused(4))
    job.act("clear", file="app.php", line=4)
    job.act("next")
    v = until(job, lambda v: v["phase"] == "paused" and v["stopped"]["stack"][0]["line"] != 4)
    if v["stopped"]["stack"][0]["line"] == 5:  # the end of the function
        job.act("next")
        v = until(job, lambda v: v["phase"] == "paused" and v["stopped"]["stack"][0]["line"] != 5)
    assert v["stopped"]["stack"][0]["file"] == "app.php", v
    job.act("continue")
    v = until(job, ended)
    assert v["status"] == "succeeded" and "12" in v["output"], v
