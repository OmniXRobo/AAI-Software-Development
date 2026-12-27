"""The server part in C# with ASP.NET Core and ADO.NET."""

from __future__ import annotations

import json
from typing import Any

from ..engineering import rule_code, workflow_code
from .definition import merged_rules
from .laravel import camel
from .spring import cases

PACKAGE = "Application.Rules"
PUBLIC = "Application/wwwroot"  # where the built user interface goes
SQL_CLIENT = "7.1.2"
WINDOWS_SERVICE = "8.0.1"
# They draw PDF files and join Arabic letters. The programs for Linux are packages of their own; those for Windows come with the first two.
DRAWING = {"SkiaSharp": "4.159.0", "SkiaSharp.HarfBuzz": "4.159.0", "SkiaSharp.NativeAssets.Linux.NoDependencies": "4.159.0", "HarfBuzzSharp.NativeAssets.Linux": "15.0.0.100"}
COLLATION = "Latin1_General_100_CS_AS_SC"  # compares texts as PostgreSQL and SQLite do: upper and lower case differ
OWN = ("backend/Application/Custom/Hooks.cs",)


def values(database: str, exports: tuple[str, ...] = ()) -> dict[str, str]:
    """What differs in the templates with SQL Server. Its driver is only in applications that use it, and it needs the language data of the system."""
    chosen, pdf = database == "sqlserver", "pdf" in exports
    return {"CONNECTION": "sqlsrv" if chosen else "pgsql", "CONNECTIONS": "sqlsrv, pgsql or sqlite" if chosen else "pgsql or sqlite", "INVARIANT": str(not chosen).lower(),
            "DEFINE": f"    <DefineConstants>$(DefineConstants){';SQLSERVER' * chosen}{';PDF' * pdf}</DefineConstants>\n" if chosen or pdf else "",
            "PDF": "".join(f'    <PackageReference Include="{n}" Version="{v}" />\n' for n, v in DRAWING.items()) if pdf else "",
            "FONTS": '    <Content Include="Fonts/*" CopyToOutputDirectory="PreserveNewest" CopyToPublishDirectory="PreserveNewest" />\n' if pdf else "",
            "DRIVER": f'    <PackageReference Include="Microsoft.Data.SqlClient" Version="{SQL_CLIENT}" />\n    <PackageReference Include="Microsoft.Extensions.Hosting.WindowsServices" Version="{WINDOWS_SERVICE}" />\n' if chosen else ""}


def _book(entities: list[str], flows: dict[str, str]) -> str:
    asks = "".join(f'        "{n}" => BusinessRules.{camel(n)}(data, trigger, roles, today),\n' for n in entities)
    made = "".join(f'        ["{n}"] = {camel(k)}Workflow.Create(),\n' for n, k in flows.items())
    return f"""// {rule_code.NOTE}
#nullable enable
using System.Collections.Generic;

namespace {PACKAGE};

/// <summary>Finds the rules and the workflow of an entity.</summary>
public static class RuleBook
{{
    private static readonly Dictionary<string, Workflow> Flows = new()
    {{
{made}    }};

    public static RuleResult Decide(string entity, IReadOnlyDictionary<string, object?> data, string trigger, IReadOnlyList<string> roles, string today) => entity switch
    {{
{asks}        _ => new Run(data, trigger, roles, today).Result(),
    }};

    public static Workflow? Workflow(string entity) => Flows.GetValueOrDefault(entity);
}}
"""


def files(bp: dict[str, Any], app: dict[str, Any], steps: list[dict[str, str]]) -> dict[str, str]:
    entities, flows = [n for n, e in app["entities"].items() if e["rules"]], bp.get("workflows", {})
    out = {"Application/Rules/RuleRuntime.cs": rule_code.CSHARP.replace("NOTE", rule_code.NOTE).replace("PACKAGE", PACKAGE),
           "Application/Rules/BusinessRules.cs": rule_code.csharp_rules({camel(n): rule_code.blocks(merged_rules(bp, n), "csharp") for n in entities}, PACKAGE),
           "Application/Rules/Workflow.cs": workflow_code.CSHARP.replace("NOTE", workflow_code.NOTE).replace("PACKAGE", PACKAGE),
           "Application/Rules/RuleBook.cs": _book(entities, {w["entity"]: k for k, w in flows.items()}),
           "Tests/RulesTest.cs": _tests(app), "Tests/rule-cases.json": cases(bp, entities)}
    out |= {f"Application/Rules/{camel(k)}Workflow.cs": workflow_code.csharp_flow(f"{camel(k)}Workflow", w, PACKAGE) for k, w in flows.items()}
    for i, step in enumerate(steps, 1):
        out[f"Application/database/{i:04d}.pgsql.sql"], out[f"Application/database/{i:04d}.sqlite.sql"] = step["postgresql"], step["sqlite"]
        if "sqlserver" in step:
            out[f"Application/database/{i:04d}.sqlsrv.sql"] = step["sqlserver"]
    out["Application/definition.json"] = json.dumps(app, ensure_ascii=False, indent=1) + "\n"
    out[".gitignore"] = "bin/\nobj/\nout/\nstorage/\n*.sqlite\n*.sqlite-*\nApplication/wwwroot/\n"
    return out


def _tests(app: dict[str, Any]) -> str:
    return f"""// {rule_code.NOTE}
using System.Text.Json;
using {PACKAGE};
using Xunit;

namespace Tests;

/// <summary>The limits of every rule, and every role in every state of the workflows: what is permitted and what is not.</summary>
public class RulesTest
{{
    private readonly JsonElement _cases = JsonDocument.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "rule-cases.json"))).RootElement;

    private static Dictionary<string, object?> Data(JsonElement e) => e.EnumerateObject().ToDictionary(p => p.Name, p => (object?)(p.Value.ValueKind == JsonValueKind.Null ? null : p.Value.ToString()));

    private static List<string> Roles(JsonElement e) => e.EnumerateArray().Select(r => r.GetString()!).ToList();

    [Fact]
    public void Rules()
    {{
        foreach (var c in _cases.GetProperty("rules").EnumerateArray())
        {{
            string T(int i) => c[i].GetString()!;
            Assert.Equal((T(1), T(6)), (T(1), RuleBook.Decide(T(0), Data(c[2]), T(3), Roles(c[4]), T(5)).Summary()));
        }}
        Assert.True(_cases.GetProperty("rules").GetArrayLength() >= {sum(e["rules"] for e in app["entities"].values())});
    }}

    [Fact]
    public void Workflows()
    {{
        foreach (var c in _cases.GetProperty("workflows").EnumerateArray())
        {{
            Assert.Equal((c[1].GetString(), c[3].GetString()), (c[1].GetString(), Play(RuleBook.Workflow(c[0].GetString()!)!, c[2])));
        }}
        Assert.True(_cases.GetProperty("workflows").GetArrayLength() >= {sum(bool(e["workflow"]) for e in app["entities"].values())});
    }}

    private static string Play(Workflow workflow, JsonElement steps)
    {{
        var r = workflow.Start("creator", "2026-06-15T09:00:00");
        for (var i = 0; i < steps.GetArrayLength(); i++)
        {{
            string T(int n) => steps[i][n].GetString()!;
            try
            {{
                r = workflow.Act(r, T(0), T(1), Roles(steps[i][2]), Data(steps[i][3]), T(4), T(5), T(6));
            }}
            catch (Refused e)
            {{
                return i + 1 == steps.GetArrayLength() ? e.Code : $"step {{i + 1}}: {{e.Code}}";
            }}
        }}
        return r.Summary();
    }}
}}
"""
