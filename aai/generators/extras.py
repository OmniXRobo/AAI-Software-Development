"""Files beside the program: the description of the API, the documents, the load tests and the backup scripts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from ..engineering import blueprint, datamodel, workflow
from .stacks import FRONT_BUILD, STACKS, commands

FIELD_CODES = ["required", "invalid", "too_long", "too_short", "too_small", "too_large", "not_allowed", "not_found", "dependent", "duplicate", "unknown", "not_permitted"]


# --- API -----------------------------------------------------------------------------------------------------------------------
def _json(schema: dict) -> dict:
    return {"content": {"application/json": {"schema": schema}}}


def _ref(name: str) -> dict:
    return {"$ref": f"#/components/schemas/{name}"}


def _value(f: dict[str, Any]) -> dict[str, Any]:
    kind = {"integer": "integer", "reference": "integer", "boolean": "boolean"}.get(f["type"], "string")
    out: dict[str, Any] = {"type": [kind, "null"], "title": f["label"]}
    if f["type"] == "decimal":
        out |= {"pattern": r"^-?[0-9]+(\.[0-9]+)?$", "description": f"At most {f['scale']} digits after the point; a text, so that no digit is lost."}
    if f["type"] == "date":
        out["format"] = "date"
    if f["type"] == "datetime":
        out["description"] = "Time in UTC without a zone, such as 2026-12-31T09:30:00."
    if f["type"] == "reference":
        out["description"] = f"The id of a record of {f['to']}." + (f" It must belong to: {', '.join(f['filter_by'])}." if f["filter_by"] else "")
    if f["length"]:
        out["maxLength"] = f["length"]
    if f["type"] == "integer":
        out |= {k: f[n] for k, n in (("minimum", "min"), ("maximum", "max")) if f[n] is not None}
    if f["values"]:
        out["enum"] = [v["value"] for v in f["values"]] + [None]
    if f["given"]:
        out["readOnly"] = True
    return out


def openapi(app: dict[str, Any], version: str) -> dict[str, Any]:
    error = {"type": "object", "properties": {"error": {"type": "object", "properties": {
        "code": {"type": "string"}, "message": {"type": "string"}, "reasons": {"type": "array", "items": {"type": "string"}},
        "fields": {"type": "object", "additionalProperties": {"enum": FIELD_CODES}, "description": "Field -> why its value was refused"}}}}}
    schemas: dict[str, Any] = {"Error": error, "Done": {"type": "object", "properties": {"done": {"const": True}}}}
    paths: dict[str, Any] = {}

    def add(method: str, path: str, tag: str, what: str, answer: dict | None = None, body: dict | None = None, *, status: str = "200", query: list | None = None,
            open_: bool = False, once: bool = False) -> None:
        names = [p[1:-1] for p in path.split("/") if p.startswith("{")]
        given = [{"name": n, "in": "path", "required": True, "schema": {"type": "integer" if n in ("id", "file") else "string"}} for n in names] + (query or [])
        if once:
            given.append({"name": "Idempotency-Key", "in": "header", "schema": {"type": "string", "maxLength": 100}, "description": "The same key gives the same answer and does nothing twice."})
        op: dict[str, Any] = {"tags": [tag], "summary": what, "operationId": f"{method}_{path.strip('/').replace('/', '_').replace('{', '').replace('}', '')}", "parameters": given,
                              "responses": {status: {"description": "Done", **(_json(answer) if answer else {})}, "4XX": {"description": "Refused", **_json(_ref("Error"))}}}
        if body:
            op["requestBody"] = {"required": True, **_json(body)}
        if open_:
            op["security"] = []
        paths.setdefault("/api" + path, {})[method] = op

    def obj(**p: Any) -> dict:
        return {"type": "object", "properties": p}
    text, number = {"type": "string"}, {"type": "integer"}
    add("get", "/health", "session", "Whether the application and its database answer", obj(status={"const": "ok"}, blueprint=text), open_=True)
    add("post", "/login", "session", "Sign in. The answer also sets the cookie app_session", obj(token=text, must_change={"type": "boolean"}), obj(username=text, password=text), open_=True)
    add("post", "/logout", "session", "Sign out", _ref("Done"))
    add("post", "/password", "session", "Change the own password", _ref("Done"), obj(old=text, new=text))
    add("get", "/meta", "session", "What this person may see: entities, fields, steps, reports", {"type": "object"})
    add("post", "/substitute", "session", "Give the own roles to somebody until a time", {"type": "object"}, obj(username=text, until=text))
    listing = [{"name": n, "in": "query", "schema": s, "description": d} for n, s, d in (
        ("filter", text, 'JSON list of {"field", "op", "value"}; op is =, !=, <, <=, >, >=, in, contains, is_empty or is_not_empty'), ("q", text, "Search text"),
        ("sort", text, "Name of a field"), ("dir", {"enum": ["asc", "desc"]}, "Direction"), ("page", {"type": "integer", "minimum": 1}, "Page"),
        ("size", {"type": "integer", "minimum": 1, "maximum": 200}, "Records on a page"))]
    for name, e in app["entities"].items():
        title = name.title().replace("_", "")
        values = {"type": "object", "properties": {n: _value(f) for n, f in e["fields"].items()}, "additionalProperties": False}
        need = [n for n, f in e["fields"].items() if f["required"] and not f["given"] and f["default"] is None]
        schemas[f"{title}Values"] = values
        schemas[title] = obj(id=number, version=number, number=text, state=text, updated_at=text, updated_by=text, values=_ref(f"{title}Values"),
                             labels={"type": "object", "additionalProperties": text, "description": "Names of the records that references point to"})
        base = f"/records/{name}"
        add("get", base, name, f"{e['plural']}: a page", obj(items={"type": "array", "items": _ref(title)}, total=number, page=number, size=number), query=listing)
        add("post", base, name, f"New: {e['label']}", _ref(title), obj(values={**_ref(f"{title}Values"), "description": f"Needed: {', '.join(need) or 'nothing'}"}), status="201", once=True)
        add("get", f"{base}/export", name, "The table as a CSV file", query=listing)
        add("post", f"{base}/import", name, "Lines of a CSV file: all or none", obj(imported=number, lines=number, errors={"type": "array"}), obj(csv=text, **{"try": {"type": "boolean"}}))
        add("get", base + "/{id}", name, f"One record: {e['label']}", _ref(title))
        add("put", base + "/{id}", name, "Change; version is the one that was read", _ref(title), obj(version=number, values=_ref(f"{title}Values")))
        add("delete", base + "/{id}", name, "Delete", _ref("Done"), query=[{"name": "version", "in": "query", "required": True, "schema": number}])
        add("get", base + "/{id}/audit", name, "Who changed what", {"type": "array"})
        if e["workflow"]:
            steps = [*e["workflow"]["transitions"], *(["approve", "reject", "delegate", "withdraw"] if any(t["approvals"] for t in e["workflow"]["transitions"].values()) else [])]
            add("post", base + "/{id}/actions/{action}", name, f"One step of the workflow: {', '.join(steps)}", _ref(title), obj(version=number, comment=text, to=text), once=True)
        if e["reversal"]:
            add("post", base + "/{id}/reverse", name, "Correct a posted record by a second one", _ref(title), obj(comment=text), status="201", once=True)
        if e.get("copies"):
            add("post", base + "/{id}/copy", name, "A copy at another time, with its lines", _ref(title), obj(start=text), status="201", once=True)
        if "available" in e:
            add("get", base + "/{id}/calendar", name, "When it is used, and why it is not available", {"type": "object"}, query=[{"name": n, "in": "query", "required": True, "schema": text} for n in ("from", "to")])
        if e["attachments"]:
            add("get", base + "/{id}/files", name, "Attached files", {"type": "array"})
            add("post", base + "/{id}/files", name, "Attach a file; the same name makes the next version", {"type": "array"},
                obj(name=text, content={"type": "string", "contentEncoding": "base64"}), status="201")
            add("get", base + "/{id}/files/{file}", name, "The content of a file")
        for f, s in e["fields"].items():
            if s["type"] == "reference":
                add("get", f"/options/{name}/{f}", name, f"Choices for {s['label']}", {"type": "array", "items": obj(id=number, label=text)},
                    query=[{"name": "parents", "in": "query", "schema": text, "description": "JSON with the values it depends on" + (f": {', '.join(s['filter_by'])}" if s["filter_by"] else "")},
                           {"name": "q", "in": "query", "schema": text}])
    for key, r in app["reports"].items():
        add("get", f"/reports/{key}", "reports", r["label"], {"type": "object"})
    add("get", "/dashboard", "reports", "Tasks, reports and messages of this person", {"type": "object"})
    add("get", "/notes", "messages", "Messages", {"type": "array"})
    add("post", "/notes/seen", "messages", "Mark all as read", _ref("Done"))
    add("get", "/views/{entity}", "views", "Saved views of a table", {"type": "array"})
    add("post", "/views/{entity}", "views", "Save a view", {"type": "array"}, obj(name=text, settings={"type": "object"}))
    add("delete", "/views/{entity}", "views", "Delete a view", {"type": "array"}, query=[{"name": "id", "in": "query", "required": True, "schema": number}])
    for what, one in (("users", "account"), ("units", "company, branch or department")):
        add("get", f"/{what}", "administration", f"All: {one}", {"type": "array"})
        add("post", f"/{what}", "administration", f"New {one}", {"type": "array"}, {"type": "object"})
        add("put", f"/{what}/{{id}}", "administration", f"Change an {one}" if one == "account" else f"Change a {one}", {"type": "array"}, {"type": "object"})
    add("get", "/audit", "administration", "The log of all changes", {"type": "object"}, query=[{"name": "page", "in": "query", "schema": number}])
    if app.get("manual"):
        add("get", "/help", "help", "The manual", {"type": "object"})
        add("post", "/help/questions", "help", "The parts of the manual that answer a question, or none", obj(found={"type": "boolean"}, parts={"type": "array"}), obj(text=text))
    if app.get("rights"):
        add("get", "/roles", "administration", "All rights, and which role holds them", {"type": "object"})
        add("put", "/roles/{role}", "administration", "Change rights of a role, or whether it counts; conflicting duties need a reason", {"type": "object"}, obj(rights={"type": "object", "additionalProperties": {"type": "boolean"}}, active={"type": "boolean"}, reason=text))
        add("delete", "/roles/{role}", "administration", "Close a role that nobody holds", {"type": "object"})
    if app.get("defects"):
        add("get", "/defects", "defects", "Errors of the application", {"type": "object"}, query=[{"name": n, "in": "query", "schema": x} for n, x in (("state", text), ("page", number))])
        add("post", "/defects", "defects", "Tell about a problem", obj(number=number), obj(kind=text, text=text, place=text), status="201")
        add("post", "/defects/{id}/status", "defects", "The next state of a defect", {"type": "object"}, obj(state=text, severity=text, version=text, note=text))
        add("post", "/defects/{id}/analysis", "defects", "A first analysis with a proposal; it changes nothing else", {"type": "object"})
    if app.get("assistant"):
        add("post", "/assistant/messages", "assistant", "Say something to the assistant, or choose one of its choices; nothing is saved", {"type": "object"}, obj(text=text, field=text, value=text, draft={"type": "object"}))
        add("post", "/assistant/confirm", "assistant", "Save the summary that the person has seen", obj(entity=text, id=number, number=text), obj(proposal=number), status="201")
        add("post", "/assistant/fills", "assistant", "A note that the assistant filled in the form in the page, or was stopped; without the values", obj(ok={"type": "boolean"}),
            obj(entity=text, fields={"type": "array", "items": text}, stopped={"type": "boolean"}), status="201")
        add("get", "/assistant/actions", "assistant", "What the assistant did", {"type": "object"}, query=[{"name": n, "in": "query", "schema": x} for n, x in (("username", text), ("result", text), ("from", text), ("until", text), ("page", number))])
    return {"openapi": "3.1.0", "info": {"title": app["name"], "version": version, "description": "Made by AAI from the approved blueprint. Requests with the cookie also need the header"
                                                                                                  " X-Requested-With: app when they change something."},
            "paths": paths, "security": [{"bearer": []}, {"cookie": []}],
            "components": {"schemas": schemas, "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}, "cookie": {"type": "apiKey", "in": "cookie", "name": "app_session"}}}}


# --- load tests (Apache JMeter) ------------------------------------------------------------------------------------------------
# name -> (what it answers, groups of (users, seconds before, seconds to start all, seconds of work))
LOADS: dict[str, tuple[str, list[tuple[str, str, str, str]]]] = {
    "load": ("Does it stay quick with the usual number of people?", [("${__P(threads,10)}", "0", "10", "${__P(seconds,60)}")]),
    "stress": ("Where does it become slow? Ten more people every 30 seconds.", [("10", str(i * 30), "10", str(150 - i * 30)) for i in range(5)]),
    "spike": ("Does it survive a sudden crowd and recover?", [("5", "0", "5", "120"), ("45", "40", "2", "30")]),
    "endurance": ("Does it stay quick for half an hour, or does something grow?", [("${__P(threads,10)}", "0", "30", "${__P(seconds,1700)}")]),
}


def _prop(name: str, value: Any, kind: str = "string") -> str:
    return f"<{kind}Prop name={quoteattr(name)}>{escape(str(value).lower() if kind == 'bool' else str(value))}</{kind}Prop>"


def _request(name: str, path: str, *, body: str = "") -> str:
    arguments = ('<elementProp name="HTTPsampler.Arguments" elementType="Arguments"><collectionProp name="Arguments.arguments">'
                 + (f'<elementProp name="" elementType="HTTPArgument">{_prop("HTTPArgument.always_encode", False, "bool")}{_prop("Argument.value", body)}{_prop("Argument.metadata", "=")}</elementProp>'
                    if body else "") + "</collectionProp></elementProp>")
    return (f'<HTTPSamplerProxy guiclass="HttpTestSampleGui" testclass="HTTPSamplerProxy" testname={quoteattr(name)} enabled="true">{_prop("HTTPSampler.postBodyRaw", bool(body), "bool")}{arguments}'
            f'{_prop("HTTPSampler.path", path)}{_prop("HTTPSampler.method", "POST" if body else "GET")}{_prop("HTTPSampler.use_keepalive", True, "bool")}</HTTPSamplerProxy>')


def jmx(app: dict[str, Any], kind: str) -> str:
    what, groups = LOADS[kind]
    read = [n for n, e in app["entities"].items() if not e["screen"]["hidden"]]
    read = sorted(read, key=lambda n: not app["entities"][n]["workflow"])[:4]  # tables with a workflow do the most work
    calls = [("Home", "/api/dashboard"), *((f"List {n}", f"/api/records/{n}?size=25") for n in read), *((f"Search {n}", f"/api/records/{n}?q=a&amp;size=25".replace("&amp;", "&")) for n in read[:2]),
             *((f"Report {r}", f"/api/reports/{r}") for r in list(app["reports"])[:2])]
    extract = ('<JSONPostProcessor guiclass="JSONPostProcessorGui" testclass="JSONPostProcessor" testname="Token" enabled="true">'
               f'{_prop("JSONPostProcessor.referenceNames", "token")}{_prop("JSONPostProcessor.jsonPathExprs", "$.token")}{_prop("JSONPostProcessor.match_numbers", "1")}</JSONPostProcessor><hashTree/>')
    header = ('<HeaderManager guiclass="HeaderPanel" testclass="HeaderManager" testname="Headers" enabled="true"><collectionProp name="HeaderManager.headers">'
              + "".join(f'<elementProp name="" elementType="Header">{_prop("Header.name", n)}{_prop("Header.value", v)}</elementProp>'
                        for n, v in (("Content-Type", "application/json"), ("Authorization", "Bearer ${token}")))
              + "</collectionProp></HeaderManager><hashTree/>")
    pause = f'<ConstantTimer guiclass="ConstantTimerGui" testclass="ConstantTimer" testname="Pause" enabled="true">{_prop("ConstantTimer.delay", "${__P(pause,500)}")}</ConstantTimer><hashTree/>'
    sign_in = ('<OnceOnlyController guiclass="OnceOnlyControllerGui" testclass="OnceOnlyController" testname="Once" enabled="true"/><hashTree>'
               + _request("Sign in", "/api/login", body='{"username":"${__P(username,load-test)}","password":"${__P(password)}"}') + f"<hashTree>{extract}</hashTree></hashTree>")
    steps = "".join(_request(n, p) + "<hashTree/>" for n, p in calls)
    threads = "".join(
        f'<ThreadGroup guiclass="ThreadGroupGui" testclass="ThreadGroup" testname="People {i}" enabled="true">{_prop("ThreadGroup.on_sample_error", "continue")}'
        '<elementProp name="ThreadGroup.main_controller" elementType="LoopController" guiclass="LoopControlPanel" testclass="LoopController">'
        f'{_prop("LoopController.continue_forever", False, "bool")}{_prop("LoopController.loops", "${__P(loops,-1)}")}</elementProp>{_prop("ThreadGroup.num_threads", users)}'
        f'{_prop("ThreadGroup.ramp_time", ramp)}{_prop("ThreadGroup.scheduler", True, "bool")}{_prop("ThreadGroup.duration", seconds)}{_prop("ThreadGroup.delay", wait)}</ThreadGroup>'
        f"<hashTree>{sign_in}{steps}{pause}</hashTree>" for i, (users, wait, ramp, seconds) in enumerate(groups, 1))
    defaults = ('<ConfigTestElement guiclass="HttpDefaultsGui" testclass="ConfigTestElement" testname="Server" enabled="true">'
                '<elementProp name="HTTPsampler.Arguments" elementType="Arguments"><collectionProp name="Arguments.arguments"/></elementProp>'
                f'{_prop("HTTPSampler.domain", "${__P(target_host,127.0.0.1)}")}{_prop("HTTPSampler.port", "${__P(target_port,8000)}")}{_prop("HTTPSampler.protocol", "${__P(target_protocol,http)}")}'
                f'{_prop("HTTPSampler.connect_timeout", "10000")}{_prop("HTTPSampler.response_timeout", "60000")}</ConfigTestElement><hashTree/>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<jmeterTestPlan version="1.2" properties="5.0" jmeter="5.6.3"><hashTree>'
            f'<TestPlan guiclass="TestPlanGui" testclass="TestPlan" testname={quoteattr(app["name"] + ": " + kind)} enabled="true">{_prop("TestPlan.comments", what)}'
            '<elementProp name="TestPlan.user_defined_variables" elementType="Arguments"><collectionProp name="Arguments.arguments"/></elementProp></TestPlan>'
            f"<hashTree>{defaults}{header}{threads}</hashTree></hashTree></jmeterTestPlan>\n").replace("><", ">\n<")


# --- documents ------------------------------------------------------------------------------------------------------------------
def _table(heads: list[str], rows: list[list[Any]]) -> str:
    def cell(v: Any) -> str:
        return str(v if v is not None else "").replace("|", "\\|").replace("\n", " ")
    return "\n".join(["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads), *("| " + " | ".join(map(cell, r)) + " |" for r in rows)]) + "\n"


def _lines(words: list[list[str]]) -> str:
    return "\n".join(" ".join(w) for w in words)


def readme(bp: dict[str, Any], stack: str, slug: str) -> str:
    s = STACKS[stack]
    first = [*s.prepare, [x.replace("{port}", "8000") for x in s.start]]
    return f"""# {bp['project']['name']}

