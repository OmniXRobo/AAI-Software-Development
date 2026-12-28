"""Install a generated application as TEST on this Windows computer with its own script, use it, update it, remove it and bring the data back.

    python tools/test_server_check.py            as administrator; it installs an instance of SQL Server Express

For a computer of the build service, which is thrown away afterwards. Exits with 1 on the first difference."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from test_generators import journeys  # noqa: E402

from aai import generators as g  # noqa: E402
from aai.generators import conformance  # noqa: E402

PORT, ADMIN = 8085, "The-New-Password-77"


def main() -> None:
    root = Path(tempfile.mkdtemp())
    home, bp = root / "server", journeys()
    bp["stack"] = {"framework": "aspnet", "database": "sqlserver"}
    g.into(root / "app", bp, "aspnet")
    slug = next((root / "app/scripts").glob("backup.ps1")).read_text().split("Setting DB_DATABASE ")[1].split(")")[0]
    for argv in (["npm.cmd", "ci"], ["npm.cmd", "run", "build"]):
        subprocess.run(argv, cwd=root / "app/frontend", check=True, timeout=600)
    subprocess.run(["dotnet", "publish", "backend/Application", "-c", "Release", "-r", "win-x64", "--self-contained", "true", "-o", "backend/out", "--nologo", "-v", "q"], cwd=root / "app", check=True, timeout=900)
    script = root / "app/scripts/install-test-server.ps1"
    name = script.read_text().split("[string]$Name = '")[1].split("'")[0]

    def run(*more: str, code: int = 0) -> str:
        done = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Folder", str(home), "-Port", str(PORT), *more], capture_output=True, text=True, errors="replace", timeout=1500)
        print(done.stdout, done.stderr, flush=True)
        assert done.returncode == code, f"{more}: ended with {done.returncode}, not {code}"
        return done.stdout

    def sql(text: str) -> None:
        command = (f"$c = New-Object System.Data.SqlClient.SqlConnection 'Server=.\\{name};Integrated Security=true;Encrypt=true;TrustServerCertificate=true'; $c.Open(); "
                   f"$q = $c.CreateCommand(); $q.CommandTimeout = 300; $q.CommandText = \"{text}\"; [void]$q.ExecuteNonQuery()")
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", "$ErrorActionPreference = 'Stop'; " + command], check=True, timeout=400)

    run("-Check")
    assert not home.exists(), "a check changes nothing"
    assert "licence" in subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Folder", str(home), "-Port", str(PORT)], capture_output=True, text=True, errors="replace").stderr.lower(), "nothing is installed without the licence"
    # As on a computer without internet: the setup of SQL Server is fetched first, and then the address of Microsoft leads nowhere.
    run("-Download")
    hosts = Path(r"C:\Windows\System32\drivers\etc\hosts")
    hosts.write_text(hosts.read_text() + "\n127.0.0.1 download.microsoft.com\n")
    assert "downloaded" not in run("-AcceptSqlServerLicence", "-SqlMemoryMB", "1024"), "the installation used the internet"
    sql("IF 1024 <> (SELECT CAST(value_in_use AS int) FROM sys.configurations WHERE name = 'max server memory (MB)') THROW 50000, 'the limit of the memory', 1")
    base = f"http://127.0.0.1:{PORT}"
    first = (home / "first-password.txt").read_text().split("Password: ")[1].split()[0]
    status, _ = conformance.Client(base, "admin", first).ask("POST", "password", {"old": first, "new": ADMIN})
    assert status == 200, "the first password changes"
    admin = conformance.Client(base, "admin", ADMIN)
    status, units = admin.ask("POST", "units", {"kind": "company", "code": "A", "name": "Company A"})
    assert status == 200, units
    status, got = admin.ask("POST", "users", {"username": "paula", "name": "Paula", "password": conformance.PASSWORD, "must_change": False, "org": units[0]["id"], "roles": [{"role": "planner"}], "employee_no": "E-1"})
    assert status == 200, got
    paula = conformance.Client(base, "paula")
    paula.new("depot", name="Heavy", reference_format="HPT-{year}-{number}")
    for language in ("en", "ar"):
        status, pdf = paula.ask("GET", "records/depot/export", params={"format": "pdf", "language": language})
        assert status == 200 and pdf[:5] == b"%PDF-" and len(pdf) > 5000, (language, status, pdf[:300])
        (root / f"depots_{language}.pdf").write_bytes(pdf)

    def there() -> None:
        status, got = conformance.Client(base, "paula").ask("GET", "records/depot")
        assert status == 200 and [x["values"]["name"] if "values" in x else x["name"] for x in got["items"]] == ["Heavy"], got

    run()
    there()
    assert list(home.glob("app-before-*")) and "APP_ADMIN_PASSWORD" not in subprocess.run(["reg", "query", rf"HKLM\SYSTEM\CurrentControlSet\Services\{name}", "/v", "Environment"], capture_output=True, text=True).stdout
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", f"Start-ScheduledTask '{name} backup'"], check=True, timeout=60)  # as at night, with the account of Windows
    for _ in range(60):
        if made := list(home.glob("backup/*/SHA256SUMS")):
            break
        time.sleep(2)
    assert made, "the nightly task saved nothing"
    backup = made[0].parent / "database.bak"
    run("-Remove")
    assert not (home / "app").exists()
    sql(f"ALTER DATABASE [{slug}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [{slug}]")
    run("-SampleData", str(backup))
    there()
    print("The test server was installed, updated, removed and restored.")


if __name__ == "__main__":
    main()
