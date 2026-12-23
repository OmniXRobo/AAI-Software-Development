"use strict";
// The page of the starter: sign in, search, add, change and delete items. Text from the server is always written with
// textContent, never as HTML.
const $ = (id) => document.getElementById(id);
let editing = null, canEdit = false;

async function call(method, path, body) {
  const r = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body && JSON.stringify(body) });
  const data = r.status === 204 ? null : await r.json().catch(() => null);
  if (!r.ok) throw Object.assign(new Error((data && (data.error || data.detail)) || `Error ${r.status}`), { status: r.status });
  return data;
}
const say = (text) => { $("message").textContent = text || ""; };
const run = (work) => async (event) => { event.preventDefault(); say(""); try { await work(event); } catch (e) { say(e.message); } };

async function start() {
  const me = await call("GET", "/api/me").catch((e) => { if (e.status !== 401) throw e; return null; });
  canEdit = Boolean(me && me.can_edit);
  $("login").hidden = Boolean(me); $("work").hidden = !me; $("sign-out").hidden = !me; $("editor").hidden = !canEdit;
  $("who").textContent = me ? `${me.username} (${me.role})` : "";
  if (me) await list();
}
async function list() {
  const items = await call("GET", `/api/items?q=${encodeURIComponent($("search").value)}`);
  $("rows").replaceChildren(...items.map((item) => {
    const row = document.createElement("tr");
    for (const text of [item.code, item.name, item.status]) row.insertCell().textContent = text;
    const actions = row.insertCell();
    if (canEdit) {
      const button = (text, name, work) => { const b = document.createElement("button"); b.textContent = text; b.dataset.testid = `${name}-${item.code}`; b.onclick = run(work); actions.append(b, " "); };
      button("Change", "change", () => { edit(item); });
      button("Delete", "delete", async () => { if (confirm(`Delete ${item.code}?`)) { await call("DELETE", `/api/items/${item.id}`); await list(); } });
    }
    return row;
  }));
  $("empty").hidden = items.length > 0;
}
function edit(item) {
  editing = item ? item.id : null;
  $("editor-title").textContent = item ? `Change ${item.code}` : "New item";
  for (const name of ["code", "name", "status"]) $("editor").elements[name].value = item ? item[name] : name === "status" ? "active" : "";
}
$("login").onsubmit = run(async () => { await call("POST", "/auth/login", Object.fromEntries(new FormData($("login")))); $("login").reset(); await start(); });
$("sign-out").onclick = run(async () => { await call("POST", "/auth/logout", {}); await start(); });
$("editor").onsubmit = run(async () => {
  const data = Object.fromEntries(new FormData($("editor")));
  await call(editing ? "PUT" : "POST", editing ? `/api/items/${editing}` : "/api/items", data);
  edit(null); await list(); say("Saved.");
});
$("editor").onreset = () => setTimeout(() => edit(null));
$("search").oninput = () => list().catch((e) => say(e.message));
start().catch((e) => say(e.message));
