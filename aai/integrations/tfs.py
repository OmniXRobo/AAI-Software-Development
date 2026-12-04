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
from typing import Any

import httpx

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj

NEED = "tfs"
TOOL_NAMES = {"tfs_query_work_items", "tfs_get_work_items", "tfs_create_work_item", "tfs_add_comment"}
FIELDS = ["System.Id", "System.WorkItemType", "System.Title", "System.State", "System.AssignedTo",
          "System.AreaPath", "System.IterationPath", "System.Tags", "System.Description",
          "Microsoft.VSTS.Common.AcceptanceCriteria", "Microsoft.VSTS.Common.Priority"]


class TfsError(RuntimeError):
    pass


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
        ops = [{"op": "add", "path": "/fields/System.Title", "value": title}]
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

    # --- test plans (Test Management REST API, TFS 2017+ / Azure DevOps Server) -------------------------
    def create_test_plan(self, name: str, *, area_path: str | None = None,
                         iteration_path: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"name": name}
        if area_path:
            body["area"] = {"name": area_path}
        if iteration_path:
            body["iteration"] = iteration_path
        data = self._req("POST", f"{self.base}/{self.project}/_apis/test/plans", json=body)
        return {"id": data["id"], "root_suite": int((data.get("rootSuite") or {}).get("id") or 0)}

    def create_suite(self, plan_id: int, parent_suite: int, *, name: str | None = None,
                     requirement_id: int | None = None) -> int:
        """A static suite (``name``) or a requirement-based suite for one story (``requirement_id``): TFS then
        lists every test case linked to that story with "Tested By" in the suite."""
        body: dict[str, Any] = ({"suiteType": "RequirementTestSuite", "requirementIds": [requirement_id]}
                                if requirement_id else {"suiteType": "StaticTestSuite", "name": name})
        data = self._req("POST", f"{self.base}/{self.project}/_apis/test/Plans/{plan_id}/suites/{parent_suite}",
                         json=body)
        items = data.get("value", [data]) if isinstance(data, dict) else data
        return int(items[0]["id"])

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
