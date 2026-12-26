"""The support assistant for engineers: stack traces, source code, logs and records, each with its file and lines; never a claim of a fix."""

from aai.support.engineering import frames
from fastapi.testclient import TestClient

from aai.web.server import create_app
from test_api import login
from test_support import project_with_docs


def test_places_named_in_errors_of_five_languages():
    text = ('  File "/srv/app/src/fare.py", line 12, in total\n'
            "    at com.acme.trip.FareService.total(FareService.java:41)\n"
            "   at Acme.Trip.Fare.Total() in C:\\src\\Trip\\Fare.cs:line 9\n"
            "#0 /var/www/app/Http/FareController.php(88): total()\n"
            "    at total (/app/src/fare.ts:7:3)\n")
    assert frames(text) == [("/srv/app/src/fare.py", 12), ("FareService.java", 41), ("C:/src/Trip/Fare.cs", 9), ("/var/www/app/Http/FareController.php", 88), ("/app/src/fare.ts", 7)]


def test_answers_cite_code_logs_and_records_with_lines(factory, fake_server):
    pid = project_with_docs(factory)
    ws = factory.orchestrator.workspace(pid)
    (ws / "src/fare.py").write_text("".join(f"# line {i}\n" for i in range(1, 30)) + "def fare(km, seats):\n    return km / seats  # price for each seat\n")
    (ws / "logs").mkdir()
    (ws / "logs/app.log").write_text("INFO start\n" * 60 + "ERROR fare failed: ZeroDivisionError password=Sup3rSecret!\nINFO next\n")
    factory.db.execute("INSERT INTO defects (project_id, title, description, created_by, created_at) VALUES (?,?,?,?,?)",
                       (pid, "Fare crashes for an empty bus", "ZeroDivisionError when seats is 0", "qa", "2026-01-01"))
    seen = []

    def model(body):
        seen.append(body["messages"])
        return "The fare divides by zero seats [1]. Suggested fix: refuse 0 seats."
    fake_server.replies = model
    factory.users.create("admin", "Adm1n!Passw0rd", roles=["administrator"], projects=["*"])
    client = TestClient(create_app(factory, start_workers=False))
    login(client, "admin", "Adm1n!Passw0rd")
    question = 'Why does the fare fail?\n  File "/opt/x/src/fare.py", line 31, in fare\nZeroDivisionError: division by zero'
    r = client.post(f"/api/projects/{pid}/support/ask", json={"question": question, "engineering": True}).json()
    assert r["answered"] and r["sources"][0]["source"] == "src/fare.py" and r["sources"][0]["line"] <= 31 <= r["sources"][0]["end"]
    prompt = seen[0][-1]["content"]
    assert "31|     return km / seats" in prompt and "logs/app.log:" in prompt and "defect 1" in prompt
    assert "Sup3rSecret" not in prompt and "never say that something is fixed" in seen[0][0]["content"]
    # The assistant for the support team and for end users still never sees source code.
    client.post(f"/api/projects/{pid}/support/ask", json={"question": question}).json()
    assert "km / seats" not in str(seen[1:])
