"""Send hostile requests to every API route of a running AAI (DAST), against example data in a temporary folder.

    python tools/attack_check.py [--out attack.json]

A signed-in administrator calls each route twice: with ordinary values and with values that try SQL injection, script
injection, path traversal and numbers no database can hold. The check fails when a route answers with a server error,
when an answer holds a stack trace, a database error or a system file, when data is damaged, or when a change is
accepted without the CSRF token. Routes that end the session or the service, or start models, are left out and listed.
"""
from __future__ import annotations

import argparse
import collections
import json
import logging
import re
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
TEXT = "PROBE'\"><script>alert(1)</script>; DROP TABLE tasks;-- ../../../../etc/passwd"
LEFT_OUT = re.compile(r"logout|/stop|transcri|stream|restore|voice.*(test|speak|bench)|/bench|probe|patches/|/password|users/\{")
LEAK = re.compile(r"root:x:0|Traceback \(most recent|sqlite3\.|near \"")


def sample(spec: dict[str, Any], schema: dict[str, Any], depth: int = 0) -> Any:
    """A hostile value that fits the schema, so that the request reaches the code behind the validation."""
    if "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].split("/")[-1]]
    if "anyOf" in schema:
        schema = next((x for x in schema["anyOf"] if x.get("type") != "null"), {})
    if schema.get("type") == "object" or "properties" in schema:
        return {k: sample(spec, v, depth + 1) for k, v in schema.get("properties", {}).items()} if depth < 4 else {}
    if schema.get("type") == "array":
        return [sample(spec, schema.get("items", {}), depth + 1)] if depth < 4 else []
    return {"integer": 1, "number": 1.5, "boolean": False}.get(schema.get("type", ""), TEXT)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    import httpx
    import ui_check

    from aai.web.server import create_app
    f, server, base, _ = ui_check.start(Path(tempfile.mkdtemp(prefix="aai-attack-")) / "home")
    logging.disable(logging.CRITICAL)
    spec = create_app(f, start_workers=False).openapi()
    answers: collections.Counter[str] = collections.Counter()
    problems: list[str] = []
    left_out = []
    with httpx.Client(base_url=base, timeout=30, trust_env=False) as c:
        signed = c.post("/api/auth/login", json={"username": "admin", "password": ui_check.PW})
        cookie = signed.headers["set-cookie"].lower()
        if "httponly" not in cookie or "samesite=strict" not in cookie:
            problems.append("the session cookie is not HttpOnly and SameSite=Strict")
        if c.post("/api/projects", json={"name": "without the token"}).status_code != 403:
            problems.append("a change without the CSRF token is accepted")
        c.headers["X-CSRF-Token"] = signed.json()["csrf"]
        page = c.get("/").headers
        for header in ("content-security-policy", "x-content-type-options", "x-frame-options", "referrer-policy"):
            if header not in page:
                problems.append(f"the page has no {header} header")
        before = f.db.one("SELECT COUNT(*) AS n FROM tasks")["n"]
        for path, methods in spec["paths"].items():
            if LEFT_OUT.search(path):
                left_out.append(path)
                continue
            for method, op in methods.items():
                for hostile in (False, True):
                    if method == "delete" and not hostile:
                        continue
                    query, url = {}, path
                    for a in op.get("parameters", []):
                        number = '"integer"' in json.dumps(a.get("schema", {}))
                        value = ("9" * 20 if hostile else "1") if number else (TEXT if hostile else "x")
                        if a["in"] == "path":
                            url = url.replace("{" + a["name"] + "}", quote(value, safe=""))
                        elif a["in"] == "query":
                            query[a["name"]] = value
                    body = op.get("requestBody", {}).get("content", {}).get("application/json")
                    where = f"{method.upper()} {path} ({'hostile' if hostile else 'ordinary'} values)"
                    try:
                        r = c.request(method.upper(), url, params=query, json=sample(spec, body["schema"]) if body else None)
                    except httpx.HTTPError as e:
                        problems.append(f"{where}: {type(e).__name__}")
                        continue
                    answers[str(r.status_code)] += 1
                    if r.status_code >= 500:
                        problems.append(f"{where}: HTTP {r.status_code}")
                    if LEAK.search(r.text):
                        problems.append(f"{where}: the answer shows internal details")
        if f.db.one("SELECT COUNT(*) AS n FROM tasks")["n"] < before:
            problems.append("tasks were lost")
        if not f.audit.verify()["ok"]:
            problems.append("the audit trail is damaged")
    server.should_exit = True
    result = {"requests": sum(answers.values()), "answers": dict(answers), "problems": problems, "left_out": left_out}
    if args.out:
        args.out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps({**result, "left_out": len(left_out)}, indent=1))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
