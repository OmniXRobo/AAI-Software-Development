// Run with: npm test
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { after, before, beforeEach, test } from "node:test";
import { migrate, open } from "../src/database.js";
import { createServer } from "../src/server.js";

process.env.APP_ENV = "test";
const folder = mkdtempSync(path.join(os.tmpdir(), "app-"));
const db = open(folder), server = createServer(db);
let base, erin, victor;

const send = async (method, url, body, token) => {
  const r = await fetch(base + url, { method, headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) }, body: body === undefined ? undefined : JSON.stringify(body) });
  return { status: r.status, data: r.status === 204 ? null : await r.json() };
};
const signIn = async (name) => (await send("POST", "/auth/login", { username: name, password: `${name}-test-1` })).data.access_token;

before(async () => {
  await new Promise((ready) => { server.listen(0, "127.0.0.1", ready); });
  base = `http://127.0.0.1:${server.address().port}`;
  [erin, victor] = [await signIn("erin"), await signIn("victor")];
});
after(() => { server.close(); server.closeAllConnections(); db.close(); rmSync(folder, { recursive: true, force: true }); });
beforeEach(() => db.exec("DELETE FROM items"));

test("add, change, find and delete", async () => {
  const { data: item } = await send("POST", "/api/items", { code: "A1", name: "First" }, erin);
  assert.equal((await send("PUT", `/api/items/${item.id}`, { code: "A1", name: "Changed", status: "inactive" }, erin)).data.status, "inactive");
  assert.deepEqual((await send("GET", "/api/items?q=chan", undefined, erin)).data.map((i) => i.name), ["Changed"]);
  assert.equal((await send("DELETE", `/api/items/${item.id}`, undefined, erin)).status, 204);
  assert.equal((await send("DELETE", `/api/items/${item.id}`, undefined, erin)).status, 404);
});
test("wrong values are refused", async () => {
  for (const bad of [null, {}, { code: "A".repeat(21), name: "x" }, { code: "A", name: "" }, { code: "A", name: "x", status: "lost" }])
    assert.equal((await send("POST", "/api/items", bad, erin)).status, 400);
});
test("a code is used once", async () => {
  assert.equal((await send("POST", "/api/items", { code: "A1", name: "x" }, erin)).status, 201);
  assert.equal((await send("POST", "/api/items", { code: "A1", name: "y" }, erin)).status, 409);
});
test("roles decide who may read and change", async () => {
  assert.equal((await send("GET", "/api/items")).status, 401);
  assert.equal((await send("GET", "/api/items", undefined, victor)).status, 200);
  assert.equal((await send("POST", "/api/items", { code: "A", name: "x" }, victor)).status, 403);
});
test("search treats special characters as text", async () => {
  await send("POST", "/api/items", { code: "P1", name: "100% cotton" }, erin);
  await send("POST", "/api/items", { code: "P2", name: "wool" }, erin);
  assert.deepEqual((await send("GET", "/api/items?q=%25", undefined, erin)).data.map((i) => i.code), ["P1"]);
  assert.deepEqual((await send("GET", `/api/items?q=${encodeURIComponent("' OR 1=1 --")}`, undefined, erin)).data, []);
});
test("a wrong password and an ended session are refused", async () => {
  assert.equal((await send("POST", "/auth/login", { username: "erin", password: "wrong" })).status, 401);
  const token = await signIn("erin");
  await send("POST", "/auth/logout", {}, token);
  assert.equal((await send("GET", "/api/me", undefined, token)).status, 401);
});
test("database changes run once", () => { migrate(db); migrate(db); });
