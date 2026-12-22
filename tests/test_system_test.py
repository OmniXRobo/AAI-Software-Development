"""System test on the test server, run by AAI (fix v18)."""
from aai.quality import system_test


def test_the_url_comes_from_the_stage_instructions():
    assert system_test.url_from("The application is deployed on the test server at http://127.0.0.1:18080."
                                " Implement ...") == "http://127.0.0.1:18080"
    assert system_test.url_from("no url") is None


def test_each_case_gets_its_storys_result_and_the_report_says_steps_were_not_run():
    ev = {"verdict": "FAIL", "coverage": {"percent": 50.0, "implemented": 1, "stories": 2},
          "traceability": [{"story": "US-1", "status": "implemented", "tests": ["src/test/java/A.java"], "access_rules": 2},
                           {"story": "US-2", "status": "partial", "tests": [], "access_rules": 0}],
          "findings": [{"severity": "blocker", "check": "trace", "story_id": "US-2", "message": "Story US-2 is partial"}],
          "logins": [{"username": "admin.test", "role": "admin", "accepted": True, "detail": "HTTP 302"}]}
    cases = [{"id": "TC-1", "story_id": "US-1", "title": "a"}, {"id": "TC-2", "story_id": "US-2", "title": "b"}]
    verdict, md = system_test.report(ev, cases, "http://127.0.0.1:18080")
    assert verdict == "FAIL" and md.startswith("VERDICT: FAIL")
    assert "- TC-1 PASS (US-1)" in md and "- TC-2 FAIL (US-2)" in md and "Story US-2 is partial" in md
    assert "were not executed one by one" in md and "admin.test (admin): accepted" in md