{bp['project'].get('summary', '')}

Made by AAI from the approved blueprint in `.aai/blueprint.json`: {s.language} with {s.framework}, {s.orm}, {_engine(bp)} or SQLite, and a user interface in React and TypeScript.

## Try it on one computer

Needed: {', '.join(f'{n} {v} or newer' for n, v in s.tools.items())}.

```
{_lines(commands(stack))}
```

Then set `DB_CONNECTION=sqlite` and `APP_ADMIN_PASSWORD` (at least 12 characters) in the environment, start it and open http://127.0.0.1:8000. The first account is `admin`.

```
{_lines(first)}
```

## Folders

- `backend/`: the server part. `{s.rules}` holds the approved rules and workflows as program code.
- `frontend/`: the user interface. Its build goes into the server part, so one program serves both.
- `docs/`: API (`openapi.json`), data, access, workflows, requirements, deployment, user guide.
- `tests/load/`: JMeter plans. `scripts/`: backup and restore.

## Changing it

Change the blueprint in AAI and generate again: only the files that must change are written, and the database gets a new step. A file that you changed yourself is never overwritten; the new
version is put beside it as `<name>.aai-new`. For your own code there are places that AAI never touches: {', '.join(f'`{x}`' for x in _own(stack))}.
"""


def _own(stack: str) -> list[str]:
    from . import BACKENDS, FRONT_OWN
    return [*BACKENDS[stack].OWN, *FRONT_OWN]


SERVER = {
    "laravel": """The server needs PHP with the extensions bcmath, fileinfo, mbstring, pdo_pgsql and openssl, and a web server that sends every address that is no file to `backend/public/index.php`.

