"""Try the .NET package the way a person's PC uses it: found in Downloads, installed by AAI, then builds and tests.

    python tools/dotnet_bundle_check.py --bundle DIR/AAI_Portable_Runtime_DotNet_Windows_x64 --work EMPTY_DIR

Every build gets the environment AAI gives its agents (package servers unreachable) and an empty package cache. On
Windows run it without administrator rights and with a firewall rule for the unpacked dotnet.exe (see
.github/workflows/dotnet-bundle.yml). Ends with "ALL PASSED" or stops at the first failure.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from aai import starters  # noqa: E402
from aai.harness import portable_runtime as pr  # noqa: E402
from aai.harness import prereq_gate as gate  # noqa: E402
from aai.harness.policy import Policy  # noqa: E402

APP = """<Project Sdk="Microsoft.NET.Sdk.Web">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework><Nullable>enable</Nullable><ImplicitUsings>enable</ImplicitUsings>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Microsoft.EntityFrameworkCore.SqlServer" Version="8.0.0" />
    <PackageReference Include="Microsoft.EntityFrameworkCore.Sqlite" Version="8.0.8" />
    <PackageReference Include="Microsoft.AspNetCore.Authentication.JwtBearer" Version="8.0.0" />
    <PackageReference Include="Swashbuckle.AspNetCore" Version="6.4.0" />
  </ItemGroup>
