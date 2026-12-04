"""Security scanning with triage that survives re-scans, the defect register, and the quality API pages."""

from __future__ import annotations

import sys
from pathlib import Path

from conftest import act

PY = Path(sys.executable).name

VULN_JAVA = '''public class Repo {
  String find(String id) {
    String sql = "SELECT * FROM users WHERE id = " + id;
    return jdbc.queryForObject(sql);
  }
  String password = "Sup3rSecretValue";
}
'''
VULN_PY = "import os, hashlib\nos.system('ping ' + host)\nh = hashlib.md5(pw).hexdigest()\nrequests.get(u, verify=False)\n"
VULN_PHP = "<?php\n$r = mysqli_query($db, \"SELECT * FROM t WHERE id=\" . $_GET['id']);\necho $_GET['q'];\n"


def test_builtin_scan_triage_and_fixed(factory):
    f = factory
    pid = f.orchestrator.create_project(name="Legacy", created_by="admin")
    ws = f.orchestrator.workspace(pid)
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "Repo.java").write_text(VULN_JAVA)
    (ws / "tool.py").write_text(VULN_PY)
    (ws / "page.php").write_text(VULN_PHP)
    (ws / "node_modules").mkdir()
    (ws / "node_modules" / "x.js").write_text("eval(a)")
    s = f.security.scan(pid, actor="sec")
    rules = {(r["file"], r["rule"]) for r in f.security.findings(s["id"])}
    assert {("Repo.java", "sql-concat"), ("Repo.java", "hardcoded-password"), ("tool.py", "shell-exec"),
            ("tool.py", "weak-hash"), ("tool.py", "tls-verify-off"), ("page.php", "php-request-sql"),
            ("page.php", "php-echo-request")} <= rules
    assert not any(r[0].startswith("node_modules") for r in rules)
    assert s["summary"]["tools"]["semgrep"].startswith("semgrep")  # honest about what ran
    weak = next(r for r in f.security.findings(s["id"]) if r["rule"] == "weak-hash")
    import pytest
    with pytest.raises(ValueError, match="reason"):
        f.security.triage(weak["id"], "false_positive", "no", "sec")
    f.security.triage(weak["id"], "false_positive", "Checksum of a cache file, not a password", "sec")
    # fix the PHP file, scan again: the triage decision is kept, removed findings are recorded as fixed
    (ws / "page.php").write_text("<?php\n$st = $db->prepare('SELECT * FROM t WHERE id=?');\n")
    s2 = f.security.scan(pid, actor="sec")
    again = next(r for r in f.security.findings(s2["id"]) if r["rule"] == "weak-hash")
    assert again["status"] == "false_positive" and again["decided_by"] == "sec"
    assert s2["summary"]["fixed_since_last_scan"] >= 2
    assert not any(r["file"] == "page.php" for r in f.security.findings(s2["id"]))
    # Command Center now ranks the project's risk from the latest scan
    res = f.command.ask("Which project has the highest security risk?", user="pm", project_ids=[pid])
    assert "Legacy" in res["answer"]