- Copy `backend/.env.example` to `backend/.env` and fill it in. Only the service account may read it.
- Install without the tools for development: `composer --working-dir=backend install --no-dev --optimize-autoloader`
- The web server may write only to `backend/storage` and `backend/bootstrap/cache`.
- Apache: set DocumentRoot to `backend/public` with `AllowOverride All`. nginx: `try_files $uri /index.php?$query_string;`. IIS: PHP with FastCGI and a URL rewrite rule with the same meaning.
- The regular job: a line in cron or in the Windows Task Scheduler that runs `php backend/artisan schedule:run` every minute.""",
    "spring": """The server needs only Java 17 or newer and the file `backend/target/application.jar`. It brings its own web server.

- Set the variables below in the environment of the service.
- Linux: a systemd service with `ExecStart=java -jar application.jar` and its own user. Windows: a service made with a service wrapper that your organisation has approved.
- The regular job runs inside the program every 15 minutes.""",
    "aspnet": """The server needs the ASP.NET Core Runtime (8 or 10, the one that built it) and the folder `backend/out`. Build it on the kind of system it will run on: a Windows server needs a build made on Windows, because of the time zones. It brings its own web server.

- Set the variables below in the environment of the service.
- Windows: WINDOWS_SERVICE Linux: a systemd service with its own user.
- The regular job runs inside the program every 15 minutes.""",
}


def _engine(bp: dict[str, Any]) -> str:
    return "Microsoft SQL Server, PostgreSQL" if (bp.get("stack") or {}).get("database") == "sqlserver" else "PostgreSQL"


def _database(slug: str, sqlserver: bool) -> str:
    if not sqlserver:
        return f"""PostgreSQL 14 or newer. An administrator creates one role and one database for the application:

