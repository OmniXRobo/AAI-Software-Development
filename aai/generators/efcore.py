"""The database of an ASP.NET Core application for Entity Framework Core: entity classes, a context and the migrations.

Asked for with ``stack.orm: "efcore"``. It is a project of its own in backend/Data. The application itself goes on reading and writing through
ADO.NET, because its tables come from the blueprint. Reports, imports and other programs of the organisation get typed classes, and a database
team can make or script the tables with the tools it knows. The migrations run the same SQL as the application and note it in the same place, so
it does not matter which of the two comes first."""

from __future__ import annotations

from typing import Any

from ..engineering import rule_code
from .laravel import camel

VERSION = "10.0.16"
KINDS = {"integer": "long", "reference": "long", "decimal": "decimal", "boolean": "bool", "date": "DateOnly", "datetime": "DateTime", "text": "string"}


def _column(f: dict[str, Any]) -> str:
    return {"text": f"nvarchar({f.get('length') or 'max'})", "decimal": f"decimal({f.get('precision', 18)},{f.get('scale', 2)})", "boolean": "bit", "date": "date",
            "datetime": "datetime2(0)"}.get(f["type"], "bigint")


def _names(table: str, e: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Field -> name of the property and, for a link, of the record behind it. Each name is used once."""
    used, out = {camel(table), "Id"}, {}

    def free(name: str) -> str:
        while name in used:
            name += "Value"
        used.add(name)
        return name
    for k, f in e["fields"].items():
        out[k] = (free(camel(k) + "Id"), free(camel(k))) if f["type"] == "reference" else (free(camel(k)), "")
    return out


def _class(table: str, e: dict[str, Any]) -> str:
    names, lines = _names(table, e), ["    public long Id { get; set; }"]
    for k, f in e["fields"].items():
        name, record = names[k]
        kind, needed = KINDS[f["type"]], bool(f.get("required"))
        lines.append(f"    public {kind}{'' if needed else '?'} {name} {{ get; set; }}" + (' = "";' if kind == "string" and needed else ""))
        if record:
            lines.append(f"    public {camel(f['to'])}? {record} {{ get; set; }}")
    return f"public sealed class {camel(table)}\n{{\n" + "\n".join(lines) + "\n}\n"


def _model(table: str, e: dict[str, Any]) -> str:
    names, lines = _names(table, e), [f'            t.ToTable("{table}");', '            t.HasKey(x => x.Id);', '            t.Property(x => x.Id).HasColumnName("id");']
    for k, f in e["fields"].items():
        name, record = names[k]
        lines.append(f'            t.Property(x => x.{name}).HasColumnName("{k}").HasColumnType("{_column(f)}");')
        if record:
            lines.append(f"            t.HasOne(x => x.{record}).WithMany().HasForeignKey(x => x.{name}).OnDelete(DeleteBehavior.{'Cascade' if f.get('cascade') else 'Restrict'});")
        if f.get("unique"):
            lines.append(f"            t.HasIndex(x => x.{name}).IsUnique();")
    if "sys_version" in names:  # a change of a record that somebody else changed meanwhile is refused, as in the application
        lines.append(f"            t.Property(x => x.{names['sys_version'][0]}).IsConcurrencyToken();")
    return f"        model.Entity<{camel(table)}>(t =>\n        {{\n" + "\n".join(lines) + "\n        });\n"


def files(tables: dict[str, Any], steps: int, database: str) -> dict[str, str]:
    note = f"// {rule_code.NOTE}\n"
    out = {"Data/Data.csproj": PROJECT.replace("VERSION", VERSION), "Data/Program.cs": note + PROGRAM.replace("{{DATABASE}}", database),
           "Data/Entities.cs": note + "namespace Application.Data.Tables;\n\n" + "\n".join(_class(n, e) for n, e in tables.items()),
           "Data/AppDbContext.cs": note + CONTEXT.replace("SETS", "\n".join(f"    public DbSet<{camel(n)}> {camel(n)} => Set<{camel(n)}>();" for n in tables))
           .replace("MODEL", "\n".join(_model(n, e) for n, e in tables.items()).rstrip()),
           "Data/Migrations/Step.cs": note + STEP}
    for i in range(1, steps + 1):
        out[f"Data/Migrations/Step{i:04d}.cs"] = note + ONE.replace("NUMBER", f"{i:04d}").replace("COUNT", str(i))
    return out


PROJECT = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net10.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
    <AssemblyName>Application.Data</AssemblyName>
    <RootNamespace>Application.Data</RootNamespace>
    <InvariantGlobalization>false</InvariantGlobalization>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Microsoft.EntityFrameworkCore.SqlServer" Version="VERSION" />
    <EmbeddedResource Include="../Application/database/*.sqlsrv.sql" LogicalName="%(Filename)%(Extension)" />
  </ItemGroup>
</Project>
"""

CONTEXT = """using Application.Data.Tables;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Diagnostics;

namespace Application.Data;

/// <summary>All tables of the application. Writing through this context skips the rules, rights and the audit of the application: use it to read,
/// and change records through the API.</summary>
public sealed class AppDbContext(DbContextOptions<AppDbContext> options) : DbContext(options)
{
SETS

    // The migrations come from the blueprint, not from a comparison of this model with an earlier one.
    protected override void OnConfiguring(DbContextOptionsBuilder builder) => builder.ConfigureWarnings(w => w.Ignore(RelationalEventId.PendingModelChangesWarning));

    protected override void OnModelCreating(ModelBuilder model)
    {
MODEL
    }
}
"""

STEP = """using Microsoft.EntityFrameworkCore.Migrations;

namespace Application.Data.Migrations;

/// <summary>One step of the database: the SQL that the application runs at its start, unless the application has done it already.</summary>
public abstract class Step(int number) : Migration
{
    protected override void Up(MigrationBuilder builder)
    {
        builder.Sql("IF OBJECT_ID('sys_migrations') IS NULL CREATE TABLE sys_migrations (step INTEGER NOT NULL PRIMARY KEY, done_at VARCHAR(30) NOT NULL)");
        using var stream = typeof(Step).Assembly.GetManifestResourceStream($"{number:0000}.sqlsrv.sql") ?? throw new InvalidOperationException($"Step {number} is missing.");
        using var reader = new StreamReader(stream);
        foreach (var text in reader.ReadToEnd().Replace("\\r\\n", "\\n").Split(";\\n\\n").Where(s => !string.IsNullOrWhiteSpace(s)))
        {
            builder.Sql($"IF NOT EXISTS (SELECT 1 FROM sys_migrations WHERE step = {number}) EXEC(N'{text.Replace("'", "''")}')");
        }
        builder.Sql($"IF NOT EXISTS (SELECT 1 FROM sys_migrations WHERE step = {number}) INSERT INTO sys_migrations (step, done_at) VALUES ({number}, CONVERT(VARCHAR(19), SYSUTCDATETIME(), 126))");
    }

    protected override void Down(MigrationBuilder builder) => throw new NotSupportedException("The steps of the database only go forward. Restore the backup instead.");
}
"""

ONE = """using Microsoft.EntityFrameworkCore.Infrastructure;
using Microsoft.EntityFrameworkCore.Migrations;

namespace Application.Data.Migrations;

[DbContext(typeof(AppDbContext)), Migration("NUMBER_step")]
public sealed class StepNUMBER() : Step(COUNT);
"""

PROGRAM = """using System.Collections;
using System.Reflection;
using Application.Data;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Infrastructure;
using Microsoft.EntityFrameworkCore.Migrations;

// migrate      brings the database to the present version
// script FILE  writes the SQL for it, for a database team
// check        reads one record of every table through its class and says how many there are
string Set(string name, string other) => Environment.GetEnvironmentVariable(name) is { Length: > 0 } given ? given : other;
var host = Set("DB_HOST", "127.0.0.1");
var made = new SqlConnectionStringBuilder
{
    DataSource = Set("DB_PORT", "") is { Length: > 0 } port ? $"{host},{int.Parse(port)}" : host, InitialCatalog = Set("DB_DATABASE", "{{DATABASE}}"),
    Encrypt = SqlConnectionEncryptOption.Mandatory, TrustServerCertificate = Set("DB_SSLMODE", "") == "require",
};
if (Set("DB_USERNAME", "") is { Length: > 0 } user)
{
    made.UserID = user;
    made.Password = Set("DB_PASSWORD", "");
}
else
{
    made.IntegratedSecurity = true;
}
using var db = new AppDbContext(new DbContextOptionsBuilder<AppDbContext>().UseSqlServer(made.ConnectionString).Options);
switch (args.FirstOrDefault())
{
    case "migrate":
        db.Database.Migrate();
        Console.WriteLine("The database has the present version.");
        return 0;
    case "script" when args.Length == 2:
        File.WriteAllText(args[1], Look.Steps(db));
        return 0;
    case "check":
        foreach (var type in db.Model.GetEntityTypes().OrderBy(t => t.GetTableName(), StringComparer.Ordinal))
        {
            var (count, first) = ((int, int))typeof(Look).GetMethod(nameof(Look.At), BindingFlags.Public | BindingFlags.Static)!.MakeGenericMethod(type.ClrType).Invoke(null, [db])!;
            Console.WriteLine($"{type.GetTableName()}: {count}{(count > 0 && first == 0 ? " UNREADABLE" : "")}");
        }
        return 0;
    default:
        Console.Error.WriteLine("Use: migrate, script FILE or check");
        return 2;
}

/// <summary>Reads a table through its class.</summary>
public static class Look
{
    public static (int Count, int First) At<T>(AppDbContext db) where T : class => (db.Set<T>().Count(), ((ICollection)db.Set<T>().AsNoTracking().Take(1).ToList()).Count);

    public static string Steps(AppDbContext db) => db.GetService<IMigrator>().GenerateScript();
}
"""
