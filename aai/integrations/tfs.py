"""TFS / Azure DevOps Server adapter (REST API, personal access token).

Supports on-premises TFS 2018+ / Azure DevOps Server collections, e.g.
``https://tfs.example.local/tfs/DefaultCollection`` with project ``Fleet``.

* Authentication: personal access token (HTTP Basic with an empty user name), read from the secret
  store. Windows integrated (NTLM/Kerberos) authentication is not supported in this build.
* Reads (projects, WIQL queries, work items) are always allowed for agents granted the tools.
* Writes (create work item, add comment) require ``allow_write: true`` on the connection; every
  write is audited with the work item id returned by the server.
* Proxy settings from the environment are ignored (on-prem server), TLS is verified unless the
  connection says otherwise, and an organisation CA bundle can be configured.
"""

from __future__ import annotations

import base64
import json
import logging
from urllib.parse import quote
from typing import Any

import httpx

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj

NEED = "tfs"
TOOL_NAMES = {"tfs_query_work_items", "tfs_get_work_items", "tfs_create_work_item", "tfs_add_comment"}
FIELDS = ["System.Id", "System.WorkItemType", "System.Title", "System.State", "System.AssignedTo",
          "System.AreaPath", "System.IterationPath", "System.Tags", "System.Description",
          "Microsoft.VSTS.Common.AcceptanceCriteria", "Microsoft.VSTS.Common.Priority"]


# What each process calls the same thing, most specific first ("Issue" is the story of the Basic process; in Agile and
# CMMI it means a problem, but those have a better match before it).
TYPE_NAMES = {"epic": ["Epic"], "feature": ["Feature"], "test_case": ["Test Case"],
              "story": ["User Story", "Product Backlog Item", "Requirement", "Issue"]}


class TfsError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status



def _esc(text: Any) -> str:
    from html import escape
    return escape(str(text), quote=True)


def test_steps_xml(steps: list[dict[str, Any]]) -> str:
    """Steps in the Microsoft.VSTS.TCM.Steps format used by TFS Test Case work items."""
    parts = [f'<steps id="0" last="{len(steps) + 1}">']
    for i, st in enumerate(steps, start=2):
        parts.append(f'<step id="{i}" type="ValidateStep"><parameterizedString isformatted="true">'
                     f'{_esc(_esc(st["action"]))}</parameterizedString><parameterizedString isformatted="true">'
                     f'{_esc(_esc(st["expected"]))}</parameterizedString><description/></step>')
    parts.append("</steps>")
    return "".join(parts)