```
CREATE ROLE {slug} LOGIN;
\\password {slug}
CREATE DATABASE {slug} OWNER {slug} ENCODING 'UTF8';
```"""
    from .aspnet import COLLATION
    return f"""Microsoft SQL Server 2019 or newer (tested with 2022). The Developer edition is free for development and tests and not permitted in production; there use Express, Standard or
Enterprise. An administrator creates one login and one database for the application:

```
CREATE DATABASE {slug} COLLATE {COLLATION};
ALTER DATABASE {slug} SET READ_COMMITTED_SNAPSHOT ON;
CREATE LOGIN {slug} WITH PASSWORD = '<a long password>', DEFAULT_DATABASE = {slug};
USE {slug};
CREATE USER {slug} FOR LOGIN {slug};
ALTER ROLE db_owner ADD MEMBER {slug};
```

The collation compares texts exactly, so `A1` and `a1` are two codes. With snapshot reading, a long report does not stop people who save. The application is owner of its own database only, because it
makes and changes its tables itself. With Windows sign-in, create the login from the service account instead and leave `DB_USERNAME` empty."""


def _windows(sqlserver: bool) -> str:
    if not sqlserver:  # without the package for services, sc.exe would stop the program after 30 seconds
        return "IIS with the ASP.NET Core Module and the folder `backend/out`, or a task of the Task Scheduler that runs `dotnet Application.dll` at the start of Windows with an account of its own."
    return ("the program can run as a Windows service, or in IIS with the ASP.NET Core Module. `scripts/install-test-server.ps1` installs a TEST beside other programs: an own SQL Server Express, the database and the service. "
            "Build for it with `dotnet publish backend/Application -c Release -r win-x64 --self-contained true -o backend/out`, start it with `-Check` first, and read its first lines.")


def _test_server(bp: dict[str, Any], slug: str) -> str:
    from .aspnet import COLLATION
    short = ("".join(w[0] for w in slug.split("_")) or "app").upper()[:10] + "TEST"
    title = str(bp["project"]["name"]).translate({ord(c): None for c in "\"`$\r\n"})
    text = (Path(__file__).parent / "windows_test_server.ps1").read_text(encoding="utf-8")
    return text.replace("COLLATION", COLLATION).replace("SLUG", slug).replace("TITLE", title).replace("'NAME'", f"'{short}'").replace("C:\\NAME", f"C:\\{short}")


def deployment(stack: str, slug: str, sqlserver: bool = False, assistant: bool = False, has_map: bool = False) -> str:
    s = STACKS[stack]
    return f"""# Putting it into use

