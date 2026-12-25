"""The MCP gateway: protocol of 2026-07-28 and the older handshake, levels, refusals, the end of an access, and the record of actions."""

import json

import pytest
from fastapi.testclient import TestClient

from aai.integrations.gateway import MODERN
from aai.web.server import create_app
from test_api import login

META = "io.modelcontextprotocol/"


@pytest.fixture
def setup(factory):
    pid = factory.orchestrator.create_project(name="Gateway", created_by="admin")
    ws = factory.orchestrator.workspace(pid)
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "app.py").write_text("def total(a, b):\n    return a + b\n")
    (ws / ".env").write_text("DB_PASSWORD=hunter2secret\n")
    factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"], projects=["*"])
    client = TestClient(create_app(factory, start_workers=False))
    login(client, "admin", "Adm1n!Passw0rd")
    return factory, client, pid, ws


def access(client, pid, level):
    r = client.post(f"/api/projects/{pid}/gateway", json={"name": f"editor {level}", "level": level, "days": 7})
    assert r.status_code == 200, r.text
    return r.json()


def ask(client, token, method, params=None, *, headers=None, meta=True):
    params = dict(params or {})
    h = {"Authorization": f"Bearer {token}", "MCP-Protocol-Version": MODERN, "Mcp-Method": method}
    if method == "tools/call":
        h["Mcp-Name"] = params["name"]
    if meta:
        params["_meta"] = {META + "protocolVersion": MODERN, META + "clientCapabilities": {}}
    return client.post("/mcp", content=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}), headers={**h, **(headers or {})})


def tool(client, token, name, **arguments):
    r = ask(client, token, "tools/call", {"name": name, "arguments": arguments}).json()["result"]
    return not r["isError"], r["content"][0]["text"]


def test_present_protocol(setup):
    _f, client, pid, _ws = setup
    token = access(client, pid, "read")["token"]
    found = ask(client, token, "server/discover").json()["result"]
    assert MODERN in found["supportedVersions"] and found["resultType"] == "complete" and "tools" in found["capabilities"]
    listed = ask(client, token, "tools/list").json()["result"]
    assert {"ttlMs", "cacheScope"} <= set(listed)
    names = [t["name"] for t in listed["tools"]]
    assert names == sorted(names) and "read_file" in names and not {"write_file", "run_command", "delete_file"} & set(names)
    for bad, code, status in (({"MCP-Protocol-Version": "1900-01-01"}, -32020, 400), ({"Mcp-Method": "tools/call"}, -32020, 400)):
        r = ask(client, token, "tools/list", headers=bad)
        assert (r.status_code, r.json()["error"]["code"]) == (status, code)
    old = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": {META + "protocolVersion": "1900-01-01"}}},
                      headers={"Authorization": f"Bearer {token}", "MCP-Protocol-Version": "1900-01-01"})
    assert old.json()["error"]["code"] == -32022 and MODERN in old.json()["error"]["data"]["supported"]
    assert ask(client, token, "resources/list").status_code == 404
    assert client.get("/mcp").status_code == 405


def test_older_programs_start_with_a_handshake(setup):
    _f, client, pid, _ws = setup
    h = {"Authorization": f"Bearer {access(client, pid, 'read')['token']}"}
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}}, headers=h)
    assert r.json()["result"]["protocolVersion"] == "2025-06-18"
    assert client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=h).status_code == 202
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "read_file", "arguments": {"path": "app.py"}}},
                    headers={**h, "MCP-Protocol-Version": "2025-06-18"})
    assert "return a + b" in r.json()["result"]["content"][0]["text"]


def test_levels_refusals_and_the_record(setup):
    f, client, pid, ws = setup
    read, write, run = (access(client, pid, x)["token"] for x in ("read", "write", "run"))
    assert tool(client, read, "read_file", path="app.py")[0]
    for path in (".env", "../other/x.txt", "/etc/passwd"):
        ok, text = tool(client, read, "read_file", path=path)
        assert not ok and "hunter2" not in text
    assert not tool(client, read, "write_file", path="a.py", content="x = 1\n")[0] and not (ws / "a.py").exists()
    assert tool(client, write, "write_file", path="a.py", content="x = 1\n")[0] and (ws / "a.py").read_text() == "x = 1\n"
    assert not tool(client, write, "run_command", argv=["python", "-c", "print(1)"])[0]
    ok, text = tool(client, run, "run_command", argv=["python", "-c", "print(6 * 7)"])
    assert ok and "42" in text
    assert not tool(client, run, "run_command", argv=["bash", "-c", "id"])[0]
    for name in ("delete_file", "delegate", "record_decision", "email_send"):
        assert not tool(client, run, name, path="a.py")[0]
    done = client.get(f"/api/actions?project_id={pid}").json()
    assert {(a["actor"], a["action"], a["result"]) for a in done} >= {
        ("gateway:editor write", "write_file", "ok"), ("gateway:editor run", "run_command", "ok"), ("gateway:editor run", "run_command", "refused"),
        ("gateway:editor read", "write_file", "refused"), ("gateway:editor read", "read_file", "refused"), ("gateway:editor run", "delete_file", "refused")}
    assert next(a for a in done if a["action"] == "write_file" and a["result"] == "ok")["files"] == ["a.py"]
    assert any("print(6 * 7)" in a["command"] for a in done)
    before = [c for c in f.orchestrator.services["checkpoints"].list(pid) if c["label"].startswith("Before changes by editor write")]
    assert len(before) == 1  # the way back


def test_no_way_in_without_a_valid_access(setup):
    f, client, pid, _ws = setup
    given = access(client, pid, "run")
    assert given["token"] not in json.dumps(f.db.query("SELECT * FROM gateway_access"))
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401  # a signed-in browser is not enough
    assert ask(client, given["token"], "tools/list", headers={"Origin": "http://evil.example"}).status_code == 403
    f.orchestrator.set_kill_switch(True, "admin")
    assert "paused" in tool(client, given["token"], "read_file", path="app.py")[1]
    f.orchestrator.set_kill_switch(False, "admin")
    f.db.execute("INSERT INTO tasks (project_id, title, agent_id, status, created_by, created_at) VALUES (?,?,?,?,?,?)", (pid, "t", "x", "running", "admin", "2026-01-01"))
    assert "changing this project now" in tool(client, given["token"], "write_file", path="b.py", content="y = 2\n")[1]
    assert client.post(f"/api/projects/{pid}/gateway/{given['id']}/end").status_code == 200
    assert ask(client, given["token"], "tools/list").status_code == 401
    late = access(client, pid, "read")
    f.db.execute("UPDATE gateway_access SET expires_at='2020-01-01T00:00:00+00:00' WHERE id=?", (late["id"],))
    assert ask(client, late["token"], "tools/list").status_code == 401
    assert client.get(f"/api/projects/{pid}/gateway").json()[0]["status"] == "ended"
