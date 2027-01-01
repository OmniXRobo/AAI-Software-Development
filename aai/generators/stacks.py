"""What AAI and the person need to know of each back end: names, versions, tools and commands. Commands run in the project folder."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

FRONT_BUILD = [["npm", "--prefix", "frontend", "ci", "--no-audit", "--no-fund"], ["npm", "--prefix", "frontend", "run", "build"]]
FRONT_TEST = [["npm", "--prefix", "frontend", "test"]]


@dataclass(frozen=True)
class Stack:
    id: str
    language: str
    framework: str
    orm: str
    unit_test: str
    package_manager: str
    tools: dict[str, str]  # program -> the oldest version that fits
    install: tuple[list[str], ...]  # packages of the server part
    test: tuple[list[str], ...]
    build: tuple[list[str], ...]  # after the front end, whose files go into the server part
    prepare: tuple[list[str], ...]  # database and first account, before the start
    start: list[str]
    tick: list[str]
    rules: str  # where the generated rules and workflows are
    tests: str
    where: str  # what holds the entities


STACKS: dict[str, Stack] = {
    "laravel": Stack(
        "laravel", "PHP 8.3", "Laravel 13", "Eloquent and the query builder", "PHPUnit", "Composer", {"php": "8.3", "composer": "2.2", "node": "22.12", "npm": "10"},
        (["composer", "--working-dir=backend", "install", "--no-interaction", "--no-progress"],), (["php", "backend/vendor/bin/phpunit", "-c", "backend/phpunit.xml"],), (),
        (["php", "backend/artisan", "app:prepare"],), ["php", "-S", "127.0.0.1:{port}", "-t", "backend/public", "backend/server.php"], ["php", "backend/artisan", "app:tick"],
        "backend/app/Rules", "backend/tests", "backend/app/Models"),
    "spring": Stack(
        "spring", "Java 17", "Spring Boot 4.2", "Spring JDBC", "JUnit", "Maven", {"java": "17", "mvn": "3.8", "node": "22.12", "npm": "10"},
        (), (["mvn", "-B", "-q", "-f", "backend/pom.xml", "test"],), (["mvn", "-B", "-q", "-f", "backend/pom.xml", "package", "-DskipTests"],),
        (), ["java", "-jar", "backend/target/application.jar"], ["java", "-jar", "backend/target/application.jar", "tick"],
        "backend/src/main/java/application/rules", "backend/src/test/java/application", "backend/src/main/resources/definition.json"),
    "aspnet": Stack(
        "aspnet", "C# 12", "ASP.NET Core 8 or 10", "ADO.NET", "xUnit", "NuGet", {"dotnet": "8.0", "node": "22.12", "npm": "10"},
        (), (["dotnet", "test", "backend/Tests", "--nologo"],), (["dotnet", "publish", "backend/Application", "-c", "Release", "-o", "backend/out", "--nologo", "-v", "q"],),
        (), ["dotnet", "backend/out/Application.dll"], ["dotnet", "backend/out/Application.dll", "tick"],
        "backend/Application/Rules", "backend/Tests", "backend/Application/definition.json"),
}

# The fields of the technology choice. ``ready``: a generator has passed the conformance checks with it. The others are shown
# with the way that exists for them, so nobody takes a name in a list for a finished generator.
DEFAULTS = {"language": "PHP", "framework": "Laravel", "frontend": "React + TypeScript", "database": "PostgreSQL", "orm": "Eloquent", "api": "REST + OpenAPI",
            "ui_test": "Playwright", "unit_test": "PHPUnit", "performance_test": "Apache JMeter", "package_manager": "Composer + npm", "build_tool": "Vite",
            "deployment": "Windows Server or Linux, without internet"}
CHOICES: dict[str, list[dict[str, Any]]] = {
    "framework": [{"id": "laravel", "label": "PHP, Laravel", "ready": True}, {"id": "spring", "label": "Java, Spring Boot", "ready": True},
                  {"id": "aspnet", "label": "C#, ASP.NET Core", "ready": True}],
    "frontend": [{"id": "react", "label": "React + TypeScript", "ready": True}, {"id": "angular", "label": "Angular", "ready": False}, {"id": "vue", "label": "Vue", "ready": False},
                 {"id": "server", "label": "Pages made by the server", "ready": False}],
    "database": [{"id": "postgresql", "label": "PostgreSQL", "ready": True}, {"id": "sqlite", "label": "SQLite", "ready": True},
                 {"id": "sqlserver", "label": "Microsoft SQL Server", "ready": True, "only": ("aspnet",)}, {"id": "mysql", "label": "MySQL", "ready": False}],
    "deployment": [{"id": "windows", "label": "Windows Server", "ready": True}, {"id": "linux", "label": "Linux", "ready": True}],
}
STANDARD = {"framework": "laravel", "frontend": "react", "database": "postgresql", "deployment": "windows"}


def described(choice: dict[str, str]) -> dict[str, str]:
    """All fields of the technology that follow from the four choices."""
    s = STACKS[choice["framework"]]
    label = {k: next(c["label"] for c in CHOICES[k] if c["id"] == choice[k]) for k in ("frontend", "database", "deployment")}
    return {"language": s.language, "framework": s.framework, "frontend": label["frontend"], "database": label["database"], "orm": s.orm, "api": "REST with an OpenAPI description",
            "ui_test": "Playwright", "unit_test": f"{s.unit_test} and Vitest", "performance_test": "Apache JMeter", "package_manager": f"{s.package_manager} and npm",
            "build_tool": "Vite" + ("" if s.id == "laravel" else f" and {'Maven' if s.id == 'spring' else 'the .NET SDK'}"), "deployment": label["deployment"]}


def problems(choice: Any) -> list[str]:
    if not isinstance(choice, dict) or set(choice) - {*CHOICES, "orm"}:
        return [f"The technology has the parts {', '.join(CHOICES)}."]
    out = []
    if choice.get("orm") not in (None, "efcore"):
        out.append("The part orm can only be efcore: classes and migrations for Entity Framework Core beside the application.")
    elif choice.get("orm") and choice.get("database") != "sqlserver":
        out.append("The classes for Entity Framework Core are made for Microsoft SQL Server.")
    for key, options in CHOICES.items():
        found = next((c for c in options if c["id"] == choice.get(key)), None)
        if found is None:
            out.append(f"Choose the {key}: {', '.join(c['id'] for c in options)}.")
        elif not found["ready"]:
            out.append(f"{found['label']} has no generator that passed the conformance checks. Choose "
                       f"{' or '.join(c['label'] for c in options if c['ready'])}, or let the development agent write the application.")
        elif choice.get("framework") not in found.get("only", (choice.get("framework"),)):
            out.append(f"{found['label']} is generated only with {' or '.join(STACKS[s].framework for s in found['only'])}.")
    return out


def commands(stack: str) -> list[list[str]]:
    """Build and test of the whole application, in this order."""
    s = STACKS[stack]
    return [*s.install, *FRONT_BUILD, *FRONT_TEST, *s.build, *s.test]


def recommend(bp: dict[str, Any], installed: set[str]) -> dict[str, Any]:
    """The advice for this application, with reasons a person can check. It never decides."""
    entities, flows = len(bp["data_model"]["entities"]), len(bp.get("workflows", {}))
    missing = {k: sorted(set(s.tools) - installed) for k, s in STACKS.items()}
    words = " ".join(str(x) for x in (bp["project"].get("summary", ""), *(d.get("text", "") for d in bp.get("deployment_requirements", [])))).lower()
    named = [k for k, w in (("laravel", ("php", "laravel")), ("spring", ("java", "spring")), ("aspnet", (".net", "c#", "asp.net"))) if any(x in words for x in w)]
    best = named[0] if len(named) == 1 else next((k for k in ("laravel", "spring", "aspnet") if not missing[k]), "laravel")
    why = [f"The blueprint names {STACKS[best].framework.split()[0]}." if len(named) == 1 else
           "It is the standard of this installation." if best == "laravel" else f"All its tools are on this computer; for Laravel are missing: {', '.join(missing['laravel'])}.",
           f"All three back ends make the same application from this blueprint ({entities} tables, {flows} workflows), with the same addresses and the same checks. The choice is"
           " therefore about the people and the servers you have, not about functions."]
    trade = {"laravel": "Smallest packages and quickest start; needs PHP on the server and a web server such as Apache, nginx or IIS in front of it.",
             "spring": "One file that starts with Java alone and serves many requests at once; needs the most memory, about 400 to 700 MB.",
             "aspnet": "Runs as a Windows service or behind IIS without anything else; the natural choice where the servers are Windows and the team writes C#."}
    return {"choice": {**STANDARD, "framework": best}, "reasons": why,
            "options": [{"id": k, "label": s.framework, "for_and_against": trade[k], "missing_tools": missing[k]} for k, s in STACKS.items()]}