## 1. Database

{_database(slug, sqlserver)}

The application makes its tables itself at the start and brings them to the present version. Make a backup before every new version.

## 2. Program

{SERVER[stack].replace('WINDOWS_SERVICE', _windows(sqlserver))}

## 3. Settings

{_table(['Variable', 'Meaning'], [['DB_CONNECTION', 'sqlsrv, pgsql, or sqlite for a trial' if sqlserver else 'pgsql, or sqlite for a trial'], ['DB_HOST, DB_PORT, DB_DATABASE', 'Where the database is'], ['DB_USERNAME, DB_PASSWORD', 'The role of the application'],
                                  ['DB_SSLMODE', 'SQL Server: the connection is always encrypted; require also accepts a certificate that nobody signed, for tests only' if sqlserver else 'require when the database is on another computer'], ['APP_ADMIN_PASSWORD', 'Password of the first account, used once; remove it afterwards'],
                                  ['APP_STORAGE', 'Folder of the attached files, outside the program'],
                                  *([['ASSISTANT_MODEL_URL, ASSISTANT_MODEL', 'Optional: address and name of a language model for the assistant, for example http://127.0.0.1:11434. It receives the sentences of people and the names in the lists, so it should run on your own server'],
                                     ['ASSISTANT_MODEL_KEY, ASSISTANT_MODEL_SECONDS', 'Optional: its key, and how long the assistant waits for it (8 seconds)'],
                                     ['ASSISTANT_MODEL_EFFORT', 'Optional: how much a model thinks before it answers, such as none or low. The assistant only sorts words, so a thinking model answers sooner with none'],
                                     *([['SPEECH_URL, SPEECH_KEY', 'Optional: address and key of a speech service with the usual interface (/v1/audio/transcriptions and /v1/audio/speech). Without it people use the speech functions of their browser, and the page says so'],
                                        ['SPEECH_TO_TEXT_MODEL, TEXT_TO_SPEECH_MODEL', 'Names of its models for listening and speaking'], ['SPEECH_VOICE_EN, SPEECH_VOICE_AR', 'Names of its voices']] if stack == 'aspnet' else [])] if assistant else []),
                                  *([['MAP_TILES, MAP_CREDIT', 'Optional: address of map pictures, such as https://tiles.example.com/{z}/{x}/{y}.png, and the line that their owner asks for. Without it the map is a drawing'],
                                     ['ROUTING_URL', 'Optional: a routing service with the interface of OSRM for distances and durations by road. Without it the page shows the straight line between the stations and says so']] if has_map else []),
                                  *([['REQUESTS_PER_MINUTE, REFUSALS_PER_MINUTE', 'How many requests a session may send (6000), and how many refused sign-ins one address may cause (300), in a minute']] if stack == 'aspnet' else []),
                                  *([['HOST, PORT', 'Where it listens: 127.0.0.1 and 8000 when not given']] if stack != 'laravel' else [['APP_URL', 'The address people use']])])}
