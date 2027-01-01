"""In a real browser: a project out of one AAI and into another one, with the buttons of the page."""

import threading
import time

import pytest

from test_transfer import other  # noqa: F401 - fixture
from test_ui_browser import BY, app, browser, go, page, ui  # noqa: F401 - fixtures


@pytest.fixture
def second(other):  # noqa: F811
    """The other computer, with its own AAI."""
    import uvicorn

    from aai.web.server import create_app
    other.users.create("boss", ui.PW, roles=["administrator"], projects=["*"])
    other.orchestrator.create_project(name="Local", created_by="boss")
    server = uvicorn.Server(uvicorn.Config(create_app(other, start_workers=False), host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield other, f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join(10)


def test_out_of_one_computer_and_into_another(app, page, browser, second, tmp_path):  # noqa: F811
    f, (there, address) = app[0], second
    pid = f.db.one("SELECT id FROM projects ORDER BY id")["id"]
    f.orchestrator.workspace(pid).mkdir(parents=True, exist_ok=True)
    (f.orchestrator.workspace(pid) / "app.py").write_text("print(1)")
    go(page, "transfer")
    page.select_option(BY("project-picker"), str(pid))
    page.click(BY("tf-make"))
    with page.expect_download() as d:
        page.click(BY("tf-download"))
    file = tmp_path / d.value.suggested_filename
    d.value.save_as(file)
    assert file.name.startswith(f"AAI_Project_{pid}_")
    name = f.orchestrator.project(pid)["name"]

    context = browser.new_context()
    p = context.new_page()
    try:
        p.goto(address)
        p.fill(BY("login-username"), "boss")
        p.fill(BY("login-password"), ui.PW)
        p.click(BY("login-submit"))
        p.wait_for_selector(BY("nav-transfer"), state="attached")
        go(p, "transfer")
        bad = tmp_path / "other.zip"
        bad.write_bytes(b"no")
        p.set_input_files(BY("tf-file"), bad)
        p.click(BY("tf-check"))
        p.wait_for_selector(BY("tf-error"))
        p.set_input_files(BY("tf-file"), file)
        p.click(BY("tf-check"))
        p.wait_for_selector(BY("tf-found"))
        assert name in p.inner_text(BY("tf-found")) and p.input_value(BY("tf-name")) == name
        p.fill(BY("tf-name"), "Local")
        p.click(BY("tf-start"))
        assert "already exists" in p.inner_text(BY("tf-error"))
        p.fill(BY("tf-name"), "Arrived")
        p.click(BY("tf-start"))
        p.wait_for_selector(BY("tf-done"))
        assert p.locator(BY("tf-numbers")).count() == 1  # project 1 was in use there
        p.click(BY("tf-open"))
        p.locator(BY("project-summary"), has_text="Arrived").wait_for()  # the name is also in lists that are not visible
    finally:
        context.close()
    new = there.db.one("SELECT id FROM projects WHERE name='Arrived'")["id"]
    assert (there.orchestrator.workspace(new) / "app.py").read_text() == "print(1)"