</Project>
"""
PROGRAM = """using Microsoft.EntityFrameworkCore;
var b = WebApplication.CreateBuilder(args);
b.Services.AddDbContext<Db>(o => o.UseSqlite("Data Source=routes.db"));
b.Services.AddEndpointsApiExplorer().AddSwaggerGen();
var app = b.Build();
using (var s = app.Services.CreateScope()) s.ServiceProvider.GetRequiredService<Db>().Database.EnsureCreated();
app.UseSwagger();
app.MapPost("/routes", async (Db db, BusRoute r) => { db.Add(r); await db.SaveChangesAsync(); return Results.Created($"/routes/{r.Id}", r); });
app.MapGet("/routes", (Db db) => db.Routes.ToListAsync());
app.Run();
public class Db(DbContextOptions<Db> o) : DbContext(o) { public DbSet<BusRoute> Routes => Set<BusRoute>(); }
public class BusRoute { public int Id { get; set; } public string Name { get; set; } = ""; }
public partial class Program { }
"""
TEST = """using System.Net.Http.Json;
using Microsoft.AspNetCore.Mvc.Testing;
namespace Tests;
public class RouteTests(WebApplicationFactory<Program> f) : IClassFixture<WebApplicationFactory<Program>> {
    [Fact] public async Task SavesAndListsARoute() {
        var c = f.CreateClient();
        (await c.PostAsJsonAsync("/routes", new { name = "Deira - Marina" })).EnsureSuccessStatusCode();
        Assert.Contains("Deira - Marina", await c.GetStringAsync("/routes"));
        Assert.Contains("/routes", await c.GetStringAsync("/swagger/v1/swagger.json"));
    }
}
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bundle", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--tools", type=Path, help="development_tools folder (default: in the work folder)")
    a = ap.parse_args()
    work = a.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import ctypes
        admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        print(f"administrator rights: {admin}", flush=True)
        assert not admin, "run this without administrator rights"
    # The person's PC: a profile with a Downloads folder, no .NET on PATH, an empty package cache.
    profile = work / "Users" / "person"
    tools = (a.tools or profile / "AAI_Software_Factory" / "development_tools").resolve()
    os.environ.update(AAI_TOOLS_DIR=str(tools), USERPROFILE=str(profile), HOME=str(profile),
                      APPDATA=str(profile / "AppData" / "Roaming"), LOCALAPPDATA=str(profile / "AppData" / "Local"))
    os.environ["PATH"] = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep)
                                         if not shutil.which("dotnet", path=d))
    for name in ("DOTNET_ROOT", "NUGET_PACKAGES", "AAI_RUNTIME_BUNDLE"):
        os.environ.pop(name, None)
    for name in ("APPDATA", "LOCALAPPDATA"):
        Path(os.environ[name]).mkdir(parents=True)
    projects = work / "p"
    projects.mkdir()
    env0 = Policy(projects, set()).command_env()
    need = [["dotnet", "build"], ["dotnet", "test"]]
    missing = gate.check(need, env0)["missing"]
    print("before:", missing, flush=True)
    assert missing and "DotNet" in gate.guidance(missing)
    nested = profile / "Downloads" / a.bundle.name / a.bundle.name  # what Windows "Extract All" makes
    nested.parent.mkdir(parents=True)
    shutil.copytree(a.bundle, nested)
    start = time.monotonic()
    result = gate.check(need, env0)
    print(f"found and installed in {time.monotonic() - start:.0f} s:", json.dumps(result["tools"]), flush=True)
    assert result["missing"] == [] and result["auto_install"][0]["result"] == "installed", result
    assert Path(result["tools"][0]["path"]).is_relative_to(tools)
    print("longest path:", max(len(str(p)) for p in tools.rglob("*")), flush=True)
    env, paths = pr.environment(env0, tools)

    def run(cwd: Path, *argv: str, expect: str = "") -> None:
        start = time.monotonic()
        p = subprocess.run(pr.resolve_command(list(argv), env, paths), cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, errors="replace", timeout=900)
        out = p.stdout + p.stderr
        print(f"[{time.monotonic() - start:4.0f} s] exit {p.returncode}  {cwd.relative_to(projects)}: {' '.join(argv)}",
              flush=True)
        if p.returncode or expect not in out:
            print(out[-6000:], flush=True)
            raise SystemExit("FAILED")
        for line in out.splitlines():
            if any(w in line for w in ("Passed!", "passed", "Warning(s)")):
                print("       ", line.strip()[:200], flush=True)

    # 1. AAI's own .NET starting point, with the checks the pipeline runs and the publish step for the test server.
    starter = projects / "starter"
    starter.mkdir()
    starters.install(starter, "dotnet")
    for argv in starters.STARTERS["dotnet"][0]:
        run(starter, *argv)
    run(starter, *json.loads((Path(starters.__file__).parent / "dotnet" / "run.json").read_text(encoding="utf-8"))["build"])
    # AAI 1.2.0 does not have the settings that keep NuGet from waiting for nuget.org: this part goes without them.
    quick = {k: env.pop(k) for k in list(env) if k.startswith("NUGET_EN")}
    # 2. A web API with a database, sign-in tokens, API pages and tests, in versions a model tends to write.
    api = projects / "api"
    (api / "src").mkdir(parents=True)
    (api / "src" / "App.csproj").write_text(APP, encoding="utf-8")
    (api / "src" / "Program.cs").write_text(PROGRAM, encoding="utf-8")
    run(api, "dotnet", "new", "xunit", "-o", "tests", "-n", "Tests")
    run(api, "dotnet", "add", "tests/Tests.csproj", "reference", "src/App.csproj")
    # Written into the project file: "dotnet add package" asks nuget.org first and stops when it cannot be reached.
    tests = api / "tests" / "Tests.csproj"
    tests.write_text(tests.read_text(encoding="utf-8-sig").replace("</Project>", """  <ItemGroup>
    <PackageReference Include="Microsoft.AspNetCore.Mvc.Testing" Version="8.0.34" />
  </ItemGroup>
</Project>"""), encoding="utf-8")
    (api / "tests" / "UnitTest1.cs").write_text(TEST, encoding="utf-8")
    run(api, "dotnet", "new", "sln", "-n", "Api")
    run(api, "dotnet", "sln", "add", "src/App.csproj", "tests/Tests.csproj")
    run(api, "dotnet", "build")
    run(api, "dotnet", "test", expect="Passed!")
    env.update(quick)
    # 3. The other templates the pipeline's .NET choices lead to.
    for template in ("mvc", "webapp", "blazor", "mstest", "nunit"):
        run(projects, "dotnet", "new", template, "-o", template, "-n", "Try")
        if template in ("mstest", "nunit"):
            run(projects / template, "dotnet", "test", expect="Passed!")
        else:
            run(projects / template, "dotnet", "build")
    print("ALL PASSED", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