def test_defect_lifecycle_with_fix_task(factory, fake_server):
    import pytest
    f = factory
    o = f.orchestrator
    pid = o.create_project(name="Shop", created_by="admin", automation_mode="fully_automatic")
    d = f.defects.create(pid, title="Total ignores discount", description="Steps: add item, apply code",
                         severity="high", actor="qa1")
    with pytest.raises(ValueError, match="fixed is set only"):
        f.defects.set_status(d["id"], "fixed", "qa1")
    d = f.defects.create_fix_task(d["id"], "pm")
    assert d["status"] == "in_progress" and o.task(d["fix_task_id"])["agent_id"] == "debugging_self_healing"
    (o.workspace(pid) / "test_total.py").write_text("import total\nassert total.total(10, 2) == 8\n")
    fake_server.replies = [act("write_file", path="total.py", content="def total(a, d):\n    return a - d\n"),
                           act("finish", summary="discount applied")]
    o.db.execute("UPDATE tasks SET verify_commands=? WHERE id=?", (f'[["{PY}", "test_total.py"]]', d["fix_task_id"]))
    assert o.run_once() == "succeeded"
    d = next(x for x in f.defects.list(pid) if x["id"] == d["id"])
    assert d["status"] == "fixed" and d["fixed_at"]
    d = f.defects.set_status(d["id"], "verified", "qa1")
    d = f.defects.set_status(d["id"], "closed", "qa1")
    assert d["closed_at"]
    res = f.command.ask("How many defects were fixed this week?", user="pm", project_ids=[pid])
    assert res["answer"].startswith("1 defect")
    # duplicates by reference are merged; agent tool records a defect
    a = f.defects.create(pid, title="Login fails on Edge", ref="tfs:12", actor="qa1")
    assert f.defects.create(pid, title="Login fails on Edge again", ref="tfs:12", actor="qa1")["id"] == a["id"]
    from aai.harness.policy import Policy
    from aai.harness.tools import ToolContext
    spec = f.catalog.spec("security_testing")
    assert {"security_scan", "defect_log"} <= spec.tools
    ctx = ToolContext(Policy(o.workspace(pid), spec.tools, read_only=spec.read_only), task_id=5, project_id=pid,
                      services=o.services)
    r = f.registry.execute(ctx, "defect_log", {"title": "XSS in search box", "description": "payload <b>",
                                               "severity": "high"})
    assert r.ok and "recorded" in r.output
    r = f.registry.execute(ctx, "security_scan", {})
    assert r.ok and "Scan #" in r.output


def test_quality_api(factory, fake_server):
    from fastapi.testclient import TestClient

    from aai.web.server import create_app
    from test_api import login
    f = factory
    pid = f.orchestrator.create_project(name="Legacy", created_by="admin")
    other = f.orchestrator.create_project(name="Other", created_by="admin")
    ws = f.orchestrator.workspace(pid)
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "tool.py").write_text(VULN_PY)
    f.users.create("dev1", "Dev3loper!2026", roles=["developer"], projects=[pid])
    f.users.create("sec1", "Secur1ty!2026x", roles=["security_engineer"], projects=[pid])
    f.users.create("qa1", "Qual1ty!2026xx", roles=["qa_engineer"], projects=[pid])
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "dev1", "Dev3loper!2026")
        scan = c.post(f"/api/projects/{pid}/security/scan").json()
        assert scan["status"] == "completed"
        assert c.post(f"/api/projects/{other}/security/scan").status_code == 403
        page = c.get(f"/api/projects/{pid}/security").json()
        fid = page["findings"][0]["id"]
        assert c.post(f"/api/security/findings/{fid}/triage", json={"status": "accepted_risk",
                                                                     "note": "internal tool only"}).status_code == 403
        d = c.post(f"/api/security/findings/{fid}/defect").json()
        assert d["source"] == "security"
        assert c.post(f"/api/defects/{d['id']}/status", json={"status": "rejected", "note": "x"}).status_code == 400
        login(c, "sec1", "Secur1ty!2026x")
        r = c.post(f"/api/security/findings/{fid}/triage", json={"status": "accepted_risk",
                                                                 "note": "Internal admin tool only"})
        assert r.json()["status"] == "accepted_risk"
        login(c, "qa1", "Qual1ty!2026xx")
        assert c.post(f"/api/projects/{pid}/defects", json={"title": "Wrong VAT", "severity": "bad"}).status_code == 400
        assert len(c.get(f"/api/projects/{pid}/defects").json()) == 1
        for p in ("testing", "performance", "deployments"):
            assert c.get(f"/api/projects/{pid}/{p}").status_code == 200
            assert c.get(f"/api/projects/{other}/{p}").status_code == 403