def html_list(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{_esc(i)}</li>" for i in items) + "</ul>"


def html_criteria(story: dict[str, Any]) -> str:
    """The story's Acceptance Criteria field: each criterion's id and title, then its description."""
    from ..pipeline import criteria
    if not criteria.detailed(story):
        return html_list(criteria.titles(story))
    return "".join(f"<p><b>{_esc(c['id'])} {_esc(c['title'])}</b><br>{html_text(c['description'])}</p>"
                   for c in criteria.of(story))


def html_text(text: str) -> str:
    return "<br>".join(_esc(line) for line in str(text).splitlines() if line.strip())


def html_data(data: Any) -> str:
    if isinstance(data, dict):
        rows = "".join(f"<tr><td>{_esc(k)}</td><td>{_esc(v)}</td></tr>" for k, v in data.items())
        return f"<table><tr><th>Field</th><th>Value</th></tr>{rows}</table>"
    if isinstance(data, list) and data and all(isinstance(r, dict) for r in data):
        cols = sorted({k for r in data for k in r})
        head = "".join(f"<th>{_esc(c)}</th>" for c in cols)
        body = "".join("<tr>" + "".join(f"<td>{_esc(r.get(c, ''))}</td>" for c in cols) + "</tr>" for r in data)
        return f"<table><tr>{head}</tr>{body}</table>"
    return f"<pre>{_esc(json.dumps(data, ensure_ascii=False))}</pre>"


class TfsClient:
    def __init__(self, config: dict[str, Any], pat: str | None, *, transport: httpx.BaseTransport | None = None,
                 timeout: float = 30.0) -> None:
        if not pat:
            raise TfsError("The TFS connection has no personal access token stored.")
        self.cfg = config
        self.base = config["collection_url"].rstrip("/")
        self.project = config["project"]
        self.api = config.get("api_version", "5.0")
        self.test_api = None
        self.diagnostics = []
        self._continuation = None
        self._types: dict[str, dict[str, Any]] | None = None
        self._fields: dict[str, set[str] | None] = {}
        token = base64.b64encode(f":{pat}".encode()).decode()
        verify: Any = config.get("ca_bundle") or config.get("verify_tls", True)
        self.http = httpx.Client(headers={"Authorization": f"Basic {token}", "Accept": "application/json"},
                                 timeout=timeout, trust_env=False, verify=verify, transport=transport,
                                 follow_redirects=False)

    def close(self) -> None:
        self.http.close()

    def _req(self, method: str, url: str, **kw: Any) -> Any:
        params = kw.pop("params", {})
        params.setdefault("api-version", self.api)
        r = self.http.request(method, url, params=params, **kw)
        if r.status_code in (401, 403):
            raise TfsError(f"TFS refused access (HTTP {r.status_code}). Check the token and its scopes.")
        if r.status_code in (301, 302, 303, 307, 308):
            raise TfsError(f"TFS redirected to {r.headers.get('location')} (often a sign-in page): token not accepted.")
        if r.status_code >= 400:
            try:
                msg = r.json().get("message", r.text[:300])
            except Exception:
                msg = r.text[:300]
            raise TfsError(f"TFS error HTTP {r.status_code}: {msg}")
        try:
            return r.json()
        except ValueError:
            raise TfsError("TFS returned a non-JSON response (check the collection URL).") from None

    def test(self) -> str:
        data = self._req("GET", f"{self.base}/_apis/projects/{self.project}")
        return f"Connected to project '{data.get('name', self.project)}' (id {data.get('id', '?')})"

    def criteria_type(self) -> str | None:
        """The work item type for acceptance criteria: the configured one, else the project's own "Acceptance
        Criteria" type (it is not a standard type, so many projects have none), else None."""
        wanted = str(self.cfg.get("criteria_type") or "").strip()
        if wanted.lower() == "none":
            return None
        names = {k: str(t["name"]) for k, t in self.item_types().items()}
        if wanted:
            if wanted.lower() not in names:
                raise TfsError(f"The project has no work item type '{wanted}' (criteria_type of the TFS connection)."
                               " Correct it, or leave it empty to detect the type.")
            return names[wanted.lower()]
        return next((names[n] for n in ("acceptance criteria", "acceptance criterion") if n in names), None)

    def item_types(self) -> dict[str, dict[str, Any]]:
        """The work item types this project really has (lower-case name -> type). They depend on its process: Agile
        has User Story, Scrum has Product Backlog Item, CMMI has Requirement, and Basic has only Epic, Issue, Task."""
        if self._types is None:
            data = self._req("GET", f"{self.base}/{self.project}/_apis/wit/workitemtypes")
            self._types = {str(t["name"]).lower(): t for t in data.get("value", [])
                           if t.get("name") and not t.get("isDisabled")}
        return self._types

    def type_for(self, role: str) -> str | None:
        """The project's own type for an 'epic', 'feature', 'story' or 'test_case': the configured one when the
        project has it, else the type its process uses for the same thing. None: the project has no such type."""
        have = self.item_types()
        wanted = [str(self.cfg.get(f"{role}_type") or "").strip(), *TYPE_NAMES[role]]
        return next((str(have[n.lower()]["name"]) for n in wanted if n.lower() in have), None)

    def has_field(self, item_type: str, field: str) -> bool:
        """Whether the type has this field. True when the server does not say, as before this check existed."""
        key = item_type.lower()
        if key not in self._fields:
            t = self.item_types().get(key) or {}
            rows = t.get("fields") or t.get("fieldInstances")
            if not rows:
                try:
                    rows = self._req("GET", f"{self.base}/{self.project}/_apis/wit/workitemtypes/{item_type}/fields"
                                     ).get("value")
                except TfsError:
                    rows = None
            self._fields[key] = {str(f.get("referenceName")) for f in rows} if rows else None
        known = self._fields[key]
        return known is None or field in known

    def link(self, item_id: int, rel: str, target: int) -> None:
        """Add one link to an existing work item."""
        ops = [{"op": "add", "path": "/relations/-", "value": {
            "rel": rel, "url": f"{self.base}/_apis/wit/workItems/{target}"}}]
        self._req("PATCH", f"{self.base}/_apis/wit/workitems/{item_id}", content=json.dumps(ops),
                  headers={"Content-Type": "application/json-patch+json"})

    def query(self, wiql: str, top: int = 50) -> list[dict[str, Any]]:
        data = self._req("POST", f"{self.base}/{self.project}/_apis/wit/wiql", params={"$top": top},
                         json={"query": wiql})
        ids = [w["id"] for w in data.get("workItems", [])][:top]
        return self.get_items(ids) if ids else []

    def get_items(self, ids: list[int]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for i in range(0, len(ids), 200):
            chunk = ids[i:i + 200]
            data = self._req("GET", f"{self.base}/_apis/wit/workitems",
                             params={"ids": ",".join(map(str, chunk)), "fields": ",".join(FIELDS)})
            for item in data.get("value", []):
                f = item.get("fields", {})
                assigned = f.get("System.AssignedTo")
                if isinstance(assigned, dict):
                    assigned = assigned.get("displayName")
                out.append({"id": item["id"], "type": f.get("System.WorkItemType"), "title": f.get("System.Title"),
                            "state": f.get("System.State"), "assigned_to": assigned,
                            "area": f.get("System.AreaPath"), "iteration": f.get("System.IterationPath"),
                            "tags": f.get("System.Tags"), "priority": f.get("Microsoft.VSTS.Common.Priority"),
                            "description": f.get("System.Description"),
                            "acceptance_criteria": f.get("Microsoft.VSTS.Common.AcceptanceCriteria")})
        return out

    def create_item(self, item_type: str, title: str, *, description: str = "", tags: str = "",
                    parent_id: int | None = None, fields: dict[str, Any] | None = None,
                    relations: list[tuple[str, int]] | None = None) -> dict[str, Any]:
        ops = [{"op": "add", "path": "/fields/System.Title", "value": title[:255]}]
        for name, value in (fields or {}).items():
            ops.append({"op": "add", "path": f"/fields/{name}", "value": value})
        for rel, target in relations or []:
            ops.append({"op": "add", "path": "/relations/-", "value": {
                "rel": rel, "url": f"{self.base}/_apis/wit/workItems/{target}"}})
        if description:
            ops.append({"op": "add", "path": "/fields/System.Description", "value": description})
        if tags:
            ops.append({"op": "add", "path": "/fields/System.Tags", "value": tags})
        if parent_id:
            ops.append({"op": "add", "path": "/relations/-", "value": {
                "rel": "System.LinkTypes.Hierarchy-Reverse", "url": f"{self.base}/_apis/wit/workItems/{parent_id}"}})
        data = self._req("PATCH", f"{self.base}/{self.project}/_apis/wit/workitems/${item_type}",
                         content=json.dumps(ops),
                         headers={"Content-Type": "application/json-patch+json"})
        return {"id": data["id"], "url": data.get("_links", {}).get("html", {}).get("href") or data.get("url")}

    # Test management is negotiated independently of work-item APIs.
    def _tm(self, method, family, version, path, **kw):
        url = f"{self.base}/{quote(str(self.project), safe='')}/_apis/{family}/{path}"
        params = dict(kw.pop("params", {}), **{"api-version": version})
        try:
            r = self.http.request(method, url, params=params, **kw)
        except httpx.HTTPError as e:
            self._diag(method, family, version, path, type(e).__name__)
            raise TfsError("Test management transport failure; retry reconciles existing objects before writes.") from None
        self._diag(method, family, version, path, r.status_code)
        if not 200 <= r.status_code < 300:
            raise TfsError(f"Test management {method} {family}/{path} API {version}: HTTP {r.status_code}. "
                           "Check Test Plans access, PAT Test Management scope and project permissions.", r.status_code)
        self._continuation = r.headers.get("x-ms-continuationtoken")
        try:
            return r.json()
        except ValueError:
            raise TfsError("Test management returned non-JSON; check collection routing.") from None

    def _diag(self, method, family, version, path, status):
        entry = {"method": method, "api": family, "version": version, "route": path, "status": status}
        self.diagnostics.append(entry)
        logging.getLogger(__name__).info("TFS test management %s", entry)

    def _list(self, family, version, path):
        result, seen = [], set()
        params = {}
        for _ in range(1000):
            data = self._tm("GET", family, version, path, params=params)
            values = data if isinstance(data, list) else data.get("value") if isinstance(data, dict) else None
            if not isinstance(values, list):
                raise TfsError("Unexpected test management list response; no write attempted.")
            result.extend(values)
            token = self._continuation
            if not token:
                return result
            if token in seen:
                raise TfsError("Repeated pagination token; no write attempted.")
            seen.add(token)
            params = {"continuationToken": token}
        raise TfsError("Test management pagination limit exceeded.")

    def detect_test_api(self):
        if self.test_api:
            return self.test_api
        # Prefer configured version; use read-only probes, never speculative writes.
        versions = dict.fromkeys([str(self.api), "7.1", "7.0", "6.0", "5.1", "5.0", "5.0-preview.1", "4.1", "4.0", "3.2", "3.0"])
        for version in versions:
            for family in ("testplan", "test"):
                try:
                    self._list(family, version, "plans")
                except TfsError as e:
                    if e.status not in (400, 404, 405, 406, 415):
                        raise
                    continue
                self.test_api = (family, version)
                return self.test_api
        raise TfsError("No compatible Test Plans API found. Check collection/project URL, server version and Test Plans feature.")

    def _get_list(self, path):
        return self._list(*self.detect_test_api(), path)

    def _write(self, path, body=None):
        return self._tm("POST", *self.detect_test_api(), path, **({"json": body} if body is not None else {}))

    @staticmethod
    def _unique(items, label):
        if len(items) > 1:
            raise TfsError(f"Ambiguous {label}: multiple matches; resolve duplicates manually before retry.")
        return items[0] if items else None

    def ensure_plan(self, name, *, area_path=None, iteration_path=None, expected_id=None):
        family, version = self.detect_test_api()
        found = self._unique([x for x in self._get_list("plans") if x.get("name") == name], "test plan")
        if expected_id and (not found or int(found["id"]) != int(expected_id)):
            raise TfsError("Checkpoint plan does not match server; refusing to create a replacement.")
        created = not found
        if not found:
            body = {"name": name}
            if area_path:
                body.update({"areaPath": area_path} if family == "testplan" else {"area": {"name": area_path}})
            if iteration_path:
                body["iteration"] = iteration_path
            found = self._write("plans", body)
        pid = int(found["id"])
        root = int((found.get("rootSuite") or {}).get("id") or 0)
        if not root:
            found = self._tm("GET", family, version, f"plans/{pid}")
            root = int((found.get("rootSuite") or {}).get("id") or 0)
        if not root:
            raise TfsError("Test plan root suite unavailable; retry after server finishes provisioning.")
        return pid, root, created

    def ensure_suite(self, plan, parent, name, *, expected_id=None, requirement_id=None):
        family, _ = self.detect_test_api()
        path = f"Plans/{plan}/suites"
        suites = self._get_list(path)
        # Legacy results may include nested children; flatten without guessing parent IDs.
        def walk(rows, inherited=None):
            for row in rows:
                yield row, (row.get("parentSuite") or row.get("parent") or {}).get("id") or inherited
                yield from walk(row.get("children") or [], row.get("id"))
        matches = {}
        for row, par in walk(suites):
            if str(par) != str(parent):
                continue
            if row.get("name") == name or (requirement_id and str(row.get("requirementId")) == str(requirement_id)):
                matches[int(row["id"])] = row
        found = self._unique(list(matches.values()), "test suite")
        if expected_id and (not found or int(found["id"]) != int(expected_id)):
            raise TfsError("Checkpoint suite does not match server; refusing to create a replacement.")
        if found:
            kind = str(found.get("suiteType", "")).lower()
            if kind and kind not in ("statictestsuite", "requirementtestsuite"):
                raise TfsError("Matching suite has an incompatible type.")
            if kind == "requirementtestsuite" and str(found.get("requirementId")) != str(requirement_id):
                raise TfsError("Matching requirement suite belongs to another story.")
            return int(found["id"]), False
        # Static story suites can explicitly contain existing case IDs on both API families.
        body = {"name": name, "suiteType": "staticTestSuite" if family == "testplan" else "StaticTestSuite"}
        if family == "testplan":
            body["parentSuite"] = {"id": int(parent)}
        else:
            path += f"/{parent}"
        data = self._write(path, body)
        rows = data if isinstance(data, list) else data.get("value", [data])
        return int(rows[0]["id"]), True

    def case_members(self, plan, suite):
        family, _ = self.detect_test_api()
        path = f"Plans/{plan}/Suites/{suite}/" + ("TestCase" if family == "testplan" else "testcases")
        result = set()
        for row in self._get_list(path):
            item = row.get("workItem") or row.get("testCase") or {}
            ident = item.get("id") or row.get("testCaseId") or row.get("id")
            if not ident:
                raise TfsError("Unknown test case membership response; no write attempted.")
            result.add(int(ident))
        return result

    def ensure_cases(self, plan, suite, ids):
        family, _ = self.detect_test_api()
        wanted = {int(i) for i in ids}
        missing = sorted(wanted - self.case_members(plan, suite))
        path = f"Plans/{plan}/Suites/{suite}/"
        for start in range(0, len(missing), 50):
            batch = missing[start:start+50]
            if family == "testplan":
                self._write(path + "TestCase", [{"workItem": {"id": i}} for i in batch])
            else:
                self._write(path + "testcases/" + ",".join(map(str, batch)))
        if wanted - self.case_members(plan, suite):
            raise TfsError("Test suite membership not yet verified; retry will reconcile using existing IDs.")
        return len(missing)

    def add_comment(self, item_id: int, text: str) -> dict[str, Any]:
        # The comments endpoint is preview on Server 2019/2020; History works on every version.
        ops = [{"op": "add", "path": "/fields/System.History", "value": text}]
        data = self._req("PATCH", f"{self.base}/_apis/wit/workitems/{item_id}",
                         content=json.dumps(ops),
                         headers={"Content-Type": "application/json-patch+json"})
        return {"id": data["id"], "rev": data.get("rev")}


def tester(config: dict[str, Any], secret: str | None, transport: httpx.BaseTransport | None = None) -> tuple[bool, str]:
    client = TfsClient(config, secret, transport=transport)
    try:
        return True, client.test()
    except (TfsError, httpx.HTTPError) as e:
        return False, str(e)
    finally:
        client.close()


def _client(ctx: ToolContext) -> tuple[TfsClient, dict[str, Any]]:
    store = ctx.services.get("connections")
    if store is None:
        raise RuntimeError("Connection store not available.")
    conn = store.for_project(ctx.project_id, "tfs")
    client = TfsClient(conn["config"], store.secret(conn["id"]), transport=ctx.services.get("tfs_transport"))
    return client, conn


def _fmt(items: list[dict[str, Any]]) -> str:
    if not items:
        return "No work items."
    lines = []
    for w in items:
        lines.append(f"#{w['id']} [{w['type']}] {w['title']} — {w['state']}"
                     + (f", assigned to {w['assigned_to']}" if w.get("assigned_to") else ""))
        for key in ("description", "acceptance_criteria"):
            if w.get(key):
                lines.append(f"    {key}: {str(w[key])[:1500]}")
    return "\n".join(lines)


def _query(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    client, _ = _client(ctx)
    try:
        items = client.query(args["wiql"], int(args.get("top", 50)))
    finally:
        client.close()
    return ToolResult(True, _fmt(items), {"count": len(items), "ids": [w["id"] for w in items]})


def _get(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    client, _ = _client(ctx)
    try:
        items = client.get_items([int(i) for i in args["ids"]][:200])
    finally:
        client.close()
    return ToolResult(True, _fmt(items), {"count": len(items)})


def _write_guard(ctx: ToolContext, conn: dict[str, Any], action: str, details: dict[str, Any]) -> None:
    if not conn["config"].get("allow_write"):
        raise PermissionError(f"TFS connection '{conn['name']}' is read-only (allow_write is off).")
    audit = ctx.services.get("audit")
    if audit:
        audit.record(actor=f"agent:task{ctx.task_id}", actor_type="agent", action=action,
                     project_id=ctx.project_id, target=f"connection:{conn['id']}", details=details)


def _create(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    client, conn = _client(ctx)
    try:
        _write_guard(ctx, conn, "tfs.create_work_item", {"type": args["type"], "title": args["title"]})
        res = client.create_item(args["type"], args["title"], description=args.get("description", ""),
                                 tags=args.get("tags", ""), parent_id=args.get("parent_id"))
    finally:
        client.close()
    return ToolResult(True, f"Created {args['type']} #{res['id']} in TFS", {**res, "work_item_id": res["id"]})


def _comment(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    client, conn = _client(ctx)
    try:
        _write_guard(ctx, conn, "tfs.add_comment", {"id": args["id"]})
        res = client.add_comment(int(args["id"]), args["text"])
    finally:
        client.close()
    return ToolResult(True, f"Comment added to #{res['id']} (revision {res['rev']})", {**res, "work_item_id": res["id"]})


def register(reg: ToolRegistry) -> None:
    s, i = {"type": "string"}, {"type": "integer"}
    reg.register(Tool("tfs_query_work_items", "Run a WIQL query in the project's TFS and return the matching work"
                      " items (id, type, title, state, description, acceptance criteria).",
                      _obj({"wiql": s, "top": i}, ["wiql"]), "read", _query))
    reg.register(Tool("tfs_get_work_items", "Read TFS work items by id.",
                      _obj({"ids": {"type": "array", "items": {"type": "integer"}}}, ["ids"]), "read", _get))
    reg.register(Tool("tfs_create_work_item", "Create a TFS work item (e.g. Task, Bug, Test Case). Only allowed when"
                      " the connection permits writes.",
                      _obj({"type": s, "title": s, "description": s, "tags": s, "parent_id": i}, ["type", "title"]),
                      "external", _create))
    reg.register(Tool("tfs_add_comment", "Add a comment (history entry) to a TFS work item. Only allowed when the"
                      " connection permits writes.", _obj({"id": i, "text": s}, ["id", "text"]), "external",
                      _comment))
