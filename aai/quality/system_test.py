"""System test on the test server, driven by AAI (fix v18).

The pipeline's "Automated functional, UI (Playwright), API and security tests on the test server" stage asked the
model to write Python Playwright scripts and run them. On the intranet PC the local model could not even finish a
code review by exploring (#59). For every application with a run configuration and access rules, AAI runs the tests itself against the
DEPLOYED application, with the same checks as the app verification (evidence.run_gate with base_url):
- sign-in for every test account, and a wrong password refused
- every access rule with every role (allowed and denied)
- every page opened in a browser, with no errors and no garbled text, and every approved screen found
- every screen's form submitted in the browser, and the saved record found in its list (fix v19)
- the application's own tests and the trace from each story to its code and tests

docs/aai/TEST_REPORT.md lists each test case of docs/aai/test_cases.json with the result of its story's checks.
The test cases' steps are NOT executed one by one: the report says so, and the manual testing stage covers them.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

URL = re.compile(r"https?://[^\s,;)]+")


def url_from(text: str) -> str | None:
    m = URL.search(text or "")
    return m.group(0).rstrip(".") if m else None


def report(ev: dict[str, Any], cases: list[dict[str, Any]], url: str) -> tuple[str, str]:
    rows = {r["story"]: r for r in ev.get("traceability") or []}
    by_story: dict[str, list[dict[str, Any]]] = {}
    for f in ev.get("findings") or []:
        if f.get("severity") == "blocker" and f.get("story_id"):
            by_story.setdefault(str(f["story_id"]), []).append(f)
    general = [f for f in ev.get("findings") or [] if f.get("severity") == "blocker" and not f.get("story_id")]
    verdict = ev.get("verdict", "FAIL")
    lines = [f"VERDICT: {verdict}", "", "# System test on the test server", "",
             f"Run by AAI against the deployed application at {url}: sign-in for every test account (and a wrong"
             " password), every access rule with every role, every page in a browser, the approved screens, the"
             " unit tests, and the trace from each story to its code and tests. No line of this report comes from a"
             " language model.", "",
             "Each test case below is judged by the automated checks of its story. Its steps were not executed one"
             " by one; the manual testing stage covers them.", "",
             f"Story coverage: {ev.get('coverage', {}).get('percent', 0)} % "
             f"({ev.get('coverage', {}).get('implemented', 0)} of {ev.get('coverage', {}).get('stories', 0)} stories).",
             "", "## Test cases", ""]
    for c in cases:
        if not isinstance(c, dict):
            continue
        sid = str(c.get("story_id"))
        row = rows.get(sid)
        problems = by_story.get(sid, [])
        ok = bool(row) and row["status"] == "implemented" and not problems and not general
        evidence = ("tests " + ", ".join(Path(t).stem for t in (row or {}).get("tests", [])[:4])
                    + f"; {row.get('access_rules', 0)} access rule(s)") if row else "no checks of its story"
        why = "; ".join(f["message"] for f in problems)[:300] if problems else (
            "" if ok else f"story {sid} is {row['status'] if row else 'not traced'}")
        lines.append(f"- {c.get('id')} {'PASS' if ok else 'FAIL'} ({sid}): {c.get('title') or ''} -- {evidence}"
                     + (f". {why}" if why else ""))
    if general:
        lines += ["", "## Problems found", ""] + [f"- [{f['check']}] {f['message']}" for f in general]
    forms = ev.get("forms") or []
    if forms:
        lines += ["", "## Forms submitted in the browser", "",
                  "Each screen's form was filled with sample values and saved through the page, then the record was"
                  " looked for in the screen's list and through the API. The sample records stay on the test server."
                  ""] + [f"- {f.get('page')}: " + ("PASS, saved and shown" + (", confirmed by the API" if f.get("confirmed")
                                                                             else "")
                                                   if f.get("ok") and f.get("confirmed") is not False else
                                                   f"FAIL, HTTP {f.get('status')}" + (f" ({f['problems']})" if f.get("problems")
                                                                                      else ""))
                         for f in forms]
    others = [f for f in ev.get("findings") or [] if f.get("severity") != "blocker"]
    if others:
        lines += ["", "## Reported, not blocking", ""] + [f"- [{f['check']}] {f['message']}" for f in others]
    logins = ev.get("logins") or []
    if logins:
        lines += ["", "## Sign-in", ""] + [
            f"- {l.get('username')} ({l.get('role')}): " + ("wrong password ACCEPTED" if l.get("wrong_password_accepted")
                                                          else "wrong password refused" if "wrong_password_accepted" in l
                                                          else "accepted" if l.get("accepted") else "REFUSED")
            + f" ({l.get('detail')})" for l in logins]
    return verdict, "\n".join(lines) + "\n"


def applies(ws: Path) -> bool:
    """AAI can test the deployed application itself: it knows how to sign in and who may call what."""
    try:
        cfg, matrix = (json.loads((ws / f).read_text(encoding="utf-8")) for f in ("docs/aai/run.json", "docs/aai/access_matrix.json"))
    except (OSError, ValueError):
        return False
    return isinstance(cfg, dict) and bool(cfg.get("start") and cfg.get("users") and matrix)


def run(ws: Path, url: str, *, browser: bool = True,
        commands: list[list[str]] | None = None) -> tuple[str, str, dict[str, Any]]:
    from .evidence import language_of, run_gate
    ev = run_gate(ws, language=language_of(ws), browser=browser, base_url=url, commands=commands)
    try:
        cases = json.loads((ws / "docs/aai/test_cases.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cases = []
    verdict, md = report(ev, cases if isinstance(cases, list) else [], url)
    return verdict, md, ev