## 4. HTTPS

People must reach the application only through HTTPS. Put a web server with a certificate of your organisation in front of it and let it send `X-Forwarded-Proto: https`. Then the session cookie
is only sent over HTTPS.

## 5. First sign-in

Sign in as `admin`, create the units (company, branches, departments) and the accounts with their roles. An administrator cannot change the own rights; create a second administrator.

## 6. Backup and restore

`scripts/backup.sh` and `scripts/backup.ps1` save the database and the attached files together. Try a restore on another computer before you rely on it.

## 7. Going back

Stop the program, restore the backup that was made before the change, put the earlier program back and start it. The steps of the database only go forward.

## 8. Checks after the start

`GET /api/health` answers `{{"status":"ok"}}`. Start command that AAI used in its checks: `{' '.join(s.start)}`.

## 9. Load tests

Never against the database in use. Start a copy with its own database, create the account `load-test` with the roles that read the tables, and run Apache JMeter 5.6:

```
jmeter -n -t tests/load/load.jmx -l result.jtl -Jtarget_host=127.0.0.1 -Jtarget_port=8000 -Jpassword=PASSWORD_OF_THE_ACCOUNT
```

{_table(['Plan', 'Question'], [[f'{k}.jmx', v[0]] for k, v in LOADS.items()])}
`-Jthreads` and `-Jseconds` change the number of people and the time of `load.jmx` and `endurance.jmx`.
"""


def access(app: dict[str, Any], bp: dict[str, Any]) -> str:
    table = datamodel.access_matrix(bp["data_model"])
    names = {k: r["label"] for k, r in app["roles"].items()}
    rows = [[names.get(r, r), *(cells[n] or "-" for n in table["entities"])] for r, cells in table["rows"].items()]
    scopes = [[e["label"], names.get(r, r), s] for e in app["entities"].values() for r, s in e["scopes"].items()]
    limited = [[e["label"], f["label"], ", ".join(names.get(r, r) for r in f["read_roles"]), ", ".join(names.get(r, r) for r in f["write_roles"])]
               for e in app["entities"].values() for f in e["fields"].values() if f["read_roles"] != ["*"] or f["write_roles"] != ["*"]]
    return ("# Access\n\nWhatever is not written here is refused. The server checks every request; the user interface only hides what would be refused.\n\n## Roles and tables\n\n"
            "C create, R read, U change, D delete.\n\n" + _table(["Role", *(app["entities"][n]["label"] for n in table["entities"])], rows)
            + "\nRoles that include others: " + ("; ".join(f"{names[k]}: {', '.join(names[i] for i in r['includes'] if i != k)}" for k, r in app["roles"].items() if len(r["includes"]) > 1) or "none") + ".\n"
            + "\n## Which records\n\n" + (_table(["Table", "Role", "Records of"], scopes) if scopes else "Every role sees all records.\n")
            + "\n## Fields for some roles only\n\n" + (_table(["Table", "Field", "May see", "May change"], limited) if limited else "None.\n"))


def data(bp: dict[str, Any]) -> str:
    rows = [[r["entity"], r["field"], r["type"], "yes" if r["required"] else "", r["rules"], "yes" if r.get("personal") else "", r["description"]] for r in datamodel.dictionary(bp["data_model"])]
    return ("# Data\n\n```mermaid\n" + datamodel.diagram(bp["data_model"]) + "```\n\n" + _table(["Table", "Field", "Type", "Needed", "Rules", "Personal", "Description"], rows)
            + "\nEvery table also has columns whose names start with `sys_`: version, owner, unit, time and person of the last change, and the state of the workflow.\n")


def flows(app: dict[str, Any], bp: dict[str, Any]) -> str:
    out = ["# Workflows and rules\n"]
    for k, w in bp.get("workflows", {}).items():
        rows = [[r["from"], r["transition"], r["to"], ", ".join(r["roles"]), r["condition"], r["approvals"], r["rejected_to"]] for r in workflow.matrix(w)]
        out.append(f"## {app['entities'][w['entity']]['label']} ({k})\n\n```mermaid\n{workflow.diagram(w)}```\n\n" + _table(["From", "Step", "To", "Roles", "Only if", "Approvals", "Rejected to"], rows))
    from ..engineering import rules
    facts = [[k, r.get("name", ""), app["entities"][r["entity"]]["label"], rules.describe(r["logic"]["when"]), r["logic"]["then"].get("decision", "set values"), r["logic"]["then"].get("message", "")]
             for k, r in bp.get("business_rules", {}).items()]
    out.append("## Business rules\n\n" + (_table(["Rule", "Name", "Table", "When", "Then", "Message"], facts) if facts else "None.\n"))
    return "\n".join(out)


def traces(app: dict[str, Any], bp: dict[str, Any], stack: str) -> str:
    s = STACKS[stack]
    rows = []
    for r in [*bp.get("requirements", []), *bp.get("acceptance_criteria", [])]:
        covers = r.get("covers", [])
        names = sorted({c.split(".")[0] for c in covers} & set(app["entities"]))
        rows.append([r["id"], r["text"], r.get("status", "proposed"), ", ".join(covers) or "NOT COVERED", "; ".join(f"/api/records/{n}" for n in names) or "-",
                     f"{s.tests}, frontend/e2e" if names else "-"])
    open_ = [[a["id"], a["text"], a.get("origin", "user"), a.get("status", "proposed")] for a in bp.get("assumptions", [])]
    return ("# Requirements\n\nWhich part of the application answers each requirement. The results of the checks are in `docs/aai/evidence`.\n\n"
            + _table(["Id", "Requirement", "Status", "Parts", "Addresses", "Tests"], rows)
            + "\n## Assumptions\n\nAn assumption is not a confirmed requirement until a person approved it.\n\n" + (_table(["Id", "Assumption", "From", "Status"], open_) if open_ else "None.\n"))


def guide(app: dict[str, Any], bp: dict[str, Any]) -> str:
    out = [f"# User guide: {app['name']}\n", "Sign in with the name and password you got. At the first sign-in you choose a password of your own (at least 12 characters). `العربية` / `English` in the top line changes the"
           " language; `◐` changes between light and dark.\n",
           "## Tables\n\nA click on a column title sorts. **Filter** adds conditions, **Columns** chooses what is shown, **Saved views** keeps both under a name for you. **Export** makes a CSV file of what the filter"
           " shows. **Import** reads one; with *Only check* nothing is changed.\n",
           "## Records\n\nFields with a red star are needed. A list that depends on another one opens after that one has a value; when you change the first, the dependent values are emptied. If somebody else changed the record"
           " in the meantime, open it again: nothing is overwritten.\n",
           "## Approvals\n\n**Home** shows what waits for you. **Approve** and **Reject** are on the record. **Pass to another person** gives this one decision to somebody. For a holiday, use *My account → Substitute*.\n"]
    for name, e in app["entities"].items():
        if e["screen"]["hidden"]:
            continue
        need = [f["label"] for f in e["fields"].values() if f["required"] and not f["given"]]
        out.append(f"## {e['plural']}\n\nNeeded: {', '.join(need) or 'nothing'}." + ("" if not e["workflow"] else "\n\n" + "\n".join(
            f"- **{t['label']}**: from {', '.join(e['workflow']['states'][x]['label'] for x in t['from'])} to {e['workflow']['states'][t['to']]['label']}, by "
            f"{', '.join(app['roles'][r]['label'] for r in t['roles'] if r in app['roles'])}" + (", then approvals" if t["approvals"] else "") + (", with a comment" if t["comment"] else "")
            for t in e["workflow"]["transitions"].values())) + "\n")
    return "\n".join(out)


BACKUP_SH = """#!/bin/sh
# Saves the database and the attached files. Usage: backup.sh TARGET_FOLDER [STORAGE_FOLDER]
# The password comes from the file ~/.pgpass or from PGPASSWORD, never from this script.
set -eu
target="$1/$(date +%Y%m%d-%H%M%S)"
storage="${2:-STORAGE}"
mkdir -p "$target"
if [ "${DB_CONNECTION:-pgsql}" = sqlite ]; then
  sqlite3 "$DB_DATABASE" ".backup '$target/database.sqlite'"
else
  pg_dump -Fc -h "${DB_HOST:-127.0.0.1}" -p "${DB_PORT:-5432}" -U "${DB_USERNAME:-SLUG}" -f "$target/database.dump" "${DB_DATABASE:-SLUG}"
fi
if [ -d "$storage" ]; then tar -czf "$target/files.tar.gz" -C "$storage" .; fi
(cd "$target" && sha256sum ./* > SHA256SUMS)
echo "Saved in $target"
# Restore into an EMPTY database: pg_restore --no-owner -d DATABASE database.dump, and unpack files.tar.gz into the storage folder.
"""
BACKUP_PS1 = """# Saves the database and the attached files. Usage: backup.ps1 -Target D:\\Backups [-Storage FOLDER]
# The password comes from %APPDATA%\\postgresql\\pgpass.conf or from PGPASSWORD, never from this script.
param([Parameter(Mandatory)][string]$Target, [string]$Storage = 'STORAGE')
$ErrorActionPreference = 'Stop'
function Setting($name, $other) { $v = [Environment]::GetEnvironmentVariable($name); if ($v) { $v } else { $other } }
$folder = Join-Path $Target (Get-Date -Format 'yyyyMMdd-HHmmss')
New-Item -ItemType Directory -Force $folder | Out-Null
& pg_dump -Fc -h (Setting DB_HOST 127.0.0.1) -p (Setting DB_PORT 5432) -U (Setting DB_USERNAME SLUG) -f (Join-Path $folder 'database.dump') (Setting DB_DATABASE SLUG)
if ($LASTEXITCODE -ne 0) { throw 'The database was not saved.' }
if (Test-Path "$Storage\\*") { Compress-Archive -Path "$Storage\\*" -DestinationPath (Join-Path $folder 'files.zip') }
Get-ChildItem $folder -File | Get-FileHash -Algorithm SHA256 | ForEach-Object { "$($_.Hash.ToLower())  $(Split-Path $_.Path -Leaf)" } | Set-Content (Join-Path $folder 'SHA256SUMS')
Write-Output "Saved in $folder"
# Restore into an EMPTY database: pg_restore --no-owner -d DATABASE database.dump, and unpack files.zip into the storage folder.
"""


def _for_sql_server(script: str) -> str:
    """The same script with BACKUP DATABASE. SQL Server itself writes that file, so the folder is one of the computer it runs on."""
    note = ("# SQL Server writes its file itself: DB_BACKUP_FOLDER is a folder on the computer of SQL Server into which its service may write.\n"
            "# sqlcmd takes the password from SQLCMDPASSWORD; without DB_USERNAME the Windows account signs in.\n")
    query = "BACKUP DATABASE [{0}] TO DISK = N'{1}' WITH CHECKSUM, INIT"
    if script is BACKUP_SH:
        old = script[script.index("  pg_dump"):script.index("fi\nif [ -d")]
        new = ('  if [ -n "${DB_USERNAME:-}" ]; then who="-U $DB_USERNAME"; else who=-E; fi\n  file="${DB_BACKUP_FOLDER:?}/SLUG-$(date +%Y%m%d-%H%M%S).bak"\n'
               '  # shellcheck disable=SC2086\n  sqlcmd -b -S "${DB_HOST:-127.0.0.1},${DB_PORT:-1433}" $who -Q "' + query.format("${DB_DATABASE:-SLUG}", "$file") + '"\n'
               '  echo "SQL Server wrote $file" | tee "$target/database.txt"\n')
        script = script.replace(old, new).replace(":-pgsql}", ":-sqlsrv}")
    else:
        old = script[script.index("& pg_dump"):script.index("if ($LASTEXITCODE")]
        new = ("$who = if ($env:DB_USERNAME) { @('-U', $env:DB_USERNAME) } else { @('-E') }\n"
               "if (-not $env:DB_BACKUP_FOLDER) { throw 'Set DB_BACKUP_FOLDER.' }\n$file = Join-Path $env:DB_BACKUP_FOLDER \"SLUG-$(Get-Date -Format 'yyyyMMdd-HHmmss').bak\"\n"
               '& sqlcmd -b -S "$(Setting DB_HOST 127.0.0.1),$(Setting DB_PORT 1433)" @who -Q "' + query.format("$(Setting DB_DATABASE SLUG)", "$file") + '"\n')
        script = script.replace(old, new).replace("throw 'The database was not saved.' }", "throw 'The database was not saved.' }\n\"SQL Server wrote $file\" | Set-Content (Join-Path $folder 'database.txt')")
    lines = [x for x in script.split("\n") if not x.startswith("# The password comes from")]
    lines = [x.replace("pg_restore --no-owner -d DATABASE database.dump", "RESTORE DATABASE in SQL Server from the .bak file") if x.startswith("# Restore") else x for x in lines]
    at = next(i for i, x in enumerate(lines) if x.startswith("# Saves")) + 1
    return "\n".join([*lines[:at], note.rstrip("\n"), *lines[at:]])


def files(bp: dict[str, Any], app: dict[str, Any], stack: str, slug: str) -> dict[str, str]:
    sqlserver = (bp.get("stack") or {}).get("database") == "sqlserver"
    s = STACKS[stack]
    storage = "backend/storage/app" if stack == "laravel" else "storage"
    password = "Trial-only-Password-1"  # nosec B105 - for the trial that AAI starts with an empty database
    run = {"build": [*s.install, *FRONT_BUILD, *s.build, *s.prepare], "start": s.start,
           "env": {"DB_CONNECTION": "sqlite", "DB_DATABASE": "{data}/application.sqlite", "APP_STORAGE": "{data}", "PORT": "{port}", "APP_ADMIN_PASSWORD": password, "APP_ENV": "production"},
           "health": "/api/health", "pages": ["/", *(f"/e/{n}" for n, e in app["entities"].items() if not e["screen"]["hidden"])],
           "login": {"path": "/api/login", "form": False, "username_field": "username", "password_field": "password", "token_field": "token"},
           "users": [{"role": "administrator", "username": "admin", "password": password}]}
    rules = [{"id": f"{a['method']} {a['entity']}.{a['operation']}", "method": a["method"], "path": a["path"], "roles": a["roles"]} for a in blueprint.derived(bp)["api"]]
    return {
        ".gitignore": "/storage/\nnode_modules/\n*.sqlite\n*.sqlite-*\n*.jtl\n*.aai-new\n", "README.md": readme(bp, stack, slug), "docs/openapi.json": json.dumps(openapi(app, "1.0.0"), ensure_ascii=False, indent=1) + "\n", "docs/DEPLOYMENT.md": deployment(stack, slug, sqlserver, "assistant" in bp, "map" in bp),
        "docs/ACCESS.md": access(app, bp), "docs/DATA.md": data(bp), "docs/WORKFLOWS.md": flows(app, bp), "docs/REQUIREMENTS.md": traces(app, bp, stack), "docs/USER_GUIDE.md": guide(app, bp),
        "docs/aai/run.json": json.dumps(run, indent=1) + "\n", "docs/aai/access_matrix.json": json.dumps(rules, indent=1) + "\n",
        "scripts/backup.sh": (_for_sql_server(BACKUP_SH) if sqlserver else BACKUP_SH).replace("SLUG", slug).replace("STORAGE}", storage + "}"), "scripts/backup.ps1": (_for_sql_server(BACKUP_PS1) if sqlserver else BACKUP_PS1).replace("SLUG", slug).replace("'STORAGE'", f"'{storage}'"),
        **({"scripts/install-test-server.ps1": _test_server(bp, slug)} if sqlserver else {}),
        **{f"tests/load/{k}.jmx": jmx(app, k) for k in LOADS}}
